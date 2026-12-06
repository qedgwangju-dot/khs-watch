#!/usr/bin/env python3
"""Deep Fission semantic milestone watcher v3.

Principles:
- No alert for raw HTML/hash changes.
- Alert only for a new official document or a semantic state transition.
- Planned/future wording is never treated as completed.
- Company attribution is required for DOE criticality/fuel-loading events.
- Event IDs are persisted so the same event is sent only once.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
from html.parser import HTMLParser
import json
import os
import pathlib
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "out"
STATE = DATA / "deep_fission_watch_v3_state.json"
PENDING = OUT / "deep_fission_watch_v3_state_pending.json"
ALERT = OUT / "deep_fission_alert_v3.md"
STATUS = OUT / "deep_fission_status_v3.md"
ERRORS = OUT / "deep_fission_errors_v3.log"

PRESS_URL = "https://www.deepfission.com/pr-media-kit/press-releases"
PARSONS_URL = "https://www.deepfission.com/sites/parsons"
NRC_URL = "https://www.nrc.gov/reactors/new-reactors/advanced/who-were-working-with/pre-application-activities/deep-fission"
DOE_URL = "https://www.energy.gov/ne/us-department-energy-reactor-pilot-program"
SEC_SUBMISSIONS = "https://data.sec.gov/submissions/CIK0001918102.json"
NRC_SETTLEMENT_RELEASE = "https://www.deepfission.com/newsroom/press-releases/detail/126/deep-fission-settles-nrc-lawsuit-agency-commits-to-60-day-docketing-decision-and-use-of-doe-pilot-results"
NRC_SETTLEMENT_ACCESSION = "0001104659-26-134628"
NRC_SETTLEMENT_SEC = "https://www.sec.gov/Archives/edgar/data/1918102/000110465926134628/tm2631267d1_8k.htm"
NRC_SETTLEMENT_KEY = "nrc-settlement:2026-12-01"
NSDA_KEY = "nsda-approved:gravity"
GPDA_RELEASE = "https://www.deepfission.com/newsroom/press-releases/detail/125/deep-fission-signs-binding-25-year-master-energy-purchase-agreement-for-planned-commercial-project"
REGULATORY_CONTEXT = "https://www.deepfission.com/regulatory"
Q3_2026_REPORT = "https://www.sec.gov/Archives/edgar/data/1918102/000110465926122741/tmb-20260930x10q.htm"
NSDA_FAQ = "https://www.deepfission.com/faq"


UA = os.environ.get(
    "DEEP_FISSION_WATCH_USER_AGENT",
    "KHS-Deep-Fission-Watch/3.0 contact=github-actions",
)

IMPORTANT_FORMS = {"8-K", "10-Q", "10-K", "S-1", "S-1/A", "424B4"}
MONTHS = {
    "january": "01", "february": "02", "march": "03", "april": "04",
    "may": "05", "june": "06", "july": "07", "august": "08",
    "september": "09", "october": "10", "november": "11", "december": "12",
}


class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._anchor: list[str] = []

    def handle_starttag(self, tag: str, attrs):
        t = tag.lower()
        if t == "a":
            self._href = dict(attrs).get("href")
            self._anchor = []
        if t in {"p", "div", "li", "tr", "td", "th", "br", "h1", "h2", "h3", "h4"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str):
        t = tag.lower()
        if t == "a" and self._href:
            label = " ".join(self._anchor).strip()
            self.links.append((self._href, label))
            self._href = None
            self._anchor = []
        if t in {"p", "div", "li", "tr", "td", "th", "h1", "h2", "h3", "h4"}:
            self.parts.append("\n")

    def handle_data(self, data: str):
        value = html.unescape(data)
        self.parts.append(value)
        if self._href is not None:
            self._anchor.append(value)

    def text(self) -> str:
        raw = "".join(self.parts)
        raw = re.sub(r"[\t\r ]+", " ", raw)
        raw = re.sub(r"\n\s*\n+", "\n", raw)
        return raw.strip()


def fetch(url: str, accept: str = "text/html,application/json", timeout: int = 30) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": accept,
            "Accept-Language": "en-US,en;q=0.8",
        },
    )
    last: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"원천 조회 실패 {url}: {last}")


def parse_page(raw: str) -> tuple[str, list[tuple[str, str]]]:
    p = PageParser()
    p.feed(raw)
    return p.text(), p.links


def norm(value: str) -> str:
    value = html.unescape(value).lower()
    value = value.replace("™", "")
    return re.sub(r"\s+", " ", value).strip()


def load_state() -> dict:
    if not STATE.exists():
        return {}
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def release_date(text: str) -> str:
    # Publication header only; never infer a new event date from old dates in body.
    month = r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    date = month + r"\.?\s+(\d{1,2}),?\s+(20\d{2})"
    for pattern in (
        r"(?:Released|View All Releases|Published)\s*" + date,
        date + r"\s+\d{1,2}:\d{2}\s*(?:am|pm)\s*(?:EST|EDT|ET|PST|PDT)",
    ):
        m = re.search(pattern, text[:5000], re.I)
        if m:
            n = next((v for k,v in MONTHS.items() if k[:3] == m.group(1).lower()[:3]), "")
            if n:
                try:
                    return dt.date(int(m.group(3)), int(n), int(m.group(2))).isoformat()
                except ValueError:
                    return ""
    return ""


def press_identity(url: str) -> str:
    m = re.search(r"/press-releases/detail/(\d+)(?:/|$)", url)
    return "release:" + m.group(1) if m else url.split("?", 1)[0].rstrip("/")


def semantic_key(eid: str) -> str:
    if eid.startswith("nsda-approved:"):
        return NSDA_KEY
    if eid.startswith("press:") and not eid.startswith("press:release:"):
        return "press:" + press_identity(eid[6:])
    return eid


def settlement_press_ok(text: str) -> bool:
    low = norm(text)
    return all(x in low for x in (
        "deep fission", "settlement agreement", "nuclear regulatory commission",
        "within 60 days", "complete license application", "at least quarterly",
        "reactor pilot program", "duplicative testing",
    ))


def settlement_sec_ok(text: str) -> bool:
    low = norm(text)
    return bool(re.search(r"\bitem\s+8\.01\b", low)) and all(x in low for x in (
        "deep fission", "december 1, 2026", "last energy", "valar atomics",
        "settlement agreement", "december 2, 2026", "commitment letter",
        "not judicially enforceable", "does not assure", "nuclear regulatory commission",
    ))


def sec_original(accession: str, meta: dict) -> tuple[str, str]:
    url = str(meta.get("url") or "")
    doc = url.rsplit("/", 1)[-1]
    if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession) or not re.fullmatch(r"[A-Za-z0-9_.-]+\.html?", doc):
        raise ValueError("SEC 공시 식별번호 또는 문서 확인 실패")
    if url != f"https://www.sec.gov/Archives/edgar/data/1918102/{accession.replace('-', '')}/{doc}":
        raise ValueError("SEC 문서 URL과 발행인·공시 식별번호 불일치")
    mirror = f"https://www.deepfission.com/investors/sec-filings/all-sec-filings/content/{accession}/{doc}"
    for candidate in (url, mirror):
        try:
            body, _ = parse_page(fetch(candidate, timeout=10))
            low = norm(body)
            if len(body) < 350 or "deep fission" not in low:
                continue
            if meta.get("form") == "8-K" and not re.search(r"\bitem\s+\d\.\d\d\b", low):
                continue
            if accession == NRC_SETTLEMENT_ACCESSION and not settlement_sec_ok(body):
                continue
            return body, candidate
        except Exception:
            continue
    raise RuntimeError("SEC 원문 및 동일 회사 공시 사본의 조회·내용 검증 실패")


def settlement_message(press: str, sec: str, sec_url: str, correction: bool) -> tuple[str, str]:
    if not settlement_press_ok(press) or not settlement_sec_ok(sec):
        raise ValueError("NRC 소송 합의 실제 본문 검증 불충분")
    p, f = norm(press), norm(sec)
    facts = [
        "12월 1일 Deep Fission·Last Energy·Valar Atomics가 미국 원자력규제위원회(NRC)와 소송 합의계약 체결.",
        "12월 2일 NRC가 Deep Fission에 상업용 원자로 인허가 심사 지원 약정서 발급.",
        "완전한 인허가 신청서를 받은 후 60일 이내 정식 심사 접수 여부 결정.",
        "적격 신청서 제출 시 전담 기술심사 인력 배정 및 최소 분기 1회 진행회의.",
        "미국 에너지부(DOE) 실증 결과가 NRC 기준에 충분하면 중복 시험·모델링·실증을 줄일 수 있음.",
    ]
    if "early technical feedback" in p and "written application review schedules" in p:
        facts.append("사전 기술 검토 의견과 서면 신청서 심사 일정을 제공.")
    if "appropriate exemptions" in p and "risk-informed" in p and "performance-based" in p:
        facts.append("법률상 허용되고 상호 합의할 때 규제상 예외 및 위험·성능 기반 심사 적용 가능.")
    if "providing the necessary technical information on time" in p:
        facts.append("회사 측이 필요한 기술자료를 제때 제출해야 심사 지원 약정이 적용됨.")
    if "dismiss" in f and "with prejudice" in f:
        facts.append("해당 소송은 같은 청구를 다시 제기할 수 없는 방식으로 종결하기로 합의.")
    if "does not extend to other challenges" in f:
        facts.append("다른 원자로 규칙 제정 및 향후 규제조치에 대한 이의제기까지 포기한 것은 아님.")
    if "does not constitute an admission" in f:
        facts.append("NRC가 원고의 주장이나 허가받을 권리를 인정한 합의는 아님.")
    stage = []
    if "pre-application audit" in p:
        stage.append("NRC 상업용 허가: 신청 전 설계자료 감사·검토 진행 중. 이번 약정은 정식 접수·허가 완료가 아님.")
    if "preliminary documented safety analysis" in p and "august 2026" in p:
        stage.append("DOE 실증: 2026년 8월 예비 안전성 분석서(PDSA) 제출. 승인 완료로 해석 금지.")
    stage.append("기존 이력: 안전설계협약(NSDA) 2026년 7월 14일 승인, 8월 6일 발표, 9월 15일 공개. 이번 신규 승인 아님.")
    return NRC_SETTLEMENT_KEY, message(
        "NRC 소송 합의 및 60일 정식 심사 접수 결정 약정",
        "신청 전 규제협의·소송 불확실성", "소송 합의·심사 지원 절차 구체화",
        "사건 2026-12-01~02 / 회사 발표 12-03(미 동부) / SEC 8-K 12-04",
        "인허가·소송 합의",
        "NRC 실제 허가 신청서 제출 여부와 정식 접수 결정, DOE 예비 안전성 분석서 승인 및 실증 진전",
        "회사 공식 발표 및 SEC Item 8.01(기타 중요 사건)", NRC_SETTLEMENT_RELEASE,
        risk="약정은 법원 강제집행 불가. 최종 허가·허가일 보장 없음. 안전자료 보완·연료·시추·실증·자금조달 지연 위험 유지.",
        verdict="정정·누락 복구: 기존 두 알림은 동일 사건" if correction else "신규 공식 사실 확인",
        direction="조건부 긍정 — 상업화 경로의 규제 위험 완화",
        explanation="원전 허가가 나온 것이 아니라 심사받는 절차가 구체화됨. 60일은 신청서를 정식 심사할지 결정하는 기간이지 건설·운전 허가 기간이 아님.",
        market="상업화 확률과 예상 일정의 불확실성 감소 요인. 실제 주가 상승·수주·이익 개선은 보장하지 않음.",
        second_url=sec_url,
        headline="NRC 소송 합의·60일 접수 결정 약정",
        facts=facts,
        stage_points=stage,
        impact_points=[
            "기업가치·할인율: 규제 절차가 예측 가능해지면 사업 실패 위험에 붙는 할인 부담이 낮아질 가능성.",
            "비용·현금: NRC가 DOE 자료를 인정할 때만 중복 시험과 개발비를 절감할 수 있음. 절감액·단축 기간 미공개.",
            "매출·이익: 이번 합의 자체로 확정되는 신규 매출·수주 없음. 실제 전력 판매는 별도 인허가·실증·건설·전력 공급 후 가능.",
        ],
        commercial_points=[
            "기존 2026년 10월 20일 회사 발표: Great Plains Development Authority(GPDA)와 25년 전력구매 기본계약. 초기 최대 150MW, 2028년 9월 30일 상업운전 목표; 수요가 늘면 2031년 최대 2GW 확대 계획.",
            "기존 계약은 구속력이 있지만 최소 구매 의무가 없고 규제 승인·운전·입주기업 수요가 조건. 이번 합의는 신규 수주가 아니라 기존 계획의 실행 가능성을 개선하는 요인.",
            "2026년 11월 4일 공개된 3분기 보고서: 9개월간 매출 없음 및 추가 자본 조달 필요·계속기업 불확실성 공시. 과거 보고 기준이며 신규 실적이 아님.",
        ],
        korea_points=[
            "두산에너빌리티(원전 주요 기자재), 수산이앤에스(계측제어·정비): 이번 합의에서 신규 직접 계약·발주·매출 확인 없음.",
            "잠재 경로: 원자로 설계 확정·조달 사양 공개 → 공급사 검증·선정 → 개별 발주·납품·검수 → 매출. 기술 적합성이나 독점 공급은 별도 확인 필요.",
        ],
        risk_points=[
            "규제: 약정은 법원 강제집행 불가이며 최종 허가 또는 시점을 보장하지 않음.",
            "실증: 시추공·설치 회수·안전성·연료 및 실제 운전 검증 지연 가능.",
            "자금: 추가 자본 조달 실패·주식 희석 시 개발·상업화 일정 지연 가능.",
        ],
        next_points=[
            "NRC 경로: 사전신청 감사 → 완전한 신청서 제출 → 60일 내 정식 접수 여부 결정 → 본심사·최종 상업용 허가. 신청서 제출일·최종 허가일 미확정.",
            "DOE 경로(병행): PDSA 승인 → 최종 안전성 자료·건설/운전 승인 → 파슨스 실증·연료 장전·임계 및 출력시험.",
            "매출 경로: 상업 인허가·실증 및 자금조달 → 실제 설비 발주·설치 → 전력 공급·매출. 2028년 9월 목표는 회사 전망.",
        ],
        extra_sources=[("기존 전력구매 계약", GPDA_RELEASE), ("3분기 공시", Q3_2026_REPORT), ("규제 단계", REGULATORY_CONTEXT), ("안전설계협약 승인일", NSDA_FAQ)],
    )


def kst_now() -> str:
    tz = dt.timezone(dt.timedelta(hours=9))
    return dt.datetime.now(tz).strftime("%Y-%m-%d %H:%M KST")


def lines(text: str) -> list[str]:
    return [re.sub(r"\s+", " ", x).strip() for x in text.splitlines() if x.strip()]


def press_items(raw: str) -> dict[str, str]:
    _, links = parse_page(raw)
    out: dict[str, str] = {}
    for href, label in links:
        if "/press-releases/detail/" not in href:
            continue
        url = urljoin(PRESS_URL, href)
        title = re.sub(r"\s+", " ", label).strip()
        if len(title) >= 8:
            out[url] = title
    return out


def extract_nrc_state(text: str) -> dict:
    low = norm(text)
    phase = "pre-application" if (
        "currently engaged in pre-application activities" in low
        or "pre-application activities associated with a future combined license application" in low
    ) else "unknown"
    if re.search(r"deep fission.{0,180}(?:submitted|filed).{0,100}(?:combined license application|col application)", low):
        phase = "combined-license-submitted"
    if re.search(r"(?:combined license application|col application).{0,160}(?:accepted for review|docketed)", low):
        phase = "combined-license-docketed"

    statuses: dict[str, str] = {}
    compact = " | ".join(lines(text))
    docs = {
        "regulatory_engagement_plan": "NRC Regulatory Engagement Plan",
        "conceptual_design_review": "Conceptual Design Review",
        "conceptual_design_description": "Conceptual Design Description",
    }
    allowed = [
        "No Review Requested", "Review Complete", "Review in Progress",
        "Accepted", "Docketed", "Closed", "Open",
    ]
    for key, label in docs.items():
        idx = compact.lower().find(label.lower())
        if idx < 0:
            continue
        window = compact[idx: idx + 900]
        for status in allowed:
            if status.lower() in window.lower():
                statuses[key] = status
                break

    docket = ""
    m = re.search(r"NRC Docket\s+(\d+)", text, re.I)
    if m:
        docket = m.group(1)
    return {"phase": phase, "statuses": statuses, "docket": docket}


def _explicit_deep_fission_line(text: str, action_pattern: str) -> bool:
    for line in lines(text):
        low = norm(line)
        if "deep fission" not in low:
            continue
        if re.search(action_pattern, low):
            return True
    return False


def extract_doe_state(text: str) -> dict:
    return {
        "selected": any("deep fission" in norm(x) for x in lines(text)),
        "criticality": _explicit_deep_fission_line(
            text, r"(?:reached|achieved|successfully achieved|first)\s+(?:first\s+)?criticality"
        ),
        "fuel_loading": _explicit_deep_fission_line(
            text, r"(?:completed|began|started|authorized)\s+(?:nuclear\s+)?fuel\s+loading"
        ),
        "full_power": _explicit_deep_fission_line(
            text, r"(?:reached|achieved|completed).{0,40}(?:full[- ]power|full power)"
        ),
    }


def extract_parsons_state(text: str) -> dict[str, bool]:
    low = norm(text)
    return {
        "data_well_6000_complete": bool(re.search(
            r"(?:completed drilling|drilling of the data acquisition well.{0,40}complete).{0,180}(?:6,000|6000)\s*feet",
            low,
        )),
        "prototype_canister_on_site": bool(
            re.search(r"prototype reactor canister.{0,120}(?:received|arriv(?:ed|al)|deliver(?:ed|y)).{0,100}(?:parsons|project site|site)", low)
            or "reactor canister on site" in low
            or re.search(r"fabrication, hydrostatic testing, and delivery to project site.{0,80}prototype canister", low)
        ),
        "second_well_ground_prep_complete": (
            "ground preparations complete for our second test well" in low
            or "finished ground preparations for our second test well" in low
        ),
        "poc_drilling_started": bool(
            re.search(r"(?:began|has begun|started|has started|commenced|is drilling|drilling is underway|spudded).{0,180}(?:2,500|2500|proof of concept|second test well|commercial-scale borehole)", low)
            or re.search(r"(?:2,500|2500|proof of concept|second test well|commercial-scale borehole).{0,180}(?:began drilling|started drilling|commenced drilling|drilling is underway|spudded)", low)
        ),
        "poc_depth_reached": bool(
            re.search(r"(?:reached|completed).{0,120}(?:2,500|2500)\s*(?:foot|feet|ft)", low)
            or re.search(r"(?:2,500|2500)\s*(?:foot|feet|ft).{0,120}(?:depth reached|drilling complete|completed)", low)
        ),
        "prototype_underground_deployed": bool(
            re.search(r"(?:lowered|installed|deployed|emplaced).{0,120}prototype.{0,120}(?:underground|borehole|2,500|2500)", low)
            or re.search(r"prototype.{0,120}(?:lowered|installed|deployed|emplaced).{0,120}(?:underground|borehole|2,500|2500)", low)
        ),
        "non_nuclear_demo_complete": bool(
            re.search(r"(?:completed|successfully completed).{0,140}(?:non-nuclear).{0,100}(?:test|testing|demonstration)", low)
            or re.search(r"(?:non-nuclear).{0,100}(?:test|testing|demonstration).{0,140}(?:completed|complete|successful)", low)
        ),
        "doe_construct_operate_authorized": bool(
            re.search(r"doe.{0,80}(?:has )?(?:authorized|approved|granted).{0,180}(?:construct|construction).{0,120}(?:operate|operation)", low)
            or re.search(r"authorization to construct and operate.{0,100}(?:obtained|granted|approved)", low)
        ),
        "nrc_col_submitted": bool(
            re.search(r"(?:submitted|filed).{0,100}(?:combined license application|commercial operating license application)", low)
            or re.search(r"(?:combined license application|commercial operating license application).{0,100}(?:submitted|filed)", low)
        ),
        "deep_fission_criticality": _explicit_deep_fission_line(
            text, r"(?:reached|achieved|successfully achieved)\s+(?:first\s+)?criticality"
        ),
    }


MILESTONE_META = {
    "poc_drilling_started": (
        "파슨스 약 2,500ft 상업규모 PoC borehole이 실제 시추 착수",
        "시추 준비·착수 예정", "실제 시추 착수",
        "공정", "시간표",
        "시추 깊이·공경 유지, 목표 깊이 도달 여부, borehole 안정성",
        PARSONS_URL, "Deep Fission Parsons"
    ),
    "poc_depth_reached": (
        "파슨스 PoC borehole이 약 2,500ft 목표 깊이에 도달",
        "시추 진행/예정", "목표 깊이 도달",
        "공정", "시간표",
        "borehole integrity, 케이싱·시멘팅, prototype 하강 준비",
        PARSONS_URL, "Deep Fission Parsons"
    ),
    "prototype_underground_deployed": (
        "non-nuclear prototype이 borehole 지하에 실제 설치·하강",
        "prototype 현장 대기", "지하 설치·하강",
        "실증·공정", "할인율, 시간표",
        "설치 안정성, 인양·회수 가능성, 열수력 시험 결과",
        PARSONS_URL, "Deep Fission Parsons"
    ),
    "non_nuclear_demo_complete": (
        "파슨스 non-nuclear 실증 시험 완료가 공식 확인",
        "실증 진행/예정", "실증 완료",
        "실증", "할인율, 시간표",
        "열수력·구조건전성 결과와 DOE 후속 authorization",
        PARSONS_URL, "Deep Fission Parsons"
    ),
    "doe_construct_operate_authorized": (
        "DOE가 Deep Fission pilot reactor의 건설·운전을 실제 승인",
        "후속 DOE authorization 필요", "건설·운전 authorization 확보",
        "인허가·실증", "할인율, 시간표",
        "착공, 연료 장전, 안전시험, 임계 도달",
        PARSONS_URL, "Deep Fission Parsons/DOE"
    ),
    "nrc_col_submitted": (
        "NRC Combined License 신청서가 실제 제출됨",
        "NRC pre-application", "Combined License 제출",
        "인허가", "할인율, 시간표",
        "NRC docketing, review schedule, RAI, hearing/EIS 일정",
        NRC_URL, "NRC/Deep Fission"
    ),
    "deep_fission_criticality": (
        "Deep Fission 원자로가 실제 임계 도달했다고 공식 확인",
        "임계 미도달", "임계 도달",
        "실증", "할인율, 시간표",
        "출력시험, DOE 후속 authorization, NRC 상업허가",
        DOE_URL, "DOE/Deep Fission"
    ),
}


def axes_for(stage: str) -> str:
    axes = []
    if "계약" in stage or "자금" in stage:
        axes.append("돈 버는 능력")
    if "인허가" in stage or "실증" in stage:
        axes.append("할인율")
    if "자금" in stage:
        axes.append("수급")
    if any(x in stage for x in ["인허가", "실증", "공정", "계약"]):
        axes.append("시간표")
    return ", ".join(dict.fromkeys(axes)) if axes else "시간표"


def message(
    fact: str,
    previous: str,
    current: str,
    official_date: str,
    stage: str,
    next_check: str,
    source: str,
    url: str,
    korea: str = "두산에너빌리티·수산이앤에스 신규 직접계약은 이번 변화만으로 확인되지 않음",
    risk: str = "기술·규제 진전이 상업계약·매출로 연결되기 전에 일정 지연 또는 추가 자금조달이 발생할 수 있음",
    *, verdict: str = "신규 공식 변화 확인", details: str = "",
    direction: str = "", market: str = "", explanation: str = "", second_url: str = "",
    headline: str = "", facts: list[str] | None = None,
    stage_points: list[str] | None = None, impact_points: list[str] | None = None,
    commercial_points: list[str] | None = None, korea_points: list[str] | None = None,
    risk_points: list[str] | None = None, next_points: list[str] | None = None,
    extra_sources: list[tuple[str, str]] | None = None, source_title: str = "",
) -> str:
    if not direction:
        if any(x in fact for x in ("취소", "결렬", "지연", "해지", "철회", "감소")):
            direction = "부정적 가능성; 변경 범위 확인"
        elif any(x in stage for x in ("인허가", "실증", "공정")) and any(x in fact for x in ("실제", "완료", "도달", "승인")):
            direction = "조건부 긍정적(검증 단계 진전)"
        else:
            direction = "조건·실제 내용 확인 전 방향 판단 보류"
    if not market:
        if "인허가" in stage or "실증" in stage or "공정" in stage:
            market = "규제·기술 위험이 달라질 수 있으나 상업운전 허가·실제 발전·매출 확보와는 별개"
        elif "자금" in stage:
            market = "현금 확보와 주식 희석·이자 비용을 구분; 본업 매출 증가로 단정 금지"
        elif "계약" in stage:
            market = "구속력·구매 의무·단가·인도 조건이 확인돼야 실제 매출·이익으로 연결"
        else:
            market = "실제 변경 범위 확인 전 주가·실적 방향 단정 금지"
    structured = {
        "제목": headline or fact, "확인 사실 목록": facts or [],
        "현재 단계 목록": stage_points or [], "영향 목록": impact_points or [],
        "사업 연결 목록": commercial_points or [], "한국 기업 목록": korea_points or [],
        "위험 목록": risk_points or [], "후속 확인 목록": next_points or [],
        "추가 근거": extra_sources or [], "원문 제목": source_title,
    }
    fields = "".join(f"\n- {key}: {json.dumps(value, ensure_ascii=False)}" for key,value in structured.items() if value)
    return (
        f"[Deep Fission 중요 변화 | {kst_now()}]\n"
        f"- 판정: {verdict}\n"
        f"- 새 사실: {fact}\n"
        f"- 이전 → 현재: {previous} → {current}\n"
        f"- 공식일: {official_date or '공식 원문 날짜 미표시'}\n"
        f"- 단계: {stage}\n"
        f"- 바뀐 축: {axes_for(stage)}\n"
        f"- 세부 내용: {details}\n"
        f"- 쉬운 해석: {explanation}\n"
        f"- 방향: {direction}\n"
        f"- 시장 영향: {market}\n"
        f"- 한국 기업 연결: {korea}\n"
        f"- 실패 경로: {risk}\n"
        f"- 다음 확인: {next_check}\n"
        f"- 출처: {source}\n"
        f"- 링크: {url}\n"
        f"- 보조 링크: {second_url}"
        + fields
    )


def classify_press(title: str, text: str, url: str) -> list[tuple[str, str]]:
    low = norm(title + "\n" + text)
    d = release_date(text)
    out: list[tuple[str, str]] = []

    title_low = norm(title)
    # Known NRC settlement uses the joint press/SEC gate, not a stale body mention.
    if press_identity(url) == "release:126":
        return out
    # Energy-purchase master agreement is a different event from the historic
    # nonbinding customer pipeline. Do not silently discard "energy purchase".
    if press_identity(url) == "release:125":
        if not all(x in low for x in (
            "great plains development authority", "master energy purchase agreement",
            "25-year", "150 mw", "2,000 mw", "no minimum purchase obligation",
            "september 30, 2028",
        )):
            raise ValueError("GPDA 전력구매계약 본문 조건 검증 부족")
        return [(f"press:{url}", message(
            "GPDA 25년 전력구매 기본계약 체결",
            "2025년 12월 의향서", "조건부 구속력 있는 기본계약",
            d, "고객·계약", "실제 입주 고객 수요·허가·발전용량·전력 공급·매출",
            "Deep Fission 공식 보도자료", url,
            direction="조건부 긍정 — 고객 사업화 경로 구체화",
            explanation="발전소를 허가받아 운영할 경우 공급할 기본계약이지 전력 150MW의 의무구매 보장은 아님.",
            market="향후 판매 경로 확보에 긍정적. 구매 의무·단가·실제 공급량이 없으면 확정 매출을 계산할 수 없음.",
            facts=[
                "Great Plains Development Authority(GPDA)와 25년 전력구매 기본계약.",
                "초기 최대 150MW·2028년 9월 30일 상업운전 목표, 수요 확대 시 2031년 최대 2GW 계획.",
                "최소 구매 의무 없음. GPDA가 적격 입주기업에 구매 의무를 이전할 수 있음.",
                "규제 승인·운전·실제 공급·입주기업 수요가 조건이며 전력 단가·확정 구매액은 미공개.",
            ],
            impact_points=["판매 통로·장기 사업 기회 확보. 초기 150MW와 최대 2GW는 계획·상한이지 가동량이나 확정 주문량이 아님.",
                           "확정 매출은 실제 발전량×계약 단가·인도 조건으로 판단; 현재 신규 매출액 산출 불가."],
            risk_points=["최소 구매 의무 없음: 입주기업 수요 부족 시 발전설비 이용률·현금회수 악화 가능.",
                         "NRC 허가·실증·추가 금융조달과 공급 인프라 확보가 선행 조건."],
            next_points=["실제 허가 신청·실증 완료 및 개별 고객 수요·계약 용량 확인.",
                         "2028년 9월 30일 초기 상업운전 목표·2031년 확대 목표 실제 이행 확인."],
        ))]

    if (
        "nuclear safety design agreement" in title_low
        and re.search(r"(?:department of energy|doe)\s+(?:has\s+)?approv(?:es|ed)\s+", title_low)
        and not any(x in title_low for x in ("publishes", "settles", "previously", "already"))
        and "nuclear safety design agreement" in low
        and re.search(r"(?:department of energy|doe).{0,100}(?:has approved|approved).{0,150}(?:nuclear safety design agreement|nsda)", low)
    ):
        eid = NSDA_KEY
        out.append((eid, message(
            "DOE가 Gravity Reactor의 Nuclear Safety Design Agreement(NSDA)를 승인",
            "NSDA 검토/조건부 단계", "NSDA 승인·후속 DOE authorization 단계",
            d, "인허가·실증",
            "후속 DOE safety review·건설/운전 authorization, Parsons PoC 실증",
            "Deep Fission 공식 보도자료", url,
        )))
        return out

    if re.search(r"prototype reactor canister.{0,80}(?:arrives|arrived|delivered)", title_low) and re.search(r"prototype reactor canister.{0,80}(?:arrives|arrived|delivered)", low):
        eid = f"prototype-canister-on-site:{d or url}"
        out.append((eid, message(
            "prototype reactor canister의 제작·시험·Parsons 현장 도착이 공식 확인",
            "prototype 제작/시험", "현장 도착·PoC 설치 준비",
            d, "공정·실증",
            "약 2,500ft PoC borehole 시추 착수와 prototype 지하 하강",
            "Deep Fission 공식 보도자료", url,
        )))
        return out

    if "customer pipeline" in title_low and ("18.5" in low or "gigawatt" in low):
        eid = f"customer-pipeline:{d or url}"
        binding = "non-binding" not in low
        out.append((eid, message(
            "고객 pipeline 최대 18.5GW 공개" + ("; 구속력 계약 표현 확인" if binding else "; LOI는 non-binding"),
            "고객 수요 정량 공개 전", "최대 18.5GW pipeline 공개",
            d, "고객·계약",
            "named customer, binding PPA/offtake, MW·가격·착공시점",
            "Deep Fission 공식 보도자료", url,
            risk="non-binding LOI가 definitive agreement·PPA·실제 매출로 전환되지 않을 수 있음",
        )))
        return out

    if "urenco" in title_low and re.search(r"(?:signs|signed|agreement|fuel deal)", title_low) and "urenco" in low:
        eid = f"urenco-fuel:{d or url}"
        out.append((eid, message(
            "Urenco USA와 핵연료 공급 관련 공식 계약/합의가 발표됨",
            "연료 공급 계약 미확인", "Urenco USA 연료 공급 관계 공식화",
            d, "공급망·계약",
            "연료 규격·수량·인도시점·DOE/NRC 승인과 실제 pilot fuel loading",
            "Deep Fission 공식 보도자료", url,
        )))
        return out

    if any(x in title_low for x in ("drilling", "borehole")) and re.search(r"(?:began|started|commenced|spudded).{0,160}(?:2,500|2500|proof of concept|commercial-scale borehole)", low):
        eid = f"poc-drilling-started:{d or url}"
        out.append((eid, message(
            "약 2,500ft PoC borehole 시추가 실제 착수",
            "착수 예정/준비", "실제 시추 착수",
            d, "공정",
            "목표 깊이 도달, borehole integrity, prototype 하강",
            "Deep Fission 공식 보도자료", url,
        )))
        return out

    if "criticality" in title_low and _explicit_deep_fission_line(text, r"(?:reached|achieved|successfully achieved)\s+(?:first\s+)?criticality"):
        eid = f"deep-fission-criticality:{d or url}"
        out.append((eid, message(
            "Deep Fission 원자로의 실제 임계 도달이 공식 발표됨",
            "임계 미도달", "임계 도달",
            d, "실증",
            "출력시험, DOE 후속 승인, NRC commercial licensing",
            "Deep Fission 공식 보도자료", url,
        )))
        return out

    if any(x in norm(title) for x in [
        "public offering", "financing", "power purchase", "energy purchase", "ppa", "contract",
        "order", "final investment decision", "combined license",
    ]):
        eid = f"press:{url}"
        out.append((eid, message(
            f"신규 공식 보도자료 발표: {title}",
            "미공개", "공식 발표",
            d, "자금조달·고객·계약" if "offering" in norm(title) else "고객·계약",
            "금액·구속력·counterparty·실제 매출/현금흐름 연결 여부",
            "Deep Fission 공식 보도자료", url,
            source_title=title,
            details="원문 제목과 문서 확인. 금액·상대방·조건·기존 대비 변화의 자동 추출이 충분하지 않아 확인 전 상태로 표시.",
            verdict="공식 문서 확인·세부 사건 검증 필요",
        )))
    return out


def sec_recent() -> dict[str, dict[str, str]]:
    raw = fetch(SEC_SUBMISSIONS, accept="application/json")
    obj = json.loads(raw)
    recent = (obj.get("filings") or {}).get("recent") or {}
    out: dict[str, dict[str, str]] = {}
    accessions = recent.get("accessionNumber") or []
    forms = recent.get("form") or []
    dates = recent.get("filingDate") or []
    docs = recent.get("primaryDocument") or []
    descriptions = recent.get("primaryDocDescription") or []
    for i, accession in enumerate(accessions):
        form = forms[i] if i < len(forms) else ""
        if form not in IMPORTANT_FORMS:
            continue
        doc = docs[i] if i < len(docs) else ""
        acc = accession.replace("-", "")
        url = f"https://www.sec.gov/Archives/edgar/data/1918102/{acc}/{doc}" if doc else "https://www.sec.gov/edgar/browse/?CIK=1918102"
        out[accession] = {
            "form": form,
            "date": dates[i] if i < len(dates) else "",
            "description": descriptions[i] if i < len(descriptions) else "",
            "url": url,
        }
    return out


SEC_ITEM_RULES = {
    "1.01": ("중요 계약 체결", "고객·계약", r"\b(?:entered into|executed|signed)\b", "조건부 긍정 또는 비용 부담: 계약 구속력·대가·구매 의무 확인"),
    "1.02": ("중요 계약 종료", "고객·계약", r"\b(?:terminated|termination|expired)\b", "부정적 가능성: 계약 상실·대체 계약·위약금 확인"),
    "2.01": ("자산 인수·매각 완료", "계약·자금조달", r"\b(?:completed|closed|consummated)\b", "양방향: 거래 대가·현금·사업 영향 확인"),
    "2.02": ("실적·재무상태 발표", "재무", r"\b(?:results|financial condition|earnings)\b", "실제 재무 수치 비교 전 방향 미확정"),
    "2.03": ("금융채무 발생", "자금조달", r"\b(?:borrowed|entered into|incurred|issued)\b", "양방향: 자금 확보와 이자·부채 부담"),
    "2.04": ("채무 조기상환 등 사유 발생", "자금조달", r"\b(?:default|accelerat|trigger)\w*", "부정적 가능성: 유동성·상환 조건 확인"),
    "2.06": ("손상차손", "재무", r"\bimpairment\b", "부정적: 자산가치 감소; 현금유출 여부 별도 확인"),
    "3.01": ("상장 유지 요건 관련 통지", "공시", r"\b(?:notice|notified|noncompliance)\b", "부정적 가능성: 상장 요건 및 해소 여부 확인"),
    "3.02": ("미등록 주식 발행·매각", "자금조달", r"\b(?:issued|sold|issuance|sale)\b", "양방향: 현금 유입과 주식 희석"),
    "4.01": ("외부 감사인 변경", "공시", r"\b(?:dismissed|resigned|engaged|appointed)\b", "주의: 변경 사유 및 회계 위험 확인"),
    "4.02": ("재무제표 신뢰 불가 판단", "재무", r"\b(?:no longer be relied upon|should not be relied upon)\b", "부정적: 재무 정정·신뢰성 위험"),
    "5.01": ("지배권 변경", "공시", r"\b(?:change in control|change of control)\b", "변경 조건별 영향 확인"),
    "5.02": ("이사·경영진 변경 또는 보상계약", "공시", r"\b(?:appointed|resigned|elected|entered into|retired)\b", "역할·보상·퇴임 사유별 영향 확인"),
    "5.03": ("정관 변경", "공시", r"\b(?:amended|adopted|amendment)\b", "주주 권리·자본 구조별 영향 확인"),
    "5.07": ("주주총회 의결 결과", "공시", r"\b(?:approved|votes|voted|elected)\b", "실제 의결 안건·승인 여부별 방향 판단"),
}


def sec_item_sections(text: str) -> dict[str,str]:
    text = re.split(r"\bCautionary Note Regarding Forward Looking Statements\b|\bForward-Looking Statements\b|\bSIGNATURES?\b", text, 1, flags=re.I)[0]
    matches = list(re.finditer(r"\bItem\s+([1-9]\.\d{2})\s*[\.:]?", text, re.I))
    out = {}
    for i,m in enumerate(matches):
        body = re.sub(r"\s+", " ", text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)]).strip()
        if len(body) >= 65 and m.group(1) != "9.01":
            out[m.group(1)] = body
    return out


def sec_message(accession: str, meta: dict) -> tuple[str, str]:
    form, date = meta.get("form", ""), meta.get("date", "")
    text, verified_url = sec_original(accession, meta)
    if accession == NRC_SETTLEMENT_ACCESSION:
        raise RuntimeError("동일 NRC 합의 사건의 보도자료·공시 통합 판정 필요")
    eid = f"sec:{accession}"
    if form == "8-K":
        facts, directions, extra, stages = [], [], [], []
        for item, section in sec_item_sections(text).items():
            low = norm(section)
            rule = SEC_ITEM_RULES.get(item)
            if item == "8.01":
                if "settlement agreement" in low and "nuclear regulatory commission" in low and "commitment letter" in low:
                    rule = ("NRC 소송 합의·인허가 약정", "인허가", r"\b(?:entered into|issued)\b", "조건부 긍정: 규제 불확실성 완화 가능; 최종 허가 미보장")
                elif "nuclear safety design agreement" in low and "department of energy" in low and re.search(r"\b(?:has approved|approved)\b", low):
                    # The 2026 approved NSDA is a permanent semantic event.
                    # A later unrelated filing must not resurrect it.
                    continue
            if not rule or not re.search(rule[2], low):
                continue
            label, stage, _, direction = rule
            facts.append(f"Item {item} {label}")
            stages.append(stage)
            directions.append(direction)
            for needle, detail in (
                ("no minimum purchase obligation", "최소 구매 의무 없음"),
                ("not judicially enforceable", "약정은 법원 강제집행 불가"),
                ("non-binding", "비구속 조건 명시"),
                ("power purchase agreement", "전력구매계약(PPA) 관련"),
                ("securities purchase agreement", "증권 매매계약 관련"),
                ("credit agreement", "신용·대출 계약 관련"),
                ("subject to", "조건부 조항 존재"),
            ):
                if needle in low:
                    extra.append(detail)
            if item == "5.02":
                if re.search(r"\b(?:resigned|resignation)\b", low):
                    extra.append("사임 관련 내용 포함")
                if re.search(r"\b(?:appointed|appointment)\b", low):
                    extra.append("선임 관련 내용 포함")
            if "does not assure" in low and "license" in low:
                extra.append("최종 허가·시점 보장 없음")
            for m in re.finditer(r"\b(\d[\d,]*(?:\.\d+)?)\s*(megawatts|gigawatts|MW|GW|shares|days|years)\b", section, re.I):
                units = {"megawatts":"MW","gigawatts":"GW","mw":"MW","gw":"GW","shares":"주","days":"일","years":"년"}
                extra.append(f"해당 항목 원문 수치 {m.group(1)}{units[m.group(2).lower()]}")
        if not facts:
            raise RuntimeError("8-K 본문 확보; 실제 중요 사건 자동 분류 불충분 — 발송·seen 확정 보류")
        return eid, message(
            " / ".join(facts), "직전 공개 내용과 비교 필요", "실제 공시 항목 본문 확인",
            date, "·".join(dict.fromkeys(stages)), "해당 Item의 당사자·금액·구속력·기존 상태 및 실제 이행 확인",
            "SEC 원문 또는 동일 회사 공시 사본", verified_url,
            facts=[*facts, *dict.fromkeys(extra)],
            details="공시 항목 본문 확인. 미추출된 계약금액·실명·기존 대비 수치는 미확인.",
            verdict="공시 본문 확인·추출된 사실 기준",

            direction=" / ".join(dict.fromkeys(directions)),
            impact_points=list(dict.fromkeys(directions)),
            market="공시의 실제 사업·재무 조건과 인허가 진전을 구분; 명시되지 않은 매출·수주·주가 효과 추정 금지",
            explanation="공시 제출 자체가 아니라 본문에서 식별된 사건 유형; 세부 조건 미확인은 그대로 표시",
        )
    if form in {"10-Q", "10-K"}:
        return eid, message(
            f"{form} 재무제표 및 사업보고서 원문 확인", "직전 보고기간", "새 보고기간 재무·사업 공시",
            date, "재무·자금조달", "현금·영업현금유출·순손실·연구개발비·추가 자금 필요액 비교",
            "SEC 재무보고서 원문 또는 동일 회사 공시 사본", verified_url,
            details="재무·사업 설명 원문 확인; 비교 가능한 수치 자동 검증 전",
            verdict="공식 재무보고서 확인·수치 분석 미완료",
            direction="실제 재무 수치 비교 전 방향 판단 보류",
            market="현금 소진·추가 자금조달 및 희석 위험이 핵심; 수치 비교 전 호재·악재 단정 금지",
        )
    return eid, message(
        f"{form} 증권 등록·공모 관련 원문 확인", "직전 등록·공모 조건", "신규 또는 변경 문서 공개",
        date, "자금조달", "발행 주식수·가격·순유입 현금·희석률·자금 사용처",
        "SEC 원문 또는 동일 회사 공시 사본", verified_url,
        verdict="공식 등록·공모 문서 확인·실제 조건 검증 필요",
        direction="양방향·조건 미확정", market="자금 확보 가능성과 기존주주 희석을 분리; 납입·발행 완료 확인 전 확정 자금조달 아님",
    )


def self_test() -> None:
    doe_false = """
    Program goal: reaching criticality for at least three concepts.
    Deep Fission Inc.
    Antares Nuclear successfully reached criticality.
    """
    assert not extract_doe_state(doe_false)["criticality"]

    doe_true = "Deep Fission Inc. successfully achieved first criticality at its Parsons reactor."
    assert extract_doe_state(doe_true)["criticality"]

    parsons_future = """
    We are targeting Q3 of 2026 to begin drilling our ~2,500 foot proof of concept borehole.
    Next Step: Apply for a Combined License under 10 CFR Part 52 with the NRC.
    """
    p = extract_parsons_state(parsons_future)
    assert not p["poc_drilling_started"]
    assert not p["nrc_col_submitted"]

    parsons_true = """
    Deep Fission has begun drilling its 2,500 foot proof of concept borehole.
    The company submitted a Combined License application to the NRC.
    """
    p = extract_parsons_state(parsons_true)
    assert p["poc_drilling_started"]
    assert p["nrc_col_submitted"]

    criticality_negation = "Deep Fission's Parsons project is not designed as a one-time criticality test."
    assert not _explicit_deep_fission_line(
        criticality_negation,
        r"(?:reached|achieved|successfully achieved)\s+(?:first\s+)?criticality",
    )
    press = ("Deep Fission settlement agreement with Nuclear Regulatory Commission "
             "docketing determination within 60 days of receiving a complete license application "
             "progress meetings at least quarterly Reactor Pilot Program avoid duplicative testing "
             "DOE has approved the Company's Nuclear Safety Design Agreement.")
    sec = ("Item 8.01 Other Events. Deep Fission on December 1, 2026 Last Energy and Valar Atomics "
           "entered into a Settlement Agreement with Nuclear Regulatory Commission. On December 2, 2026 "
           "commitment letter. Commitments are not judicially enforceable and does not assure any license.")
    assert release_date("View All Releases Dec 3, 2026 4:15 pm EST") == "2026-12-03"
    assert release_date("company signed agreement December 1, 2026") == ""
    assert settlement_press_ok(press) and settlement_sec_ok(sec)
    assert classify_press("Deep Fission Settles NRC Lawsuit", press, NRC_SETTLEMENT_RELEASE) == []
    assert not classify_press("Deep Fission publishes DOE-approved Nuclear Safety Design Agreement", press, "https://www.deepfission.com/newsroom/press-releases/detail/119/x")
    eid, msg = settlement_message(press, sec, NRC_SETTLEMENT_SEC, True)
    assert eid == NRC_SETTLEMENT_KEY and "60일" in msg and "강제집행" in msg and "정정" in msg and "시장 영향" in msg
    assert semantic_key("nsda-approved:https://example.invalid/old") == NSDA_KEY
    assert press_identity("https://www.deepfission.com/pr-media-kit/press-releases/detail/126/a") == press_identity(NRC_SETTLEMENT_RELEASE)
    assert not settlement_sec_ok("Item 8.01 old unrelated report")
    assert sec_item_sections("Item 1.01 Entry into a Material Definitive Agreement. " + "Company entered into a material agreement. " * 3 + "Item 9.01 exhibits").get("1.01")
    full_press = press + (" The letter provides early technical feedback and written application review schedules, "
                         "appropriate exemptions and risk-informed, performance-based reviews. "
                         "Deep Fission providing the necessary technical information on time. "
                         "Pre-application audit. Preliminary Documented Safety Analysis submitted in August 2026.")
    full_sec = sec + " The parties agreed to dismiss with prejudice. The release does not extend to other challenges."
    _, enriched = settlement_message(full_press, full_sec, NRC_SETTLEMENT_SEC, True)
    for expected in ("서면 신청서", "예비 안전성 분석서(PDSA) 제출", "150MW", "최소 구매 의무", "추가 근거"):
        assert expected in enriched, expected
    gpda = ("Deep Fission Signs Binding 25-Year Master Energy Purchase Agreement. Great Plains Development Authority. "
            "150 MW, 2,000 MW. no minimum purchase obligation. September 30, 2028. "
            "View All Releases Oct 20, 2026 7:30 am EDT.")
    gpda_events = classify_press("Deep Fission Signs Binding 25-Year Master Energy Purchase Agreement", gpda, GPDA_RELEASE)
    assert len(gpda_events) == 1 and "25년" in gpda_events[0][1] and "최소 구매 의무 없음" in gpda_events[0][1]
    print("deep_fission_structured_event_regression=passed")
    print("deep_fission_event_content_and_dedupe_regression=passed")
    print("deep_fission_v3_self_test=success")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["check", "self-test"], default="check")
    args = ap.parse_args()
    if args.mode == "self-test":
        self_test()
        return 0

    DATA.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for p in (PENDING, ALERT, STATUS, ERRORS):
        if p.exists():
            p.unlink()

    old = load_state()
    first_run = not bool(old)
    state = {
        "version": 3,
        "updated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "press_urls": dict(old.get("press_urls") or {}),
        "sec_filings": dict(old.get("sec_filings") or {}),
        "nrc": dict(old.get("nrc") or {}),
        "doe": dict(old.get("doe") or {}),
        "parsons": dict(old.get("parsons") or {}),
        "sent_event_ids": list(old.get("sent_event_ids") or []),
    }
    sent_ids = {semantic_key(eid) for eid in state["sent_event_ids"]}
    in_run_ids: set[str] = set()
    events: list[str] = []
    errors: list[str] = []
    fetched = 0

    def add_event(eid: str, msg: str):
        eid = semantic_key(eid)
        if eid in sent_ids or eid in in_run_ids:
            return
        in_run_ids.add(eid)
        events.append(msg)

    settlement_signal = (
        any(press_identity(url) == "release:126" for url in state["press_urls"])
        or NRC_SETTLEMENT_ACCESSION in state["sec_filings"]
        or any("/detail/126/" in eid for eid in state["sent_event_ids"])
    )
    try:
        raw = fetch(PRESS_URL)
        fetched += 1
        items = press_items(raw)
        if not items:
            raise RuntimeError("보도자료 목록에 유효한 발표 링크 없음")
        known_press = {press_identity(url) for url in state["press_urls"]}
        for url, title in items.items():
            identity = press_identity(url)
            if identity == "release:126":
                settlement_signal = True
                if NRC_SETTLEMENT_KEY in sent_ids or first_run:
                    state["press_urls"][url] = title
                continue
            if identity in known_press:
                continue
            if first_run:
                state["press_urls"][url] = title
                known_press.add(identity)
                continue
            try:
                detail = fetch(url)
                fetched += 1
                text, _ = parse_page(detail)
                if len(text) < 350 or "deep fission" not in norm(text):
                    raise RuntimeError("보도자료 본문·회사 식별 검증 실패")
                for eid, msg in classify_press(title, text, url):
                    add_event(eid, msg)
                state["press_urls"][url] = title
                known_press.add(identity)
            except Exception as exc:
                errors.append(f"보도자료 상세 조회 실패 {url}: {exc}")
    except Exception as exc:
        errors.append(f"보도자료 목록 조회 실패: {exc}")

    try:
        filings = sec_recent()
        fetched += 1
        if not filings:
            raise RuntimeError("SEC 중요 공시 목록 비정상 비어 있음")
        for accession, meta in filings.items():
            if accession == NRC_SETTLEMENT_ACCESSION:
                settlement_signal = True
                if NRC_SETTLEMENT_KEY in sent_ids or first_run:
                    state["sec_filings"][accession] = meta
                continue
            if accession in state["sec_filings"]:
                continue
            if first_run:
                state["sec_filings"][accession] = meta
                continue
            try:
                eid, msg = sec_message(accession, meta)
                add_event(eid, msg)
                state["sec_filings"][accession] = meta
            except Exception as exc:
                errors.append(f"SEC 상세 판정 보류 {accession}: {exc}")
    except Exception as exc:
        errors.append(f"SEC 조회 실패: {exc}")

    if settlement_signal and not first_run and NRC_SETTLEMENT_KEY not in sent_ids:
        try:
            body, _ = parse_page(fetch(NRC_SETTLEMENT_RELEASE, timeout=10))
            fetched += 1
            meta = {"form": "8-K", "date": "2026-12-04", "description": "FORM 8-K", "url": NRC_SETTLEMENT_SEC}
            sec_body, sec_url = sec_original(NRC_SETTLEMENT_ACCESSION, meta)
            fetched += 1
            correction = (any("/detail/126/" in eid for eid in state["sent_event_ids"])
                          or f"sec:{NRC_SETTLEMENT_ACCESSION}" in state["sent_event_ids"])
            eid, msg = settlement_message(body, sec_body, sec_url, correction)
            add_event(eid, msg)
            state["press_urls"][NRC_SETTLEMENT_RELEASE] = "Deep Fission Settles NRC Lawsuit"
            state["sec_filings"][NRC_SETTLEMENT_ACCESSION] = meta
            print("deep_fission_nrc_settlement_verified=true correction=" + str(correction).lower())
        except Exception as exc:
            errors.append(f"NRC 소송 합의 원문 대조 보류: {exc}")
            print("deep_fission_nrc_settlement_held=true")

    try:
        raw = fetch(NRC_URL)
        fetched += 1
        text, _ = parse_page(raw)
        current = extract_nrc_state(text)
        previous = state["nrc"]
        if "deep fission" not in norm(text) or (current.get("phase") == "unknown" and not current.get("statuses")):
            raise RuntimeError("NRC 대상 문서·상태 파싱 불가")
        current["statuses"] = {**(previous.get("statuses") or {}), **current.get("statuses", {})}
        if current.get("phase") == "unknown" and previous:
            current["phase"] = previous.get("phase", "unknown")
        if not first_run and previous:
            prev_phase = previous.get("phase")
            cur_phase = current.get("phase")
            if cur_phase and cur_phase != "unknown" and cur_phase != prev_phase:
                eid = f"nrc-phase:{prev_phase}->{cur_phase}"
                add_event(eid, message(
                    "NRC의 Deep Fission licensing phase가 공식 변경",
                    str(prev_phase), str(cur_phase), "",
                    "인허가", "NRC docketing·review schedule·RAI/EIS/hearing",
                    "U.S. NRC", NRC_URL,
                ))
            prev_status = previous.get("statuses") or {}
            for key, cur in (current.get("statuses") or {}).items():
                prev = prev_status.get(key)
                if prev and cur != prev:
                    eid = f"nrc-status:{key}:{prev}->{cur}"
                    add_event(eid, message(
                        f"NRC 문서 심사 상태 변경: {key}",
                        prev, cur, "", "인허가",
                        "다음 NRC review milestone과 Combined License 실제 제출 여부",
                        "U.S. NRC", NRC_URL,
                    ))
        state["nrc"] = current
    except Exception as exc:
        errors.append(f"NRC 조회 실패: {exc}")

    try:
        raw = fetch(DOE_URL)
        fetched += 1
        text, _ = parse_page(raw)
        current = extract_doe_state(text)
        previous = state["doe"]
        if not current.get("selected"):
            raise RuntimeError("DOE 원천에서 Deep Fission 식별 불가")
        current = {k: bool(v or previous.get(k)) for k, v in current.items()}
        if not first_run and previous:
            for key in ["criticality", "fuel_loading", "full_power"]:
                if current.get(key) and not previous.get(key):
                    if key == "criticality":
                        fact = "DOE 공식 페이지에서 Deep Fission의 실제 임계 도달이 확인됨"
                        prev, cur, nxt = "임계 미도달", "임계 도달", "출력시험·후속 DOE authorization·NRC 상업허가"
                    elif key == "fuel_loading":
                        fact = "DOE 공식 페이지에서 Deep Fission의 실제 fuel loading이 확인됨"
                        prev, cur, nxt = "연료 장전 전", "연료 장전 착수/완료", "criticality·안전시험"
                    else:
                        fact = "DOE 공식 페이지에서 Deep Fission의 full-power milestone이 확인됨"
                        prev, cur, nxt = "전출력 전", "전출력 milestone", "상업운전 전환·NRC 허가"
                    add_event(f"doe:{key}", message(
                        fact, prev, cur, "", "실증", nxt, "U.S. DOE", DOE_URL,
                    ))
        state["doe"] = current
    except Exception as exc:
        errors.append(f"DOE 조회 실패: {exc}")

    try:
        raw = fetch(PARSONS_URL)
        fetched += 1
        text, _ = parse_page(raw)
        current = extract_parsons_state(text)
        previous = state["parsons"]
        if "parsons" not in norm(text) or "deep fission" not in norm(text):
            raise RuntimeError("Parsons 프로젝트 원천 식별 실패")
        current = {k: bool(v or previous.get(k)) for k, v in current.items()}
        if not first_run and previous:
            for key, meta in MILESTONE_META.items():
                if key not in current:
                    continue
                if current.get(key) and not previous.get(key):
                    fact, prev, cur, stage, _axes_unused, nxt, url, source = meta
                    add_event(f"parsons:{key}", message(
                        fact, prev, cur, "", stage, nxt, source, url,
                    ))
        state["parsons"] = current
    except Exception as exc:
        errors.append(f"Parsons 조회 실패: {exc}")

    if first_run:
        events = []
        in_run_ids.clear()

    state["sent_event_ids"] = list(dict.fromkeys(state["sent_event_ids"] + sorted(in_run_ids)))
    PENDING.write_text(json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")

    if events:
        ALERT.write_text("\n\n---\n\n".join(events) + "\n", encoding="utf-8")

    if errors:
        ERRORS.write_text("\n".join(errors) + "\n", encoding="utf-8")

    STATUS.write_text(
        "# Deep Fission v3 감시 상태\n"
        f"- 확인 시각: {kst_now()}\n"
        f"- 원천 조회 수: {fetched}\n"
        f"- 신규 알림 수: {len(events)}\n"
        f"- 최초 기준선: {'예' if first_run else '아니오'}\n"
        f"- 오류 수: {len(errors)}\n"
        f"- 조회 판정: {'부분/전체 조회 실패·미확인' if errors else '정상 조회'}\n"
        "- 판정 방식: raw HTML hash 미사용, 공식 신규 문서/semantic milestone transition만 사용\n",
        encoding="utf-8",
    )
    print(f"deep_fission_v3_fetched={fetched}")
    print(f"deep_fission_v3_events={len(events)}")
    print(f"deep_fission_v3_errors={len(errors)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
