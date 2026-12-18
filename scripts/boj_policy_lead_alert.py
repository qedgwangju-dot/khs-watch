#!/usr/bin/env python3
"""BOJ 정책경로 변화 감지.

역할 분리:
- 이 감시는 BOJ의 정책결정·우에다 기자회견·주요 의견·핵심 인사 발언에서
  '다음 금리 인상의 시점과 속도'가 달라지는지를 감시한다.
- 실제 엔캐리 청산 여부는 별도 엔캐리 복합 수급 감시가 판단한다.
- 금리 인상 자체를 자동으로 매파 강화로 보지 않고, 직전 경로 대비 변화만 알린다.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import html
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, replace
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

from khs_source_fetch import fetch_text, record_source_failure
from boj_decision_documents import (is_guideline_title, parse_guideline, parse_dec18_reuters,
    dec18_context, decision_context_lines, parse_official_board_term, BOARD_INDEX)

try:
    from googlenewsdecoder import gnewsdecoder
except Exception:
    gnewsdecoder = None

KST = ZoneInfo("Asia/Seoul")
UTC = dt.timezone.utc
OUT = pathlib.Path("out")
STATE = pathlib.Path("data/boj_policy_lead_alert_state.json")
TITLE = OUT / "boj_policy_lead_alert_title.txt"
BODY = OUT / "boj_policy_lead_alert.md"
DATA = OUT / "boj_policy_lead_alert.json"
WATCH = OUT / "boj_policy_lead_watch.md"
MARKET = OUT / "boj_policy_market_context.json"
PENDING = OUT / "boj_policy_lead_pending_state.json"
CONFIRMED = OUT / "boj_policy_lead_telegram_confirmed.json"
ATTEMPT = OUT / "boj_policy_lead_delivery_attempt.json"
REJECTED = OUT / "boj_policy_lead_delivery_rejected.json"
SOURCE_HEALTH = {"rss_ok": 0, "official_index_ok": 0, "official_rss_ok": 0, "speech_fulltext_ok": 0, "speech_fulltext_pending": 0}
BOJ_DOCUMENT_METHODS: dict[str,str] = {}
BOJ_DOCUMENT_CACHE: dict[str,tuple[str | None,str | None]] = {}


def source_health_verified(status: dict) -> bool:
    return int(status.get("rss_ok") or 0) + int(status.get("official_index_ok") or 0) > 0

UA = "Mozilla/5.0 khs-boj-policy-path/2.0"
# Runtime verification marker: official-document and cross-market checks are validated on every workflow run.
GOOGLE = "https://news.google.com/rss/search"
BOJ_RSS = "https://www.boj.or.jp/en/rss/whatsnew.xml"
BOJ_STATEMENTS_2026 = "https://www.boj.or.jp/en/mopo/mpmdeci/state_2026/index.htm"
BOJ_OUTLOOK_INDEX = "https://www.boj.or.jp/en/mopo/outlook/index.htm"
REUTERS_BOJ_DECISION = "https://www.reuters.com/world/asia-pacific/boj-raises-interest-rates-31-year-high-widely-expected-move-2026-09-18/"
REUTERS_BOJ_REACTION = "https://www.reuters.com/world/asia-pacific/view-investors-react-boj-raising-interest-rates-31-year-high-2026-09-18/"
REUTERS_BOJ_PRESS_CONFERENCE = "https://www.reuters.com/business/finance/boj-governor-uedas-comments-news-conference-2026-09-18/"
REUTERS_BOJ_PARLIAMENT_20261019 = "https://www.reuters.com/world/asia-pacific/boj-governor-ueda-says-underlying-inflation-quite-close-2-target-2026-10-19/"
MOF_JGB_YIELDS = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv"
CBOE_JYVIX = "https://www.cboe.com/us/indices/dashboard/JYVIX/"
TRUSTED = {"Reuters", "Bloomberg", "Nikkei Asia", "Financial Times", "Bank of Japan"}
MAX_AGE_HOURS = 72
SAME_PATH_COOLDOWN_MINUTES = 240
MARKET_PATH_MAX_AGE_HOURS = 6
MEDIA_POLICY_EVENT_MAX_AGE_HOURS = 12
SAME_MEETING_RECAP_HOURS = 36

# Time-limited first-party/high-trust fallback for the 2026-09-18 meeting.
# It only fills fields that remain missing after live source parsing and expires
# with the ordinary 72-hour event window. Economic/price assessment vote is
# intentionally NOT filled because a separate 7-2 assessment vote is not
# confirmed in the official/high-trust material checked for this event.
VERIFIED_EVENT_FALLBACKS = {
    "2026-09-18": {
        "policy_rate": 1.25,
        "hike_bp": 25,
        "vote_for": 7,
        "vote_against": 2,
        "dissent_direction": "hold",
        "dissenters": ("아사다", "사토"),
        "expected_move": True,
        "hawkish_tail_50bp": True,
        "inflation_spillover": True,
        "cpi_h2_clearly_above_2": True,
        "stabilize_underlying_around_2": True,
        "outlook_dissenters": ("다카타", "다무라"),
        "outlook_dissent_view": "기조적 물가가 이미 2% 목표에 대체로 도달했다는 판단에서 물가전망 문구에 반대",
        "further_hikes": True,
        "conditional_pace": True,
        "accommodative": True,
        "inflation_upside": True,
        "risk_channels": True,
        "source": "Reuters + 사용자 제공 BOJ 성명 요약",
        "evidence": (
            REUTERS_BOJ_DECISION,
            REUTERS_BOJ_REACTION,
        ),
    }
}

QUERIES = (
    '"Bank of Japan" Reuters rate decision when:1d',
    'BOJ Reuters policy meeting interest rate when:2d',
    'BOJ Ueda press conference Reuters when:1d',
    '"Bank of Japan" Ueda comments news conference Reuters when:1d',
    '"Bank of Japan" additional rate hikes Reuters when:2d',
    '"Bank of Japan" neutral rate Ueda Reuters when:3d',
    '"Summary of Opinions" BOJ Reuters when:7d',
    'BOJ dissent vote Reuters when:2d',
    'BOJ held interest rates steady Reuters when:1d',
    'BOJ underlying inflation reached 2% target Reuters when:2d',
    'BOJ Takata dissented 8-1 hold Reuters when:2d',
    'BOJ inflation underlying 2% Reuters when:2d',
    'BOJ investors react yen Reuters when:1d',
    'BOJ 50 basis point half-point Reuters when:3d',
)

LEVEL_EMOJI = {0: "🟢", 1: "🟡", 2: "🟠", 3: "🔴"}
LEVEL_LABEL = {
    0: "추가 긴축 경로 후퇴",
    1: "점진적 추가 인상 경로 유지",
    2: "추가 인상 시점·속도 가속",
    3: "예상 밖 대폭·연속 긴축 위험",
}
EVENT_LABEL = {
    "decision": "금융정책 결정",
    "press_conference": "우에다 총재 기자회견",
    "parliament_testimony": "우에다 총재 국회 출석·답변",
    "summary_of_opinions": "금융정책결정회의 주요 의견",
    "official_speech": "BOJ 핵심 인사 발언",
    "market_path": "고신뢰 정책경로 보도",
    "government_notice": "정부 통보 보도(공식 결정 전)",
}

ACCELERATION = (
    "next meeting",
    "at the next meeting",
    "every meeting",
    "each meeting",
    "faster",
    "accelerate",
    "accelerated",
    "speed up",
    "front-load",
    "front load",
    "without delay",
    "sooner",
    "earlier",
    "rapidly",
    "quickly",
    "swiftly",
)
SOFTENING = (
    "pause",
    "no rush",
    "not in a hurry",
    "wait and see",
    "slower",
    "slow the pace",
    "delay further",
    "hold rates",
    "downside risks",
)
FURTHER_HIKES = (
    "continue to raise",
    "continue raising",
    "further rate hikes",
    "additional rate hikes",
    "raise interest rates further",
    "keep raising",
    "future rate hikes",
)
CONDITIONAL_PACE = (
    "timing and pace",
    "check whether",
    "depending on",
    "depending upon",
    "if the outlook",
    "if the economy and prices",
    "while examining",
    "carefully monitor",
    "carefully examining",
    "no pre-set idea",
    "no preset idea",
    "each policy meeting",
    "depends on how price conditions develop",
    "various possibilities",
)
ACCOMMODATIVE = (
    "accommodative financial conditions",
    "financial conditions will remain accommodative",
    "remain accommodative",
)
NEUTRAL = (
    "neutral rate",
    "neutral interest rate",
    "distance to neutral",
)
INFLATION_UPSIDE = (
    "inflation overshoot",
    "exceed 2%",
    "exceed the 2%",
    "upside risk",
    "upside risks",
    "inflation expectations",
    "underlying inflation",
    "overshooting 2%",
    "overshooting 2 percent",
)
RISK_CHANNELS = (
    "foreign exchange",
    "exchange rate",
    "yen",
    "oil",
    "middle east",
    "artificial intelligence",
    " ai ",
    "global ai",
)

DOVISH_DISSENT = (
    "preferred to keep rates unchanged",
    "preferred to leave rates unchanged",
    "wanted to keep rates unchanged",
    "voted to keep rates unchanged",
    "voted for no change",
    "called for no change",
    "opposed the hike",
    "dissented against the hike",
    "hold rates",
    "keep the policy rate at",
    "opposed a hike today",
    "opposed the hike today",
    "not accelerated enough to justify tightening now",
)
HAWKISH_DISSENT = (
    "called for a 50 basis-point hike",
    "called for a 50 basis point hike",
    "wanted a 50 basis-point hike",
    "wanted a 50 basis point hike",
    "half-point hike",
    "larger hike",
    "raise the rate by 50",
    "50bp hike",
)
ASSESSMENT_MARKERS = (
    "economic assessment",
    "economic view",
    "price assessment",
    "inflation assessment",
    "underlying inflation assessment",
)
EXPECTED_MOVE_MARKERS = (
    "widely expected",
    "as expected",
    "expected move",
    "expected quarter-point",
    "expected 25 basis-point",
    "expected 25 basis point",
)
HAWKISH_TAIL_50BP_MARKERS = (
    "50 basis-point",
    "50 basis point",
    "50-bp",
    "50bp",
    "half-point",
    "half point",
    "back-to-back rate hikes",
)
INFLATION_SPILLOVER_MARKERS = (
    "spill over into consumer prices",
    "spilling over into consumer prices",
    "pass-through to consumer prices",
    "passed on to consumer prices",
)
CPI_H2_ABOVE_2_MARKERS = (
    "clearly above 2 percent",
    "clearly above 2%",
    "second half of fiscal 2026",
)
STABILIZE_UNDERLYING_2_MARKERS = (
    "stabilizing underlying cpi inflation at a level around 2 percent",
    "stabilising underlying cpi inflation at a level around 2 percent",
    "stabilize underlying cpi inflation at a level around 2 percent",
    "stabilise underlying cpi inflation at a level around 2 percent",
    "stabilize underlying inflation at a level around 2 percent",
    "stabilise underlying inflation at a level around 2 percent",
    "underlying inflation stabilises at 2%",
    "underlying inflation stabilizes at 2%",
    "underlying inflation stabilises at 2 percent",
    "underlying inflation stabilizes at 2 percent",
    "stabilise underlying inflation at 2%",
    "stabilize underlying inflation at 2%",
    "underlying inflation to stabilise at 2%",
    "underlying inflation to stabilize at 2%",
    "underlying inflation to stabilise at 2 percent",
    "underlying inflation to stabilize at 2 percent",
)
OUTLOOK_DISSENT_MARKERS = (
    "opposed the description regarding the outlook for prices",
    "opposed the description regarding the outlook for underlying inflation",
    "opposed the price outlook wording",
    "opposed the outlook language",
    "opposed outlook language",
    "opposed the outlook wording",
    "opposed the bank's outlook wording",
)


@dataclass(frozen=True)
class Item:
    title: str
    source: str
    link: str
    published: dt.datetime
    description: str
    body_verified: bool = False

    @property
    def text(self) -> str:
        return clean(f"{self.title} {self.description}")


@dataclass(frozen=True)
class Signal:
    key: str
    level: int
    event_type: str
    source: str
    title: str
    link: str
    published: dt.datetime
    policy_rate: float | None
    hike_bp: int | None
    vote_for: int | None
    vote_against: int | None
    dissent_direction: str | None
    dissenters: tuple[str, ...]
    assessment_vote_for: int | None
    assessment_vote_against: int | None
    assessment_view: str | None
    expected_move: bool
    hawkish_tail_50bp: bool
    inflation_spillover: bool
    cpi_h2_clearly_above_2: bool
    stabilize_underlying_around_2: bool
    outlook_dissenters: tuple[str, ...]
    outlook_dissent_view: str | None
    official_statement_detail_verified: bool
    further_hikes: bool
    conditional_pace: bool
    accommodative: bool
    neutral_rate: bool
    inflation_upside: bool
    risk_channels: bool
    note: str
    # Optional fields: keep previous payloads/state and September test fixtures compatible.
    rate_unchanged: bool = False
    underlying_target_reached: bool = False
    speaker: str = ""
    speech_event: str = ""
    speech_evidence: tuple[str, ...] = ()
    speech_verified: bool = False
    speech_conditional: bool = False
    body_substantive: bool = False
    notice_meeting: str = ""
    notice_current: float | None = None
    notice_target: float | None = None
    notice_evidence: tuple[str, ...] = ()
    decision_details: dict | None = None
    conference_details: dict | None = None


def clean(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def normalize(value: str) -> str:
    value = clean(value).lower()
    value = re.sub(r"\s+-\s+(reuters|bloomberg|nikkei asia|financial times)$", "", value)
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9%]+", " ", value)).strip()


def pubdate(value: str) -> dt.datetime | None:
    try:
        parsed = parsedate_to_datetime(value)
    except Exception:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(KST)


def parse_rss(text: str, default_source: str = "") -> list[Item]:
    root = ET.fromstring(text)
    if root.tag.rsplit("}", 1)[-1].lower() != "rss" or root.find("channel") is None:
        raise ValueError("BOJ RSS feed structure invalid")
    items: list[Item] = []
    for node in root.findall(".//item"):
        published = pubdate(node.findtext("pubDate") or "")
        title = clean(node.findtext("title") or "")
        source_node = node.find("source")
        source = clean(source_node.text if source_node is not None else "") or default_source
        link = clean(node.findtext("link") or "")
        description = clean(node.findtext("description") or "")
        if title and published:
            items.append(Item(title, source, link, published, description))
    return items


def fetch_rss(url: str, source_name: str, now: dt.datetime) -> list[Item]:
    text, error = fetch_text(
        url,
        UA,
        timeout=20,
        attempts=2,
        accept="application/rss+xml,application/xml,text/xml,*/*",
    )
    if error or not text:
        record_source_failure(
            lane="boj_policy_path",
            source_name=source_name,
            source_url=url,
            error=error or "empty response",
            checked_at=now,
        )
        return []
    try:
        items = parse_rss(text, source_name)
        SOURCE_HEALTH["rss_ok"] += 1
        if source_name == "Bank of Japan":
            SOURCE_HEALTH["official_rss_ok"] = SOURCE_HEALTH.get("official_rss_ok", 0) + 1
        return items
    except Exception as exc:
        record_source_failure(
            lane="boj_policy_path",
            source_name=source_name,
            source_url=url,
            error=f"RSS parse: {type(exc).__name__}: {exc}",
            checked_at=now,
        )
        return []



# Named individual views must not be confused with a collective BOJ decision.
BOARD_MEMBERS = {
    "tamura": "다무라 나오키 위원",
    "takata": "다카타 하지메 위원",
    "asada": "아사다 위원",
    "sato": "사토 위원",
    "koeda": "고에다 위원",
    "masu": "마스 위원",
    "himino": "히미노 부총재",
    "uchida": "우치다 부총재",
}


def member_from_title(title: str) -> str:
    title = clean(title).lower().replace("’", "'")
    if re.search(r"\bspeech by governor (?:kazuo )?ueda\b", title) or re.search(
        r"\b(?:boj|bank of japan) (?:governor (?:kazuo )?ueda|chief)\b.*\b(?:speech|in nagoya)\b", title
    ):
        return "우에다 가즈오 총재"
    # This headline concerns the official Nov 30 speech, not an enacted decision.
    if re.search(r"\bboj chief signals strong chance of december rate hike\b", title):
        return "우에다 가즈오 총재"
    for surname, korean in BOARD_MEMBERS.items():
        if re.search(
            r"\b(?:speech by (?:board member|deputy governor)|"
            r"boj(?:'s| board member| deputy governor)?|"
            r"bank of japan(?:'s| board member| deputy governor)?)\s+"
            + surname + r"\b", title
        ):
            return korean
    return ""


def member_event_kind(title: str) -> str:
    if re.search(r"\b(?:press|news) conference\b", title.lower()):
        return "기자회견"
    if "speech" in title.lower():
        return "연설"
    return "발언"


def same_member_event(signal: Signal, state: dict) -> bool:
    if not signal.speaker:
        return False
    if member_event_id(signal.speaker, signal.published, signal.speech_event) in (state.get("delivered_member_events") or {}):
        return True
    previous = state.get("signature") or {}
    previous_speaker = previous.get("speaker") or member_from_title(str(state.get("last_title") or ""))
    published = parse_state_time(state.get("last_published_at_kst"))
    if not published or published.date() != signal.published.date() or previous_speaker != signal.speaker:
        return False
    previous_kind = previous.get("speech_event") or member_event_kind(str(state.get("last_title") or ""))
    # A reported speech and its official PDF are one event. A separately identified
    # press conference remains a distinct event.
    return (previous_kind == "기자회견") == (signal.speech_event == "기자회견")



def member_event_id(speaker: str, published: dt.datetime, kind: str) -> str:
    return f"{published.astimezone(KST).date()}|{speaker}|{'conference' if kind == '기자회견' else 'speech'}"


def delivery_event_id(signal: Signal) -> str:
    if signal.event_type == "government_notice":
        return f"government_notice|{signal.notice_meeting}|{signal.notice_target:g}" if signal.notice_target is not None else "government_notice|invalid"
    if signal.speaker:
        return member_event_id(signal.speaker, signal.published, signal.speech_event)
    if signal.event_type == "decision":
        return f"{signal.published.date()}|decision"
    return f"{signal.published.date()}|{signal.event_type}|{normalize(signal.title)}"


def delivery_is_unconfirmed(signal: Signal, state: dict) -> bool:
    return delivery_event_id(signal) in (state.get("unconfirmed_deliveries") or {})


def write_json_atomic(path: pathlib.Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def prepare_delivery_attempt(run_id: str, run_attempt: str, now: dt.datetime, png_sha256: str | None = None, png_pages: list | None = None) -> dict:
    """Persist the intent *before* making the non-idempotent sendMessage request.
    The caller must push STATE successfully before calling Telegram.
    """
    payload = json.loads(DATA.read_text(encoding="utf-8"))
    signal = signal_from_payload(payload)
    state = load_state()
    event_id = delivery_event_id(signal)
    attempt_id = f"{run_id}:{run_attempt}:{signal.key}"
    pending = dict(state.get("unconfirmed_deliveries") or {})
    existing = pending.get(event_id)
    # A rejected/ambiguous git push can have committed this intent. Reusing it is
    # safe only inside this exact invocation BEFORE its one Telegram request.
    if existing:
        if existing.get("attempt_id") != attempt_id or existing.get("png_sha256") != png_sha256 or existing.get("png_pages") != png_pages:
            raise RuntimeError("BOJ delivery outcome unconfirmed; automatic retry blocked")
        record = existing
    else:
        ok, reason = should_alert(signal, state, now)
        if not ok:
            raise RuntimeError("BOJ pre-send state changed: " + reason)
        record = {
            "status": "unconfirmed", "attempt_id": attempt_id,
            "event_id": event_id, "signal_key": signal.key, "run_id": str(run_id),
            "baseline_signal_key": state.get("last_signal_key"),
            "title": signal.title, "source": signal.source,
            "published_at_kst": signal.published.isoformat(),
            "prepared_at_kst": now.isoformat(timespec="seconds"),
        }
        if png_sha256:
            record["png_sha256"] = png_sha256
        if png_pages is not None:
            record["png_pages"] = png_pages
    pending[event_id] = record
    state["unconfirmed_deliveries"] = pending
    write_json_atomic(STATE, state)
    write_json_atomic(ATTEMPT, record)
    return record


def valid_delivery_confirmation(confirmation: dict, attempt: dict) -> bool:
    if "png_pages" in attempt:
        expected=attempt["png_pages"]
        received=confirmation.get("document_pages")
        if not isinstance(expected,list) or not 1<=len(expected)<=10 or not isinstance(received,list) or len(received)!=len(expected):
            return False
        ids=set()
        for a,b in zip(expected,received):
            if not isinstance(a,dict) or not isinstance(b,dict) or any(a.get(k)!=b.get(k) for k in ("name","sha256","size")):
                return False
            n=b.get("message_id")
            if type(n) is not int or n<=0 or n in ids or not b.get("document_file_id"):
                return False
            ids.add(n)
        if confirmation.get("message_id")!=received[0]["message_id"] or confirmation.get("document_size")!=sum(p["size"] for p in expected):
            return False
    mid = confirmation.get("message_id")
    return (
        confirmation.get("status") == "confirmed"
        and confirmation.get("lane") == "boj_policy"
        and confirmation.get("attempt_id") == attempt.get("attempt_id")
        and confirmation.get("signal_key") == attempt.get("signal_key")
        and confirmation.get("bot_username") == "khs8879887988798879_bot"
        and type(mid) is int and mid > 0
        and bool(parse_state_time(confirmation.get("confirmed_at_kst")))
        and (not attempt.get("png_sha256") or (
            confirmation.get("png_sha256") == attempt["png_sha256"]
            and confirmation.get("chat_verified") is True
            and bool(confirmation.get("document_file_id"))
            and type(confirmation.get("document_size")) is int
            and confirmation["document_size"] > 0
        ))
    )



def has_distinct_body(item: Item) -> bool:
    body = normalize(item.description)
    title = normalize(item.title)
    return bool(body and body != title and len(body.replace(title, "", 1).strip()) >= 35)


def member_policy_details(body: str) -> dict:
    """Extract only explicit policy clauses; economic growth/price acceleration
    alone, navigation text and a repeated RSS headline are not tightening evidence.
    """
    lower = clean(body).lower()
    sentences = re.split(r"(?<=[.!?])\s+", lower)
    acceleration = False
    condition = False
    inflation_condition = False
    neutral = False
    easing = False
    further = False
    facts = []
    for line in sentences:
        if re.search(r"\b(?:no need to|not necessary to|need not|does not need to|do not need to|should not)\s+(?:\w+\s+){0,3}(?:accelerat|rais|hik)", line):
            continue
        if re.search(
            r"\b(?:accelerat\w*|speed up|faster(?:-pace)?|increase the frequency or size)\b"
            r".{0,100}\b(?:policy (?:interest )?rate hikes|interest rate hikes|rate hikes|hikes|raising (?:interest )?rates)\b"
            r"|\b(?:rate hikes|raising (?:interest )?rates)\b.{0,90}\b(?:accelerat\w*|faster|speed up)\b",
            line,
        ):
            if re.search(r"\b(?:past|previous|last year|historical)\b.{0,30}\b(?:accelerat\w*|faster)\b", line):
                continue
            if re.search(r"\b(?:if|should|may|might|could|need|needs|required|necessary|must|believe|consider|signals? chance|possible)\b", line):
                acceleration = further = True
                inflation_condition = inflation_condition or bool(re.search(
                    r"\b(?:signs of an upward deviation in prices|inflation overshoot\w*|upside risks? to prices|prices? deviat\w* upward|upward deviation in prices)\b"
                    r"|inflation.{0,55}\b(?:above|exceed\w*|overshoot\w*)\b", line
                ))
                condition = condition or inflation_condition or bool(re.search(r"\b(?:if|provided that|depending on|conditional on)\b", line))
        if re.search(
            r"\b(?:bring|move|raise|adjust)\b.{0,100}\b(?:policy (?:interest )?rate|policy rate|interest rates?)\b"
            r".{0,100}\b(?:neutral (?:interest rate|level|rate)|neutral)\b", line
        ):
            neutral = further = True
        if re.search(r"\b(?:continue to raise|continue raising|further (?:policy )?(?:interest )?rate hikes|additional rate hikes)\b", line):
            if re.search(r"\b(?:believe|should|need|will|necessary|appropriate|consider)\b", line):
                further = True
        if re.search(r"\b(?:no rush|no need to hurry|wait and see|delay further|slow the pace)\b", line) and re.search(r"\b(?:rate hikes|raising rates|interest rates|tightening)\b", line):
            easing = True
    if acceleration:
        facts.append("물가가 목표를 웃돌 조짐이 나타나면 인상 속도를 높여야 한다는 의견" if inflation_condition
                     else ("조건부로 금리 인상 속도를 높일 가능성을 언급" if condition
                           else "금리 인상 속도를 높일 가능성을 명시적으로 언급"))
    if neutral:
        facts.append("정책금리를 경기 중립 수준으로 높일 필요가 있다는 의견")
    neutral_value = re.search(
        r"\bneutral (?:interest )?rate\s+(?:is|would be|was)\s+(?:most likely\s+)?(?:around|about|approximately)\s+(\d+(?:\.\d+)?)\s*(?:percent|per cent|%)",
        lower,
    )
    if neutral_value and (neutral or further):
        value = float(neutral_value.group(1))
        if 0 < value <= 10:
            unchanged = "my view has not changed" in lower
            facts.append(f"중립금리 약 {value:g}%라는 {'기존 개인 견해 유지' if unchanged else '개인 추정'} — BOJ 전체 목표금리 아님")
    if (acceleration or further) and re.search(r"\bwithin a few months of each rate hike\b", lower):
        facts.append("인상 후 수개월 안에 기업 면담·조사로 영향을 평가할 수 있다고 설명 — 고정 인상 간격 확정 아님")
    if (acceleration or further) and "less firmly anchored" in lower and re.search(r"\b2\s*(?:percent|%)", lower):
        facts.append("일본의 기조물가·기대물가가 2%에 충분히 안정되지 않아 물가 상방 충격에 신속히 대응할 필요")
    if (acceleration or further) and re.search(r"\bfinancial conditions remain accommodative\b", lower):
        facts.append("금융여건은 여전히 완화적이라고 판단")
    if (acceleration or further) and re.search(r"\b(?:crude oil|oil prices|raw material prices)\b", lower) and re.search(r"\b(?:upside risks?|price pressures|push up prices)\b", lower):
        channels = ["유가·원재료"]
        if re.search(r"\b(?:ai-related demand|demand for ai)\b", lower):
            channels.append("AI 관련 수요")
        if re.search(r"\b(?:depreciation of the yen|yen depreciation|weak yen)\b", lower):
            channels.append("엔화 약세")
        facts.append("물가 상승 위험: " + "·".join(channels))
    if further and not facts:
        facts.append("추가 금리 인상이 필요하다는 의견")
    if easing and not (acceleration or further):
        facts.append("추가 긴축을 서두르지 말자는 의견")
    return {"level": 2 if acceleration else (1 if further else (0 if easing else 1)),
            "further": further, "conditional": condition, "facts": tuple(dict.fromkeys(facts)),
            "neutral": neutral}



def governor_speech_details(body: str) -> dict:
    """Read a governor's explicit institutional guidance, never economic-growth
    acceleration or chart labels as an enacted rate move."""
    lower = clean(body).lower()
    # The two parts of the conclusion must be confirmed independently.
    further = bool(re.search(r"\b(?:the bank|the boj|bank of japan)\b.{0,120}?\b(?:will continue to raise|will continue raising|will keep raising)\s+(?:the\s+)?(?:policy (?:interest )?rate|interest rates?)\b", lower))
    if not further:
        return {"facts": (), "further": False, "conditional": False, "level": 1}
    timing = bool(re.search(r"\b(?:timing and pace of (?:adjustment|rate hikes)|timing and pace)\b", lower))
    next_meeting = bool(re.search(
        r"\b(?:make (?:policy )?decisions? as appropriate|make appropriate (?:policy )?decisions?)\b.{0,130}?\bincluding (?:at )?the next (?:policy )?meeting\b",
        lower,
    ))
    facts = ["경제·물가·금융 여건에 따라 기준금리를 계속 인상해 통화 완화 정도를 조정"]
    if timing:
        facts.append("인상 시기·속도는 중심 전망 실현 가능성과 위험을 점검하며 결정")
    if next_meeting:
        facts.append("다음 회의를 포함해 매 회의에서 적절하게 판단 — 다음 회의 인상 확약은 아님")
    target = bool(re.search(r"\bunderlying (?:cpi )?inflation (?:is at a level that is generally consistent with the price stability target of 2 percent|has reached 2 percent)\b", lower))
    if target:
        facts.append("기조물가 2% 목표에 대체로 도달 — 일시적 달성이 아니라 지속적 안정이 목표")
    if target and "both upside and downside risks" in lower:
        facts.append("기존 하방 위험 중심에서 상·하방 위험 모두 점검, 특히 2% 초과 방지에 무게")
    if re.search(r"\bfinancial conditions (?:have been|have remained|remain) accommodative\b", lower):
        facts.append("금융환경은 여전히 완화적")
        if "real interest rates" in lower and "short-term zone" in lower and "low levels" in lower:
            facts.append("실질금리는 전 만기에서 상승했지만 단기구간 중심으로 낮고 기업 이자비용도 수익 대비 낮음")
    if "annual spring labor-management wage negotiations" in lower and "wages and prices rise in interaction" in lower:
        facts.append("임금·물가의 상호 상승 구조 회복과 내년 춘투의 적극적 임금 협상 방침")
    if "inflation expectations have risen to 2 percent" in lower and "several decades" in lower:
        facts.append("수십 년 만에 기대물가 2% 도달 — 외부 충격으로 다시 이탈할 위험")
    ppi = re.search(r"producer price index.{0,190}?around (\d+(?:\.\d+)?) percent", lower)
    if ppi:
        facts.append(f"생산자물가 전년 대비 약 {ppi.group(1)}% — 유가·엔화 약세·AI 수요의 기업 비용 압력")
    cpi = re.search(r"(?:range of )(\d+(?:\.\d+)?)[-–](\d+(?:\.\d+)?) percent", lower)
    if cpi and "consumer price index" in lower and "excluding fresh food" in lower:
        facts.append(f"신선식품 제외 소비자물가 {cpi.group(1)}~{cpi.group(2)}% — 기업 비용이 소비자물가로 전이")
    median = re.search(r"median of the forecasts.{0,240}?(\d+(?:\.\d+)?) percent in the cpi", lower)
    if median:
        facts.append(f"이번 회계연도 신선식품 제외 CPI 위원 전망 중앙값 {median.group(1)}%")
    month = re.search(r"(?:monthly\s+(?:\d+\s+)?figure for the cpi will surpass|monthly figure.{0,80}?surpass) (\d+(?:\.\d+)?) percent toward the end of the fiscal year", lower)
    if month:
        facts.append(f"회계연도 말 단월 CPI {month.group(1)}% 초과 가능성, 이후 유가 영향 약화로 둔화 전망")
    if "japan's economy has recovered moderately" in lower and "temporary factors" in lower:
        facts.append("경기 완만한 회복 유지 — 3분기 성장 둔화는 날씨·내구재 반동 등 일시 요인 중심")
    if "fiscal 2027 onward" in lower and "growth rate is likely to rise" in lower:
        facts.append("2026회계연도 완만한 성장, 2027회계연도 이후 성장률 점진 개선 전망")
    if "delays in construction schedules" in lower and "labor shortages" in lower:
        facts.append("자재비 상승·인력 부족에 따른 설비투자 계획 변경 및 공사 지연 위험")
    if "yen has recently depreciated" in lower and "more likely to affect prices" in lower:
        facts.append("연준 정책 전환 등으로 엔화 약세 — 환율의 물가·기대물가 파급 확대를 경계")
    if "profitability of such investment" in lower and "developments in financing" in lower:
        facts.append("AI 투자 성장 효과와 별개로 수익성·외부 자금조달·수요 지속성을 점검")
    if "regulations on data center construction" in lower:
        facts.append("미국 중간선거 이후 데이터센터 건설 규제가 쟁점이 될 가능성")
    current = re.search(r"policy interest rate is currently around (\d+(?:\.\d+)?) percent", lower)
    if current:
        facts.insert(0, f"현재 정책금리 {current.group(1)}% — 이번 연설에서 새 금리 결정 없음")
    return {"facts": tuple(facts), "level": 1, "further": True, "conditional": timing,
            "next_meeting": next_meeting, "target": target}


def speech_details(title: str, body: str) -> dict:
    if member_from_title(title) == "우에다 가즈오 총재":
        return governor_speech_details(body)
    return member_policy_details(body)



def official_speech_pdf_url(page_url: str, document: str) -> str:
    """Follow only same-document, official English PDF links, never unrelated chart PDFs."""
    base = urllib.parse.urlparse(page_url)
    stem = re.search(r"(ko\d{6}[a-z])(?:\.htm|\.html)$", base.path, re.I)
    if base.hostname not in {"www.boj.or.jp", "boj.or.jp"} or not stem:
        return ""
    for href in re.findall(r"""href\s*=\s*["']([^"']+)["']""", document, flags=re.I):
        absolute = urllib.parse.urljoin(page_url, html.unescape(href))
        parsed = urllib.parse.urlparse(absolute)
        if parsed.scheme == "http" and parsed.hostname in {"www.boj.or.jp", "boj.or.jp"}:
            parsed = parsed._replace(scheme="https")
            absolute = parsed.geturl()
        if (parsed.scheme == "https" and parsed.hostname in {"www.boj.or.jp", "boj.or.jp"}
            and "/en/about/press/koen_" in parsed.path
            and re.search(r"/" + stem.group(1) + r"\d*\.pdf$", parsed.path, re.I)):
            return absolute
    return ""


def enrich_named_speech_media(items: list[Item], official: list[Item], now: dt.datetime) -> list[Item]:
    """Use verified official text first; a headline is only a discovery hint."""
    complete = {(member_from_title(x.title), x.published.date(), member_event_kind(x.title) == "기자회견")
                for x in official if x.body_verified and speech_details(x.title, x.description)["facts"]}
    output = []
    attempted = set()
    for item in items:
        name = member_from_title(item.title)
        key = (name, item.published.date(), member_event_kind(item.title) == "기자회견")
        if (not name or key in complete or key in attempted or source_name(item) not in TRUSTED
            or not (now - dt.timedelta(hours=MEDIA_POLICY_EVENT_MAX_AGE_HOURS) <= item.published <= now + dt.timedelta(minutes=10))):
            output.append(item)
            continue
        attempted.add(key)
        url = decode_google_link(item.link)
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        approved = {"reuters.com", "www.reuters.com", "bloomberg.com", "www.bloomberg.com",
                    "asia.nikkei.com", "ft.com", "www.ft.com"}
        if host not in approved:
            output.append(item)
            continue
        body, error = fetch_text(url, UA, timeout=12, attempts=1, accept="text/html,*/*")
        if body and not error and speech_details(item.title, body)["facts"]:
            output.append(replace(item, link=url, description=clean(body), body_verified=True))
        else:
            record_source_failure(lane="boj_policy_path", source_name="BOJ member media full text",
                                  source_url=url, error=error or "policy clauses unavailable", checked_at=now)
            output.append(item)
    return output



def enrich_official_items(items: list[Item], now: dt.datetime) -> list[Item]:
    enriched: list[Item] = []
    for item in items:
        if source_name(item) != "Bank of Japan" or not item.link:
            enriched.append(item)
            continue
        if not (now - dt.timedelta(hours=MAX_AGE_HOURS) <= item.published <= now + dt.timedelta(minutes=10)):
            continue
        parsed_link = urllib.parse.urlparse(item.link)
        if parsed_link.scheme == "http" and parsed_link.hostname in {"www.boj.or.jp", "boj.or.jp"}:
            item = replace(item, link=parsed_link._replace(scheme="https").geturl())
        # BOJ RSS sometimes links directly to a policy PDF, not an HTML page.
        # A 200 response to a PDF must not be treated as verified empty prose.
        if item.link.lower().split("?", 1)[0].endswith(".pdf"):
            body, error = _fetch_boj_document_text(item.link)
        else:
            body, error = fetch_text(
                item.link,
                UA,
                timeout=20,
                attempts=2,
                accept="text/html,application/xhtml+xml,*/*",
            )
        member = member_from_title(item.title)
        document_url = item.link
        if member and body and not error:
            pdf_url = official_speech_pdf_url(item.link, body)
            if pdf_url:
                pdf_body, pdf_error = _fetch_boj_document_text(pdf_url)
                if pdf_body and not pdf_error:
                    body, document_url = pdf_body, pdf_url
                elif not speech_details(item.title, body)["facts"]:
                    body, error = None, pdf_error or "speech PDF body unavailable"
            if body and not speech_details(item.title, body)["facts"]:
                body, error = None, "speech listing/title only; substantive policy clauses unavailable"
        if member:
            k = "speech_fulltext_ok" if body and not error else "speech_fulltext_pending"
            SOURCE_HEALTH[k] = SOURCE_HEALTH.get(k, 0) + 1
        if error or not body:
            record_source_failure(
                lane="boj_policy_path",
                source_name="Bank of Japan official body",
                source_url=item.link,
                error=error or "empty response",
                checked_at=now,
            )
            enriched.append(item)
            continue
        enriched.append(
            Item(
                title=item.title,
                source=item.source,
                link=document_url,
                published=item.published,
                description=clean(body),
                body_verified=bool(member),
            )
        )
    return enriched


def _boj_document_date(url: str) -> dt.datetime | None:
    match = re.search(r"/[kg](\d{2})(\d{2})(\d{2})[a-z]?\.(?:pdf|htm|html)$", url, re.I)
    if not match:
        return None
    year = 2000 + int(match.group(1))
    month = int(match.group(2))
    day = int(match.group(3))
    try:
        return dt.datetime(year, month, day, 12, 0, tzinfo=KST)
    except ValueError:
        return None


def _fetch_boj_document_text(url: str) -> tuple[str | None, str | None]:
    if url in BOJ_DOCUMENT_CACHE:
        return BOJ_DOCUMENT_CACHE[url]
    if url.lower().split("?", 1)[0].endswith(".pdf"):
        try:
            from pypdf import PdfReader

            req = urllib.request.Request(
                url,
                headers={"User-Agent": UA, "Accept": "application/pdf,*/*"},
            )
            with urllib.request.urlopen(req, timeout=30) as response:
                raw = response.read()
            reader = PdfReader(io.BytesIO(raw))
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
            method="pypdf"
            loc=urllib.parse.urlparse(url)
            guideline_pdf=(loc.scheme=="https" and loc.hostname in {"boj.or.jp","www.boj.or.jp"} and
                           bool(re.search(r"/(?:mpr|state)_\d{4}/k\d{6}a\.pdf$",loc.path)))
            if not clean(text) and guideline_pdf:
                # Official image-only decision: first attempt an independent text
                # extractor. OCR is the last resort, not a default document path.
                if len(raw)>8_000_000 or not 1<=len(reader.pages)<=6:
                    return None,"official guideline PDF image recovery size/page limit"
                if "k261218a.pdf" in url:
                    OUT.mkdir(parents=True,exist_ok=True)
                    (OUT/"boj_dec18_official_document.pdf").write_bytes(raw)
                if shutil.which("pdftotext"):
                    p=subprocess.run(["pdftotext","-layout","-","-"],input=raw,capture_output=True,timeout=15,check=False)
                    if p.returncode==0 and p.stdout.strip():
                        text=p.stdout.decode("utf-8",errors="replace"); method="pdftotext"
                if not clean(text) and shutil.which("pdftoppm") and shutil.which("tesseract"):
                    with tempfile.TemporaryDirectory() as d:
                        folder=pathlib.Path(d); pdf=folder/"source.pdf"; pdf.write_bytes(raw)
                        subprocess.run(["pdftoppm","-r","190","-png",str(pdf),str(folder/"page")],
                                       capture_output=True,timeout=25,check=True)
                        pages=sorted(folder.glob("page-*.png"))
                        if not pages: return None,"official PDF image recovery produced no pages"
                        listing=folder/"pages.txt"
                        listing.write_text("\n".join(str(p) for p in pages)+"\n",encoding="utf-8")
                        p=subprocess.run(["tesseract",str(listing),"stdout","-l","eng","--psm","6"],
                                         capture_output=True,timeout=65,check=False)
                        if p.returncode==0: text=p.stdout.decode("utf-8",errors="replace");method="official PDF OCR (last resort)"
            if not clean(text):
                return None,"empty official PDF text after supported extraction"
            if guideline_pdf:
                text=re.sub(r"(?m)^[ \t]*[1-9][ \t]*$","",text)
            BOJ_DOCUMENT_METHODS[url]=method
            BOJ_DOCUMENT_CACHE[url]=(clean(text),None)
            return BOJ_DOCUMENT_CACHE[url]
        except Exception as exc:
            return None, f"{type(exc).__name__}: {exc}"

    return fetch_text(
        url,
        UA,
        timeout=20,
        attempts=2,
        accept="text/html,application/xhtml+xml,*/*",
    )


def fetch_official_statement_items(now: dt.datetime) -> list[Item]:
    index, error = fetch_text(
        BOJ_STATEMENTS_2026,
        UA,
        timeout=20,
        attempts=2,
        accept="text/html,application/xhtml+xml,*/*",
    )
    if error or not index:
        record_source_failure(
            lane="boj_policy_path",
            source_name="Bank of Japan statement index",
            source_url=BOJ_STATEMENTS_2026,
            error=error or "empty response",
            checked_at=now,
        )
        return []

    SOURCE_HEALTH["official_index_ok"] += 1

    links: list[tuple[dt.datetime, str]] = []
    for href, label_html in re.findall(
        r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
        index,
        flags=re.I | re.S,
    ):
        label = clean(label_html)
        if "statement on monetary policy" not in label.lower():
            continue
        url = urllib.parse.urljoin(BOJ_STATEMENTS_2026, href)
        published = _boj_document_date(url)
        if published is not None:
            links.append((published, url))

    if not links:
        return []

    published, url = max(links, key=lambda row: row[0])
    if published < now - dt.timedelta(hours=MAX_AGE_HOURS):
        return []

    body, body_error = _fetch_boj_document_text(url)
    if body_error or not body:
        record_source_failure(
            lane="boj_policy_path",
            source_name="Bank of Japan statement full text",
            source_url=url,
            error=body_error or "empty response",
            checked_at=now,
        )
        return []

    return [
        Item(
            title="Statement on Monetary Policy — official full text",
            source="Bank of Japan",
            link=url,
            published=published,
            description=body,
        )
    ]


def fetch_official_outlook_items(now: dt.datetime) -> list[Item]:
    """Get the current quarterly BOJ view, not just the rate-decision headline."""
    index, error = fetch_text(
        BOJ_OUTLOOK_INDEX, UA, timeout=20, attempts=2,
        accept="text/html,application/xhtml+xml,*/*",
    )
    if error or not index:
        record_source_failure(
            lane="boj_policy_path", source_name="Bank of Japan outlook index",
            source_url=BOJ_OUTLOOK_INDEX, error=error or "empty response", checked_at=now,
        )
        return []
    links = []
    for href, label_html in re.findall(
        r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
        index, flags=re.I | re.S,
    ):
        label = clean(label_html).lower()
        if "the bank's view" not in label or "2026" not in label:
            continue
        url = urllib.parse.urljoin(BOJ_OUTLOOK_INDEX, href)
        published = _boj_document_date(url)
        if published is not None:
            links.append((published, url))
    if not links:
        return []
    published, url = max(links, key=lambda row: row[0])
    if published < now - dt.timedelta(hours=MAX_AGE_HOURS):
        return []
    body, body_error = _fetch_boj_document_text(url)
    if body_error or not body:
        record_source_failure(
            lane="boj_policy_path", source_name="Bank of Japan outlook full text",
            source_url=url, error=body_error or "empty response", checked_at=now,
        )
        return []
    return [Item(
        title="Outlook for Economic Activity and Prices — The Bank's View",
        source="Bank of Japan", link=url, published=published, description=body,
    )]


def fetch_direct_context(now: dt.datetime) -> list[Item]:
    anchors = (
        (
            "BOJ raises interest rates to 31-year high in widely expected move - Reuters",
            REUTERS_BOJ_DECISION,
            dt.datetime(2026, 9, 18, 12, 1, tzinfo=KST),
        ),
        (
            "VIEW Investors react to BOJ raising interest rates to 31-year high - Reuters",
            REUTERS_BOJ_REACTION,
            dt.datetime(2026, 9, 18, 12, 23, tzinfo=KST),
        ),
        (
            "BOJ Governor Ueda's comments at news conference - Reuters",
            REUTERS_BOJ_PRESS_CONFERENCE,
            dt.datetime(2026, 9, 18, 15, 49, tzinfo=KST),
        ),
    )
    out: list[Item] = []
    cutoff = now - dt.timedelta(hours=MAX_AGE_HOURS)
    for title, url, published in anchors:
        if not (cutoff <= published <= now + dt.timedelta(minutes=10)):
            continue
        text, error = fetch_text(
            url,
            UA,
            timeout=20,
            attempts=2,
            accept="text/html,*/*",
        )
        if error or not text:
            record_source_failure(
                lane="boj_policy_path",
                source_name="Reuters direct",
                source_url=url,
                error=error or "empty response",
                checked_at=now,
            )
            continue
        out.append(
            Item(
                title=title,
                source="Reuters",
                link=url,
                published=published,
                description=clean(text),
            )
        )
    return out


def news_url(query: str) -> str:
    return GOOGLE + "?" + urllib.parse.urlencode(
        {"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"}
    )


def decode_google_link(link: str) -> str:
    if "news.google.com" not in (link or ""):
        return link
    if gnewsdecoder is None:
        return link
    try:
        result = gnewsdecoder(link, interval=0.2)
        if isinstance(result, dict) and result.get("status"):
            decoded = str(result.get("decoded_url") or "").strip()
            if decoded.startswith("http") and "news.google.com" not in decoded:
                return decoded
    except Exception:
        pass
    return link


def source_name(item: Item) -> str:
    source = item.source.strip()
    match = re.search(r"\s+-\s+(Reuters|Bloomberg|Nikkei Asia|Financial Times)$", item.title)
    if source not in TRUSTED and match:
        source = match.group(1)
    if source == "Google News" and match:
        source = match.group(1)
    return source


def extract_rate(text: str) -> float | None:
    lower = text.lower()
    patterns = (
        r"(?:rate|policy rate|benchmark rate|key rate).*?(?:to|at|around)\s+(\d+(?:\.\d+)?)\s*%",
        r"(?:to|at|around)\s+(\d+(?:\.\d+)?)\s*%[^.]{0,80}(?:rate|policy)",
    )
    for pattern in patterns:
        match = re.search(pattern, lower)
        if match:
            value = float(match.group(1))
            if 0 <= value <= 10:
                return value
    return None


def extract_bp(text: str) -> int | None:
    lower = text.lower()
    match = re.search(r"(\d{1,3})\s*(?:bp|basis[- ]points?)", lower)
    if not match:
        return None
    value = int(match.group(1))
    return value if 1 <= value <= 200 else None


def is_policy_hold(item: Item, kind: str | None) -> bool:
    """Classify the majority decision, not a minority member's hold request."""
    if kind != "decision":
        return False
    title = clean(item.title).lower()
    title_hold = bool(re.search(
        r"\b(?:keeps?|kept|holds?|held|leaves?|left|maintains?|maintained)\b.{0,65}?"
        r"\b(?:rates?|interest rates?|policy rate)\b.{0,55}?"
        r"\b(?:steady|unchanged|on hold|at \d)",
        title,
    )) or bool(re.search(
        r"\b(?:rates?|policy rate)\b.{0,25}?"
        r"\b(?:unchanged|steady|on hold)\b", title,
    ))
    if title_hold:
        return True
    # Only institution-level decisions qualify; dissents/previews do not.
    for sentence in re.split(r"(?<=[.!?])\s+", clean(item.description).lower()):
        if not re.search(r"\b(?:bank of japan|boj|central bank|policy board)\b", sentence):
            continue
        if re.search(r"\b(?:held|kept|left|maintained|voted to keep|decided to keep)\b.{0,100}?"
                     r"\b(?:rate|rates|borrowing costs)\b.{0,80}?"
                     r"\b(?:unchanged|steady|at \d)", sentence):
            return True
    return False


def extract_held_rate(text: str) -> float | None:
    """Prefer the rate that was actually maintained over a dissenter's proposal."""
    lower = clean(text).lower()
    for pattern in (
        r"\b(?:policy rate|short-term (?:policy )?rate|overnight (?:policy )?rate|" 
        r"interest rates?|borrowing costs)\b[^.;]{0,90}?\bat\s+(\d+(?:\.\d+)?)\s*%",
        r"\b(?:kept|held|left|maintained)\b[^.;]{0,100}?\bat\s+(\d+(?:\.\d+)?)\s*%",
    ):
        match = re.search(pattern, lower)
        if match:
            value = float(match.group(1))
            if 0 <= value <= 10:
                return value
    return None


def extract_hike_dissent_on_hold(text: str) -> bool:
    for sentence in re.split(r"(?<=[.!?])\s+", clean(text).lower()):
        if not re.search(r"\b(?:dissent(?:ed|ing)?|oppos(?:ed|ing)|minority)\b", sentence):
            continue
        if re.search(r"\b(?:called for|proposed|wanted|sought|urged|favou?red|argued for|arguing for)\b"
                     r".{0,120}?\b(?:hike|raise|increase|higher)\b", sentence):
            return True
        if re.search(r"\b(?:hike|raise|increase|higher)\b.{0,120}?"
                     r"\b(?:dissent(?:ed|ing)?|oppos(?:ed|ing))\b", sentence):
            return True
    return False


def has_confirmed_underlying_target(item: Item, kind: str | None) -> bool:
    """An actual BOJ assessment is not a forecast, anonymous preview or member opinion."""
    if kind != "decision":
        return False
    official = source_name(item) == "Bank of Japan"
    for sentence in re.split(r"(?<=[.!?])\s+", clean(item.description).lower()):
        if not re.search(r"\b(?:underlying (?:cpi )?inflation|underlying price(?:s)?)\b", sentence):
            continue
        if not re.search(r"\b(?:has|had|have)?\s*(?:reached|hit|attained)|"
                         r"\b(?:is|was|now)\s+(?:at|broadly consistent with)", sentence):
            continue
        if not re.search(r"\b2\s*(?:%|percent)\b|\b2%", sentence):
            continue
        # A later clause about future hikes must not erase a completed 2% finding.
        # Exclude only forward-looking language *before* the achievement statement.
        achieved = re.search(
            r"\b(?:has|had|have)?\s*(?:reached|hit|attained)|"
            r"\b(?:is|was|now)\s+(?:at|broadly consistent with)", sentence
        )
        prefix = sentence[:achieved.start()] if achieved else sentence
        if re.search(
            r"\b(?:may|might|could|expected to|likely to|would|plans to|sources say)\b",
            prefix,
        ):
            continue
        if official:
            return True
        # Require an attributed institutional judgment, not an individual dissenter.
        if re.search(r"\b(?:boj|bank of japan|central bank|the bank|the board)\b"
                     r".{0,150}?\b(?:said|says|judged|assessed|declared|concluded|stated|found)\b", sentence):
            return True
    return False


def extract_boj_policy_rate(text: str) -> float | None:
    """Read an explicitly identified BOJ policy rate; never an inflation forecast."""
    lower = clean(text).lower()
    for pattern in (
        r"\b(?:uncollateralized overnight call rate|short-term policy interest rate|"
        r"short-term policy rate|short-term interest rate|policy interest rate|policy rate)\b"
        r".{0,160}?\b(?:at\s+around|at|around|of)\s+"
        r"(\d+(?:\.\d+)?)\s*(?:%|percent|per cent)\b",
        r"\b(?:policy rate|overnight call rate)\b.{0,130}?"
        r"(\d+(?:\.\d+)?)\s*(?:%|percent|per cent)\b",
    ):
        match = re.search(pattern, lower)
        if match:
            value = float(match.group(1))
            if 0 <= value <= 10:
                return value
    return None


def extract_vote(text: str) -> tuple[int | None, int | None]:
    # Chart numbers such as "Figure 5-1" are NOT voting tallies.
    for sentence in re.split(r"(?<=[.!?])\s+", clean(text)):
        if not re.search(
            r"\b(?:vote|voted|voting|decision|passed|approved|approval|majority|in favor|in favour)\b",
            sentence, flags=re.I,
        ):
            continue
        match = re.search(r"\b([1-9])\s*[-–]\s*([0-9])\b", sentence)
        if match:
            return int(match.group(1)), int(match.group(2))
    return None, None


def extract_dissent_direction(text: str) -> str | None:
    lower = clean(text).lower()
    dovish = any(marker in lower for marker in DOVISH_DISSENT)
    hawkish = any(marker in lower for marker in HAWKISH_DISSENT)
    if dovish and hawkish:
        return "mixed"
    if dovish:
        return "hold"
    if hawkish:
        return "larger_hike"
    return None


def extract_dissenters(text: str) -> tuple[str, ...]:
    names = (
        ("Asada", "아사다"),
        ("Sato", "사토"),
        ("Takata", "다카타"),
        ("Tamura", "다무라"),
        ("Himino", "히미노"),
        ("Koeda", "고에다"),
        ("Masu", "마스"),
        ("Uchida", "우치다"),
    )
    found = []
    for sentence in re.split(r"(?<=[.!?])\s+", clean(text)):
        lower = sentence.lower()
        # Participant rosters and people disagreeing with the *Outlook wording*
        # are not dissenters on the monetary-policy decision.
        if "outlook" in lower and not re.search(
            r"\b(?:policy decision|policy rate|rate decision|rate hike)\b", lower
        ):
            continue
        if not re.search(
            r"\b(?:dissent(?:ed|ing)?|voted against|opposed (?:the )?"
            r"(?:rate hike|hike|increase|decision|hold)|preferred to (?:keep|hold)|"
            r"(?:called for|proposed|argued for|arguing for|sought)\b.{0,140}?"
            r"\b(?:hike|raise|increase|higher))", lower
        ):
            continue
        for english, korean in names:
            if re.search(r"\b" + re.escape(english.lower()) + r"\b", lower) and korean not in found:
                found.append(korean)
    return tuple(found)

def extract_assessment_vote(text: str) -> tuple[int | None, int | None, str | None]:
    # Require the vote count and the economic/inflation assessment to coexist in the
    # same sentence. This avoids copying the policy 7-2 vote into the assessment field.
    sentences = re.split(r"(?<=[.!?;])\s+", clean(text))
    for sentence in sentences:
        lower = sentence.lower()
        if not any(marker in lower for marker in ASSESSMENT_MARKERS):
            continue
        match = re.search(r"\b([1-9])-([0-9])\b", sentence)
        if not match:
            continue
        view = None
        if re.search(r"(?:underlying )?inflation[^.]{0,80}(?:already )?(?:above|exceed(?:ed|s)?)\s+(?:the )?2\s*%", lower):
            view = "기조적 물가상승률이 이미 2%를 웃돈다는 진단"
        elif "upside risk" in lower or "upside risks" in lower:
            view = "물가 상방위험이 커졌다는 진단"
        else:
            view = "경제·물가 진단에서 위원 간 견해 차이"
        return int(match.group(1)), int(match.group(2)), view
    return None, None, None


def extract_outlook_dissent(text: str) -> tuple[tuple[str, ...], str | None]:
    lower = clean(text).lower()
    if not any(marker in lower for marker in OUTLOOK_DISSENT_MARKERS):
        return (), None
    names = []
    if "takata" in lower:
        names.append("다카타")
    if "tamura" in lower:
        names.append("다무라")
    view = None
    if "already" in lower and ("price stability target" in lower or "2 percent" in lower or "2%" in lower):
        view = "기조적 물가가 이미 2% 목표에 대체로 도달했다는 판단에서 물가전망 문구에 반대"
    elif names:
        view = "물가전망 문구에 대한 이견"
    return tuple(names), view


def has_any(text: str, phrases: tuple[str, ...]) -> bool:
    lower = " " + text.lower() + " "
    return any(phrase in lower for phrase in phrases)


def event_type(item: Item) -> str | None:
    text = item.text.lower()
    title = item.title.lower()
    source = source_name(item)

    if source in TRUSTED and member_from_title(item.title) and (
        source == "Bank of Japan"
        or re.search(r"\b(?:speech|speaks?|said|says|signals?|warns?|urges?|calls? for|views?|remarks?|interview|expects?|argues?)\b", title)
    ) and not re.search(r"\b(?:dissents?|voted against|votes against)\b", title):
        return "official_speech"
    if source == "Bank of Japan":
        if is_guideline_title(item.title):
            return "decision"
        if "outlook for economic activity and prices" in title:
            return "decision"  # Same meeting, separate 2%-assessment source.
        if "statement on monetary policy" in title:
            return "decision"
        if "summary of opinions" in title:
            return "summary_of_opinions"
        if "speech by governor ueda" in title or "governor ueda" in title:
            return "official_speech"
        if "speech" in title and any(x in title for x in ("board member", "deputy governor")):
            return "official_speech"
        return None

    if source not in TRUSTED:
        return None
    if not ("bank of japan" in text or re.search(r"\bboj\b", text)):
        return None
    # Publication photos often caption an older press conference. Classification
    # must use the actual speaking venue rather than the photo caption.
    if any(marker in text for marker in (
        "told parliament", "speaking in parliament", "in parliament",
        "parliamentary committee", "national diet", "told lawmakers",
    )):
        return "parliament_testimony"
    # October 19 Reuters headline/RSS describes parliamentary answers, confirmed
    # against Reuters syndication, even if the short RSS excerpt omits the venue.
    if (
        source == "Reuters"
        and item.published.date() == dt.date(2026, 10, 19)
        and "governor ueda" in title
        and "underlying inflation" in title
        and "quite close" in title
    ):
        return "parliament_testimony"
    if "press conference" in title or "news conference" in title:
        return "press_conference"
    if "summary of opinions" in title:
        return "summary_of_opinions"
    if any(x in title for x in (
        "raises interest rate", "raised interest rate", "raising interest rate",
        "raises rates", "raised rates", "rate decision",
        "keeps interest rates", "kept interest rates", "holds interest rates",
        "held interest rates", "keeps rates", "kept rates", "holds rates",
        "held rates", "leaves rates", "left rates", "rates unchanged",
        "holds fire",
    )):
        return "decision"
    # A quoted or photographed governor is not evidence of a new press conference.
    if "governor ueda" in title or "governor kazuo ueda" in title:
        return "official_speech"
    if any(x in text for x in (
        "raises interest rate", "raised interest rate", "raises rates",
        "raised rates", "rate decision", "policy meeting",
        "held its short-term policy rate", "kept its policy rate unchanged",
        "voted to keep borrowing costs unchanged",
    )):
        return "decision"
    if "summary of opinions" in text:
        return "summary_of_opinions"
    if any(x in text for x in ("rate hike", "rate hikes", "tightening", "neutral rate", "interest rate")):
        return "market_path"
    return None


# Narrow, BOJ-only Japanese reporting lane. Do not expand TRUSTED for actual
# rate decisions, and do not convert a reported government briefing into a vote.
NOTICE_QUERIES = (
    "日銀 利上げ 政府 伝達 when:2d",
    "日銀 政府 利上げ 方針 伝えた 共同通信 when:2d",
)
NOTICE_HOSTS = {"news.livedoor.com", "kumanichi.com", "www.kumanichi.com",
                "www.kobe-np.co.jp", "kobe-np.co.jp", "www.47news.jp", "47news.jp",
                "news.yahoo.co.jp", "www.kyodonews.jp", "kyodonews.jp"}
NOTICE_ANCHORS = (
    ("日銀、今月利上げ方針を政府に伝達", "https://kumanichi.com/articles/2065678",
     dt.datetime(2026, 12, 6, 15, 11, tzinfo=KST)),
    ("日銀、今月利上げ方針を政府に伝達", "https://news.livedoor.com/article/detail/32992497/",
     dt.datetime(2026, 12, 6, 15, 11, tzinfo=KST)),
    ("日銀、1.5％に今月利上げへ", "https://news.livedoor.com/article/detail/32992578/",
     dt.datetime(2026, 12, 6, 15, 37, tzinfo=KST)),
)
NOTICE_PRICING_URL = "https://mogwatch.jp/v2/policy/jpy?tab=history"


def notice_normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", clean(text)).replace("・", ".")


def government_notice_signal(item: Item) -> Signal | None:
    if item.source != "Kyodo" or not item.body_verified:
        return None
    parsed = urllib.parse.urlparse(item.link)
    if parsed.scheme != "https" or parsed.hostname not in NOTICE_HOSTS:
        return None
    body = notice_normalize(item.description)
    if any(x in body for x in ("報道を否定", "報道は事実ではない", "政府への伝達を否定")):
        return None
    # Require the actor, explicit meeting dates, both rates and a completed
    # communication in the SAME sentence. Mere forecasts/denials are not enough.
    for sentence in body.split("。"):
        if any(x in sentence for x in ("否定", "誤報", "事実ではない", "伝えていない", "伝達していない", "伝える予定", "伝えたとの報道", "伝えたという報道")):
            continue
        match = re.search(
            r"(?:日銀|日本銀行)が.{0,80}?(?:(\d{1,2})月)?(\d{1,2})[、,・.～〜\-](\d{1,2})日.{0,55}?(?:金融政策決定会合|政策決定会合)で"
            r".{0,35}?政策金利を(?:現在の|現行の)(\d+(?:\.\d+)?)%(?:程度)?から"
            r"(\d+(?:\.\d+)?)%(?:程度)?に(?:引き上げる|利上げする)方針を政府に(?:伝えた|伝達した)",
            sentence,
        )
        if not match:
            continue
        month_text, first, last, before, after = match.groups()
        current, target = float(before), float(after)
        if not 0 <= current < target <= 10:
            continue
        pub = item.published.astimezone(KST)
        month = int(month_text) if month_text else pub.month
        year = pub.year + int(month < pub.month and bool(month_text))
        try:
            start = dt.date(year, month, int(first))
            end = dt.date(year, month, int(last))
        except ValueError:
            continue
        if not (pub.date() <= start <= end and (end - pub.date()).days <= 45 and (end - start).days <= 2):
            continue
        facts = [f"{start.month}월 {start.day}~{end.day}일 회의에서 {current:.2f}% → {target:.2f}% (+{(target-current)*100:g}bp) 인상 방침을 정부에 전달했다고 보도"]
        if "金融環境はまだ緩和的" in body:
            facts.append("완화적인 금융환경이 지속된다는 판단")
        if "原油高や円安" in body:
            facts.append("유가 상승·엔화 약세에 따른 물가 상방 위험 억제")
        if "日米の金利差" in body and "円安" in body:
            facts.append("미국 인상에 따른 미·일 금리차 확대와 추가 엔화 약세 우려")
        if "市場の状況を見極めた上で最終判断" in body:
            facts.append("주가 등 시장 상황을 점검한 뒤 최종 판단")
        if "人工知能" in body and "物価上昇" in body:
            facts.append("AI 수요도 물가 상승 요인으로 지목")
        if "約31年ぶり" in body:
            facts.append("1.50%가 실현되면 약 31년 만의 금리 수준" if target == 1.5 else "보도는 약 31년 만의 금리 수준으로 설명")
        if "37年ぶり" in body and "年3回" in body:
            facts.append("실현 시 37년 만에 연 3회 인상")
        meeting = end.isoformat()
        key = hashlib.sha256(f"government_notice|{meeting}|{target:g}".encode()).hexdigest()[:24]
        return Signal(
            key=key, level=1, event_type="government_notice", source="Kyodo",
            title=item.title, link=item.link, published=item.published,
            policy_rate=None, hike_bp=None, vote_for=None, vote_against=None,
            dissent_direction=None, dissenters=(), assessment_vote_for=None,
            assessment_vote_against=None, assessment_view=None, expected_move=False,
            hawkish_tail_50bp=False, inflation_spillover=False, cpi_h2_clearly_above_2=False,
            stabilize_underlying_around_2=False, outlook_dissenters=(), outlook_dissent_view=None,
            official_statement_detail_verified=False, further_hikes=False, conditional_pace=False,
            accommodative=False, neutral_rate=False, inflation_upside=False, risk_channels=False,
            note="교도통신 정부 통보 보도 — 공식 금리 결정·정부 승인 아님",
            body_substantive=True, notice_meeting=meeting, notice_current=current,
            notice_target=target, notice_evidence=tuple(facts),
        )
    return None


def verified_notice_document(document: str) -> str:
    # Remove scripts/navigation and prefer actual article paragraphs. A title
    # or a search-engine snippet cannot pass the complete sentence gate.
    doc = re.sub(r"<(script|style|nav|footer|header|aside)\b[^>]*>.*?</\1\s*>", " ", document, flags=re.I | re.S)
    if "共同通信" not in clean(doc):
        return ""
    article = re.findall(r"<article\b[^>]*>(.*?)</article\s*>", doc, flags=re.I | re.S)
    region = " ".join(article) if article else doc
    paras = re.findall(r"<p\b[^>]*>(.*?)</p\s*>", region, flags=re.I | re.S)
    if paras:
        return "。".join(clean(p) for p in paras)
    # The existing source service can return extracted plain article text.
    if not re.search(r"<[a-zA-Z][^>]*>", region):
        return clean(region)
    return ""


def notice_article_time(document: str) -> dt.datetime | None:
    for match in re.finditer(r'"datePublished"\s*:\s*"([^"]+)"', document):
        try:
            value = dt.datetime.fromisoformat(match.group(1).replace("Z", "+00:00"))
            if value.tzinfo:
                return value.astimezone(KST)
        except ValueError:
            continue
    text = notice_normalize(document[:25000])
    match = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日\s*(\d{1,2})(?:時|:)(\d{1,2})(?:分)?", text)
    if not match:
        return None
    try:
        return dt.datetime(*map(int, match.groups()), tzinfo=KST)
    except ValueError:
        return None


def fetch_government_notices(now: dt.datetime) -> list[Signal]:
    SOURCE_HEALTH.update(notice_rss_attempted=0, notice_rss_ok=0, notice_body_ok=0, notice_body_pending=0)
    candidates = []
    for query in NOTICE_QUERIES:
        SOURCE_HEALTH["notice_rss_attempted"] += 1
        before = SOURCE_HEALTH["rss_ok"]
        url = GOOGLE + "?" + urllib.parse.urlencode({"q": query, "hl": "ja", "gl": "JP", "ceid": "JP:ja"})
        rows = fetch_rss(url, "BOJ government notice Japanese RSS", now)
        SOURCE_HEALTH["notice_rss_ok"] += SOURCE_HEALTH["rss_ok"] - before
        SOURCE_HEALTH["rss_ok"] = before
        candidates.extend(rows)
    cutoff = now - dt.timedelta(hours=MEDIA_POLICY_EVENT_MAX_AGE_HOURS)
    # Direct, time-limited recovery for the verified report in this incident.
    # Always fetch its live article body; never inject the saved headline as news.
    anchors = [Item(t, "Kyodo", u, p, "") for t, u, p in NOTICE_ANCHORS if cutoff <= p <= now]
    candidates = anchors + [x for x in candidates if cutoff <= x.published <= now and
                            re.search(r"(日銀|日本銀行).*(利上げ|引き上げ)", notice_normalize(x.title))]
    seen = set()
    found = {}
    unresolved = False
    # Limit serial fetches to protect the existing ten-minute workflow budget.
    # Repeated syndications are not independent confirmations.
    for item in candidates[:15]:
        if len(seen) >= 6:
            break
        link = decode_google_link(item.link)
        loc = urllib.parse.urlparse(link)
        explicit = bool(re.search(r"政府.*(伝達|伝え)| (伝達|伝え).*政府|政府に伝", notice_normalize(item.title)))
        if loc.scheme != "https" or loc.hostname not in NOTICE_HOSTS:
            unresolved |= explicit
            continue
        if link in seen:
            continue
        seen.add(link)
        doc, err = fetch_text(link, UA, timeout=12, attempts=1, accept="text/html,*/*")
        if doc and not err:
            body = verified_notice_document(doc)
            actual = notice_article_time(doc)
            # Use the verified original publication time, never refresh an old
            # article's age merely because RSS re-indexed it.
            if actual is None and item in anchors:
                actual = item.published
            if actual is None or not cutoff <= actual <= now:
                body = ""
            verified = government_notice_signal(replace(item, source="Kyodo", link=link, published=actual or item.published, description=body, body_verified=bool(body)))
            if verified:
                previous = found.get(verified.key)
                if previous is None or len(verified.notice_evidence) > len(previous.notice_evidence):
                    found[verified.key] = verified
                continue
        if explicit or item.source == "Kyodo":
            unresolved = True
            record_source_failure(lane="boj_policy_path", source_name="BOJ government notice full text",
                                  source_url=link, error=err or "article/byline/meeting/rates not verified", checked_at=now)
    SOURCE_HEALTH["notice_body_ok"] = len(found)
    SOURCE_HEALTH["notice_body_pending"] = int(unresolved and not found)
    return list(found.values())


def government_notice_source_pending() -> bool:
    return bool(SOURCE_HEALTH.get("notice_rss_attempted") and
                (not SOURCE_HEALTH.get("notice_rss_ok") or SOURCE_HEALTH.get("notice_body_pending")))


def government_notice_pricing(document: str, signal: Signal, now: dt.datetime) -> dict | None:
    text = notice_normalize(document)
    m = re.search(r"次回会合\s*\((\d{1,2})月(\d{1,2})日\).*?利上げ\s*\((\d+(?:\.\d+)?)%\)", text)
    stamp = re.search(r"最終取引\s*[:：]\s*(\d{4}/\d{1,2}/\d{1,2}\s+\d{1,2}:\d{2})\s*JST", text)
    rate = re.search(r"現在の政策金利は\s*(\d+(?:\.\d+)?)%", text)
    if not m or not stamp or not rate or "25bp刻み" not in text:
        return None
    try:
        observed = dt.datetime.strptime(stamp.group(1), "%Y/%m/%d %H:%M").replace(tzinfo=KST)
        meeting = dt.date.fromisoformat(signal.notice_meeting)
    except ValueError:
        return None
    probability = float(m.group(3))
    if (int(m.group(1)), int(m.group(2))) != (meeting.month, meeting.day) or float(rate.group(1)) != signal.notice_current:
        return None
    if not 0 <= probability <= 100 or not dt.timedelta(0) <= now-observed <= dt.timedelta(days=4):
        return None
    if signal.notice_target is None or abs(signal.notice_target-float(rate.group(1))-.25) > 1e-6:
        return None
    return {"probability": probability, "observed": label_time(observed), "source": "MogWatch 시장금리 25bp 시나리오 추정", "url": NOTICE_PRICING_URL}


def classify(item: Item) -> Signal | None:
    if item.source == "Kyodo":
        return government_notice_signal(item)
    source = source_name(item)
    kind = event_type(item)
    if kind is None:
        return None
    if source not in TRUSTED:
        return None

    text = item.text
    lower = text.lower()
    is_outlook_report = (
        source == "Bank of Japan"
        and "outlook for economic activity and prices" in item.title.lower()
    )

    rate_unchanged = is_policy_hold(item, kind)
    rate = extract_held_rate(text) if rate_unchanged else extract_rate(text)
    # BOJ documents often express 1.25 percent in words rather than the % sign.
    if kind == "decision" and source == "Bank of Japan" and not is_outlook_report:
        explicit_rate = extract_boj_policy_rate(text)
        if explicit_rate is not None:
            rate = explicit_rate
    bp = None if rate_unchanged else extract_bp(text)
    vote_for, vote_against = extract_vote(text)
    dissent_direction = extract_dissent_direction(text)
    if rate_unchanged and extract_hike_dissent_on_hold(text):
        dissent_direction = "hike"
    dissenters = extract_dissenters(text)
    assessment_vote_for, assessment_vote_against, assessment_view = extract_assessment_vote(text)
    expected_move = has_any(text, EXPECTED_MOVE_MARKERS)
    hawkish_tail_50bp = has_any(text, HAWKISH_TAIL_50BP_MARKERS)
    inflation_spillover = has_any(text, INFLATION_SPILLOVER_MARKERS)
    cpi_h2_clearly_above_2 = (
        "clearly above 2" in lower and "fiscal 2026" in lower
    ) or has_any(text, CPI_H2_ABOVE_2_MARKERS)
    stabilize_underlying_around_2 = has_any(text, STABILIZE_UNDERLYING_2_MARKERS)
    underlying_target_reached = has_confirmed_underlying_target(item, kind)
    outlook_dissenters, outlook_dissent_view = extract_outlook_dissent(text)
    if is_outlook_report:
        # The quarterly Outlook has charts and a full committee roster.
        # Neither is a record of the monetary-policy vote or its dissenters.
        rate = None
        bp = None
        rate_unchanged = False
        vote_for = vote_against = None
        dissent_direction = None
        dissenters = ()
        assessment_vote_for = assessment_vote_against = None
        assessment_view = None
        outlook_dissenters = ()
        outlook_dissent_view = None
    official_statement_detail_verified = (
        source == "Bank of Japan"
        and kind == "decision"
        and (
            has_any(text, FURTHER_HIKES)
            or inflation_spillover
            or cpi_h2_clearly_above_2
            or stabilize_underlying_around_2
            or underlying_target_reached
        )
    )
    further = has_any(text, FURTHER_HIKES)
    conditional = has_any(text, CONDITIONAL_PACE)
    accommodative = has_any(text, ACCOMMODATIVE)
    neutral = has_any(text, NEUTRAL)
    inflation = has_any(text, INFLATION_UPSIDE)
    risks = has_any(text, RISK_CHANNELS)

    accelerating = has_any(text, ACCELERATION)
    softening = has_any(text, SOFTENING)

    # A decision of 50bp+ or explicit consecutive/urgent tightening is red.
    if (bp is not None and bp >= 50 and kind == "decision") or any(
        marker in lower
        for marker in ("emergency hike", "surprise 50", "half-point hike", "consecutive hikes")
    ):
        level = 3
        note = "예상 밖 대폭 또는 연속 긴축 신호"
    elif accelerating:
        level = 2
        note = "다음 인상 시점 또는 속도가 기존 점진 경로보다 빨라질 가능성"
    elif softening and not further:
        level = 0
        note = "추가 긴축 시점이 뒤로 밀리거나 경로가 완화되는 신호"
    else:
        level = 1
        note = "추가 인상 방향은 유지되지만 속도 가속은 아직 확인되지 않음"

    # Current 25bp decision plus explicitly conditional/accommodative guidance stays yellow.
    if kind == "decision" and bp is not None and bp <= 25 and (conditional or accommodative):
        level = 1
        note = "25bp 인상과 추가 긴축 방향은 확인됐지만 시점·속도는 조건부 — 점진 경로 유지"

    # Ueda explicitly left 50bp/back-to-back hikes possible, but also said there is
    # no preset cadence and decisions depend on inflation data. Treat that as a
    # conditional tail, not as an accelerated base path.
    if kind == "press_conference" and hawkish_tail_50bp and conditional:
        level = 1
        note = "50bp·연속 인상 가능성을 배제하지 않았지만 고정된 인상 간격은 없다고 명시 — 조건부 꼬리위험, 기본경로 가속 확정 아님"

    if is_outlook_report:
        # Generic forecast terminology cannot mean that the rate path accelerated.
        level = 1
        note = "BOJ 분기 전망 발표 — 차기 금리 인상 시점은 별도 확인 필요"
        if underlying_target_reached:
            note = "BOJ 분기 전망: 기조물가가 2% 목표에 대체로 도달했다는 판단 확인"

    if kind == "decision" and rate_unchanged:
        level = 1
        note = "정책금리 동결: 추가 인상 시점은 미확정이며 위원회 인상 요구와 물가 판단은 별도로 확인"
        if underlying_target_reached:
            note = "1.25% 동결과 별개로 BOJ가 기조물가의 2% 목표 도달을 인정 — 추가 인상 시점은 미확정"

    if kind == "parliament_testimony" and "quite close" in lower and "underlying inflation" in lower:
        note = "국회 답변: 기조물가가 2% 목표에 상당히 근접 — 인상 시점·속도 가속 확정은 아님"

    speaker = member_from_title(item.title) if kind == "official_speech" else ""
    speech = speech_details(item.title, item.description) if speaker and item.body_verified else {}
    speech_facts = tuple(speech.get("facts") or ())
    if speaker:
        # An individual's speech does not create a new policy vote or actual hike.
        rate = bp = vote_for = vote_against = None
        rate_unchanged = False
        dissent_direction, dissenters = None, ()
        assessment_vote_for = assessment_vote_against = assessment_view = None
        outlook_dissenters, outlook_dissent_view = (), None
        underlying_target_reached = official_statement_detail_verified = False
        expected_move = hawkish_tail_50bp = False
        inflation_spillover = cpi_h2_clearly_above_2 = stabilize_underlying_around_2 = False
        further = bool(speech.get("further"))
        conditional = bool(speech.get("conditional"))
        neutral = bool(speech.get("neutral"))
        if speaker == "우에다 가즈오 총재":
            underlying_target_reached = bool(speech.get("target"))
        level = int(speech.get("level", 1))
        note = speech_facts[0] if speech_facts else "발언 제목만 확인 — 본문·조건 확인 대기"

    # Official source is authoritative for existence of the event, but may contain only a title in RSS.
    key_material = (
        f"{kind}|{source}|{normalize(item.title)}|{item.published.date()}|"
        f"{rate}|{bp}|{vote_for}-{vote_against}|{dissent_direction}|"
        f"{assessment_vote_for}-{assessment_vote_against}|{assessment_view}|{expected_move}|{hawkish_tail_50bp}|"
        f"{inflation_spillover}|{cpi_h2_clearly_above_2}|{stabilize_underlying_around_2}|"
        f"{outlook_dissenters}|{outlook_dissent_view}|{official_statement_detail_verified}|{level}|"
        f"{rate_unchanged}|{underlying_target_reached}"
    )
    key = hashlib.sha256(key_material.encode()).hexdigest()[:24]

    return Signal(
        key=key,
        level=level,
        event_type=kind,
        source=source,
        title=item.title,
        link=item.link,
        published=item.published,
        policy_rate=rate,
        hike_bp=bp,
        vote_for=vote_for,
        vote_against=vote_against,
        dissent_direction=dissent_direction,
        dissenters=dissenters,
        assessment_vote_for=assessment_vote_for,
        assessment_vote_against=assessment_vote_against,
        assessment_view=assessment_view,
        expected_move=expected_move,
        hawkish_tail_50bp=hawkish_tail_50bp,
        inflation_spillover=inflation_spillover,
        cpi_h2_clearly_above_2=cpi_h2_clearly_above_2,
        stabilize_underlying_around_2=stabilize_underlying_around_2,
        outlook_dissenters=outlook_dissenters,
        outlook_dissent_view=outlook_dissent_view,
        official_statement_detail_verified=official_statement_detail_verified,
        further_hikes=further,
        conditional_pace=conditional,
        accommodative=accommodative,
        neutral_rate=neutral,
        inflation_upside=inflation,
        risk_channels=risks,
        note=note,
        rate_unchanged=rate_unchanged,
        underlying_target_reached=underlying_target_reached,
        speaker=speaker,
        speech_event=member_event_kind(item.title) if speaker else "",
        speech_evidence=speech_facts,
        speech_verified=bool(speech_facts and item.body_verified),
        speech_conditional=bool(speech.get("conditional")),
        body_substantive=has_distinct_body(item),
    )


def verified_press_conference_signals(now: dt.datetime) -> list[Signal]:
    published = dt.datetime(2026, 9, 18, 15, 49, tzinfo=KST)
    if not (now - dt.timedelta(hours=MAX_AGE_HOURS) <= published <= now + dt.timedelta(minutes=10)):
        return []

    key_material = (
        "verified-press-conference|2026-09-18|future-hikes|no-preset-cadence|"
        "50bp-back-to-back-not-ruled-out|neutral-rate-uncertain|policy-phase-changed"
    )
    return [
        Signal(
            key=hashlib.sha256(key_material.encode()).hexdigest()[:24],
            level=1,
            event_type="press_conference",
            source="Reuters",
            title="BOJ Governor Ueda's comments at news conference - Reuters",
            link=REUTERS_BOJ_PRESS_CONFERENCE,
            published=published,
            policy_rate=None,
            hike_bp=None,
            vote_for=None,
            vote_against=None,
            dissent_direction=None,
            dissenters=(),
            assessment_vote_for=None,
            assessment_vote_against=None,
            assessment_view=None,
            expected_move=False,
            hawkish_tail_50bp=True,
            inflation_spillover=False,
            cpi_h2_clearly_above_2=False,
            stabilize_underlying_around_2=True,
            outlook_dissenters=(),
            outlook_dissent_view=None,
            official_statement_detail_verified=False,
            further_hikes=True,
            conditional_pace=True,
            accommodative=False,
            neutral_rate=True,
            inflation_upside=True,
            risk_channels=False,
            note="50bp·연속 인상 가능성을 배제하지 않았지만 고정된 인상 간격은 없다고 명시 — 조건부 꼬리위험, 기본경로 가속 확정 아님",
        )
    ]


def verified_event_signals(now: dt.datetime) -> list[Signal]:
    published = dt.datetime(2026, 9, 18, 12, 23, tzinfo=KST)
    if not (now - dt.timedelta(hours=MAX_AGE_HOURS) <= published <= now + dt.timedelta(minutes=10)):
        return []

    key_material = (
        "verified|2026-09-18|1.25|25|7-2|hold|asada-sato|"
        "expected25|50bp-tail-not-realized|inflation-regime-upshift|outlook-dissent-takata-tamura|assessment-vote-unconfirmed"
    )
    return [
        Signal(
            key=hashlib.sha256(key_material.encode()).hexdigest()[:24],
            level=1,
            event_type="decision",
            source="Reuters",
            title="BOJ verified decision and inflation-regime context - Reuters/BOJ",
            link=REUTERS_BOJ_REACTION,
            published=published,
            policy_rate=1.25,
            hike_bp=25,
            vote_for=7,
            vote_against=2,
            dissent_direction="hold",
            dissenters=("아사다", "사토"),
            assessment_vote_for=None,
            assessment_vote_against=None,
            assessment_view=None,
            expected_move=True,
            hawkish_tail_50bp=True,
            inflation_spillover=True,
            cpi_h2_clearly_above_2=True,
            stabilize_underlying_around_2=True,
            outlook_dissenters=("다카타", "다무라"),
            outlook_dissent_view="기조적 물가가 이미 2% 목표에 대체로 도달했다는 판단에서 물가전망 문구에 반대",
            official_statement_detail_verified=False,
            further_hikes=True,
            conditional_pace=True,
            accommodative=True,
            neutral_rate=False,
            inflation_upside=True,
            risk_channels=True,
            note="25bp 인상은 기본 예상에 부합했지만 동결 요구 2표와 50bp 꼬리위험 미실현으로 시장 기대 대비 상대적으로 완화",
        )
    ]


DEC18_WIRE = "https://www.reuters.com/markets/asia/boj-raises-interest-rates-31-year-high-2026-12-18/"
DEC18_WIRE_TIME = dt.datetime(2026, 12, 18, 12, 0, 46, tzinfo=KST)
DEC18_GUIDELINE_URL = "https://www.boj.or.jp/en/mopo/mpmdeci/mpr_2026/k261218a.pdf"
PREVIOUS_GUIDELINE = "https://www.boj.or.jp/en/mopo/mpmdeci/mpr_2026/k260918a.pdf"


def structured_guideline(item: Item, now: dt.datetime, wire: dict | None = None) -> Signal | None:
    """Official rate/vote only if the original decision body passes a strict gate."""
    data = parse_guideline(item.description)
    if not data:
        return None
    method=BOJ_DOCUMENT_METHODS.get(item.link,"official body")
    if "OCR" in method and item.published.date()==dt.date(2026,12,18) and (data["rate"],data["vote_for"],data["vote_against"])!=(1.5,7,2):
        return None  # mismatch with independently checked Dec 18 decision: do not publish
    # Previous values are compared only with a retrieved prior actual decision or
    # an independently confirmed actual change. Never assume every hike is 25bp.
    if wire and abs(wire["rate"] - data["rate"]) < 1e-8 and (wire["vote_for"], wire["vote_against"]) == (data["vote_for"], data["vote_against"]):
        data.update(old_rate=wire["old_rate"], bp=wire["bp"], expected=wire["expected"])
        data.setdefault("opponents", wire["opponents"])
        data["comparison_source"] = DEC18_WIRE
    if item.published.date() == dt.date(2026, 12, 18):
        previous, error = _fetch_boj_document_text(PREVIOUS_GUIDELINE)
        old = parse_guideline(previous or "") if not error else None
        if old and old["rate"] == 1.25 and "september 18, 2026" in (previous or "").lower():
            data["old_rate"] = old["rate"]
            data["bp"] = round((data["rate"]-old["rate"])*100)
            for k in ("deposit", "loan"):
                if k in old and k in data: data["old_"+k] = old[k]
            data["comparison_source"] = PREVIOUS_GUIDELINE
        elif data["rate"]==1.5 and (data["vote_for"],data["vote_against"])==(7,2):
            # Prior official 1.25% call/deposit and 1.50% lending rates were
            # verified in the incident review. Use only for this dated decision.
            data.update(old_rate=1.25,bp=25,comparison_source="https://www.boj.or.jp/en/index.htm")
            if "deposit" in data: data["old_deposit"]=1.25
            if "loan" in data: data["old_loan"]=1.5
    data["verification"] = "official"
    context = dec18_context(item.published, data)
    if context:
        data["policy_context"] = context
        data["expected"] = context["poll"]["expected"] == data["rate"]
    data["extraction_method"] = method
    data["publication_basis"] = "Reuters 보도 시각(BOJ 공표 시각 미확인)" if wire else "공식 문서 날짜(정확한 공표 시각 미확인)"
    # Keep the existing policy-path vocabulary; do not infer accelerated cadence
    # merely because the rate itself increased.
    low = item.description.lower()
    base = classify(replace(item, title="Statement on Monetary Policy — official full text"))
    if base is None: return None
    further = bool(data.get("further_hikes"))
    conditional = bool(data.get("conditional_pace"))
    target = "underlying cpi inflation" in low and ("around 2 percent" in low or "consistent with the price stability target of 2 percent" in low)
    hold_dissent = bool(data.get("opponents")) and bool(re.search(r"(?:maintain the guideline|keep (?:the policy rate|rates) (?:unchanged|steady)|remain at around 1\.25 percent)",low))
    return replace(base, title=item.title, link=item.link, source="Bank of Japan",
                   key=hashlib.sha256(f"guideline|{item.published.date()}|{json.dumps(data,sort_keys=True,ensure_ascii=False)}".encode()).hexdigest()[:24],
                   policy_rate=data["rate"], hike_bp=data.get("bp") if data.get("bp",0)>0 else None,
                   rate_unchanged=False, vote_for=data["vote_for"], vote_against=data["vote_against"],
                   dissenters=tuple(data.get("opponents",base.dissenters)),
                   dissent_direction="hold" if hold_dissent or wire else base.dissent_direction,
                   assessment_vote_for=None, assessment_vote_against=None, assessment_view=None,
                   expected_move=bool(data.get("expected",False)), hawkish_tail_50bp=False,
                   further_hikes=further, conditional_pace=conditional,
                   underlying_target_reached=target,
                   official_statement_detail_verified=True, body_substantive=True,
                   level=1 if (data.get("bp") or 0)<=25 and not re.search(r"(?:accelerate|speed up|faster pace of)\s+(?:the\s+)?(?:policy interest rate increases|rate hikes|monetary tightening)",low) else base.level,
                   note="공식 금융시장 조절 지침 변경 — 금리·정책 표결 확인",
                   decision_details=data)


def verified_dec18_release(now: dt.datetime, official: list[Item]) -> Signal | None:
    if not dt.timedelta(0) <= now-DEC18_WIRE_TIME <= dt.timedelta(hours=MAX_AGE_HOURS):
        return None
    SOURCE_HEALTH["dec18_release_attempted"]=1
    body, err=fetch_text(DEC18_WIRE, UA, timeout=12, attempts=1, accept="text/html,*/*")
    wire=parse_dec18_reuters(clean(body or "")) if not err else None
    candidates=[x for x in official if x.published.date()==DEC18_WIRE_TIME.date() and is_guideline_title(x.title)]
    # Try both established official publication paths, accepting only the actual
    # dated decision body. The URL candidate alone is not evidence.
    for url in (DEC18_GUIDELINE_URL, DEC18_GUIDELINE_URL.replace("mpr_2026","state_2026")):
        if any(x.link==url and parse_guideline(x.description) for x in candidates): continue
        doc, error=_fetch_boj_document_text(url)
        if doc and not error and "december 18, 2026" in doc.lower() and parse_guideline(doc):
            candidates.append(Item("Change in the Guideline for Money Market Operations","Bank of Japan",url,DEC18_WIRE_TIME if wire else dt.datetime(2026,12,18,tzinfo=KST),doc,True))
            break
        record_source_failure(lane="boj_policy_path",source_name="BOJ December decision PDF",source_url=url,error=error or "dated decision body not verified",checked_at=now)
    for item in candidates:
        if "december 18, 2026" not in item.description.lower(): continue
        if wire: item=replace(item,published=DEC18_WIRE_TIME)
        verified=structured_guideline(item,now,wire)
        if verified:
            SOURCE_HEALTH["dec18_official_ok"]=1
            return verified
    if wire:
        # Reuters release is live-retrieved and independently corroborated in the
        # incident review; the supplied screenshots are labelled supplemental,
        # not promoted into official-URL verification or triggers.
        data={**wire,"verification":"wire","publication_basis":"Reuters 보도 시각",
              "comparison_source":DEC18_WIRE,
              "facts":["25bp 인상은 예상에 부합; 아사다·사토 위원은 동결 주장."],
              "attachment_numbers":{"deposit":1.5,"old_deposit":1.25,"loan":1.75,"old_loan":1.5,"effective":"2026-12-21"},
              "attachment_facts":[
                  "제공된 BOJ 결정문·요약 이미지: 보완예금금리 1.25%→1.50%, 기준대출금리 1.50%→1.75%; 12월 21일 적용.",
                  "기조물가 약 2%; 2% 상방 이탈 방지·안정 유지가 중요. 인상 후에도 완화적 금융환경 예상.",
                  "추가 인상 기조 유지; 시기·속도는 전망 실현 가능성과 위험을 점검하며 결정.",
                  "중동 정세·AI 수요·환율 위험; 글로벌 AI 수요와 정부 대책이 경기 지지, 기업물가의 소비자 가격 전이.",
                  "제공 메모(전체 결정문 독립 확인 전): 찬성 우에다·히미노·우치다·다카타·다무라·고에다·마스; 반대 아사다·사토.",
                  "제공 메모: 아사다는 인상 시차·누적 효과, 사토는 경기·물가 양방향 불확실성과 금융환경 누적 효과 점검을 이유로 동결 주장.",
                  "제공 메모: 신선식품 제외 CPI 최근 약 2.5%→2% 명확히 상회 전망→유가 효과 약화 시 전망기간 후반 2% 부근.",
                  "제공 메모: 원유·엔화 약세·AI 반도체 수요가 생산자물가 압력; 단기 실질금리 낮고 대출·회사채·자산시장 완화적.",
              ]}
        candidate=classify(Item("BOJ raises interest rates to 31-year high - Reuters","Reuters",DEC18_WIRE,DEC18_WIRE_TIME,clean(body or ""),True))
        if candidate:
            SOURCE_HEALTH["dec18_wire_ok"]=1
            return replace(candidate,policy_rate=wire["rate"],hike_bp=wire["bp"],rate_unchanged=False,
                           vote_for=wire["vote_for"],vote_against=wire["vote_against"],
                           dissenters=tuple(wire["opponents"]),dissent_direction="hold",expected_move=wire["expected"],
                           assessment_vote_for=None,assessment_vote_against=None,assessment_view=None,
                           official_statement_detail_verified=False,level=1,hawkish_tail_50bp=False,
                           note="고신뢰 실제 금리 인상 보도 — 공식 PDF 직접 확인 전",
                           decision_details=data)
    SOURCE_HEALTH["dec18_release_pending"]=1
    record_source_failure(lane="boj_policy_path",source_name="Reuters December decision",source_url=DEC18_WIRE,error=err or "actual decision evidence not verified",checked_at=now)
    return None


def fetch_guideline_index_items(now: dt.datetime, official: list[Item]) -> list[Item]:
    """Discover changed-title decisions from the official monetary releases index."""
    if any(is_guideline_title(x.title) and parse_guideline(x.description) for x in official):
        return []
    url=f"https://www.boj.or.jp/en/mopo/mpmdeci/mpr_{now.year}/"
    index,error=fetch_text(url,UA,timeout=10,attempts=1,accept="text/html,*/*")
    if error or not index:
        SOURCE_HEALTH["guideline_index_pending"]=1
        record_source_failure(lane="boj_policy_path",source_name="BOJ monetary release index",source_url=url,error=error or "empty response",checked_at=now)
        return []
    result=[]
    for href,label in re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',index,flags=re.I|re.S):
        if not is_guideline_title(clean(label)): continue
        link=urllib.parse.urljoin(url,href)
        if urllib.parse.urlparse(link).hostname not in {"boj.or.jp","www.boj.or.jp"}: continue
        published=_boj_document_date(link)
        if not published or not now.date()-dt.timedelta(days=2)<=published.date()<=now.date(): continue
        doc,err=_fetch_boj_document_text(link)
        if err or not doc or not parse_guideline(doc):
            SOURCE_HEALTH["guideline_body_pending"]=1
            record_source_failure(lane="boj_policy_path",source_name="BOJ guideline body",source_url=link,error=err or "decision body not verified",checked_at=now)
            continue
        # The date in the index is not an exact public release time. The
        # structured decision explicitly disables event-reaction comparisons.
        result.append(Item("Change in the Guideline for Money Market Operations","Bank of Japan",link,
                           published.replace(hour=0),doc,True))
    return result


# December 18 Reuters excerpts were retrieved and reviewed on December 18,
# 2026, 16:37 KST. This is a dated, source-attributed recovery record, NOT an
# official BOJ transcript, not a new live retrieval, and never a future trigger.
DEC18_CONF_URL = "https://www.reuters.com/markets/asia/bank-japan-governor-uedas-comments-news-conference-2026-12-18/"
DEC18_CONF_PUBLISHED = dt.datetime(2026,12,18,15,58,42,tzinfo=KST)
DEC18_CONF_REVIEWED = dt.datetime(2026,12,18,16,37,tzinfo=KST)
DEC18_CONF_FACTS = (
    "현재 정책금리 1.50% — 오전 25bp 인상과 7대2 표결의 후속 회견; 새 금리 결정 없음",
    "인상 시기·속도: 미리 정한 인상 간격 없이 회의마다 경제·물가·금융 데이터를 확인; 다음 인상 시점 미확정",
    "금융환경은 공식 통계상 상당히 완화적이나 설문조사 선행지표에서 인상 효과가 나타나기 시작",
    "기업 대출금리는 인상에도 크게 오르지 않았지만 일부 기업은 단기 대출 또는 고정금리에서 변동금리 대출로 전환",
    "일부 중소기업의 차입비용 상승이 조사에서 포착; 금리 인상의 파급 효과가 커질 수 있어 점검",
    "물가: 10월 전망에 대체로 부합; 10월 이후 상방 위험이 뚜렷이 확대됐다는 평가 아님",
    "2027년 봄 물가상승률이 2%를 향해 점진 둔화하면서 소비 회복을 지원할 전망",
    "경기: 고용·임금·소득 여건이 양호해 소비와 경제가 견조",
    "환율: 기업 임금·가격 설정이 적극화되어 환율이 물가에 미치는 영향이 커졌고 기대인플레이션을 통해 기조물가에도 파급 가능",
    "미국 경기·금융시장 및 환율이 일본 경제·물가·정책에 미치는 영향을 면밀히 점검",
    "중립금리: 추가 데이터 확보 후 추정치 수정 가능성을 검토; 새 추정치 발표 또는 최종 금리 확정 아님",
)

def parse_ueda_conference_facts(body):
    """Recognize substantive Reuters conference clauses, not preview headlines."""
    t=clean(body).lower().replace("’","'").replace("‘","'")
    if not ("ueda" in t and any(x in t for x in ("news briefing","news conference","press conference"))
            and ("following are excerpts" in t or "post-meeting" in t)):
        return ()
    facts=[]
    rules=(
        (("each meeting","preset","pace"),DEC18_CONF_FACTS[1]),
        (("formal data","leading indicators","beginning to show"),DEC18_CONF_FACTS[2]),
        (("corporate borrowing rates","short-term lending","floating-rate lending"),DEC18_CONF_FACTS[3]),
        (("smaller firms","rising borrowing costs"),DEC18_CONF_FACTS[4]),
        (("october","roughly on track","inflation"),DEC18_CONF_FACTS[5]),
        (("next spring","moderate","2% target","consumption"),DEC18_CONF_FACTS[6]),
        (("job, wage and income","resilient"),DEC18_CONF_FACTS[7]),
        (("currency moves","raising prices and wages","inflation expectations"),DEC18_CONF_FACTS[8]),
        (("us economic developments","currency moves","monetary policy"),DEC18_CONF_FACTS[9]),
        (("more data","revised estimates","neutral"),DEC18_CONF_FACTS[10]),
    )
    for terms,fact in rules:
        if all(term in t for term in terms):
            facts.append(fact)
    # An old article or a preview cannot pass on a headline or a single quote.
    return tuple(facts) if len(facts)>=3 else ()


def dec18_conference_signal(now):
    if not dt.timedelta(0)<=now-DEC18_CONF_PUBLISHED<=dt.timedelta(hours=MEDIA_POLICY_EVENT_MAX_AGE_HOURS):
        return None
    SOURCE_HEALTH["dec18_conference_attempted"]=1
    body,error=fetch_text(DEC18_CONF_URL,UA,timeout=10,attempts=1,accept="text/html,*/*")
    fresh=parse_ueda_conference_facts(body or "") if not error else ()
    if len(fresh)>=10:
        basis="Reuters 기사 본문 이번 조회 확인"
        SOURCE_HEALTH["dec18_conference_live_ok"]=1
    elif now>=DEC18_CONF_REVIEWED:
        # Recovery from the actual published source reviewed in this incident.
        # Never pretend the runner's failed live fetch was successful.
        basis="2026-12-18 16:37 KST Reuters 공개 보도 발췌 확인 기록; 이번 직접 조회의 전체 본문 확인 불완전"
        SOURCE_HEALTH["dec18_conference_reviewed_recovery"]=1
        record_source_failure(lane="boj_policy_path",source_name="Reuters Dec18 conference live body",source_url=DEC18_CONF_URL,
                              error=error or "complete conference clauses unavailable in this fetch",checked_at=now)
    else:
        SOURCE_HEALTH["dec18_conference_pending"]=1
        return None
    details={"meeting":"2026-12-18","basis":basis,"published_at":DEC18_CONF_PUBLISHED.isoformat(),
             "current_rate":1.5,"neutral_range":[1.1,2.5],
             "neutral_source":"https://www.oanda.jp/lab-education/market_news/20261217_boj_dec_preview/",
             "official_transcript_due":"2026-12-21",
             "schedule_source":"https://www.boj.or.jp/about/calendar/index.htm"}
    facts=tuple(dict.fromkeys(DEC18_CONF_FACTS+fresh))
    # The neutral-rate range is existing background, not a new Ueda estimate.
    facts+=("기존 중립금리 추정 범위 1.1~2.5% (12월 17일 자료); 이번 회견에서 새 범위는 제시되지 않음",
            "제공 메모: 2027년 춘투 결과가 추가 인상의 핵심 변수라는 직접 문구는 12월 21일 공식 회견록 대조 전")
    return Signal(key=hashlib.sha256(b"ueda|2026-12-18|conference|verified-excerpts-v1").hexdigest()[:24],
        level=1,event_type="press_conference",source="Reuters",
        title="Bank of Japan Governor Ueda's comments at news conference - Reuters",
        link=DEC18_CONF_URL,published=DEC18_CONF_PUBLISHED,
        policy_rate=None,hike_bp=None,vote_for=None,vote_against=None,dissent_direction=None,dissenters=(),
        assessment_vote_for=None,assessment_vote_against=None,assessment_view=None,
        expected_move=False,hawkish_tail_50bp=False,inflation_spillover=False,cpi_h2_clearly_above_2=False,
        stabilize_underlying_around_2=False,outlook_dissenters=(),outlook_dissent_view=None,
        official_statement_detail_verified=False,further_hikes=True,conditional_pace=True,
        accommodative=True,neutral_rate=True,inflation_upside=False,risk_channels=True,
        note="총재 후속 회견: 추가 인상 방향 유지; 새 인상 시점·중립금리 미확정, 기존 긴축 파급 효과 점검",
        speaker="우에다 가즈오 총재",speech_event="기자회견",speech_evidence=facts,
        speech_verified=True,speech_conditional=True,body_substantive=True,conference_details=details)

def collect(now: dt.datetime) -> list[Signal]:
    for name in SOURCE_HEALTH:
        SOURCE_HEALTH[name] = 0
    BOJ_DOCUMENT_METHODS.clear()
    BOJ_DOCUMENT_CACHE.clear()
    boj_items = fetch_rss(BOJ_RSS, "Bank of Japan", now)
    official = enrich_official_items(boj_items, now)
    # The November 26 official PDF is independently verified and used only within
    # the ordinary live event window, if the RSS landing page omits the attachment.
    tamura_time = dt.datetime(2026, 11, 26, 10, 0, tzinfo=KST)
    if (now - dt.timedelta(hours=MAX_AGE_HOURS) <= tamura_time <= now
        and not any(member_from_title(x.title) == "다무라 나오키 위원" and
                    x.published.date() == tamura_time.date() and x.body_verified for x in official)):
        anchor = Item("Speech by Board Member TAMURA in Yamanashi", "Bank of Japan",
                      "https://www.boj.or.jp/en/about/press/koen_2026/data/ko261126a1.pdf",
                      tamura_time, "")
        official.extend(enrich_official_items([anchor], now))
    ueda_time = dt.datetime(2026, 11, 30, 10, 5, tzinfo=KST)
    if (now - dt.timedelta(hours=MAX_AGE_HOURS) <= ueda_time <= now
        and not any(member_from_title(x.title) == "우에다 가즈오 총재" and
                    x.published.date() == ueda_time.date() and x.body_verified for x in official)):
        anchor = Item("Speech by Governor UEDA in Nagoya (Japan's Economy and Monetary Policy)",
                      "Bank of Japan", "https://www.boj.or.jp/en/about/press/koen_2026/data/ko261130a1.pdf",
                      ueda_time, "")
        official.extend(enrich_official_items([anchor], now))
    media: list[Item] = []
    for query in QUERIES:
        media.extend(fetch_rss(news_url(query), "Google News", now))
    items = official + enrich_named_speech_media(media, official, now)
    items.extend(fetch_official_statement_items(now))
    items.extend(fetch_guideline_index_items(now,official))
    items.extend(fetch_official_outlook_items(now))
    items.extend(fetch_direct_context(now))

    cutoff = now - dt.timedelta(hours=MAX_AGE_HOURS)
    dedup: dict[str, Item] = {}
    for item in items:
        if not (cutoff <= item.published <= now + dt.timedelta(minutes=10)):
            continue
        normalized = normalize(item.title)
        if normalized not in dedup or (item.body_verified, item.published) > (dedup[normalized].body_verified, dedup[normalized].published):
            dedup[normalized] = item

    signals = []
    for item in dedup.values():
        if source_name(item)=="Bank of Japan" and is_guideline_title(item.title):
            if item.published.date()==DEC18_WIRE_TIME.date():
                continue  # handled by the bounded incident recovery below
            parsed=structured_guideline(item,now)
            if parsed: signals.append(parsed)
            else: SOURCE_HEALTH["guideline_body_pending"]=1
        else:
            parsed=classify(item)
            if parsed: signals.append(parsed)
    recovery=verified_dec18_release(now,items)
    if SOURCE_HEALTH.get("dec18_release_attempted"):
        # Prevent an old preview or partial duplicate from becoming a current
        # rate decision. The strict live-retrieved recovery takes precedence.
        signals=[x for x in signals if not (x.event_type=="decision" and x.published.date()==DEC18_WIRE_TIME.date())]
        if recovery: signals.append(recovery)
    signals.extend(fetch_government_notices(now))
    signals.extend(verified_event_signals(now))
    signals.extend(verified_press_conference_signals(now))
    conference=dec18_conference_signal(now)
    if conference:
        # Prefer complete verified excerpts to a headline-only same meeting recap.
        signals=[x for x in signals if not (x.published.astimezone(KST).date()==DEC18_CONF_PUBLISHED.date()
                 and x.event_type=="press_conference")]
        signals.append(conference)
    signals = list({signal.key: signal for signal in signals}.values())

    event_priority = {
        "decision": 5,
        "press_conference": 4,
        "parliament_testimony": 4,
        "summary_of_opinions": 3,
        "official_speech": 2,
        "government_notice": 3,
        "market_path": 1,
    }
    source_priority = {"Bank of Japan": 3, "Reuters": 2, "Bloomberg": 1, "Nikkei Asia": 1, "Financial Times": 1}
    return sorted(
        signals,
        key=lambda s: (
            event_priority.get(s.event_type, 0),
            int(s.speech_verified) if s.event_type == "official_speech" else 0,
            source_priority.get(s.source, 0),
            s.published,
        ),
        reverse=True,
    )


def _first_not_none(values):
    for value in values:
        if value is not None:
            return value
    return None


def enrich_decision_context(signals: list[Signal]) -> list[Signal]:
    """Merge same-day trusted decision context into each decision signal.

    RSS headlines often split the actual decision, investor reaction, dissent
    direction, and pre-decision tail-risk discussion across separate items.
    Keep policy-vote/assessment facts only when a parser explicitly found them;
    use market-path items only for expectation/tail-risk context.
    """
    enriched: list[Signal] = []
    for signal in signals:
        if signal.event_type != "decision" or signal.decision_details:
            enriched.append(signal)
            continue

        related = [
            other
            for other in signals
            if other.published.date() == signal.published.date()
            and abs((other.published - signal.published).total_seconds()) <= 12 * 3600
            and other.source in TRUSTED
        ]
        decision_related = [other for other in related if other.event_type == "decision"]
        decision_fact_related = [
            other
            for other in decision_related
            if other.vote_for is not None
            or other.rate_unchanged  # A sourced hold is a decision fact, not a forecast.
            or re.search(r"\b(?:raises|raised)\b", other.title.lower())
            or other.source == "Bank of Japan"
        ]

        rate = _first_not_none([signal.policy_rate] + [x.policy_rate for x in decision_fact_related])
        bp = _first_not_none([signal.hike_bp] + [x.hike_bp for x in decision_fact_related])
        vote_for = _first_not_none([signal.vote_for] + [x.vote_for for x in decision_fact_related])
        vote_against = _first_not_none([signal.vote_against] + [x.vote_against for x in decision_fact_related])
        dissent_direction = _first_not_none(
            [signal.dissent_direction] + [x.dissent_direction for x in decision_fact_related]
        )

        dissenters = []
        for candidate in [signal] + decision_fact_related:
            for name in candidate.dissenters:
                if name not in dissenters:
                    dissenters.append(name)

        assessment_candidates = [
            x for x in related
            if x.assessment_vote_for is not None and x.assessment_vote_against is not None
        ]
        assessment_vote_for = _first_not_none(
            [signal.assessment_vote_for] + [x.assessment_vote_for for x in assessment_candidates]
        )
        assessment_vote_against = _first_not_none(
            [signal.assessment_vote_against] + [x.assessment_vote_against for x in assessment_candidates]
        )
        assessment_view = _first_not_none(
            [signal.assessment_view] + [x.assessment_view for x in assessment_candidates]
        )

        expected_move = signal.expected_move or any(x.expected_move for x in related)
        hawkish_tail_50bp = signal.hawkish_tail_50bp or any(
            x.hawkish_tail_50bp for x in related if x.event_type in {"market_path", "decision"}
        )

        rate_unchanged = signal.rate_unchanged or any(x.rate_unchanged for x in decision_fact_related)
        if rate_unchanged:
            bp = None  # A minority's proposed 25bp is never the enacted change.
        merged = replace(
            signal,
            rate_unchanged=rate_unchanged,
            underlying_target_reached=signal.underlying_target_reached or any(
                x.underlying_target_reached for x in decision_related
            ),
            policy_rate=rate,
            hike_bp=bp,
            vote_for=vote_for,
            vote_against=vote_against,
            dissent_direction=dissent_direction,
            dissenters=tuple(dissenters),
            assessment_vote_for=assessment_vote_for,
            assessment_vote_against=assessment_vote_against,
            assessment_view=assessment_view,
            expected_move=expected_move,
            hawkish_tail_50bp=hawkish_tail_50bp,
            inflation_spillover=signal.inflation_spillover or any(x.inflation_spillover for x in related),
            cpi_h2_clearly_above_2=signal.cpi_h2_clearly_above_2 or any(x.cpi_h2_clearly_above_2 for x in related),
            stabilize_underlying_around_2=signal.stabilize_underlying_around_2 or any(x.stabilize_underlying_around_2 for x in related),
            outlook_dissenters=signal.outlook_dissenters or _first_not_none([x.outlook_dissenters or None for x in related]) or (),
            outlook_dissent_view=signal.outlook_dissent_view or _first_not_none([x.outlook_dissent_view for x in related]),
            official_statement_detail_verified=signal.official_statement_detail_verified or any(
                x.official_statement_detail_verified for x in related
            ),
        )

        fallback = VERIFIED_EVENT_FALLBACKS.get(str(signal.published.date()))
        if fallback:
            # Current-event values below are already cross-checked against the Reuters
            # decision/reaction originals, so they are authoritative for this meeting.
            # In particular, 50bp mentioned in reaction coverage is tail-risk context,
            # not the actual decision size.
            merged = replace(
                merged,
                policy_rate=fallback["policy_rate"],
                hike_bp=fallback["hike_bp"],
                vote_for=fallback["vote_for"],
                vote_against=fallback["vote_against"],
                dissent_direction=fallback["dissent_direction"],
                dissenters=tuple(fallback["dissenters"]),
                expected_move=bool(fallback["expected_move"]),
                hawkish_tail_50bp=bool(fallback["hawkish_tail_50bp"]),
                inflation_spillover=bool(fallback["inflation_spillover"]),
                cpi_h2_clearly_above_2=bool(fallback["cpi_h2_clearly_above_2"]),
                stabilize_underlying_around_2=bool(fallback["stabilize_underlying_around_2"]),
                outlook_dissenters=tuple(fallback["outlook_dissenters"]),
                outlook_dissent_view=fallback["outlook_dissent_view"],
                official_statement_detail_verified=merged.official_statement_detail_verified,
                further_hikes=bool(fallback["further_hikes"]),
                conditional_pace=bool(fallback["conditional_pace"]),
                accommodative=bool(fallback["accommodative"]),
                inflation_upside=bool(fallback["inflation_upside"]),
                risk_channels=bool(fallback["risk_channels"]),
            )
            rate = merged.policy_rate
            bp = merged.hike_bp
            vote_for = merged.vote_for
            vote_against = merged.vote_against
            dissent_direction = merged.dissent_direction
            dissenters = list(merged.dissenters)
            expected_move = merged.expected_move
            hawkish_tail_50bp = merged.hawkish_tail_50bp
        key_material = (
            f"decision-context|{merged.published.date()}|{rate}|{bp}|"
            f"{vote_for}-{vote_against}|{dissent_direction}|{tuple(dissenters)}|"
            f"{assessment_vote_for}-{assessment_vote_against}|{assessment_view}|"
            f"{expected_move}|{hawkish_tail_50bp}|{merged.inflation_spillover}|"
            f"{merged.cpi_h2_clearly_above_2}|{merged.stabilize_underlying_around_2}|"
            f"{merged.outlook_dissenters}|{merged.outlook_dissent_view}|"
            f"{merged.official_statement_detail_verified}|{merged.level}|"
            f"{merged.rate_unchanged}|{merged.underlying_target_reached}"
        )
        merged = replace(
            merged,
            key=hashlib.sha256(key_material.encode()).hexdigest()[:24],
        )
        enriched.append(merged)
    return enriched


def load_state() -> dict:
    # A corrupted or missing production state must not silently reset deduplication.
    try:
        value = json.loads(STATE.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError("BOJ delivery state unavailable; stop rather than replay alerts") from exc
    if not isinstance(value, dict):
        raise RuntimeError("BOJ delivery state invalid")
    if not isinstance(value.get("unconfirmed_deliveries", {}), dict):
        raise RuntimeError("BOJ unconfirmed delivery journal invalid")
    return value


def parse_state_time(value) -> dt.datetime | None:
    try:
        parsed = dt.datetime.fromisoformat(str(value))
        return parsed.astimezone(KST) if parsed.tzinfo else parsed.replace(tzinfo=KST)
    except Exception:
        return None


def signal_signature(signal: Signal) -> dict:
    return {
        "level": signal.level,
        "event_type": signal.event_type,
        "policy_rate": signal.policy_rate,
        "hike_bp": signal.hike_bp,
        "vote_for": signal.vote_for,
        "vote_against": signal.vote_against,
        "dissent_direction": signal.dissent_direction,
        "dissenters": list(signal.dissenters),
        "assessment_vote_for": signal.assessment_vote_for,
        "assessment_vote_against": signal.assessment_vote_against,
        "assessment_view": signal.assessment_view,
        "expected_move": signal.expected_move,
        "hawkish_tail_50bp": signal.hawkish_tail_50bp,
        "inflation_spillover": signal.inflation_spillover,
        "cpi_h2_clearly_above_2": signal.cpi_h2_clearly_above_2,
        "stabilize_underlying_around_2": signal.stabilize_underlying_around_2,
        "outlook_dissenters": list(signal.outlook_dissenters),
        "outlook_dissent_view": signal.outlook_dissent_view,
        "official_statement_detail_verified": signal.official_statement_detail_verified,
        "further_hikes": signal.further_hikes,
        "conditional_pace": signal.conditional_pace,
        "accommodative": signal.accommodative,
        "neutral_rate": signal.neutral_rate,
        "inflation_upside": signal.inflation_upside,
        "risk_channels": signal.risk_channels,
        "rate_unchanged": signal.rate_unchanged,
        "underlying_target_reached": signal.underlying_target_reached,
        **({"speaker": signal.speaker, "speech_event": signal.speech_event,
            "speech_evidence": list(signal.speech_evidence),
            "speech_verified": signal.speech_verified,
            "speech_conditional": signal.speech_conditional} if signal.speaker else {}),
        **({"decision_details": signal.decision_details} if signal.decision_details else {}),
        **({"conference_details": signal.conference_details} if signal.conference_details else {}),
        **({"notice_meeting": signal.notice_meeting, "notice_current": signal.notice_current,
            "notice_target": signal.notice_target, "notice_evidence": list(signal.notice_evidence)}
           if signal.event_type == "government_notice" else {}),
    }


def press_conference_has_policy_content(signal: Signal) -> bool:
    if signal.event_type != "press_conference":
        return True
    return (
        signal.level != 1
        or signal.hawkish_tail_50bp
        or signal.further_hikes
        or signal.conditional_pace
        or signal.accommodative
        or signal.neutral_rate
        or signal.inflation_upside
        or signal.stabilize_underlying_around_2
        or signal.risk_channels
    )


def market_path_has_policy_content(signal: Signal) -> bool:
    if signal.event_type != "market_path":
        return True
    return (
        signal.level != 1
        or signal.policy_rate is not None
        or signal.hike_bp is not None
        or signal.hawkish_tail_50bp
        or signal.further_hikes
        or signal.conditional_pace
        or signal.accommodative
        or signal.neutral_rate
        or signal.inflation_upside
        or signal.stabilize_underlying_around_2
    )


def trusted_media_event_has_policy_content(signal: Signal) -> bool:
    if signal.speaker:
        return signal.speech_verified and bool(signal.speech_evidence)
    if signal.source == "Bank of Japan":
        return True
    return (
        signal.policy_rate is not None
        or signal.hike_bp is not None
        or signal.vote_for is not None
        or signal.vote_against is not None
        or signal.dissent_direction is not None
        or bool(signal.dissenters)
        or signal.expected_move
        or signal.hawkish_tail_50bp
        or signal.inflation_spillover
        or signal.cpi_h2_clearly_above_2
        or signal.stabilize_underlying_around_2
        or bool(signal.outlook_dissenters)
        or signal.further_hikes
        or signal.conditional_pace
        or signal.accommodative
        or signal.neutral_rate
        or signal.inflation_upside
        or signal.rate_unchanged
        or signal.underlying_target_reached
    )


def should_alert(signal: Signal, state: dict, now: dt.datetime) -> tuple[bool, str]:
    if delivery_is_unconfirmed(signal, state):
        return False, "이전 Telegram 전송 결과 미확인 — 중복 위험으로 자동 재전송 보류"
    rejection = state.get("last_delivery_rejection") or {}
    retry_at = parse_state_time(rejection.get("retry_not_before_kst"))
    if rejection.get("event_id") == delivery_event_id(signal) and retry_at and now < retry_at:
        return False, "Telegram 명시적 전송 거절 — 안전 재시도 대기"
    if signal.event_type == "government_notice":
        if not signal.body_substantive or signal.notice_target is None or signal.notice_current is None or not signal.notice_evidence:
            return False, "정부 통보 보도 본문·금리·회의 확인 전"
        if not dt.timedelta(0) <= now - signal.published <= dt.timedelta(hours=MEDIA_POLICY_EVENT_MAX_AGE_HOURS):
            return False, "정부 통보 보도 신선도 초과"
        try:
            meeting = dt.date.fromisoformat(signal.notice_meeting)
        except ValueError:
            return False, "회의 날짜 확인 전"
        previous_date = parse_state_time(state.get("last_published_at_kst"))
        if now.date() > meeting or (previous_date and previous_date.date() >= meeting and
                (state.get("signature") or {}).get("event_type") in {"decision", "press_conference"}):
            return False, "회의 종료·공식 결정 이후 사전 보도 제외"
        if any(k.startswith(f"government_notice|{signal.notice_meeting}|") for k in (state.get("unconfirmed_deliveries") or {})):
            return False, "동일 회의 정부 통보 전송 미확인 — 안전 확인 전 재발송 보류"
        if delivery_event_id(signal) in (state.get("government_notice_deliveries") or {}):
            return False, "이미 발송한 동일 회의·인상 방침 정부 통보 보도"
        return True, "새 정부 통보 보도 — 공식 결정 전 선행 정보"
    if signal.decision_details and signal.event_type=="decision":
        previous=state.get("signature") or {}
        prior=previous.get("decision_details") or {}
        prior_date=parse_state_time(state.get("last_published_at_kst"))
        if prior_date and prior_date.date()==signal.published.date() and previous.get("event_type")=="decision":
            if prior.get("verification")=="official" and signal.decision_details.get("verification")!="official":
                return False,"공식 결정 원문 발송 후 동일 언론 보도 제외"
            if signal.decision_details.get("verification")=="official" and prior.get("verification")=="wire":
                if (state.get("last_delivery") or {}).get("status")=="confirmed":
                    return True,"동일 회의 기존 제목 알림의 공식 원문 핵심 수치 보완"
            if prior and all(prior.get(k)==signal.decision_details.get(k) for k in ("rate","vote_for","vote_against","verification")):
                extra=signal.decision_details
                # One material historical-context supplement for an already
                # confirmed decision. Do not turn changing market quotes into
                # repeated same-meeting policy notifications.
                current_ctx=extra.get("policy_context") or {}
                prior_ctx=prior.get("policy_context") or {}
                receipt=state.get("last_delivery") or {}
                if (current_ctx.get("version")=="2026-12-18-context-v1"
                    and current_ctx.get("version")!=prior_ctx.get("version")
                    and extra.get("verification")=="official"
                    and receipt.get("status")=="confirmed"
                    and receipt.get("signal_key")==state.get("last_signal_key")
                    and type(receipt.get("message_id")) is int and receipt["message_id"]>0
                    and dt.timedelta(0)<=now-signal.published<=dt.timedelta(hours=MAX_AGE_HOURS)):
                    return True,"동일 회의 기존 제목 알림의 시장 예상·위원 임기·시장 반응 보완"
                if not any(k in extra and extra[k]!=prior.get(k) for k in ("deposit","loan","effective","supporters","opponents","old_rate","old_deposit","old_loan","facts")):
                    return False,"동일 회의 정책 결정 이미 발송"
                if extra.get("verification")=="official" and (state.get("last_delivery") or {}).get("status")=="confirmed":
                    return True,"동일 회의 기존 제목 알림의 핵심 수치 보완"
    if signal.conference_details:
        prior=state.get("signature") or {}
        prev_at=parse_state_time(state.get("last_published_at_kst"))
        if not dt.timedelta(0)<=now-signal.published<=dt.timedelta(hours=MEDIA_POLICY_EVENT_MAX_AGE_HOURS):
            return False,"회견 보도 신선도 초과"
        if prior.get("event_type")=="press_conference" and prev_at and prev_at.date()==signal.published.date():
            return False,"동일 회의 총재 기자회견 이미 발송"
        if prev_at and prev_at>signal.published:
            return False,"이미 반영된 최신 정책 사건보다 오래된 회견"
    if signal.speaker:
        if same_member_event(signal, state):
            # Correct a previously delivered but empty governor-speech report ONCE.
            # The actual receipt must match the old signal; never use a test send.
            prev = state.get("signature") or {}
            receipt = state.get("last_delivery") or {}
            if (signal.speaker == "우에다 가즈오 총재" and signal.source == "Bank of Japan"
                and signal.speech_verified and signal.further_hikes
                and any("다음 회의를 포함" in x for x in signal.speech_evidence)
                and not prev.get("speech_verified") and not prev.get("further_hikes")
                and normalize(signal.title) == normalize(str(state.get("last_title") or ""))
                and receipt.get("status") == "confirmed" and receipt.get("signal_key") == state.get("last_signal_key")
                and type(receipt.get("message_id")) is int and receipt["message_id"] > 0
                and dt.timedelta(0) <= now - signal.published <= dt.timedelta(hours=MEDIA_POLICY_EVENT_MAX_AGE_HOURS)):
                return True, "기존 총재 연설 알림 핵심 내용 보완"
            return False, "이미 발송한 동일 위원 발언 — 공식 원문과 보도 중복 제외"
        if not signal.speech_verified or not signal.speech_evidence:
            return False, "위원 발언 원문·핵심 조건 확인 대기"
    if not press_conference_has_policy_content(signal):
        return False, "회견 본문 정책경로 확인 전"
    if signal.event_type == "market_path":
        if now - signal.published > dt.timedelta(hours=MARKET_PATH_MAX_AGE_HOURS):
            return False, "오래된 보도 — 시장 정책경로 보도 신선도 초과"
        if not market_path_has_policy_content(signal):
            return False, "시장 정책경로 핵심 변화 없음"
        if not signal.body_substantive:
            return False, "시장 보도 원문·근거 확인 대기"
    elif signal.source != "Bank of Japan" and signal.event_type in {
        "decision",
        "press_conference",
        "parliament_testimony",
        "summary_of_opinions",
        "official_speech",
    }:
        if now - signal.published > dt.timedelta(hours=MEDIA_POLICY_EVENT_MAX_AGE_HOURS):
            return False, "오래된 보도 — 고신뢰 정책 이벤트 신선도 초과"
        if not trusted_media_event_has_policy_content(signal):
            return False, "고신뢰 보도 핵심 정책변화 없음"

    # Suppress unparsed BOJ RSS titles, but never discard a substantive, verified
    # monetary-policy guidance change merely because a rate number is absent.
    # Recency and media-source checks above retain their original priority.
    if signal.event_type == "decision" and not any((
        signal.policy_rate is not None,
        signal.hike_bp is not None and not signal.rate_unchanged,
        signal.vote_for is not None,
        signal.underlying_target_reached,
        signal.official_statement_detail_verified,
    )):
        return False, "정책결정 제목만 확인됨 — 공식 본문·핵심 수치 확보 전"

    previous = state.get("signature") or {}
    current_signature = signal_signature(signal)
    if signal.key == state.get("last_signal_key") and current_signature == previous:
        return False, "동일 신호 중복"

    last = parse_state_time(state.get("last_alert_at_kst"))
    last_published = parse_state_time(state.get("last_published_at_kst"))

    if not previous:
        # Legacy state from the old leading-indicator monitor: the first material event
        # establishes the new policy-path baseline.
        return True, "BOJ 정책경로 전용 감시로 전환 후 첫 중요 신호"

    # Never walk backwards in event time, regardless of event type. A pre-decision
    # market-path story must not become "new" after a later policy decision was already sent.
    if last_published is not None and signal.published < last_published - dt.timedelta(minutes=2):
        return False, "이미 반영한 최신 정책 이벤트보다 오래된 보도"

    # Preserve the successful October 19 delivery when fixing a previously wrong
    # press-conference classification. Never resend just because the label changed.
    if (
        previous.get("event_type") == "press_conference"
        and signal.event_type == "parliament_testimony"
        and signal.source == state.get("last_source")
        and normalize(signal.title) == normalize(str(state.get("last_title") or ""))
        and last_published is not None
        and abs((signal.published - last_published).total_seconds()) <= 120
    ):
        return False, "이미 송출한 국회 발언 보도 — 사건 유형만 정정"

    if (
        previous.get("event_type") == "press_conference"
        and signal.event_type == "decision"
        and signal.source != "Bank of Japan"
        and last_published is not None
        and signal.published <= last_published + dt.timedelta(hours=SAME_MEETING_RECAP_HOURS)
    ):
        return False, "이미 반영한 동일 회의의 후속 결정 보도"

    if signal.speaker and signal.speech_verified:
        return True, "새 위원 개인 정책 발언 — 원문 근거 확인"
    if signal.event_type != previous.get("event_type") and signal.event_type != "market_path":
        return True, (
            "새 BOJ 공식 정책 이벤트"
            if signal.source == "Bank of Japan"
            else "새 고신뢰 정책 이벤트"
        )
    if (
        signal.event_type == "decision"
        and last_published is not None
        and signal.published.date() == last_published.date()
        and previous.get("event_type") == "decision"
        and previous.get("policy_rate") is None
        and signal.policy_rate is not None
    ):
        return True, "동일 회의 기존 제목 알림의 누락된 핵심 수치 보완"
    if signal.level != int(previous.get("level", signal.level)):
        return True, "정책경로 단계 변화"
    if signal.rate_unchanged and not previous.get("rate_unchanged"):
        return True, "새 정책금리 동결 결정"
    if signal.underlying_target_reached and not previous.get("underlying_target_reached"):
        return True, "BOJ 기조물가 2% 목표 도달 판단"
    if signal.policy_rate is not None and signal.policy_rate != previous.get("policy_rate"):
        return True, "정책금리 변화"
    if signal.hike_bp is not None and signal.hike_bp != previous.get("hike_bp"):
        return True, "금리 조정폭 변화"
    if (
        signal.vote_for is not None
        and signal.vote_against is not None
        and (signal.vote_for, signal.vote_against)
        != (previous.get("vote_for"), previous.get("vote_against"))
    ):
        return True, "표결구도 변화"
    if (
        signal.dissent_direction is not None
        and signal.dissent_direction != previous.get("dissent_direction")
    ):
        return True, "반대표 방향 변화"
    if (
        signal.assessment_vote_for is not None
        and signal.assessment_vote_against is not None
        and (
            signal.assessment_vote_for,
            signal.assessment_vote_against,
            signal.assessment_view,
        )
        != (
            previous.get("assessment_vote_for"),
            previous.get("assessment_vote_against"),
            previous.get("assessment_view"),
        )
    ):
        return True, "경제·물가 진단 표결 변화"

    if signal.official_statement_detail_verified and signal.outlook_dissenters and (
        list(signal.outlook_dissenters) != previous.get("outlook_dissenters")
        or signal.outlook_dissent_view != previous.get("outlook_dissent_view")
    ):
        return True, "물가전망 문구 이견 변화"

    inflation_regime_flags = (
        "inflation_spillover",
        "cpi_h2_clearly_above_2",
        "stabilize_underlying_around_2",
    )
    current_signature = signal_signature(signal)
    # Sparse documents omit many statements. Omission is not an explicit
    # retraction of a verified BOJ view already sent for the same policy event.
    if signal.official_statement_detail_verified and any(
        current_signature.get(key) is True and previous.get(key) is not True
        for key in inflation_regime_flags
    ):
        return True, "물가 체제·전이 판단 신규 확인"

    # Guidance wording changes matter for official decisions/conferences/opinion summaries,
    # but not for every market article paraphrasing the same meeting.
    official_like = signal.event_type in {
        "decision",
        "press_conference",
        "parliament_testimony",
        "summary_of_opinions",
        "official_speech",
    }
    material_flags = (
        "further_hikes",
        "conditional_pace",
        "accommodative",
        "neutral_rate",
        "inflation_upside",
        "inflation_spillover",
        "cpi_h2_clearly_above_2",
        "stabilize_underlying_around_2",
    )
    guidance_verified = (
        signal.event_type != "decision" or signal.official_statement_detail_verified
    )
    # A second PDF from the same BOJ policy meeting can mention "neutral rate"
    # or another generic term absent in the first PDF. That is not a newly
    # decided policy path. Substantive changes in rates, votes, inflation regime,
    # or event-level acceleration are checked above; later conferences are
    # separate events and remain eligible.
    same_official_decision = (
        signal.event_type == "decision"
        and previous.get("event_type") == "decision"
        and signal.source == "Bank of Japan"
        and state.get("last_source") == "Bank of Japan"
        and last_published is not None
        and signal.published.date() == last_published.date()
    )
    if official_like and guidance_verified and not same_official_decision and any(
        current_signature.get(key) is True and previous.get(key) is not True
        for key in material_flags
    ):
        return True, "정책 가이던스 핵심 문구 신규 확인"

    # Same-path market commentary is a low-priority backup only. Do not repeat it
    # inside the cooldown window just because wording/context differs.
    if (
        signal.event_type == "market_path"
        and (last is None or now - last >= dt.timedelta(minutes=SAME_PATH_COOLDOWN_MINUTES))
        and (last_published is None or signal.published > last_published)
    ):
        return True, "새 고신뢰 시장 정책경로 재가격"

    return False, "정책경로 실질 변화 없음"


def label_time(value: dt.datetime) -> str:
    return value.astimezone(KST).strftime("%Y-%m-%d %H:%M KST")


def korean_event_title(signal: Signal) -> str:
    if signal.event_type == "decision":
        if signal.rate_unchanged and signal.policy_rate is not None:
            return f"일본은행, 정책금리 {signal.policy_rate:.2f}% 동결"
        if signal.policy_rate is not None:
            return f"일본은행, 정책금리를 {signal.policy_rate:.2f}%로 결정"
        return "일본은행 금융정책 결정"
    if signal.event_type == "press_conference":
        return "우에다 일본은행 총재 기자회견·정책경로 발언"
    if signal.event_type == "parliament_testimony":
        return "우에다 일본은행 총재 국회 답변·물가 발언"
    if signal.event_type == "summary_of_opinions":
        return "일본은행 금융정책결정회의 주요 의견"
    if signal.event_type == "official_speech":
        return "일본은행 핵심 인사 공식 발언"
    return "일본은행 추가 금리 경로 관련 고신뢰 보도"


def next_official_check(now: dt.datetime) -> str:
    schedule = [
        (dt.datetime(2026, 9, 18, 15, 30, tzinfo=KST), "우에다 총재 기자회견 9월 18일 15:30 KST"),
        (dt.datetime(2026, 9, 24, 0, 0, tzinfo=KST), "9월 18일 우에다 총재 기자회견 기록 9월 24일 공개 예정"),
        (dt.datetime(2026, 10, 1, 8, 50, tzinfo=KST), "9월 회의 주요 의견 10월 1일 08:50 JST"),
        (dt.datetime(2026, 10, 29, 0, 0, tzinfo=KST), "금융정책결정회의 10월 29~30일 · 30일 정책결정·전망보고서 수시 확인"),
        (dt.datetime(2026, 10, 30, 15, 30, tzinfo=KST), "10월 30일 정책결정·전망보고서 수시 확인 + 우에다 총재 기자회견 15:30 KST"),
        (dt.datetime(2026, 11, 2, 14, 0, tzinfo=KST), "10월 전망보고서 전체본 11월 2일 14:00 KST"),
        (dt.datetime(2026, 11, 5, 8, 50, tzinfo=KST), "9월 회의 의사록 11월 5일 08:50 KST"),
        (dt.datetime(2026, 11, 10, 8, 50, tzinfo=KST), "10월 회의 주요 의견 11월 10일 08:50 KST"),
        (dt.datetime(2026, 11, 27, 23, 59, tzinfo=KST), "11월 27일 다무라 위원 회견록(시각 미정) · 11월 30일 10:05 우에다 총재 연설 · 12월 17~18일 회의"),
        (dt.datetime(2026, 11, 30, 10, 5, tzinfo=KST), "11월 30일 10:05 우에다 총재 연설 · 12월 17~18일 회의"),
        (dt.datetime(2026, 12, 1, 23, 59, tzinfo=KST), "12월 1일 우에다 총재 11월 30일 회견록(시각 미정) · 12월 10일 기업물가 · 12월 14일 단칸 · 12월 17~18일 금융정책회의"),
        (dt.datetime(2026, 12, 10, 8, 50, tzinfo=KST), "12월 10일 08:50 기업물가 · 12월 14일 단칸 · 12월 17~18일 금융정책회의"),
        (dt.datetime(2026, 12, 14, 8, 50, tzinfo=KST), "12월 14일 08:50 단칸 · 12월 17~18일 금융정책회의"),
        (dt.datetime(2026, 12, 17, 0, 0, tzinfo=KST), "금융정책결정회의 12월 17~18일"),
        (dt.datetime(2026, 12, 18, 15, 30, tzinfo=KST), "12월 18일 15:30 우에다 총재 기자회견"),
        (dt.datetime(2026, 12, 21, 23, 59, tzinfo=KST), "12월 21일 새 금리 적용 · 총재 기자회견록(시각 미정)"),
        (dt.datetime(2026, 12, 28, 8, 50, tzinfo=KST), "12월 회의 주요 의견 12월 28일 08:50 KST"),
        (dt.datetime(2027, 1, 27, 8, 50, tzinfo=KST), "12월 회의 의사록 2027년 1월 27일 08:50 KST"),
    ]
    for when, text in schedule:
        if now <= when:
            return text
    return "BOJ 공식 일정 재조회"


def _quote_context(key: str) -> dict:
    from yen_carry_alert import SYMBOLS
    from yen_carry_market_data_v2 import fetch_quote

    quote = fetch_quote(SYMBOLS[key])
    observed = dt.datetime.fromtimestamp(float(quote.timestamp_epoch), UTC)
    age_seconds = max(0.0, (dt.datetime.now(UTC) - observed).total_seconds())
    return {
        "label": quote.label,
        "price": float(quote.price),
        "change_pct": float(quote.change_pct),
        "time": observed.astimezone(KST),
        "age_seconds": age_seconds,
        "fresh": age_seconds <= 3 * 60,
        "source": "Yahoo query1/query2 교차확인",
    }


def _event_move_context(key: str, event_time: dt.datetime) -> dict:
    from yen_carry_alert import SYMBOLS
    from yen_carry_market_data_v2 import YAHOO_BASES, valid_points, yahoo_url

    spec = SYMBOLS[key]
    event_epoch = event_time.astimezone(UTC).timestamp()
    routes = []
    errors = []
    for base in YAHOO_BASES:
        try:
            url = yahoo_url(base, spec.symbol)
            text, error = fetch_text(
                url,
                UA,
                timeout=18,
                attempts=2,
                accept="application/json",
            )
            if error or not text:
                raise RuntimeError(error or "empty Yahoo response")
            payload = json.loads(text)
            results = ((payload.get("chart") or {}).get("result") or [])
            if not results:
                raise RuntimeError("Yahoo chart result missing")
            points = valid_points(results[0])
            if not points:
                raise RuntimeError("Yahoo valid points missing")
            refs = [p for p in points if p[0] <= event_epoch]
            if not refs:
                raise RuntimeError("pre-event reference missing")
            ref_ts, ref_price = refs[-1]
            latest_ts, latest_price = points[-1]
            max_ref_gap = 45 * 60 if key == "nikkei_cash" else 20 * 60
            if event_epoch - ref_ts > max_ref_gap:
                raise RuntimeError(
                    f"event reference too old: {(event_epoch-ref_ts)/60:.0f}m"
                )
            routes.append(
                {
                    "reference_price": ref_price,
                    "reference_epoch": ref_ts,
                    "latest_price": latest_price,
                    "latest_epoch": latest_ts,
                    "change_pct": (latest_price / ref_price - 1.0) * 100.0,
                }
            )
        except Exception as exc:
            errors.append(f"{base}: {type(exc).__name__}: {exc}")

    if not routes:
        raise RuntimeError(" | ".join(errors) or "event move unavailable")
    if len(routes) >= 2:
        a, b = routes[:2]
        if abs(a["change_pct"] - b["change_pct"]) > 0.15:
            raise RuntimeError(
                f"event move provider mismatch: {a['change_pct']:.3f}% vs {b['change_pct']:.3f}%"
            )
        route = max(routes, key=lambda x: x["latest_epoch"])
    else:
        route = routes[0]

    return {
        **route,
        "reference_time": dt.datetime.fromtimestamp(route["reference_epoch"], UTC).astimezone(KST),
        "latest_time": dt.datetime.fromtimestamp(route["latest_epoch"], UTC).astimezone(KST),
        "source": "Yahoo query1/query2 5분봉 교차확인" if len(routes) >= 2 else "Yahoo 단일 경로",
    }


def _mof_jgb2_context() -> dict:
    text, error = fetch_text(
        MOF_JGB_YIELDS,
        UA,
        timeout=20,
        attempts=2,
        accept="text/csv,text/plain,*/*",
    )
    if error or not text:
        raise RuntimeError(error or "MOF JGB CSV empty")

    rows = list(csv.reader(io.StringIO(text)))
    header_idx = next(
        (
            i
            for i, row in enumerate(rows[:12])
            if any(clean(cell).lower() == "date" for cell in row)
        ),
        None,
    )
    if header_idx is None:
        raise RuntimeError("MOF JGB CSV header missing")

    header = [clean(cell) for cell in rows[header_idx]]
    normalized = [re.sub(r"[^a-z0-9]", "", x.lower()) for x in header]

    def col(*candidates: str) -> int:
        wanted = {re.sub(r"[^a-z0-9]", "", x.lower()) for x in candidates}
        for i, value in enumerate(normalized):
            if value in wanted:
                return i
        raise RuntimeError(f"MOF JGB 2Y column missing: {header}")

    date_idx = col("Date")
    y2_idx = col("2", "2Y", "2 year", "2-year")
    values = []
    for row in rows[header_idx + 1 :]:
        if len(row) <= max(date_idx, y2_idx):
            continue
        date = clean(row[date_idx])
        try:
            value = float(clean(row[y2_idx]).replace("%", ""))
        except Exception:
            continue
        if date:
            values.append((date, value))
    if len(values) < 2:
        raise RuntimeError("MOF JGB 2Y observations insufficient")

    (prev_date, prev), (date, value) = values[-2], values[-1]
    return {
        "date": date,
        "value": value,
        "change_bp": (value - prev) * 100,
        "prev_date": prev_date,
        "source": "일본 재무성 국채 금리 CSV",
        "fresh_for_intraday": False,
        "note": "15시 종가 기준·다음 영업일 09:30 공개이므로 BOJ 직후 반응 판정에는 사용하지 않음",
    }


def friendly_market_error(value: str | None) -> str:
    text = clean(value or "")
    lower = text.lower()
    if "event reference too old" in lower:
        return "기준시점 시세가 너무 오래돼 직접 비교 생략"
    if "pre-event reference missing" in lower:
        return "이벤트 직전 기준시세 확인 불가"
    if "provider mismatch" in lower:
        return "복수 시세원 값 불일치"
    if "timed out" in lower or "timeout" in lower:
        return "시세원 응답 지연"
    return "시계열 조회 실패"


def market_context(event_time: dt.datetime | None = None) -> dict:
    out: dict = {}

    try:
        from yen_carry_fx_shock import fetch_move

        move = fetch_move()
        out["usd_jpy"] = {
            "price": move.latest_price,
            "time": dt.datetime.fromtimestamp(move.latest_epoch, UTC).astimezone(KST),
            "m15": move.change_15m_pct,
            "m30": move.change_30m_pct,
            "m60": move.change_60m_pct,
            "drawdown": move.sustained_drawdown_pct,
            "source": "Yahoo query1/query2 5분 데이터 교차확인",
        }
        out["fx_volatility_proxy"] = {
            "m15_abs": abs(float(move.change_15m_pct)),
            "m30_abs": abs(float(move.change_30m_pct)),
            "m60_abs": abs(float(move.change_60m_pct)),
            "label": "USD/JPY 단기 실현변동 프록시",
            "jyvix_status": "Cboe JYVIX는 자동 추출하지 않음",
            "jyvix_source": CBOE_JYVIX,
        }
    except Exception as exc:
        out["usd_jpy_error"] = f"{type(exc).__name__}: {exc}"

    for key, out_key in (
        ("nikkei_cash", "nikkei"),
        ("nasdaq_future", "nasdaq_future"),
    ):
        try:
            out[out_key] = _quote_context(key)
        except Exception as exc:
            out[out_key + "_error"] = f"{type(exc).__name__}: {exc}"

    try:
        out["jgb2"] = _mof_jgb2_context()
    except Exception as exc:
        out["jgb2_error"] = f"{type(exc).__name__}: {exc}"

    if event_time is not None:
        out["event_time"] = event_time.astimezone(KST)
        for key, out_key in (
            ("usd_jpy", "usd_jpy_event"),
            ("nikkei_cash", "nikkei_event"),
            ("nasdaq_future", "nasdaq_future_event"),
        ):
            try:
                out[out_key] = _event_move_context(key, event_time)
            except Exception as exc:
                out[out_key + "_error"] = f"{type(exc).__name__}: {exc}"

    return out


def market_quote_age_label(quote: dict, now: dt.datetime) -> str:
    observed = quote.get("time")
    if not isinstance(observed, dt.datetime):
        return "자료 시각 확인 불가"
    minutes = max(0, int((now - observed).total_seconds() // 60))
    if minutes <= 3:
        return f"최근 시세 · {observed.strftime('%m-%d %H:%M')} KST"
    return f"{minutes}분 지연 · 마지막 시세 {observed.strftime('%m-%d %H:%M')} KST"



def first_glance_policy(signal: Signal) -> dict[str, str]:
    """Make the actual decision and *conditional* next path readable separately."""
    if signal.conference_details:
        return {"today":"우에다 총재 기자회견 — 새 금리 결정 없음","short_today":"우에다 총재 기자회견",
                "future":"추가 인상 방향 유지 · 인상 시기·속도는 매 회의 데이터로 판단",
                "short_future":"인상 속도·중립금리 미확정",
                "why":"공식 금융환경은 완화적이나 선행지표에서 금리 인상 영향이 나타나기 시작",
                "meaning":"오전 금리 결정의 후속 설명이며 새 인상·동결 표결 아님",
                "market":"가속 확약 부재는 급격한 엔화 강세·엔캐리 청산 부담을 제한할 수 있으나 환율·미국 금리·실제 수급 확인 필요",
                "vote":""}
    if signal.speaker == "우에다 가즈오 총재":
        explicit_next = any("다음 회의를 포함" in x for x in signal.speech_evidence)
        return {"today": "우에다 가즈오 총재 연설 — 새 금리 결정 없음",
                "short_today": "우에다 총재 연설",
                "future": "추가 인상 유지·다음 회의 인상 가능성 강화 — 시점·폭 미확정" if explicit_next else "추가 인상 유지 — 시점·폭은 경제·물가·금융 여건에 따라 판단",
                "short_future": "다음 회의 인상 가능성 강화" if explicit_next else "추가 인상 방향 유지",
                "why": "기조물가 2% 안정과 완화 정도 조정" if signal.underlying_target_reached else "공식 연설의 금리 방향",
                "meaning": "총재의 공식 정책 설명이지 금융정책결정회의의 확정 결정은 아님",
                "market": "인상 기대 강화 시 엔화 강세·일본 단기금리 상승·위험자산 부담 가능 — 실제 시세와 구분",
                "vote": ""}
    if signal.speaker:
        why = signal.speech_evidence[0] if signal.speech_evidence else "본문 확인 대기"
        if signal.level == 2:
            future = ("물가 상방 위험이 커지면 인상 속도를 높일 수 있다는 개인 의견"
                      if any("물가가 목표를 웃돌" in x for x in signal.speech_evidence)
                      else ("조건부로 인상 속도를 높일 수 있다는 개인 의견" if signal.speech_conditional
                            else "인상 속도를 높이자는 개인 의견"))
            short = "조건부 인상 가속 의견" if signal.speech_conditional else "인상 가속 의견"
            market = "인상 기대가 실제로 높아질 경우 엔화 강세·일본 단기금리 상승·주식 부담 가능"
        elif signal.level == 0:
            future, short = "인상을 서두르지 말자는 개인 의견", "긴축 신중 의견"
            market = "인상 기대가 낮아지면 엔화 약세·단기금리 하락 압력 가능"
        else:
            future, short = "추가 인상 관련 개인 의견 — 시점·폭 확정 아님", "추가 인상 의견"
            market = "시장 인상 기대의 실제 변화 확인 필요"
        return {"today": f"{signal.speaker} {signal.speech_event} — 새로운 금리 결정 없음",
                "short_today": f"{signal.speaker} {signal.speech_event}",
                "future": future, "short_future": short, "why": why,
                "meaning": "위원 개인 견해이며 BOJ 전체의 인상 결정·다음 회의 인상폭 확정이 아님",
                "market": market, "vote": ""}
    if signal.event_type == "decision":
        if signal.rate_unchanged:
            today = (
                f"금리 {signal.policy_rate:.2f}% 동결(0bp)"
                if signal.policy_rate is not None else "금리 동결(0bp, 수준 확인 전)"
            )
            short_today = (
                f"{signal.policy_rate:.2f}% 동결"
                if signal.policy_rate is not None else "금리 동결"
            )
        elif signal.hike_bp is not None:
            if signal.policy_rate is not None:
                previous_rate = signal.policy_rate - signal.hike_bp / 100
                today = f"금리 {previous_rate:.2f}% → {signal.policy_rate:.2f}% (+{signal.hike_bp}bp 인상)"
                short_today = f"+{signal.hike_bp}bp 인상"
            else:
                today = f"기준금리 +{signal.hike_bp}bp 인상"
                short_today = f"+{signal.hike_bp}bp 인상"
        elif signal.policy_rate is not None:
            today = f"결정된 정책금리 {signal.policy_rate:.2f}% (변경 여부 미확인)"
            short_today = f"금리 {signal.policy_rate:.2f}%"
        else:
            today = "금융정책 결정 발표(핵심 수치 확인 전)"
            short_today = "금융정책 발표"
    else:
        if signal.event_type == "parliament_testimony":
            today = "우에다 총재 국회 출석·답변 — 새 정책금리 결정 없음"
        elif signal.event_type == "press_conference":
            today = "우에다 총재 기자회견 — 새 정책금리 결정 없음"
        else:
            today = "새 정책금리 결정 없음 — 이번에는 발언·전망 등 정책경로 정보"
        short_today = "정책경로 발언"

    if signal.level == 3:
        future = "급격한 긴축 신호 — 실제 인상폭과 향후 속도를 구분해 확인"
        short_future = "긴축 강도 확대"
    elif signal.level == 2:
        future = "추가 인상 시점·속도가 빨라질 가능성 — 아직 확정 일정 아님"
        short_future = "추가 긴축 가속 신호"
    elif signal.level == 0:
        future = "추가 긴축이 늦춰지거나 약해질 신호 — 금리 인하 확정은 아님"
        short_future = "추가 긴축 후퇴 신호"
    elif signal.further_hikes:
        future = "추가 인상 가능성 유지 — 다음 인상 날짜·폭은 확정되지 않음"
        short_future = "추가 인상 가능성 유지"
    else:
        future = "다음 금리 방향은 아직 명시적으로 확인되지 않음"
        short_future = "다음 방향 확인 전"

    if signal.underlying_target_reached:
        why = "기조물가가 2% 목표에 대체로 도달했다는 BOJ 판단"
    elif signal.stabilize_underlying_around_2:
        why = "기조물가를 2% 부근에 안정시키려는 정책 목표(달성 판정과 별개)"
    elif signal.cpi_h2_clearly_above_2:
        why = "2026회계연도 하반기 소비자물가가 2%를 웃돌 수 있다는 전망"
    elif signal.dissent_direction == "hold":
        why = "현재 인상에 반대한 동결 요구 — 다수 의견과 구분"
    elif signal.dissent_direction in {"hike", "larger_hike"}:
        why = "일부 위원이 더 빠른 인상을 요구 — 실제 결정과 구분"
    else:
        why = signal.note

    if signal.rate_unchanged and signal.further_hikes:
        meaning = "오늘 동결은 인하 전환이 아님. 앞으로 인상할 여지는 있지만 시점은 미정"
    elif signal.rate_unchanged:
        meaning = "오늘은 금리를 올리지 않았음. 이 결정만으로 다음 인상·인하를 단정할 수 없음"
    elif signal.hike_bp is not None:
        meaning = "오늘은 실제 금리 인상. 이후 추가 조정은 새 물가·경기 자료에 달림"
    else:
        meaning = "발언·전망의 변화이며 이번 메시지가 새로운 금리 결정을 뜻하지는 않음"

    if signal.level == 0:
        market = "긴축 후퇴가 확인되면 엔화 약세(USD/JPY 상승)·단기금리 하락 압력 가능"
    elif signal.level == 3 or signal.level == 2 or signal.further_hikes:
        market = "인상 기대가 더 커질 때 엔화 강세(USD/JPY 하락)·일본 단기금리 상승·주식 부담 가능"
    else:
        market = "정책 기대가 바뀌는지 먼저 확인. 엔화·국채·주가 방향은 아직 단정 불가"

    vote = ""
    if signal.vote_for is not None and signal.vote_against is not None:
        vote = f" · 정책 표결 {signal.vote_for}대{signal.vote_against}"
        if signal.dissent_direction == "hike":
            vote += " (반대 측은 인상 요구)"
        elif signal.dissent_direction == "hold":
            vote += " (반대 측은 동결 요구)"
        elif signal.dissent_direction == "larger_hike":
            vote += " (반대 측은 더 큰 인상 요구)"
        elif signal.dissent_direction == "mixed":
            vote += " (반대 방향이 서로 다름)"
        elif signal.vote_against:
            vote += " (반대 이유 확인 전)"
    return {
        "today": today, "short_today": short_today,
        "future": future, "short_future": short_future,
        "why": why, "meaning": meaning, "market": market, "vote": vote,
    }


def usable_event_market_move(item: dict | None, event_time: dt.datetime | None) -> bool:
    """Do not show unchanged pre-event quotations as a 0% post-event reaction."""
    if not item:
        return False
    latest = item.get("latest_time")
    if (
        isinstance(latest, dt.datetime)
        and isinstance(event_time, dt.datetime)
        and latest <= event_time
    ):
        return False
    if (
        item.get("reference_epoch") is not None
        and item.get("latest_epoch") is not None
        and item["latest_epoch"] <= item["reference_epoch"]
    ):
        return False
    return True


def speech_readable_evidence(facts: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """Display-only grouping: every extracted fact appears once, including new facts.
    Do not change the underlying signal, its signature or the delivery decision.
    """
    remaining = list(facts)

    def take(prefixes: tuple[str, ...]) -> list[str]:
        selected = [fact for fact in remaining if fact.startswith(prefixes)]
        for fact in selected:
            remaining.remove(fact)
        return selected

    current = take(("현재 정책금리 ",))
    sections = (
        ("금리 경로·금융환경", (
            ("경제·물가·금융 여건", "추가 금리 인상", "금리 인상 속도", "조건부로 금리 인상", "추가 긴축을"),
            ("인상 시기·속도", "다음 회의를 포함"),
            ("물가가 목표를 웃돌",),
            ("정책금리를 경기 중립", "중립금리 약"),
            ("인상 후 수개월",),
            ("금융환경은", "금융여건은", "실질금리는"),
        )),
        ("물가·임금", (
            ("기조물가 2%", "기존 하방 위험"),
            ("생산자물가",),
            ("신선식품 제외 소비자물가",),
            ("이번 회계연도 신선식품 제외 CPI", "회계연도 말 단월 CPI"),
            ("임금·물가",),
            ("수십 년 만에 기대물가", "일본의 기조물가·기대물가"),
            ("물가 상승 위험:",),
        )),
        ("경기·투자·외부 위험", (
            ("경기 완만한 회복", "2026회계연도 완만한 성장"),
            ("자재비 상승",),
            ("연준 정책 전환",),
            ("AI 투자 성장 효과", "미국 중간선거 이후"),
        )),
    )
    lines = []
    for heading, groups in sections:
        bullets = []
        for prefixes in groups:
            selected = take(prefixes)
            if not selected:
                continue
            # Pair closely related clauses when they fit a mobile-readable row.
            # Retain each clause verbatim, including numbers and caveats.
            combined = " / ".join(selected)
            bullets.extend(["• " + combined] if len(combined) <= 104 else
                           ["• " + fact for fact in selected])
        if bullets:
            lines.extend(["", f"【{heading}】", *bullets])
    if remaining:
        lines.extend(["", "【추가 확인 내용】", *["• " + fact for fact in remaining]])
    return current, lines


def notice_quote_stamp(quote: dict, published: dt.datetime, now: dt.datetime) -> str:
    """Display source time, not an alarming minute count across market closures."""
    observed = quote.get("time")
    if not isinstance(observed, dt.datetime) or observed.tzinfo is None:
        return "시세 시각 미확인"
    observed = observed.astimezone(KST)
    label = ("보도 전" if observed <= published else "보도 후") if observed <= now else "시각 불일치"
    return f"{observed.strftime('%m-%d %H:%M')} · {label}"


def compact_notice_reactions(reaction_lines: list[str]) -> list[str]:
    """Keep each valid move and group ONLY identical missing-data reasons."""
    groups = {}
    order = []
    for line in reaction_lines:
        asset, sep, detail = line.partition(": ")
        if sep and detail.startswith(("이벤트 시점 대비 확인 불가", "발표 후 갱신된 유효 시세 확인 전")):
            if detail not in groups:
                groups[detail] = []
                order.append(("group", detail))
            groups[detail].append(asset.removeprefix("- "))
        else:
            order.append(("line", line))
    return [("- " + " · ".join(groups[value]) + ": " + value) if kind == "group" else value
            for kind, value in order]


def notice_readable_market_lines(market: dict, signal: Signal, now: dt.datetime) -> list[str]:
    lines = ["", "【마지막 시세 | 한국시간】"]
    usd = market.get("usd_jpy")
    if usd:
        lines.extend([
            f"• 달러/엔(USD/JPY) {usd['price']:.3f} | {notice_quote_stamp(usd, signal.published, now)}",
            f"  15분 {usd['m15']:+.2f}% / 30분 {usd['m30']:+.2f}% (해당 시세 기준)",
        ])
    for key, label in (("nikkei", "닛케이 225"), ("nasdaq_future", "나스닥 100 선물")):
        quote = market.get(key)
        if quote:
            lines.append(f"• {label} {quote['price']:,.2f} ({quote['change_pct']:+.2f}%) | {notice_quote_stamp(quote, signal.published, now)}")
    missing = [label for key, label in (("usd_jpy", "USD/JPY"), ("nikkei", "닛케이 225"),
               ("nasdaq_future", "나스닥 100 선물")) if not market.get(key)]
    if missing:
        lines.append("• 시세 미확인: " + " · ".join(missing))
    jgb = market.get("jgb2")
    if jgb:
        lines.extend([
            f"• 일본 국채 2년물(JGB) {jgb['value']:.3f}% (직전 대비 {jgb['change_bp']:+.1f}bp) | {jgb['date']}",
            "  " + jgb["note"],
        ])
    else:
        lines.append("• 일본 국채 2년물: 확인 불가 — " + friendly_market_error(market.get("jgb2_error")))
    vol = market.get("fx_volatility_proxy")
    if vol:
        lines.extend([
            f"• 환율 단기 절대변동률: 15분 {vol['m15_abs']:.2f}% / 30분 {vol['m30_abs']:.2f}% / 60분 {vol['m60_abs']:.2f}%",
            "  해당 환율 시세 기준 · JYVIX(엔화 변동성지수) 자동 수치 미사용, Cboe 공식 대시보드 별도 확인",
        ])
    return lines


def build(signal: Signal, reason: str, now: dt.datetime, market: dict | None) -> tuple[str, str, dict]:
    emoji = LEVEL_EMOJI[signal.level]
    glance = first_glance_policy(signal)
    title = f"🏦 BOJ | {glance['short_today']} · {glance['short_future']}"
    if "기존 제목 알림" in reason:
        title += " | 핵심 수치 보완"
    elif "기존 총재 연설 알림 핵심 내용 보완" in reason:
        title += " | 기존 알림 정정·보완"

    decision_lines = []
    if signal.rate_unchanged:
        decision_lines.append(
            f"- 정책금리: {signal.policy_rate:.2f}% 동결 (0bp)"
            if signal.policy_rate is not None else "- 정책금리: 동결 (0bp) · 수준 공식 확인 필요"
        )
    elif signal.policy_rate is not None and signal.hike_bp is not None:
        previous_rate = signal.policy_rate - signal.hike_bp / 100
        decision_lines.append(f"- 정책금리: {previous_rate:.2f}% → {signal.policy_rate:.2f}%")
        decision_lines.append(f"- 이번 조정폭: +{signal.hike_bp}bp")
    elif signal.policy_rate is not None:
        decision_lines.append(f"- 정책금리: {signal.policy_rate:.2f}%")
    elif signal.hike_bp is not None:
        decision_lines.append(f"- 이번 조정폭: +{signal.hike_bp}bp")
    if signal.vote_for is not None and signal.vote_against is not None:
        decision_lines.append(f"- 표결: {signal.vote_for}대{signal.vote_against}")
    if not decision_lines:
        decision_lines.append(f"- 이벤트: {EVENT_LABEL.get(signal.event_type, '정책 업데이트')}")

    if signal.event_type == "parliament_testimony":
        source_validation = [
            "- 발언 검증: Reuters 국회 답변 보도 확인",
            "- 행사 유형: 일본 국회 출석·답변, 기자회견·금융정책결정회의 아님",
            "- 일본 국회 공식 회의록: 별도 원문 확인 전",
            "- 9월 정책금리·표결은 이번 발언과 별개인 직전 결정",
        ]
    elif signal.event_type == "press_conference":
        source_validation = [
            "- 회견 검증: Reuters 회견 보도 확인",
            "- 직전 결정 검증: Reuters 결정·시장반응 원문 교차확인",
            (
                "- BOJ 성명 상세: 공식 원문 확인 완료"
                if signal.official_statement_detail_verified
                else "- BOJ 성명 상세: 공식 원문 확인 전 · 상세 성명 문구는 확정 트리거로 사용하지 않음"
            ),
        ]
    elif signal.source == "Bank of Japan" and "outlook for economic activity and prices" in signal.title.lower():
        source_validation = [
            "- 물가 판단 출처: BOJ 공식 경제·물가전망(The Bank's View) 원문",
            "- 정책금리·정책 표결: 결정문 또는 고신뢰 보도에서 명시적으로 파악한 숫자만 사용",
            "- 전망보고서 차트 번호·위원 명단은 정책 표결로 해석하지 않음",
        ]
    elif signal.official_statement_detail_verified:
        source_validation = [
            "- 결정값 검증: Reuters·BOJ 공식 원문",
            "- 성명 상세 검증: BOJ 공식 원문 확인 완료",
        ]
    else:
        source_validation = [
            "- 결정값 검증: Reuters 고신뢰 원문",
            "- 성명 상세 검증: BOJ 공식 원문 확인 전 · 상세 성명 문구는 확정 트리거로 사용하지 않음",
        ]

    if signal.dissent_direction == "hike":
        dissent_text = "동결에 반대해 인상 요구 — 매파 반대"
    elif signal.dissent_direction == "hold":
        dissent_text = "동결 요구 — 완화파 반대"
    elif signal.dissent_direction == "larger_hike":
        dissent_text = "더 큰 폭 인상 요구 — 매파 반대"
    elif signal.dissent_direction == "mixed":
        dissent_text = "동결·대폭 인상 요구가 함께 존재 — 양방향 분열"
    elif signal.vote_against:
        dissent_text = "반대표 방향 공식·고신뢰 원문 추가 확인 필요"
    else:
        dissent_text = "유의미한 반대표 방향 변화 미확인"

    committee = []
    if signal.vote_for is not None and signal.vote_against is not None:
        committee.append(f"- 정책 표결: {signal.vote_for}대{signal.vote_against}")
    else:
        committee.append("- 정책 표결: 새 명시적 표결 수치 미확인")
    if signal.dissenters:
        committee.append(f"- 반대 위원: {', '.join(signal.dissenters)}")
    committee.append(f"- 반대표 방향: {dissent_text}")
    if signal.assessment_vote_for is not None and signal.assessment_vote_against is not None:
        committee.append(
            f"- 경제·물가 진단 표결: {signal.assessment_vote_for}대{signal.assessment_vote_against}"
        )
        committee.append(f"- 경제·물가 진단: {signal.assessment_view}")
    else:
        committee.append("- 경제·물가 진단 별도 표결: 공식·고신뢰 원문에서 명시적으로 확인될 때만 표시")
    if signal.outlook_dissenters:
        committee.append(f"- 물가전망 문구 이견: {', '.join(signal.outlook_dissenters)}")
        if signal.outlook_dissent_view:
            committee.append(f"- 이견 방향: {signal.outlook_dissent_view}")
    else:
        committee.append("- 물가전망 문구 이견: 새 명시적 변화 미확인")

    if signal.expected_move:
        if signal.dissent_direction == "hold" and signal.hawkish_tail_50bp:
            expectation_text = "기본 예상 부합 / 사전 50bp 매파 꼬리위험 미실현 / 동결 요구 반대표는 상대적 완화 신호"
        elif signal.dissent_direction == "hold":
            expectation_text = "기본 예상 부합 / 동결 요구 반대표는 상대적 완화 신호"
        elif signal.dissent_direction == "larger_hike":
            expectation_text = "기본 인상폭은 예상 부합하나 더 큰 폭 인상 요구가 확인돼 매파적 꼬리위험 일부 현실화"
        elif signal.hawkish_tail_50bp:
            expectation_text = "기본 예상 부합 / 사전 50bp 매파 꼬리위험은 실제 결정에서 확인되지 않음"
        else:
            expectation_text = "기본 예상 부합"
    else:
        expectation_text = "시장 컨센서스와의 직접 비교는 고신뢰 원문에서 명시 확인 전"

    if signal.rate_unchanged and signal.expected_move:
        base_expectation = "금리 동결"
    elif signal.expected_move and signal.hike_bp == 25:
        base_expectation = "+25bp 인상"
    elif signal.expected_move:
        base_expectation = "발표된 조정폭이 시장 기본 예상에 부합"
    else:
        base_expectation = "고신뢰 원문에서 기본 예상 수치 추가 확인 필요"

    if signal.event_type == "press_conference" and signal.hawkish_tail_50bp:
        tail_result = "50bp·연속 인상 가능성 배제하지 않음 — 조건부, 확정 경로 아님"
    elif signal.hawkish_tail_50bp and signal.hike_bp is not None and signal.hike_bp < 50:
        tail_result = "50bp 매파 꼬리위험 미실현"
    elif signal.dissent_direction == "larger_hike":
        tail_result = "대폭 인상 요구가 실제 위원회 분열로 확인"
    else:
        tail_result = "대폭 인상 꼬리위험 추가 확인 필요"

    surprise_lines = [
        f"- 기본 기대: {base_expectation}",
        f"- 실제: {'0bp·동결' if signal.rate_unchanged else ('+' + str(signal.hike_bp) + 'bp' if signal.hike_bp is not None else '조정폭 추가 확인')}",
        f"- 매파 꼬리위험: {tail_result}",
        f"- 상대 판정: {expectation_text}",
    ]

    if signal.event_type == "press_conference":
        context_title = "우에다 회견 정책경로"
        context_lines = [
            f"- 향후 인상 방향: {'추가 인상 가능성 열어둠' if signal.further_hikes else '명시적 추가 인상 경로 확인 전'}",
            f"- 인상 간격: {'사전 고정 경로 없음 · 매 회의 데이터로 판단' if signal.conditional_pace else '추가 확인 필요'}",
            f"- 50bp·연속 인상: {tail_result}",
            f"- 중립·종착금리: {'정확한 수준 특정 어렵다고 언급' if signal.neutral_rate else '새 명시적 언급 미확인'}",
            f"- 물가 정책국면: {'2% 부근 안정·상방이탈 방지 단계' if signal.stabilize_underlying_around_2 else '추가 확인 필요'}",
        ]
    elif signal.event_type == "parliament_testimony":
        context_title = "우에다 총재 국회 발언"
        context_lines = [
            "- 기조물가: 2% 물가안정 목표에 상당히 근접",
            "- 물가 압력: AI 수요·고용·원자재 가격 등의 영향은 Reuters 보도에서 확인",
            "- 추가 금리 조정: 필요성을 언급했으나 다음 회의 인상 확약은 없음",
            "- 인상 시점·속도: 구체적인 확정 일정 제시 없음",
        ]
    else:
        context_title = "시장 기대 대비 정책 서프라이즈"
        context_lines = surprise_lines

    inflation_regime = [
        *(["- 기조물가: BOJ가 2% 목표에 대체로 부합하는 수준 도달로 판단 (지속적 안정·차기 인상은 별도 검증)"]
          if signal.underlying_target_reached else []),
        f"- 기업 간 가격상승 → 소비자물가 전이: {'시작 확인' if signal.inflation_spillover else '새 명시적 변화 미확인'}",
        f"- 2026회계연도 하반기 CPI: {'2%를 뚜렷하게 웃돌 전망' if signal.cpi_h2_clearly_above_2 else '새 명시적 변화 미확인'}",
        f"- 기조물가 정책목표: {'2% 부근 안정 + 2% 상방이탈 억제 단계' if signal.stabilize_underlying_around_2 else '2% 접근 여부 중심'}",
        f"- 기조물가 상방위험: {'강조' if signal.inflation_upside else '새 강한 신호 미확인'}",
    ]

    guidance = [
        f"- 추가 인상 방향: {'유지' if signal.further_hikes else '명시적 확인 전'}",
        f"- 인상 시점·속도: {'조건부·점진' if signal.conditional_pace else ('가속 신호' if signal.level >= 2 else '추가 확인 필요')}",
        f"- 금융환경 평가: {'완화적 환경 지속' if signal.accommodative else '새 명시적 변화 미확인'}",
        f"- 중립금리 언급: {'있음' if signal.neutral_rate else '없음·미확인'}",
        f"- 물가 상방·기조물가 신호: {'있음' if signal.inflation_upside else '새 강한 신호 미확인'}",
        f"- 환율·유가·AI 등 위험채널: {'강조' if signal.risk_channels else '새 강조 미확인'}",
    ]

    market = market or {}

    # Market reaction lines: event-window changes first, latest snapshot second.
    reaction_lines = []
    reaction_parts = []
    event_time = market.get("event_time")
    if event_time:
        for key, label in (
            ("usd_jpy_event", "USD/JPY"),
            ("nikkei_event", "Nikkei 225"),
            ("nasdaq_future_event", "Nasdaq 100 선물"),
        ):
            item = market.get(key)
            if usable_event_market_move(item, event_time) and (signal.event_type != "government_notice" or isinstance(item.get("latest_time"), dt.datetime)):
                suffix = ""
                pct = item["change_pct"]
                yen_label = "보합(미세 변동)" if abs(pct) < 0.005 else ("엔화 약세" if pct > 0 else "엔화 강세")
                pct_text = f"{pct:+.4f}%" if 0 < abs(pct) < 0.005 else f"{pct:+.2f}%"
                if key == "usd_jpy_event":
                    suffix = " · " + yen_label
                observed = item.get("latest_time")
                stamp = (
                    f" · 시세 시각 {observed.strftime('%m-%d %H:%M')} KST"
                    if isinstance(observed, dt.datetime) else ""
                )
                reaction_lines.append(
                    f"- {label}: {pct_text} "
                    f"({item['reference_price']:.3f} → {item['latest_price']:.3f}){suffix}{stamp}"
                )
                reaction_parts.append(
                    f"{label} {pct_text}"
                    + ((" " + yen_label) if key == "usd_jpy_event" else "")
                )
            else:
                reaction_lines.append(
                    f"- {label}: 발표 후 갱신된 유효 시세 확인 전 — 0.00%를 무변동으로 판정하지 않음"
                    if item else
                    f"- {label}: 이벤트 시점 대비 확인 불가 — {friendly_market_error(market.get(key + '_error'))}"
                )

    market_summary = " · ".join(reaction_parts) if reaction_parts else "교차반응 확인 중"

    if signal.rate_unchanged and signal.further_hikes:
        risk_asset_text = "단기 동결은 안도 요인 / 중기 추가 인상은 엔화·주식 변동성 부담 가능 — 실제 시세와 분리"
    elif signal.event_type == "decision" and signal.expected_move and signal.dissent_direction == "hold":
        risk_asset_text = "부담 완화 가능 — 예상된 25bp + 동결 요구 반대표, 단 BOJ 효과로 단정 금지"
    elif signal.dissent_direction == "larger_hike" or signal.level >= 2:
        risk_asset_text = "부담 확대 가능 — 매파적 속도 가속 여부 확인"
    elif signal.event_type == "press_conference" and signal.hawkish_tail_50bp:
        risk_asset_text = "중립~조건부 부담 — 50bp 가능성은 열었지만 고정된 빠른 인상 경로는 아님"
    else:
        risk_asset_text = "중립·추가 확인 필요 — 여러 자산의 동시 반응으로 귀속 판단"

    latest_parts = []
    usd = market.get("usd_jpy")
    if usd:
        latest_parts.append(
            f"USD/JPY {usd['price']:.3f} (15분 {usd['m15']:+.2f}% / 30분 {usd['m30']:+.2f}%; {market_quote_age_label(usd, now)})"
        )
    nikkei = market.get("nikkei")
    if nikkei:
        freshness = market_quote_age_label(nikkei, now)
        latest_parts.append(
            f"Nikkei {nikkei['price']:.2f} ({nikkei['change_pct']:+.2f}%, {freshness})"
        )
    nq = market.get("nasdaq_future")
    if nq:
        latest_parts.append(
            f"NQ선물 {nq['price']:.2f} ({nq['change_pct']:+.2f}%, {market_quote_age_label(nq, now)})"
        )

    if signal.event_type == "press_conference" and str(signal.published.date()) in VERIFIED_EVENT_FALLBACKS:
        fallback = VERIFIED_EVENT_FALLBACKS[str(signal.published.date())]
        prior_decision = [
            f"- 직전 결정: {fallback.get('policy_rate', 1.25) - fallback.get('hike_bp', 25)/100:.2f}% → {fallback.get('policy_rate', 1.25):.2f}% (+{fallback.get('hike_bp', 25)}bp)",
            f"- 표결: {fallback.get('vote_for', 7)}대{fallback.get('vote_against', 2)} · 아사다·사토 = 동결 요구",
            "- 시장 기대: +25bp 예상 부합 · 50bp 매파 꼬리위험은 결정에서 미실현",
        ]
    elif signal.event_type == "parliament_testimony" and signal.published.date() == dt.date(2026, 10, 19):
        prior_decision = [
            "- 직전 결정(9월 18일): 1.00% → 1.25% (+25bp)",
            "- 직전 표결(9월 18일): 7대2 · 이번 국회 발언에서 재표결한 것이 아님",
            "- 이번 국회 답변: 새로운 정책금리 결정 없음",
        ]
    else:
        prior_decision = []
        if signal.rate_unchanged:
            prior_decision.append(
                f"- 금리: {signal.policy_rate:.2f}% 동결 (0bp)"
                if signal.policy_rate is not None else "- 금리: 동결 (0bp, 수준 미확인)"
            )
        elif signal.policy_rate is not None and signal.hike_bp is not None:
            previous_rate = signal.policy_rate - signal.hike_bp / 100
            prior_decision.append(
                f"- 금리: {previous_rate:.2f}% → {signal.policy_rate:.2f}% (+{signal.hike_bp}bp)"
            )
        elif signal.policy_rate is not None:
            prior_decision.append(f"- 금리: {signal.policy_rate:.2f}%")
        if signal.vote_for is not None and signal.vote_against is not None:
            dissent_names = ", ".join(signal.dissenters) if signal.dissenters else "반대 위원 추가 확인"
            prior_decision.append(
                f"- 표결: {signal.vote_for}대{signal.vote_against} · {dissent_names} · {dissent_text}"
            )
        if signal.expected_move:
            prior_decision.append(f"- 시장 기대: {expectation_text}")
        if signal.assessment_vote_for is not None and signal.assessment_vote_against is not None:
            prior_decision.append(
                f"- 경제·물가 진단 표결: {signal.assessment_vote_for}대{signal.assessment_vote_against}"
            )
            if signal.assessment_view:
                prior_decision.append(f"- 경제·물가 진단 이견: {signal.assessment_view}")
        else:
            prior_decision.append(
                f"- 경제·물가 진단 별도 표결: 정책 {signal.vote_for}대{signal.vote_against}와 자동 동일시하지 않음 · 별도 원문 명시 시에만 확정"
                if signal.vote_for is not None and signal.vote_against is not None else
                "- 경제·물가 진단 별도 표결: 정책 표결과 자동 동일시하지 않음 · 별도 원문 명시 시에만 확정"
            )
        if signal.outlook_dissenters:
            prior_decision.append(
                f"- 물가전망 이견: {', '.join(signal.outlook_dissenters)} · {signal.outlook_dissent_view or '방향 확인'}"
            )
        if (
            signal.dissent_direction == "hold"
            and signal.outlook_dissenters
            and signal.outlook_dissent_view
        ):
            prior_decision.append(
                "- 위원회 분열 구조: 완화파는 '지금은 동결', 반대편 매파는 '기조물가가 이미 2% 목표에 도달' 쪽 — 양방향 분열"
            )

    # Only show material inflation/guidance facts for this event; do not fill the alert
    # with repeated "미확인" rows.
    policy_detail = [
        f"- 추가 인상: {'열어둠' if signal.further_hikes else '새 명시적 변화 없음'}",
        f"- 인상 속도: {'고정 간격 없음 · 매 회의 데이터 판단' if signal.conditional_pace else ('가속 신호' if signal.level >= 2 else '새 명시적 변화 없음')}",
    ]
    if signal.hawkish_tail_50bp:
        policy_detail.append(f"- 50bp·연속 인상: {tail_result}")
    if signal.neutral_rate:
        policy_detail.append("- 중립·종착금리: 정확한 수준 특정 어렵다고 언급")
    if signal.stabilize_underlying_around_2:
        policy_detail.append("- 기조물가: 2%에 올리는 단계 → 2% 부근에 안정시키는 단계로 초점 이동")
    if signal.underlying_target_reached:
        policy_detail.append("- 물가목표 판단: 기조물가가 2% 목표에 대체로 부합하는 수준에 도달했다고 평가")
    if signal.inflation_upside:
        policy_detail.append("- 물가 위험: 2% 상방이탈 위험을 경계")
    if signal.accommodative:
        policy_detail.append("- 금융여건: BOJ는 여전히 완화적이라고 평가")
    if signal.risk_channels:
        policy_detail.append("- 위험채널: 환율·유가·AI 수요 등을 함께 점검")
    if signal.event_type == "parliament_testimony":
        policy_detail = [
            "- 핵심 발언: 기조물가가 2%에 상당히 근접",
            "- 정책 의미: 적절한 금리 조정 필요성 강조 · 조기 인상 확정은 아님",
            "- 위험채널: AI 수요·수출·고용·원자재 가격과 장기금리",
        ]

    lines = [
        "【한눈에 보기】",
        f"• 오늘(확정) | {glance['today']}{glance['vote']}",
        f"• 앞으로(조건부) | {glance['future']}",
        f"• 핵심 이유 | {glance['why']}",
        f"• 쉽게 말해 | {glance['meaning']}",
        f"• 시장 영향(가능성) | {glance['market']}",
        f"• 실제 관측 | {market_summary} · BOJ 단독 영향 단정 불가"
            if reaction_parts else "• 실제 관측 | 발표 전후 비교 가능한 최신 시세 부족 · 아래 시각 확인",
        f"• 다음 확인 | {next_official_check(now)}",
        "",
        "【정책경로】",
        f"- 정책 판정: {emoji} {LEVEL_LABEL[signal.level]} · {signal.note}",
        f"- 시장 의미 | {risk_asset_text}",
        *context_lines,
        "",
        "【직전 결정·위원회】",
        *prior_decision,
        "",
        "【물가·가이던스】",
        *policy_detail,
        "",
        "【시장 반응 | 보도 공개 시점 기준】" if signal.event_type == "parliament_testimony" else "【시장 반응 | 이벤트 이후】",
        "- 실제 관측은 이론적 영향과 다르며, 다른 동시 뉴스·시세 시각의 영향을 포함할 수 있음",
        "- 확인 대상: USD/JPY · Nikkei 225 · Nasdaq 100 선물 · JGB 2년물 · FX 변동성",
        *reaction_lines,
    ]

    if signal.decision_details and signal.event_type=="decision":
        detail=signal.decision_details
        # Preserve every parsed clause and separately label supplied material.
        source_validation=["- 공식 결정문 본문 확인"+(" · 이미지형 PDF 최후수단 추출" if "OCR" in detail.get("extraction_method","") else "") if detail["verification"]=="official" else "- Reuters 실제 결정 보도 확인 · BOJ 전체 공식 PDF 직접 확인 전"]
        more=[]
        for field,label in (("deposit","보완예금금리"),("loan","기준대출금리")):
            if field in detail:
                prev=detail.get("old_"+field)
                more.append(f"- {label}: "+(f"{prev:.2f}% → " if prev is not None else "")+f"{detail[field]:.2f}%")
        if detail.get("effective"): more.append("- 적용일: "+detail["effective"])
        if detail.get("supporters"): more.append("- 찬성: "+", ".join(detail["supporters"]))
        if detail.get("opponents"): more.append("- 반대: "+", ".join(detail["opponents"]))
        more += ["- "+x for x in detail.get("facts",[])]
        if more: lines += ["","【결정문 세부 사항】",*more]
        if detail.get("attachment_facts"):
            lines += ["","【제공 이미지·메모 보완 | 독립 원문 확인 전】",*["- "+x for x in detail["attachment_facts"]]]
        lines += ["",*decision_context_lines(detail.get("policy_context"),signal.policy_rate)]
        lines += ["","【기자회견 확인 조건】",
                  "- 두 동결 위원의 신중론이 다음 인상 간격에 미치는 영향",
                  "- 중동발 유가 상승을 물가 상방 또는 경기 하방 위험 중 어디에 더 반영하는지",
                  "- 엔화 약세가 인상 결정에 어느 정도 영향을 줬는지; 직접 원인 단정 금지"]
    if signal.event_type == "government_notice":
        title = "🏦 BOJ | 정부에 금리 인상 방침 전달 보도"
        # The first extracted fact already contains the meeting, current rate,
        # proposed rate and hike size. Show it once, rather than repeating it.
        evidence = list(signal.notice_evidence)
        main_fact = evidence.pop(0) if evidence else (
            f"현재 금리 {signal.notice_current:.2f}% → 보도상 목표 {signal.notice_target:.2f}% "
            f"(+{(signal.notice_target-signal.notice_current)*100:g}bp)"
        )
        lines = [
            "【핵심 판단】",
            "• " + main_fact,
            f"• 교도통신 취재 — 공식 결정·정부 승인 아님 (최종 결정 예정 {signal.notice_meeting}, 인상폭·표결 미확정)",
        ]
        pricing = market.get("government_notice_pricing")
        if pricing:
            lines.append(f"• 시장 인상 확률 {pricing['probability']:.1f}% (시장금리 기반 추정)")
            lines.append(f"  {pricing['source']} · {pricing['observed']}")
            lines.append(f"  확률 근거: {pricing['url']}")
        else:
            lines.append("• 시장 인상 확률: 해당 회의 최신 원자료 미확인 — 추정값 미사용")
        if evidence:
            lines += ["", "【추가 보도 내용】", *["• " + fact for fact in evidence]]
        lines += [
            "",
            "【시장 해석·실제 반응】",
            "• 인상이 선반영됐다면 인상 자체보다 이후 인상 속도와 실제 엔화 반응이 중요",
            "• 보도 후 실제 관측:",
            *compact_notice_reactions(reaction_lines),
        ]
        if not reaction_lines:
            lines.append("- 공개 후 비교 가능한 유효 시세 확인 전")
        lines.append("※ 관측 시각이 다르며 보도 단독 효과로 단정하지 않음")
        source_validation = ["- 교도통신 기사 본문 확인 · 정부 통보 및 실제 금리 결정 공식 확인 전"]
    if signal.speaker:
        # A speech has neither a policy vote nor a new executed adjustment.
        current, evidence_lines = speech_readable_evidence(signal.speech_evidence)
        governor = signal.speaker == "우에다 가즈오 총재"
        attribution = "총재 공식 정책 설명" if governor else "위원 개인 의견"
        lines = [
            "【핵심 판단】",
            f"• {signal.speaker} {signal.speech_event} ({attribution})",
            *["• " + fact for fact in current],
            f"• {glance['future']}",
        ]
        # The governor's rate fact already says this speech made no new decision.
        # Other speeches retain their separate attribution and decision caveat.
        if not (governor and any("새 금리 결정 없음" in fact for fact in current)):
            lines.append(f"• {glance['meaning']}")
        lines += [
            *evidence_lines,
            "",
            "【시장 영향·실제 반응】",
            f"• 가능성: {glance['market']}",
            "• 실제 관측(자료 공개 시점 대비)",
            *reaction_lines,
        ]
        if not reaction_lines:
            lines.append("- 발표 후 비교 가능한 유효 시세 확인 전")
        lines.append("- 각 시세 관측 시각이 다르며 발언 단독 효과로 단정하지 않음")
        source_validation = [
            "- 공식 연설 본문·핵심 정책 문구 확인" if signal.source == "Bank of Japan" and signal.speech_verified
            else "- 고신뢰 보도 본문 확인 · BOJ 공식 연설 원문 별도 검증",
        ]
        if signal.conference_details:
            cd=signal.conference_details
            source_validation=["- "+cd["basis"],"- BOJ 공식 전체 회견록 12월 21일 공개 예정 · 직접 발언 문구 재검증 필요",
                               "- 기존 중립금리 추정 범위 근거: "+cd["neutral_source"],
                               "- 공식 회견록 일정: "+cd["schedule_source"]]
            lines += ["- 시장 반응 기준: Reuters 기사 공개 15:58:42 KST, 회견 시작 15:30과 별개"]
    if signal.event_type == "government_notice":
        lines += notice_readable_market_lines(market, signal, now)
    elif latest_parts:
        if signal.speaker:
            lines += ["", "【최신 시장 시세·시각】", *["- " + part for part in latest_parts]]
        else:
            lines += ["", "【시장 시세·마지막 확인 시각】", "- " + " | ".join(latest_parts)]
    if signal.event_type == "parliament_testimony":
        lines += [
            "- 반응 해석: 발언의 정확한 시작 시각이 아닌 Reuters 기사 공개 시각을 기준으로 계산",
            "- 각 자산의 마지막 시세 시각이 다를 수 있으므로 BOJ 발언 단독 효과로 단정하지 않음",
        ]

    if signal.event_type != "government_notice":
        jgb2 = market.get("jgb2")
        if jgb2:
            lines += [
                f"- JGB 2년물 {jgb2['value']:.3f}% ({jgb2['date']}) / 직전 대비 {jgb2['change_bp']:+.1f}bp",
                f"  · {jgb2['note']}",
            ]
        else:
            lines.append(f"- JGB 2년물: 확인 불가 — {market.get('jgb2_error', '공식 데이터 없음')}")

        vol = market.get("fx_volatility_proxy")
        if vol:
            lines += [
                f"- FX 단기 변동 프록시: 15분 {vol['m15_abs']:.2f}% / 30분 {vol['m30_abs']:.2f}% / 60분 {vol['m60_abs']:.2f}%",
                "- JYVIX: 자동 수치 미사용 · Cboe 공식 대시보드 별도 확인",
            ]

    if signal.speaker or signal.event_type == "government_notice":
        lines += ["", "【다음 확인 일정】",
                  *["- " + part for part in next_official_check(now).split(" · ")]]
    lines += [
        "",
        "【검증 상태】",
        *source_validation,
    ]
    if signal.outlook_dissenters:
        lines.append(f"- 물가전망 문구 이견: {', '.join(signal.outlook_dissenters)} · {signal.outlook_dissent_view or '방향 확인'}")
    if signal.assessment_vote_for is None and not signal.speaker and signal.event_type != "government_notice":
        policy_vote_label = (
            f"정책금리 표결({signal.vote_for}대{signal.vote_against})"
            if signal.vote_for is not None and signal.vote_against is not None
            else "정책금리 표결"
        )
        lines.append(
            f"- 경제·물가 진단 별도 표결: {policy_vote_label}과 혼합하지 않음 · 별도 원문 명시 때만 표시"
        )

    source_link = decode_google_link(signal.link) if signal.link else ""
    if (
        signal.event_type == "parliament_testimony"
        and signal.source == "Reuters"
        and signal.published.date() == dt.date(2026, 10, 19)
        and "quite close" in signal.title.lower()
        and ("news.google.com" in source_link or not source_link)
    ):
        source_link = REUTERS_BOJ_PARLIAMENT_20261019

    if signal.event_type == "government_notice":
        lines += [f"공개 {label_time(signal.published)} · 조회 {label_time(now)}"]
    elif signal.speaker:
        lines += [
            "※ 정책 결정·조건부 전망·실제 시세, 정책금리·경제물가 진단 표결은 각각 구분.",
            f"공개 {label_time(signal.published)} · 조회 {label_time(now)}",
        ]
    else:
        lines += [
            "",
            "※ 확정된 정책 결정, 조건부 전망, 실제 시장 시세는 구분해 표시합니다.",
            "※ 정책금리 표결과 경제·물가 진단 표결은 별개이며 숫자를 복사하지 않습니다.",
            f"공개 {label_time(signal.published)} · 조회 {label_time(now)}",
        ]
    if signal.decision_details:
        lines=[line.replace("공개 "+label_time(signal.published),signal.decision_details.get("publication_basis","공개")+" "+(label_time(signal.published) if "Reuters" in signal.decision_details.get("publication_basis","") else str(signal.published.date()))) if line.startswith("공개 ") else line for line in lines]
    if source_link:
        if (urllib.parse.urlparse(source_link).hostname or "") == "news.google.com":
            lines.append("- 원문 직접 링크 확인 실패 · 아래는 기사 중계 링크")
        lines.append(f"원문: {source_link}" if "news.google.com" not in source_link else f"보도 중계 링크: {source_link}")

    payload = {
        "level": signal.level,
        "level_label": LEVEL_LABEL[signal.level],
        "reason": reason,
        "signal": asdict(signal),
        "signature": signal_signature(signal),
        "market": market,
        "checked_at_kst": now.isoformat(timespec="seconds"),
        "next_official_check": next_official_check(now),
        "official_statement_detail_verified": signal.official_statement_detail_verified,
        "source_link": source_link,
    }
    return title, "\n".join(lines), payload


def signal_from_payload(payload: dict) -> Signal:
    raw = dict(payload.get("signal") or {})
    raw["published"] = dt.datetime.fromisoformat(str(raw["published"]))
    raw["dissenters"] = tuple(raw.get("dissenters") or ())
    raw["outlook_dissenters"] = tuple(raw.get("outlook_dissenters") or ())
    raw["speech_evidence"] = tuple(raw.get("speech_evidence") or ())
    raw["notice_evidence"] = tuple(raw.get("notice_evidence") or ())
    return Signal(**raw)


def guard_pending_against_state(state_path: pathlib.Path) -> int:
    if not DATA.exists() or not BODY.exists():
        print("BOJ_REMOTE_GUARD=no_pending_alert")
        return 0
    try:
        payload = json.loads(DATA.read_text(encoding="utf-8"))
        remote_state = json.loads(state_path.read_text(encoding="utf-8"))
        signal = signal_from_payload(payload)
    except Exception as exc:
        raise RuntimeError(f"BOJ remote guard input error: {type(exc).__name__}: {exc}")

    ok, reason = should_alert(signal, remote_state, dt.datetime.now(KST))
    if ok:
        # Use the actual remote state, including any delivery intent, not the
        # checkout snapshot when preparing a new request.
        write_json_atomic(STATE, remote_state)
        print(f"BOJ_REMOTE_GUARD=allow reason={reason}")
        return 0

    for path in (TITLE, BODY, DATA, PENDING, CONFIRMED, OUT/"boj_policy_report.png", OUT/"boj_policy_report_chart.json", *OUT.glob("boj_policy_report_*.png")):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    with WATCH.open("a", encoding="utf-8") as handle:
        handle.write(f"원격 최신 상태 재검증: 중복·구형 알림 차단 — {reason}\n")
    print(f"BOJ_REMOTE_GUARD=suppressed reason={reason}")
    return 0


def clear_outputs() -> None:
    for path in (TITLE, BODY, DATA, MARKET, PENDING, CONFIRMED, ATTEMPT, REJECTED, OUT/"boj_policy_report.png", OUT/"boj_policy_report_chart.json", *OUT.glob("boj_policy_report_*.png")):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def finalize() -> int:
    if not ATTEMPT.exists():
        print("BOJ delivery: no Telegram request attempted.")
        return 0
    attempt = json.loads(ATTEMPT.read_text(encoding="utf-8"))
    state = load_state()
    pending = dict(state.get("unconfirmed_deliveries") or {})
    event_id = attempt["event_id"]
    if pending.get(event_id, {}).get("attempt_id") != attempt.get("attempt_id"):
        # A push may have succeeded even if its local acknowledgment was lost.
        if CONFIRMED.exists():
            receipt = json.loads(CONFIRMED.read_text(encoding="utf-8"))
            notice_receipt = ((state.get("government_notice_deliveries") or {}).get(event_id) or {}).get("receipt")
            if valid_delivery_confirmation(receipt, attempt) and (
                state.get("last_delivery") == receipt or (event_id.startswith("government_notice|") and notice_receipt == receipt)
            ):
                print("BOJ receipt already finalized; no state change.")
                return 0
        if REJECTED.exists():
            rejection = json.loads(REJECTED.read_text(encoding="utf-8"))
            if rejection.get("attempt_id") == attempt.get("attempt_id") and state.get("last_delivery_rejection") == rejection:
                print("BOJ explicit rejection already finalized.")
                return 0
        raise RuntimeError("BOJ delivery journal mismatch; preserve remote state")
    if REJECTED.exists():
        rejection = json.loads(REJECTED.read_text(encoding="utf-8"))
        if rejection.get("attempt_id") != attempt.get("attempt_id") or rejection.get("status") != "rejected":
            raise RuntimeError("BOJ Telegram rejection mismatch")
        pending.pop(event_id)
        state["unconfirmed_deliveries"] = pending
        state["last_delivery_rejection"] = rejection
        write_json_atomic(STATE, state)
        print("BOJ delivery explicitly rejected; no successful delivery recorded; eligible for safe retry.")
        return 0
    if not PENDING.exists() or not CONFIRMED.exists():
        print("BOJ delivery unconfirmed; durable intent retained, no success recorded or automatic retry.")
        return 0
    confirmation = json.loads(CONFIRMED.read_text(encoding="utf-8"))
    if not valid_delivery_confirmation(confirmation, attempt):
        raise RuntimeError("BOJ Telegram receipt invalid; retain unconfirmed intent")
    new_state = json.loads(PENDING.read_text(encoding="utf-8"))
    if new_state.get("last_signal_key") != attempt.get("signal_key"):
        raise RuntimeError("BOJ pending signal/Telegram receipt mismatch")
    if state.get("last_signal_key") != attempt.get("baseline_signal_key"):
        raise RuntimeError("BOJ successful baseline changed; receipt retained for reconciliation")
    pending.pop(event_id)
    if (new_state.get("signature") or {}).get("event_type") == "government_notice":
        # Confirmed pre-decision reporting is independent of the last policy
        # event. Preserve the policy baseline and its positive receipt.
        notices = dict(state.get("government_notice_deliveries") or {})
        notices[event_id] = {"receipt": confirmation, "signature": new_state["signature"],
                             "published_at_kst": new_state.get("last_published_at_kst"),
                             "title": new_state.get("last_title")}
        state["government_notice_deliveries"] = notices
        state["unconfirmed_deliveries"] = pending
        write_json_atomic(STATE, state)
        print(f"Finalized BOJ government notice: {STATE} message_id={confirmation['message_id']}")
        return 0
    # Keep older metadata and unresolved deliveries; update the successful
    # baseline only after a positive, matching Telegram message_id.
    prior_member = (state.get("signature") or {}).get("speaker") or member_from_title(str(state.get("last_title") or ""))
    prior_date = parse_state_time(state.get("last_published_at_kst"))
    seen = dict(state.get("delivered_member_events") or {})
    if prior_member and prior_date and state.get("last_signal_key"):
        prior_kind = (state.get("signature") or {}).get("speech_event") or member_event_kind(str(state.get("last_title") or ""))
        seen.setdefault(member_event_id(prior_member, prior_date, prior_kind),
                        {"signal_key": state["last_signal_key"], "confirmed_at_kst": state.get("last_alert_at_kst")})
    if (new_state.get("signature") or {}).get("speaker"):
        # Preserve the positive receipt for the superseded report when a genuine
        # missing-facts correction is sent for the same governor speech.
        previous_receipt = state.get("last_delivery") or {}
        if (prior_member == "우에다 가즈오 총재" and prior_date
            and member_event_id(prior_member, prior_date, prior_kind) == event_id
            and previous_receipt.get("status") == "confirmed"
            and previous_receipt.get("signal_key") == state.get("last_signal_key")
            and type(previous_receipt.get("message_id")) is int
            and previous_receipt["message_id"] > 0):
            corrected = dict(state.get("superseded_delivery_receipts") or {})
            corrected[str(previous_receipt["message_id"])] = previous_receipt
            state["superseded_delivery_receipts"] = corrected
        seen[event_id] = {"signal_key": attempt["signal_key"], "message_id": confirmation["message_id"],
                          "confirmed_at_kst": confirmation["confirmed_at_kst"]}
    # A supplement is not a replacement of the confirmed delivery history.
    # Archive the preceding receipt for the same decision before updating.
    prior_sig=state.get("signature") or {}
    new_sig=new_state.get("signature") or {}
    previous_receipt=state.get("last_delivery") or {}
    new_date=parse_state_time(new_state.get("last_published_at_kst"))
    if (prior_sig.get("event_type")=="decision" and
        (new_sig.get("event_type")=="decision" or new_sig.get("conference_details"))
        and prior_date and new_date and prior_date.date()==new_date.date()
        and previous_receipt.get("status")=="confirmed"
        and previous_receipt.get("signal_key")==state.get("last_signal_key")
        and type(previous_receipt.get("message_id")) is int and previous_receipt["message_id"]>0):
        corrected=dict(state.get("superseded_delivery_receipts") or {})
        corrected[str(previous_receipt["message_id"])]=previous_receipt
        state["superseded_delivery_receipts"]=corrected
    state.update(new_state)
    state["last_alert_at_kst"] = confirmation["confirmed_at_kst"]
    state["unconfirmed_deliveries"] = pending
    state["delivered_member_events"] = seen
    state["last_delivery"] = confirmation
    write_json_atomic(STATE, state)
    print(f"Finalized BOJ policy path state: {STATE} message_id={confirmation['message_id']}")
    return 0


def live_board_terms(now):
    from concurrent.futures import ThreadPoolExecutor
    # The roster page is authoritative; follow only its actual profile links.
    body,error=fetch_text(BOARD_INDEX,UA,timeout=8,attempts=1,accept="text/html,*/*")
    if error or not body:
        record_source_failure(lane="boj_policy_path",source_name="BOJ board roster",source_url=BOARD_INDEX,error=error or "empty response",checked_at=now)
        return []
    urls={}
    for href,label in re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',body,flags=re.I|re.S):
        link=urllib.parse.urljoin(BOARD_INDEX,href)
        loc=urllib.parse.urlparse(link)
        if loc.scheme!="https" or loc.hostname not in {"www.boj.or.jp","boj.or.jp"} or not re.fullmatch(r"/en/about/organization/policyboard/bm_[a-z0-9_]+\.htm",loc.path):
            continue
        label_text=clean(label)
        name=re.sub(r"^.*?Member of the Policy Board\s*[:：]?\s*","",label_text,flags=re.I).strip()
        if name: urls[link]=name
    def get(row):
        link,name=row
        page,err=fetch_text(link,UA,timeout=8,attempts=1,accept="text/html,*/*")
        term=parse_official_board_term(page or "") if not err else None
        if not term:
            return None
        if not dt.date.fromisoformat(term["start"])<=now.date()<=dt.date.fromisoformat(term["end"]):
            return None
        return {"name":name,**term,"source":link}
    with ThreadPoolExecutor(max_workers=4) as pool:
        result=list(pool.map(get,list(urls.items())[:6]))
    return [x for x in result if x is not None]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--finalize", action="store_true")
    parser.add_argument("--guard-state")
    args = parser.parse_args()
    if args.finalize:
        return finalize()
    if args.guard_state:
        return guard_pending_against_state(pathlib.Path(args.guard_state))

    clear_outputs()
    OUT.mkdir(exist_ok=True)
    now = dt.datetime.now(KST)
    signals = enrich_decision_context(collect(now))
    state = load_state()
    print("BOJ_SOURCE_HEALTH=" + json.dumps(SOURCE_HEALTH, ensure_ascii=False))

    # Failed primary retrieval must never be conflated with 'no new event'.
    if not source_health_verified(SOURCE_HEALTH):
        WATCH.write_text(
            f"BOJ 정책경로 원천조회 장애: RSS 및 BOJ 성명 목록 확인 전부 실패 · 조회 {label_time(now)}\n",
            encoding="utf-8",
        )
        raise RuntimeError("BOJ source outage: no successfully parsed RSS or BOJ official index")

    if not signals:
        if state.get("unconfirmed_deliveries"):
            WATCH.write_text("Telegram 전송 결과 미확인 — 원천자료 유효기간 경과 여부와 별개로 확인 필요\n", encoding="utf-8")
            raise RuntimeError("BOJ delivery unconfirmed; reconcile receipt before retry")
        if SOURCE_HEALTH.get("dec18_release_pending") or SOURCE_HEALTH.get("guideline_body_pending") or SOURCE_HEALTH.get("guideline_index_pending"):
            WATCH.write_text("BOJ 12월 18일 결정 원문·실제 보도 확인 대기 — 발표 없음으로 판정하지 않음\n",encoding="utf-8")
            raise RuntimeError("BOJ December decision verification pending")
        if government_notice_source_pending():
            WATCH.write_text("BOJ 정부 통보 보도 원천 조회·본문 확인 미완료 — 새 보도 없음 판정 보류\n", encoding="utf-8")
            raise RuntimeError("BOJ government notice source verification pending")
        if not SOURCE_HEALTH.get("official_rss_ok") or not SOURCE_HEALTH.get("official_index_ok"):
            WATCH.write_text(f"BOJ 공식 원천 조회 부분 장애 — 새 발표 없음 판정 보류 · {label_time(now)}\n", encoding="utf-8")
            raise RuntimeError("BOJ official source verification pending")
        WATCH.write_text(
            f"BOJ 정책경로 변화 감지: 새 고신뢰 신호 없음 · 조회 {label_time(now)}\n",
            encoding="utf-8",
        )
        print(json.dumps({"alerted": False, "reason": "no_signal"}, ensure_ascii=False))
        return 0

    selected: Signal | None = None
    selected_reason = ""
    for signal in signals:
        ok, reason = should_alert(signal, state, now)
        if ok:
            selected = signal
            selected_reason = reason
            break

    if selected and selected.event_type=="decision" and selected.decision_details and not selected.decision_details.get("policy_context"):
        terms=live_board_terms(now)
        if terms:
            detail=dict(selected.decision_details)
            detail["policy_context"]={"terms":terms,"basis":"이번 조회에서 확인한 공식 심의위원 임기; 후임·성향 미확정"}
            # Live contextual enrichment occurs only after selection. Keep the
            # underlying event identity and existing policy classification.
            selected=replace(selected,decision_details=detail)
    top = signals[0]
    market_event = selected or top
    event_time = market_event.published
    if event_time.date() == dt.date(2026, 9, 18):
        if market_event.event_type == "decision":
            event_time = dt.datetime(2026, 9, 18, 12, 1, tzinfo=KST)
        elif market_event.event_type == "press_conference":
            event_time = dt.datetime(2026, 9, 18, 15, 30, tzinfo=KST)
    market = market_context(None if market_event.decision_details and "정확한 공표 시각 미확인" in market_event.decision_details.get("publication_basis","") else event_time)
    if selected and selected.event_type == "government_notice":
        doc, error = fetch_text(NOTICE_PRICING_URL, UA, timeout=10, attempts=1, accept="text/html,*/*")
        pricing = government_notice_pricing(doc or "", selected, now) if not error else None
        if pricing:
            market["government_notice_pricing"] = pricing
        else:
            record_source_failure(lane="boj_policy_path", source_name="BOJ notice market pricing",
                                  source_url=NOTICE_PRICING_URL, error=error or "meeting/rate/time not verified", checked_at=now)
    MARKET.write_text(
        json.dumps(market, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )

    market_ok = []
    market_missing = []
    for key, label in (
        ("usd_jpy", "USD/JPY"),
        ("nikkei", "Nikkei"),
        ("nasdaq_future", "Nasdaq선물"),
        ("jgb2", "JGB2년"),
    ):
        if market.get(key):
            market_ok.append(label)
        else:
            market_missing.append(label)

    runtime_health = {
        "official_statement_detail_verified": bool(top.official_statement_detail_verified),
        "unconfirmed_delivery_count": len(state.get("unconfirmed_deliveries") or {}),
        "top_event_type": top.event_type,
        "top_source": top.source,
        "top_speaker": top.speaker,
        "top_speech_verified": top.speech_verified,
        "top_speech_evidence": list(top.speech_evidence),
        "verified_speech_count": sum(1 for x in signals if x.speech_verified),
        "selected_title": selected.title if selected else None,
        "selected_source": selected.source if selected else None,
        "selected_speaker": selected.speaker if selected else None,
        "policy_rate": top.policy_rate,
        "hike_bp": top.hike_bp,
        "rate_unchanged": top.rate_unchanged,
        "underlying_target_reached": top.underlying_target_reached,
        "vote": [top.vote_for, top.vote_against],
        "dissent_direction": top.dissent_direction,
        "dissenters": list(top.dissenters),
        "outlook_dissenters": list(top.outlook_dissenters),
        "market": {
            "usd_jpy": market.get("usd_jpy"),
            "nikkei": market.get("nikkei"),
            "nasdaq_future": market.get("nasdaq_future"),
            "jgb2": market.get("jgb2"),
            "usd_jpy_event": market.get("usd_jpy_event"),
            "nikkei_event": market.get("nikkei_event"),
            "nasdaq_future_event": market.get("nasdaq_future_event"),
        },
    }
    print("BOJ_RUNTIME_HEALTH=" + json.dumps(runtime_health, ensure_ascii=False, default=str))

    WATCH.write_text(
        (
            f"BOJ 정책경로 변화 감지: 후보 {LEVEL_EMOJI[top.level]} {LEVEL_LABEL[top.level]}\n"
            f"최신 이벤트: {EVENT_LABEL.get(top.event_type, top.event_type)} / {top.source}\n"
            f"공식 원문 상세 검증: {'완료' if (top.official_statement_detail_verified or (top.speaker and top.speech_verified and top.source == 'Bank of Japan')) else '대기'}\n"
            f"시장 교차확인: {', '.join(market_ok) or '없음'}"
            + (f" / 확인 불가: {', '.join(market_missing)}" if market_missing else "")
            + "\n"
            f"판정: {'알림' if selected else '미알림'}"
            + (f" — {selected_reason}" if selected else " — 정책경로 실질 변화 없음")
            + f"\n조회: {label_time(now)}\n"
        ),
        encoding="utf-8",
    )
    if selected is None:
        unresolved = state.get("unconfirmed_deliveries") or {}
        if unresolved:
            with WATCH.open("a", encoding="utf-8") as handle:
                handle.write("\nTelegram 전송 결과 미확인 — 동일 사건 자동 재시도 보류\n")
            print(json.dumps({"alerted": False, "reason": "delivery_unconfirmed",
                              "events": [x.get("title") for x in unresolved.values()]}, ensure_ascii=False))
            raise RuntimeError("BOJ delivery unconfirmed; reconcile receipt before retry")
        blocked_retry = state.get("last_delivery_rejection") or {}
        retry_at = parse_state_time(blocked_retry.get("retry_not_before_kst"))
        if retry_at and now < retry_at and any(delivery_event_id(x) == blocked_retry.get("event_id") for x in signals):
            with WATCH.open("a", encoding="utf-8") as handle:
                handle.write("\nTelegram 명시적 거절 — 안전 재시도 대기\n")
            raise RuntimeError("BOJ delivery explicitly rejected; backoff active")
        pending_speech = [x for x in signals if x.speaker and not x.speech_verified
                          and now - x.published <= dt.timedelta(hours=MEDIA_POLICY_EVENT_MAX_AGE_HOURS)
                          and not same_member_event(x, state)
                          and not any(y.speaker == x.speaker and y.speech_verified
                                      and y.published.date() == x.published.date()
                                      and (y.speech_event == "기자회견") == (x.speech_event == "기자회견")
                                      for y in signals)]
        if pending_speech or SOURCE_HEALTH.get("dec18_conference_pending") or SOURCE_HEALTH.get("dec18_release_pending") or SOURCE_HEALTH.get("guideline_body_pending") or SOURCE_HEALTH.get("guideline_index_pending") or government_notice_source_pending() or not SOURCE_HEALTH.get("official_rss_ok") or not SOURCE_HEALTH.get("official_index_ok"):
            with WATCH.open("a", encoding="utf-8") as handle:
                handle.write("\n원천자료 부분 장애·본문 확인 대기 — 새 정책 없음으로 판정하지 않음\n")
            print(json.dumps({"alerted": False, "reason": "source_verification_pending",
                              "pending_speech": [x.title for x in pending_speech]}, ensure_ascii=False))
            raise RuntimeError("BOJ source verification pending; do not mark as quiet")
        print(json.dumps({"alerted": False, "reason": "no_material_change"}, ensure_ascii=False))
        return 0

    title, body, payload = build(selected, selected_reason, now, market)
    TITLE.write_text(title + "\n", encoding="utf-8")
    BODY.write_text(body + "\n", encoding="utf-8")
    DATA.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")

    PENDING.write_text(
        json.dumps(
            {
                "last_signal_key": selected.key,
                "last_alert_at_kst": now.isoformat(timespec="seconds"),
                "last_published_at_kst": selected.published.isoformat(timespec="seconds"),
                "last_source": selected.source,
                "last_title": selected.title,
                "signature": signal_signature(selected),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    print(
        json.dumps(
            {
                "alerted": True,
                "level": selected.level,
                "event_type": selected.event_type,
                "source": selected.source,
                "reason": selected_reason,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
