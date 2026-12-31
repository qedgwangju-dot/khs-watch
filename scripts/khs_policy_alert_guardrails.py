#!/usr/bin/env python3
"""Post-run quality guardrails for KHS policy watch alerts.

This script runs after the source watcher and before Telegram delivery. It keeps
the detector broad, but makes the delivered alert stricter: sectors must have
direct text evidence, low-impact false positives are removed, and delivered
titles are Koreanized.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from khs_domestic_telecom_policy_watch import has_telecom_subject
    from khs_policy_alert_explainer import LIMITED_IMPACT, display_decision_impacts, ensure_explained, explanation_lines
except ImportError:  # pragma: no cover - supports module-style local tests.
    from scripts.khs_domestic_telecom_policy_watch import has_telecom_subject
    from scripts.khs_policy_alert_explainer import LIMITED_IMPACT, display_decision_impacts, ensure_explained, explanation_lines

KST = ZoneInfo("Asia/Seoul")
OUT_DIR = Path("out")
REPORT_PATH = OUT_DIR / "khs_policy_watch.md"
ALERT_PATH = OUT_DIR / "khs_policy_watch_alert.md"
TITLE_PATH = OUT_DIR / "khs_policy_watch_alert_title.txt"
ALERTS_JSON_PATH = OUT_DIR / "khs_policy_watch_alerts.json"
KOREA_PERSONNEL_ALERTS_JSON_PATH = OUT_DIR / "khs_korea_presidential_personnel_alerts.json"


SECTOR_RULES: list[tuple[str, list[str]]] = [
    ("미국 국채/금리/달러", [
        "marketable borrowing estimates", "privately-held net marketable debt",
        "quarterly refunding", "borrowing estimate", "cash balance",
    ]),
    ("풍력/해상풍력", [
        "offshore wind", "wind energy", "wind lease", "wind leasing", "wind project",
        "wind area", "wind auction", "wind farm", "wind turbine",
    ]),
    ("전력망/데이터센터", [
        "ferc", "electric grid", "power grid", "transmission", "interconnection",
        "large load", "data center", "datacenter",
    ]),
    ("원전/전력기기", [
        "nuclear", "reactor", "uranium", "transformer", "small modular reactor", "smr",
        "bwrx-300", "first program", "samsung c&t", "ge vernova", "hitachi",
    ]),
    ("반도체/AI", [
        "semiconductor", "semiconductors", "chips", "chip export", "export control",
        "export controls", "entity list", "nvidia", "hbm", "artificial intelligence", "ai",
    ]),
    ("2차전지/핵심광물", [
        "battery", "batteries", "lithium", "critical mineral", "critical minerals",
        "rare earth", "cobalt", "nickel", "graphite", "manganese",
    ]),
    ("방산/지정학", [
        "sanctions", "missile", "defense", "national security", "iran", "israel",
        "middle east", "hormuz", "strait of hormuz", "red sea", "houthi", "strike",
        "ceasefire", "war powers", "russia", "ukraine", "nato", "china", "taiwan",
        "north korea", "usfk",
    ]),
    ("정유/화학/해운", [
        "oil", "brent", "wti", "crude", "lng", "natural gas", "hormuz",
        "strait of hormuz", "red sea", "houthi", "tanker", "shipping", "freight",
        "maritime",
    ]),
    ("바이오/FDA", [
        "fda", "clinical", "drug", "complete response letter", "crl",
    ]),
    ("관세/수출주", [
        "tariff", "tariffs", "section 301", "section 232", "ustr", "customs enforcement",
        "import duty", "export control", "export controls", "entity list",
    ]),
    ("태양광/폴리실리콘", [
        "polysilicon", "solar cell", "solar cells", "solar module", "solar modules",
        "photovoltaic", "photovoltaics", "minimum import price", "proclamation 11052",
    ]),
    ("통신/FCC/위성", [
        "fcc", "federal communications commission", "spectrum", "broadband",
        "wireless", "wireline", "satellite", "space bureau", "telecommunications",
    ]),
    ("국내 통신정책/통신3사", [
        "가계통신비", "통신비", "통신요금", "요금제", "5g 요금제", "중간요금제",
        "선택약정", "할인율", "단말기유통법", "단통법", "공시지원금", "전환지원금",
        "과학기술정보통신부", "과기정통부", "방송통신위원회", "방통위",
        "sk텔레콤", "kt", "lg유플러스", "arpu", "가입자당 평균매출",
    ]),
    ("금융/자본시장/스테이블코인", [
        "스테이블코인", "원화 스테이블코인", "디지털자산기본법", "디지털자산 기본법",
        "가상자산 2단계", "2단계 입법", "2단계법", "가상자산법", "디지털자산법",
        "준비자산", "상환청구권", "예금 대체", "한국은행", "금융위원회", "금융당국",
    ]),
    ("은행/핀테크/결제", [
        "은행", "은행권", "핀테크", "전자금융업자", "결제사업자", "지급결제",
        "결제 인프라", "결제 표준", "발행 주체", "발행주체",
    ]),
    ("가상자산거래소/디지털자산", [
        "가상자산거래소", "거래소", "디지털자산", "가상자산", "결제토큰",
        "디지털자산법", "가상자산법",
    ]),
    ("행정명령/대통령문서", [
        "executive order", "presidential memorandum", "presidential determination",
        "national security memorandum", "presidential permit", "proclamation",
    ]),
    ("해양광물/해양개발", [
        "marine minerals", "mineral leasing", "mineral lease", "offshore mineral",
        "outer continental shelf mineral", "sand", "sediment",
    ]),
]

LOW_IMPACT_TITLE_MARKERS = [
    "petition for reconsideration",
    "petition for reconsideration of action in rulemaking proceeding",
    "digital opportunity data collection",
    "modernizing the fcc form 477 data program",
    "delete, delete, delete",
    "television broadcasting services",
    "sunshine act meetings",
    "open commission meeting",
    "open commission meetings",
    "sunshine notice",
]

FCC_RESILIENT_NETWORKS_TERMS = [
    "resilient networks",
    "disruptions to communications",
    "disaster information reporting system",
    "dirs",
    "outage reporting",
    "network outage reporting",
    "communications disruption",
    "disaster reporting",
]

NATIONAL_EMERGENCY_CONTINUATION = "continuation of the national emergency"

DIRECT_DECISION_LABELS = {"매출·마진·현금흐름", "밸류에이션/할인율", "수급", "시간표"}
GENERIC_SECTORS = {"정책/규제 일반", "행정명령/대통령문서"}
GENERIC_VALUE_CHAINS = {"직접 연결 업종 확인 필요"}
TIMELINE_MATERIAL_TERMS = [
    "effective date", "implementation", "deadline", "approval", "authorization",
    "permit", "license", "executive order", "presidential memorandum",
    "final rule", "interim final rule", "clinical", "fda approval", "crl",
    "earnings", "guidance", "contract", "supply agreement", "tariff",
    "export control", "loan guarantee", "funding opportunity", "conditional commitment",
    "notice of proposed rulemaking", "nprm", "proposed rule", "rulemaking",
    "request for comments", "public hearing", "comment period", "comment deadline",
    "investigation", "probe", "review", "inquiry", "seeks public input",
    "preparing", "considering", "proposed ban", "ban", "restriction",
    "import ban", "tariff review", "section 232 investigation",
    "section 301 review", "agency order", "directive", "roadmap",
    "program launch", "solicitation", "application deadline",
    "시행일", "마감일", "허가", "승인", "인허가", "행정명령", "최종규칙",
    "임상", "허가", "실적", "가이던스", "계약", "공급계약", "관세", "수출통제",
    "대출보증", "자금지원", "조건부 지원",
    "규칙안", "입법예고", "규정안", "의견수렴", "공청회", "의견 제출",
    "조사 착수", "검토 착수", "수입금지", "금지 검토", "제한 검토",
    "관세 검토", "프로그램 공고", "신청 마감", "공모", "로드맵", "부처 지시",
]


def term_in_text(text: str, term: str) -> bool:
    term = term.lower()
    if re.fullmatch(r"[a-z0-9]+", term):
        return re.search(rf"\b{re.escape(term)}\b", text) is not None
    return term in text


def has_any(text: str, terms: list[str]) -> bool:
    return any(term_in_text(text, term) for term in terms)


def haystack_for(item: dict) -> str:
    matched_terms = " ".join(
        term
        for terms in (item.get("matched") or {}).values()
        for term in terms
    )
    return " ".join(
        str(part or "")
        for part in (
            item.get("source"),
            item.get("title"),
            item.get("summary"),
            matched_terms,
        )
    ).lower()


def is_personnel(item: dict) -> bool:
    return "korea_presidential_personnel" in (item.get("matched") or {})


def is_whitehouse(item: dict) -> bool:
    source = str(item.get("source") or "").lower()
    link = str(item.get("link") or "").lower()
    return source.startswith("white house") or "whitehouse.gov" in link


def is_domestic_telecom_policy(item: dict) -> bool:
    return bool(item.get("telecom_policy_risk")) or "korea_telecom_policy" in (item.get("matched") or {})


def is_domestic_stablecoin_policy(item: dict) -> bool:
    return bool(item.get("domestic_stablecoin_policy_watch")) or "korea_stablecoin_policy" in (item.get("matched") or {})


def is_china_mofcom_trade_control(item: dict) -> bool:
    text = haystack_for(item)
    source = str(item.get("source") or "").lower()
    has_authority = (
        "china mofcom" in source
        or has_any(text, ["mofcom", "china ministry of commerce", "chinese ministry of commerce", "中国商务部", "商务部"])
    )
    has_action = has_any(
        text,
        [
            "export ban", "export suspension", "suspend exports", "export control", "export licensing",
            "tariff", "anti-dumping", "antidumping", "countervailing",
            "出口管制", "暂停出口", "停止出口", "禁止出口", "关税", "反倾销", "反补贴",
        ],
    ) or ("出口" in text and has_any(text, ["管制", "暂停", "停止", "禁止", "许可", "禁令"])) or (
        has_any(text, ["export", "exports"])
        and has_any(text, ["suspend", "suspends", "suspended", "ban", "bans", "banned"])
    )
    return has_authority and has_action


def is_fcc_800_uas_adopted_event(item: dict) -> bool:
    """Identify only the FCC 800MHz Cellular 50MHz drone decision."""
    text = haystack_for(item)
    link = str(item.get("link") or "").lower()
    if "fcc-opens-more-cellular-spectrum-drones" in link:
        return True
    return (
        ("fcc" in text or "federal communications commission" in text)
        and ("800 mhz" in text or "800mhz" in text)
        and ("cellular" in text or "셀룰러" in text)
        and ("50 mhz" in text or "50mhz" in text or "50 megahertz" in text)
        and ("drone" in text or "uas" in text or "무인항공" in text)
    )


def trusted_lane_has_fcc_800_uas_event() -> bool:
    """Suppress a generic FCC duplicate only after confirmed Telegram delivery.

    An in-memory/markdown report is not evidence of a successful send.
    Pending dedicated news may fail a format guard or the Telegram API, so
    it must never consume the generic fallback.
    """
    history = Path("data/khs_trusted_policy_news_seen.json")
    try:
        data = json.loads(history.read_text(encoding="utf-8"))
        return any(
            isinstance(value, dict)
            and value.get("key") == "us_fcc_800mhz_uas_cellular_authorization"
            for value in (data.get("seen") or {}).values()
        )
    except (OSError, ValueError, AttributeError):
        return False


def is_fcc_robot_inverter_covered_policy(item: dict) -> bool:
    """This FCC chronology has one delivery owner: trusted policy news watch."""
    text = haystack_for(item)
    source = str(item.get("source") or "").lower()
    link = str(item.get("link") or "").lower()
    has_fcc = (
        "fcc" in source
        or "federal communications commission" in text
        or "fcc.gov" in link
        or "docs.fcc.gov" in link
    )
    has_scope = has_any(
        text,
        [
            "foreign-produced power inverter", "foreign-produced power inverters",
            "power inverter", "power inverters",
            "foreign-produced advanced robotic devices", "advanced robotic devices",
            "robotic devices",
        ],
    )
    has_action = has_any(
        text,
        [
            "covered list", "equipment authorization", "conditional approval",
            "da 26-786", "da 26-870", "da 26-957", "da 26-996",
        ],
    )
    return bool(has_fcc and has_scope and has_action)


def is_fcc_resilient_networks_policy(item: dict) -> bool:
    source = str(item.get("source") or "").lower()
    if "fcc" not in source and "federal communications commission" not in haystack_for(item):
        return False
    return has_any(haystack_for(item), FCC_RESILIENT_NETWORKS_TERMS)


def direct_sectors(item: dict) -> list[str]:
    if item.get("document_type") == "Business Advisory" and item.get("body_verified"):
        return item.get("sectors") or ["해외사업·공급망"]
    if item.get("policy_event_key") == "us-section232-robotics-machinery-proclamation-2026-10-28":
        return ["로봇/산업기계", "산업자동화/공작기계", "감속기/액추에이터"]
    if is_personnel(item):
        return item.get("sectors") or ["한국 대통령실/고위급 인사"]
    if is_domestic_telecom_policy(item):
        return item.get("sectors") or ["국내 통신정책/통신3사"]
    if is_domestic_stablecoin_policy(item):
        return item.get("sectors") or [
            "금융/자본시장/스테이블코인",
            "은행/핀테크/결제",
            "가상자산거래소/디지털자산",
        ]
    if is_china_mofcom_trade_control(item):
        text = haystack_for(item)
        if has_any(text, ["helium", "氦"]):
            return ["반도체/HBM 공정가스", "디스플레이/광섬유", "산업가스", "의료기기/MRI"]
        if has_any(
            text,
            ["rare earth", "稀土", "gallium", "镓", "germanium", "锗", "graphite", "石墨", "antimony", "锑", "tungsten", "钨", "indium", "铟"],
        ):
            return ["핵심광물/소재", "반도체", "2차전지", "방산/전력전자"]
        return ["중국 수출통제/핵심소재", "공급망", "관세/수출주"]
    if is_fcc_resilient_networks_policy(item):
        return ["미국 통신망 복구/장애보고"]

    text = haystack_for(item)
    sectors = [label for label, terms in SECTOR_RULES if has_any(text, terms)]

    # BOEM/BSEE alone is not a wind signal. Keep marine mineral language separate
    # unless the item explicitly says wind.
    if "풍력/해상풍력" in sectors and not has_any(
        text,
        ["offshore wind", "wind energy", "wind lease", "wind leasing", "wind project", "wind area", "wind auction", "wind farm", "wind turbine"],
    ):
        sectors.remove("풍력/해상풍력")

    # "mineral leasing" is not automatically a battery/critical-minerals signal.
    if "2차전지/핵심광물" in sectors and not has_any(
        text,
        ["battery", "batteries", "lithium", "critical mineral", "critical minerals", "rare earth", "cobalt", "nickel", "graphite", "manganese"],
    ):
        sectors.remove("2차전지/핵심광물")

    return sectors or ["정책/규제 일반"]


def is_low_impact_false_positive(item: dict) -> bool:
    if is_personnel(item):
        return False

    text = haystack_for(item)
    source = str(item.get("source") or "").lower()
    title = str(item.get("title") or "").lower()
    link = str(item.get("link") or "").lower()

    original = str(item.get("original_title") or title)
    if is_domestic_telecom_policy(item) and not has_telecom_subject(original):
        item["guardrail_note"] = "원제에 통신 정책 대상이 없어 주변 기사 문구에 따른 오분류 제외"
        return True
    if is_whitehouse(item) and re.search(
        r"\bpresidential message on [^\n/]*\b(?:birthday|anniversary)\b",
        (original + "\n" + link).replace("-", " "), re.I,
    ):
        item["guardrail_note"] = "백악관 기념 메시지는 관세·안보 정책 결정문이 아님"
        return True

    if is_fcc_800_uas_adopted_event(item) and trusted_lane_has_fcc_800_uas_event():
        item["guardrail_note"] = (
            "FCC 800MHz 드론 최종 채택은 Telegram 전송이 확인된 사건이므로"
            " 기존 성공 기록을 기준으로 중복 송출을 차단합니다."
        )
        return True

    if is_fcc_robot_inverter_covered_policy(item):
        item["guardrail_note"] = (
            "FCC 로봇·인버터 Covered List는 khs_trusted_policy_news_watch.py 한 경로에서 "
            "공식 문서번호·Released 날짜 기준으로만 송출해 중복·기사 재게시 날짜 오인을 차단"
        )
        return True

    if is_whitehouse(item) and title.startswith("congressional bills ") and "signed into law" in title:
        item["guardrail_note"] = "법안 번호 묶음 서명 브리핑은 개별 법안별 시장 고충격성이 검증되지 않아 통합 고충격 알림에서 제외"
        return True

    if "federal register fcc" in source and "notice of debarment" in title and "e-rate" in title:
        item["guardrail_note"] = "FCC E-Rate 개인 제재 공지는 광범위한 통신 규제·CAPEX 변화가 아니어서 고충격 알림에서 제외"
        return True

    if is_whitehouse(item) and (
        "accelerates veterans" in title
        or "veterans-access-to-benefits" in link
    ):
        item["guardrail_note"] = "재향군인 복지·기록공유·행정 전산 현대화 조치는 AI 언급만으로 한국장 고충격 정책으로 분류하지 않음"
        return True

    is_boem_marine_mineral = (
        "boem" in source
        and has_any(text, ["mineral leasing", "mineral lease", "marine minerals", "offshore mineral"])
        and not has_any(text, ["offshore wind", "critical mineral", "critical minerals", "lithium", "rare earth", "oil", "gas"])
    )
    if is_boem_marine_mineral:
        item["guardrail_note"] = "BOEM 해양광물 임대 의견수렴은 원문상 풍력·핵심광물·관세 직접 근거가 없어 고충격 알림에서 제외"
        return True

    is_boem_space_launch = (
        "boem" in source
        and has_any(text, [
            "outer continental shelf space",
            "space launch",
            "launch & recovery",
            "launch and recovery",
            "launch recovery",
        ])
        and not has_any(text, [
            "offshore wind",
            "wind energy",
            "critical mineral",
            "critical minerals",
            "oil",
            "gas",
            "electric grid",
            "power grid",
            "data center",
            "datacenter",
            "tariff",
        ])
    )
    if is_boem_space_launch:
        item["guardrail_note"] = "BOEM OCS space launch/recovery item lacks direct Korean-market earnings, rate, flow, or timetable impact and is excluded"
        return True

    if "federal register fcc" in source and any(marker in title for marker in LOW_IMPACT_TITLE_MARKERS):
        item["guardrail_note"] = "FCC 행정 데이터 수집·지역 방송·회의 공지는 한국장 고충격 가격 변수로 보기 어려워 제외"
        return True

    if NATIONAL_EMERGENCY_CONTINUATION in title:
        item["guardrail_note"] = "기존 국가비상사태 연례 연장은 신규 제재·관세·수출통제 조치가 아니므로 제외"
        return True

    return False


def has_actionable_decision_impact(item: dict) -> bool:
    """Allow delivery only when the alert changes a market decision axis."""
    if is_personnel(item):
        return True
    if is_fcc_resilient_networks_policy(item):
        item["guardrail_note"] = "FCC 재난통신 장애보고 절차 정비는 시간표만 있고 매출·밸류에이션·수급 연결이 약해 송출 제외"
        return False

    labels = set(display_decision_impacts(item.get("impacts")))
    if not labels or labels == {LIMITED_IMPACT}:
        item["guardrail_note"] = "매출·마진·현금흐름, 밸류에이션/할인율, 수급, 시간표 중 바뀐 축이 없어 송출 제외"
        return False
    if not labels.intersection(DIRECT_DECISION_LABELS):
        item["guardrail_note"] = "시장 의사결정 축으로 분류되지 않아 송출 제외"
        return False

    sectors = set(str(sector) for sector in item.get("sectors") or [])
    value_chains = set(str(chain) for chain in item.get("korea_value_chain") or [])
    has_direct_sector = bool(sectors - GENERIC_SECTORS)
    has_direct_value_chain = bool(value_chains - GENERIC_VALUE_CHAINS)
    if not has_direct_sector and not has_direct_value_chain:
        item["guardrail_note"] = "한국장 연결 업종·밸류체인 근거가 약해 송출 제외"
        return False

    # A pure timeline item can pass when it starts an official/high-trust process
    # that investors can track, even before final approval or contract signing.
    if labels == {"시간표"} and not has_any(haystack_for(item), TIMELINE_MATERIAL_TERMS):
        item["guardrail_note"] = "단순 시간표 후보일 뿐 공식 절차 착수·의견수렴·조사·정책 시행·계약 등 추적 가능한 근거가 약해 송출 제외"
        return False
    return True


def mostly_ascii(value: str) -> bool:
    letters = [ch for ch in value if ch.isalpha()]
    if not letters:
        return False
    ascii_letters = [ch for ch in letters if ord(ch) < 128]
    return len(ascii_letters) / max(len(letters), 1) >= 0.75


def korean_title_for(item: dict) -> str:
    original = str(item.get("title") or "").strip()
    link = str(item.get("link") or "").lower()
    if is_whitehouse(item) and (
        "responds to canada" in original.lower()
        or "responds-to-canadas-retaliation" in link
    ):
        return "백악관, 캐나다 보복관세 대응 수입금지·관세 범위 조정"

    existing = str(item.get("title_ko") or "").strip()
    if existing:
        return existing
    source = str(item.get("source") or "").lower()
    text = haystack_for(item)

    if (
        "certain carbon and alloy steel cut-to-length plate" in original.lower()
        and "notice of court decision not in harmony" in original.lower()
        and "amended final results" in original.lower()
    ):
        item["title_ko"] = "미 상무부, 한국산 탄소·합금강 후판 상계관세 재심 판결·최종결과 정정"
        item["policy_plain_summary"] = (
            "미 연방관보는 한국산 탄소·합금강 후판의 상계관세 행정재심 결과와 "
            "불일치하는 법원 결정 및 정정된 최종결과를 공지했습니다. "
            "구체 세율은 해당 공고의 결정표를 확인해야 합니다."
        )
        return item["title_ko"]
    if (
        "circular welded non-alloy steel pipe" in original.lower()
        and "final results" in original.lower()
        and "2023-2024" in original.lower()
    ):
        item["title_ko"] = "미 상무부, 한국산 원형용접 비합금강관 2023~2024년 반덤핑 재심 최종결과"
        item["policy_plain_summary"] = (
            "미 연방관보가 한국산 원형용접 비합금강관의 2023~2024년 "
            "반덤핑 관세 행정재심 최종결과를 공지했습니다. "
            "기업별 실제 적용 세율은 원문 결과표와 대조해야 합니다."
        )
        return item["title_ko"]
    if is_domestic_telecom_policy(item):
        return str(item.get("original_title") or original).strip()
    if is_domestic_stablecoin_policy(item):
        return "국내 디지털자산 정책: 원화 스테이블코인 법안·결제 표준 체크"
    if (
        "2026-22726" in link
        or ("polysilicon" in text and "agency information collection activities" in original.lower())
    ):
        return "미 상무부, 폴리실리콘 면제 신청 정보수집 의견수렴 공고"
    if (
        "polysilicon" in text
        and "11052" in text
        and (
            "measures to restrict stockpiling" in text
            or ("stockpil" in text and ("temporary final rule" in text or "import prohibition" in text))
        )
    ):
        return "미 상무부, 폴리실리콘 사재기 차단 규칙 시행"
    if (
        "polysilicon" in text
        and "11052" in text
        and has_any(text, ["minimum import price", "15% ad valorem", "15 percent ad valorem", "adjusting imports of polysilicon"])
    ):
        return "미국, 폴리실리콘 Section 232 최저수입가격·관세 조치"
    if has_any(text, ["space photovoltaics research and development partnership intermediary agreement", "space-based pv", "solar panels in space applications"]):
        return "미 에너지부, 우주태양광 R&D 지원사업 공고"
    if is_fcc_resilient_networks_policy(item):
        return "FCC, 재난 시 통신망 장애보고 시스템(DIRS) 현대화 최종규칙 공표"
    if "export control" in text or "entity list" in text:
        return "미국, 반도체·첨단기술 수출통제 규정 공표"
    if "section 301" in text or "tariff" in text or "customs enforcement" in text:
        return "미국, 관세·통관 집행 관련 규정 공표"
    if "memorandum of cooperation" in text and ("small modular reactor" in text or "smr" in text):
        return "미·일·한, 제3국 SMR 배치 협력 MOC 체결"
    if "nuclear" in text or "reactor" in text or "uranium" in text:
        return "미국, 원전·핵연료 관련 정책 문서 공표"
    if "ferc" in text or "transmission" in text or "interconnection" in text or "power grid" in text:
        return "FERC, 전력망·전력시장 관련 규정 공표"
    if "fcc" in source or "federal communications commission" in text:
        if "spectrum" in text or "satellite" in text:
            return "FCC, 주파수·위성통신 관련 규정 공표"
        if "broadband" in text:
            return "FCC, 브로드밴드 통신 규정 공표"
        return "FCC, 통신 규제 문서 공표"
    if "fda" in text or "complete response letter" in text or "drug" in text:
        return "FDA, 바이오·의약품 규제 결정 공표"
    if "critical mineral" in text or "lithium" in text or "rare earth" in text:
        return "미국, 핵심광물 공급망 관련 정책 문서 공표"
    if "presidential" in source or "federal register presidential" in source:
        return "미국, 대통령 정책 문서 공표"
    if mostly_ascii(original):
        return "미국, 정책·규제 문서 공표"
    return original


def normalize_title(item: dict) -> None:
    original = str(item.get("title") or "").strip()
    ko_title = korean_title_for(item)
    if original and ko_title != original:
        item.setdefault("original_title", original)
        item["title"] = ko_title


def dedup_key(item: dict) -> str:
    if item.get("policy_event_key") == "us-section232-robotics-machinery-proclamation-2026-10-28":
        return "policy-event|us-section232-robotics-machinery-proclamation-2026-10-28"
    title = str(item.get("title") or "").lower()
    link = str(item.get("link") or "").lower()
    source = str(item.get("source") or "").lower()
    return "|".join([source, re.sub(r"\s+", " ", title).strip(), link.rsplit("/", 1)[0]])


def render_report(alerts: list[dict], now: dt.datetime) -> str:
    lines = [f"🚨 KHS 정책·규제 고충격 워치 · {now:%Y년 %m월 %d일 %H:%M KST}", ""]
    if not alerts:
        lines.extend([
            "고충격 정책·규제 변경 직접 확인 없음",
            "",
            "💡 워치 판단: 이번 실행에서 매출·마진·현금흐름, 밸류에이션/할인율, 수급, 시간표를 새로 바꾼 확정 이벤트는 직접 확인되지 않았습니다.",
            "",
            "투자 조언이 아닌 참고용 정책·규제 알림입니다.",
        ])
        return "\n".join(lines) + "\n"

    for idx, alert in enumerate(alerts, 1):
        matched_terms = sorted({term for terms in (alert.get("matched") or {}).values() for term in terms})
        matched_keys = ", ".join((alert.get("matched") or {}).keys()) or "정책/규제"
        lines.extend([
            f"## {idx}. [{alert.get('importance', '중')}·{alert.get('status', '확정')}] {str(alert.get('title') or '').strip()}",
            f"- 상태 변화: {matched_keys} 신호 확인 ({', '.join(matched_terms[:8])})",
            f"- 원문/출처: [{alert.get('source', 'source')}]({alert.get('link', '')}) · 원천시각 {alert.get('published_kst') or '확인 불가'} · 조회 {now:%H:%M KST}",
            *explanation_lines(alert),
            *([f"- 국내 통신정책 체크: {alert.get('telecom_policy_check')}"] if alert.get("telecom_policy_check") else []),
            *([f"- 체크할 리스크: {alert.get('telecom_risk_table')}"] if alert.get("telecom_risk_table") else []),
            *([f"- 구조 변화: {alert.get('telecom_structure_note')}"] if alert.get("telecom_structure_note") else []),
            *([f"- 국내 스테이블코인 정책 체크: {alert.get('stablecoin_policy_check')}"] if alert.get("stablecoin_policy_check") else []),
            *([f"- 체크할 리스크: {alert.get('stablecoin_risk_table')}"] if alert.get("stablecoin_risk_table") else []),
            *([f"- 구조 변화: {alert.get('stablecoin_structure_note')}"] if alert.get("stablecoin_structure_note") else []),
            "- 즉시 체크: 원문 전문, 시행일/마감일, 한국 밸류체인 노출, 관련 해외 티커·ETF 반응",
            "",
        ])
    lines.extend([
        "💡 워치 판단: 이번 실행은 매출·마진·현금흐름, 밸류에이션/할인율, 수급, 시간표 중 실제로 바뀐 축을 기준으로 정책/규제 상태 변화 후보를 감지했습니다. 장전 레이더에서 원문 전문과 시장 반응을 재확인해야 합니다.",
        "",
        "투자 조언이 아닌 참고용 정책·규제 알림입니다.",
    ])
    return "\n".join(lines) + "\n"


def clear_alert_outputs(now: dt.datetime) -> None:
    report = render_report([], now)
    REPORT_PATH.write_text(report, encoding="utf-8")
    for path in (ALERT_PATH, TITLE_PATH, ALERTS_JSON_PATH):
        if path.exists():
            path.unlink()


def write_general_outputs(alerts: list[dict], now: dt.datetime) -> None:
    if not alerts:
        clear_alert_outputs(now)
        return
    report = render_report(alerts, now)
    REPORT_PATH.write_text(report, encoding="utf-8")
    ALERT_PATH.write_text(report, encoding="utf-8")
    ALERTS_JSON_PATH.write_text(json.dumps(alerts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    top = alerts[0]
    TITLE_PATH.write_text(f"KHS 정책 워치: [{top.get('importance', '중')}] {str(top.get('title') or '')[:70]}\n", encoding="utf-8")


def main() -> int:
    if not ALERTS_JSON_PATH.exists():
        return 0

    now = dt.datetime.now(tz=KST)
    try:
        alerts = json.loads(ALERTS_JSON_PATH.read_text(encoding="utf-8"))
    except Exception:
        return 0

    general_alerts: list[dict] = []
    personnel_alerts: list[dict] = []
    whitehouse_count = 0
    seen: set[str] = set()
    for item in alerts:
        if item.get("document_fact_key"):
            ensure_explained(item)
            key = str(item["fingerprint"])
            if key not in seen:
                general_alerts.append(item)
                seen.add(key)
            continue
        if is_whitehouse(item):
            whitehouse_count += 1
        item["sectors"] = direct_sectors(item)
        if is_low_impact_false_positive(item):
            print(f"policy_guardrail_drop source={item.get('source')!r} title={item.get('title')!r} reason={item.get('guardrail_note')!r}")
            continue
        ensure_explained(item)
        if not has_actionable_decision_impact(item):
            print(f"policy_guardrail_drop source={item.get('source')!r} title={item.get('title')!r} reason={item.get('guardrail_note')!r}")
            continue
        normalize_title(item)
        key = dedup_key(item)
        if key in seen:
            print(f"policy_guardrail_drop source={item.get('source')!r} title={item.get('title')!r} reason='semantic_duplicate'")
            continue
        seen.add(key)
        if is_personnel(item):
            personnel_alerts.append(item)
            lane = "personnel"
        else:
            general_alerts.append(item)
            lane = "general"
        print(f"policy_guardrail_keep source={item.get('source')!r} title={item.get('title')!r} lane={lane!r} sectors={item.get('sectors')!r}")

    write_general_outputs(general_alerts, now)
    if personnel_alerts:
        KOREA_PERSONNEL_ALERTS_JSON_PATH.write_text(
            json.dumps(personnel_alerts, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    elif KOREA_PERSONNEL_ALERTS_JSON_PATH.exists():
        KOREA_PERSONNEL_ALERTS_JSON_PATH.unlink()

    total_alerts = len(general_alerts) + len(personnel_alerts)
    if total_alerts == 0:
        print(f"policy_guardrails=cleared_all_alerts whitehouse_checked={whitehouse_count}")
        return 0

    print(
        "policy_guardrails=split "
        f"general={len(general_alerts)} personnel={len(personnel_alerts)} "
        f"whitehouse_checked={whitehouse_count}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
