#!/usr/bin/env python3
"""에너지 공급감시 v34: 정제제품 경보 한국어·가독성·시점 안전성 보강.

v33의 정제제품 사건축을 유지하면서 다음만 수정한다.
- 월스트리트저널 연료위기 제목이 LNG 일반 대체문으로 떨어지지 않도록 전용 한국어 제목 사용
- Yahoo/Vitol 같은 영문 표시를 한국어로 정리
- 2026-09-04 EIA 주간값은 9월 16일 다음 발표 이후 자동으로 고정값 노출 차단
- Alaska LNG·Polar LNG·AGDC·Glenfarne 및 545억달러·800억달러 규모 변화 감시
- 사우디 동서 송유관·Yanbu 원유 전용 기사는 LNG 공급경보에서 제외
- TTF 기준일은 Trading Economics 동일값 상품표 행으로 재검증
"""
from __future__ import annotations

import datetime as dt
from dataclasses import replace as _replace_quote_v34
import hashlib
import html
import json
import re
import urllib.parse
from zoneinfo import ZoneInfo

import lng_supply_crisis_alert_v2 as core
import lng_supply_crisis_alert_v33 as v33

v32 = v33.v32
v12 = v33.v12
v8 = v33.v8

_BASE_BUILD = core.build_regular_alert
_BASE_SETUP = core.build_setup_test
_BASE_POLARITY_V34 = core.classify_polarity
_BASE_CATEGORY_LABEL_V34 = core.category_label
_BASE_CONFIRMED_V34 = core.confirmed_news_groups
_BASE_FETCH_MARKET_QUOTES_V34 = core.fetch_market_quotes
_BASE_FORMAT_QUOTE_V34 = core.format_quote
_BASE_SIGNAL_LABEL_V34 = core.signal_label
_BASE_V32_STRICT_TITLE_V34 = v32._strict_title
_BASE_V32_SOURCE_KO_V34 = v32._source_ko

PRICE_INTEGRITY_VERSION_V34 = 3

ALASKA_CATEGORY = "alaska_lng_supply"
ASIA_DEMAND_CATEGORY = "asia_lng_demand_rethink"
ASIA_DEMAND_QUERIES = (
    (ASIA_DEMAND_CATEGORY, '"sour on LNG" Asia when:14d'),
    (ASIA_DEMAND_CATEGORY, '"wean themselves off LNG" Asia when:14d'),
    (ASIA_DEMAND_CATEGORY, '"LNG demand" Asia solar coal nuclear when:14d'),
    (ASIA_DEMAND_CATEGORY, '"$7 billion" LNG Asia Pakistan Bangladesh Thailand Vietnam when:14d'),
    (ASIA_DEMAND_CATEGORY, '"$7.4 billion" LNG Asia when:14d'),
    (ASIA_DEMAND_CATEGORY, '아시아 LNG 탈 LNG 비용 폭탄 현물 조달 태양광 석탄 when:14d'),
)
for item in ASIA_DEMAND_QUERIES:
    if item not in core.NEWS_QUERIES:
        core.NEWS_QUERIES = tuple(core.NEWS_QUERIES) + (item,)

ALASKA_LNG_QUERIES = (
    (ALASKA_CATEGORY, '"Alaska LNG" Glenfarne AGDC when:7d'),
    (ALASKA_CATEGORY, '"Polar LNG" Alaska when:7d'),
    (ALASKA_CATEGORY, '"Alaska LNG" "54.5 billion" OR "80 billion" when:14d'),
    (ALASKA_CATEGORY, 'Alaska LNG "$54.5bn" OR "$80bn" when:14d'),
    (ALASKA_CATEGORY, 'Alaska LNG superpower 80bn when:7d'),
    (ALASKA_CATEGORY, '"Alaska as LNG superpower" when:7d'),
    (ALASKA_CATEGORY, '"Trump vision" Alaska LNG superpower when:7d'),
    (ALASKA_CATEGORY, '"Alaska LNG" sanctions financing when:14d'),
    (ALASKA_CATEGORY, '"Alaska LNG" "3mn tonnes" offtake FID when:14d'),
    (ALASKA_CATEGORY, '"Alaska LNG" tax breaks delay when:14d'),
    (ALASKA_CATEGORY, '"Polar LNG" Novatek sanctions when:14d'),
    (ALASKA_CATEGORY, '알래스카 LNG 글렌파른 AGDC 545억달러 800억달러 제재 자금조달 when:14d'),
)
for item in ALASKA_LNG_QUERIES:
    if item not in core.NEWS_QUERIES:
        core.NEWS_QUERIES = tuple(core.NEWS_QUERIES) + (item,)

core.TRUSTED_SOURCE_ALIASES = tuple(core.TRUSTED_SOURCE_ALIASES) + (
    "alaska gasline development corporation", "agdc", "glenfarne", "polar lng",
    "federal energy regulatory commission", "ferc",
)
core.OFFICIAL_SOURCE_ALIASES = tuple(
    alias for alias in core.OFFICIAL_SOURCE_ALIASES
    if alias not in ("glenfarne", "polar lng")
) + (
    "alaska gasline development corporation", "agdc",
    "federal energy regulatory commission", "ferc",
)

core.WORSENING_TERMS[ASIA_DEMAND_CATEGORY] = (
    "sour on lng", "wean themselves off lng", "wean off lng", "demand destruction",
    "shift away from lng", "move away from lng", "lng demand slows", "lng demand weakens",
    "cancelled", "canceled", "withdrawn", "no progress", "coal", "solar", "hydropower",
    "renewables", "nuclear", "local gas", "piped gas",
    "탈 lng", "lng 이탈", "수요 파괴", "수요 둔화", "태양광", "석탄", "원전", "국산가스",
)
core.EASING_TERMS[ASIA_DEMAND_CATEGORY] = (
    "lng demand growth", "lng demand rises", "lng demand rebounds", "new lng demand",
    "gas-fired expansion", "lng adoption", "수요 증가", "lng 확대", "가스발전 확대",
)

core.WORSENING_TERMS[ALASKA_CATEGORY] = (
    "delay", "delayed", "postpone", "postponed", "hold", "stalled", "stall",
    "cost overrun", "cost increase", "financing gap", "funding gap", "tax incentive failed",
    "failed to pass", "sanction", "sanctions", "permit challenge", "lawsuit", "cancelled", "canceled",
    "confronts", "hurdle", "obstacle", "risk",
    "지연", "연기", "중단", "보류", "비용 증가", "자금조달 난항", "제재", "허가 지연", "취소",
)
core.EASING_TERMS[ALASKA_CATEGORY] = (
    "final investment decision", "fid", "signed", "agreement", "offtake", "gas sales",
    "secured", "committed", "funding", "financing", "final engineering", "feed", "construction",
    "groundbreaking", "supply agreement", "strategic partner", "investment", "export terminal",
    "최종투자결정", "계약", "협약", "구매", "공급", "자금조달", "투자", "착공", "최종 설계",
)
core.SUBTYPE_TERMS = (
    ("asia_lng_demand_rethink", ("sour on lng", "wean themselves off lng", "wean off lng", "탈 lng", "수요 파괴")),
    ("asia_lng_cost_shock", ("7.4 billion", "$7.4 billion", "7 billion", "$7 billion", "비용 폭탄")),
    ("alaska_lng_cost_scale", ("54.5 billion", "80 billion", "54.5bn", "80bn", "545억달러", "800억달러")),
    ("polar_lng_project", ("polar lng",)),
    ("alaska_lng_project", ("alaska lng", "glenfarne", "agdc", "alaska gasline development corporation")),
) + tuple(core.SUBTYPE_TERMS)

ALASKA_MAJOR_SOURCES = (
    "reuters", "bloomberg", "financial times", "wall street journal", "wsj",
    "associated press", "ap news", "cnbc", "s&p global commodity insights", "argus media",
)
ASIA_DEMAND_MAJOR_SOURCES = (
    "bloomberg", "reuters", "financial times", "wall street journal", "wsj",
    "s&p global commodity insights", "argus media", "nikkei asia",
)

v8.SOURCE_KO.update({
    "the white house": "미국 백악관",
    "white house": "미국 백악관",
    "u.s. department of energy": "미국 에너지부",
    "department of energy": "미국 에너지부",
    "state of alaska": "알래스카주 정부",
    "alaska gasline development corporation": "알래스카가스라인개발공사(AGDC)",
    "alaska gasline development corp": "알래스카가스라인개발공사(AGDC)",
    "alaska gasline development": "알래스카가스라인개발공사(AGDC)",
    "agdc": "알래스카가스라인개발공사(AGDC)",
    "glenfarne alaska lng": "Glenfarne Alaska LNG",
    "glenfarne": "Glenfarne",
})

ALASKA_POLICY_MARKERS = (
    ("going_to_alaska", ("going to alaska", "go to alaska", "알래스카로 간다", "load up", "build pipelines")),
    ("strategic_progress", ("significant progress", "전략투자", "strategic investment", "progress in discussions")),
    ("participation_review", ("possible investment", "considering", "participation", "참여 검토", "투자 검토")),
    ("funding_claim", ("secured funds", "unprecedented funds", "funds from korea", "funds from japan")),
)
ALASKA_POLICY_COUNTERPARTIES = (
    ("korea", ("south korea", "korea", "한국")),
    ("japan", ("japan", "일본")),
    ("trump", ("trump", "트럼프", "president")),
    ("us", ("united states", "u.s.", "us investment", "미국")),
)

LNG_RELEVANCE_TERMS = (
    "lng", "liquefied natural gas", "natural gas", "gas tanker", "lng tanker",
    "qatar lng", "qatarenergy", "jkm", "ttf",
)
SAUDI_OIL_ONLY_TERMS = (
    "east-west pipeline", "east west pipeline", "yanbu", "saudi pipeline",
    "crude cargo", "crude cargoes", "oil cargo", "oil cargoes",
    "crude shipment", "crude shipments", "oil shipment", "oil shipments",
)
OIL_ONLY_TERMS = (
    "crude", "crude oil", "oil supply", "oil sales", "oil buyer", "oil buyers",
    "oil cargo", "oil cargoes", "oil shipment", "oil shipments", "oil exports",
    "refinery", "refineries", "refining", "diesel", "gasoline", "jet fuel",
    "brent", "wti", "barrel", "barrels", "aramco",
)
HORMUZ_ROUTE_TERMS = (
    "strait of hormuz", "hormuz", "red sea", "bab el-mandeb", "bab el mandeb", "suez",
)
HORMUZ_GENERIC_STATUS_TERMS = (
    "closed", "closure", "blocked", "blockade", "attack", "attacked", "seized",
    "shipping halted", "traffic halted", "traffic below", "shipping disruption",
    "traffic disruption", "war risk", "insurance withdrawn", "safe passage",
    "reopens", "reopened", "shipping resumes", "traffic resumes", "transit",
    "vessel", "vessels", "shipping traffic",
)



KOREA_OFFICIAL_SOURCE_ALIASES_V34 = (
    "대한민국 대통령실", "대통령실", "office of the president", "presidential office",
    "ministry of trade, industry and energy", "motie", "산업통상자원부", "산업부",
    "korea gas corporation", "kogas", "한국가스공사",
)
US_GOV_OFFICIAL_SOURCE_ALIASES_V34 = (
    "the white house", "white house", "u.s. department of energy", "department of energy",
    "state of alaska", "federal energy regulatory commission", "ferc",
)
ALASKA_PROJECT_OFFICIAL_SOURCE_ALIASES_V34 = (
    "alaska gasline development corporation", "alaska gasline development corp", "agdc",
)
ALASKA_DEVELOPER_SOURCE_ALIASES_V34 = ("glenfarne", "polar lng")

TE_COMMODITY_URLS_V34 = (
    "https://ko.tradingeconomics.com/commodities",
    "https://tradingeconomics.com/commodities",
    "https://de.tradingeconomics.com/commodities",
    "https://tr.tradingeconomics.com/commodities",
    "https://jp.tradingeconomics.com/commodities",
)
TE_MAX_AGE_DAYS_V34 = 5
TE_CROSS_PAGE_TOL_PCT_V34 = 0.35


def _source_matches_any_v34(source: str, aliases: tuple[str, ...]) -> bool:
    normalized = core.normalize_text(source)
    return any(alias in normalized for alias in aliases)


def _alaska_policy_verification_v34(group) -> str:
    items = list(group.get("evidence") or [])
    sources = [str(getattr(item, "source", "") or "") for item in items]
    has_korea = any(_source_matches_any_v34(src, KOREA_OFFICIAL_SOURCE_ALIASES_V34) for src in sources)
    has_usgov = any(_source_matches_any_v34(src, US_GOV_OFFICIAL_SOURCE_ALIASES_V34) for src in sources)
    has_project = any(_source_matches_any_v34(src, ALASKA_PROJECT_OFFICIAL_SOURCE_ALIASES_V34) for src in sources)
    has_developer = any(_source_matches_any_v34(src, ALASKA_DEVELOPER_SOURCE_ALIASES_V34) for src in sources)

    if has_korea and (has_usgov or has_project):
        return "한·미/프로젝트 양측 공식 원문"
    if has_korea:
        return "한국 측 공식 원문"
    if has_usgov:
        return "미국 정부 공식 원문 · 한국 측 참여 미확인"
    if has_project:
        return "알래스카 프로젝트 측 공식 원문 · 한국 측 참여 미확인"
    if has_developer:
        return "사업주 원문 · 한국 측 참여 미확인"

    previous = str(group.get("verification") or "")
    if previous == "공식 원문":
        return "출처 단계 재분류 · 한국 측 참여 미확인"
    return previous or "신뢰매체 보도 단계 · 한국 측 참여 미확인"


def _alaska_project_verification_v34(items: list[core.NewsItem]) -> str:
    sources = [str(getattr(item, "source", "") or "") for item in items]
    if any(_source_matches_any_v34(src, US_GOV_OFFICIAL_SOURCE_ALIASES_V34) for src in sources):
        return "미국 정부 공식 원문"
    if any(_source_matches_any_v34(src, ALASKA_PROJECT_OFFICIAL_SOURCE_ALIASES_V34) for src in sources):
        return "알래스카 프로젝트 측 공식 원문"
    if any(_source_matches_any_v34(src, ALASKA_DEVELOPER_SOURCE_ALIASES_V34) for src in sources):
        return "사업주 원문"
    return "주요 신뢰매체 보도 단계"


def _visible_text_v34(raw_html: str) -> str:
    text = re.sub(r"(?is)<script\b.*?</script>|<style\b.*?</style>", " ", raw_html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _num_v34(value: str) -> float:
    return float(str(value).replace(",", "").strip())


def _parse_te_commodity_row_v34(text: str, key: str) -> dict[str, object]:
    if key == "ttf":
        labels = (
            r"EU\s*가스", r"유럽(?:연합)?\s*가스", r"EU\s*Gas",
            r"EU\s*Natural\s*Gas", r"European\s*Union\s*Gas",
            r"EU-Gas", r"AB\s*Doğal\s*Gaz", r"EUガス",
        )
    elif key == "jkm":
        labels = (
            r"LNG\s*JKM", r"Liquefied\s*Natural\s*Gas\s*Japan\s*Korea",
        )
    elif key == "brent":
        labels = (r"브렌트", r"Brent", r"ブレント")
    else:
        raise ValueError(f"unsupported TE key: {key}")

    label_expr = "(?:" + "|".join(labels) + ")"
    unit_expr = r"(?:\s+(?:EUR/MWh|USD/MMBtu|USD/MMBTU|USD/Bbl|USD/BBL))?"
    pattern = (
        label_expr + unit_expr
        + r"\s+([0-9.,]+)\s+([+-]?[0-9.,]+)\s+([+-]?[0-9.,]+)%"
        + r"(?:\s+[+-]?[0-9.,]+%)?\s+(20\d{2}-\d{2}-\d{2})"
    )
    matches = list(re.finditer(pattern, text, flags=re.I))
    if not matches:
        needles = {
            "ttf": ("EU Gas", "유럽연합 가스", "EU-Gas", "AB Doğal Gaz", "EUガス"),
            "jkm": ("LNG JKM",),
            "brent": ("Brent", "브렌트", "ブレント"),
        }[key]
        preview = ""
        lowered = text.lower()
        for needle in needles:
            idx = lowered.find(needle.lower())
            if idx >= 0:
                preview = text[max(0, idx - 120): idx + 420]
                break
        raise RuntimeError(f"Trading Economics commodities row not found: {key}; preview={preview[:520]!r}")

    rows: list[dict[str, object]] = []
    for match in matches:
        actual = _num_v34(match.group(1))
        abs_move = abs(_num_v34(match.group(2)))
        pct = _num_v34(match.group(3))
        source_date = dt.date.fromisoformat(match.group(4))
        if actual <= 0 or pct <= -99.0:
            continue
        previous = actual / (1.0 + pct / 100.0)
        implied_abs = abs(actual - previous)
        tolerance = max(0.03, abs_move * 0.08)
        if abs(implied_abs - abs_move) > tolerance:
            continue
        rows.append({
            "actual": actual,
            "previous": previous,
            "change_pct": pct,
            "source_date": source_date,
            "abs_move": abs_move,
        })
    if not rows:
        raise RuntimeError(f"Trading Economics row failed arithmetic validation: {key}")
    rows.sort(key=lambda row: row["source_date"], reverse=True)
    return rows[0]



TE_TTF_KO_DETAIL_V34 = "https://ko.tradingeconomics.com/commodity/eu-natural-gas"
TE_JKM_KO_DETAIL_V34 = "https://ko.tradingeconomics.com/commodity/liquefied-natural-gas-japan-korea"


def _parse_te_korean_detail_v34(
    raw_html: str, key: str, *, now: dt.datetime | None = None
) -> dict[str, object]:
    # Inject an observation clock for historical fixtures; live callers use UTC now.
    today_kst = (core.now_utc() if now is None else now).astimezone(core.KST).date()
    text = _visible_text_v34(raw_html)
    if key == "ttf":
        stats = re.search(
            r"실제\s+이전\s+최고\s+최저\s+날짜\s+단위\s+업데이트\s*주기\s+([0-9.,]+)\s+([0-9.,]+)",
            text,
            flags=re.I,
        )
        if not stats:
            raise RuntimeError("TE Korean TTF actual/previous not found")
        actual = _num_v34(stats.group(1))
        previous = _num_v34(stats.group(2))
        date_patterns = (
            r"(20\d{2})년\s*(\d{1,2})월\s*(\d{1,2})일\s+EU\s*가스",
            r"(20\d{2})년\s*(\d{1,2})월\s*(\d{1,2})일\s+유럽(?:연합)?\s*가스",
        )
        row_patterns = (
            r"(?:유럽연합 가스|유럽의 천연가스|EU 가스)\s+([0-9.,]+)\s+([+-]?[0-9.,]+)\s+([+-]?[0-9.,]+)%",
        )
    elif key == "jkm":
        stats = re.search(
            r"실제\s+이전\s+최고\s+최저\s+날짜\s+단위\s+업데이트\s*주기\s+([0-9.,]+)\s+([0-9.,]+)",
            text,
            flags=re.I,
        )
        if not stats:
            raise RuntimeError("TE Korean JKM actual/previous not found")
        actual = _num_v34(stats.group(1))
        previous = _num_v34(stats.group(2))
        date_patterns = (
            r"(20\d{2})년\s*(\d{1,2})월\s*(\d{1,2})일\s+LNG\s*JKM",
            r"(20\d{2})년\s*(\d{1,2})월\s*(\d{1,2})일.{0,80}LNG\s*JKM",
        )
        row_patterns = (
            r"LNG\s+JKM\s+([0-9.,]+)\s+([+-]?[0-9.,]+)\s+([+-]?[0-9.,]+)%",
        )
    else:
        raise ValueError(key)

    if previous <= 0:
        raise RuntimeError(f"TE Korean {key} previous invalid")
    calculated_pct = (actual / previous - 1.0) * 100.0

    coherent = False
    for row_pattern in row_patterns:
        for match in re.finditer(row_pattern, text, flags=re.I):
            row_price = _num_v34(match.group(1))
            row_pct = _num_v34(match.group(3))
            if (
                abs(row_price / actual - 1.0) * 100.0 <= 0.25
                and abs(row_pct - calculated_pct) <= 0.30
            ):
                coherent = True
                break
        if coherent:
            break
    if not coherent:
        raise RuntimeError(
            f"TE Korean {key} page internal values disagree actual={actual} previous={previous} pct={calculated_pct:.2f}"
        )

    source_date = None
    for pattern in date_patterns:
        match = re.search(pattern, text, flags=re.I)
        if match:
            source_date = dt.date(*(int(match.group(i)) for i in (1, 2, 3)))
            break
    if source_date is None:
        iso_dates = [
            dt.date.fromisoformat(value)
            for value in re.findall(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
        ]
        candidates = [value for value in iso_dates if value <= today_kst]
        if candidates:
            source_date = max(candidates)
    if source_date is None:
        raise RuntimeError(f"TE Korean {key} source date not found")

    age_days = (today_kst - source_date).days
    if age_days < 0 or age_days > TE_MAX_AGE_DAYS_V34:
        raise RuntimeError(f"TE Korean {key} stale source date={source_date} age={age_days}d")

    return {
        "actual": actual,
        "previous": previous,
        "change_pct": calculated_pct,
        "source_date": source_date,
    }


def _fetch_te_korean_detail_quote_v34(key: str) -> core.Quote:
    url = TE_TTF_KO_DETAIL_V34 if key == "ttf" else TE_JKM_KO_DETAIL_V34
    cache_bust = int(core.now_utc().timestamp())
    raw = core.fetch_bytes(f"{url}?v={cache_bust}").decode("utf-8", errors="replace")
    parsed = _parse_te_korean_detail_v34(raw, key)
    observed = core.now_utc()
    if key == "ttf":
        label = "Trading Economics 한국 EU Gas(TTF 추종 공개값)"
        unit = "유로/MWh"
        symbol = "TE-KO:EU-GAS"
        suffix = ""
    else:
        label = "Trading Economics 한국 LNG JKM 추종 공개값"
        unit = "달러/MMBtu"
        symbol = "TE-KO:LNG-JKM"
        suffix = "; Platts 공식 평가값 아님"
    return core.Quote(
        key=key,
        symbol=symbol,
        label=label,
        unit=unit,
        price=float(parsed["actual"]),
        previous_close=float(parsed["previous"]),
        change_pct=float(parsed["change_pct"]),
        timestamp_epoch=observed.timestamp(),
        timestamp_utc=observed.isoformat(timespec="seconds"),
        age_minutes=0,
        source_note=(
            "Trading Economics 한국 상세페이지 actual/previous/내부 시세표 검증; "
            f"기준일={parsed['source_date'].isoformat()}{suffix}"
        ),
    )



def _fetch_verified_ttf_quote_v34() -> core.Quote:
    """Fail closed on conflicting quotes; allow a fresh two-locale consensus."""
    try:
        return _fetch_te_korean_detail_quote_v34("ttf")
    except RuntimeError as primary_error:
        try:
            alternative = _fetch_te_commodity_quote_v34("ttf")
        except Exception as backup_error:
            raise RuntimeError(
                "TTF 한국 상세페이지 내부 불일치와 다국어 상품표 교차검증 모두 실패: "
                f"primary={type(primary_error).__name__}:{str(primary_error)[:140]}; "
                f"backup={type(backup_error).__name__}:{str(backup_error)[:150]}"
            ) from backup_error
        note = str(alternative.source_note)
        checked = re.search(r"(?:^|;) locale_checks=(\d+)", note)
        if not checked or int(checked.group(1)) < 2:
            raise RuntimeError("TTF 대체 경로 유효한 다국어 교차확인 2개 미만")
        if "기준일=" not in note:
            raise RuntimeError("TTF 대체 경로 원천자료 관측일 누락")
        return _replace_quote_v34(
            alternative,
            label="Trading Economics 다국어 EU Gas(TTF 추종 공개값)",
            source_note=(
                note + "; Korean detail inconsistent; consensus same provider, "
                "not independent ICE settlement"
            ),
        )


def _fetch_yahoo_brent_daily_close_v34() -> core.Quote:
    symbol = str(core.PRICE_SPECS["brent"]["symbol"])
    encoded = urllib.parse.quote(symbol, safe="")
    params = urllib.parse.urlencode({"interval": "1d", "range": "10d", "includePrePost": "false"})
    session_sets: list[dict[dt.date, float]] = []
    for base in core.YAHOO_BASES:
        payload = json.loads(core.fetch_bytes(f"{base}/{encoded}?{params}").decode("utf-8"))
        session_sets.append(_parse_yahoo_daily_sessions_v34(payload))

    common_dates = sorted(set(session_sets[0]).intersection(session_sets[1]))
    if len(common_dates) < 2:
        raise RuntimeError("Yahoo Brent common daily sessions < 2")
    source_date = common_dates[-1]
    previous_date = common_dates[-2]
    current_values = [sessions[source_date] for sessions in session_sets]
    previous_values = [sessions[previous_date] for sessions in session_sets]
    current_gap = abs(current_values[0] / current_values[1] - 1.0) * 100.0
    previous_gap = abs(previous_values[0] / previous_values[1] - 1.0) * 100.0
    if current_gap > 0.20 or previous_gap > 0.20:
        raise RuntimeError(
            f"Yahoo Brent daily endpoint mismatch current={current_gap:.2f}% previous={previous_gap:.2f}%"
        )

    today_kst = core.now_utc().astimezone(core.KST).date()
    age_days = (today_kst - source_date).days
    if age_days < 0 or age_days > 5:
        raise RuntimeError(f"Yahoo Brent daily stale source_date={source_date} age={age_days}d")

    price = sum(current_values) / len(current_values)
    previous = sum(previous_values) / len(previous_values)
    observed = core.now_utc()
    return core.Quote(
        key="brent",
        symbol=symbol,
        label="Yahoo Brent 일봉 종가",
        unit="달러/배럴",
        price=price,
        previous_close=previous,
        change_pct=(price / previous - 1.0) * 100.0,
        timestamp_epoch=observed.timestamp(),
        timestamp_utc=observed.isoformat(timespec="seconds"),
        age_minutes=0,
        source_note=(
            "Yahoo Finance query1/query2 10일 일봉의 최신 공통 확정 종가; "
            f"기준일={source_date.isoformat()}; 직전거래일={previous_date.isoformat()}; "
            "상단 실시간값/chartPreviousClose 미사용"
        ),
    )


def _fetch_te_commodity_quote_v34(key: str) -> core.Quote:
    parsed_rows: list[dict[str, object]] = []
    errors: list[str] = []
    for url in TE_COMMODITY_URLS_V34:
        cache_bust = int(core.now_utc().timestamp())
        try:
            raw = core.fetch_bytes(f"{url}?v={cache_bust}", timeout=6, attempts=1).decode("utf-8", errors="replace")
            parsed_rows.append(_parse_te_commodity_row_v34(_visible_text_v34(raw), key))
        except Exception as exc:
            errors.append(f"{url}:{type(exc).__name__}:{str(exc)[:700]}")

    if not parsed_rows:
        raise RuntimeError(f"Trading Economics commodities validation failed for {key}: {';'.join(errors)}")

    latest_date = max(row["source_date"] for row in parsed_rows)
    dated_rows = [row for row in parsed_rows if row["source_date"] == latest_date]

    clusters: list[list[dict[str, object]]] = []
    for row in dated_rows:
        actual = float(row["actual"])
        placed = False
        for cluster in clusters:
            center = sum(float(x["actual"]) for x in cluster) / len(cluster)
            gap = abs(actual / center - 1.0) * 100.0 if center else 999.0
            if gap <= TE_CROSS_PAGE_TOL_PCT_V34:
                cluster.append(row)
                placed = True
                break
        if not placed:
            clusters.append([row])
    clusters.sort(key=lambda c: (len(c), -max(float(x["actual"]) for x in c)), reverse=True)
    current_rows = clusters[0] if clusters else []
    if len(current_rows) < 2:
        raise RuntimeError(
            f"Trading Economics locale consensus missing for {key}: "
            + ",".join(f"{row['actual']}@{row['source_date']}" for row in dated_rows)
        )
    actuals = sorted(float(row["actual"]) for row in current_rows)
    previous_values = sorted(float(row["previous"]) for row in current_rows)

    today_kst = core.now_utc().astimezone(core.KST).date()
    age_days = (today_kst - latest_date).days
    if age_days < 0 or age_days > TE_MAX_AGE_DAYS_V34:
        raise RuntimeError(f"Trading Economics stale row for {key}: {latest_date} age={age_days}d")

    price = actuals[len(actuals) // 2] if len(actuals) % 2 else (actuals[len(actuals)//2 - 1] + actuals[len(actuals)//2]) / 2.0
    previous = previous_values[len(previous_values) // 2] if len(previous_values) % 2 else (previous_values[len(previous_values)//2 - 1] + previous_values[len(previous_values)//2]) / 2.0
    pct = (price / previous - 1.0) * 100.0
    observed = core.now_utc()
    if key == "ttf":
        label = "Trading Economics 한국 EU Gas(TTF 추종 공개값)"
        unit = "유로/MWh"
        symbol = "TE:EU-GAS"
        suffix = ""
    elif key == "jkm":
        label = "Trading Economics 한국 LNG JKM 추종 공개값"
        unit = "달러/MMBtu"
        symbol = "TE:LNG-JKM"
        suffix = "; Platts 공식 평가값 아님"
    else:
        label = "Trading Economics Brent 추종 공개값"
        unit = "달러/배럴"
        symbol = "TE:BRENT"
        suffix = ""

    return core.Quote(
        key=key,
        symbol=symbol,
        label=label,
        unit=unit,
        price=price,
        previous_close=previous,
        change_pct=pct,
        timestamp_epoch=observed.timestamp(),
        timestamp_utc=observed.isoformat(timespec="seconds"),
        age_minutes=0,
        source_note=(
            "Trading Economics commodities table price/daily/%chg/date aligned; "
            f"기준일={latest_date.isoformat()}; locale_checks={len(current_rows)}{suffix}"
        ),
    )



def _parse_yahoo_daily_sessions_v34(payload: dict[str, object]) -> dict[dt.date, float]:
    results = payload.get("chart", {}).get("result") if isinstance(payload.get("chart"), dict) else None
    if not results:
        raise RuntimeError("Yahoo daily chart result missing")
    result = results[0]
    meta = result.get("meta") or {}
    tz_name = str(meta.get("exchangeTimezoneName") or "UTC")
    try:
        exchange_tz = ZoneInfo(tz_name)
    except Exception:
        exchange_tz = core.UTC
    timestamps = list(result.get("timestamp") or [])
    indicators = result.get("indicators") or {}
    quote_blocks = indicators.get("quote") or []
    closes = list((quote_blocks[0] if quote_blocks else {}).get("close") or [])
    sessions: dict[dt.date, float] = {}
    for raw_ts, raw_close in zip(timestamps, closes):
        ts = core.finite_number(raw_ts)
        close = core.finite_number(raw_close)
        if ts is None or close is None or close <= 0:
            continue
        session_date = dt.datetime.fromtimestamp(ts, core.UTC).astimezone(exchange_tz).date()
        sessions[session_date] = close
    if not sessions:
        raise RuntimeError("Yahoo daily sessions empty")
    return sessions


def _crosscheck_te_brent_with_yahoo_v34(te_quote: core.Quote) -> core.Quote:
    date_match = re.search(r"기준일=(\d{4}-\d{2}-\d{2})", te_quote.source_note)
    if not date_match:
        raise RuntimeError("TE Brent source date missing")
    source_date = dt.date.fromisoformat(date_match.group(1))

    symbol = str(core.PRICE_SPECS["brent"]["symbol"])
    encoded = urllib.parse.quote(symbol, safe="")
    params = urllib.parse.urlencode({"interval": "1d", "range": "10d", "includePrePost": "false"})
    session_sets: list[dict[dt.date, float]] = []
    for base in core.YAHOO_BASES:
        payload = json.loads(core.fetch_bytes(f"{base}/{encoded}?{params}").decode("utf-8"))
        session_sets.append(_parse_yahoo_daily_sessions_v34(payload))

    checks: list[tuple[float, float, dt.date]] = []
    for sessions in session_sets:
        if source_date not in sessions:
            raise RuntimeError(f"Yahoo Brent missing TE source date {source_date}")
        prior_dates = sorted(d for d in sessions if d < source_date)
        if not prior_dates:
            raise RuntimeError(f"Yahoo Brent missing prior session before {source_date}")
        previous_date = prior_dates[-1]
        checks.append((sessions[source_date], sessions[previous_date], previous_date))

    first, second = checks
    if first[2] != second[2]:
        raise RuntimeError(f"Yahoo Brent prior-date mismatch: {first[2]} vs {second[2]}")
    yahoo_current_gap = abs(first[0] / second[0] - 1.0) * 100.0
    yahoo_previous_gap = abs(first[1] / second[1] - 1.0) * 100.0
    te_current_gap = abs(float(te_quote.price) / ((first[0] + second[0]) / 2.0) - 1.0) * 100.0
    te_previous_gap = abs(float(te_quote.previous_close) / ((first[1] + second[1]) / 2.0) - 1.0) * 100.0
    if yahoo_current_gap > 0.20 or yahoo_previous_gap > 0.20:
        raise RuntimeError(
            f"Yahoo Brent endpoint daily mismatch current={yahoo_current_gap:.2f}% previous={yahoo_previous_gap:.2f}%"
        )
    if te_current_gap > 0.75 or te_previous_gap > 0.75:
        raise RuntimeError(
            f"TE/Yahoo Brent daily mismatch current={te_current_gap:.2f}% previous={te_previous_gap:.2f}%"
        )

    previous_date = first[2]
    return core.Quote(
        key="brent",
        symbol="TE:BRENT",
        label="Trading Economics Brent 추종 공개값",
        unit="달러/배럴",
        price=float(te_quote.price),
        previous_close=float(te_quote.previous_close),
        change_pct=float(te_quote.change_pct),
        timestamp_epoch=float(te_quote.timestamp_epoch),
        timestamp_utc=str(te_quote.timestamp_utc),
        age_minutes=int(te_quote.age_minutes),
        source_note=(
            te_quote.source_note
            + f"; Yahoo 일봉 동일 기준일 교차검증; 직전거래일={previous_date.isoformat()}"
        ),
    )


def _parse_yahoo_brent_payload_v34(payload: dict[str, object]) -> dict[str, object]:
    results = payload.get("chart", {}).get("result") if isinstance(payload.get("chart"), dict) else None
    if not results:
        raise RuntimeError("Yahoo Brent chart result missing")
    result = results[0]
    meta = result.get("meta") or {}
    price = core.finite_number(meta.get("regularMarketPrice"))
    market_ts = core.finite_number(meta.get("regularMarketTime"))
    timestamps = list(result.get("timestamp") or [])
    indicators = result.get("indicators") or {}
    quote_blocks = indicators.get("quote") or []
    closes = list((quote_blocks[0] if quote_blocks else {}).get("close") or [])
    if price is None or market_ts is None or not timestamps or not closes:
        raise RuntimeError("Yahoo Brent daily series incomplete")

    tz_name = str(meta.get("exchangeTimezoneName") or "UTC")
    try:
        exchange_tz = ZoneInfo(tz_name)
    except Exception:
        exchange_tz = core.UTC
    current_date = dt.datetime.fromtimestamp(market_ts, core.UTC).astimezone(exchange_tz).date()

    sessions: dict[dt.date, float] = {}
    for raw_ts, raw_close in zip(timestamps, closes):
        ts = core.finite_number(raw_ts)
        close = core.finite_number(raw_close)
        if ts is None or close is None or close <= 0:
            continue
        session_date = dt.datetime.fromtimestamp(ts, core.UTC).astimezone(exchange_tz).date()
        sessions[session_date] = close

    prior_dates = sorted(date for date in sessions if date < current_date)
    if not prior_dates:
        raise RuntimeError(f"Yahoo Brent prior trading session missing before {current_date}")
    previous_date = prior_dates[-1]
    previous = sessions[previous_date]
    return {
        "price": price,
        "previous": previous,
        "market_ts": market_ts,
        "previous_date": previous_date,
        "current_date": current_date,
    }


def _fetch_yahoo_brent_quote_v34() -> core.Quote:
    symbol = str(core.PRICE_SPECS["brent"]["symbol"])
    encoded = urllib.parse.quote(symbol, safe="")
    params = urllib.parse.urlencode({"interval": "1d", "range": "10d", "includePrePost": "false"})
    parsed: list[dict[str, object]] = []
    for base in core.YAHOO_BASES:
        payload = json.loads(core.fetch_bytes(f"{base}/{encoded}?{params}").decode("utf-8"))
        parsed.append(_parse_yahoo_brent_payload_v34(payload))

    first, second = parsed
    price_gap = abs(float(first["price"]) / float(second["price"]) - 1.0) * 100.0
    previous_gap = abs(float(first["previous"]) / float(second["previous"]) - 1.0) * 100.0
    time_gap = abs(float(first["market_ts"]) - float(second["market_ts"]))
    if (
        price_gap > 0.05
        or previous_gap > 0.05
        or time_gap > 300
        or first["previous_date"] != second["previous_date"]
    ):
        raise RuntimeError(
            "Yahoo Brent endpoint mismatch "
            f"price={price_gap:.3f}% previous={previous_gap:.3f}% time={time_gap:.0f}s"
        )

    observed = dt.datetime.fromtimestamp(float(first["market_ts"]), core.UTC)
    age = core.now_utc() - observed
    max_age = core.quote_max_age() if hasattr(core, "quote_max_age") else dt.timedelta(hours=4)
    if age < dt.timedelta(0) or age > max_age:
        raise RuntimeError(f"Yahoo Brent stale quote age={int(age.total_seconds() // 60)}m")

    price = float(first["price"])
    previous = float(first["previous"])
    previous_date = first["previous_date"]
    return core.Quote(
        key="brent",
        symbol=symbol,
        label="Yahoo Brent 선물",
        unit="달러/배럴",
        price=price,
        previous_close=previous,
        change_pct=(price / previous - 1.0) * 100.0,
        timestamp_epoch=float(first["market_ts"]),
        timestamp_utc=observed.isoformat(timespec="seconds"),
        age_minutes=max(0, int(age.total_seconds() // 60)),
        source_note=(
            "Yahoo Finance 10일 일봉 직접 시계열·query1/query2 대조; "
            f"직전거래일={previous_date.isoformat()}"
        ),
    )


def fetch_market_quotes_v34():
    quotes, errors = _BASE_FETCH_MARKET_QUOTES_V34()
    for key in ("ttf", "jkm"):
        errors = [error for error in errors if not str(error).lower().startswith(f"{key}:")]
        try:
            quotes[key] = _fetch_te_korean_detail_quote_v34(key)
        except Exception as exc:
            quotes.pop(key, None)
            errors.append(f"{key}: v34 canonical-detail validation failed: {type(exc).__name__}: {exc}")
    errors = [error for error in errors if not str(error).lower().startswith("brent:")]
    try:
        quotes["brent"] = _fetch_yahoo_brent_daily_close_v34()
    except Exception as exc:
        quotes.pop("brent", None)
        errors.append(f"brent: v34 Yahoo daily-close validation failed: {type(exc).__name__}: {exc}")
    return quotes, errors


def format_quote_v34(quote: core.Quote) -> str:
    observed_kst = dt.datetime.fromtimestamp(quote.timestamp_epoch, core.UTC).astimezone(core.KST)
    if quote.key in ("ttf", "jkm"):
        match = re.search(r"기준일=(\d{4}-\d{2}-\d{2})", quote.source_note)
        if not match:
            raise RuntimeError(f"{quote.key}: aligned source date missing")
        suffix = "; Platts 공식 평가값 아님" if quote.key == "jkm" else ""
        return (
            f"{quote.label} {quote.price:,.2f}{quote.unit} "
            f"(이전값 {quote.previous_close:,.2f} 대비 {quote.change_pct:+.2f}%, "
            f"기준일 {match.group(1)}, 조회 {observed_kst:%Y-%m-%d %H:%M KST}{suffix})"
        )
    if quote.key == "brent":
        prior_match = re.search(r"직전거래일=(\d{4}-\d{2}-\d{2})", quote.source_note)
        date_match = re.search(r"기준일=(\d{4}-\d{2}-\d{2})", quote.source_note)
        if not prior_match or not date_match:
            raise RuntimeError("Brent aligned source/prior date missing")
        return (
            f"{quote.label} {quote.price:,.2f}{quote.unit} "
            f"(직전 거래일 {prior_match.group(1)} 종가 {quote.previous_close:,.2f} 대비 "
            f"{quote.change_pct:+.2f}%, 기준일 {date_match.group(1)}, "
            f"조회 {observed_kst:%Y-%m-%d %H:%M KST})"
        )
    return _BASE_FORMAT_QUOTE_V34(quote)


def signal_label_v34(signal: str, cleared: bool = False) -> str:
    label = _BASE_SIGNAL_LABEL_V34(signal, cleared)
    return label.replace("Brent 이전 종가", "Brent 직전 거래일 종가").replace(
        "Yahoo 이전 종가", "직전 거래일 종가"
    )


def _self_validate_price_alignment_v34() -> None:
    te_fixture = (
        "EU 가스 EUR/MWh 70.46 -4.48 -5.98% 2026-09-25 "
        "LNG JKM USD/MMBTU 25.82 0.57 -2.14% 12.51% 2026-09-25 "
        "브렌트 USD/Bbl 104.620 1.980 -1.86% 20.34% 2026-09-25"
    )
    ttf = _parse_te_commodity_row_v34(te_fixture, "ttf")
    jkm = _parse_te_commodity_row_v34(te_fixture, "jkm")
    brent = _parse_te_commodity_row_v34(te_fixture, "brent")
    assert str(ttf["source_date"]) == "2026-09-25"
    assert abs(float(ttf["previous"]) - 74.94) < 0.06
    assert str(jkm["source_date"]) == "2026-09-25"
    assert abs(float(jkm["previous"]) - 26.38) < 0.06
    assert str(brent["source_date"]) == "2026-09-25"
    assert abs(float(brent["previous"]) - 106.60) < 0.10

    yahoo_fixture = {
        "chart": {
            "result": [{
                "meta": {
                    "regularMarketPrice": 97.84,
                    "regularMarketTime": 1790366400,
                    "exchangeTimezoneName": "Europe/London",
                },
                "timestamp": [1790074800, 1790161200, 1790247600, 1790334000],
                "indicators": {"quote": [{"close": [100.34, 99.70, 98.60, 97.84]}]},
            }]
        }
    }
    parsed = _parse_yahoo_brent_payload_v34(yahoo_fixture)
    assert float(parsed["previous"]) != 100.34
    assert float(parsed["previous"]) > 0



def _self_validate_canonical_price_parsers_v34() -> None:
    fixture_now = dt.datetime(2026, 9, 25, 12, tzinfo=dt.timezone.utc)
    ttf_html = """
    실제 이전 최고 최저 날짜 단위 업데이트 주기 71.89 74.94 345 3.37
    유럽연합 가스 71.89 -3.05 -4.07%
    2026년 9월 25일 EU 가스는
    """
    ttf = _parse_te_korean_detail_v34(ttf_html, "ttf", now=fixture_now)
    assert str(ttf["source_date"]) == "2026-09-25"
    assert abs(float(ttf["actual"]) - 71.89) < 0.001
    assert abs(float(ttf["change_pct"]) + 4.07) < 0.05

    jkm_html = """
    실제 이전 최고 최저 날짜 단위 업데이트 주기 25.82 26.385 69.96 2.00
    LNG JKM 25.82 -0.57 -2.14%
    2026년 9월 25일 LNG JKM
    """
    jkm = _parse_te_korean_detail_v34(jkm_html, "jkm", now=fixture_now)
    assert str(jkm["source_date"]) == "2026-09-25"
    assert abs(float(jkm["actual"]) - 25.82) < 0.001
    assert abs(float(jkm["change_pct"]) + 2.14) < 0.05


def _self_validate_policy_provenance_v34() -> None:
    agdc_item = core.NewsItem(
        category="alaska_lng",
        polarity="easing",
        subtype="alaska_policy_signal",
        title="South Korea and Alaska LNG discussions progress",
        source="Alaska Gasline Development Corporation",
        link="https://example.com/agdc",
        published_utc="2026-09-26T00:00:00+00:00",
        published_epoch=1.0,
        official=True,
        event_id="fixture-agdc-policy",
    )
    group = {
        "category": "alaska_lng",
        "polarity": "easing",
        "subtype": "alaska_policy_signal",
        "event_id": "fixture",
        "latest_epoch": 1.0,
        "evidence": [agdc_item],
        "verification": "공식 원문",
    }
    label = _alaska_policy_verification_v34(group)
    assert label == "알래스카 프로젝트 측 공식 원문 · 한국 측 참여 미확인"
    assert label != "공식 원문"


def _canonical_alaska_policy_event_id_v34(group) -> str | None:
    if str(group.get("category") or "") != "alaska_lng":
        return None
    if str(group.get("subtype") or "") != "alaska_policy_signal":
        return None
    text = _group_evidence_text(group)
    markers = [name for name, terms in ALASKA_POLICY_MARKERS if any(term in text for term in terms)]
    counterparties = [name for name, terms in ALASKA_POLICY_COUNTERPARTIES if any(term in text for term in terms)]
    if not markers:
        tokens = [token for token in text.split() if len(token) >= 4][:8]
        markers = ["fallback:" + "_".join(tokens)]
    basis = "alaska_lng|policy|" + ",".join(sorted(markers)) + "|" + ",".join(sorted(counterparties))
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:20]


def _hormuz_lng_claim_v34(item: core.NewsItem) -> tuple[str, str, str] | None:
    """Strict LNG-shipping material-event key: (direction, route, event type).

    RSS query inclusion or two different ship stories is not evidence of one
    confirmed LNG disruption. Absence of a matching physical LNG fact => no alert.
    """
    if str(getattr(item, "category", "") or "") != "hormuz_shipping":
        return None
    text = core.normalize_text(str(getattr(item, "title", "") or ""))
    direct_lng = any(term in text for term in (
        "lng", "liquefied natural gas", "lng carrier", "lng tanker",
        "qatarenergy", "액화천연가스", "lng 운반선", "lng 선박",
    ))
    if not direct_lng:
        return None

    route = (
        "hormuz" if any(term in text for term in ("hormuz", "호르무즈"))
        else "red_sea" if any(term in text for term in ("red sea", "suez", "bab el-mandeb", "홍해", "수에즈"))
        else "gulf" if any(term in text for term in ("qatar", "fujairah", "sohar", "카타르"))
        else None
    )
    if route is None:
        return None

    # Arriving, passing, sailing or making a rare voyage is not proof of
    # worsening transit conditions even when an article mentions security risks.
    if any(term in text for term in (
        "rare red sea journey", "journey to get gas", "rare passage",
        "sails to europe", "sailing to europe", "makes rare",
    )) and not any(term in text for term in ("forced to reroute", "shipment halted", "cargo cancelled")):
        return None

    attacked = any(term in text for term in (
        "lng tanker attacked", "lng carrier attacked", "lng vessel attacked",
        "lng tanker struck", "lng carrier struck", "lng vessel struck",
        "attack on lng tanker", "attack on lng carrier",
        "lng tanker hit", "lng carrier hit",
        "lng 운반선 피격", "lng 선박 피격", "lng 운반선 공격",
    ))
    interrupted = any(term in text for term in (
        "lng shipping disruption", "lng shipping halted", "lng shipments halted",
        "lng tanker traffic remains disrupted", "lng tanker traffic disrupted",
        "lng vessels blocked", "lng carrier blocked", "lng shipping blocked",
        "lng vessel turns back", "lng tanker turns back",
        "lng shipments suspended", "lng cargoes cancelled", "lng cargoes canceled",
        "lng vessel reroutes", "lng tanker reroutes", "lng carriers diverted",
        "lng tanker diverted", "qatar lng vessels outside",
        "lng 운송 차질", "lng 선박 운항 중단", "lng 수송 중단",
        "lng 운반선 우회", "lng 선박 통항 차질",
    ))
    restored = any(term in text for term in (
        "lng shipping resumes", "lng tanker traffic resumes",
        "lng tanker passage resumes", "lng carriers resume",
        "lng shipping restored", "lng 운항 재개", "lng 통항 재개",
    ))

    if attacked:
        return ("worsening", route, "lng_tanker_attack")
    if interrupted:
        return ("worsening", route, "lng_transport_disrupted")
    if restored:
        return ("easing", route, "lng_transport_resumed")
    return None


def _shipping_evidence_ko_v34(item: core.NewsItem) -> str:
    """Conservative, fact-preserving headline labels; no fabricated universal claim."""
    signal = _hormuz_lng_claim_v34(item)
    if signal is None:
        raise RuntimeError("LNG 운송 사건: 기사 제목에서 실제 LNG 사건을 특정하지 못함")
    direction, route, event = signal
    place = {
        "hormuz": "호르무즈",
        "red_sea": "홍해",
        "gulf": "카타르 인근 해역",
    }[route]
    subject = "카타르 LNG 선박" if "qatar" in core.normalize_text(item.title) or "카타르" in item.title else "LNG 운반선"
    if event == "lng_tanker_attack":
        return f"{place} 인근 {subject} 피격 보도"
    if event == "lng_transport_disrupted":
        return f"{place} {subject} 운송·통항 차질 보도"
    if event == "lng_transport_resumed":
        return f"{place} {subject} 운송·통항 재개 보도"
    raise RuntimeError(f"검증되지 않은 LNG 운송 사건 종류: {event}")


def _is_lng_relevant_item_v34(item: core.NewsItem) -> bool:
    if str(getattr(item, "category", "") or "") != "hormuz_shipping":
        return True
    signal = _hormuz_lng_claim_v34(item)
    return signal is not None and str(getattr(item, "polarity", "")) == signal[0]


def _group_evidence_text(group) -> str:
    parts: list[str] = []
    for item in list(group.get("evidence") or []):
        parts.append(str(getattr(item, "title", "") or ""))
    return core.normalize_text(" ".join(parts))


def _is_saudi_oil_only_group(group) -> bool:
    if str(group.get("category") or "") != "hormuz_shipping":
        return False
    text = _group_evidence_text(group)
    if "saudi" not in text:
        return False
    oil_route = any(term in text for term in SAUDI_OIL_ONLY_TERMS)
    lng_relevant = any(term in text for term in LNG_RELEVANCE_TERMS)
    return oil_route and not lng_relevant


def classify_polarity_v34(category: str, title: str) -> str | None:
    if category != ALASKA_CATEGORY:
        return _BASE_POLARITY_V34(category, title)
    normalized = core.normalize_text(title)
    if any(term in normalized for term in core.WORSENING_TERMS[ALASKA_CATEGORY]):
        return "worsening"
    if any(term in normalized for term in core.EASING_TERMS[ALASKA_CATEGORY]):
        return "easing"
    if (
        ("alaska" in normalized and "lng" in normalized)
        or any(term in normalized for term in (
            "alaska lng", "polar lng", "glenfarne", "agdc",
            "54.5 billion", "80 billion", "54.5bn", "80bn", "545억달러", "800억달러",
        ))
    ):
        return "easing"
    return None


def category_label_v34(category: str) -> str:
    if category == ALASKA_CATEGORY:
        return "알래스카 LNG·대체공급 프로젝트"
    if category == ASIA_DEMAND_CATEGORY:
        return "아시아 LNG 구조적 수요 재평가"
    return _BASE_CATEGORY_LABEL_V34(category)


def confirmed_news_groups_v34(items: list[core.NewsItem]):
    relevant_items = [item for item in items if _is_lng_relevant_item_v34(item)]
    raw_base = [
        group for group in _BASE_CONFIRMED_V34(relevant_items)
        if str(group.get("category") or "") != ALASKA_CATEGORY
    ]
    base: list[dict] = []
    for group in raw_base:
        if _is_saudi_oil_only_group(group):
            continue
        if str(group.get("category") or "") == "hormuz_shipping":
            evidence = list(group.get("evidence") or [])
            signatures = [_hormuz_lng_claim_v34(item) for item in evidence]
            if not evidence or any(sig is None for sig in signatures):
                continue
            if len(set(signatures)) != 1:
                continue
            if signatures[0][0] != str(group.get("polarity") or ""):
                continue
            if not any(bool(getattr(item, "official", False)) for item in evidence):
                if len({core.normalize_text(str(item.source)) for item in evidence}) < 2:
                    continue
                if max(float(item.published_epoch) for item in evidence) - min(float(item.published_epoch) for item in evidence) > 36 * 3600:
                    continue
            # Stable event-stage fingerprint; repeated RSS articles do not create
            # a fresh outage unless the route or the physical event stage changes.
            material = "|".join(signatures[0])
            if signatures[0][2] == "lng_tanker_attack":
                # Attacks are separate daily physical incidents, not one endless alert.
                first = min(float(item.published_epoch) for item in evidence)
                material += "|" + dt.datetime.fromtimestamp(first, dt.timezone.utc).strftime("%Y-%m-%d")
            group["event_id"] = hashlib.sha256(("lng-maritime-v35|" + material).encode("utf-8")).hexdigest()[:20]
            group["verification"] = (
                "공식 운송 사건 발표" if any(bool(getattr(item, "official", False)) for item in evidence)
                else "LNG 관련 동일 운송 사건·서로 다른 매체 제목 2곳 일치(원문 본문 미열람)"
            )
            group["verified_lng_material"] = material
        base.append(group)
    for group in base:
        canonical_policy_id = _canonical_alaska_policy_event_id_v34(group)
        if canonical_policy_id:
            group["event_id"] = canonical_policy_id
            group["verification"] = _alaska_policy_verification_v34(group)

    alaska_items = [item for item in items if item.category == ALASKA_CATEGORY]
    buckets: dict[tuple[str, str], list[core.NewsItem]] = {}
    for item in alaska_items:
        buckets.setdefault((item.subtype, item.polarity), []).append(item)

    for (_, _), group in buckets.items():
        group.sort(key=lambda x: x.published_epoch, reverse=True)
        latest = group[0]
        recent = [x for x in group if latest.published_epoch - x.published_epoch <= 96 * 3600]
        official = [x for x in recent if x.official]
        major = [x for x in recent if core.source_matches(x.source, ALASKA_MAJOR_SOURCES)]
        distinct = {core.normalize_text(x.source) for x in recent}
        if not official and not major and len(distinct) < 2:
            continue

        evidence: list[core.NewsItem] = []
        used: set[str] = set()
        for item in (official + major + recent):
            source_key = core.normalize_text(item.source)
            if source_key in used:
                continue
            evidence.append(item)
            used.add(source_key)
            if len(evidence) >= 2:
                break

        if official:
            verification = _alaska_project_verification_v34(evidence)
        elif major:
            verification = "주요 신뢰매체 보도 단계"
        else:
            verification = "신뢰 매체 2곳 교차"

        base.append({
            "category": ALASKA_CATEGORY,
            "polarity": latest.polarity,
            "subtype": latest.subtype,
            "event_id": latest.event_id,
            "latest_epoch": latest.published_epoch,
            "evidence": evidence,
            "verification": verification,
        })

    asia_items = [item for item in items if item.category == ASIA_DEMAND_CATEGORY]
    asia_buckets: dict[tuple[str, str], list[core.NewsItem]] = {}
    for item in asia_items:
        asia_buckets.setdefault((item.subtype, item.polarity), []).append(item)

    for (_, _), group in asia_buckets.items():
        group.sort(key=lambda x: x.published_epoch, reverse=True)
        latest = group[0]
        recent = [x for x in group if latest.published_epoch - x.published_epoch <= 120 * 3600]
        major = [x for x in recent if core.source_matches(x.source, ASIA_DEMAND_MAJOR_SOURCES)]
        distinct = {core.normalize_text(x.source) for x in recent}
        if not major and len(distinct) < 2:
            continue

        evidence: list[core.NewsItem] = []
        used: set[str] = set()
        for item in (major + recent):
            source_key = core.normalize_text(item.source)
            if source_key in used:
                continue
            evidence.append(item)
            used.add(source_key)
            if len(evidence) >= 2:
                break

        verification = "주요 신뢰매체 분석 단계" if major else "신뢰 매체 2곳 교차"
        base.append({
            "category": ASIA_DEMAND_CATEGORY,
            "polarity": latest.polarity,
            "subtype": latest.subtype,
            "event_id": latest.event_id,
            "latest_epoch": latest.published_epoch,
            "evidence": evidence,
            "verification": verification,
        })

    base.sort(key=lambda group: float(group.get("latest_epoch") or 0), reverse=True)
    return base


core.classify_polarity = classify_polarity_v34
core.category_label = category_label_v34
core.confirmed_news_groups = confirmed_news_groups_v34


def _title_ko_v34(item: core.NewsItem) -> str:
    raw = str(getattr(item, "title", "") or "").strip()
    normalized = core.normalize_text(raw)
    if item.category == "hormuz_shipping":
        return _shipping_evidence_ko_v34(item)
    if item.category == ASIA_DEMAND_CATEGORY:
        if "7.4 billion" in normalized or "$7.4 billion" in normalized or "7 billion" in normalized or "$7 billion" in normalized:
            return "아시아 신흥국 LNG 조달비 급증·장기 수요 재평가"
        return "아시아 LNG 수요 파괴·연료 전환 재평가 신호"
    if item.category == "alaska_lng":
        subtype = str(item.subtype or "")
        if subtype == "alaska_policy_signal":
            return "Alaska LNG 관련 한국·일본 참여·정책 발언의 실질 변화 확인"
        if subtype == "alaska_offtake":
            return "Alaska LNG 오프테이크·장기구매계약 단계 변화"
        if subtype == "alaska_fid":
            return "Alaska LNG 최종투자결정(FID) 단계 변화"
        if subtype == "alaska_epc":
            return "Alaska LNG EPC·발주 단계 변화"
        if subtype == "alaska_setback":
            return "Alaska LNG 일정·사업성 후퇴 신호"
    if item.category == ALASKA_CATEGORY:
        if any(term in normalized for term in core.WORSENING_TERMS[ALASKA_CATEGORY]):
            return "알래스카 LNG 프로젝트 지연·사업성 위험 신규 변화"
        if "polar lng" in normalized:
            return "Polar LNG 알래스카 노스슬로프 프로젝트 신규 변화"
        if any(term in normalized for term in ("54.5 billion", "80 billion", "54.5bn", "80bn", "545억달러", "800억달러")):
            return "알래스카 LNG 대형 프로젝트 투자비·사업성 관련 신규 변화"
        return "Alaska LNG·Glenfarne·AGDC 대체공급 프로젝트 신규 변화"
    if "great fuel crisis is here" in normalized:
        return "미국 석유업계 경영진, 글로벌 연료 위기가 이미 시작됐다고 경고"
    if "global diesel supply to stay tight through winter" in normalized:
        return "글로벌 디젤 공급, 겨울까지 빠듯할 전망…업계 경영진 경고"
    if item.category == v33.CATEGORY:
        subtype = str(item.subtype or "")
        return {
            "fuel_crisis_systemic": "글로벌 연료 공급 위기 단계 상승",
            "refined_inventory_draw": "상업용 연료·중간유분 재고 감소 심화",
            "diesel_shortage": "디젤·중간유분 공급 부족 심화",
            "refinery_capacity_tight": "정유설비 여유능력 부족·가동 차질 확대",
            "fuel_buffer_rebuild": "연료재고·정제능력 회복 진전",
        }.get(subtype, "정제제품·연료 공급망의 확정 변화")
    return _BASE_V32_STRICT_TITLE_V34(item)


def _source_ko_v34(source: str) -> str:
    mapped = _BASE_V32_SOURCE_KO_V34(source)
    if mapped != "해외 매체":
        return mapped
    # 공식 기관인데 사전 매핑이 아직 없는 경우 '해외 매체'로 뭉개지 말고 식별명을 보존한다.
    if core.source_matches(source, core.OFFICIAL_SOURCE_ALIASES):
        return str(source or "공식 기관").strip()
    return mapped


def _evidence_lines_v34(groups) -> list[str]:
    lines: list[str] = []
    seen: set[tuple[str, str]] = set()
    for group in sorted(groups, key=lambda g: float(g.get("latest_epoch") or 0), reverse=True):
        for item in list(group.get("evidence") or []):
            raw_title = str(getattr(item, "title", "") or "").strip()
            link = str(getattr(item, "link", "") or "").strip()
            key = (raw_title, link)
            if key in seen:
                continue
            seen.add(key)
            source = _source_ko_v34(str(getattr(item, "source", "주요 매체") or "주요 매체"))
            title = _title_ko_v34(item)
            line = f"• <b>{html.escape(source)}</b> · {html.escape(title)}"
            if link:
                label = "기사 확인(뉴스 경유)" if "news.google.com/" in link else "원문"
                line += f' · <a href="{html.escape(link, quote=True)}">{label}</a>'
            lines.append(line)
            if len(lines) >= 3:
                return lines
    return lines


# v33/v32 본문 빌더가 호출하는 근거 렌더러도 동일 규칙으로 교체한다.
v33._title_ko = _title_ko_v34
v33._evidence_lines = _evidence_lines_v34
v32._strict_title = _title_ko_v34
v32._source_ko = _source_ko_v34


def _build_fuel_body_v34(groups, quotes) -> str:
    body = v33._build_fuel_body(groups, quotes)
    body = body.replace("Yahoo Brent 선물 ", "")
    body = body.replace("Yahoo 이전 종가", "이전 종가")
    body = body.replace("Yahoo", "야후 파이낸스")
    body = body.replace("Vitol", "비톨")

    # 9/16 다음 주간 EIA 발표 이후에는 9/4 수치를 현재값처럼 계속 노출하지 않는다.
    today_kst = dt.datetime.now(core.KST).date()
    if today_kst > dt.date(2026, 9, 16):
        kept: list[str] = []
        inserted = False
        for line in body.splitlines():
            if "<b>미국 중간유분 재고</b>" in line or "<b>미국 전략비축유</b>" in line:
                if not inserted:
                    kept.append("• <b>EIA 주간 재고</b> 9/4 고정값 재사용 차단 · 최신 공식 주간값 확인 전 숫자 송출 보류")
                    inserted = True
                continue
            kept.append(line)
        body = "\n".join(kept)
    return body


def _alaska_groups(groups) -> list[dict]:
    return [group for group in groups if str(group.get("category") or "") == ALASKA_CATEGORY]


def _build_alaska_body_v34(groups) -> str:
    alaska = _alaska_groups(groups)
    primary = sorted(alaska, key=lambda g: float(g.get("latest_epoch") or 0), reverse=True)[0]
    worsening = str(primary.get("polarity") or "") == "worsening"
    verification = html.escape(str(primary.get("verification") or "확인 단계"))
    status = "사업성·일정 위험 확대" if worsening else "사업 추진 진전"
    meaning = (
        "현재 LNG 물량이 중단됐다는 뜻이 아니라, 알래스카가 중장기 비호르무즈 대체공급원이 되는 시간표가 늦어질 수 있다는 신호입니다."
        if worsening
        else "현재 LNG 물량이 바로 늘었다는 뜻이 아니라, 알래스카가 중장기 비호르무즈 대체공급원이 되는 시간표가 한 단계 전진했다는 신호입니다."
    )
    timetable = (
        "FID·자금조달·구속력 있는 장기구매계약·세제/허가·착공 일정이 실제로 뒤로 밀리는지 확인합니다."
        if worsening
        else "FID·자금조달·구속력 있는 장기구매계약·세제/허가·착공으로 실제 전환되는지 확인합니다."
    )
    evidence = _evidence_lines_v34(alaska)
    evidence_text = "\n".join(evidence) if evidence else "• 공개 근거 링크 확인 필요"
    return (
        "<b>한눈에</b>\n"
        f"• <b>판정</b> 알래스카 LNG·대체공급 프로젝트 {status}\n"
        f"• <b>확인 수준</b> {verification} · 현재 공급중단/공급개시 확정과는 구분\n\n"
        "<b>무엇이 바뀌었나</b>\n"
        f"{evidence_text}\n\n"
        "<b>정확한 의미</b>\n"
        f"• {meaning}\n"
        f"• {timetable}\n\n"
        "<b>한국 영향</b>\n"
        "• 한국의 당장 LNG 재고가 줄었다는 신호가 아닙니다. 중동 공급 차질을 대체할 장기 조달원의 가동 시점과 계약 가능성이 바뀌는지 보는 감시축입니다.\n\n"
        "<b>투자 포인트</b>\n"
        "• 돈 버는 능력: 실제 장기구매계약·FID·착공이 생겨야 공급사·건설·파이프라인 매출로 연결됩니다.\n"
        "• 시간표: Glenfarne·AGDC·Polar LNG의 공식 발표, 자금조달, 장기구매계약, FID, 착공 순으로 확인합니다.\n\n"
        "<b>다음 확인</b>\n"
        "• 공식 자금조달·구속력 있는 구매계약·FID·세제/허가·착공 일정 변화\n\n"
        "<b>핵심 한 줄</b> 알래스카 LNG 뉴스는 현재 공급량 변화가 아니라 중장기 대체공급원의 사업성·가동 시간표 변화로 해석합니다."
    )


def _self_validate_alaska_body_v34() -> None:
    fixture = core.NewsItem(
        category=ALASKA_CATEGORY,
        polarity="worsening",
        subtype="alaska_lng_cost_scale",
        title="Trump's vision of Alaska as LNG superpower confronts an $80bn test",
        source="Financial Times",
        link="https://example.com/alaska-lng",
        published_utc="2026-09-15T00:00:00+00:00",
        published_epoch=1.0,
        official=False,
        event_id="fixture-alaska-lng",
    )
    body = _build_alaska_body_v34([{
        "category": ALASKA_CATEGORY,
        "polarity": "worsening",
        "subtype": "alaska_lng_cost_scale",
        "event_id": "fixture-alaska-lng",
        "latest_epoch": 1.0,
        "evidence": [fixture],
        "verification": "주요 신뢰매체 보도 단계",
    }])
    assert "알래스카 LNG·대체공급 프로젝트 사업성·일정 위험 확대" in body
    assert "현재 LNG 물량이 중단됐다는 뜻이 아니라" in body
    assert "파이낸셜타임스" in body
    assert "카타르 생산" not in body
    assert "호르무즈 우회" not in body


def _self_validate_lng_relevance_v34() -> None:
    oil_item = core.NewsItem(
        category="hormuz_shipping",
        polarity="worsening",
        subtype="pipeline_outage",
        title="Saudi Arabia cancels some oil cargoes after East-West pipeline shutdown at Yanbu",
        source="Reuters",
        link="https://example.com/saudi-oil",
        published_utc="2026-09-15T00:00:00+00:00",
        published_epoch=1.0,
        official=False,
        event_id="fixture-saudi-oil",
    )
    oil_group = {
        "category": "hormuz_shipping",
        "polarity": "worsening",
        "subtype": "pipeline_outage",
        "event_id": "fixture-saudi-oil",
        "latest_epoch": 1.0,
        "evidence": [oil_item],
        "verification": "신뢰 매체 2곳 교차",
    }
    assert _is_saudi_oil_only_group(oil_group)

    lng_item = core.NewsItem(
        category="hormuz_shipping",
        polarity="worsening",
        subtype="reroute",
        title="Qatar LNG tanker reroutes as Strait of Hormuz shipping disruption worsens",
        source="Reuters",
        link="https://example.com/hormuz-lng",
        published_utc="2026-09-15T00:00:00+00:00",
        published_epoch=1.0,
        official=False,
        event_id="fixture-hormuz-lng",
    )
    lng_group = {
        "category": "hormuz_shipping",
        "polarity": "worsening",
        "subtype": "reroute",
        "event_id": "fixture-hormuz-lng",
        "latest_epoch": 1.0,
        "evidence": [lng_item],
        "verification": "신뢰 매체 2곳 교차",
    }
    assert not _is_saudi_oil_only_group(lng_group)


def _self_validate_cross_source_relevance_v34() -> None:
    lng_item = core.NewsItem(
        category="hormuz_shipping",
        polarity="worsening",
        subtype="reroute",
        title="LNG shipping disruption at Strait of Hormuz keeps Qatar LNG vessels outside the strait",
        source="Reuters",
        link="https://example.com/reuters-lng",
        published_utc="2026-09-20T00:00:00+00:00",
        published_epoch=10.0,
        official=False,
        event_id="fixture-reuters-lng",
    )
    oil_item = core.NewsItem(
        category="hormuz_shipping",
        polarity="worsening",
        subtype="reroute",
        title="European oil supply pressure rises after attacks cut Saudi sales",
        source="Bloomberg",
        link="https://example.com/bloomberg-oil",
        published_utc="2026-09-20T00:00:00+00:00",
        published_epoch=9.0,
        official=False,
        event_id="fixture-bloomberg-oil",
    )
    mixed = confirmed_news_groups_v34([lng_item, oil_item])
    assert not any(str(group.get("category") or "") == "hormuz_shipping" for group in mixed)

    lng_item_2 = core.NewsItem(
        category="hormuz_shipping",
        polarity="worsening",
        subtype="reroute",
        title="Qatar LNG tanker traffic remains disrupted through Strait of Hormuz",
        source="S&P Global Commodity Insights",
        link="https://example.com/spglobal-lng",
        published_utc="2026-09-20T00:00:00+00:00",
        published_epoch=8.0,
        official=False,
        event_id="fixture-spglobal-lng",
    )
    direct = confirmed_news_groups_v34([lng_item, lng_item_2])
    assert any(str(group.get("category") or "") == "hormuz_shipping" for group in direct)


_self_validate_alaska_body_v34()
_self_validate_lng_relevance_v34()
_self_validate_cross_source_relevance_v34()


def _self_validate_alaska_policy_render_v34() -> None:
    item = core.NewsItem(
        category="alaska_lng",
        polarity="easing",
        subtype="alaska_policy_signal",
        title="South Korea's Lee, Trump welcome progress in US strategic investment projects",
        source="Alaska Gasline Development Corporation",
        link="https://example.com/alaska-policy",
        published_utc="2026-09-23T00:00:00+00:00",
        published_epoch=1.0,
        official=True,
        event_id="fixture-alaska-policy",
    )
    rendered = v32._replace_evidence_text(
        '<b>Alaska Gasline Development Corporation</b> · South Korea\'s Lee, Trump welcome progress in US strategic investment projects',
        [{
            "category": "alaska_lng",
            "polarity": "easing",
            "subtype": "alaska_policy_signal",
            "event_id": "fixture-alaska-policy",
            "latest_epoch": 1.0,
            "evidence": [item],
            "verification": "알래스카 프로젝트 측 공식 원문 · 한국 측 참여 미확인",
        }],
    )
    assert "알래스카가스라인개발공사(AGDC)" in rendered
    assert "정책 발언의 실질 변화" in rendered
    assert "해외 매체" not in rendered
    assert "LNG 수급 완화 관련 확정 변화" not in rendered


_self_validate_alaska_policy_render_v34()
_self_validate_price_alignment_v34()
_self_validate_canonical_price_parsers_v34()
_self_validate_policy_provenance_v34()


def _asia_demand_groups(groups) -> list[dict]:
    return [group for group in groups if str(group.get("category") or "") == ASIA_DEMAND_CATEGORY]


def _build_asia_demand_body_v34(groups) -> str:
    asia = _asia_demand_groups(groups)
    primary = sorted(asia, key=lambda g: float(g.get("latest_epoch") or 0), reverse=True)[0]
    verification = html.escape(str(primary.get("verification") or "분석 단계"))
    evidence = _evidence_lines_v34(asia)
    evidence_text = "\n".join(evidence) if evidence else "• 공개 근거 링크 확인 필요"
    return (
        "<b>한눈에</b>\n"
        "• <b>판정</b> 아시아 LNG 구조적 수요 재평가 신호\n"
        f"• <b>확인 수준</b> {verification} · 실제 LNG 소비 감소 확정과는 구분\n\n"
        "<b>무엇이 바뀌었나</b>\n"
        f"{evidence_text}\n\n"
        "<b>정확한 의미</b>\n"
        "• 공급 차질과 현물가격 급등이 반복되면서 아시아 신흥국이 LNG를 안정적 전환연료로 보는 전제가 흔들리는지 확인하는 신호입니다.\n"
        "• 재생에너지·수력·석탄·원전·국산가스·배관가스 전환이 실제 정책·발전계획·설비투자로 이어져야 구조적 수요 감소로 확정합니다.\n\n"
        "<b>투자 포인트</b>\n"
        "• LNG 생산자: 단기 가격 상승은 유리하지만 장기 아시아 수요 가정 하향 위험이 커질 수 있습니다.\n"
        "• 발전·전력: 국가별로 태양광·수력·석탄·원전 대체 경로가 달라 설비투자 방향을 따로 확인합니다.\n\n"
        "<b>다음 확인</b>\n"
        "• 장기구매계약 축소·취소, LNG 발전소 취소·연기, 국가 전력계획 변경, 실제 LNG 수입량 감소\n\n"
        "<b>핵심 한 줄</b> 단기 LNG 가격 강세와 장기 LNG 수요 파괴가 동시에 나타날 수 있는 구간입니다."
    )


def _self_validate_asia_demand_v34() -> None:
    item = core.NewsItem(
        category=ASIA_DEMAND_CATEGORY,
        polarity="worsening",
        subtype="asia_lng_cost_shock",
        title="A $7 Billion Gas Bill Sees Developing Asian Nations Sour on LNG",
        source="Bloomberg",
        link="https://example.com/asia-lng",
        published_utc="2026-09-14T00:00:00+00:00",
        published_epoch=1.0,
        official=False,
        event_id="fixture-asia-lng",
    )
    groups = confirmed_news_groups_v34([item])
    assert any(str(group.get("category") or "") == ASIA_DEMAND_CATEGORY for group in groups)
    body = _build_asia_demand_body_v34(groups)
    assert "구조적 수요 재평가" in body
    assert "실제 LNG 소비 감소 확정과는 구분" in body


_self_validate_asia_demand_v34()


def _enforce_runtime_integrity_v34(groups, quotes) -> None:
    today_kst = core.now_utc().astimezone(core.KST).date()

    for key in ("ttf", "jkm"):
        quote = quotes.get(key)
        if quote is None:
            continue
        match = re.search(r"기준일=(\d{4}-\d{2}-\d{2})", str(quote.source_note or ""))
        if not match:
            raise RuntimeError(f"{key}: 원자료 기준일 누락으로 송출 차단")
        source_date = dt.date.fromisoformat(match.group(1))
        age_days = (today_kst - source_date).days
        if age_days < 0 or age_days > TE_MAX_AGE_DAYS_V34:
            raise RuntimeError(f"{key}: 원자료 기준일 비정상 source_date={source_date} age={age_days}d")

    brent = quotes.get("brent")
    if brent is not None:
        note = str(brent.source_note or "")
        basis = re.search(r"기준일=(\d{4}-\d{2}-\d{2})", note)
        previous = re.search(r"직전거래일=(\d{4}-\d{2}-\d{2})", note)
        if not basis or not previous:
            raise RuntimeError("brent: 기준일/직전거래일 누락으로 송출 차단")
        if "chartPreviousClose 미사용" not in note:
            raise RuntimeError("brent: chartPreviousClose 사용 가능성 감지로 송출 차단")
        basis_date = dt.date.fromisoformat(basis.group(1))
        previous_date = dt.date.fromisoformat(previous.group(1))
        if previous_date >= basis_date:
            raise RuntimeError(
                f"brent: 직전거래일 역전 previous={previous_date} basis={basis_date}"
            )

    for group in groups:
        category = str(group.get("category") or "")
        if category not in ("alaska_lng", ALASKA_CATEGORY):
            continue
        verification = str(group.get("verification") or "")
        if verification == "공식 원문":
            raise RuntimeError("Alaska LNG: 출처 주체 없는 '공식 원문' 표기 차단")
        if "한국 측 공식 원문" in verification or "한·미/프로젝트 양측 공식 원문" in verification:
            sources = [
                str(getattr(item, "source", "") or "")
                for item in list(group.get("evidence") or [])
            ]
            if not any(
                _source_matches_any_v34(source, KOREA_OFFICIAL_SOURCE_ALIASES_V34)
                for source in sources
            ):
                raise RuntimeError("Alaska LNG: 한국 측 공식 원문 표기와 실제 출처 불일치")


def build_regular_alert_v34(groups, quotes, new_signals, cleared_signals):
    _enforce_runtime_integrity_v34(groups, quotes)
    title, body, metadata = _BASE_BUILD(groups, quotes, new_signals, cleared_signals)
    alaska = _alaska_groups(groups)
    asia_demand = _asia_demand_groups(groups)
    if alaska:
        title = "🚨 알래스카 LNG·대체공급 프로젝트 변화"
        body = _build_alaska_body_v34(groups)
    elif asia_demand:
        title = "⚠️ 아시아 LNG 구조적 수요 재평가"
        body = _build_asia_demand_body_v34(groups)
    elif v33._fuel_groups(groups):
        title = "🚨 글로벌 연료·정제제품 공급경보"
        body = _build_fuel_body_v34(groups, quotes)
        body = v32._replace_evidence_text(body, groups)
    else:
        body = v32._replace_evidence_text(body, groups)
    if any(str(g.get("category") or "") == "hormuz_shipping" for g in groups):
        body = body.replace(
            "새로운 LNG 수급·정책 변화 확인",
            "LNG 운송 관련 동일 사건의 매체 보도 교차 확인",
        ).replace(
            "카타르 생산·선적 또는 핵심 해상 통로의 악화가 공식 원문이나 신뢰 매체 교차로 확인됐습니다.",
            "LNG 운송 관련 개별 사건의 매체 보도가 일치합니다. 카타르 LNG 생산 중단·선적 물량 감소는 별도 확인 전입니다.",
        ).replace(
            "공급·운송 악화가 확인돼 유럽과 동북아의 LNG 조달 경쟁이 심해질 수 있습니다.",
            "LNG 운송 사건 보도는 확인됐지만 실제 수출·도착량 감소와 가격 전이는 추가 검증해야 합니다.",
        )
    leaks = v32._raw_english_evidence_remaining(body, groups)
    if leaks:
        raise RuntimeError("영문 기사 제목 송출 차단: " + " | ".join(leaks[:3]))
    metadata["version"] = 34
    metadata["lng_shipping_evidence_audit"] = {
        "rule": "direct LNG vessel + matching physical incident type + matching sea route + matching direction",
        "source_gate": "two independent publisher RSS headlines or actual official source",
        "misleading_generic_summary": "forbidden",
        "oil_container_tanker_coverage_without_LNG": "not LNG supply evidence",
        "rare_red_sea_LNG_delivery": "neutral voyage; not an LNG outage",
        "full_text_claim": "not verified unless publisher direct text actually fetched",
    }
    metadata.setdefault("refined_fuel_watch", {})["output_guard"] = (
        "fuel-specific Korean evidence + Yahoo/Vitol Korean display + stale EIA fixed-value block"
    )
    metadata["alaska_lng_watch"] = {
        "category": ALASKA_CATEGORY,
        "keywords": ["Alaska LNG", "Polar LNG", "AGDC", "Glenfarne", "545억달러", "800억달러"],
        "headline_variants": ["Alaska + LNG", "$54.5bn", "$80bn", "LNG superpower"],
        "single_major_source_mode": "보도 단계만 허용",
        "interpretation_guard": "project timetable != current LNG supply outage",
        "self_validation": "Alaska LNG body must not reuse Qatar/Hormuz outage wording",
        "state_file_preserved": str(core.STATE_PATH),
    }
    metadata["alaska_policy_dedupe"] = {
        "rule": "policy reprints use a stable material-claim fingerprint instead of a 72-hour publication bucket",
        "stage": "alaska_policy_signal",
        "source_display": "official sources are named explicitly; no generic overseas-media label",
    }
    metadata["asia_lng_demand_watch"] = {
        "category": ASIA_DEMAND_CATEGORY,
        "signals": ["현물 조달비 급증", "LNG 장기수요 재평가", "발전원 전환", "장기계약 축소", "발전소 취소·연기"],
        "interpretation_guard": "analysis signal != confirmed demand destruction",
    }
    metadata["runtime_fail_closed_v34"] = {
        "price_basis_date_required": True,
        "brent_prior_session_required": True,
        "generic_alaska_official_label_forbidden": True,
        "korea_official_claim_requires_korea_official_source": True,
    }
    metadata["price_integrity_v34"] = {
        "ttf_jkm": "Trading Economics Korean detail page actual/previous/internal-row arithmetic + dated narrative; no cross-page stale date override",
        "brent": "Yahoo query1/query2 latest common daily close and immediately prior common session; top quote/chartPreviousClose are never used",
        "fail_closed": True,
    }
    metadata["official_source_integrity_v34"] = {
        "policy_rule": "US/project-side source cannot confirm Korean participation",
        "generic_official_label": "forbidden for Alaska policy signals",
    }
    metadata["lng_relevance_guard"] = {
        "exclude": "oil/crude/refinery-only evidence cannot cross-confirm LNG/Hormuz groups",
        "keep": "direct LNG/natural-gas evidence or commodity-neutral chokepoint status; independent market threshold signals remain separate",
        "cross_source_rule": "two-source confirmation counts only LNG-relevant evidence items",
    }
    return title, body, metadata


def build_setup_test_v34(quotes):
    title, body, metadata = _BASE_SETUP(quotes)
    body += (
        "\n• 정제제품 경보의 근거기사 제목을 연료 사건 전용 한국어로 표시"
        "\n• 야후 파이낸스·비톨 등 사용자 노출 문구도 한국어 표기로 정리"
        "\n• EIA 9/4 숫자는 다음 공식 발표 뒤 자동으로 현재값 재사용을 차단"
        "\n• Alaska LNG·Polar LNG·AGDC·Glenfarne·545억달러·800억달러 신규 변화 감시"
        "\n• Alaska+LNG 및 $54.5bn·$80bn·LNG superpower 제목 표기도 동일 사건으로 감지"
        "\n• Alaska LNG 프로젝트는 주요 신뢰매체 1곳 보도도 '보도 단계'로 감지하고 공급 정상화 확정과 구분"
        "\n• Alaska LNG 프로젝트 뉴스는 현재 공급중단과 분리해 FID·자금조달·장기구매계약·착공 시간표로 해석"
        "\n• 사우디 동서 송유관·Yanbu 원유 전용 보도는 LNG 직접 근거가 없으면 LNG 경보에서 제외"
        "\n• 아시아 LNG 현물비용 급증·탈 LNG·발전원 전환은 구조적 수요 재평가 신호로 별도 감시"
        "\n• Alaska LNG는 자금조달·제재·추가 300만톤 장기구매계약·세제혜택·FID 변화를 별도 감시"
        "\n• Alaska LNG 정책 발언은 72시간 기사 버킷이 아니라 실질 발언 지문으로 중복방지"
        "\n• 백악관·미 에너지부·알래스카주·AGDC 등 공식 출처는 실제 기관명으로 표시"
        "\n• 가격 기준일·Brent 직전거래일·Alaska 공식출처 주체가 하나라도 불일치하면 Telegram 송출 자체를 차단"
    )
    metadata["version"] = 34
    metadata["alaska_lng_watch"] = True
    metadata["lng_relevance_guard"] = True
    return title, body, metadata


core.fetch_market_quotes = fetch_market_quotes_v34
core.format_quote = format_quote_v34
core.signal_label = signal_label_v34
core.build_regular_alert = build_regular_alert_v34
core.build_setup_test = build_setup_test_v34

# v34 canonical sources supersede v7/v16 quotes and v19 unofficial bonds.
# Do not fetch those discarded values before collecting the canonical replacements.
import lng_collection_budget
import lng_supply_crisis_alert_v10 as _news_v10
import lng_supply_crisis_alert_v20 as _bonds_v20


def _official_bond_quotes_v34():
    bund, us = _bonds_v20.fetch_official_bond_snapshots()
    return {"bund10": _bonds_v20._make_quote("bund10", bund),
            "us10": _bonds_v20._make_quote("us10", us)}


lng_collection_budget.install(
    core,
    early_queries=_news_v10.EARLY_ALASKA_QUERIES,
    market_sources={
        "ttf": lambda: {"ttf": _fetch_verified_ttf_quote_v34()},
        "jkm": lambda: {"jkm": _fetch_te_korean_detail_quote_v34("jkm")},
        "brent": lambda: {"brent": _fetch_yahoo_brent_daily_close_v34()},
        "official_bonds": _official_bond_quotes_v34,
    },
    optional_market_sources={
        "gie_storage": lambda: {
            "eu_storage": _gie_storage_quote_v34(
                _parse_gie_storage_homepage_v34(
                    core.fetch_bytes(GIE_STORAGE_HOME_V34, timeout=14, attempts=1).decode(
                        "utf-8",errors="replace"
                    )
                )
            )
        },
        "ecb_eurkrw": lambda: {
            "eurkrw": _ecb_quote_v34(
                _parse_ecb_eurkrw_v34(
                    core.fetch_bytes(ECB_EURKRW_DAILY_V34, timeout=12, attempts=1).decode(
                        "utf-8",errors="replace"
                    )
                )
            )
        },
    },
)


# EU winter-gas stress: price thresholds remain independent of supply confirmation.
# The feed below uses the public GIE homepage, not a cached news headline.
GIE_STORAGE_HOME_V34 = "https://www.gie.eu/"
ECB_EURKRW_DAILY_V34 = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
GIE_STORAGE_MAX_AGE_DAYS_V34 = 4
GAS_PRICE_WARNING_LEVELS_V34 = (90.0, 100.0, 120.0, 150.0)
_STOR_PREV_FETCH_V34 = core.fetch_market_quotes
_STOR_PREV_HYSTERESIS_V34 = core.apply_hysteresis
_STOR_PREV_SHOULD_ALERT_V34 = core.should_alert
_STOR_PREV_BUILD_V34 = core.build_regular_alert
_STOR_PREV_FORMAT_V34 = core.format_quote
_STOR_PREV_LABEL_V34 = core.signal_label


def _parse_gie_storage_homepage_v34(raw_html: str, *, now: dt.datetime | None = None) -> dict[str, object]:
    seen_now = (core.now_utc() if now is None else now).astimezone(core.KST).date()
    text = _visible_text_v34(raw_html)
    if "Gas Infrastructure Europe" not in text and "Welcome at GIE" not in text:
        raise RuntimeError("GIE 출처 식별 실패")
    match = re.search(
        r"Status\s+on\s+(\d{1,2}/\d{1,2}/20\d{2})\s+at\s+6\s*AM\s*(?:CEST|CET)",
        text, flags=re.I
    )
    if match is None:
        raise RuntimeError("GIE 데이터 기준일·기준시각 확인 실패")
    date = dt.datetime.strptime(match.group(1), "%d/%m/%Y").date()
    delta = (seen_now - date).days
    if delta < 0 or delta > GIE_STORAGE_MAX_AGE_DAYS_V34:
        raise RuntimeError(f"GIE 수치 기준일 지연·미래값 차단: {date}, 경과 {delta}일")
    block = text[match.end():]
    if "Country" in block:
        block = block.split("Country", 1)[0]

    def _region(code: str) -> tuple[float, float]:
        p = (
            rf"(?<![A-Za-z]){re.escape(code)}\s+"
            r"(?:[-+]?\d+(?:\.\d+)?\s+)?"
            r"(\d+(?:\.\d+)?)\s*TWh\s+stored\s+"
            r"(\d+(?:\.\d+)?)\s*%\s*full"
        )
        found = re.search(p, block, flags=re.I)
        if found is None:
            raise RuntimeError(f"GIE {code} 저장량·저장률 동일 행 확인 실패")
        return float(found.group(1)), float(found.group(2))

    eu_twh, eu_pct = _region("EU")
    de_twh, de_pct = _region("DE")
    nl_twh, nl_pct = _region("NL")
    for code, quantity, ratio in (
        ("EU",eu_twh,eu_pct), ("DE",de_twh,de_pct), ("NL",nl_twh,nl_pct)
    ):
        if not (0 < ratio <= 100 and quantity > 0):
            raise RuntimeError(f"GIE {code} 저장량·비율 비정상")
    capacity = eu_twh / (eu_pct / 100.0)
    if not (1000.0 <= capacity <= 1350.0):
        raise RuntimeError(f"GIE EU 저장용량 검산 실패: {capacity:.2f}TWh")
    if not (100 <= de_twh / (de_pct / 100.0) <= 300):
        raise RuntimeError("GIE 독일 저장용량 검산 실패")
    if not (100 <= nl_twh / (nl_pct / 100.0) <= 200):
        raise RuntimeError("GIE 네덜란드 저장용량 검산 실패")
    return {
        "date":date.isoformat(), "eu_pct":eu_pct, "eu_twh":eu_twh,
        "de_pct":de_pct, "de_twh":de_twh,
        "nl_pct":nl_pct, "nl_twh":nl_twh,
        "capacity_twh":capacity,
    }


def _parse_ecb_eurkrw_v34(raw_xml: str, *, now: dt.datetime | None = None) -> dict[str, object]:
    seen_now = (core.now_utc() if now is None else now).astimezone(core.KST).date()
    import xml.etree.ElementTree as ET
    root = ET.fromstring(raw_xml)
    for day in root.iter():
        if day.attrib.get("time") is None:
            continue
        try:
            dated = dt.date.fromisoformat(day.attrib["time"])
        except ValueError:
            continue
        for item in day.iter():
            if item.attrib.get("currency") == "KRW":
                rate = float(item.attrib["rate"])
                age = (seen_now - dated).days
                if age < 0 or age > 7 or not (900.0 < rate < 2300.0):
                    raise RuntimeError("ECB 원·유로 기준일·환율 비정상")
                return {"date":dated.isoformat(), "rate":rate}
    raise RuntimeError("ECB 유로·원화 공식 기준환율 없음")


def _gie_storage_quote_v34(parsed: dict[str, object]) -> core.Quote:
    date = dt.date.fromisoformat(str(parsed["date"]))
    observed = dt.datetime.combine(date,dt.time(6),tzinfo=ZoneInfo("Europe/Brussels"))
    current = core.now_utc()
    payload = json.dumps(parsed,ensure_ascii=False,separators=(",",":"))
    return core.Quote(
        key="eu_storage", symbol="GIE-AGSI+", label="GIE AGSI+ 유럽연합 가스 저장률",
        unit="%", price=float(parsed["eu_pct"]),previous_close=float(parsed["eu_pct"]),
        change_pct=0.0,timestamp_epoch=observed.timestamp(),
        timestamp_utc=observed.astimezone(core.UTC).isoformat(),
        age_minutes=max(0,int((current-observed.astimezone(core.UTC)).total_seconds()//60)),
        source_note=payload,
    )


def _ecb_quote_v34(parsed: dict[str, object]) -> core.Quote:
    date=dt.date.fromisoformat(str(parsed["date"]))
    observed=dt.datetime.combine(date,dt.time(15),tzinfo=ZoneInfo("Europe/Brussels"))
    rate=float(parsed["rate"])
    return core.Quote(
        key="eurkrw",symbol="ECB-EURKRW",label="유로·원화 ECB 기준환율",
        unit="원/유로",price=rate,previous_close=rate,
        change_pct=0.0,timestamp_epoch=observed.timestamp(),
        timestamp_utc=observed.astimezone(core.UTC).isoformat(),
        age_minutes=0,source_note=parsed["date"],
    )


def _quotes_with_gie_storage_v34():
    quotes, errors = _STOR_PREV_FETCH_V34()
    try:
        raw=core.fetch_bytes(GIE_STORAGE_HOME_V34,timeout=14,attempts=1)
        p=_parse_gie_storage_homepage_v34(raw.decode("utf-8",errors="replace"))
        quotes["eu_storage"]=_gie_storage_quote_v34(p)
    except Exception as exc:
        quotes.pop("eu_storage",None)
        errors.append(f"GIE AGSI 공식 저장률: {type(exc).__name__}: {exc}")
    try:
        raw=core.fetch_bytes(ECB_EURKRW_DAILY_V34,timeout=12,attempts=1)
        fx=_parse_ecb_eurkrw_v34(raw.decode("utf-8",errors="replace"))
        quotes["eurkrw"]=_ecb_quote_v34(fx)
    except Exception as exc:
        quotes.pop("eurkrw",None)
        errors.append(f"ECB EUR/KRW 환산 제외: {type(exc).__name__}: {exc}")
    return quotes,errors


STORAGE_THRESHOLDS_V34 = {
    "eu_storage_below_80": ("eu_pct",80.0),
    "eu_storage_below_75": ("eu_pct",75.0),
    "eu_storage_below_70": ("eu_pct",70.0),
    "de_storage_below_65": ("de_pct",65.0),
    "nl_storage_below_65": ("nl_pct",65.0),
}
STORAGE_SIGNAL_LABELS_V34 = {
    "eu_storage_below_80":"EU 가스 저장률 80% 미만(감시 기준·법정 목표 아님)",
    "eu_storage_below_75":"EU 가스 저장률 75% 미만",
    "eu_storage_below_70":"EU 가스 저장률 70% 미만",
    "de_storage_below_65":"독일 가스 저장률 65% 미만",
    "nl_storage_below_65":"네덜란드 가스 저장률 65% 미만",
}


def _signals_with_storage_v34(quotes: dict[str,core.Quote],previous_signals: set[str]) -> set[str]:
    active = _STOR_PREV_HYSTERESIS_V34(quotes,previous_signals)
    quote = quotes.get("eu_storage")
    if quote is None:
        # Loss of the source must not silently clear a prior storage warning.
        return active
    try:
        data=json.loads(quote.source_note)
    except (ValueError,TypeError) as exc:
        raise RuntimeError("GIE 저장률 메타데이터 읽기 실패 · 송출 차단") from exc
    for label,(key,threshold) in STORAGE_THRESHOLDS_V34.items():
        value=float(data[key])
        if value < threshold:
            active.add(label)
        elif value >= threshold + 0.8:
            active.discard(label)
        # 0.8%p buffer prevents alert flapping near each boundary.
    return active


def _should_alert_with_storage_v34(groups, new_signals, cleared_signals):
    if _STOR_PREV_SHOULD_ALERT_V34(groups,new_signals,cleared_signals):
        return True
    return any(x in STORAGE_THRESHOLDS_V34 for x in cleared_signals)


def _signal_label_with_storage_v34(signal: str, cleared: bool=False) -> str:
    if signal in STORAGE_SIGNAL_LABELS_V34:
        return STORAGE_SIGNAL_LABELS_V34[signal] + (" 해제" if cleared else " 진입")
    ttf = {
        "ttf_above_90":"유럽 TTF 추종 가스가격 90유로/MWh 이상",
        "ttf_above_100":"유럽 TTF 추종 가스가격 100유로/MWh 이상",
        "ttf_above_120":"유럽 TTF 추종 가스가격 120유로/MWh 이상",
        "ttf_above_150":"유럽 TTF 추종 가스가격 150유로/MWh 이상",
    }
    if signal in ttf:
        return ttf[signal] + (" 구간 이탈" if cleared else " 구간 진입")
    return _STOR_PREV_LABEL_V34(signal,cleared)


def _format_quote_with_storage_v34(quote: core.Quote) -> str:
    if quote.key=="eu_storage":
        data=json.loads(quote.source_note)
        return (
            f"GIE AGSI+ EU 저장률 {float(data['eu_pct']):.2f}%({float(data['eu_twh']):.2f}TWh)"
            f" · 독일 {float(data['de_pct']):.2f}% · 네덜란드 {float(data['nl_pct']):.2f}%"
            f" · 공식 게시 기준 {data['date']}"
        )
    if quote.key=="eurkrw":
        return f"ECB 유로·원화 기준환율 {quote.price:,.2f}원/유로 · 기준 {quote.source_note}"
    return _STOR_PREV_FORMAT_V34(quote)


def _build_with_gie_storage_v34(groups,quotes,new_signals,cleared_signals):
    title,body,metadata=_STOR_PREV_BUILD_V34(groups,quotes,new_signals,cleared_signals)
    watch=set(STORAGE_THRESHOLDS_V34)|{f"ttf_above_{int(x)}" for x in GAS_PRICE_WARNING_LEVELS_V34}
    triggered=(set(new_signals)|set(cleared_signals))&watch
    if not triggered:
        return title,body,metadata
    title="유럽 천연가스 가격·저장률 경보"
    stamp=core.now_utc().astimezone(core.KST).strftime("%Y-%m-%d %H:%M KST")
    lines=[
        f"<b>유럽 가스 겨울 수급 경보</b> · {stamp}",
        "",
        "<b>[핵심 변화]</b>",
    ]
    for signal in sorted(triggered):
        lines.append(f"• {_signal_label_with_storage_v34(signal,cleared=signal in cleared_signals)}")
    eu=quotes.get("eu_storage")
    if eu is not None:
        lines.extend(["","<b>[현재 저장률 · GIE 공식]</b>",f"• {_format_quote_with_storage_v34(eu)}"])
    else:
        lines.extend(["","• GIE AGSI+ 공식 저장률 조회 실패 · 과거 숫자 재사용 안 함"])

    price=quotes.get("ttf")
    fx=quotes.get("eurkrw")
    if price is not None:
        p=f"• 유럽 가스가격 추종 공개값 {price.price:.2f}유로/MWh"
        if fx is not None:
            p+=f"(약 {price.price*fx.price:,.0f}원/MWh)"
        else:
            p+=" · 유로·원화 환율 확인 불가"
        p+=" · ICE 선물 종가와 구분"
        lines.append(p)
        lines.append(f"• {_format_quote_with_storage_v34(price)}")
    else:
        lines.append("• 유럽 가스 추종가격 최신 검증값 부재 · 가격 판정 보류")

    lines.extend([
        "",
        "<b>[핵심 의미]</b>",
        "• 저장률 부족은 현재 재고 위험, 가격 90유로 진입은 별도 가격 신호입니다.",
        "• Goldman Sachs의 150유로/MWh는 페르시아만 LNG 수출이 평시의 25% 이하이고"
        " 겨울이 평균보다 표준편차 1만큼 추운 두 조건이 겹칠 때의 위험 시나리오입니다.",
        "• 높은 EU 현물 조달 수요는 한국·일본의 LNG 현물 구매 경쟁을 자극할 수 있습니다.",
        "",
        "<b>[다음 확인]</b>",
        "• 실제 카타르 LNG 선적·호르무즈 통항 → 유럽 저장률·TTF → 아시아 LNG JKM → 한국 가스 도입비",
        "",
        '<b>[근거]</b> <a href="https://www.gie.eu/">GIE AGSI+ 공식 저장량</a>'
        ' · <a href="https://ko.tradingeconomics.com/commodity/eu-natural-gas">유럽 가스가격</a>'
        ' · <a href="https://za.investing.com/news/stock-market-news/goldman-sees-upside-risks-to-european-gas-on-supply-weather-93CH-4489452">골드만삭스 조건부 전망 보도</a>',
    ])
    lead="\n".join(lines)
    if groups:
        body=lead+"\n\n"+body
    else:
        body=lead
    if len(body)>12000:
        raise RuntimeError("유럽 LNG 저장률 경보 본문 과다 · 텔레그램 전송 중단")
    metadata["europe_gas_storage_v34"]={
        "official_source":GIE_STORAGE_HOME_V34,
        "storage_source_date": json.loads(eu.source_note)["date"] if eu is not None else None,
        "signals":sorted(triggered),
        "ttf_type":"Trading Economics EU Gas CFD proxy, not ICE futures settlement",
        "150_eur_scenario":"condition-only; not spot quote or base case",
        "status":"source-verified" if eu is not None else "source-unavailable",
    }
    return title,body,metadata


core.PRICE_SPECS["ttf"]["levels"]=tuple(sorted(set(
    tuple(core.PRICE_SPECS["ttf"]["levels"])+GAS_PRICE_WARNING_LEVELS_V34
)))
core.PRICE_SPECS["ttf"]["exit_buffer"]=2.0
# Keep the mandatory collector entrypoint in lng_collection_budget, as required
# by the existing coverage and no-stale-state tests.
core.apply_hysteresis=_signals_with_storage_v34
core.should_alert=_should_alert_with_storage_v34
core.signal_label=_signal_label_with_storage_v34
core.format_quote=_format_quote_with_storage_v34
core.build_regular_alert=_build_with_gie_storage_v34


# CFTC 주간 미국 천연가스 포지션: 기존 LNG 텔레그램 경로 재사용.
# 기존 기사(2026-10-27, 7개 계약 합산 625150)를 단일 NYMEX 자료와 혼동 금지.
import csv as _cot_csv
import io as _cot_io
import urllib.request as _cot_url

CFTC_NG_CSV = "https://www.cftc.gov/dea/newcot/f_disagg.txt"
CFTC_NG_API = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
CFTC_NG_CODE = "023651"
CFTC_NG_FIRST_FUTURE_DATE = dt.date(2026, 11, 3)
_BASE_LNG_RUN = core.run


def _cot_read(url):
    req = _cot_url.Request(url, headers={"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache"})
    with _cot_url.urlopen(req, timeout=15) as response:
        raw = response.read(3_000_001)
    if not raw or len(raw) > 3_000_000:
        raise RuntimeError("CFTC 원문 길이 오류")
    return raw.decode("utf-8-sig", errors="strict")


def _cot_validate(item):
    date = dt.date.fromisoformat(item["date"])
    nums = [item[k] for k in ("long", "short", "open_interest", "prior_long", "prior_short")]
    if date.weekday() != 1 or date.year < 2026 or date.year > 2040:
        raise RuntimeError("CFTC 화요일 관측일 오류")
    if min(nums) < 0 or nums[2] > 4_000_000 or max(nums[0], nums[1]) > nums[2]:
        raise RuntimeError("CFTC 포지션·미결제약정 범위 오류")
    return item


def parse_cftc_ng_csv(raw):
    rows = [row for row in _cot_csv.reader(_cot_io.StringIO(raw))
            if len(row) >= 64 and row[3].strip() == CFTC_NG_CODE]
    if len(rows) != 1 or "NAT GAS NYME" not in rows[0][0].upper():
        raise RuntimeError("CFTC NYMEX 천연가스 단일 계약 식별 실패")
    row = rows[0]
    day = dt.date.fromisoformat(row[2].strip())
    if row[1].strip() != day.strftime("%y%m%d"):
        raise RuntimeError("CFTC 날짜 중복필드 불일치")
    long, short = int(row[13]), int(row[14])
    # Official disaggregated futures-only CSV: weekly change block 55~,
    # managed-money long index 61, short index 62.
    long_chg, short_chg = int(row[61]), int(row[62])
    return _cot_validate(dict(
        date=day.isoformat(), long=long, short=short, open_interest=int(row[7]),
        prior_long=long-long_chg, prior_short=short-short_chg,
        long_change=long_chg, short_change=short_chg,
    ))


def parse_cftc_ng_api(raw):
    rows = json.loads(raw)
    if not isinstance(rows,list) or len(rows) < 2:
        raise RuntimeError("CFTC 공식 API 연속 두 관측치 부족")
    out=[]
    for row in rows:
        if str(row.get("cftc_contract_market_code")) != CFTC_NG_CODE:
            raise RuntimeError("CFTC 계약 코드 불일치")
        name = str(row.get("market_and_exchange_names") or row.get("contract_market_name") or "")
        if "NAT GAS" not in name.upper():
            raise RuntimeError("CFTC 상품명 불일치")
        out.append((
            dt.date.fromisoformat(str(row["report_date_as_yyyy_mm_dd"])[:10]),
            int(row["m_money_positions_long_all"]),
            int(row["m_money_positions_short_all"]),
            int(row["open_interest_all"]),
        ))
    out.sort(reverse=True)
    latest, prev = out[:2]
    if latest[0] <= prev[0]:
        raise RuntimeError("CFTC 공식 API 날짜 중복")
    return _cot_validate(dict(
        date=latest[0].isoformat(), prior_date=prev[0].isoformat(),
        long=latest[1], short=latest[2], open_interest=latest[3],
        prior_long=prev[1], prior_short=prev[2],
        long_change=latest[1]-prev[1], short_change=latest[2]-prev[2],
    ))


def verify_cftc_ng(csv_row, api_row):
    if csv_row is None and api_row is None:
        raise RuntimeError("CFTC 두 원천 모두 조회 실패")
    if csv_row is not None and api_row is not None:
        for col in ("date","long","short","open_interest","prior_long","prior_short"):
            if csv_row[col] != api_row[col]:
                raise RuntimeError(f"CFTC 공식 CSV/API 모순: {col}")
    result = dict(api_row or csv_row)
    result["source_status"] = ("CSV+API" if csv_row is not None and api_row is not None
                               else "API만" if api_row is not None else "CSV만")
    result["net"] = result["long"]-result["short"]
    result["prior_net"] = result["prior_long"]-result["prior_short"]
    result["net_change"] = result["net"]-result["prior_net"]
    return result


def fetch_cftc_ng():
    outputs, failures={},[]
    for key,url,parser in (
        ("csv",CFTC_NG_CSV,parse_cftc_ng_csv),
        ("api",CFTC_NG_API+"?"+urllib.parse.urlencode({
            "$where":"cftc_contract_market_code='023651'",
            "$order":"report_date_as_yyyy_mm_dd DESC", "$limit":"3",
        }),parse_cftc_ng_api),
    ):
        try:
            outputs[key]=parser(_cot_read(url))
        except Exception as exc:
            failures.append(f"{key}={type(exc).__name__}:{str(exc)[:105]}")
    if not outputs:
        raise RuntimeError(" | ".join(failures))
    result=verify_cftc_ng(outputs.get("csv"),outputs.get("api"))
    result["source_failures"]=failures
    return result


def detect_cftc_ng_event(data,state,now):
    day=dt.date.fromisoformat(data["date"])
    ny=now.astimezone(ZoneInfo("America/New_York")).date()
    if day<CFTC_NG_FIRST_FUTURE_DATE or (ny-day).days not in range(0,13):
        return None
    delta_short, delta_net = data["short_change"],data["net_change"]
    stage=None
    if data["short"]>405217 and delta_short>=20000 and delta_net<=-15000:
        stage="매도확대"
    elif data["net"]<=-206317 and delta_net<=-20000 and delta_short>=15000:
        stage="순매도심화"
    elif data["prior_short"]>=380000 and delta_short<=-35000 and delta_net>=20000:
        stage="매도축소"
    if stage is None:
        return None
    event_id=f"cftc_ng_nymex:{day.isoformat()}:{stage}"
    if event_id in set(map(str,state.get("alerted_event_ids",[]))):
        return None
    return dict(data,stage=stage,event_id=event_id)


def _cftc_eia_storage_optional(now):
    try:
        raw=_cot_read("https://www.eia.gov/naturalgas/storage/")
        visible=_visible_text_v34(raw)
        m=re.search(r"Working gas in storage was ([\d,]+) Bcf as of Friday, "
                    r"([A-Za-z]+ \d{1,2}, 20\d{2})",visible,re.I)
        if not m:
            return None
        date=dt.datetime.strptime(m.group(2),"%B %d, %Y").date()
        age=(now.astimezone(ZoneInfo("America/New_York")).date()-date).days
        stock=int(m.group(1).replace(",",""))
        if age<0 or age>12 or not 1000<=stock<=5000:
            return None
        return dict(date=date.isoformat(),stock_bcf=stock)
    except Exception:
        return None


def make_cftc_ng_alert(event,storage,now):
    stage=event["stage"]
    title=("미국 천연가스 CFTC 매도 확대" if stage!="매도축소"
           else "미국 천연가스 CFTC 매도 축소·급반등 위험")
    lines=[
        f"{now.astimezone(core.KST):%Y-%m-%d %H:%M} KST","",
        "<b>[CFTC 미국 천연가스 선물 포지션]</b>",
        "• 대상: NYMEX NAT GAS · CFTC 023651 · 옵션 제외",
        f"• 관측 기준일: {event['date']} (화요일) · 조회시각과 구분",
        f"• 매도: {event['prior_short']:,} → {event['short']:,}계약 ({event['short_change']:+,}계약)",
        f"• 매수: {event['prior_long']:,} → {event['long']:,}계약 ({event['long_change']:+,}계약)",
        f"• 순포지션: {event['prior_net']:+,} → {event['net']:+,}계약 ({event['net_change']:+,}계약)",
        f"• 미결제약정: {event['open_interest']:,}계약",
        "", "<b>[의미]</b>",
        ("• 매도 포지션이 빠르게 줄었으나 실제 숏커버 거래와 가격 급등은 별도 검증 필요"
         if stage=="매도축소" else
         "• 하락 방향 포지션 확대: 추세 지속 가능성과 한파 시 숏스퀴즈 위험이 공존"),
        "• 비교: 2026-10-27 단일 NYMEX 매도 405,217계약·순매도 206,317계약",
        "• 블룸버그 7개 헨리허브 계약 합산 625,150계약은 집계 범위가 달라 합산·혼용 금지",
        "", "<b>[실물·날씨]</b>",
    ]
    if storage:
        lines.append(f"• EIA 저장량 {storage['date']}: {storage['stock_bcf']:,}Bcf (별도 기준일)")
    else:
        lines.append("• EIA 저장량 공식 최신 수치 수집 불가 · 이전 값 재사용 안 함")
    lines.extend([
        "• NOAA 2026-10-15 겨울 전망은 미국 북부 온화한 날씨 가능성을 제시한 확률 전망",
        "", "<b>[다음 확인]</b>",
        "• 최신 NOAA 6~10일/8~14일 기온전망, EIA 재고 주간 증감과 가스 생산",
        "• NYMEX 선물 종가·만기 교체, 미국 LNG 수출설비 투입량과 급격한 추위",
        "", "<b>[근거]</b>",
        f'• <a href="{CFTC_NG_CSV}">CFTC 공식 선물 주간자료</a> '
        f'· <a href="{CFTC_NG_API}">CFTC 공개 API</a>',
        '• <a href="https://www.eia.gov/naturalgas/storage/">EIA 주간 재고</a>'
        ' · <a href="https://www.noaa.gov/news-release/el-nino-looms-large-over-us-winter-outlook">NOAA 겨울 전망</a>',
    ])
    body="\n".join(lines)
    if len(body)>3400:
        raise RuntimeError("CFTC Telegram 본문 3400자 초과")
    meta={"kind":"cftc_ng_nymex","event_id":event["event_id"],
          "observation_date":event["date"],"source_status":event["source_status"],
          "source_failures":event.get("source_failures", []),
          "report_family":"futures_only_disaggregated",
          "separate_from_seven_contract_aggregate":True,
          "storage_observation":storage}
    return title,body,meta


def run_with_cftc_ng(setup_test):
    if setup_test:
        return _BASE_LNG_RUN(setup_test)
    now=core.now_utc()
    state=core.load_state()
    try:
        data=fetch_cftc_ng()
        event=detect_cftc_ng_event(data,state,now)
        print(f"cftc_ng_source=ok date={data['date']} short={data['short']} "
              f"net={data['net']} paths={data['source_status']} event={bool(event)}",flush=True)
    except Exception as exc:
        error=f"CFTC 원천자료 검증 실패 {type(exc).__name__}: {str(exc)[:210]}"
        print("cftc_ng_source=failed "+error,flush=True)
        result=_BASE_LNG_RUN(setup_test)
        if core.SUMMARY_PATH.exists():
            with core.SUMMARY_PATH.open("a",encoding="utf-8") as f:
                f.write("\n- CFTC 별도 조회: "+error+"\n")
        return result
    # Always run the existing LNG monitoring cycle: CFTC must not preempt
    # newly detected LNG supply/price alerts on the same scheduled run.
    normal_result=_BASE_LNG_RUN(setup_test)
    if event is None:
        return normal_result
    if normal_result != 0:
        # Two independent official CFTC representations can still confirm a
        # genuine new weekly positioning signal when the unrelated Google
        # News LNG collection is unavailable. Preserve the failure diagnosis,
        # do not mutate any LNG-market signals or mark LNG news as received.
        original_failure=(
            core.SUMMARY_PATH.read_text(encoding="utf-8")
            if core.SUMMARY_PATH.exists() else "LNG source failure (details unavailable)\n"
        )
        storage=_cftc_eia_storage_optional(now)
        title,body,meta=make_cftc_ng_alert(event,storage,now)
        meta["lng_collection_complete"]=False
        meta["cftc_independent_delivery"]=True
        core.clean_outputs()
        core.write_alert(title,body,meta)
        pending=dict(state)
        seen=list(map(str,pending.get("alerted_event_ids",[])))
        pending["alerted_event_ids"]=(seen+[event["event_id"]])[-400:]
        pending["last_alert_at_kst"]=now.astimezone(core.KST).isoformat(timespec="seconds")
        core.PENDING_STATE_PATH.write_text(
            json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        core.SUMMARY_PATH.write_text(
            original_failure.rstrip()+
            "\n\nLNG_SOURCE_INCOMPLETE=true\n"
            "CFTC_INDEPENDENT_EVENT="+event["event_id"]+
            "\nCFTC 실제 Telegram 응답 후에만 중복키 저장. "
            "기존 LNG 뉴스·가격 수집 성공으로 간주하지 않음.\n",
            encoding="utf-8")
        print("::warning::LNG source collection incomplete; verified CFTC event independently prepared",flush=True)
        return 0
    if not core.PENDING_STATE_PATH.exists():
        raise RuntimeError("기존 LNG 정상 실행 뒤 pending 상태가 없어 CFTC 병합 차단")
    pending=json.loads(core.PENDING_STATE_PATH.read_text(encoding="utf-8"))
    if not isinstance(pending,dict):
        raise RuntimeError("기존 LNG pending 상태 형식 오류")
    stored_ids=list(map(str,pending.get("alerted_event_ids",[])))
    if event["event_id"] in stored_ids:
        return normal_result

    original_alert=core.BODY_PATH.exists()
    original_title=core.TITLE_PATH.read_text(encoding="utf-8").strip() if original_alert else ""
    original_body=core.BODY_PATH.read_text(encoding="utf-8").strip() if original_alert else ""
    original_metadata=(
        json.loads(core.ALERT_JSON_PATH.read_text(encoding="utf-8"))
        if original_alert and core.ALERT_JSON_PATH.exists() else {}
    )
    if not isinstance(original_metadata,dict):
        raise RuntimeError("기존 LNG 알림 metadata 형식 오류")

    storage=_cftc_eia_storage_optional(now)
    cot_title,cot_body,cot_meta=make_cftc_ng_alert(event,storage,now)
    if original_alert:
        # Preserve all original LNG evidence, market signals, and source dates.
        title=original_title
        body=original_body+"\n\n"+cot_body
        meta={**original_metadata,"cftc_nymex_ng":cot_meta}
        branch_mode="merged_with_lng"
    else:
        title,body,meta=cot_title,cot_body,cot_meta
        branch_mode="cftc_only"
    if len(body)>16000:
        # Never silently truncate an existing LNG alert to make room.
        raise RuntimeError("LNG+CFTC 병합 본문 과다 · 중복 없는 재조회 필요")
    core.write_alert(title,body,meta)

    pending["alerted_event_ids"]=(stored_ids+[event["event_id"]])[-400:]
    pending["last_alert_at_kst"]=now.astimezone(core.KST).isoformat(timespec="seconds")
    core.PENDING_STATE_PATH.write_text(
        json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    with core.SUMMARY_PATH.open("a",encoding="utf-8") as summary:
        summary.write(
            "\n- CFTC 새 사건: "+event["event_id"]+
            "\n- 기존 LNG 알림 동시처리: "+branch_mode+
            "\n- 전송: 아직 확인 전(기존 Telegram 응답 후에만 상태 갱신)\n"
        )
    print(f"cftc_ng_alert_created=true event_id={event['event_id']} "
          f"mode={branch_mode} telegram_sent=false state_saved=false",flush=True)
    return 0


core.run=run_with_cftc_ng


# Russia / Ukraine / EU pipeline-gas proposal: secondary reporting only.
# The initial 2026-11-02 WSJ story is a historical baseline, not a new delivery.
import xml.etree.ElementTree as _ru_gas_xml_v34
import email.utils as _ru_gas_dates_v34

RU_GAS_BASELINE_V34 = dt.datetime(2026, 11, 2, 5, 30, tzinfo=dt.timezone.utc)
RU_GAS_BASELINE_EU_LAW_V34 = "https://eur-lex.europa.eu/eli/reg/2026/261/oj"
RU_GAS_GTSOU_V34 = "https://tsoua.com/en/news/"
RU_GAS_ENTSOG_V34 = "https://transparency.entsog.eu/"
_RU_GAS_PREVIOUS_RUN_V34 = core.run
RU_GAS_QUERIES_V34 = (
    '"Russian gas" "Ukraine" Europe transit agreement approved signed when:3d',
    '"Russian gas" "Ukraine" "European Commission" imports decision when:3d',
    '"Gazprom" "Ukraine" "Europe" gas flows resume when:3d',
)
RU_GAS_OUTLETS_V34 = {
    "reuters": "로이터",
    "bloomberg": "블룸버그",
    "financial times": "파이낸셜타임스",
    "the wall street journal": "월스트리트저널",
    "associated press": "AP통신",
    "ap news": "AP통신",
    "bbc": "BBC",
}
RU_GAS_STAGES_V34 = {
    "eu_permission_report": "EU 러시아산 가스 수입 허용·규정 변경 보도",
    "ukraine_permission_report": "우크라이나의 러시아산 가스 통과 승인 보도",
    "commercial_agreement_report": "러시아·우크라이나 경유 가스 계약 체결 보도",
    "physical_flow_report": "우크라이나 경유 러시아산 가스의 실제 유입 재개 보도",
}
RU_GAS_STAGE_PATTERNS_V34 = {
    "eu_permission_report": (
        r"\beu (?:approves|authorizes|allows|lifts|suspends)\b",
        r"\beuropean (?:commission|union) (?:approves|authorizes|allows|suspends)\b",
        r"\bbrussels (?:approves|authorizes|clears)\b",
    ),
    "ukraine_permission_report": (
        r"\bukraine (?:agrees|approves|authorizes|allows)\b",
        r"\bkyiv (?:agrees|approves|authorizes|allows)\b",
    ),
    "commercial_agreement_report": (
        r"\b(?:signs|signed|concludes|concluded) (?:a |the )?(?:new )?(?:gas |transit |supply )?(?:deal|agreement|contract)\b",
        r"\b(?:gas |transit )?(?:deal|agreement|contract) (?:signed|concluded)\b",
    ),
    "physical_flow_report": (
        r"\brussian gas (?:flows|deliveries|shipments) (?:resume|resumed|restart|restarted|begin|began)\b",
        r"\b(?:flows|shipments|deliveries) of russian gas (?:resume|resumed|restart|restarted|begin|began)\b",
        r"\b(?:gas|pipeline) (?:supply|transit|flows) (?:resume|resumed|restart|restarted|begin|began)\b",
    ),
}
RU_GAS_MODAL_REJECT_V34 = (
    r"\b(?:may|might|could|would|consider|considering|proposal|proposes|plans|planned|"
    r"possible|possibility|pushes|seeks|seeking|wants|aims|expects|reportedly)\b"
)


def _russia_gas_news_url_v34(query: str) -> str:
    return "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"}
    )


def _russia_gas_stage_v34(title: str) -> str | None:
    raw = core.normalize_text(title)
    if not (
        ("russia" in raw or "russian" in raw or "gazprom" in raw)
        and ("gas" in raw or "pipeline" in raw)
        and ("ukraine" in raw or "ukrainian" in raw or "kyiv" in raw)
        and ("europe" in raw or "eu" in raw or "brussels" in raw)
    ):
        return None
    # A proposal is not an EU waiver, a signed sale or measured physical flow.
    if re.search(RU_GAS_MODAL_REJECT_V34, raw):
        return None
    # Second-hand reports citing WSJ are not independent corroboration.
    if re.search(r"\b(?:wsj reports|according to wsj|wall street journal reports|citing wsj)\b", raw):
        return None
    for stage in (
        "physical_flow_report",
        "commercial_agreement_report",
        "eu_permission_report",
        "ukraine_permission_report",
    ):
        if any(re.search(pat, raw) for pat in RU_GAS_STAGE_PATTERNS_V34[stage]):
            return stage
    return None


def _russia_gas_parse_feed_v34(raw: bytes, now: dt.datetime) -> list[dict]:
    root = _ru_gas_xml_v34.fromstring(raw)
    if root.tag != "rss" or root.find("channel") is None:
        raise RuntimeError("Google 뉴스 RSS가 아닌 응답 · 검증 차단")
    out = []
    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        source = (item.findtext("source") or "").strip()
        published_raw = (item.findtext("pubDate") or "").strip()
        link = (item.findtext("link") or "").strip()
        outlet = RU_GAS_OUTLETS_V34.get(core.normalize_text(source))
        stage = _russia_gas_stage_v34(title)
        if outlet is None or stage is None or not link.startswith("https://news.google.com/"):
            continue
        try:
            published = _ru_gas_dates_v34.parsedate_to_datetime(published_raw)
        except (TypeError, ValueError):
            continue
        if published.tzinfo is None:
            continue
        published = published.astimezone(dt.timezone.utc)
        if not (RU_GAS_BASELINE_V34 < published <= now + dt.timedelta(minutes=10)):
            continue
        if now - published > dt.timedelta(hours=72):
            continue
        out.append({
            "stage": stage, "publisher": outlet,
            "publisher_key": core.normalize_text(source),
            "title": title, "url": link,
            "published": published.isoformat(timespec="seconds"),
            "published_epoch": published.timestamp(),
        })
    return out


def _russia_gas_select_v34(items: list[dict], state: dict, now: dt.datetime) -> dict | None:
    by_stage: dict[str, list[dict]] = {}
    seen = set()
    for row in items:
        key = (row["stage"], row["publisher_key"], core.normalize_text(row["title"]))
        if key in seen:
            continue
        seen.add(key)
        by_stage.setdefault(row["stage"], []).append(row)
    candidates = []
    existing = set(map(str, state.get("alerted_event_ids", [])))
    for stage, rows in by_stage.items():
        unique_publishers = {x["publisher_key"] for x in rows}
        if len(unique_publishers) < 2:
            continue
        latest = max(row["published_epoch"] for row in rows)
        aligned = [row for row in rows if latest - row["published_epoch"] <= 48 * 3600]
        if len({row["publisher_key"] for row in aligned}) < 2:
            continue
        # Same reported milestone in one calendar month cannot be resent
        # merely because RSS republishes yesterday's headline today.
        event_month = dt.datetime.fromtimestamp(latest, dt.timezone.utc).strftime("%Y-%m")
        event_id = f"ru_ua_eu_gas:{stage}:{event_month}"
        if event_id in existing:
            continue
        candidates.append((latest, stage, event_id, aligned))
    if not candidates:
        return None
    _, stage, event_id, rows = sorted(candidates, reverse=True)[0]
    return {"event_id": event_id, "stage": stage,
            "evidence": sorted(rows, key=lambda x: x["published_epoch"], reverse=True)[:3]}


def _russia_gas_fetch_v34(now: dt.datetime, state: dict) -> tuple[dict | None, list[str]]:
    # Bounded independent requests. RSS publishers corroborate a *reported*
    # development; they never establish legal authority or actual pipeline data.
    news, errors = [], []
    for query in RU_GAS_QUERIES_V34:
        try:
            payload = core.fetch_bytes(_russia_gas_news_url_v34(query), timeout=5, attempts=1)
            news.extend(_russia_gas_parse_feed_v34(payload, now))
        except Exception as exc:
            errors.append(f"{type(exc).__name__}:{str(exc)[:105]}")
    return _russia_gas_select_v34(news, state, now), errors


def _russia_gas_alert_v34(event: dict, now: dt.datetime) -> tuple[str, str, dict]:
    label = RU_GAS_STAGES_V34[event["stage"]]
    title = "러시아산 가스 우크라이나 경유·유럽 공급 후속 변화"
    lines = [
        f"{now.astimezone(core.KST):%Y-%m-%d %H:%M} KST", "",
        "<b>[러시아·우크라이나·EU 가스 협상]</b>",
        f"• 새 보도 단계: {label}",
        "• 확인 수준: 서로 다른 신뢰 매체의 뉴스 제목 교차 확인 · 원문 본문 및 공식 결정 별도 확인 전",
        "• 기존 11월 2일 미국 중개업체 구상과 새로운 승인·계약·실물 공급을 구분",
        "", "<b>[출처]</b>",
    ]
    for row in event["evidence"]:
        url = html.escape(row["url"], quote=True)
        lines.append(
            f'• {html.escape(row["publisher"], quote=True)} · '
            f'{row["published"][:10]} 게시 · <a href="{url}">보도 링크(뉴스 경유)</a>'
        )
    lines.extend([
        "", "<b>[법적·실물 검증]</b>",
        "• EU 규정 2026/261은 러시아에서 직접·간접 수입되는 가스를 제한하며 중개업체 변경만으로 법적 승인이 되지 않음",
        "• EU 법 개정·허가, 우크라이나의 통과 계약·운영상 승인, 실제 가스 유량은 각각 별도 확인",
        "• 현재 가스관 공급이 재개됐거나 수입대금이 지급됐다는 확정 판정이 아님",
        "", "<b>[다음 확인]</b>",
        "• EU 법령·집행위원회 결정 → 우크라이나 수송운영사 발표 → ENTSOG 국경 수송량 → TTF 및 유럽 저장률",
        "", "<b>[공식 확인처]</b>",
        f'• <a href="{RU_GAS_BASELINE_EU_LAW_V34}">EU 규정 2026/261</a>'
        f' · <a href="{RU_GAS_GTSOU_V34}">우크라이나 가스 수송운영사</a>'
        f' · <a href="{RU_GAS_ENTSOG_V34}">유럽 가스망 운송자료</a>',
    ])
    body = "\n".join(lines)
    if len(body) > 3100:
        raise RuntimeError("러시아 가스 보도 단계 메시지가 너무 길어 송출 보류")
    return title, body, {
        "kind": "ru_ua_eu_gas", "event_id": event["event_id"],
        "stage": event["stage"], "status": "media_headline_corroborated_only",
        "not_eu_authorization": True, "not_verified_flow": True,
        "links": [x["url"] for x in event["evidence"]],
    }


def _russia_gas_append_status_v34(message: str) -> None:
    if core.SUMMARY_PATH.exists():
        with core.SUMMARY_PATH.open("a", encoding="utf-8") as f:
            f.write("\n- 러시아 가스 후속 감시: " + message + "\n")


def _russia_gas_run_v34(setup_test: bool) -> int:
    if setup_test:
        return _RU_GAS_PREVIOUS_RUN_V34(setup_test)
    now = core.now_utc()
    baseline_state = core.load_state()
    event, errors = _russia_gas_fetch_v34(now, baseline_state)
    # Always run pre-existing CFTC and LNG paths before merging new evidence.
    original_result = _RU_GAS_PREVIOUS_RUN_V34(False)
    if event is None:
        _russia_gas_append_status_v34(
            "원천 조회 " + ("일부 오류(" + str(len(errors)) + ")" if errors else "완료")
            + " · 독립 매체 2곳이 확인한 신규 단계 없음"
        )
        return original_result
    if original_result != 0:
        # Keep source failure visible in Actions even if an independent,
        # strongly corroborated Russia-gas news update can be delivered.
        old_summary = core.SUMMARY_PATH.read_text(encoding="utf-8") if core.SUMMARY_PATH.exists() else ""
        old_summary += "\nLNG_SOURCE_INCOMPLETE=true\n"
        core.clean_outputs()
        pending = dict(baseline_state)
    else:
        if not core.PENDING_STATE_PATH.exists():
            raise RuntimeError("기존 LNG·CFTC 상태 검증 실패 · 후속 보도 병합 차단")
        old_summary = core.SUMMARY_PATH.read_text(encoding="utf-8") if core.SUMMARY_PATH.exists() else ""
        pending = json.loads(core.PENDING_STATE_PATH.read_text(encoding="utf-8"))
    seen = list(map(str, pending.get("alerted_event_ids", [])))
    if event["event_id"] in seen:
        return original_result
    old_title = core.TITLE_PATH.read_text(encoding="utf-8").strip() if core.BODY_PATH.exists() else ""
    old_body = core.BODY_PATH.read_text(encoding="utf-8").strip() if core.BODY_PATH.exists() else ""
    old_meta = (json.loads(core.ALERT_JSON_PATH.read_text(encoding="utf-8"))
                if old_body and core.ALERT_JSON_PATH.exists() else {})
    title, body, meta = _russia_gas_alert_v34(event, now)
    if old_body:
        title = old_title
        body = old_body + "\n\n" + body
        meta = {**old_meta, "ru_ua_eu_gas": meta}
    if len(body) > 16000:
        raise RuntimeError("LNG·CFTC·러시아 가스 동시 알림 본문이 길어 송출 보류")
    core.write_alert(title, body, meta)
    pending["alerted_event_ids"] = (seen + [event["event_id"]])[-400:]
    pending["last_alert_at_kst"] = now.astimezone(core.KST).isoformat(timespec="seconds")
    core.PENDING_STATE_PATH.write_text(
        json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    core.SUMMARY_PATH.write_text(
        old_summary.rstrip() + "\n- 러시아 가스 신규 단계: " + event["event_id"] +
        "\n- Telegram 미전송 · 전송 확인 후 기존 finalizer가 상태 갱신\n", encoding="utf-8"
    )
    print(f"russia_gas_new_stage=true event_id={event['event_id']} "
          "telegram_sent=false state_saved=false", flush=True)
    return 0


core.run = _russia_gas_run_v34


# Display-only interpretation: preserve the verified input values, signal gates,
# state, sources, collection budget and the dedicated Telegram route.
_PLAIN_PREV_BUILD_V34 = core.build_regular_alert


def _plain_market_explanation_v34(quotes, new_signals, cleared_signals):
    """Explain actual directions, not a guessed cause or a fixed old snapshot."""
    signals = set(new_signals) | set(cleared_signals)
    prices = {}
    for key, name in (("brent", "브렌트유"), ("jkm", "아시아 LNG"), ("ttf", "유럽 가스")):
        quote = quotes.get(key)
        if quote is None:
            continue
        pct = float(quote.change_pct)
        if not (-100 < pct < 10000):
            continue
        date = re.search(r"기준일=(\d{4}-\d{2}-\d{2})", str(quote.source_note))
        if not date:
            continue
        prices[key] = (name, pct, date.group(1))

    def direction(key):
        return ("상승" if prices[key][1] > 0 else "하락" if prices[key][1] < 0 else "보합")

    active_price = {key for key in ("brent", "jkm", "ttf")
                    if any(s.startswith(key + "_") for s in signals)}
    active_rates = any(s.startswith(("bund10_", "us10_")) for s in signals)
    active_storage = any("storage_" in s for s in signals)
    different = (any(pct > 0 for _, pct, _ in prices.values())
                 and any(pct < 0 for _, pct, _ in prices.values()))
    if active_price and different:
        verdict = "가격 방향 엇갈림 · 공급 정상화 확인 전"
    elif active_price and prices:
        relevant = [prices[k][1] for k in active_price if k in prices]
        if relevant and all(p < 0 for p in relevant):
            verdict = "에너지 가격 하락 신호 · 공급 회복 확인 전"
        elif relevant and all(p > 0 for p in relevant):
            verdict = "에너지 가격 상승 신호 · 추가 공급 차질 확인 전"
        else:
            verdict = "가격 임계조건 변화 · 실물 공급은 별도 확인"
    elif active_storage:
        verdict = "유럽 가스 저장률 감시 기준 변화"
    elif active_rates:
        verdict = "장기금리 감시 기준 변화 · 원인 분리 필요"
    else:
        verdict = "시장 감시 조건 변화 · 공급·정책 확정 사건과 구분"

    changes = []
    for key, (name, pct, date) in prices.items():
        changes.append(f"{name} {direction(key)}({pct:+.2f}%, {date})")
    evidence_line = " · ".join(changes)
    if len({value[2] for value in prices.values()}) > 1:
        evidence_line += " · 서로 다른 기준일의 개별 변화"

    korea = []
    investment = []
    if "brent" in prices:
        d = prices["brent"][1]
        if d < 0:
            korea.append("원유가 싸지면 원유 수입비·휘발유·경유 원가 부담이 줄 수 있습니다. 환율·정제마진·재고 시차에 따라 실제 효과는 달라집니다.")
            investment.append("항공·운송은 연료비 절감 가능, 원유 생산자는 판매가격 하락 부담. 정유사는 제품가격과 정제마진·재고손익을 따로 봅니다.")
        elif d > 0:
            korea.append("원유가 비싸지면 수입비·휘발유·경유 원가 부담이 커질 수 있습니다. 환율·정제마진·재고 시차도 확인해야 합니다.")
            investment.append("항공·운송은 연료비 상승 부담, 원유 생산자는 판매가격 상승 기회. 정유사는 정제마진·재고손익을 따로 봅니다.")
    if "jkm" in prices and prices["jkm"][1] != 0:
        if prices["jkm"][1] < 0:
            korea.append("아시아 LNG 추종가격 하락은 새 현물 구매비에 완화 신호입니다. 실제 계약·도입비 및 전기·가스 요금 하락은 아직 확인되지 않았습니다.")
            investment.append("가스발전·가스 수입업체는 실제 도입 원가 하락 시 비용 부담이 줄 수 있으나 판매요금·연료비 정산에 따라 이익 효과가 달라집니다.")
        else:
            korea.append("아시아 LNG 추종가격 상승은 새 현물 구매비 부담 신호입니다. 실제 계약·도입비 및 전기·가스 요금 상승은 별도 확인입니다.")
            investment.append("가스발전·가스 수입업체는 실제 도입 원가 상승 시 비용 부담이 커질 수 있으나 판매요금·연료비 정산에 따라 이익 효과가 달라집니다.")
    if "ttf" in prices and prices["ttf"][1] != 0:
        if prices["ttf"][1] > 0:
            korea.append("유럽 가스값 상승은 유럽이 더 비싸게 LNG 화물을 확보할 유인을 높일 수 있어 한국·일본과의 조달 경쟁 부담이 남습니다.")
        else:
            korea.append("유럽 가스값 하락이 지속되면 유럽의 비싼 LNG 화물 확보 경쟁이 완화될 수 있습니다. 실제 수입·재고를 함께 확인해야 합니다.")
    if "brent" in prices and prices["brent"][1] != 0:
        korea.append("유가 연동 LNG 장기계약은 유가 변화가 수개월 뒤 반영될 수 있으며 현물·가스 연동 계약과 구분합니다.")

    storage = quotes.get("eu_storage")
    if storage is not None:
        try:
            data = json.loads(storage.source_note)
            level = float(data["eu_pct"])
            date = dt.date.fromisoformat(str(data["date"]))
            if 0 <= level <= 100 and level < 70:
                korea.append(f"유럽 저장률 {level:.2f}%(공식 게시 {date})로 감시선 70% 미만입니다. 겨울 한파나 선적 차질 시 가격이 다시 오를 위험이 있습니다.")
        except (ValueError, TypeError, KeyError):
            pass
    else:
        korea.append("유럽 가스 저장률 최신 검증값이 없어 재고 회복 여부는 판단하지 않습니다.")

    rate_changes = []
    for key, name in (("bund10", "독일 10년"), ("us10", "미국 10년")):
        quote = quotes.get(key)
        if quote is None:
            continue
        # The existing official-bond Quote stores hundredths of a percentage
        # point, so a difference of one quote unit equals one basis point.
        basis = re.search(r"basis_date=(\d{4}-\d{2}-\d{2})", str(quote.source_note))
        prev = re.search(r"previous_date=(\d{4}-\d{2}-\d{2})", str(quote.source_note))
        if not basis or not prev:
            continue
        bp = float(quote.price) - float(quote.previous_close)
        if not (-1000 < bp < 1000):
            continue
        rate_changes.append((key, name, bp, basis.group(1), prev.group(1)))
    if rate_changes:
        line = " · ".join(f"{name} {bp:+.1f}bp({prior}→{date})"
                          for _, name, bp, date, prior in rate_changes)
        us = next((r for r in rate_changes if r[0] == "us10"), None)
        de = next((r for r in rate_changes if r[0] == "bund10"), None)
        if us and us[2] > 0:
            line += " — 미국 장기금리 상승은 성장주 가치와 자금조달에 부담이므로 에너지 가격 움직임만으로 증시 호재를 단정하지 않습니다."
        elif us and us[2] < 0:
            line += " — 미국 장기금리 하락은 성장주 가치 부담을 덜 수 있으나 주가 상승을 보장하지 않습니다."
        elif de and de[2] > 0:
            line += " — 유럽 장기금리 상승은 자금조달과 성장주 가치에 부담 요인입니다."
        else:
            line += " — 금리 방향만으로 에너지 영향이나 주가 방향을 확정하지 않습니다."
        if de and us and (de[3], de[4]) != (us[3], us[4]):
            line += " 양국 기준기간이 달라 상대 상승폭으로 직접 비교하지 않습니다."
        investment.append(line)
    else:
        investment.append("검증된 금리 비교값이 없어 주식 가치에 미치는 금리 효과는 판단 보류합니다.")
    investment.append("에너지 가격이 지속 하락하면 물가 압력이 줄 수 있지만 당일 움직임만으로 금리 인하나 주가 상승을 확정할 수 없습니다.")
    if active_storage:
        investment.append("저장률 경보는 남은 재고의 수준을 뜻하며 실제 선적 증가·공급 정상화나 법적 의무 위반을 확정하는 신호가 아닙니다.")
    if not korea:
        korea.append("이번 신호는 시장 감시 조건 변화입니다. 실물 수입량·계약가격·실제 도입비 확인 전 원가 개선이나 악화를 확정하지 않습니다.")
    return verdict, evidence_line, korea, investment


def _plain_news_effect_v34(groups):
    """Add specific, conditional business pathways only for relevant categories."""
    categories = {str(g.get("category") or "") for g in groups}
    effects = []
    if categories & {"qatar_supply", "hormuz_shipping", "korea_supply", "asia_procurement"}:
        effects.append("선적·통항 변화가 실제 한국 도착량과 현물 구매비를 바꾸는지 봅니다. 운송 사건·계약 발표 자체가 실제 물량 증감은 아닙니다.")
    if "europe_storage" in categories:
        effects.append("유럽이 겨울용 재고를 보충해야 하면 아시아와 LNG 구매 경쟁이 심해질 수 있습니다. 실제 저장률·수입량이 판단 기준입니다.")
    if categories & {"alaska_lng", ALASKA_CATEGORY}:
        effects.append("알래스카 사업은 장기 대체공급과 건설 발주 시기를 바꿀 수 있습니다. 자금조달·장기 구매계약·최종 투자결정·실제 발주 전에는 공급 증가나 조선·강관 수주를 확정하지 않습니다.")
    if ASIA_DEMAND_CATEGORY in categories:
        effects.append("가스가 너무 비싸면 발전소 가동이나 LNG 구매를 줄이고 다른 연료를 택할 수 있습니다. 실제 수요 감소는 소비·수입량으로 확인합니다.")
    if "refined_fuel_supply" in categories:
        effects.append("원유가격과 경유·항공유 가격은 다릅니다. 정제품 재고·정유 가동·정제마진이 실제 운송비와 정유사 이익을 결정합니다.")
    if "power_equipment_supply" in categories:
        effects.append("가스터빈·변압기 납기가 길면 발전·데이터센터 준공이 늦어질 수 있습니다. 대체 공급업체의 이익은 실제 발주·납품으로 확인합니다.")
    if "marine_lng_fuel_demand" in categories:
        effects.append("LNG 연료추진선 발주는 운반선 발주와 다릅니다. 실제 조선소·엔진·연료공급장치 수주와 인도가 이익으로 연결되는 조건입니다.")
    if "europe_rates" in categories:
        effects.append("가스값뿐 아니라 물가·재정 위험이 유럽 금리를 움직입니다. 금리 상승은 기업 조달비와 성장주 가치에 부담이 될 수 있습니다.")
    return effects


def _plain_bullets_v34(lines):
    return "\n".join("• " + html.escape(line) for line in lines)


def _plain_render_v34(title, body, metadata, groups, quotes, new_signals, cleared_signals):
    # The legacy v11 renderer HTML-escapes already formatted bond values.
    # Repair only its trusted numeric bold tags; do not unescape arbitrary
    # source/article HTML, URLs or other user-visible strings.
    body = re.sub(r"&lt;b&gt;(\d+(?:\.\d+)?%)&lt;/b&gt;", r"<b>\1</b>", body)
    signals = set(new_signals) | set(cleared_signals)
    if not signals and not groups:
        return title, body, metadata
    verdict, evidence, korea, investment = _plain_market_explanation_v34(
        quotes, new_signals, cleared_signals)
    no_news = not groups
    generic = "<b>한눈에</b>" in body and "<b>무엇이 바뀌었나</b>" in body
    if generic and no_news and signals:
        body = re.sub(r"(?m)^• <b>판정</b>  [^\n]*$",
                      lambda _: "• <b>판정</b>  " + html.escape(verdict), body, count=1)
        body = body.replace("• 공급·운송 관련 새 확정 뉴스 없음",
                            "• 이번 발송은 가격·금리·저장률 등 시장 신호입니다. 수집·검증된 신규 공급·운송 사건은 없습니다.", 1)
        replacements = {
            "한국 영향": korea,
            "투자 포인트": investment,
            "다음 확인": ["카타르 실제 LNG 선적·호르무즈 통항량·유럽 저장률 → 아시아 LNG와 유럽 가스 가격 → 한국 실제 도입비·원화 환율 → 물가·국채금리 순으로 확인합니다."],
        }
        for heading, values in replacements.items():
            # The base sections are a single paragraph separated by blank lines.
            pattern = r"(<b>" + re.escape(heading) + r"</b>\n).*?(?=\n\n|\Z)"
            body = re.sub(pattern, lambda m: m.group(1) + _plain_bullets_v34(values),
                          body, count=1, flags=re.S)
        body = re.sub(r"(?m)^<b>핵심 한 줄</b>  [^\n]*$",
                      lambda _: "<b>핵심 한 줄</b>  " + html.escape(
                          verdict + " — 가격·금리 변화와 실제 공급·기업 이익은 별개입니다."), body, count=1)
        if evidence:
            body = body.replace("<b>한눈에</b>\n", "<b>한눈에</b>\n"
                + "• " + html.escape(evidence) + "\n", 1)
    elif no_news and signals:
        # Specialized EU storage/rate templates keep their verified facts and
        # conditions. Add only a concise plain-language lead.
        lead = ["<b>쉽게 보면</b>", "• " + html.escape(verdict)]
        if evidence:
            lead.append("• " + html.escape(evidence))
        lead.extend("• " + html.escape(line) for line in korea[:2])
        if investment:
            lead.append("• " + html.escape(investment[-2] if len(investment) > 1 else investment[0]))
        body = "\n".join(lead) + "\n\n" + body
    elif groups:
        # Existing event-specific evidence, actual stages and numerical
        # details are kept. Add pathways only where the category supports them.
        effects = _plain_news_effect_v34(groups)
        if effects:
            lead = "<b>그래서 무엇이 달라지나</b>\n" + _plain_bullets_v34(effects)
            if evidence:
                lead += "\n• " + html.escape(evidence)
            body = lead + "\n\n" + body

    metadata["plain_explanation_v34"] = {
        "display_only": True,
        "quote_direction": "individual verified quotes with own observation dates",
        "no_supply_claim_from_price": True,
        "conditional_cost_and_profit": True,
        "bond_comparison": "official individual basis/previous dates; no mixed-period spread",
    }
    return title, body, metadata


def _build_plain_regular_v34(groups, quotes, new_signals, cleared_signals):
    title, body, metadata = _PLAIN_PREV_BUILD_V34(groups, quotes, new_signals, cleared_signals)
    return _plain_render_v34(title, body, metadata, groups, quotes, new_signals, cleared_signals)


def _self_validate_plain_explanation_v34():
    # Offline fixture reproduces the user's November 30 message only. The
    # sample values never enter the collector, live signals or state file.
    def q(key, price, previous, note):
        return core.Quote(key=key, symbol=key, label=key, unit="",
            price=price, previous_close=previous,
            change_pct=(price / previous - 1) * 100, timestamp_epoch=0,
            timestamp_utc="", age_minutes=0, source_note=note)
    quotes = {
        "brent": q("brent", 89.34, 95.44, "기준일=2026-11-30"),
        "jkm": q("jkm", 27.17, 28.07, "기준일=2026-11-30"),
        "ttf": q("ttf", 84.48, 83.01, "기준일=2026-11-30"),
        "bund10": q("bund10", 326, 329, "basis_date=2026-11-30; previous_date=2026-11-27"),
        "us10": q("us10", 494, 485, "basis_date=2026-11-27; previous_date=2026-11-25"),
    }
    body = (
        "<b>한눈에</b>\n• <b>판정</b>  새로운 LNG 수급·정책 변화 확인\n\n"
        "<b>무엇이 바뀌었나</b>\n• 공급·운송 관련 새 확정 뉴스 없음\n\n"
        "<b>가격 신호</b>\n• 브렌트 89.34 · JKM 27.17 · TTF 84.48\n"
        "• 독일 10년 &lt;b&gt;3.260%&lt;/b&gt;\n• 미국 10년 &lt;b&gt;4.940%&lt;/b&gt;\n"
        '<a href="https://example.com/?a=1&amp;b=2">원문</a>\n\n'
        "<b>한국 영향</b>\n• 이전 설명\n\n<b>투자 포인트</b>\n• 이전 설명\n\n"
        "<b>다음 확인</b>\n• 이전 설명\n\n<b>핵심 한 줄</b>  이전 설명"
    )
    _, rendered, meta = _plain_render_v34("fixture", body, {}, [], quotes, {"brent_down_5"}, set())
    for expected in ("가격 방향 엇갈림", "브렌트유 하락", "아시아 LNG 하락", "유럽 가스 상승",
                     "실제 계약·도입비", "수개월 뒤", "미국 10년 +9.0bp",
                     "양국 기준기간이 달라", "<b>3.260%</b>", "<b>4.940%</b>",
                     "89.34 · JKM 27.17 · TTF 84.48", 'href="https://example.com/?a=1&amp;b=2"'):
        assert expected in rendered, expected
    assert "새로운 LNG 수급·정책 변화 확인" not in rendered
    assert "이전 설명" not in rendered
    assert "&lt;b&gt;" not in rendered
    assert meta["plain_explanation_v34"]["display_only"]

    up = {"brent": q("brent", 106, 100, "기준일=2026-12-01")}
    verdict, _, korea, investment = _plain_market_explanation_v34(up, {"brent_up_5"}, set())
    assert "가격 상승" in verdict and any("부담이 커질" in line for line in korea)
    assert not any("미국 장기금리 상승" in line for line in investment)
    down = {"jkm": q("jkm", 25, 28, "기준일=2026-12-01")}
    verdict, _, _, _ = _plain_market_explanation_v34(down, {"jkm_down_5"}, set())
    assert "가격 하락" in verdict
    assert "장기금리" in _plain_market_explanation_v34({}, {"us10_above_500"}, set())[0]
    assert "저장률" in _plain_market_explanation_v34({}, {"eu_storage_below_70"}, set())[0]
    assert "실제 발주" in " ".join(_plain_news_effect_v34([{"category": ALASKA_CATEGORY}]))
    assert _plain_render_v34("fixture", "body", {}, [], {}, set(), set())[1] == "body"
    print("lng_plain_explanation_validation=true mixed/up/down/rates/storage/news/no-event", flush=True)


_self_validate_plain_explanation_v34()
core.build_regular_alert = _build_plain_regular_v34


# Compact mobile view for market-only alerts. The existing collectors, events,
# thresholds, pending state and Telegram sender are deliberately unchanged.
_MOBILE_PREV_BUILD_V34 = core.build_regular_alert
_MOBILE_PRICE_NAMES_V34 = {
    "ttf": "유럽 가스(TTF 추종)",
    "jkm": "아시아 LNG(JKM 추종)",
    "brent": "브렌트유",
}


def _mobile_signal_v34(signal, cleared=False):
    m = re.fullmatch(r"(ttf|jkm|brent)_above_(\d+)", signal)
    if m:
        key, level = m.groups()
        unit = {"ttf": "유로/MWh", "jkm": "달러/MMBtu", "brent": "달러/배럴"}[key]
        return f"{_MOBILE_PRICE_NAMES_V34[key]} {level}{unit} 이상 경보 " + ("해제" if cleared else "진입")
    m = re.fullmatch(r"(ttf|jkm|brent)_(up|down)_(\d+)", signal)
    if m:
        key, direction, level = m.groups()
        word = "상승" if direction == "up" else "하락"
        return f"{_MOBILE_PRICE_NAMES_V34[key]} {level}% {word} 경보 " + ("해제" if cleared else "진입")
    return core.signal_label(signal, cleared=cleared)


def _mobile_note_field_v34(quote, key):
    match = re.search(re.escape(key) + r"=(\d{4}-\d{2}-\d{2})", str(quote.source_note))
    return match.group(1) if match else ""


def _mobile_link_v34(url, label):
    return f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'


def _mobile_quote_v34(key, q):
    date = _mobile_note_field_v34(q, "기준일")
    if not date:
        return None
    seen = dt.datetime.fromtimestamp(q.timestamp_epoch, core.UTC).astimezone(core.KST)
    unit = {"ttf": "유로/MWh", "jkm": "달러/MMBtu", "brent": "달러/배럴"}[key]
    line = (f"• <b>{_MOBILE_PRICE_NAMES_V34[key]}</b>  {q.previous_close:,.2f} → "
            f"<b>{q.price:,.2f}{unit} ({q.change_pct:+.2f}%)</b>")
    if key == "brent":
        prior = _mobile_note_field_v34(q, "직전거래일")
        if not prior:
            return None
        # Both Yahoo endpoints can agree on an unfinished daily candle.
        # The collector is preserved; do not promise final settlement.
        detail = f"  {prior} 종가 → {date} 일봉 조회값 · 확정 종가 여부 미확인"
        url = "https://finance.yahoo.com/quote/BZ%3DF/history/"
        source = "야후 파이낸스"
    else:
        detail = f"  기준 {date} · 이전 공개값 대비"
        url = TE_TTF_KO_DETAIL_V34 if key == "ttf" else TE_JKM_KO_DETAIL_V34
        source = "Trading Economics"
        detail += " · ICE 공식 결제값 아님" if key == "ttf" else " · Platts 공식 평가값 아님"
    detail += f"\n  조회 {seen:%Y-%m-%d %H:%M} KST · " + _mobile_link_v34(url, source)
    return [line, detail]


def _mobile_bond_v34(key, q):
    basis = _mobile_note_field_v34(q, "basis_date")
    previous = _mobile_note_field_v34(q, "previous_date")
    aug = re.search(r"(?<![a-z_])aug4=([0-9.]+)", str(q.source_note))
    if not basis or not previous or not aug:
        return None
    name = "독일 10년" if key == "bund10" else "미국 10년"
    source = "분데스방크" if key == "bund10" else "미 재무부"
    url = _bonds_v20.BUNDESBANK_10Y_CSV if key == "bund10" else _bonds_v20.UST_XML_2026
    bp = q.price - q.previous_close
    baseline = float(aug.group(1))
    since = (q.price / 100 - baseline) * 100
    return [
        f"• <b>{name}</b>  {q.previous_close/100:.3f}% → <b>{q.price/100:.3f}% ({bp:+.1f}bp)</b>",
        f"  {previous} → {basis} · 8/4 {baseline:.3f}% 대비 {since:+.1f}bp",
        "  " + _mobile_link_v34(url, source),
    ]


def _mobile_market_body_v34(quotes, new_signals, cleared_signals, storage_special=False):
    signals = set(new_signals) | set(cleared_signals)
    keys = {k for k in _MOBILE_PRICE_NAMES_V34 if any(s.startswith(k + "_") for s in signals)}
    storage_signal = any("storage_" in s for s in signals)
    bond_signal = any(s.startswith(("bund10_", "us10_")) for s in signals)

    if keys == {"ttf"} and not storage_signal and not bond_signal:
        if any(s.startswith("ttf_above_") for s in cleared_signals) and not new_signals:
            verdict = "유럽 가스 가격 부담 완화"
        elif any(s.startswith(("ttf_above_", "ttf_up_")) for s in new_signals):
            verdict = "유럽 가스 가격 부담 확대"
        elif any(s.startswith("ttf_down_") for s in new_signals):
            verdict = "유럽 가스 가격 하락"
        else:
            verdict = "유럽 가스 가격 경보 변화"
    elif keys == {"jkm"} and not storage_signal and not bond_signal:
        verdict = "아시아 LNG 구매가격 경보 변화"
    elif keys == {"brent"} and not storage_signal and not bond_signal:
        verdict = "국제유가 경보 변화"
    elif storage_signal and not keys and not bond_signal:
        verdict = "유럽 가스 재고 경보 변화"
    elif bond_signal and not keys and not storage_signal:
        verdict = "독일·미국 장기금리 경보 변화"
    else:
        verdict = "가격·금리·재고 감시 조건 변화"

    rows = ["<b>■ 핵심 판단</b>", f"<b>{verdict}</b>"]
    for signal in sorted(new_signals):
        rows.append("• " + html.escape(_mobile_signal_v34(signal)))
    for signal in sorted(cleared_signals):
        rows.append("• " + html.escape(_mobile_signal_v34(signal, True)))
    # Show the triggering commodity first; the other prices are context.
    ordered = [k for k in _MOBILE_PRICE_NAMES_V34 if k in keys]
    ordered += [k for k in _MOBILE_PRICE_NAMES_V34 if k not in keys]
    for key in ordered:
        q = quotes.get(key)
        if q is not None:
            name = {"ttf": "유럽 가스", "jkm": "아시아 LNG", "brent": "브렌트유"}[key]
            unit = {"ttf": "유로/MWh", "jkm": "달러/MMBtu", "brent": "달러/배럴"}[key]
            rows.append(f"• {name}: {q.previous_close:,.2f} → <b>{q.price:,.2f}{unit} ({q.change_pct:+.2f}%)</b>")

    rows += ["", "<b>■ 그래서 무엇이 달라지나</b>"]
    ttf, jkm, brent = (quotes.get(k) for k in ("ttf", "jkm", "brent"))
    if ttf is not None and ttf.change_pct != 0:
        rows.append("• 유럽 가스: " + ("하락이 이어지면 아시아와 LNG 구매 경쟁이 줄 수 있습니다."
                   if ttf.change_pct < 0 else "상승이 이어지면 아시아와 LNG 구매 경쟁이 커질 수 있습니다."))
    if jkm is not None and jkm.change_pct != 0:
        rows.append("• 한국 LNG: " + ("새 현물 구매비 부담 완화 가능." if jkm.change_pct < 0 else "새 현물 구매비 부담 확대 가능.")
                    + " 실제 도입비·전기·가스 요금은 별도입니다.")
    if brent is not None and brent.change_pct != 0:
        rows.append("• 원유: " + ("수입 원가에 완화 요인." if brent.change_pct < 0 else "수입 원가에 상승 요인.")
                    + " 유가 연동 LNG 장기계약은 수개월 뒤 반영될 수 있습니다.")
    rows.append("• 신규 확정 공급·운송 사건은 없습니다. 이번 가격 변화의 직접 원인은 확인 전입니다.")

    rows += ["", "<b>■ 국내 경제·증시</b>"]
    if jkm is not None and jkm.change_pct != 0:
        rows.append("• 가스발전·수입업체: " + ("실제 도입비 하락 시 비용 부담 완화." if jkm.change_pct < 0 else "실제 도입비 상승 시 비용 부담 확대.")
                    + " 판매요금·정산에 따라 이익 효과가 달라집니다.")
    if brent is not None and brent.change_pct != 0:
        rows.append("• 항공·운송: " + ("연료비 절감 가능." if brent.change_pct < 0 else "이번 원유값은 연료비 절감 신호가 아닙니다.")
                    + " 원유 생산자는 반대 영향, 정유사는 정제마진·재고손익 확인.")
    us = quotes.get("us10")
    if us is not None:
        move = us.price - us.previous_close
        rows.append(f"• 성장주: 미국 10년 금리 {us.price/100:.3f}% ({move:+.1f}bp). "
                    + ("금리 상승은 주가 가치·조달비 부담." if move > 0 else
                       "금리 하락은 주가 가치·조달비 부담 완화 가능." if move < 0 else
                       "금리 비교값 보합."))
    rows.append("• 물가: 에너지값이 지속 하락하면 부담이 줄 수 있으나 금리 인하·주가 상승을 보장하지 않습니다.")

    rows += ["", "<b>■ 남은 위험·다음 확인</b>"]
    storage = quotes.get("eu_storage")
    storage_lines = []
    if storage is not None:
        data = json.loads(storage.source_note)
        eu = float(data["eu_pct"])
        storage_lines = [
            f"• EU {eu:.2f}% ({float(data['eu_twh']):,.2f}TWh)",
            f"  독일 {float(data['de_pct']):.2f}% · 네덜란드 {float(data['nl_pct']):.2f}%",
            f"  공식 게시 {html.escape(str(data['date']))} · " + _mobile_link_v34(GIE_STORAGE_HOME_V34, "GIE 저장률"),
        ]
        if eu < 70:
            rows.append(f"• 유럽 가스 저장률 {eu:.2f}% — 감시선 70%보다 {70-eu:.2f}%p 낮습니다.")
            rows.append("• 한파나 선적 차질이 겹치면 가격 재상승 위험. 공급 정상화는 아직 확인되지 않았습니다.")
        else:
            rows.append(f"• 유럽 저장률 {eu:.2f}% — 감시 기준 70% 이상. 실제 수급 정상화와는 별개입니다.")
    else:
        rows.append("• GIE 공식 저장률 조회 실패. 과거 수치로 대체하지 않습니다.")
    rows.append("• 카타르 LNG 선적·호르무즈 통항 → 유럽 재고·가스값 → 한국 실제 도입비·원화 환율 확인.")

    if storage_special:
        # Retain the specialized winter stress scenario, with its conditions.
        rows += ["", "<b>■ 유럽 겨울 위험 시나리오</b>",
                 "• 골드만삭스 150유로/MWh: 페르시아만 LNG 수출 평시의 25% 이하와 평균보다 표준편차 1만큼 추운 겨울이 겹칠 때의 조건부 전망.",
                 "  " + _mobile_link_v34("https://za.investing.com/news/stock-market-news/goldman-sees-upside-risks-to-european-gas-on-supply-weather-93CH-4489452", "전망 보도")]

    rows += ["", "<b>■ 수치 기준·출처</b>"]
    for key in ordered:
        q = quotes.get(key)
        if q is None:
            continue
        details = _mobile_quote_v34(key, q)
        if details is None:
            # Unexpected valid source schema: keep the original line rather
            # than silently omitting a number.
            rows.append("• " + html.escape(core.format_quote(q)))
        else:
            # Values already appear at the top. Repeat only the label/dates.
            rows += [f"• {_MOBILE_PRICE_NAMES_V34[key]}", details[1].lstrip()]
    fx = quotes.get("eurkrw")
    if fx is not None:
        rows.append(f"• ECB 유로·원화 {fx.price:,.2f}원/유로 · {html.escape(str(fx.source_note))} · "
                    + _mobile_link_v34(ECB_EURKRW_DAILY_V34, "ECB 환율"))
        if ttf is not None:
            rows.append(f"  유럽 가스 현재값 약 {ttf.price*fx.price:,.0f}원/MWh(위 기준환율 적용)")
    else:
        rows.append("• ECB 유로·원화 기준환율 검증값 없음.")
    rows.extend(storage_lines)
    for key in ("bund10", "us10"):
        q = quotes.get(key)
        if q is not None:
            details = _mobile_bond_v34(key, q)
            rows.extend(details if details is not None else ["• " + html.escape(core.format_quote(q))])
    if "bund10" in quotes and "us10" in quotes:
        de, us = quotes["bund10"], quotes["us10"]
        if any(_mobile_note_field_v34(de,k) != _mobile_note_field_v34(us,k)
               for k in ("basis_date","previous_date")):
            rows.append("• 양국 금리의 기준기간이 달라 상승폭을 직접 비교하지 않습니다.")
    for key, q in quotes.items():
        if key not in {*_MOBILE_PRICE_NAMES_V34, "eurkrw", "eu_storage", "bund10", "us10"}:
            rows.append("• " + html.escape(core.format_quote(q)))
    rows.append("• 기존 검증값만 사용. 가격 추종값은 실제 LNG 계약가격과 다릅니다.")
    return "\n".join(rows)


def _build_mobile_regular_v34(groups, quotes, new_signals, cleared_signals):
    title, body, metadata = _MOBILE_PREV_BUILD_V34(groups, quotes, new_signals, cleared_signals)
    if groups or not (new_signals or cleared_signals):
        # Do not delete the specialized news bodies or their verified evidence.
        return title, body, metadata
    generic = "<b>한눈에</b>" in body and "<b>가격 신호</b>" in body
    special = bool(metadata.get("europe_gas_storage_v34")) and "<b>[핵심 의미]</b>" in body
    if not generic and not special:
        return title, body, metadata
    # Keep any independent material appended to the generic v11 report,
    # e.g. official relative-rate notes from v19/v20, without changing them.
    suffix = ""
    if generic:
        match = re.search(r"(?m)^<b>핵심 한 줄</b>[^\n]*", body)
        if not match:
            return title, body, metadata
        suffix = body[match.end():].strip()
    compact = _mobile_market_body_v34(quotes, new_signals, cleared_signals, special)
    if suffix:
        compact += "\n\n" + suffix
    metadata["mobile_readability_v34"] = {
        "market_only": True, "trigger_first": True,
        "raw_verified_values_preserved": True, "provenance_links": True,
        "brent_candle_not_guaranteed_settlement": True,
        "unchanged_delivery_gate": True,
    }
    print("lng_mobile_readability=true trigger_first=true live_render=true", flush=True)
    return title, compact, metadata


def _self_validate_mobile_v34():
    # Regression case is supplied alert from 2026-12-07; never used as live data.
    def q(key, val, prev, note):
        stamp = dt.datetime(2026,12,7,12,47,tzinfo=core.UTC).timestamp()
        return core.Quote(key=key, symbol=key, label=key, unit="", price=val,
            previous_close=prev, change_pct=(val/prev-1)*100,
            timestamp_epoch=stamp, timestamp_utc="", age_minutes=0, source_note=note)
    quotes = {
        "brent": q("brent",92.11,91.63,"기준일=2026-12-07; 직전거래일=2026-12-04"),
        "jkm": q("jkm",26.81,26.98,"기준일=2026-12-07"),
        "ttf": q("ttf",76.40,80.21,"기준일=2026-12-07"),
        "bund10": q("bund10",322,324,"basis_date=2026-12-07; previous_date=2026-12-04; aug4=3.1600"),
        "us10": q("us10",508,507,"basis_date=2026-12-03; previous_date=2026-12-02; aug4=4.6300"),
        "eurkrw": q("eurkrw",1425.57,1425.57,"2026-12-04"),
        "eu_storage": q("eu_storage",61.33,61.33,json.dumps({"eu_pct":61.33,
            "eu_twh":694.50,"de_pct":47.95,"nl_pct":52.22,"date":"2026-12-06"})),
    }
    body = _mobile_market_body_v34(quotes,set(),{"ttf_above_80"})
    assert body.startswith("<b>■ 핵심 판단</b>\n<b>유럽 가스 가격 부담 완화</b>")
    assert body.index("80유로/MWh 이상 경보 해제") < body.index("브렌트유:")
    for part in ("80.21", "76.40", "26.98", "26.81", "91.63", "92.11",
                 "61.33", "694.50", "47.95", "52.22", "8.67%p", "3.220%", "5.080%",
                 "-2.0bp", "+1.0bp", "+45.0bp", "1,425.57", "2026-12-03",
                 "Platts 공식 평가값 아님", "ICE 공식 결제값 아님", "확정 종가 여부 미확인",
                 "연료비 절감 신호가 아닙니다", "신규 확정 공급·운송 사건은 없습니다"):
        assert part in body, part
    assert "유가 하락만으로" not in body
    assert body.count("<a href=") == 7
    assert len(body) < 3500
    assert "유럽 가스 가격 부담 확대" in _mobile_market_body_v34(quotes,{"ttf_above_80"},set())
    assert "150유로/MWh" in _mobile_market_body_v34(quotes,{"eu_storage_below_70"},set(),True)
    print("lng_mobile_readability_validation=true priority/values/dates/links/mixed_direction",flush=True)


_self_validate_mobile_v34()
core.build_regular_alert = _build_mobile_regular_v34


# Direction and contract identity guard for the existing LNG watch.
# No new workflow, recipient, state reset or notification threshold.
_DIRECTION_PREV_POLARITY_V34 = core.classify_polarity
_DIRECTION_PREV_GROUPS_V34 = core.confirmed_news_groups
_DIRECTION_PREV_BUILD_V34 = core.build_regular_alert
_DIRECTION_OLD_MOBILE_BODY_V34 = _mobile_market_body_v34
_ALASKA_KEYS_V34 = {"alaska_lng", ALASKA_CATEGORY}
_BRENT_MONTH_CODES_V34 = "FGHJKMNQUVXZ"


def _brent_contract_for_session_v34(day):
    """NYMEX BZ front delivery month; expire two months before delivery.

    December (February contract) ends on the penultimate London business day.
    If a source does not provide the named contract's same-date data, fail
    closed instead of substituting the next contract. The named contract, not
    the generic continuous ticker, determines both prices in the comparison.
    """
    import calendar
    month_end = dt.date(day.year, day.month, calendar.monthrange(day.year, day.month)[1])

    def london_business(d):
        if d.weekday() >= 5:
            return False
        # Relevant UK month-end bank holidays.
        if d.month in (5, 8) and d.weekday() == 0 and (d + dt.timedelta(days=7)).month != d.month:
            return False
        if d.month == 12 and d.day in (25, 26, 27, 28):
            christmas = dt.date(d.year, 12, 25)
            boxing = dt.date(d.year, 12, 26)
            observed = {christmas, boxing}
            if christmas.weekday() >= 5:
                observed.add(dt.date(d.year, 12, 27))
            if boxing.weekday() >= 5:
                observed.add(dt.date(d.year, 12, 28) if boxing.weekday() == 6 else dt.date(d.year, 12, 27))
            if d in observed:
                return False
        # Gregorian Easter; Good Friday and Easter Monday can coincide with month-end.
        y = d.year
        a,b,c = y%19,y//100,y%100
        h=(19*a+b-b//4-(b-(b+8)//25+1)//3+15)%30
        ll=(32+2*(b%4)+2*(c//4)-h-c%4)%7
        m=(a+11*h+22*ll)//451
        n=h+ll-7*m+114
        easter=dt.date(y,n//31,n%31+1)
        return d not in {easter-dt.timedelta(days=2),easter+dt.timedelta(days=1)}

    expiry = month_end
    while not london_business(expiry):
        expiry -= dt.timedelta(days=1)
    if day.month == 12:
        expiry -= dt.timedelta(days=1)
        while not london_business(expiry):
            expiry -= dt.timedelta(days=1)
    index = day.year*12 + day.month-1 + (3 if day > expiry else 2)
    year, month0 = divmod(index, 12)
    return f"BZ{_BRENT_MONTH_CODES_V34[month0]}{year%100:02d}.NYM", f"{year}-{month0+1:02d}"


def _brent_completed_session_limit_v34(now):
    ny = now.astimezone(ZoneInfo("America/New_York"))
    # Full NYMEX daily session ends 17:00 NY; allow a publication buffer.
    day = ny.date() if ny.time() >= dt.time(17,20) else ny.date()-dt.timedelta(days=1)
    while day.weekday() >= 5:
        day -= dt.timedelta(days=1)
    return day


def _brent_named_pair_v34(payloads, symbol, completed):
    sets = []
    for payload in payloads:
        result = (payload.get("chart",{}).get("result") or [{}])[0]
        meta = result.get("meta") or {}
        if str(meta.get("symbol","")).upper() != symbol.upper():
            raise RuntimeError("Brent 응답 만기 식별자 불일치")
        sets.append(_parse_yahoo_daily_sessions_v34(payload))
    if len(sets) != 2:
        raise RuntimeError("Brent 명시 만기 응답 2개 필요")
    dates = sorted(d for d in set(sets[0]) & set(sets[1]) if d <= completed)
    if len(dates) < 2:
        raise RuntimeError("Brent 동일 만기 완료 일봉 2개 미확인")
    day, prior = dates[-1], dates[-2]
    # Do not silently use the older contract after a calendar switch.
    if _brent_contract_for_session_v34(day)[0] != symbol:
        raise RuntimeError("Brent 관측 거래일과 명시 만기 불일치")
    values = []
    for date in (day, prior):
        x,y = (float(s[date]) for s in sets)
        if round(x,2) != round(y,2):
            raise RuntimeError("Brent 동일 만기·동일 거래일 두 응답 가격 불일치")
        values.append(round(x,2))
    return day, prior, values[0], values[1]


def _fetch_yahoo_brent_daily_close_v34():
    now = core.now_utc()
    completed = _brent_completed_session_limit_v34(now)
    symbol, month = _brent_contract_for_session_v34(completed)
    encoded = urllib.parse.quote(symbol, safe="")
    params = urllib.parse.urlencode({"interval":"1d","range":"10d","includePrePost":"false"})
    payloads = [json.loads(core.fetch_bytes(f"{base}/{encoded}?{params}",timeout=8,attempts=2).decode("utf-8"))
                for base in core.YAHOO_BASES]
    day, prior, price, previous = _brent_named_pair_v34(payloads,symbol,completed)
    if not 0 <= (now.astimezone(core.KST).date()-day).days <= 5:
        raise RuntimeError("Brent 명시 만기 일봉 기준일 지연")
    print(f"lng_brent_contract_verified=true symbol={symbol} basis={day} previous={prior} "
          f"current={price:.2f} prior={previous:.2f}",flush=True)
    return core.Quote(key="brent",symbol=symbol,label=f"브렌트유 {month}월물(야후 일봉)",
        unit="달러/배럴",price=price,previous_close=previous,
        change_pct=(price/previous-1)*100,timestamp_epoch=now.timestamp(),
        timestamp_utc=now.isoformat(timespec="seconds"),age_minutes=0,
        source_note=f"동일 명시 만기 일봉 query1/query2; 계약월={month}; 계약코드={symbol}; "
                    f"기준일={day}; 직전거래일={prior}; chartPreviousClose 미사용; "
                    "거래 세션 종료 후 조회 · 거래소 공식 결제값과 구분")


def _alaska_named_project_v34(title):
    return bool(re.search(r"\balaska\b|알래스카|\bglenfarne\b|\bagdc\b|\bpolar lng\b|알래스카가스라인",core.normalize_text(title)))


def _alaska_claim_stage_v34(title):
    text=core.normalize_text(title)
    if not _alaska_named_project_v34(text):
        return None
    # Negative and conditional phrases must take priority over investment,
    # contract, funding and project names. Do not read a query match as proof.
    if any(x in text for x in ("준비 안", "준비가 안", "준비되지", "받아들일 준비", "불확실", "난항",
            "제동","무산","철회","취소","지연","연기","보류","not ready","unprepared","stalled",
            "delayed","cancelled","canceled","withdraw","financing gap","cost overrun","setback","hurdle")):
        return "constraint"
    if any(x in text for x in ("사업성","상업적 합리성","투자 검토","참여 검토","검토 착수","검토 중","미확정",
            "정해진 바","확정 전","조건부","only a review","review","commercial viability","commercial reasonableness",
            "subject to","not agreed","not decided","no decision","considering","under consideration","not finalized")):
        return "review"
    if any(x in text for x in ("트럼프","백악관","대통령","정부","정책","trump","white house","president","government","urges","touts")):
        return "policy"
    if any(x in text for x in ("최종투자결정","final investment decision"," fid","착공","groundbreaking","notice to proceed",
            "계약 체결","계약을 체결","signed","binding agreement","발주","수주","awarded","secured financing")):
        return "milestone_report"
    if any(x in text for x in ("투자","협의","구매","자금조달","investment","offtake","funding","financing","agreement","construction","progress")):
        return "project_report"
    return None


def _direction_polarity_v34(category,title):
    if category not in _ALASKA_KEYS_V34:
        return _DIRECTION_PREV_POLARITY_V34(category,title)
    stage=_alaska_claim_stage_v34(title)
    if stage is None:
        return None
    return "worsening" if stage in {"constraint","review"} else "easing"


def _direction_groups_v34(items):
    # Re-check old parser items too. Preserve existing event keys for valid
    # groups; no re-keying of previously delivered positive policy events.
    kept=[]
    dropped=0
    for item in items:
        if item.category in _ALASKA_KEYS_V34:
            expected=_direction_polarity_v34(item.category,item.title)
            if expected is None:
                dropped+=1
                continue
            if item.polarity != expected:
                item=_replace_quote_v34(item,polarity=expected,
                    event_id=core.make_event_id(item.category,expected,item.subtype,
                        dt.datetime.fromtimestamp(item.published_epoch,core.UTC)))
        kept.append(item)
    groups=_DIRECTION_PREV_GROUPS_V34(kept)
    for g in groups:
        if g.get("category") not in _ALASKA_KEYS_V34:
            continue
        stages=sorted({stage for item in g.get("evidence",[])
                       if (stage:=_alaska_claim_stage_v34(item.title)) is not None})
        g["direction_stages"]=stages
        # RSS source identity is not full-text or mutually agreed contract proof.
        g["verification"]="제목 근거 확인 · 원문 본문·동일 주장 교차 및 실제 계약은 별도 확인"
    if dropped:
        print(f"lng_alaska_unrelated_headlines_excluded={dropped}",flush=True)
    return groups


def _actual_source_name_v34(item):
    raw=str(item.source or "").strip()
    mapped=_source_ko_v34(raw)
    if mapped in ("해외 매체","주요 매체","공식 기관"):
        return raw or "매체명 미확인"
    return mapped


def _direction_evidence_v34(item):
    raw=str(item.title or "").strip()
    # Preserve Korean news wording (and its negation), rather than collapsing
    # a report into 'confirmed easing'. Existing English translation is used
    # when meaningful; an unverified translation is labelled as such.
    if re.search(r"[가-힣]{2,}",raw):
        label=raw
    elif item.category in _ALASKA_KEYS_V34:
        stage=_alaska_claim_stage_v34(raw)
        labels={
            "constraint":"알래스카 LNG 사업 제약·지연 관련 보도",
            "review":"알래스카 LNG 사업성·투자 여부 검토 관련 보도",
            "policy":"알래스카 LNG 정부·정치권 추진 관련 발언 보도",
            "milestone_report":"알래스카 LNG 계약·발주·투자결정 관련 보도",
            "project_report":"알래스카 LNG 사업·투자 관련 보도",
        }
        label=labels.get(stage,"알래스카 LNG 관련 보도")
        # Retain material numbers in a short, clearly labelled title summary.
        figures=re.findall(r"(?:[$€]\s*\d[\d,.]*(?:\s*(?:billion|million|bn|mn))?|\d[\d,.]*\s*(?:billion|million|bn|mn|%))",raw,re.I)
        if figures:
            label+=" · 제목 수치 "+", ".join(figures[:5])
        label+="(제목 요지·본문 확인 전)"
    else:
        label=_title_ko_v34(item)
        if not label or "관련 확정 변화" in label or "관련 사건의 확정 변화" in label:
            label="기사 제목의 구체 내용 미확인 · 원문에서 확인 필요"
    source=_actual_source_name_v34(item)
    date=str(item.published_utc or "")[:10]
    url=str(item.link or "")
    label_link="기사 보기(뉴스 경유)" if "news.google.com/" in url else "기사 보기"
    return (f"• {html.escape(source)} · {html.escape(date)}\n"
            f"  {html.escape(label)} · "+_mobile_link_v34(url,label_link))


def _direction_alaska_summary_v34(groups):
    stages={stage for g in groups for stage in (g.get("direction_stages") or
             [_alaska_claim_stage_v34(i.title) for i in g.get("evidence",[])]) if stage}
    if "constraint" in stages:
        verdict="사업 제약·추진 불확실성"
    elif "review" in stages and "policy" in stages:
        verdict="미국 추진 의지와 투자 검토 단계 병존"
    elif "review" in stages:
        verdict="투자 여부 검토 · 확정 진전 아님"
    elif "milestone_report" in stages:
        verdict="계약·투자 단계 관련 보도 · 실제 이행 확인 전"
    elif "policy" in stages:
        verdict="정책 추진 발언 · 투자 확정 아님"
    else:
        verdict="사업 관련 보도 · 실제 진전 여부 확인 전"
    return verdict


def _direction_market_head_v34(quotes,new,cleared):
    signals=set(new)|set(cleared)
    rows=[]
    for key,name in (("brent","브렌트유"),("ttf","유럽 가스"),("jkm","아시아 LNG")):
        q=quotes.get(key)
        if q is not None:
            rows.append((key,name,q))
    primary=[(k,n,q) for k,n,q in rows if any(s.startswith(k+"_") for s in signals)]
    moves=[q.change_pct for _,_,q in rows]
    if primary:
        _,name,q=primary[0]
        verdict=f"{name} "+("상승" if q.change_pct>0 else "하락" if q.change_pct<0 else "보합")
        if all(p>0 for p in moves) and len(moves)>1:
            verdict="원유·가스 가격 동반 상승 · 수입 부담 확대 가능"
        elif all(p<0 for p in moves) and len(moves)>1:
            verdict="원유·가스 가격 동반 하락 · 수입 부담 완화 가능"
        elif any(p>0 for p in moves) and any(p<0 for p in moves):
            verdict+=" · 다른 에너지 가격과 방향 엇갈림"
        return verdict
    if any("storage_" in s for s in signals):
        return "유럽 가스 재고 기준 변화"
    if any(s.startswith(("us10_","bund10_")) for s in signals):
        return "장기금리 기준 변화"
    return "시장 참고 수치 · 신규 가격 경보 없음"


def _direction_compact_market_v34(quotes,new,cleared,has_news=False,special=False):
    # Keep the existing numeric/provenance renderer and threshold labels.
    body=_DIRECTION_OLD_MOBILE_BODY_V34(quotes,new,cleared,special)
    lines=body.splitlines()
    if len(lines)>1:
        lines[1]="<b>"+html.escape(_direction_market_head_v34(quotes,new,cleared))+"</b>"
    brent=quotes.get("brent")
    for i,line in enumerate(lines):
        if brent is not None and line.startswith("• 브렌트유:"):
            month=re.search(r"계약월=(\d{4}-\d{2})",str(brent.source_note))
            if month:
                lines[i]=line.replace("• 브렌트유:",f"• 브렌트유 {month.group(1)}월물:",1)
        if line.startswith("• 신규 확정 공급·운송 사건은 없습니다.") and has_news:
            lines[i]="• 시장가격은 뉴스와 별도이며 가격 변동의 직접 원인은 확인 전입니다."
        if line.startswith("• 물가: 에너지값이 지속 하락하면"):
            p=[quotes[k].change_pct for k in ("brent","ttf","jkm") if k in quotes]
            if p and all(x>0 for x in p):
                lines[i]="• 물가: 원유·가스 상승이 지속되면 수입물가·물가 부담 확대 가능. 금리 인하 지연 위험은 별도 확인."
            elif p and all(x<0 for x in p):
                lines[i]="• 물가: 원유·가스 하락이 지속되면 물가 부담 완화 가능. 금리 인하 확정은 아닙니다."
            else:
                lines[i]="• 물가: 원유와 가스 방향이 엇갈려 수입물가 전체가 개선됐다고 단정하지 않습니다."
    body="\n".join(lines)
    if brent is not None and re.fullmatch(r"BZ[FGHJKMNQUVXZ]\d{2}\.NYM",str(brent.symbol)):
        body=body.replace("일봉 조회값 · 확정 종가 여부 미확인",
                          "동일 만기 완료 일봉 조회값 · 공식 결제값과 구분")
        body=body.replace("https://finance.yahoo.com/quote/BZ%3DF/history/",
                          f"https://finance.yahoo.com/quote/{brent.symbol}/history/")
    return body


def _build_direction_regular_v34(groups,quotes,new_signals,cleared_signals):
    title,body,metadata=_DIRECTION_PREV_BUILD_V34(groups,quotes,new_signals,cleared_signals)
    alaska=[g for g in groups if g.get("category") in _ALASKA_KEYS_V34]
    other=[g for g in groups if g.get("category") not in _ALASKA_KEYS_V34]
    special=bool(metadata.get("europe_gas_storage_v34"))
    if alaska:
        headline=_direction_alaska_summary_v34(alaska)
        news=["<b>■ 핵심 판단 | 알래스카 LNG</b>",f"<b>{headline}</b>",
              "• 현재 단계: 정책 발언·사업성 검토·보도 단계와 확정 계약을 구분합니다.",
              "", "<b>■ 실제 보도 내용</b>"]
        for group in alaska:
            for item in group.get("evidence",[]):
                news.append(_direction_evidence_v34(item))
        news.extend(["","<b>■ 그래서 무엇이 달라지나</b>",
              "• 미국이 투자를 요구하거나 추진을 강조해도 한국의 투자 승인·장기구매계약·최종 투자결정이 확정된 것은 아닙니다.",
              "• 사업성·비용분담·자금조달 조건이 충족되면 장기 LNG 공급 다변화와 강관·플랜트·조선 발주 기회가 생길 수 있습니다.",
              "• 사업성 검토가 길어지면 투자·착공·공급 확대 시점도 늦어질 수 있습니다. 당장 LNG 공급량이 늘어나는 뉴스는 아닙니다.",
              "• 다음 확인: 한국 측 공식 투자결정 → 구속력 있는 구매계약·자금조달 → 최종 투자결정 → 실제 발주·착공.",
              "  "+_mobile_link_v34("https://english.mofe.go.kr/pc/selectTbPressCenterDtl.do?boardCd=N0001&seq=6492","한미 사업 검토 조건(한국 정부 9/22)"),
              ])
        if other:
            # Preserve non-Alaska special facts; regenerate their own legacy
            # evidence, excluding the inaccurate Alaska boilerplate.
            _,other_body,_=_DIRECTION_PREV_BUILD_V34(other,quotes,set(),set())
            news.extend(["","<b>■ 별도 신규 사건</b>",other_body])
        body="\n".join(news)
        title="알래스카 LNG·천연가스 변화 감지"
        if new_signals or cleared_signals:
            market=_direction_compact_market_v34(quotes,new_signals,cleared_signals,True,special)
            body+="\n\n"+market.replace("<b>■ 핵심 판단</b>","<b>■ 별도 시장 변화</b>",1)
        metadata["alaska_direction_guard"]="actual headline direction, no generic investment-keyword progress"
    elif not groups and (new_signals or cleared_signals):
        # Previous renderer has already preserved special appended notes.
        old=_DIRECTION_OLD_MOBILE_BODY_V34(quotes,new_signals,cleared_signals,special)
        if body.startswith(old):
            body=_direction_compact_market_v34(quotes,new_signals,cleared_signals,False,special)+body[len(old):]
        elif "<b>■ 핵심 판단</b>" in body:
            # Same verified compact sections; preserve all extra text.
            body=body.replace(old,_direction_compact_market_v34(quotes,new_signals,cleared_signals,False,special),1)
    elif groups:
        # Other news-specific reports retain all their details; front-load the
        # actual evidence and market direction rather than generic jargon.
        lead=["<b>■ 핵심 사건·확인 수준</b>"]
        for g in groups:
            lead.append("• "+html.escape(core.category_label(str(g.get("category",""))))+
                        " · "+html.escape(str(g.get("verification","보도 단계"))))
            for item in g.get("evidence",[])[:1]:
                lead.append(_direction_evidence_v34(item))
        if new_signals or cleared_signals:
            lead.append("• 시장: "+html.escape(_direction_market_head_v34(quotes,new_signals,cleared_signals)))
        body="\n".join(lead)+"\n\n"+body
    # Fix contract display even in other legacy news-specific templates.
    b=quotes.get("brent")
    if b is not None and re.fullmatch(r"BZ[FGHJKMNQUVXZ]\d{2}\.NYM",str(b.symbol)):
        body=body.replace("Yahoo Brent 일봉 종가",html.escape(b.label))
        body=body.replace("https://finance.yahoo.com/quote/BZ%3DF/history/",
                          f"https://finance.yahoo.com/quote/{b.symbol}/history/")
    metadata["direction_contract_v34"]={"same_named_contract":True,"headline_claim_guard":True,
                                      "existing_delivery_gate":True}
    return title,body,metadata


def _self_validate_direction_contract_v34():
    now=dt.datetime(2026,12,20,7,6,tzinfo=core.UTC)
    completed=_brent_completed_session_limit_v34(now)
    assert completed==dt.date(2026,12,18)
    sym,month=_brent_contract_for_session_v34(completed)
    assert (sym,month)==("BZG27.NYM","2027-02")
    assert _brent_contract_for_session_v34(dt.date(2026,12,30))[0]=="BZG27.NYM"
    assert _brent_contract_for_session_v34(dt.date(2026,12,31))[0]=="BZH27.NYM"
    assert _brent_completed_session_limit_v34(dt.datetime(2026,12,18,20,tzinfo=core.UTC))==dt.date(2026,12,17)
    stamps=[dt.datetime(2026,12,d,16,tzinfo=core.UTC).timestamp() for d in (17,18)]
    def payload(symbol,values):
        return {"chart":{"result":[{"meta":{"symbol":symbol,"exchangeTimezoneName":"America/New_York"},
                "timestamp":stamps,"indicators":{"quote":[{"close":values}]}}]}}
    good=payload(sym,[89.66,90.02])
    assert _brent_named_pair_v34([good,good],sym,completed)[2:]==(90.02,89.66)
    for bad in (payload("BZH27.NYM",[87.71,87.80]),payload(sym,[89.66,87.80])):
        try:
            _brent_named_pair_v34([good,bad],sym,completed)
        except RuntimeError:
            pass
        else:
            raise AssertionError("cross-contract or mismatched daily price accepted")
    assert _direction_polarity_v34("alaska_lng","LNG부터 조선까지 美, 한국 투자 받아들일 준비 안 돼 - 서울경제") is None
    assert _direction_polarity_v34("alaska_lng","알래스카 LNG 한국 투자 준비 안 돼")=="worsening"
    assert _alaska_claim_stage_v34("한국 알래스카 LNG 투자, 상업적 합리성부터 확인해야")=="review"
    assert _alaska_claim_stage_v34("White House touts South Korea Alaska LNG investment")=="policy"
    assert _direction_alaska_summary_v34([{"direction_stages":["review","policy"]}])=="미국 추진 의지와 투자 검토 단계 병존"
    print("lng_direction_contract_validation=true named_month/rollover/closed_session/negative_headline/review_vs_claim",flush=True)


_self_validate_direction_contract_v34()
core.classify_polarity=_direction_polarity_v34
core.confirmed_news_groups=_direction_groups_v34
core.build_regular_alert=_build_direction_regular_v34

if __name__ == "__main__":
    raise SystemExit(core.main())

