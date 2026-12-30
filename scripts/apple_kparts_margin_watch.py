#!/usr/bin/env python3
"""Apple-linked Korean component margin-pressure watch.

Runs inside the existing Apple Duo workflow and appends to the existing
Telegram alert file. It does not create a new delivery route.

Signals
- USD/KRW quarterly-average appreciation pressure using live FX data.
- Explicit operating-profit estimate/consensus revisions for Apple-exposed K-parts.
- Apple / anonymous North American customer component price-cut pressure.
- Explicit Samsung Electro-Mechanics MLCC negotiation resistance, distinct from confirmed price increases.
- Existing Apple DRAM/NAND procurement-price state as cross-context only.

Guardrails
- High-to-low daily FX moves are not substituted for quarterly-average FX.
- Samsung Electro-Mechanics is not treated as a consensus downgrade when a
  report says KRW 650bn is ~9% ABOVE market consensus.
- Anonymous "North American customer" is never silently relabeled as Apple.
- Only explicit estimate/consensus revisions near operating-profit language
  can trigger an earnings-revision alert.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import html
import io
import json
import pathlib
import re
import statistics
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

from fx_api import daily_krw

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "data" / "apple_kparts_margin_watch_state.json"
MEMORY_STATE_PATH = ROOT / "data" / "apple_memory_procurement_watch_state.json"
OUT_DIR = ROOT / "out"
OUT_DIR.mkdir(exist_ok=True)
PENDING_PATH = OUT_DIR / "apple_kparts_margin_watch_pending_state.json"
STATUS_PATH = OUT_DIR / "apple_kparts_margin_watch_status.md"
FRAGMENT_PATH = OUT_DIR / "apple_kparts_margin_watch_alert.html"
MAIN_ALERT_PATH = OUT_DIR / "apple_duo_supply_watch_telegram.txt"
KST = ZoneInfo("Asia/Seoul")

BASELINE_AT_KST = dt.datetime(2026, 9, 27, 17, 5, tzinfo=KST)
BASELINE_SOURCE = "https://www.hankyung.com/article/2026092776221"
LGD_CROSSCHECK = "https://www.newspim.com/news/view/20260915000115"
LGI_CROSSCHECK = "https://www.fnnews.com/news/202609210824330199"
SEMCO_CROSSCHECK = "https://kr.investing.com/news/stock-market-news/article-2099123"
SDC_CROSSCHECK = "https://zdnet.co.kr/view/?no=20260923165035"

BASELINE = {
    "lg_display_op_est_eok": 2572,
    "lg_display_consensus_eok": 4291,
    "lg_display_revision_pct": round((2572 / 4291 - 1) * 100, 1),
    "lg_innotek_op_est_eok": 1501,
    "lg_innotek_consensus_eok": 3112,
    "lg_innotek_revision_pct": round((1501 / 3112 - 1) * 100, 1),
    "semco_op_est_eok": 6500,
    "semco_consensus_comment": "시장 컨센서스·기존 추정치 약 9% 상회 보도",
}

COMPANIES = {
    "LG디스플레이": ("lg디스플레이", "lg display"),
    "LG이노텍": ("lg이노텍", "lg innotek"),
    "삼성디스플레이": ("삼성디스플레이", "samsung display"),
    "삼성전기": ("삼성전기", "samsung electro-mechanics", "semco"),
    "비에이치": ("비에이치", "bh"),
    "자화전자": ("자화전자",),
    "덕우전자": ("덕우전자",),
}

QUERIES = [
    ("ko", '"LG디스플레이" 3분기 영업이익 컨센서스 환율 애플'),
    ("ko", '"LG이노텍" 3분기 영업이익 컨센서스 환율 애플'),
    ("ko", '"삼성디스플레이" 판가 인하 북미 고객 애플 환율'),
    ("ko", '"삼성전기" 3분기 영업이익 컨센서스 환율 MLCC'),
    ("ko", '애플 부품 단가 인하 LG디스플레이 LG이노텍 삼성디스플레이 비에이치'),
    ("ko", '애플 카메라 모듈 FPCB 판가 인하 자화전자 덕우전자 비에이치'),
    ("en", '"Apple" component price cut LG Display LG Innotek Samsung Display'),
    ("en", '"Apple supplier" operating profit estimate Korea component FX'),
    ("ko", '"삼성전기" "애플" MLCC (가격 인하 OR 단가 인하 OR 거부 OR 가격 인상 OR 전용 생산능력) when:14d'),
    ("en", '"Samsung Electro-Mechanics" Apple MLCC (price cut OR price increase OR allocation OR supply agreement) when:14d'),
]

HIGH_SOURCES = (
    "reuters", "bloomberg", "financial times", "wall street journal", "wsj",
    "lg display", "lg이노텍", "samsung", "삼성전자", "삼성전기", "trendforce",
    "fn guide", "fnguide",
)
MID_SOURCES = (
    "한국경제", "hankyung", "뉴스핌", "newspim", "이데일리", "edaily",
    "파이낸셜뉴스", "fnnews", "zdnet", "머니투데이", "매일경제", "서울경제",
    "아주경제", "newsway", "브릿지경제", "alphabiz", "알파경제", "investing", "moneytoday", "money today",
)
LOW_SOURCES = ("notebookcheck", "wccftech", "technobezz", "reddit", "note.com")

DOWN_WORDS = (
    "하향", "낮춘", "낮춰", "밑돌", "하회", "감소", "줄여", "삭감", "lower",
    "below", "cut", "reduced", "down",
)
UP_WORDS = (
    "상향", "상회", "높인", "높여", "증가", "raise", "raised", "above", "up",
)
REVISION_CONTEXT = (
    "기존 추정치", "기존 전망", "기존 컨센서스", "시장 컨센서스", "컨센서스",
    "시장 기대", "눈높이", "consensus", "prior estimate", "previous estimate",
)
OP_WORDS = ("영업이익", "operating profit", "operating income")
PRICE_PRESSURE = (
    "단가 인하", "판가 인하", "가격 인하 압박", "단가 압박", "판가 압박",
    "price cut", "pricing pressure", "lower component price", "price reduction",
)
APPLE_MARKERS = ("apple", "애플")
ANON_APPLE_MARKERS = ("북미 고객", "북미 전략 고객", "north american customer", "north american client")

# A reported negotiation is a leading signal, NOT a completed supply
# agreement. Preserve the reviewed source identity across translated reprints.
MLCC_REFUSAL_KEY = "semco|apple|mlcc|2026-11-29|price-cut-refusal-reported"
MLCC_REPORT_DATE = dt.date(2026, 11, 29)
MLCC_REPORT_URLS = (
    "https://www.mt.co.kr/amp/industry/2026/11/29/2026112911071129790",
    "https://www.mt.co.kr/en/industry/2026/11/29/2026112911071129790",
    "https://www.mt.co.kr/index.php/industry/2026/11/29/2026112911071129790",
)
MLCC_CHINA_URL = "https://wallstreetcn.com/articles/3786988"
MLCC_CHINA_FEED = "https://dedicated.wallstreetcn.com/rss.xml"
MLCC_SEMCO_Q3_URL = "https://samsungsem.com/kr/newsroom/news/view.do?id=10627"
MLCC_TREND_URL = "https://www.trendforce.com/presscenter/news/20261130-13330.html"
MLCC_LEADTIME_URL = "https://securities.miraeasset.com/bbs/maildownload/20261119152209413_154.pdf#page=27"

# Official consumer-memory commitment: a distinct supplier bargaining signal,
# not a Korean component earnings revision or a price-rise forecast.
MICRON_APPLE_KEY = "apple|micron|lpddr5x|modem|2026-12-16|official-agreements"
MICRON_APPLE_AT_KST = dt.datetime(2026, 12, 16, 23, 15, tzinfo=KST)
MICRON_APPLE_OFFICIAL = (
    "https://www.apple.com/newsroom/2026/12/micron-and-apple-expand-partnership-with-american-made-memory/",
    "https://investors.micron.com/news/press-release/2026/Micron-and-Apple-Expand-Partnership-with-American-made-Memory/default.aspx",
    "https://www.globenewswire.com/fr/news-release/2026/12/16/3422694/14450/en/micron-and-apple-expand-partnership-with-american-made-memory.html",
)
MICRON_APPLE_INDEPENDENT = (
    "https://www.channelnewsasia.com/business/micron-apple-expand-partnership-85-billion-deal-us-made-memory-chips-6720786",
    "https://au.investing.com/news/stock-market-news/micron-apple-sign-85-billion-deal-usmade-memory-chips-4838631",
    "https://news.einfomax.co.kr/news/articleView.html?idxno=4449959",
    "https://www.reuters.com/business/retail-consumer/micron-apple-sign-85-billion-deal-us-made-memory-chips-2026-12-16/",
)


# Forecasts are a different evidence class from customer-specific price deals.
SIGMA_Q1_KEY = "sigmaintell|memory|2027q1|2026-12-27|price-divergence"
SIGMA_Q1_DATE = dt.date(2026, 12, 27)
SIGMA_INDEX = "https://www.sigmaintell.com/news.php?cid=42"
SIGMA_Q1_URL = "https://www.sigmaintell.com/news.php?cid=42&id=25218"
SIGMA_Q1_REPORTS = (
    "https://en.sedaily.com/business/2026/12/30/smartphone-memory-splits-mobile-dram-up-21-percent-nand",
    "https://m.10jqka.com.cn/20261228/c683332542.shtml",
    "https://v2.inews24.com/view/9993573",
)
SIGMA_Q4_URL = "https://en.sigmaintell.com/insights/price-trends/405.html"
SIGMA_TREND_URL = "https://www.trendforce.com/presscenter/news/20261229-13376.html"
SIGMA_PRODUCTS = (
    ("LPDDR4X 4GB", 21), ("LPDDR5X 12GB", 13), ("DDR4 2GB", 8),
    ("DDR4 16GB", 6), ("UFS 3.1 256GB", -8),
    ("SSD PCIe 4.0 512GB", -4), ("eMMC 5.1 16GB", -16),
)

FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
UA = "Mozilla/5.0 (compatible; khs-apple-kparts-margin-watch/1.0)"


def _clean(v: str | None) -> str:
    s = html.unescape(v or "")
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _norm(v: str) -> str:
    s = _clean(v).lower()
    s = re.sub(r"[^0-9a-z가-힣%.$~+\-]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _source_rank(source: str) -> int:
    s = _norm(source)
    if any(x in s for x in HIGH_SOURCES):
        return 3
    if any(x in s for x in MID_SOURCES):
        return 2
    if any(x in s for x in LOW_SOURCES):
        return 0
    return 1


def _parse_date(v: str | None) -> dt.datetime | None:
    try:
        x = parsedate_to_datetime(v or "")
        if x.tzinfo is None:
            x = x.replace(tzinfo=dt.timezone.utc)
        return x.astimezone(KST)
    except Exception:
        return None


def _rss_url(lang: str, query: str) -> str:
    if lang == "ko":
        params = {"q": query, "hl": "ko", "gl": "KR", "ceid": "KR:ko"}
    else:
        params = {"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"}
    return "https://news.google.com/rss/search?" + urllib.parse.urlencode(params)


def _fetch(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml,text/csv,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _fingerprint(item: dict) -> str:
    base = f"{_norm(item.get('title',''))}|{_norm(item.get('source',''))}"
    return hashlib.sha256(base.encode()).hexdigest()[:24]


def _company_names(blob: str) -> list[str]:
    low = blob.lower()
    out = []
    for name, aliases in COMPANIES.items():
        if any(alias.lower() in low for alias in aliases):
            out.append(name)
    return out


def _revision_stage(revision_pct: float) -> int:
    if revision_pct <= -25:
        return 3
    if revision_pct <= -10:
        return 2
    if revision_pct >= 10:
        return 1
    return 0


def _fx_bucket(qoq_pct: float | None) -> str:
    if qoq_pct is None:
        return "unknown"
    if qoq_pct <= -5:
        return "orange"
    if qoq_pct <= -3:
        return "yellow"
    return "normal"


def _extract_revision(blob: str) -> list[dict]:
    low = blob.lower()
    if not any(word in low for word in OP_WORDS):
        return []

    companies = _company_names(blob)
    if not companies:
        return []

    out: list[dict] = []
    for m in re.finditer(r"(\d{1,3}(?:\.\d+)?)\s*%", blob):
        window = blob[max(0, m.start() - 180): min(len(blob), m.end() + 180)]
        wlow = window.lower()
        if not any(x in wlow for x in OP_WORDS):
            continue
        if not any(x in wlow for x in REVISION_CONTEXT):
            continue
        value = abs(float(m.group(1)))
        direction = 0
        if any(x in wlow for x in DOWN_WORDS):
            direction = -1
        if any(x in wlow for x in UP_WORDS) and not any(x in wlow for x in DOWN_WORDS):
            direction = 1
        if not direction:
            continue
        revision = round(direction * value, 1)
        for company in companies:
            aliases = COMPANIES[company]
            if any(a.lower() in wlow for a in aliases):
                out.append({"company": company, "revision_pct": revision})
    unique = {}
    for row in out:
        key = (row["company"], row["revision_pct"])
        unique[key] = row
    return list(unique.values())


def _extract_pricing_pressure(blob: str) -> dict | None:
    low = blob.lower()
    if not any(x in low for x in PRICE_PRESSURE):
        return None
    companies = _company_names(blob)
    if not companies:
        return None
    named = any(x in low for x in APPLE_MARKERS)
    anonymous = any(x in low for x in ANON_APPLE_MARKERS)
    if not (named or anonymous):
        return None
    return {
        "companies": companies,
        "customer": "Apple" if named else "북미 고객(실명 미확인)",
        "named_customer": named,
    }



def _mlcc_refusal_kind(blob: str) -> str | None:
    text = _clean(blob)
    if not re.search(r"삼성전기|Samsung\s+Electro[- ]Mechanics|三星电机|三星電機", text, re.I):
        return None
    if not re.search(r"(?<![A-Za-z0-9])MLCC(?![A-Za-z0-9])|적층세라믹|多层陶瓷|多層陶瓷", text, re.I):
        return None
    cut = bool(re.search(r"단가\s*인하|가격\s*인하|판가\s*인하|깎아달라|price[- ]cut|"
                         r"reduction\s+in.{0,35}(?:unit\s+)?prices?|lower.{0,30}prices?|"
                         r"降价|降價|压价|壓價", text, re.I))
    refusal = bool(re.search(r"거부|거절|선을\s*그|양보하지|(?:^|[\s\"'])no(?:[\s\"'.!]|$)|"
                             r"reject(?:ed|s|ion)?|refus(?:ed|es|al)|拒绝|拒絕", text, re.I))
    if not cut or not refusal:
        return None
    # Exclude hypothetical questions/forecast-only headlines and negations
    # that do not actually report a refusal.
    if re.search(r"거부하지\s*않|거부한\s*것은\s*아니|(?:did|does)\s+not\s+"
                 r"(?:reject|refuse)|否认.{0,35}拒绝", text, re.I):
        return None
    # Tie the customer identity to the actual refusal clause. An Apple CEO
    # quote or another story elsewhere on an anonymous article is not proof
    # that the unnamed customer in this negotiation was Apple.
    named_rx = r"\bApple\b|애플|苹果|蘋果"
    anonymous_rx = r"글로벌\s*빅테크|글로벌\s*대형\s*기업|global\s+(?:big\s*tech|technology\s+buyer)"
    cut_rx = (r"단가\s*인하|가격\s*인하|판가\s*인하|깎아달라|price[- ]cuts?|"
              r"reduction\s+in.{0,35}(?:unit\s+)?prices?|lower.{0,30}prices?|降价|降價|压价|壓價")
    reject_rx = r"거부|거절|선을\s*그|양보하지|(?:^|[\s\"'])no(?:[\s\"'.!]|$)|reject(?:ed|s|ion)?|refus(?:ed|es|al)|拒绝|拒絕"
    clauses = re.split(r"[.!?。！？;；]+", text)
    matched = [clause for clause in clauses
               if re.search(cut_rx, clause, re.I) and re.search(reject_rx, clause, re.I)]
    if any(re.search(named_rx, clause, re.I) for clause in matched):
        return "named_report"
    if any(re.search(anonymous_rx, clause, re.I) for clause in matched):
        return "anonymous_report"
    return None


def _mlcc_direct_text(url: str, fetcher=None) -> str:
    raw = (fetcher or _fetch)(url, timeout=9).decode("utf-8", "replace")
    raw = re.sub(r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>", " ", raw,
                 flags=re.I | re.S)
    return _clean(raw)


def _mlcc_original_report(fetcher=None) -> tuple[dict | None, dict]:
    """Resolve the exact 11/29 story, not a generic search-result keyword.

    MoneyToday versions differ in naming the customer. A same-origin
    translation or a Chinese reprint does not constitute a second independent
    confirmation of the negotiation itself.
    """
    named = []
    anonymous = []
    bodies = {}
    errors = []
    for url in MLCC_REPORT_URLS:
        try:
            body = _mlcc_direct_text(url, fetcher)
        except Exception as exc:
            errors.append(f"MoneyToday:{type(exc).__name__}")
            continue
        kind = _mlcc_refusal_kind(body)
        # Full article must include allocation economics, rather than a
        # headline, related-story navigation, or a company-name-only result.
        if not kind or not re.search(
            r"(?:전용|별도|맞춤형|전담).{0,35}(?:생산|물량|배정)|"
            r"(?:allocat|reserv|dedicat).{0,65}(?:production|capacity)|"
            r"(?:production|capacity).{0,65}(?:allocat|reserv|dedicat)|专用产能",
            body, re.I,
        ):
            errors.append("MoneyToday:article_content_unverified")
            continue
        bodies[url] = body
        (named if kind == "named_report" else anonymous).append(url)
        # Keep one named version plus the current canonical article to
        # detect the named/anonymous wording discrepancy.
        if named and anonymous:
            break
    china = ""
    china_kind = ""
    if not named:
        try:
            body = _mlcc_direct_text(MLCC_CHINA_URL, fetcher)
            if _mlcc_refusal_kind(body) == "named_report" and re.search(r"专用产能|分配产能|專用產能", body):
                china = MLCC_CHINA_URL
                china_kind = "direct_article"
                bodies[china] = body
            else:
                errors.append("WallstreetCN:article_content_unverified")
        except Exception as exc:
            errors.append(f"WallstreetCN:{type(exc).__name__}")
        if not china:
            try:
                raw = (fetcher or _fetch)(MLCC_CHINA_FEED, timeout=9)
                root = ET.fromstring(raw)
                for node in root.findall(".//item"):
                    url = _clean(node.findtext("link"))
                    if urllib.parse.urlparse(url).path.rstrip("/") != "/articles/3786988":
                        continue
                    if (urllib.parse.urlparse(url).hostname or "").lower() not in {"wallstreetcn.com", "www.wallstreetcn.com"}:
                        continue
                    body = _clean((node.findtext("title") or "") + " " + (node.findtext("description") or ""))
                    if _mlcc_refusal_kind(body) == "named_report" and re.search(r"专用产能|分配产能|專用產能", body):
                        china = url
                        china_kind = "publisher_rss_exact_item"
                        bodies[china] = body
                        break
                if not china:
                    errors.append("WallstreetCN:exact_feed_item_unverified")
            except Exception as exc:
                errors.append(f"WallstreetCN_feed:{type(exc).__name__}")
    # A direct named version is required for an Apple-specific claim.
    # If only the anonymous version is accessible, keep the event unconsumed.
    if not named and not china:
        return None, {"status": "named_report_unverified", "errors": errors,
                      "anonymous_source": bool(anonymous)}
    lead_url = named[0] if named else china
    body = bodies[lead_url]
    nums = {}
    if re.search(r"40\s*(?:주|weeks?|周|週)", body, re.I) and re.search(r"12\s*(?:주|weeks?|周|週)", body, re.I):
        nums["leadtime_weeks"] = [12, 40]
    if re.search(r"25\s*[%％]?\s*[-~–—至到]\s*30\s*[%％]", body):
        nums["consumer_hike_pct"] = [25, 30]
    if re.search(r"10\s*[%％]?\s*[-~–—至到]\s*20\s*[%％]", body):
        nums["ai_hike_pct"] = [10, 20]
    return {"source": lead_url, "source_kind": "direct_article" if named else china_kind,
            "anonymous_versions": anonymous, "numbers": nums,
            "source_grade": "direct_named_media_report_not_company_confirmation",
            "same_origin_reprints_not_independent": True}, {
        "status": "named_media_report_verified", "errors": errors,
        "anonymous_source": bool(anonymous)}


def _mlcc_context(fetcher=None) -> dict:
    # These are independent confirmations of industry conditions, never
    # confirmation of the named Apple negotiation or a new customer contract.
    out = {"semco_q3": "unverified", "trendforce_nov30": "unverified"}
    try:
        body = _mlcc_direct_text(MLCC_SEMCO_Q3_URL, fetcher)
        if ("MLCC" in body and re.search(r"1조\s*8,?830억", body)
                and re.search(r"장기공급계약", body)):
            out["semco_q3"] = "verified"
    except Exception as exc:
        out["semco_q3"] = "fetch_failed:" + type(exc).__name__
    try:
        body = _mlcc_direct_text(MLCC_TREND_URL, fetcher)
        if (re.search(r"20\s*[-–—]\s*25\s*%", body)
                and re.search(r"consumer.{0,140}(?:MLCC|electronics)", body, re.I)
                and re.search(r"5\s*%\s*QoQ", body, re.I)
                and re.search(r"first half of 2027", body, re.I)):
            out["trendforce_nov30"] = "verified"
    except Exception as exc:
        out["trendforce_nov30"] = "fetch_failed:" + type(exc).__name__
    return out


def _mlcc_report_signal(state: dict, now: dt.datetime, fetcher=None) -> tuple[dict | None, dict]:
    if MLCC_REFUSAL_KEY in (state.get("seen_fact_keys") or []):
        return None, {"status": "already_checkpointed"}
    if not MLCC_REPORT_DATE <= now.date() <= MLCC_REPORT_DATE + dt.timedelta(days=14):
        return None, {"status": "outside_reviewed_report_window"}
    evidence, health = _mlcc_original_report(fetcher)
    if not evidence:
        return None, health
    context = _mlcc_context(fetcher)
    health["context_sources"] = context
    # Separate direct press evidence from the official industry context. Never
    # assert that official materials prove the Apple-specific claim.
    evidence["context_sources"] = context
    return evidence, health


def _mlcc_report_alert(evidence: dict) -> str:
    nums = evidence.get("numbers") or {}
    ctx = evidence.get("context_sources") or {}
    lines = [
        "<b>[애플 부품 선행경보] 삼성전기 MLCC 가격 협상력 변화</b>",
        "11월 29일 취재 보도 · 11월 30일 중국 재보도",
        "확인 단계: 언론 보도 / 계약 미확정",
        "",
        "<b>■ 핵심 변화</b>",
        "삼성전기가 애플의 MLCC(적층세라믹커패시터) 가격 인하 요구를 거부한 것으로 전해졌습니다.",
        "단가 인상 없이는 애플 전용 생산능력을 배정할 실익이 낮다는 판단입니다.",
    ]
    metrics = []
    if nums.get("leadtime_weeks") == [12, 40]:
        metrics.extend([
            "• 업계 납기: <b>12주 → 40주</b> (미래에셋증권 인용)",
            "  삼성전기 개별 고객의 확정 납기는 아닙니다.",
        ])
    if nums.get("consumer_hike_pct") == [25, 30]:
        metrics.extend([
            "• 일부 소비자용 가격: <b>+25~30%</b> (2026년 4분기 전망)",
            "  전체 MLCC·애플 계약 단가의 확정 인상률은 아닙니다.",
        ])
    if nums.get("ai_hike_pct") == [10, 20]:
        metrics.append("• 일부 AI 서버용 가격: <b>+10~20%</b> (전망)")
    if metrics:
        lines.extend(["", "<b>■ MLCC 가격·납기 변화</b>", *metrics])
    if ctx.get("semco_q3") == "verified":
        lines.extend([
            "",
            "<b>■ 삼성전기 공식 실적</b>",
            "• 3분기 컴포넌트 매출: <b>1조8,830억원</b>",
            "• 전년 대비: <b>+36%</b> (10월 28일 공식 발표)",
            "• AI 고부가 제품 공급·장기공급계약 확대: 공식 확인",
        ])
    if ctx.get("trendforce_nov30") == "verified":
        lines.extend([
            "",
            "<b>■ 수요 변화 — 트렌드포스 11월 30일 전망</b>",
            "• 2026년 4분기 일본·한국 업체 소비자용 주문: <b>-20~25%</b> (전분기 대비)",
            "• 2027년 1분기 AI 완제품 주문: <b>약 +5%</b> (전분기 대비)",
            "• AI용 공급 부족: <b>2027년 상반기까지</b> 지속 전망",
        ])
    lines.extend([
        "",
        "<b>■ 쉽게 해석하면</b>",
        "AI 서버용 고사양 제품 생산의 기회비용이 높아져 저수익 애플 전용 물량을 우선 배정할 유인이 줄어듭니다.",
        "소비자 수요 둔화·현물가 약세와 일부 계약가격 인상은 동시에 나타날 수 있습니다.",
        "",
        "<b>■ 확인 수준 및 위험</b>",
        "• 삼성전기·애플의 공식 확인, 애플 협상 자체는 미확인.",
        "• 인상 합의·실제 공급계약·배정물량·매출은 미확인입니다.",
        "• '최초 거부'는 업계 보도이며 회사의 공식 역사 확인은 아닙니다.",
    ])
    if evidence.get("source_kind") == "publisher_rss_exact_item":
        lines.append("• 발행처 RSS에서 해당 기사 식별자·본문 요약을 확인했습니다. 원문 전체 열람은 아닙니다.")
    if evidence.get("anonymous_versions"):
        lines.append("• 동일 머니투데이 기사 중 글로벌 빅테크로 익명 처리한 판본도 존재합니다. 애플 실명은 보도상 주장입니다.")
    lines.extend([
        "",
        "<b>■ 다음 확인</b>",
        "① 애플의 가격 수용·거부·재협상",
        "② 실제 계약단가·배정물량",
        "③ 고사양·범용 제품별 재고·가동률·가격",
        "④ 다른 공급사로의 이원화",
        "보고서·재인용은 동일 사건으로 처리합니다.",
        "",
        "<b>■ 출처</b>",
    ])
    source_label = ("발행처 RSS 해당 기사" if evidence.get("source_kind") == "publisher_rss_exact_item"
                    else "직접 확인 보도")
    semco_label = ("삼성전기 3분기 공식 자료" if ctx.get("semco_q3") == "verified"
                   else "삼성전기 공식 자료 (확인 미완료)")
    trend_label = ("11/30 트렌드포스" if ctx.get("trendforce_nov30") == "verified"
                   else "11/30 트렌드포스 (확인 미완료)")
    lines.extend([
        f'<a href="{html.escape(evidence["source"], quote=True)}">{source_label}</a>',
        f'<a href="{MLCC_SEMCO_Q3_URL}">{semco_label}</a>',
        f'<a href="{MLCC_TREND_URL}">{trend_label}</a>',
    ])
    return "\n".join(lines)


def _micron_contract_body(text):
    """Strict exact-release extraction; related articles and generic matches fail."""
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    text = text.replace("’", "'")
    required = (
        r"Micron and Apple expand partnership with American-made memory",
        r"(?:December|Dec\.?)\s+16,\s*2026",
        r"set of strategic agreements",
        r"approximately\s+\$8\.5\s+billion\s+in direct financial commitments",
        r"memory product purchases",
        r"Apple'?s in-house 5G cellular modems",
        r"Manassas,\s*Virginia",
        r"1\s*(?:α|alpha|-\s*alpha)",
        r"first production of LPDDR5X in the United States",
        r"production is expected to begin in 2028 and last beyond 2030",
    )
    if not all(re.search(pattern, text, re.I) for pattern in required):
        return None
    data = {"commitment_usd_bn": 8.5, "product": "LPDDR5X", "process": "1α",
            "application": "애플 자체 설계 5G 통신 모뎀", "site": "미국 버지니아주 매너서스",
            "production_start_year": 2028, "production_beyond_year": 2030,
            "stage": "official_agreements_production_planned"}
    optional = {
        "expansion_min_usd_bn": (r"invest more than \$1 billion to expand capacity", 1),
        "virginia_total_min_usd_bn": (r"total investment in Virginia to more than \$3\.5 billion", 3.5),
        "jobs_min": (r"more than 3,100 direct manufacturing and community jobs", 3100),
        "apple_us_commitment_usd_bn": (r"\$600 billion commitment to the U\.S\.", 600),
        "micron_us_commitment_min_usd_bn": (r"invest more than \$250 billion in U\.S\. memory manufacturing", 250),
    }
    for key, (pattern, value) in optional.items():
        if re.search(pattern, text, re.I):
            data[key] = value
    return data


def _micron_contract_independent(text):
    text = text.replace("’", "'")
    english = (r"\bMicron\b", r"\bApple\b", r"\$8\.5\s*billion",
               r"\bLPDDR5X\b", r"\bmodems?\b", r"\b2028\b",
               r"(?:Dec(?:ember)?\.?\s+16|16\s+Dec(?:ember)?|17/12/2026)")
    korean = (r"마이크론", r"애플", r"85억\s*달러", r"LPDDR5X", r"모뎀",
              r"2028년", r"2026[.\-/]12[.\-/]16")
    return any(all(re.search(p, text, re.I) for p in patterns)
               for patterns in (english, korean))


def _micron_other_watch_status():
    # Read-only: never modify the separate memory procurement watcher.
    # A generic Micron key cannot prove this event was delivered, so hold for
    # reconciliation instead of sending another copy into the same chat.
    try:
        other = json.loads(MEMORY_STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(other, dict) or not isinstance(other.get("seen_fact_keys"), list):
            return "other_state_unverified"
    except Exception:
        return "other_state_unverified"
    keys = [str(k).lower() for k in other["seen_fact_keys"]]
    if MICRON_APPLE_KEY in keys:
        return "other_exact_checkpoint"
    if any("micron" in k for k in keys):
        return "other_micron_key_requires_reconciliation"
    return "no_micron_checkpoint_found"


def _micron_contract_signal(state, now, fetcher=None, other_status=None):
    if MICRON_APPLE_KEY in (state.get("seen_fact_keys") or []):
        return None, {"status": "already_checkpointed"}
    if now < MICRON_APPLE_AT_KST:
        return None, {"status": "before_official_announcement"}
    # Recovery window uses the actual announcement timestamp, not the article
    # crawl time. Do not consume failed/unverified sources.
    if now > MICRON_APPLE_AT_KST + dt.timedelta(days=14):
        return None, {"status": "outside_reviewed_report_window"}
    other = other_status if other_status is not None else _micron_other_watch_status()
    if other != "no_micron_checkpoint_found":
        return None, {"status": other}
    errors, official, data = [], None, None
    for url in MICRON_APPLE_OFFICIAL:
        try:
            body = _mlcc_direct_text(url, fetcher)
            data = _micron_contract_body(body)
            if data:
                official = url
                break
            errors.append("issuer_release:content_unverified")
        except Exception as exc:
            errors.append("issuer_release:" + type(exc).__name__)
    if not data:
        return None, {"status": "official_release_unverified", "errors": errors}
    independent = None
    for url in MICRON_APPLE_INDEPENDENT:
        try:
            if _micron_contract_independent(_mlcc_direct_text(url, fetcher)):
                independent = url
                break
            errors.append("independent_report:content_unverified")
        except Exception as exc:
            errors.append("independent_report:" + type(exc).__name__)
    if not independent:
        return None, {"status": "independent_report_unverified",
                      "official_source": official, "errors": errors}
    return {**data, "source": official, "independent_source": independent,
            "announced_at_kst": MICRON_APPLE_AT_KST.isoformat(timespec="seconds")}, {
        "status": "official_contract_verified", "errors": errors,
        "other_watch": other}


def _micron_contract_alert(evidence, fx):
    def money(value):
        label = f"{value * 10:g}억달러"
        if fx.get("latest_status") == "verified" and fx.get("latest_rate") is not None:
            label += f" (약 {value * 10 * fx['latest_rate']:,.0f}억원)"
        return label
    lines = [
        "<b>[애플 부품 | 공급망 협상력 변화] 마이크론 미국산 LPDDR5X 계약</b>",
        "12월 16일 미국 공식 발표 / 한국시간 12월 16일 23:15",
        "",
        "<b>■ 핵심: 공식 전략적 계약 / 생산 예정</b>",
        f"직접 금융 약정: <b>약 {money(evidence['commitment_usd_bn'])}</b>",
        "애플 자체 설계 5G 통신 모뎀용 LPDDR5X 공동개발·구매 약정입니다.",
        "",
        "<b>■ 생산 일정</b>",
        "1α 공정 · 미국 버지니아주 매너서스",
        "2026년 계약 발표 → <b>2028년 생산 시작 예정</b> → 2030년 이후까지",
        "미국 내 첫 LPDDR5X 생산 계획 / 전체 아이폰 작업용 D램 계약과 구분",
    ]
    if evidence.get("expansion_min_usd_bn") is not None:
        lines.append(f"• 추가 생산능력 투자: <b>{money(evidence['expansion_min_usd_bn'])} 초과</b>")
    if evidence.get("virginia_total_min_usd_bn") is not None:
        lines.append(f"• 버지니아 누적 투자: <b>{money(evidence['virginia_total_min_usd_bn'])} 초과</b>")
    if evidence.get("jobs_min") is not None:
        lines.append(f"• 직접 제조·지역사회 일자리: {evidence['jobs_min']:,}개 초과 지원 계획")
    if evidence.get("apple_us_commitment_usd_bn") is not None:
        lines.append(f"• 애플 미국 투자 약정: {money(evidence['apple_us_commitment_usd_bn'])}")
    if evidence.get("micron_us_commitment_min_usd_bn") is not None:
        lines.append(f"• 마이크론 미국 제조·연구개발 투자 약정: {money(evidence['micron_us_commitment_min_usd_bn'])} 초과")
    lines.extend([
        "",
        "<b>■ 산업·실적 의미</b>",
        "AI 메모리 공급 제약이 소비자용 메모리 확보에도 영향을 주고 있다는 신호입니다.",
        "동시에 애플의 미국산 공급망 확보 목적이 있습니다. 가격 인상·국내 경쟁사 공급 축소를 확정하지 않습니다.",
        "",
        "<b>■ 미공개·다음 확인</b>",
        "연도별 구매액·물량·단가·최저가격 보장·선수금·취소 조건 미공개.",
        "공장 증설·고객 검증·2028년 생산·실제 납품 및 국내 업체 계약가를 추적합니다.",
        "약정 총액은 현재 매출·현금 수령액이 아닙니다.",
        "",
        "<b>■ 출처</b>",
        f'<a href="{html.escape(evidence["source"], quote=True)}">기업 공식 발표</a>',
        f'<a href="{html.escape(evidence["independent_source"], quote=True)}">독립 보도</a>',
    ])
    if fx.get("latest_status") == "verified" and fx.get("latest_rate") is not None:
        lines.append(f"환산: {fx['latest_rate']:,.2f}원/달러 ({html.escape(str(fx.get('latest_date')))}, {html.escape(str(fx.get('latest_source')))})")
    else:
        lines.append("원화 환산: 기준환율 조회 실패로 미산출")
    return "\n".join(lines)


def _sigma_q1_values(text):
    """Validate product, capacity, direction and magnitude together.
    The reviewed release has seven comparable forecasts, never actual prices.
    Do not use a percent elsewhere in an article as a product price.
    """
    t = re.sub(r"\s+", " ", text)
    t = re.sub(r"[\u2010-\u2015\u2212]", "-", t)
    if not re.search(r"Sigma\s*Intell|群智咨询|시그마인텔", t, re.I):
        return None
    if not re.search(r"2027.{0,12}(?:Q1|一季度|1분기)|(?:Q1|first quarter|1분기).{0,24}2027|27Q1|first quarter of next year|내년 1분기|明年一季度", t, re.I):
        return None
    # These patterns match the actual reviewed Chinese and English reporting
    # (including a paired 'respectively' clause) and the Korean syndication.
    checks = (
        (r"LPDDR4X.{0,40}4\s*GB.{0,55}环比上涨\s*21\s*%.*?LPDDR5X.{0,40}12\s*GB.{0,55}上涨\s*13\s*%",
         r"LPDDR4X.{0,55}4\s*GB.{0,35}and LPDDR5X.{0,55}12\s*GB.{0,90}rise\s*21\s*%\s*and\s*13\s*%",
         r"LPDDR4X.{0,30}4\s*GB.{0,35}LPDDR5X.{0,30}12\s*GB.{0,90}각각\s*21\s*%\s*,\s*13\s*%\s*상승"),
        (r"DDR4.{0,60}16\s*Gb\s*[\(（]\s*2\s*GB\s*[\)）]\s*DDR4.{0,40}上涨\s*8\s*%.{0,25}16\s*GB\s*DDR4.{0,35}上涨\s*6\s*%",
         r"16\s*Gb\s*[\(（]\s*2\s*GB\s*[\)）]\s*DDR4.{0,35}上涨\s*8\s*%.{0,25}16\s*GB\s*DDR4.{0,35}上涨\s*6\s*%",
         r"DDR4\s*2\s*GB\s*and\s*16\s*GB.{0,65}rise\s*8\s*%\s*and\s*6\s*%",
         r"DDR4.{0,30}16\s*기가비트\s*[\(（]Gb[\)）].{0,40}16\s*기가바이트\s*[\(（]GB[\)）].{0,60}각각\s*8\s*%\s*,\s*6\s*%\s*오를"),
        (r"256\s*GB\s*UFS\s*3\.1.{0,35}下跌\s*8\s*%",
         r"UFS\s*[\)）]?\s*3\.1\s*256\s*GB.{0,180}fall\s*8\s*%",
         r"256\s*GB\s*UFS\s*3\.1.{0,35}하락",
         r"16\s*GB\s*eMMC\s*5\.1.{0,35}256\s*GB\s*UFS\s*3\.1.{0,80}각각\s*16\s*%\s*,\s*8\s*%\s*하락"),
        (r"512\s*GB\s*PCIe\s*4\.0\s*SSD.{0,40}回落\s*4\s*%",
         r"consumer.{0,60}solid-state drive\s*[\(（]SSD[\)）]\s*512\s*GB.{0,140}fall\s*4\s*%",
         r"512\s*GB\s*PCIe\s*4\.0.{0,60}4\s*%\s*내릴"),
        (r"16\s*GB\s*eMMC\s*5\.1.{0,45}下跌\s*16\s*%",
         r"eMMC\s*[\)）]?\s*5\.1\s*16\s*GB.{0,140}drop\s*16\s*%",
         r"16\s*GB\s*eMMC\s*5\.1.{0,35}256\s*GB\s*UFS\s*3\.1.{0,80}각각\s*16\s*%\s*,\s*8\s*%\s*하락"),
    )
    if not all(any(re.search(p, t, re.I) for p in group) for group in checks):
        return None
    # Korean loose UFS wording above is not sufficient alone: explicitly
    # require its value in the same UFS clause or the exact paired sentence.
    if not any(re.search(p, t, re.I) for p in (checks[2][0], checks[2][1], checks[2][3],
                   r"UFS.{0,40}256\s*GB.{0,80}8\s*%\s*하락")):
        return None
    return dict(SIGMA_PRODUCTS)


def _sigma_index_verified(text):
    return bool(re.search(
        r"价格错位.{0,35}DRAM\s*续涨.{0,35}NAND\s*回调.{0,30}2027年一季度Memory价格风向标.{0,1300}发布日期[：:\s]*2026-12-27",
        text, re.I))


def _sigma_trend_verified(text):
    return all(re.search(p, text, re.I) for p in (
        r"29\s+December\s+2026", r"1Q27",
        r"Conventional DRAM contract prices.{0,90}rise by 3\s*[-–—]\s*8\s*%",
        r"NAND Flash contract prices.{0,90}decline by 3\s*[-–—]\s*8\s*%",
        r"LPDDR4X and LPDDR5X.{0,160}contract prices",
        r"enterprise SSD contract prices.{0,110}remain flat",
        r"rising prices amid shrinking transaction volumes",
    ))


def _sigma_previous_values(text):
    if not re.search(r"2026Q4|26Q4", text, re.I):
        return {}
    if re.search(r"LPDDR4X.{0,25}4\s*GB.{0,40}increases by\s*5\.3\s*%", text, re.I) and \
       re.search(r"LPDDR5X.{0,30}12\s*GB.{0,50}narrows to\s*4\.2\s*%", text, re.I):
        return {"LPDDR4X 4GB": 5.3, "LPDDR5X 12GB": 4.2}
    return {}


def _sigma_forecast_signal(state, now, fetcher=None):
    if SIGMA_Q1_KEY in (state.get("seen_fact_keys") or []):
        return None, {"status": "already_checkpointed"}
    if not SIGMA_Q1_DATE <= now.date() <= SIGMA_Q1_DATE + dt.timedelta(days=14):
        return None, {"status": "outside_reviewed_report_window"}
    # Same-origin reports do not create another fact key. Verify other Apple
    # watcher state read-only, without claiming a generic old 30% price
    # acceptance record is this new seven-product forecast.
    try:
        other = json.loads(MEMORY_STATE_PATH.read_text(encoding="utf-8"))
        keys = other.get("seen_fact_keys")
        if not isinstance(keys, list):
            raise ValueError("other watcher keys unavailable")
    except Exception as exc:
        return None, {"status": "other_state_unverified", "errors": [type(exc).__name__]}
    if SIGMA_Q1_KEY in keys:
        return None, {"status": "other_exact_checkpoint"}
    if any("sigma" in str(k).lower() and re.search(r"q1|1q", str(k), re.I) for k in keys):
        return None, {"status": "other_sigma_key_requires_reconciliation"}
    errors = []
    def read(url):
        try:
            return _mlcc_direct_text(url, fetcher)
        except Exception as exc:
            errors.append(type(exc).__name__ + ":" + urllib.parse.urlparse(url).hostname)
            return ""
    full = read(SIGMA_Q1_URL)
    values = _sigma_q1_values(full)
    source, kind = SIGMA_Q1_URL, "publisher_full_article"
    report_text = full
    if values is None:
        errors.append("sigma_full_article_unverified")
        if not _sigma_index_verified(read(SIGMA_INDEX)):
            return None, {"status": "publisher_release_unverified", "errors": errors}
        for url in SIGMA_Q1_REPORTS:
            body = read(url)
            values = _sigma_q1_values(body)
            if values is not None:
                source, kind, report_text = url, "publisher_index_plus_attributed_report", body
                break
        else:
            return None, {"status": "forecast_numbers_unverified", "errors": errors}
    if not _sigma_trend_verified(read(SIGMA_TREND_URL)):
        return None, {"status": "independent_direction_unverified", "errors": errors}
    prior = _sigma_previous_values(read(SIGMA_Q4_URL))
    # Only add the 30% customer statement when the same reviewed source
    # explicitly identifies Samsung and Apple acceptance. It is context,
    # not another 30% increase or a new agreement.
    accepted = any(re.search(p, report_text, re.I) for p in (
        r"Samsung Electronics.{0,160}(?:about|approximately)\s*30\s*%.{0,70}Apple.{0,70}accepted",
        r"苹果.{0,35}接受三星存储器约\s*30\s*%\s*的提价",
        r"애플이 삼성전자.{0,70}30\s*%.{0,70}수용",
    ))
    return {"values": values, "source": source, "source_kind": kind,
            "publisher_source": SIGMA_Q1_URL, "published_date": SIGMA_Q1_DATE.isoformat(),
            "period": "2027Q1", "previous_growth": prior,
            "previous_source": SIGMA_Q4_URL if prior else None,
            "independent_source": SIGMA_TREND_URL, "reported_apple_acceptance": accepted,
            "existing_acceptance_key": "apple_samsung_1q27_dram2.0gb_nand0.33gb_up30_40" in keys}, {
            "status": "verified_forecast", "errors": errors,
            "previous_status": "verified" if prior else "unverified",
            "source_kind": kind}


def _sigma_forecast_alert(evidence):
    values = evidence["values"]
    prior = evidence["previous_growth"]
    lines = [
        "<b>[애플 부품 | 메모리 조달비용 선행경보]</b>",
        "시그마인텔 12월 27일 발표 · 2027년 1분기 전분기 대비 전망",
        "",
        "<b>■ 핵심 판정: D램 상승 / 낸드 하락</b>",
    ]
    for product, _ in SIGMA_PRODUCTS:
        value = values[product]
        if product in prior:
            old = prior[product]
            label = f"{old:+g}% → <b>{value:+g}%</b> ({value-old:+.1f}%p)"
        else:
            label = f"<b>{value:+g}%</b>"
        lines.append(f"{'▲' if value > 0 else '▼'} {product}: {label}")
    lines.extend([
        "",
        "<b>■ 독립 시장 전망 | 트렌드포스 12월 29일</b>",
        "• 범용 D램 전체 +3~8% / 낸드 전체 -3~8% / 기업용 SSD 보합 전망",
        "• 모바일 D램은 가격 상승에도 거래량 감소 전망.",
    ])
    if evidence["reported_apple_acceptance"]:
        lines.extend([
            "",
            "<b>■ 애플·삼성전자 협상 보도 (재확인)</b>",
            "애플이 약 30% 인상 요구를 수용했다는 조사기관 인용 보도.",
            "9월의 기존 30~40% 인상 수용 보도와 별개로 추가 인상된 사실은 미확인.",
            "계약단가·물량·SK하이닉스 고객의 실제 합의율 미공개.",
        ])
    lines.extend([
        "",
        "<b>■ 쉽게 해석하면</b>",
        "서버 D램·HBM 중심 생산 배분이 모바일 D램 공급을 제한합니다.",
        "반대로 스마트폰·PC 재고 소진과 신규 구매 감소는 낸드 가격을 압박합니다.",
        "애플의 메모리 원가 부담은 제품 구성·판가·구매량·다른 부품 협상에 영향을 줄 수 있으나 확정은 아닙니다.",
        "",
        "<b>■ 다음 확인</b>",
        "2027년 1분기 실제 계약가격·발주량·재고, 애플의 사양·구매량 변화, 국내 부품사 단가 협상.",
        "가격 상승과 출하 감소가 동시에 발생하면 매출 개선폭은 작아질 수 있습니다.",
        "표시 수치는 조사기관 전망이며 실제 계약가격 확정치가 아닙니다.",
        "",
        "<b>■ 출처</b>",
        f'<a href="{html.escape(SIGMA_Q1_URL, quote=True)}">시그마인텔 발행 자료</a>',
        f'<a href="{html.escape(evidence["source"], quote=True)}">{"공식 본문 확인" if evidence["source_kind"] == "publisher_full_article" else "기관 인용 보도 (공식 상세 본문 미확인)"}</a>',
        f'<a href="{SIGMA_TREND_URL}">트렌드포스 독립 전망</a>',
    ])
    if prior:
        lines.append(f'<a href="{SIGMA_Q4_URL}">시그마인텔 전분기 전망</a>')
    return "\n".join(lines)


def _quarter_windows(day: dt.date):
    current = dt.date(day.year, ((day.month - 1) // 3) * 3 + 1, 1)
    end = current - dt.timedelta(days=1)
    previous = dt.date(end.year, ((end.month - 1) // 3) * 3 + 1, 1)
    return previous, current, end


def _quarter_label(day):
    return f"{day.year}년 {(day.month - 1) // 3 + 1}분기"


def _add_fx_row(rows, day, value):
    if not 500 <= value <= 3000 or (day in rows and rows[day] != value):
        raise ValueError("invalid/conflicting USD/KRW observation")
    rows[day] = value


def _fetch_fred_usdkrw_series(now: dt.datetime):
    start, _, _ = _quarter_windows(now.date())
    params = urllib.parse.urlencode({"id": "DEXKOUS", "cosd": start.isoformat(),
                                    "coed": now.date().isoformat()})
    raw = _fetch(f"{FRED_CSV}?{params}", timeout=15).decode("utf-8-sig")
    rows = {}
    for row in csv.DictReader(io.StringIO(raw)):
        date = (row.get("DATE") or row.get("observation_date") or "").strip()
        value = (row.get("DEXKOUS") or "").strip()
        if date and value and value != ".":
            day = dt.date.fromisoformat(date)
            if start <= day <= now.date():
                _add_fx_row(rows, day, float(value))
    if not rows:
        raise RuntimeError("FRED series unavailable")
    return rows


def _parse_h10_history(raw, now):
    start, _, _ = _quarter_windows(now.date())
    if "Historical Rates for the South Korean Won" not in raw:
        raise ValueError("unexpected H.10 page")
    rows = {}
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", raw, re.I | re.S):
        cells = re.findall(r"<(?:td|th)\b[^>]*>(.*?)</(?:td|th)>", tr, re.I | re.S)
        if len(cells) < 2:
            continue
        try:
            day = dt.datetime.strptime(_clean(cells[0]), "%d-%b-%y").date()
        except ValueError:
            continue
        value = _clean(cells[1])
        if start <= day <= now.date() and value.upper() not in ("ND", ".", ""):
            _add_fx_row(rows, day, float(value.replace(",", "")))
    if not rows:
        raise RuntimeError("H.10 history unavailable")
    return rows


def _fetch_h10_usdkrw_series(now):
    raw = _fetch("https://www.federalreserve.gov/releases/h10/hist/dat00_ko.htm",
                 timeout=15).decode("utf-8", "replace")
    return _parse_h10_history(raw, now)


def _business_days(start, end):
    return sum((start + dt.timedelta(days=i)).weekday() < 5
               for i in range((end - start).days + 1))


def _quarter_fx_summary(rows, now):
    previous, current, end = _quarter_windows(now.date())
    a = sorted((d, v) for d, v in rows.items() if previous <= d <= end)
    b = sorted((d, v) for d, v in rows.items() if current <= d <= now.date())
    if (len(a) < 45 or len(a) < .85 * _business_days(previous, end)
            or (a[0][0] - previous).days > 7 or (end - a[-1][0]).days > 7):
        raise ValueError("incomplete_previous_quarter")
    if len(b) < 20:
        raise ValueError("insufficient_current_quarter")
    as_of = b[-1][0]
    if (now.date() - as_of).days > 12:
        raise ValueError("stale_current_quarter")
    if (b[0][0] - current).days > 7 or len(b) < .85 * _business_days(current, as_of):
        raise ValueError("incomplete_current_quarter")
    p, q = statistics.mean(v for _, v in a), statistics.mean(v for _, v in b)
    pct = (q / p - 1) * 100
    result = {"previous_period": _quarter_label(previous), "current_period": _quarter_label(current),
              "previous_start": previous.isoformat(), "previous_end": end.isoformat(),
              "current_start": current.isoformat(), "average_as_of": as_of.isoformat(),
              "previous_observations": len(a), "current_observations": len(b),
              "previous_avg": round(p, 2), "current_avg": round(q, 2),
              "change_krw": round(q-p, 2), "qoq_pct": round(pct, 2), "bucket": _fx_bucket(pct)}
    if previous == dt.date(2026, 4, 1):
        result.update(q2_avg=result["previous_avg"], q3_avg=result["current_avg"])
    return result


def _fx_snapshot(now: dt.datetime) -> dict:
    previous, current, end = _quarter_windows(now.date())
    snap = {"latest_rate": None, "latest_date": None, "latest_source": None,
            "latest_status": "unavailable", "average_status": "unavailable",
            "previous_period": _quarter_label(previous), "current_period": _quarter_label(current),
            "qoq_pct": None, "bucket": "unknown", "average_source": None}
    try:
        quote = daily_krw("USD", now=now)
        snap.update(latest_rate=round(quote.rate, 2), latest_date=quote.date,
                    latest_source=quote.source, latest_status="verified",
                    latest_check=getattr(quote, "check", ""))
    except Exception as exc:
        snap["latest_error"] = type(exc).__name__
    errors = []
    for source, load in (("Fed H.10/FRED", _fetch_fred_usdkrw_series),
                         ("Fed H.10 공식 과거자료", _fetch_h10_usdkrw_series)):
        try:
            snap.update(_quarter_fx_summary(load(now), now), average_source=source,
                        average_status="verified")
            break
        except Exception as exc:
            detail = str(exc) if str(exc) in ("incomplete_previous_quarter",
                       "insufficient_current_quarter", "stale_current_quarter",
                       "incomplete_current_quarter") else type(exc).__name__
            errors.append(f"{source}:{detail}")
    if errors:
        snap["average_source_errors"] = errors
    if snap["average_status"] != "verified":
        if len(errors) == 2 and all(x.endswith(":insufficient_current_quarter") for x in errors):
            snap["average_status"] = "insufficient_observations"
        snap["average_error"] = "; ".join(errors)
    return snap


def _load_memory_context() -> dict:
    try:
        data = json.loads(MEMORY_STATE_PATH.read_text(encoding="utf-8"))
        baseline = data.get("baseline") or {}
        return {
            "increase_low": baseline.get("increase_pct_low"),
            "increase_high": baseline.get("increase_pct_high"),
            "confirmation": baseline.get("confirmation"),
        }
    except Exception:
        return {}


def _load_state() -> dict:
    if STATE_PATH.exists():
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Apple K-parts state is not a JSON object")
        data.setdefault("seen", [])
        return data
    return {
        "schema_version": 1,
        "initial_alert_sent": False,
        "seen": [],
        "last_fx_bucket": None,
        "last_alert": None,
    }


def _collect_news(now: dt.datetime) -> tuple[list[dict], list[str]]:
    cutoff = now - dt.timedelta(days=14)
    items: dict[str, dict] = {}
    errors: list[str] = []
    for lang, query in QUERIES:
        try:
            root = ET.fromstring(_fetch(_rss_url(lang, query)))
            if root.find("./channel") is None:
                raise ValueError("RSS channel missing")
        except Exception as exc:
            errors.append(f"{lang}:{type(exc).__name__}")
            continue
        for node in root.findall(".//item"):
            title = _clean(node.findtext("title"))
            desc = _clean(node.findtext("description"))
            link = _clean(node.findtext("link"))
            src_node = node.find("source")
            source = _clean(src_node.text if src_node is not None else "")
            published = _parse_date(_clean(node.findtext("pubDate")))
            if not title or not link or not published:
                continue
            if published < cutoff or published > now + dt.timedelta(minutes=15):
                continue
            item = {
                "title": title,
                "description": desc,
                "link": link,
                "source": source or "출처 미표시",
                "published_at_kst": published.isoformat(timespec="seconds"),
            }
            items[_fingerprint(item)] = item
    return sorted(items.values(), key=lambda x: x["published_at_kst"]), errors


def _validate_alert_html(text: str) -> None:
    """Each line must be well-formed Telegram HTML before delivery/state staging."""
    for line in text.splitlines():
        ET.fromstring("<root>" + line + "</root>")


def _append_alert(text: str) -> None:
    existing = MAIN_ALERT_PATH.read_text(encoding="utf-8").strip() if MAIN_ALERT_PATH.exists() else ""
    combined = text.strip() if not existing else existing + "\n\n━━━━━━━━━━━━━━━━\n\n" + text.strip()
    MAIN_ALERT_PATH.write_text(combined + "\n", encoding="utf-8")


def _fmt_fx(fx: dict) -> str:
    latest = (f"{fx['latest_rate']:,.2f}원 ({fx.get('latest_date')}, {fx.get('latest_source')})"
              if fx.get("latest_rate") is not None else "조회 실패")
    if fx.get("qoq_pct") is None:
        return f"분기 평균 확인 불가 / 최근 기준환율 {latest}"
    return (f"{fx['previous_period']} 평균 {fx['previous_avg']:,.2f}원 → "
            f"{fx['current_period']} 누적 평균 {fx['current_avg']:,.2f}원 "
            f"({fx['qoq_pct']:+.2f}%, 전분기 대비) / 최근 기준환율 {latest}")


def _initial_alert(fx: dict, memory: dict) -> str:
    mem = "확인 불가"
    if memory.get("increase_low") is not None and memory.get("increase_high") is not None:
        mem = f"Apple 메모리 조달가격 기준선 +{memory['increase_low']}~{memory['increase_high']}%"
    return "\n".join([
        "🧩 <b>[Apple K부품 마진 압박 | 기준선]</b>",
        "━━━━━━━━━━━━━━━━",
        "<b>[현재 숫자]</b>",
        f"• 원·달러: <b>{html.escape(_fmt_fx(fx))}</b>",
        f"• LG디스플레이 3Q 영업이익: <b>2,572억원</b> vs 컨센서스 4,291억원 → <b>{BASELINE['lg_display_revision_pct']:+.1f}%</b>",
        f"• LG이노텍 3Q 영업이익: <b>1,501억원</b> vs 컨센서스 3,112억원 → <b>{BASELINE['lg_innotek_revision_pct']:+.1f}%</b>",
        "• 삼성전기 3Q 영업이익: <b>6,500억원</b> — 별도 iM증권 보도 기준 시장 컨센서스·기존 추정치보다 약 <b>9% 높음</b>",
        f"• 메모리 압박: <b>{html.escape(mem)}</b>",
        "",
        "<b>[현재 판정]</b>",
        "• 🔴 <b>Apple 민감 K부품 마진 압박 확인</b>",
        "• LG디스플레이·LG이노텍은 이익 눈높이 급락이 확인됐지만, 삼성전기는 AI 서버용 MLCC·FC-BGA가 환율 역풍을 상당 부분 상쇄합니다.",
        "",
        "<b>[앞으로 새 알림이 가는 조건]</b>",
        "• 분기 평균 원·달러가 전분기 대비 -3%/-5% 임계치를 새로 통과하거나 다시 회복",
        "• Apple 민감 부품사의 영업이익 추정치·컨센서스가 추가로 -10%/-25% 이상 조정",
        "• Apple 또는 '북미 고객(실명 미확인)'의 부품 판가·단가 인하 압박이 새로 확인",
        "• 수요 약화와 실제 패널·카메라·FPCB 발주 하향이 같은 방향으로 확인",
        "",
        "<b>[교차검증]</b>",
        f'<a href="{BASELINE_SOURCE}">한국경제 기준 기사</a>',
        f'<a href="{LGD_CROSSCHECK}">LG디스플레이 교차검증</a>',
        f'<a href="{LGI_CROSSCHECK}">LG이노텍 교차검증</a>',
        f'<a href="{SEMCO_CROSSCHECK}">삼성전기 상쇄 요인</a>',
        f'<a href="{SDC_CROSSCHECK}">삼성디스플레이 판가 압박</a>',
    ])


def _fx_alert(old_bucket: str | None, fx: dict) -> str | None:
    new = fx.get("bucket")
    if new in (None, "unknown") or new == old_bucket:
        return None
    labels = {"normal": "정상 구간", "yellow": "환율 경고", "orange": "환율 마진 압박"}
    colors = {"normal": "🟢", "yellow": "🟡", "orange": "🟠"}
    p, q, change = fx["previous_avg"], fx["current_avg"], fx["change_krw"]
    direction = "▼ 하락" if change < 0 else ("▲ 상승" if change > 0 else "→ 보합")
    def bar(value):
        n = max(0, min(20, round(value / max(p, q) * 20)))
        return "■" * n + "□" * (20 - n)
    latest = (f"<b>{fx['latest_rate']:,.2f}원</b> / {html.escape(str(fx['latest_date']))}"
              if fx.get("latest_rate") is not None else "조회 실패 (평균 판정은 독립 수행)")
    return "\n".join([
        f"<b>[애플 부품 | {colors[new]} {labels[new]}]</b>",
        f"판정: {labels.get(old_bucket, '기존 구간 미확인')} → {labels[new]}",
        "", "<b>■ 핵심 변화 | 전분기 평균 대비</b>",
        f"<b>{direction} {abs(change):,.2f}원 ({fx['qoq_pct']:+.2f}%)</b>",
        "", f"{fx['previous_period']} 평균: <b>{p:,.2f}원</b>", bar(p),
        f"{fx['current_period']} 누적 평균: <b>{q:,.2f}원</b>", bar(q),
        "", "<b>■ 경보 기준</b>",
        f"{'▶ ' if new == 'normal' else '  '}정상: -3% 초과",
        f"{'▶ ' if new == 'yellow' else '  '}경고: -5% 초과 ~ -3% 이하",
        f"{'▶ ' if new == 'orange' else '  '}마진 압박: -5% 이하",
        "", "<b>■ 최근 일일 기준환율 (별도 지표)</b>", latest,
        f"출처: {html.escape(str(fx.get('latest_source') or '미확인'))}",
        "", "<b>■ 쉽게 해석하면</b>",
        ("원화 강세로 달러 매출의 원화 환산액이 줄 수 있습니다."
         if change < 0 else "원·달러 상승은 달러 매출의 원화 환산에 유리할 수 있습니다."),
        "실제 이익 영향은 외화 원가·해외 생산·환헤지에 따라 다릅니다.",
        "", "<b>■ 자료 기준</b>",
        f"전분기: {fx['previous_start']} ~ {fx['previous_end']} ({fx['previous_observations']}개 관측)",
        f"금분기: {fx['current_start']} ~ {fx['average_as_of']} ({fx['current_observations']}개 관측)",
        f"평균 출처: {html.escape(str(fx['average_source']))}",
        "일별 관측값 산술평균 / 휴일 미보간 / 고점 대비 하락률과 구분",
        "금분기 누적 평균은 아직 확정 분기 평균이 아닙니다.",
        '<a href="https://fred.stlouisfed.org/series/DEXKOUS">미 연준 원·달러 일별 자료</a>',
    ])


def _news_signal(item: dict) -> dict | None:
    rank = _source_rank(item.get("source", ""))
    if rank < 2:
        return None
    blob = f"{item.get('title','')} {item.get('description','')}"
    # Route the specific refusal into the evidence-scoped direct report.
    # A translated refusal is not a new negative supplier-margin alert.
    if _mlcc_refusal_kind(blob):
        return None
    revisions = [r for r in _extract_revision(blob) if _revision_stage(r["revision_pct"]) > 0]
    pricing = _extract_pricing_pressure(blob)
    if not revisions and not pricing:
        return None
    stage = 0
    for r in revisions:
        stage = max(stage, _revision_stage(r["revision_pct"]))
    if pricing:
        stage = max(stage, 2 if rank >= 3 else 1)
    return {"item": item, "rank": rank, "revisions": revisions, "pricing": pricing, "stage": stage}


def _news_alert(signal: dict) -> str:
    item = signal["item"]
    lines = ["<b>[애플 부품 수익성 | 신규 변화]</b>", "", "<b>■ 핵심 변화</b>"]
    for r in signal["revisions"]:
        stage = _revision_stage(r["revision_pct"])
        label = "급격한 이익 전망 하향" if stage >= 3 else ("이익 전망 하향" if r["revision_pct"] < 0 else "이익 전망 상향")
        lines.append(f"• {html.escape(r['company'])}: <b>{r['revision_pct']:+.1f}%</b> ({label})")
    if signal["pricing"]:
        p = signal["pricing"]
        lines.append(f"• 단가 인하 압박: <b>{html.escape(', '.join(p['companies']))}</b>")
        lines.append(f"  고객: {html.escape(p['customer'])}")
        if not p["named_customer"]:
            lines.extend(["", "<b>■ 확인 수준</b>", "고객 실명이 애플로 확인되지 않았으므로 애플로 치환하지 않습니다."])
    lines.extend([
        "",
        "<b>■ 출처</b>",
        f"{html.escape(item['source'])} · {html.escape(item['published_at_kst'])}",
        f'<a href="{html.escape(item["link"], quote=True)}">원문</a>',
    ])
    return "\n".join(lines)


def main() -> None:
    now = dt.datetime.now(KST)
    state = _load_state()
    seen = set(state.get("seen") or [])
    fact_keys = set(state.get("seen_fact_keys") or [])
    fx_error = ""
    try:
        fx = _fx_snapshot(now)
    except Exception as exc:
        fx_error = type(exc).__name__
        fx = {"bucket": "unknown", "latest_rate": None, "latest_date": None,
              "qoq_pct": None, "fetch_error": fx_error}
    memory = _load_memory_context()
    items, errors = _collect_news(now)
    mlcc, mlcc_health = _mlcc_report_signal(state, now)
    micron, micron_health = _micron_contract_signal(state, now)
    sigma, sigma_health = _sigma_forecast_signal(state, now)

    alerts: list[str] = []
    if mlcc and MLCC_REFUSAL_KEY not in fact_keys:
        alerts.append(_mlcc_report_alert(mlcc))
        fact_keys.add(MLCC_REFUSAL_KEY)
    if micron and MICRON_APPLE_KEY not in fact_keys:
        alerts.append(_micron_contract_alert(micron, fx))
        fact_keys.add(MICRON_APPLE_KEY)
    if sigma and SIGMA_Q1_KEY not in fact_keys:
        alerts.append(_sigma_forecast_alert(sigma))
        fact_keys.add(SIGMA_Q1_KEY)
    initial_pending = not bool(state.get("initial_alert_sent"))
    if initial_pending and not fx_error and len(errors) < len(QUERIES):
        alerts.append(_initial_alert(fx, memory))
        state["initial_alert_sent"] = True

    if not initial_pending:
        fx_block = _fx_alert(state.get("last_fx_bucket"), fx)
        if fx_block:
            alerts.append(fx_block)

    fresh_signals: list[dict] = []
    for item in items:
        fid = _fingerprint(item)
        published = dt.datetime.fromisoformat(item["published_at_kst"])
        if published <= BASELINE_AT_KST:
            seen.add(fid)
            continue
        if fid in seen:
            continue
        blob = f"{item.get('title','')} {item.get('description','')}"
        if _mlcc_refusal_kind(blob):
            # Keep the historical report eligible until its direct original
            # is checked and delivered. Reprints are never separate events.
            if MLCC_REFUSAL_KEY in fact_keys:
                seen.add(fid)
            continue
        signal = _news_signal(item)
        if signal:
            fresh_signals.append(signal)
        else:
            seen.add(fid)

    fresh_signals.sort(key=lambda x: (x["stage"], x["rank"], x["item"]["published_at_kst"]), reverse=True)
    for signal in fresh_signals[:2]:
        alerts.append(_news_alert(signal))
        seen.add(_fingerprint(signal["item"]))

    # Do not consume the third and subsequent eligible candidates. On a
    # complete RSS outage, an independent verified direct report can still
    # be delivered, but failed source checks are not a no-news verdict.
    source_status = ("complete" if not errors else "partial"
                     if len(errors) < len(QUERIES) else "failed")
    pending = dict(state)
    pending.update({
        "schema_version": 1,
        "updated_at_kst": now.isoformat(timespec="seconds"),
        "initial_alert_sent": bool(state.get("initial_alert_sent")),
        "baseline_at_kst": BASELINE_AT_KST.isoformat(timespec="seconds"),
        "baseline": BASELINE,
        "seen": sorted(seen)[-700:],
        "seen_fact_keys": sorted(fact_keys),
        "last_fx_bucket": (state.get("last_fx_bucket") if fx.get("bucket") == "unknown"
                           else fx.get("bucket")),
        "last_fx": state.get("last_fx") if fx_error else fx,
        "fx_health": {"average_status": fx.get("average_status", "unavailable"),
                      "latest_status": fx.get("latest_status", "unavailable"),
                      "average_error": fx.get("average_error"),
                      "latest_error": fx.get("latest_error") or (fx_error or None)},
        "last_verified_fx": (fx if fx.get("average_status") == "verified"
                             else state.get("last_verified_fx") or
                             (state.get("last_fx") if (state.get("last_fx") or {}).get("qoq_pct") is not None else None)),
        "news_source_status": source_status,
        "news_source_errors": errors,
        "news_queries_attempted": len(QUERIES),
        "news_queries_successful": len(QUERIES) - len(errors),
        "mlcc_report_health": mlcc_health,
        "micron_apple_contract_health": micron_health,
        "sigma_q1_forecast_health": sigma_health,
        "last_scan_items": len(items),
        "last_signal_count": len(fresh_signals),
        "last_alert": (
            {"at_kst": now.isoformat(timespec="seconds"), "count": len(alerts)}
            if alerts else state.get("last_alert")
        ),
    })
    if mlcc and MLCC_REFUSAL_KEY in fact_keys:
        pending["mlcc_20261129_negotiation"] = {
            "fact_key": MLCC_REFUSAL_KEY,
            "stage": "reported_refusal_not_confirmed_contract",
            "source": mlcc["source"],
            "source_kind": mlcc.get("source_kind"),
            "observed_kst": now.isoformat(timespec="seconds"),
            "anonymous_versions": mlcc.get("anonymous_versions", []),
            "numbers": mlcc.get("numbers", {}),
            "context_sources": mlcc.get("context_sources", {}),
        }
    if micron and MICRON_APPLE_KEY in fact_keys:
        pending["micron_apple_20261216_contract"] = {**micron, "fact_key": MICRON_APPLE_KEY,
                                                   "observed_kst": now.isoformat(timespec="seconds")}
    if sigma and SIGMA_Q1_KEY in fact_keys:
        pending["sigma_2027q1_forecast"] = {**sigma, "fact_key": SIGMA_Q1_KEY,
                                            "observed_kst": now.isoformat(timespec="seconds")}
    if alerts:
        text = "\n\n".join(alerts)
        # Fail closed before staging any alert/checkpoint if Telegram HTML is malformed.
        _validate_alert_html(text)
        FRAGMENT_PATH.write_text(text + "\n", encoding="utf-8")
        _append_alert(text)
    elif FRAGMENT_PATH.exists():
        FRAGMENT_PATH.unlink()

    # Stage only after rendering. The existing workflow persists this file
    # only on confirmed Telegram ACK or a genuine no-alert run.
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    STATUS_PATH.write_text(
        "# Apple K부품 마진 압박 감시\n"
        f"- checked_at_kst: {now.isoformat(timespec='seconds')}\n"
        f"- fx: {_fmt_fx(fx)}\n"
        f"- fx_bucket: {fx.get('bucket')}\n"
        f"- scanned_items: {len(items)}\n"
        f"- new_signals: {len(fresh_signals)}\n"
        f"- alert_generated: {str(bool(alerts)).lower()}\n"
        f"- news_source_status: {source_status} ({len(QUERIES)-len(errors)}/{len(QUERIES)})\n"
        f"- news_source_errors: {json.dumps(errors, ensure_ascii=False)}\n"
        f"- fx_source_error: {fx_error or 'none'}\n"
        f"- fx_average_status: {fx.get('average_status', 'unavailable')}\n"
        f"- fx_average_error: {fx.get('average_error', 'none')}\n"
        f"- fx_latest_status: {fx.get('latest_status', 'unavailable')}\n"
        f"- fx_latest_error: {fx.get('latest_error', 'none')}\n"
        f"- mlcc_report_health: {json.dumps(mlcc_health, ensure_ascii=False)}\n"
        f"- micron_apple_contract_health: {json.dumps(micron_health, ensure_ascii=False)}\n"
        f"- sigma_q1_forecast_health: {json.dumps(sigma_health, ensure_ascii=False)}\n"
        f"- errors: {len(errors)}\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
