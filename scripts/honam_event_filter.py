#!/usr/bin/env python3
import hashlib
import datetime as dt
import email.utils
import json
import pathlib
import re
from urllib.parse import urlparse

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALERT_PATH = ROOT / "out" / "honam_semiconductor_alert.json"
STATE_PATH = ROOT / "data" / "honam_semiconductor_watch_state.json"
PENDING_PATH = ROOT / "out" / "honam_semiconductor_pending_state.json"

STATE_TERMS = [
    "확정", "승인", "선정", "지정", "착수", "계약", "낙찰", "보완", "반려", "지연", "연기",
    "중단", "재검토", "검토 착수", "검토", "우려", "위험", "부족", "갈등", "변경", "확대", "축소",
    "증설", "예타 면제", "예비타당성조사 면제", "발표", "보고서", "실사", "착공", "준공", "양산",
    "공급", "수요", "법적 근거", "목적 외 사용", "사용료", "대안", "협의", "로드맵", "계획"
]

STRONG_TERMS = [
    "확정", "승인", "선정", "지정", "착수", "계약", "낙찰", "보완", "반려", "지연", "연기",
    "중단", "재검토", "검토 착수", "우려", "위험", "부족", "갈등", "변경", "확대", "축소",
    "증설", "예타 면제", "예비타당성조사 면제", "실사", "착공", "준공", "양산", "법적 근거",
    "목적 외 사용"
]

ENTITY_TERMS = [
    "환경영향평가", "장록습지", "람사르", "산정지구", "광주공항", "광주 군공항", "함평", "무안",
    "무안공항", "삼성전자", "SK하이닉스", "동복댐", "주암댐", "장흥댐", "보성강댐", "나주댐",
    "영산강", "섬진강", "하수재이용수", "전력", "용수", "변전소", "송전", "주거", "정주",
    "팹", "클러스터", "국가산단", "국가산업단지", "소부장", "배후기지", "군공항"
]

OFFICIAL_HINTS = ["공식자료", "정부", "국회", "국토교통부", "산업통상자원부", "기후", "LH", "한국전력", "한국수자원공사"]

PROPOSAL_ONLY_TERMS = ["5분 자유발언", "의원이 제안", "의원, ", "의원은", "정책 제안", "필요성 강조"]
PROPOSAL_ADOPTION_TERMS = ["채택", "의결", "조례", "예산 반영", "수립 착수", "tf 구성", "시행", "확정"]

# 이미 공식·신뢰자료로 공개된 사건군의 최소 기준선.
# 같은 계획을 새 기사로 다시 설명한 것만으로는 이 수준을 넘지 못한다.
KNOWN_FAMILY_ACTION_LEVELS = {
    "honam_water_reuse_plan_20261207": 1,  # 12/7–8 실제 송신 258·259·260, 동일 계획 재보도
    "honam_settlement_governance": 2,   # 9/27: 10/7 반도체도시과·정주팀 신설 계획 공개
    "honam_settlement_healthcare": 1,   # 9/29: 의료 포함 정주여건을 초기부터 함께 추진 지시
}

ACTION_EXECUTION_PATTERNS = [
    r"출범했다", r"출범식", r"착수했다", r"공사에 착수", r"첫 삽",
    r"체결했다", r"협약을 체결", r"계약을 체결", r"낙찰됐다", r"선정됐다",
    r"지정했다", r"지정됐다", r"해제했다", r"해제됐다", r"발주했다",
    r"시행했다", r"시행됐다", r"공급을 시작", r"공급 개시", r"운영을 시작",
    r"가동을 시작", r"양산을 시작", r"양산 개시", r"준공했다", r"완료했다",
]
ACTION_COMMITTED_TERMS = [
    "신설", "구성", "수립 착수", "예산 반영", "승인", "최종 지정", "지정 고시",
    "협약 체결", "계약 체결", "낙찰", "선정", "확정", "일정 변경", "연기 확정",
    "축소 확정", "확대 확정", "증설 확정", "해제",
]
ACTION_RISK_TERMS = ["반려", "중단", "지연", "부족", "갈등", "위험", "우려", "재입찰", "무산"]
ACTION_PLAN_TERMS = ["계획", "검토", "추진", "예정", "방침", "시급", "필요", "밑그림", "제안", "로드맵"]


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _item_text(item):
    return " ".join([
        _norm(item.get("title")),
        _norm(item.get("description")),
        _norm(item.get("body_excerpt")),
        _norm(item.get("headline")),
        _norm(item.get("detail")),
        _norm(item.get("reason")),
        _norm(item.get("impact")),
        _norm(item.get("source_status")),
    ]).strip()


def _executive_visit_actor(item):
    heading = " ".join([_norm(item.get("title")), _norm(item.get("headline"))]).lower()
    # 실명으로 식별한 주요 반도체 기업 경영진의 부지 방문을 사건으로 관리한다.
    actors = {
        "최태원": ("sk_chair", "최태원 SK그룹 회장"),
        "이재용": ("samsung_chair", "이재용 삼성전자 회장"),
        "곽노정": ("sk_ceo", "곽노정 SK하이닉스 대표"),
        "전영현": ("samsung_exec", "전영현 삼성전자 경영진"),
    }
    for name, actor in actors.items():
        if name in heading:
            return actor
    if "sk그룹 회장" in heading or "sk 회장" in heading:
        return actors["최태원"]
    return None


def _registered_visit_day(actor_code, publication_day):
    """Find a previously verified visit date when a late article omits the date.

    Newspaper publication date is not the scheduled visit date.  This bounded
    lookup uses the existing verified incident register, not a new alert route.
    """
    if not actor_code or publication_day is None:
        return ""
    try:
        registry = json.loads(
            (ROOT / "data" / "honam_verified_event_intake.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError, TypeError):
        return ""
    prefix = "honam_" + actor_code + "_site_visit_"
    matches = set()
    for event in registry.get("events", []):
        family = str(event.get("event_family") or "")
        if not family.startswith(prefix):
            continue
        day_text = family[len(prefix):]
        if not re.fullmatch(r"20\d{6}", day_text):
            continue
        try:
            event_day = dt.datetime.strptime(day_text, "%Y%m%d").date()
        except ValueError:
            continue
        if event_day - dt.timedelta(days=3) <= publication_day <= event_day + dt.timedelta(days=45):
            matches.add(day_text)
    # Two different visits within the window: ambiguous; never pick arbitrarily.
    return next(iter(matches)) if len(matches) == 1 else ""


def _executive_visit_date(item):
    explicit = _norm(item.get("event_date_kst"))
    if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", explicit):
        return explicit.replace("-", "")

    published = _norm(item.get("published"))
    parsed = None
    try:
        parsed = email.utils.parsedate_to_datetime(published)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = dt.datetime.fromisoformat(published)
        except (TypeError, ValueError):
            pass
    if parsed is not None:
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        parsed = parsed.astimezone(dt.timezone(dt.timedelta(hours=9)))

    actor = _executive_visit_actor(item)
    aliases = {
        "sk_chair": ("최태원", "최 회장", "sk그룹 회장", "sk 회장"),
        "samsung_chair": ("이재용", "이 회장", "삼성전자 회장"),
        "sk_ceo": ("곽노정", "곽 대표"),
        "samsung_exec": ("전영현", "전 부회장"),
    }.get(actor[0], ()) if actor else ()
    title = _norm(item.get("title"))
    description = _norm(item.get("description"))

    # Only dates in a visit sentence about this actor can override the
    # verified date. A background paragraph about a July executive visit
    # must not turn the chairman's October visit into a July event.
    for candidate, is_title in ((title, True), (description, False)):
        sentences = [candidate] if is_title else re.split(r"(?<=[.!?])\s+|(?<=다\.)\s+", candidate)
        for sentence in sentences:
            if not is_title and not any(alias.lower() in sentence.lower() for alias in aliases):
                continue
            if not any(word in sentence for word in ("방문", "찾", "실사")):
                continue
            month_day = re.search(r"(?<!\d)(\d{1,2})월\s*(\d{1,2})일", sentence)
            if month_day and parsed is not None:
                month, day = map(int, month_day.groups())
                try:
                    return dt.date(parsed.year, month, day).strftime("%Y%m%d")
                except ValueError:
                    pass
            day_visit = re.search(r"(?<!\d)(\d{1,2})일(?=.{0,90}(?:방문|찾|실사))", sentence)
            if day_visit and parsed is not None:
                try:
                    return dt.date(parsed.year, parsed.month, int(day_visit.group(1))).strftime("%Y%m%d")
                except ValueError:
                    pass

    if parsed is not None:
        verified_day = _registered_visit_day(actor[0] if actor else "", parsed.date())
        if verified_day:
            return verified_day
        # An article publish day is NOT proof of a new visit date. Undated
        # visits lacking a verified match must not create a new incident.
        return "unknown"
    return "unknown"

def _executive_visit_signal(item):
    """Classify the SK chairman's site visit from the lead, not old background."""
    if str(item.get("event_family") or "").startswith("honam_fab_lead_entry_agreement_") or _entry_agreement_milestone(item):
        return 0
    lead = " ".join([
        _norm(item.get("title")),
        _norm(item.get("description")),
        _norm(item.get("headline")),
    ]).lower()
    heading = " ".join([_norm(item.get("title")), _norm(item.get("headline"))]).lower()
    # 다른 임원 방문 기사에서 과거 회장 발언을 인용하는 경우를 제외한다.
    actor = _executive_visit_actor(item)
    if actor is None:
        return 0
    if not any(x in lead for x in ("광주 군공항", "광주공항", "군공항", "호남", "광주")):
        return 0
    if not any(x in lead for x in ("반도체", "sk하이닉스", "삼성전자", "팹", "fab")):
        return 0
    has_visit_context = any(x in lead for x in ("방문", "찾", "부지", "현장", "실사"))
    # On-site press quotes on the verified visit day belong to the completed
    # visit, not to separate infrastructure/plant incidents per headline.
    # A separate signed contract or construction-start decision remains distinct.
    same_day_onsite_statement = False
    if actor[0] == "sk_chair" and "최태원" in heading and any(
        x in heading for x in ("용인", "3분의 2", "3분의2", "전력", "용수", "착공", "가장 빠른", "최대한 빠른")
    ) and not any(
        x in heading for x in ("계약 체결", "협약 체결", "투자 확정", "착공 확정", "착공했다", "착공식", "허가 승인")
    ):
        try:
            published = email.utils.parsedate_to_datetime(_norm(item.get("published")))
            if published.tzinfo is None:
                published = published.replace(tzinfo=dt.timezone.utc)
            pub_local = published.astimezone(dt.timezone(dt.timedelta(hours=9)))
            known_day = _registered_visit_day("sk_chair", pub_local.date())
            same_day_onsite_statement = (
                known_day == pub_local.strftime("%Y%m%d") and pub_local.hour >= 12
            )
        except (TypeError, ValueError, OverflowError):
            pass
    if not has_visit_context and not same_day_onsite_statement:
        return 0

    phase = str(item.get("event_phase") or "").lower()
    if phase == "scheduled":
        return 1
    if phase == "completed" or same_day_onsite_statement:
        return 3

    completed_verbs = (
        "방문했다", "방문을 마쳤", "방문 완료", "현장을 찾았다",
        "직접 찾았다", "현장을 둘러봤", "현장 점검했다",
        "실사를 마쳤", "현장 방문 마쳤", "현장 방문을 마친", "방문을 마친", "방문 마쳤",
        "현장을 방문한", "현장 찾았다", "현장 찾은", "부지 찾았다", "부지 찾은",
    )
    if any(x in heading for x in completed_verbs):
        return 3
    # 기사 설명의 '지난달 사장단이 방문했다'는 과거 배경이다.
    # 회장 본인의 완료 동사가 같은 문장에 있을 때만 완료로 승격한다.
    short_names = ("최태원", "최 회장") if actor[0] == "sk_chair" else {
        "samsung_chair": ("이재용", "이 회장"),
        "sk_ceo": ("곽노정", "곽 대표"),
        "samsung_exec": ("전영현", "전 부회장"),
    }.get(actor[0], ())
    for sentence in re.split(r"(?<=[.!?])\s+|(?<=다\.)\s+", _norm(item.get("description")).lower()):
        if any(name in sentence for name in short_names) and any(verb in sentence for verb in completed_verbs):
            return 3
    # '방문한다', '찾는다', '예정'을 완료로 취급하지 않는다.
    return 1


def _extract_numbers(text):
    vals = re.findall(r"\d[\d,.]*\s*(?:명|가구|세대|년|월|일|억|조|만평|평|㎡|km|㎞|mw|gw|%|톤/일|만\s*톤/일|만톤/일|t/일)?", text, flags=re.I)
    out = []
    for v in vals:
        v = re.sub(r"\s+", "", v.lower())
        if v and v not in out:
            out.append(v)
    return out[:8]



# The 2026-06-30 Samsung LNG/PPA request, the 2026-07-02 government
# renewable/ESS/LNG mix clarification and the 2029 target are BASELINES.
# News about these plans is evidence, not a new contract, permit or plant.
POWER_FAMILIES = {
    "lng_chp": r"(?:LNG|액화천연가스|열병합)",
    "ess": r"(?:ESS|에너지저장장치)",
    "ppa": r"(?:PPA|전력구매계약)",
    "grid": r"(?:송전망|송전선|변전소|전원\s*인가|전력망|계통\s*접속)",
    "renewable": r"(?:재생에너지|태양광|풍력)",
    "mix": r"(?:전력\s*공급|발전력|전력\s*인프라)",
}
POWER_PHASES = (
    ("cancelled", 4, r"(?:허가\s*반려|허가\s*취소|접속\s*불허|공사\s*중단|사업\s*철회|사업\s*취소|사업\s*무산)"),
    ("commercial", 5, r"(?:상업\s*운전\s*(?:개시|시작)|전원\s*인가\s*완료|공급\s*개시|가동\s*시작|준공\s*완료)"),
    ("construction", 4, r"(?:착공(?:식|했다|돌입|완료)?|공사\s*(?:착수|시작)|첫\s*삽)"),
    ("authorized", 3, r"(?:발전사업\s*(?:허가|승인)|환경영향평가\s*(?:승인|통과)|계통\s*접속\s*(?:승인|확정)|인허가\s*(?:완료|최종\s*승인))"),
    ("contracted", 2, r"(?:사업자\s*(?:최종\s*)?선정|우선협상대상자\s*선정|낙찰\s*(?:확정|결정|완료)?|(?:EPC|발전|전력|ESS|에너지저장장치|PPA|전력구매)\s*(?:공급\s*)?계약\s*체결|전력구매계약\s*체결|공급협약\s*체결)"),
    ("procured", 2, r"(?:입찰\s*공고|발주\s*공고|조달\s*공고|설비\s*발주)"),
    ("schedule_revision", 2, r"(?:공급\s*일정\s*(?:변경|연기)\s*확정|완공\s*일정\s*(?:변경|연기)\s*확정|공급\s*시점\s*(?:변경|단축)\s*확정|공기\s*단축\s*확정)"),
)
POWER_UNCERTAIN = re.compile(
    r"(?:예정|계획|검토|추진\s*요청|요청|건의|제안|방침|가능성|촉구|할\s*수|목표|전망)",
    re.I,
)
POWER_PLACE_WORDS = ("호남 반도체", "호남권 반도체", "서남권 반도체", "광주 군공항", "광주공항")


def _power_source(item):
    raw = _norm(item.get("source"))
    raw = re.sub(r"^Google 뉴스 경유\s*·\s*", "", raw, flags=re.I)
    raw = re.sub(r"\s+on\s+MSN$", "", raw, flags=re.I)
    raw = re.sub(r"\((?:네이버|다음)\)$", "", raw).strip().lower()
    return {"yna.co.kr":"연합뉴스", "yna":"연합뉴스", "newsis.com":"뉴시스", "newsis":"뉴시스", "news1.kr":"뉴스1", "news1":"뉴스1", "namdonews.com":"남도일보", "mdilbo.com":"무등일보"}.get(raw, raw)


def _national_power_policy_hint(title):
    """Only probe national policies with a plausible regional power link."""
    heading = str(title or "").lower()
    if any(x in heading for x in ("석탄발전", "석탄 발전", "탈석탄", "석탄화력")) and any(x in heading for x in ("폐지", "탈석탄", "로드맵", "lng 전환")):
        return "coal_lng"
    match = re.search(r"(?:제\s*)?(\d{1,2})\s*차\s*(?:전력\s*수급\s*기본\s*계획|전기본)", heading)
    return "supply_plan_" + match.group(1) if match else ""


def _power_policy_event(item):
    """A published national policy is not a plant permit or power contract."""
    family = str(item.get("event_family") or "")
    if item.get("intake_verified") is True and family.startswith("honam_power_policy_"):
        return {"family": family, "phase": "policy", "level": 1, "kind": "policy", "local": True}
    title = _norm(item.get("title") or item.get("headline"))
    hint = _national_power_policy_hint(title)
    if not hint:
        return None
    text = " ".join(str(item.get(k) or "") for k in ("title", "headline", "description", "body_excerpt")).lower()
    region = r"(?:호남(?:권)?|서남권|전남광주|광주전남|광주[·ㆍ‧]\s*전남)"
    sector = r"(?:반도체|첨단\s*산업|메가\s*프로젝트)"
    supply = r"(?:lng|액화천연가스|대체\s*전원|발전소|발전\s*설비|전력\s*공급|전력망|계통\s*접속)"
    measure = r"(?:재배치|배치|전환|확충|공급|배정|신설|증설|접속)"
    local = False
    for match in re.finditer(region, text):
        nearby = text[max(0, match.start()-180):match.end()+180]
        if re.search(sector, nearby) and re.search(supply, nearby) and re.search(measure, nearby):
            local = True
            break
    official = item.get("source_status") == "공식자료" and bool(item.get("body_excerpt"))
    if not local and not official:
        return None
    if hint == "coal_lng":
        if "2040" not in text:
            return None
        family = "honam_power_policy_coal_lng_2040"
    else:
        heading = title.lower()
        final = bool(re.search(r"(?:최종\s*확정|확정\s*발표|확정했다|의결|확정$|확정…)", heading))
        if re.search(r"(?:확정\s*예정|확정\s*전|확정\s*목표|확정\s*전망)", heading):
            final = False
        family = "honam_power_policy_" + hint + ("_final" if final else "_draft")
    return {"family": family, "phase": "policy", "level": 1, "kind": "policy", "local": local}


def _power_event(item):
    """Return a material project power milestone, or a baseline-only marker.

    Evidence is extracted from the headline. Background paragraphs, e.g. an
    older ESS auction, are not proof of a new semiconductor power contract.
    """
    if _reviewed_policy_meeting_family(item) or _project_execution_family(item):
        return None
    policy = _power_policy_event(item)
    if policy:
        return policy
    # A reviewed non-power-policy lead or entry agreement must not be
    # discarded as an old power baseline merely because it mentions power.
    family = str(item.get("event_family") or "")
    if item.get("intake_verified") is True and family.startswith(("honam_fab_lead_", "honam_water_lead_", "honam_settlement_lead_")):
        return None
    if _entry_agreement_milestone(item) or _regional_support_recovery_family(item).startswith("honam_fab_lead_grid_procurement_"):
        return None
    title = _norm(item.get("title") or item.get("headline"))
    if _national_power_policy_hint(title):
        return None
    lead = (title + " " + _norm(item.get("description"))[:280]).lower()
    heading = title.lower()
    if not title or "반도체" not in lead:
        return None
    if not any(marker in lead for marker in POWER_PLACE_WORDS):
        return None
    if _executive_visit_signal(item):
        return None
    if "용인" in heading and not any(marker in heading for marker in POWER_PLACE_WORDS):
        return None
    if not any(re.search(rx, lead, re.I) for rx in POWER_FAMILIES.values()):
        return None

    # Product/facility named in the title takes precedence over the
    # background list of possible generation sources.
    kind = next(
        (name for name, rx in POWER_FAMILIES.items() if re.search(rx, heading, re.I)),
        None,
    ) or next(
        (name for name, rx in POWER_FAMILIES.items() if re.search(rx, lead, re.I)),
        "mix",
    )
    for phase, level, rx in POWER_PHASES:
        match = re.search(rx, heading, re.I)
        if not match:
            continue
        # "발전사업 허가 예정" and "ESS 사업자 선정 검토" are NOT
        # licensed or awarded projects, even if an earlier plant was built.
        nearby = heading[max(0, match.start()-10):min(len(heading), match.end()+18)]
        if POWER_UNCERTAIN.search(nearby):
            continue
        if phase == "construction" and re.search(r"(?:내년|내달|다음달|첫\s*삽\s*(?:뜬다|뜰|놓는다)|착공\s*(?:한다|할\s*것))", heading):
            continue
        return {
            "family": "honam_power_" + kind + "_" + phase,
            "phase": phase,
            "level": level,
            "kind": kind,
        }
    return {"family": "honam_power_" + kind + "_baseline", "phase": "baseline", "level": 1, "kind": kind}


def _power_verification(items):
    if any(_power_policy_event(i) for i in items):
        official = False
        independent_local = set()
        for i in items:
            host = (urlparse(str(i.get("url") or "")).hostname or "").lower()
            is_gov = any(host == h or host.endswith("." + h) for h in ("korea.kr", "mcee.go.kr", "me.go.kr", "motie.go.kr", "motir.go.kr"))
            if is_gov:
                official |= bool(
                    (i.get("source_status") == "공식자료" and i.get("body_excerpt"))
                    or (i.get("intake_verified") and i.get("policy_official_index_verified"))
                )
            elif _power_policy_event(i) and _power_policy_event(i)["local"] and _power_source(i):
                independent_local.add(_power_source(i))
        return 2 if official and independent_local else 1
    if any(i.get("_kind") == "official" or i.get("source_status") == "공식자료" for i in items):
        return 3
    sources = {_power_source(i) for i in items if _power_source(i)}
    return 2 if len(sources) >= 2 else 1


def _event_key(item):
    text = _item_text(item).lower()
    stages = sorted(item.get("stages") or ([item.get("stage")] if item.get("stage") else []))
    entities = sorted({t.lower() for t in ENTITY_TERMS if t.lower() in text})
    states = sorted({t.lower() for t in STATE_TERMS if t.lower() in text})
    numbers = _extract_numbers(text)
    basis = "|".join(stages) + "||" + "|".join(entities) + "||" + "|".join(states) + "||" + "|".join(numbers)
    if not basis.strip("|"):
        basis = text[:240]
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:28]




def _reviewed_cabinet_reprint(item):
    """Only known same-decision headlines; retain independent risks and new stages."""
    if item.get("intake_verified") or item.get("source_status") == "공식자료":
        return ""
    title = _local_title_identity(item.get("title") or item.get("headline"))
    pub = _local_publication_day(item)
    if not title or pub is None:
        return ""
    try:
        events = json.loads((ROOT / "data/honam_verified_event_intake.json").read_text(encoding="utf-8")).get("events", [])
    except (OSError, ValueError, TypeError):
        return ""
    for entry in events:
        family = str(entry.get("event_family") or "")
        if not family.startswith("honam_cabinet_land_plan_"):
            continue
        try:
            day = dt.date.fromisoformat(entry["event_date_kst"])
        except (KeyError, ValueError, TypeError):
            continue
        if not 0 <= (pub - day).days <= 14:
            continue
        if title in {_local_title_identity(x) for x in entry.get("covered_title_aliases", [])}:
            return family
    return ""

def _regional_cabinet_plan(item):
    family = str(item.get("event_family") or "")
    if item.get("intake_verified") is True and family.startswith("honam_cabinet_land_plan_"):
        return family
    heading = _norm(item.get("title") or item.get("headline"))
    text = " ".join(_norm(item.get(k)) for k in ("title", "headline", "description", "body_excerpt"))
    if not (re.search(r"호남|서남권|전남광주|광주\s*군공항", heading) and "반도체" in heading and re.search(r"산단|산업단지|조성안", heading)):
        return ""
    if re.search(r"협약\s*(?:체결|서명)|계약\s*체결|착공\s*(?:했다|완료|식)|지정\s*고시|예타\s*면제\s*(?:확정|의결)", heading):
        return ""
    if not re.search(r"조성안|규모|만\s*평|국무회의|신속\s*추진\s*기반", heading):
        return ""
    decision = re.search(r"국무회의[^.!?\n]{0,90}(?:의결|통과)|(?:조성안|산단)[^.!?\n]{0,70}(?:의결|통과)", text)
    if not decision or re.search(r"(?:의결|통과)\s*(?:예정|전망|목표|여부)", text[decision.start():decision.end()+10]):
        return ""
    size = re.search(r"(\d{2,4})\s*만\s*평\s*(?:규모|으로\s*조성)", heading)
    if size is None:
        size = re.search(r"(?:총|전체|늘어난|확대된)\s*(\d{2,4})\s*만\s*평", text)
    return "honam_cabinet_land_plan_" + size.group(1) + "manpyeong" if size else ""


def _regional_support_recovery_family(item):
    family = str(item.get("event_family") or "")
    prefixes = ("honam_fab_lead_sme_support_", "honam_water_lead_government_inspection_", "honam_fab_lead_grid_procurement_")
    if item.get("intake_verified") is True and family.startswith(prefixes):
        return family
    heading = _norm(item.get("title") or item.get("headline"))
    if re.search(r"계약\s*체결|협약\s*체결|공급\s*개시|착공\s*완료|예산\s*배정\s*확정|사업자\s*선정", heading):
        return ""
    pub = _local_publication_day(item)
    try:
        entries = json.loads((ROOT / "data/honam_verified_event_intake.json").read_text(encoding="utf-8")).get("events", [])
    except (OSError, ValueError, TypeError):
        return ""
    for entry in entries:
        family = str(entry.get("event_family") or "")
        if not family.startswith(prefixes):
            continue
        urls = {_local_url_identity(u) for u in entry.get("covered_article_urls", [])}
        urls.discard("")
        if _local_url_identity(item.get("url")) in urls:
            return family
        try:
            day = dt.date.fromisoformat(entry["event_date_kst"])
        except (KeyError, ValueError, TypeError):
            continue
        if pub is not None and abs((pub-day).days) <= 1 and _local_title_identity(heading) in {_local_title_identity(x) for x in entry.get("covered_title_aliases", [])}:
            return family
    return ""


def _same_disclosed_north_housing_headline(item):
    """Recognize a plain reprint of the reviewed 44.1-manpyeong concept.

    Only the complete, simple headline pattern is accepted; an additional
    number, date, approval, revised plan, household count or risk is NOT
    absorbed by this rule. A reviewed date window is applied by the caller.
    """
    title = _local_title_identity(item.get("title") or item.get("headline"))
    if not re.fullmatch(
        r"호남(?:권)?반도체(?:(?:첨단)?국가산(?:업단지|단)|산단|클러스터)?(?:북측(?:에)?|에)?"
        r"(?:44만(?:1천)?평)(?:규모(?:의)?)?배후(?:주거)?도시"
        r"(?:조성)?(?:구상|추진|구상추진|조성추진)(?:주거교육상업시설집적)?", title
    ):
        return False
    # Do not hide a materially revised claim that appears in the summary
    # or body despite a generic headline. These require separate evaluation.
    text = re.sub(r"\s+", "", " ".join(str(item.get(k) or "") for k in ("description", "body_excerpt")))
    if re.search(r"(?:배후도시|북측(?:확장)?부지|주택용지|공동주택)[^.!?]{0,35}(?:변경안|변경고시|증액|축소|확대확정|승인완료|승인됐다|착공했다|취소|철회|지연|연기)", text):
        return False
    if re.search(r"(?<!\d)(?:\d{1,3}(?:,\d{3})+|\d{3,6}|\d+만(?:\d+천)?)\s*(?:가구|세대|호)(?:로|를|가)?(?:확정|승인|공급키로|신설|추가)", text):
        return False
    return True


def _reviewed_policy_meeting_family(item):
    prefixes = ("honam_policy_announced_", "honam_settlement_meeting_", "honam_project_schedule_", "honam_strategy_meeting_", "honam_airport_support_", "honam_land_plan_disclosed_", "honam_civil_airport_plan_")
    family = str(item.get("event_family") or "")
    if item.get("intake_verified") is True and family.startswith(prefixes):
        return family
    title = _norm(item.get("title") or item.get("headline"))
    later_execution = re.search(r"지정\s*(?:고시|완료|됐다)|착공\s*(?:완료|했다|식)|승인\s*(?:완료|됐다)|계약\s*체결|일정\s*(?:변경|연기)|증액|취소|반려|무산|부결", title)
    pub = _local_publication_day(item)
    try:
        entries = json.loads((ROOT / "data/honam_verified_event_intake.json").read_text(encoding="utf-8")).get("events", [])
    except (OSError, ValueError, TypeError):
        return ""
    for entry in entries:
        family = str(entry.get("event_family") or "")
        if not family.startswith(prefixes):
            continue
        try:
            day = dt.date.fromisoformat(entry["event_date_kst"])
        except (KeyError, ValueError, TypeError):
            continue
        if pub is None or not 0 <= (pub-day).days <= 7:
            continue
        aliases = {_local_title_identity(x) for x in entry.get("covered_title_aliases", [])}
        urls = {_local_url_identity(u) for u in entry.get("covered_article_urls", [])}
        urls.discard("")
        exact = _local_title_identity(title) in aliases
        # This is a bounded known publication, not a topic-wide filter.
        # Later plan amendments, approvals and actual project milestones
        # must remain separate. Do not match an unknown headline by URL
        # alone for these reviewed cases.
        if family.startswith(("honam_land_plan_disclosed_", "honam_civil_airport_plan_")):
            if exact:
                return family
            if family == "honam_land_plan_disclosed_20261230" and _same_disclosed_north_housing_headline(item):
                return family
            continue
        if family == "honam_airport_support_20261228_29" and 0 <= (pub-day).days <= 2:
            # One reviewed Dec 28-29 support-area decision, not a new
            # resident vote, funding decision, revised designation or final site.
            flat = re.sub(r"\s+", "", title).replace("軍", "군")
            same_decision = (
                "광주군공항" in flat and "무안" in flat
                and any(x in flat for x in ("이전주변지역", "이전부지주변지역", "이전지원지역", "지원지역"))
                and any(x in flat for x in ("결정", "확정", "고시"))
                and not any(x in flat for x in (
                    "지원계획", "지원사업확정", "주민투표", "공청회", "최종선정",
                    "추가지정", "재지정", "정정", "변경", "취소", "철회",
                    "추가편입", "확대", "축소", "재검토", "반려", "예정", "검토"
                ))
            )
            if same_decision:
                return family
        # New reviewed milestone aliases are exact incident headlines, so a
        # known announcement with '고시' may be deduped. Unreviewed future
        # execution headlines must remain eligible, even on a reused URL.
        if later_execution:
            if exact and family.startswith(("honam_project_schedule_", "honam_strategy_meeting_", "honam_airport_support_", "honam_land_plan_disclosed_", "honam_civil_airport_plan_")):
                return family
            continue
        if exact or _local_url_identity(item.get("url")) in urls:
            return family
    return ""


def _project_execution_family(item):
    """Narrow explicit headlines; no background or future goals as execution."""
    heading = _norm(item.get("title") or item.get("headline"))
    flat = re.sub(r"\s+", "", heading).casefold()
    if any(x in flat for x in ("예정", "목표", "전망", "계획", "추진", "가능성", "검토", "미확정", "확정전", "앞두", "내년", "내달", "다음달", "지연", "연기", "취소", "반려", "무산", "부결")):
        return ""
    local = any(x in flat for x in ("호남", "전남광주", "광주군공항"))
    if local and "반도체" in flat:
        # Only the first/63-manpyeong milestones are keyed here. Other
        # projects and multiple fabs continue through the existing rules.
        if "국가산단" in flat or "국가산업단지" in flat:
            if re.search(r"지정(?:고시|완료|됐다)", flat):
                return "honam_project_execution_industrial_park_designated"
        if "63만평" in flat and ("부지" in flat or "산단" in flat):
            if re.search(r"(?:인허가|설계)(?:를|가)?(?:완료|마쳤다)", flat):
                return "honam_project_execution_priority_land_" + ("permit" if "인허가" in flat else "design")
            if re.search(r"착공(?:했다|완료|식|$)|공사(?:에)?착수(?:했다|$)|첫삽(?:떴다|$)", flat):
                return "honam_project_execution_priority_land_started"
        if re.search(r"(?:첫(?:번째)?|1호)팹", flat):
            if re.search(r"준공(?:했다|완료|식|$)", flat):
                return "honam_project_execution_first_fab_completed"
            if re.search(r"착공(?:했다|완료|식|$)", flat):
                return "honam_project_execution_first_fab_started"
    if "광주" in flat and "군공항" in flat and "이전" in flat:
        if "주민투표" in flat and re.search(r"(?:투표요구|투표를요구)(?:했다|$)", flat):
            return "honam_project_execution_airport_vote_requested"
        if re.search(r"이전부지(?:를|가)?최종선정(?:됐다|했다|$)", flat):
            return "honam_project_execution_airport_final_site"
    return ""


def _is_material_event(item):
    if _project_execution_family(item):
        return True
    if _reviewed_policy_meeting_family(item):
        return True
    if _reviewed_cabinet_reprint(item) or _regional_cabinet_plan(item) or _regional_support_recovery_family(item):
        return True
    if _national_power_policy_hint(item.get("title") or item.get("headline")):
        return bool(_power_policy_event(item))
    if _entry_agreement_milestone(item) or _known_dec7_water_reprint(item):
        return True
    if _local_event_family(item):
        return True
    if _power_event(item):
        return True
    if _executive_visit_signal(item):
        return True
    text = _item_text(item)
    low = text.lower()
    strong = any(t.lower() in low for t in STRONG_TERMS)
    numbers = bool(_extract_numbers(text))
    official = any(t.lower() in low for t in OFFICIAL_HINTS) or item.get("source_status") == "공식자료"
    contextual = any(t.lower() in low for t in ["계획", "수요", "공급", "보고서", "발표", "협의", "로드맵"])
    return strong or official or (numbers and contextual)



# 2026-09-22 기자간담회까지 이미 공개된 호남 반도체 실행 로드맵.
# 기사 발행일이나 제목이 달라져도 아래 기존 상태를 재서술한 것만으로는 새 알림을 만들지 않는다.
KNOWN_ROADMAP_MARKERS = [
    "250만평", "63만평", "2027년 상반기", "2027년 하반기", "2028년 12월",
    "3.1gw", "6.3gw", "23km", "23㎞", "15만", "35만", "65만", "106만",
    "2030년 6월", "입주 협약", "입주협약", "팹 4기", "4기 기준", "2만3천명",
]

# 계획 재서술이 아니라 실제 단계가 바뀐 경우만 기존 로드맵 차단을 해제한다.
EXECUTION_UPGRADE_TERMS = [
    "협약 체결", "협약을 체결", "협약식 개최", "투자 확정", "투자계약",
    "최종 지정", "지정 고시", "착공식", "첫 삽", "공사 시작", "공사에 착수",
    "전원 인가", "공급 개시", "공급 시작", "준공 완료", "양산 개시", "양산 시작",
    "일정 변경", "일정이 변경", "연기 확정", "앞당기기로", "취소", "무산",
    "축소 확정", "확대 확정", "증설 확정",
]


def _local_housing_water_update(item):
    heading = _norm(item.get("title") or item.get("headline")).lower()
    topic = any(x in heading for x in ("호남", "광주", "반도체"))
    axis = any(x in heading for x in ("건설인력", "공공임대", "모듈러", "주거대책", "도심융합특구", "노바", "용수", "덕남정수장", "송수관", "동복댐"))
    material = any(x in heading for x in ("필요", "검토", "지시", "예비시행자", "예비사업시행자", "가시화", "미편성", "미반영", "예산", "지방재정", "국비", "지방비", "사업비", "부담", "우려", "공급계획", "착공", "승인", "발주", "변경"))
    return topic and axis and material


def _local_title_identity(value):
    heading = _norm(value).rsplit(" - ", 1)[0]
    return re.sub(r"[^0-9a-z가-힣]", "", heading.casefold())


def _local_headline_execution(item):
    heading = _norm(item.get("title") or item.get("headline"))
    return any(term in heading for term in (
        "계약 체결", "계약체결", "협약 체결", "협약체결", "착공", "준공", "낙찰",
        "승인 완료", "지정 완료", "공급 개시", "입주 개시", "발주", "확정", "계획 변경",
        "증액", "감액", "취소", "연기", "중단", "무산"
    )) and not any(term in heading for term in (
        "착공 예정", "착공 계획", "준공 목표", "승인 목표", "발주 예정", "미확정"
    ))


def _local_plan_signature(item):
    """Merge reprints of the same quantified local proposal, never an execution upgrade."""
    if _local_headline_execution(item):
        return ""
    title = _local_title_identity(item.get("title") or item.get("headline"))
    if not any(s in title for s in ("반도체", "호남", "광주", "민형배")):
        return ""
    if "공공임대" in title and any(s in title for s in ("필요", "검토", "구상", "마련", "요구")):
        count = re.search(r"(?<!\d)(\d+)만(?:([0-9]+)천)?호", title)
        if count:
            value = int(count.group(1)) * 10000 + int(count.group(2) or 0) * 1000
            return f"honam_local_housing_rental_need_{value}"
        count = re.search(r"(?<!\d)(\d{4,6})호", title)
        if count:
            return f"honam_local_housing_rental_need_{int(count.group(1))}"
    if "덕남정수장" in title and ("2배" in title or ("22만" in title and "44만" in title)):
        return "honam_local_water_deoknam_double_plan"
    return ""


def _local_publication_day(item):
    raw = _norm(item.get("published"))
    if not raw:
        return None
    try:
        value = email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError, OverflowError):
        try:
            value = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.timezone(dt.timedelta(hours=9)))
    return value.astimezone(dt.timezone(dt.timedelta(hours=9))).date()


def _local_url_identity(value):
    parsed = urlparse(str(value or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return ""
    return (parsed.hostname.lower().removeprefix("www."), parsed.path.rstrip("/"))


def _same_nov25_housing_hearing(item, incident, published):
    """Recognize the particular budget hearing, not housing news in general."""
    if incident != dt.date(2026, 11, 25) or not published or abs((published-incident).days) > 2:
        return False
    # Match original source content only, not our generated reason/impact.
    body = " ".join([str(item.get(k) or "") for k in ("title", "headline", "description", "body_excerpt")])
    body += " " + " ".join(str(x) for x in (item.get("fact_lines") or []))
    text = re.sub(r"\s+", "", body).casefold()
    hearing = "2027년도본예산안심사" in text or "2027년본예산안심사" in text
    dated = bool(re.search(r"(?:11월)?25일", text))
    housing = "민간임대주택" in text and "모듈러" in text and ("부족" in text or "따라가지못" in text) and "검토" in text
    liaison = "5개자치구" in text and ("광주도시공사" in text or "한국토지주택공사" in text)
    needs = all(x in text for x in ("국제학교", "도로", "용수"))
    draft = "초안" in text and ("올해말" in text or "연말" in text or "2026년말" in text)
    if any(word in text for word in ("확정됐다", "계약을체결", "공사에착수", "공급을개시", "협의체를구성했다", "예산을확보했다", "일정을변경")):
        return False
    # Only match variants of the actual hearing report whose known main facts
    # agree. Other housing proposals remain independently eligible.
    return hearing and dated and housing and liaison and needs and draft


def _registered_local_recovery_family(item):
    """Use reviewed same-incident aliases and stable proposal facts; not broad topic suppression."""
    if item.get("intake_verified") or _local_headline_execution(item):
        return ""
    signature = _local_plan_signature(item)
    title = _local_title_identity(item.get("title") or item.get("headline"))
    published = _local_publication_day(item)
    try:
        entries = json.loads((ROOT / "data/honam_verified_event_intake.json").read_text(encoding="utf-8")).get("events", [])
    except (OSError, ValueError, TypeError):
        return ""
    for entry in entries:
        if not entry.get("recovery"):
            continue
        family = str(entry.get("event_family") or "")
        if not family.startswith(("honam_settlement_lead_", "honam_water_lead_")):
            continue
        if signature and signature in entry.get("covered_plan_signatures", []):
            return family
        known_urls = {_local_url_identity(url) for url in entry.get("covered_article_urls", [])}
        known_urls.discard("")
        if _local_url_identity(item.get("url")) in known_urls:
            return family
        if family == "honam_settlement_lead_20261125_housing_budget_recovery":
            try:
                incident_day = dt.date.fromisoformat(entry["event_date_kst"])
            except (KeyError, TypeError, ValueError):
                incident_day = None
            if _same_nov25_housing_hearing(item, incident_day, published):
                return family
        if published and title:
            try:
                incident = dt.date.fromisoformat(entry["event_date_kst"])
            except (KeyError, TypeError, ValueError):
                continue
            # Titles alone cannot identify a different day's substantive event.
            if published == incident and title in {_local_title_identity(t) for t in entry.get("covered_title_aliases", [])}:
                return family
    return ""


def _local_event_family(item):
    return _registered_local_recovery_family(item) or _local_plan_signature(item)


def _registered_entry_agreement_alias(item):
    """Match only a reviewed article/incident, never a whole topic."""
    pub = _local_publication_day(item)
    heading = _norm(item.get("title") or item.get("headline"))
    title = _local_title_identity(heading).removeprefix("단독").removesuffix("종합")
    # A genuinely new execution or revised date must remain eligible.
    if any(word in heading for word in ("체결 완료", "체결했다", "서명했다", "개최일 확정", "일정 확정", "취소", "무산", "철회", "착공했다")):
        return ""
    try:
        entries = json.loads((ROOT / "data/honam_verified_event_intake.json").read_text(encoding="utf-8")).get("events", [])
    except (OSError, ValueError, TypeError):
        return ""
    for entry in entries:
        family = str(entry.get("event_family") or "")
        if not family.startswith("honam_fab_lead_entry_agreement_"):
            continue
        try:
            day = dt.date.fromisoformat(entry["event_date_kst"])
        except (KeyError, TypeError, ValueError):
            continue
        if not pub or abs((pub-day).days) > 3:
            continue
        urls = {_local_url_identity(url) for url in entry.get("covered_article_urls", [])}
        urls.discard("")
        url = str(item.get("url") or "")
        parsed = urlparse(url)
        msn_id = re.search(r"/ar-([A-Za-z0-9]+)$", parsed.path)
        syndicated = (parsed.hostname or "").lower().endswith(".msn.com") and msn_id and msn_id.group(1) in entry.get("covered_syndication_ids", [])
        aliases = {_local_title_identity(x).removeprefix("단독").removesuffix("종합") for x in entry.get("covered_title_aliases", [])}
        if _local_url_identity(url) in urls or syndicated or (title and title in aliases):
            return family
    return ""


def _entry_agreement_milestone(item):
    """An entry agreement is not a site visit, old roadmap, or investment order."""
    if item.get("intake_verified"):
        return None
    title = _norm(item.get("title") or item.get("headline"))
    desc = _norm(item.get("description"))
    heading = re.sub(r"\s+", "", title).casefold()
    lead = title + " " + desc[:400]
    flat = re.sub(r"\s+", "", lead).casefold()
    joint = "이재용" in heading and "최태원" in heading and any(x in heading for x in ("광주행", "광주방문", "입주협약"))
    reviewed_alias = _registered_entry_agreement_alias(item)
    if not (("입주협약" in flat or "입주협약식" in flat) or joint or reviewed_alias):
        return None
    if not any(x in flat for x in ("호남", "광주", "전남광주")):
        return None
    if not (joint or any(x in flat for x in ("반도체", "삼성", "하이닉스", "삼전닉스"))):
        return None
    if any(x in heading for x in ("무산", "취소", "철회")) and "입주협약" in heading:
        return "honam_entry_agreement_cancelled", 2
    future = any(x in heading for x in ("예정", "전망", "가능성", "추진", "유력", "초읽기", "가시권", "임박", "협의", "조율", "앞두", "거론", "내달", "다음달", "내년", "순연", "연기", "지연", "미확정", "확정전"))
    if "입주협약" in heading and not future and (
        re.search(r"입주협약(?:서|식|을|이)?(?:공동)?(?:체결|서명)(?:했다|완료|식개최|$|…|[,·])", heading)
        or any(x in heading for x in ("입주협약체결완료", "입주협약서서명", "입주협약체결식개최"))
    ):
        return "honam_entry_agreement_signed", 3
    pub = _local_publication_day(item)
    # Prefer dates attached to the agreement itself. A 2030 production
    # date, construction date, or another milestone cannot become its date.
    target = None
    sentences = [title]
    sentences += [part for part in re.split(r"(?<=[.!?。])\s+|[;\n]", desc[:400])
                  if any(x in re.sub(r"\s+", "", part) for x in ("입주협약", "입주협약식"))]
    for sentence in sentences:
        clean = re.sub(r"\s+", "", sentence)
        if pub:
            rel = re.search(r"(?:내년|다음해)(\d{1,2})월(?:(\d{1,2})일)?", clean)
            if rel:
                day = int(rel.group(2) or 0)
                if day and re.match(r"(?:~|∼|～|–|—|-|부터|에서)\d{1,2}", clean[rel.end():]):
                    day = 0
                target = (pub.year+1, int(rel.group(1)), day)
                break
            rel = re.search(r"(?:내달|다음달)(?:(\d{1,2})일)?", clean)
            if rel:
                day = int(rel.group(1) or 0)
                if day and re.match(r"(?:~|∼|～|–|—|-|부터|에서)\d{1,2}", clean[rel.end():]):
                    day = 0
                target = (pub.year+(pub.month==12), pub.month%12+1, day)
                break
        for match in re.finditer(r"(20\d{2})\s*년\s*(\d{1,2})\s*월(?:\s*(\d{1,2})\s*일)?", sentence):
            year, month, day = (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))
            if pub and (year < pub.year or year > pub.year+1):
                continue
            vicinity = sentence[max(0,match.start()-32):match.end()+32]
            if any(word in vicinity for word in ("양산", "팹 착공", "팹 준공", "전원 인가")) and not re.search(r"입주\s*협약(?:식)?\s*(?:은|이|일정)?\s*20\d{2}", vicinity):
                continue
            if any(x in re.sub(r"\s+", "", vicinity) for x in ("입주협약", "입주협약식")) or (sentence == title and joint):
                target = (year, month, day)
                break
        if target:
            break
        if pub and pub.year == 2026 and pub.month == 12 and "1월" in clean and ("입주협약" in clean or (sentence == title and joint)):
            jan = re.search(r"1월(\d{1,2})일", clean)
            day = int(jan.group(1)) if jan and not re.match(r"(?:~|∼|～|–|—|-|부터|에서)\d{1,2}", clean[jan.end():]) else 0
            target = (2027, 1, day)
            break
    if not target and pub and "입주협약" in heading and any(x in flat for x in ("순연", "연기", "늦어", "미뤄", "지연")) and dt.date(2026,12,6) <= pub <= dt.date(2026,12,8):
        # The Dec 7 mayor confirmed the earlier date slipped; the January
        # outlook comes from other reviewed reports, not this statement.
        target = (2027, 1, 0)
    if target:
        year, month, day = target
        if not 1 <= month <= 12 or not 0 <= day <= 31:
            return None
        if day:
            try:
                dt.date(year, month, day)
            except ValueError:
                return None
        key = f"honam_fab_lead_entry_agreement_{year:04d}{month:02d}" + (f"{day:02d}" if day else "")
        # Even a date is not a signed agreement. Only a source-confirmed
        # official scheduling announcement can raise the preliminary state.
        level = 2 if item.get("source_status") == "공식자료" and any(x in heading for x in ("일정확정", "개최일확정", "개최확정")) else 1
        return key, level
    if reviewed_alias:
        return reviewed_alias, 1
    return None


def _known_dec7_water_reprint(item):
    """Previously sent 20→30만t proposal (messages 258–260), not a new approval."""
    if item.get("intake_verified") or item.get("source_status") == "공식자료":
        return False
    pub = _local_publication_day(item)
    if not pub or not dt.date(2026,12,6) <= pub <= dt.date(2026,12,9):
        return False
    title = _local_title_identity(item.get("title") or item.get("headline")).removesuffix("종합")
    known = (
        "호남반도체용수공급계획재조정하수재이용수확대추진",
        "호남반도체용수공급계획조정하수재이용수확대추진",
        "호남반도체산단용수공급계획재조정하수재이용수30만t확대",
        "호남반도체하수재이용수기업요구맞춰30만t공급추진",
    )
    return title in known


def _is_known_baseline_only(item):
    if _project_execution_family(item):
        return False
    if _reviewed_policy_meeting_family(item):
        return False
    if _reviewed_cabinet_reprint(item) or _regional_cabinet_plan(item) or _regional_support_recovery_family(item):
        return False
    if _power_policy_event(item):
        return False
    # An independently reviewed, expressly non-confirmed schedule lead is not a
    # mere 2026-09-22 roadmap reprint even if it cites several old figures.
    # Generic RSS articles do not get this privileged bypass.
    if item.get("intake_verified") is True and item.get("event_phase") == "lead" and str(item.get("event_family") or "").startswith(("honam_fab_lead_", "honam_settlement_lead_", "honam_water_lead_")):
        return False
    if _entry_agreement_milestone(item) or _known_dec7_water_reprint(item):
        return False
    if _local_event_family(item) or _local_housing_water_update(item):
        return False
    # 회장의 신규 현장방문은 과거 팹 로드맵 수치를 함께 언급해도 별개 사건이다.
    if _executive_visit_signal(item):
        return False
    text = _item_text(item)
    low = text.lower()

    # 실제 체결·착공·공급개시·일정변경처럼 실행 상태가 변했으면 반드시 통과시킨다.
    if any(term.lower() in low for term in EXECUTION_UPGRADE_TERMS):
        return False

    # 9/22에 공개된 수치·일정을 여러 개 다시 묶어 쓴 후속기사는 같은 로드맵의 재서술이다.
    marker_hits = {marker.lower() for marker in KNOWN_ROADMAP_MARKERS if marker.lower() in low}
    if "반도체" in low and len(marker_hits) >= 2:
        return True

    # 250만평 + 삼성/SK 입주협약 '추진·계획' 조합도 이미 공개된 상태다.
    if "250만평" in low and ("입주 협약" in low or "입주협약" in low) and (
        "삼성" in low or "sk하이닉스" in low or "하이닉스" in low
    ):
        return True


    # Published baseline: first 1-2 fabs by 2029 is a target, not a
    # confirmed completion or a newly signed investment contract.
    # Actual construction, contract, permit or schedule change still passes.
    if re.search(
        r"2029\s*년(?:\s*말)?[^\n]{0,50}(?:첫\s*팹|팹\s*[12]\s*기?|반도체\s*팹)[^\n]{0,50}(?:완공|준공)"
        r"|(?:첫\s*팹|반도체\s*팹|팹\s*[12]?\s*기?)[^\n]{0,50}2029\s*년[^\n]{0,50}(?:완공|준공)",
        low, re.I,
    ) and any(word in low for word in ("목표", "예정", "계획", "추진", "전망")):
        return True

    # 2030년 6월 첫 양산 목표의 단순 재인용도 차단한다.
    if re.search(r"2030(?:년)?(?:\s*6월)?[^\n]{0,50}양산|양산[^\n]{0,50}2030(?:년)?(?:\s*6월)?", text, re.I):
        return True

    return False


def _is_proposal_only(item):
    text = _item_text(item).lower()
    proposal = any(t.lower() in text for t in PROPOSAL_ONLY_TERMS) or ("의원" in text and "제안" in text)
    adopted = any(t.lower() in text for t in PROPOSAL_ADOPTION_TERMS)
    return proposal and not adopted


def _action_level(item):
    if _reviewed_policy_meeting_family(item):
        return 2 if item.get("intake_verified") else 1
    if _project_execution_family(item):
        return 3 if item.get("source_status") == "공식자료" else 2
    if _reviewed_cabinet_reprint(item):
        return 1
    if _regional_cabinet_plan(item):
        return 2
    if _regional_support_recovery_family(item):
        return 1
    # A forecast/conflicting media report can never be marked as executed
    # merely because its text says "착공", "확정 전", or mentions a signed contract.
    if item.get("intake_verified") is True and item.get("event_phase") == "lead" and str(item.get("event_family") or "").startswith(("honam_fab_lead_", "honam_settlement_lead_", "honam_water_lead_")):
        return 1
    entry = _entry_agreement_milestone(item)
    if entry:
        return entry[1]
    if _known_dec7_water_reprint(item):
        return 1
    if _local_event_family(item):
        return 1
    power = _power_event(item)
    if power:
        return power['level']
    executive_signal = _executive_visit_signal(item)
    if executive_signal:
        return executive_signal
    text = _item_text(item).lower()
    if _local_housing_water_update(item):
        heading = _norm(item.get("title") or item.get("headline")).lower()
        if any(word in heading for word in ("검토", "필요", "목표", "예정", "구상", "계획", "추진")) and not any(word in heading for word in ("체결 완료", "승인 완료", "지정 완료", "실제 착공", "공급 개시")):
            return 1
    if any(re.search(pattern, text, flags=re.I) for pattern in ACTION_EXECUTION_PATTERNS):
        return 3
    if any(term.lower() in text for term in ACTION_COMMITTED_TERMS):
        return 2
    # 공식 보고서나 보도에서 확인된 지연·부족·우려도 시간표/실패모드의 실제 상태 신호다.
    if any(term.lower() in text for term in ACTION_RISK_TERMS):
        return 2
    if any(term.lower() in text for term in ACTION_PLAN_TERMS):
        return 1
    return 0


def _event_family(item):
    reviewed = _reviewed_policy_meeting_family(item)
    if reviewed:
        return reviewed
    execution = _project_execution_family(item)
    if execution:
        return execution
    regional = _reviewed_cabinet_reprint(item) or _regional_cabinet_plan(item) or _regional_support_recovery_family(item)
    if regional:
        return regional
    # Stable incident key for reviewed preliminary developments.  Never use
    # the broader 2030 roadmap family or a fresh news URL as its identity.
    if item.get("intake_verified") is True and item.get("event_phase") == "lead" and str(item.get("event_family") or "").startswith(("honam_fab_lead_", "honam_settlement_lead_", "honam_water_lead_")):
        return str(item["event_family"])
    entry = _entry_agreement_milestone(item)
    if entry:
        return entry[0]
    if _known_dec7_water_reprint(item):
        return "honam_water_reuse_plan_20261207"
    local_family = _local_event_family(item)
    if local_family:
        return local_family
    power = _power_event(item)
    if power:
        return power['family']
    # 보도 매체·기사 URL이 아니라 인물·현장방문일을 사건 식별자로 사용한다.
    family = _norm(item.get("event_family"))
    if family.startswith("honam_") and "_site_visit_" in family and _executive_visit_signal(item):
        return family
    if _executive_visit_signal(item):
        actor = _executive_visit_actor(item)
        date = _executive_visit_date(item)
        if actor and actor[0] == "sk_chair":
            return "honam_sk_chair_site_visit_" + date
        return "honam_" + actor[0] + "_site_visit_" + date
    text = _item_text(item).lower()
    if "반도체" in text and ("반도체도시과" in text or "반도체도시정주팀" in text):
        return "honam_settlement_governance"
    if "반도체" in text and ("의료" in text or "병원" in text or "응급" in text) and "정주" in text:
        return "honam_settlement_healthcare"
    # 9/29 메가프로젝트 점검회의와 후속 보도를 하나의 사건군으로 묶는다.
    if "반도체" in text and (
        ("메가프로젝트" in text and ("정주" in text or "군공항" in text))
        or ("계통관리변전소" in text and "10월 1" in text)
        or ("2028년 중순" in text and ("재검토" in text or "당길" in text))
    ):
        return "honam_megaproject_20260929"
    # 같은 기자차담회/로드맵을 제목만 바꿔 쓴 보도는 한 사건으로 묶는다.
    if "반도체" in text and "2030" in text and "양산" in text and any(
        marker in text for marker in ["2027", "2028", "3.1gw", "6.3gw", "15만", "35만", "65만", "106만", "63만평", "208만"]
    ):
        return "honam_execution_roadmap"
    if "입법조사처" in text and "용수" in text and any(marker in text for marker in ["우려", "안정성", "댐", "가뭄"]):
        return "honam_water_supply_risk"
    return ""

def _verification_level(items):
    if any(i.get("_kind") == "official" or i.get("source_status") == "공식자료" for i in items):
        return 3
    independent = {
        _power_source(i) for i in items
        if _power_source(i) and _power_source(i) not in ("google 뉴스", "google 뉴스 경유", "bing", "웹 검색")
        and "사용자 제공" not in str(i.get("body_status") or "")
    }
    if len(independent) >= 2:
        return 2
    return 1


def _verification_status(level):
    return {
        3: "공식자료 확인",
        2: "복수 보도 교차확인",
        1: "단일 보도·공식 미확정",
    }.get(int(level or 0), "확인 필요")


def _summarize_event(items):
    if any(_executive_visit_signal(i) for i in items):
        main = next(i for i in items if _executive_visit_signal(i))
        actor = _executive_visit_actor(main)
        name = actor[1] if actor else "반도체 기업 경영진"
        completed = any(_executive_visit_signal(i) >= 3 for i in items)
        if completed:
            briefing = " ".join(_item_text(i) for i in items)
            has_scale = bool(re.search(r"3\s*분의\s*2|3분의2", briefing))
            has_early_start = all(x in briefing for x in ("착공", "전력", "용수"))
            if has_scale and has_early_start:
                return name + ", 광주 군공항 방문 완료·팹 규모 및 선착공 구상 발언"
            if has_scale:
                return name + ", 광주 군공항 방문 완료·팹 규모 구상 발언"
            if has_early_start:
                return name + ", 광주 군공항 방문 완료·착공 속도 관련 발언"
            return name + ", 광주 군공항 팹 예정지 현장 방문 완료 보도"
        if actor and actor[0] == "sk_chair" and _executive_visit_date(main) == "20261009":
            return "최태원 SK그룹 회장, 10월 9일 광주 군공항 팹 예정지 방문 예정"
        return name + ", 호남 반도체 부지 현장 방문 예정"
    text = " ".join(_item_text(i) for i in items)
    low = text.lower()
    points = []
    if "2028년 중순" in low and ("재검토" in low or "당길" in low):
        points.append("광주 군공항 임시이전 완료시기(2028년 중순)를 더 앞당기도록 재검토 지시")
    if "계통관리변전소" in low and "10월 1" in low:
        points.append("호남권 계통관리변전소 지정 10월 1일 해제")
    if "정주" in low and ("묶어서" in low or "하나의 계획" in low or "동시 진행" in low):
        points.append("산업단지와 정주여건을 사업 초기부터 함께 추진")
    if points:
        return " / ".join(points[:3])
    for item in items:
        title = _norm(item.get("title")) or _norm(item.get("headline"))
        if title:
            return title
    return "호남 반도체 관련 상태 변화"


def _refine_report_stages(item, ordered):
    """Stage labels are direct event facts, not incidental keyword matches."""
    if item.get("intake_verified"):
        return
    heading = _norm(item.get("title") or item.get("headline"))
    texts = [heading]
    for evidence in ordered:
        for field in ("title", "headline", "description", "detail"):
            texts.extend(re.split(r"(?<=[.!?])\s+|\n+", str(evidence.get(field) or "")))
        texts.extend(str(fact) for fact in evidence.get("fact_lines") or [])
    def explicit(*terms):
        return any(all(any(term in line.casefold() for term in alternatives) for alternatives in terms) for line in texts)
    original = list(item.get("stages") or [])
    stages = list(original)
    # An official LH page with a specific stage is already explicitly mapped.
    fixed = {ev.get("stage") for ev in ordered if ev.get("_kind") == "official" and ev.get("stage")}
    checks = {
        "1_용역선정_현지조사": explicit(("환경영향평가", "기후변화영향평가", "장록", "jangrok"), ("용역", "현지조사", "현장조사", "낙찰", "선정", "계약", "착수", "개찰")),
        "2_수량수질_조사범위": explicit(("장록", "jangrok"), ("수량", "수질", "유량", "수위", "지하수", "취수", "방류", "조사범위", "저감대책", "생태계", "수생태", "조사 지점")),
        "3_람사르_심사결과": explicit(("람사르", "ramsar"), ("등록", "등재", "심사", "보완", "승인", "지정", "신청")),
    }
    stages = [stage for stage in stages if stage in fixed or stage not in checks or checks[stage]]
    housing = any(x in heading for x in ("건설인력", "공공임대", "주거대책", "모듈러", "정주", "도심융합특구", "주거벨트", "노바", "주거·연구", "주거·업무", "주거 복합", "주거 연구", "배후도시", "배후주거", "배후 주거"))
    water = any(x in heading for x in ("덕남정수장", "송수관", "동복댐", "산업용수", "반도체 용수"))
    fab = bool(re.search(r"(?:팹|반도체\s*(?:공장|생산시설))[^.!?]{0,18}(?:착공|준공|양산|투자계약|건설계약)", heading))
    if (housing or water) and not fab and "6_산단투자_기업일정" not in fixed:
        stages = [stage for stage in stages if stage != "6_산단투자_기업일정"]
    if housing and not water and not any(x in heading for x in ("전력", "용수", "정수장", "송수관", "도로", "교통", "의료", "학교", "전원 인가")):
        stages = [stage for stage in stages if stage != "5_기반시설_생활SOC" or stage in fixed]
    if stages != original:
        labels = {"1_용역선정_현지조사": "① 용역업체 선정·현지조사",
                  "2_수량수질_조사범위": "② 장록습지 수량·수질",
                  "3_람사르_심사결과": "③ 람사르 등록 심사",
                  "4_정주주거_배후도시": "④ 정주·주거·배후도시",
                  "5_기반시설_생활SOC": "⑤ 전력·용수·교통·생활 인프라",
                  "6_산단투자_기업일정": "⑥ 산단·기업투자·팹 일정"}
        item["stages"] = stages
        item["stage_labels"] = [labels[s] for s in stages if s in labels]
    reason = str(item.get("reason") or "")
    if "람사르" in reason and "3_람사르_심사결과" not in stages:
        item["reason"] = (
            "개발계획·실시계획 승인 여부" if housing else
            "전력·용수 설계·발주·공사 일정" if "5_기반시설_생활SOC" in stages else
            "산단 지정·인허가 및 기업 투자 일정" if "6_산단투자_기업일정" in stages else ""
        )
    if water and "5_기반시설_생활SOC" in stages and "2_수량수질_조사범위" not in stages:
        if "장록" in str(item.get("reason") or "") or "람사르" in str(item.get("reason") or ""):
            item["reason"] = "용수원·정수시설·송수관의 재원, 발주, 준공 및 공급 일정 확인"
        if "전원 인가" in str(item.get("impact") or ""):
            item["impact"] = "산업용수 공급 준비 및 일정 영향"


def _merge_group(items):
    ordered = sorted(
        items,
        key=lambda i: (
            -_action_level(i),
            0 if (i.get("_kind") == "official" or i.get("source_status") == "공식자료") else 1,
            0 if i.get("recovery") and i.get("intake_verified") else 1,
            _norm(i.get("published")),
        ),
    )
    first = dict(ordered[0])
    evidence = []
    seen = set()
    merged_stages = []
    merged_labels = []
    for it in ordered:
        for stage in it.get("stages", []) or ([it.get("stage")] if it.get("stage") else []):
            if stage and stage not in merged_stages:
                merged_stages.append(stage)
        for label in it.get("stage_labels", []):
            if label and label not in merged_labels:
                merged_labels.append(label)
        url = _norm(it.get("url"))
        source = _norm(it.get("source")) or _norm(it.get("source_status")) or "근거자료"
        key = (source, url)
        if key in seen:
            continue
        seen.add(key)
        evidence.append({"source": source, "url": url, "published": _norm(it.get("published")), "body_status": it.get("body_status", "")})
    level = _verification_level(ordered)
    evidence.sort(key=lambda ev: (1 if "news.google.com" in str(ev.get("url") or "") else 0))
    first["evidence_count"] = len(evidence)
    first["evidence_sources"] = evidence
    for field in ("summary_lines", "detail_lines", "fact_lines"):
        first[field] = list(dict.fromkeys(str(line) for it in ordered for line in (it.get(field) or []) if str(line).strip()))
    first["action_level"] = max((_action_level(it) for it in ordered), default=0)
    if first.get("alert_type") != "선행경보" and (first["action_level"] <= 1 or level == 1):
        first["alert_type"] = "선행경보"
        first["inferred_lead_label"] = True
    first["verification_level"] = level
    first["verification_status"] = (
        _verification_status(level) + " · 실행·계약 확정 아님"
        if first.get("alert_type") == "선행경보" and not first.get("inferred_lead_label") else _verification_status(level)
    )
    first["source_status"] = first["verification_status"]
    first["stages"] = merged_stages
    first["stage_labels"] = merged_labels
    # 방문 장소에서 전력·용수를 논의할 예정이라는 내용은
    # 전력 공급량·용수 확보 상태 자체가 바뀌었다는 뜻이 아니다.
    executive_visit = any(_executive_visit_signal(i) for i in ordered)
    if executive_visit:
        first["stages"] = ["6_산단투자_기업일정"]
        first["stage_labels"] = ["⑥ 산단·기업투자·팹 일정"]
        completed = any(_executive_visit_signal(i) >= 3 for i in ordered)
        actor_info = next((_executive_visit_actor(i) for i in ordered if _executive_visit_signal(i)), None)
        actor_name = actor_info[1] if actor_info else "기업 경영진"
        first["impact"] = (
            actor_name + " 현장 방문 완료·투자계약 및 기반시설 공급은 별도 확정 필요"
            if completed else actor_name + " 현장 방문 예정·투자계약은 별도 확인"
        )
        first["reason"] = (
            "기존 임원진 부지 검토에서 회장 현장방문으로 진전. "
            "팹 규모 및 전력·용수보다 공사를 앞당길 가능성 발언은 "
            "확정 투자계약·착공일·전원 인가·용수 계약과 구분해야 함"
            if completed else
            "기존 임원진의 부지 검토 이후 경영진 방문으로 사업 검토가 진행 중. "
            "군공항 부지·전력·용수·인허가 실제 협의 결과는 후속 확인"
        )

    power_family = str(first.get("event_family") or _local_event_family(first) or "")
    if power_family.startswith(("honam_land_plan_disclosed_", "honam_civil_airport_plan_")) and first.get("intake_verified"):
        first["stages"] = ["2_수량수질_조사범위", "4_정주주거_배후도시", "6_산단투자_기업일정"] if power_family.startswith("honam_land_plan_disclosed_") else ["5_기반시설_생활SOC"]
        first["stage_labels"] = [label for key, label in (("2_수량수질_조사범위", "② 장록습지 수량·수질"), ("4_정주주거_배후도시", "④ 정주·주거·배후도시"), ("6_산단투자_기업일정", "⑥ 산단·기업투자·팹 일정"), ("5_기반시설_생활SOC", "⑤ 전력·용수·교통·생활 인프라")) if key in first["stages"]]
        first["verification_status"] = ("공고 등록 확인·복수 보도 대조(첨부 미확보)" if power_family.startswith("honam_land_plan_disclosed_") else "국토부 계획 발표 확인·고시는 복수 보도(관보 미확보)")
        first["source_status"] = first["verification_status"]
        first["alert_type"] = "신규 변화"
    elif power_family.startswith(("honam_project_schedule_", "honam_strategy_meeting_", "honam_airport_support_")) and first.get("intake_verified"):
        first["stages"] = ["6_산단투자_기업일정"]
        first["stage_labels"] = ["⑥ 산단·기업투자·팹 일정"]
        first["alert_type"] = "선행경보" if power_family.startswith("honam_project_schedule_") else "신규 변화"
        if power_family.startswith("honam_airport_support_"):
            first["verification_status"] = "지원지역 의결 공식 확인·고시는 복수 보도"
            first["source_status"] = first["verification_status"]
    elif power_family.startswith("honam_project_execution_"):
        first["stages"] = ["6_산단투자_기업일정"]
        first["stage_labels"] = ["⑥ 산단·기업투자·팹 일정"]
    elif power_family.startswith(("honam_policy_announced_", "honam_settlement_meeting_")) and first.get("intake_verified"):
        first["stages"] = ["6_산단투자_기업일정", "5_기반시설_생활SOC"] if power_family.startswith("honam_policy_announced_") else ["4_정주주거_배후도시"]
        first["stage_labels"] = [label for key, label in (("6_산단투자_기업일정", "⑥ 산단·기업투자·팹 일정"), ("5_기반시설_생활SOC", "⑤ 전력·용수·교통·생활 인프라"), ("4_정주주거_배후도시", "④ 정주·주거·배후도시")) if key in first["stages"]]
        first["alert_type"] = "신규 변화"
    elif power_family == "honam_fab_lead_entry_agreement_20270107" and first.get("intake_verified"):
        first["stages"] = ["6_산단투자_기업일정", "5_기반시설_생활SOC"]
        first["stage_labels"] = ["⑥ 산단·기업투자·팹 일정", "⑤ 전력·용수·교통·생활 인프라"]
        first["verification_status"] = "협약 예정일 복수 보도 대조 · 인터뷰 세부는 제공 본문 기준(독립 확인 전)"
        first["source_status"] = first["verification_status"]
        first["alert_type"] = "선행경보"
    elif power_family.startswith("honam_fab_lead_grid_procurement_") and first.get("intake_verified"):
        first["stages"] = ["5_기반시설_생활SOC"]
        first["stage_labels"] = ["⑤ 전력·용수·교통·생활 인프라"]
        first["verification_status"] = "개찰 완료는 보도 · 공고 재게시본 대조 · 계약 공식 결과 미확인"
        first["source_status"] = first["verification_status"]
        first["alert_type"] = "선행경보"
    elif power_family.startswith("honam_cabinet_land_plan_"):
        first["stages"] = ["6_산단투자_기업일정"]
        first["stage_labels"] = ["⑥ 산단·기업투자·팹 일정"]
        if not first.get("intake_verified"):
            first["impact"] = "산단 조성안 의결·실제 지정 고시 및 예타 면제, 기업 투자 확정은 별도"
            first["reason"] = "부지 규모 변경과 후속 인허가·입주협약·착공 확인"
    elif power_family.startswith(("honam_fab_lead_entry_agreement_", "honam_entry_agreement_")):
        first["stages"] = ["6_산단투자_기업일정"]
        first["stage_labels"] = ["⑥ 산단·기업투자·팹 일정"]
        if not first.get("intake_verified"):
            first["impact"] = "입주협약 일정·체결 단계 변화(별도 투자계약·착공 확인 필요)"
            first["reason"] = "기업별 공식 일정 및 협약문·부지·투자규모·건설 일정 확인"
    elif power_family.startswith(("honam_settlement_lead_", "honam_local_housing_")):
        first["stages"] = ["4_정주주거_배후도시"]
        first["stage_labels"] = ["④ 정주·주거·배후도시"]
    elif power_family.startswith("honam_water_lead_reuse_procurement_") and first.get("intake_verified"):
        first["stages"] = ["5_기반시설_생활SOC"]
        first["stage_labels"] = ["⑤ 전력·용수·교통·생활 인프라"]
        first["verification_status"] = "발주기관 공고문 재게시본 확인 · 낙찰·계약 미확인"
        first["source_status"] = first["verification_status"]
        first["alert_type"] = "선행경보"
    elif power_family.startswith(("honam_water_lead_", "honam_local_water_")):
        first["stages"] = ["5_기반시설_생활SOC"]
        first["stage_labels"] = ["⑤ 전력·용수·교통·생활 인프라"]
        if not first.get("recovery"):
            first["reason"] = "덕남정수장 개량 및 반도체 산업용수 공급계획의 실제 예산·발주·준공 여부 확인"
            first["impact"] = "산업용수 공급 준비 단계(공급 개시 확정 아님)"
    if power_family.startswith("honam_power_policy_"):
        first["stages"] = ["5_기반시설_생활SOC"]
        first["stage_labels"] = ["⑤ 전력·용수·교통·생활 인프라"]
        first["alert_type"] = "선행경보"
        first["verification_level"] = 2
        first["verification_status"] = "정부 정책 발표·독립 보도 대조(출처별 원문 확보 수준 확인)"
        first["source_status"] = first["verification_status"]
        if not first.get("intake_verified"):
            first["reason"] = "호남 첨단산업 전력수요에 연결된 국가 전력정책. 지역별 발전용량·입지·전원 인가 일정은 별도 확인"
            first["impact"] = "전력 공급 정책 변화·개별 발전사업 및 전원 인가 확정 아님"
    elif power_family.startswith("honam_power_"):
        first["stages"] = ["5_기반시설_생활SOC"]
        first["stage_labels"] = ["⑤ 전력·용수·교통·생활 인프라"]
        first["reason"] = (
            "발전설비·ESS·전력구매계약의 실제 사업 단계만 알림. "
            "기존 재생에너지·LNG 병행 구상과 2029년 팹 완공 목표는 확정 공급이나 전원 인가가 아님"
        )
        first["impact"] = "발전·전력공급 실행 단계 확인(전원 인가 여부는 별도)"
    summary = _norm(first.get("title")) if first.get("recovery") and first.get("intake_verified") else _summarize_event(ordered)
    if summary:
        first["title"] = summary
        first["headline"] = summary
    if len(evidence) > 1:
        first["source"] = " · ".join([e["source"] for e in evidence[:3]]) + (f" 외 {len(evidence)-3}곳" if len(evidence) > 3 else "")
    _refine_report_stages(first, ordered)
    return first


def main():
    if not ALERT_PATH.exists():
        print("event_filter: no alert candidate")
        return

    alert = json.loads(ALERT_PATH.read_text(encoding="utf-8"))
    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {}
    pending = json.loads(PENDING_PATH.read_text(encoding="utf-8")) if PENDING_PATH.exists() else dict(state)
    seen_event_keys = set(state.get("seen_event_keys", []))
    seen_event_levels = {str(k): int(v) for k, v in (state.get("event_status_levels") or {}).items()}
    seen_action_levels = {str(k): int(v) for k, v in (state.get("event_action_levels") or {}).items()}

    candidates = []
    for item in alert.get("official_changes", []):
        obj = dict(item)
        obj["_kind"] = "official"
        if _is_material_event(obj):
            candidates.append(obj)
    for item in alert.get("new_items", []):
        obj = dict(item)
        obj["_kind"] = "news"
        # 새 기사 자체가 아니라 실제 주제·상태 변화만 통과시킨다.
        # 기존 로드맵 재서술과 채택되지 않은 단순 제안은 알림 후보에서 제외한다.
        if _is_material_event(obj) and not _is_known_baseline_only(obj) and not _is_proposal_only(obj):
            candidates.append(obj)


    # Keep first credible report for later independent corroboration.
    # The upstream watcher marks article URLs as seen, so a single press item
    # would otherwise disappear before a second publisher reports the event.
    now_utc = dt.datetime.now(dt.timezone.utc)
    power_cache = {}
    for family, record in (state.get("power_pending_evidence") or {}).items():
        if not family.startswith("honam_power_"):
            continue
        try:
            created = dt.datetime.fromisoformat(record.get("updated_at_utc") or "")
            if created.tzinfo is None:
                created = created.replace(tzinfo=dt.timezone.utc)
            if now_utc - created > dt.timedelta(days=10):
                continue
        except (ValueError, TypeError):
            continue
        if not isinstance(record.get("items"), list):
            continue
        power_cache[family] = record

    groups = {}
    all_event_keys = []
    unresolved_visits = 0
    for item in candidates:
        family = _event_family(item)
        # Fail closed instead of promoting an undated press reprint to a
        # brand-new site visit. Wait for an explicit visit date or independently
        # registered event before notifying. Other execution events are kept.
        if family.endswith("_site_visit_unknown"):
            unresolved_visits += 1
            continue
        power = _power_event(item)
        if power:
            if power["phase"] == "baseline":
                continue
            item["_power_kind"] = power["kind"]
            item["_power_phase"] = power["phase"]
        key = hashlib.sha256(("family|" + family).encode("utf-8")).hexdigest()[:28] if family else _event_key(item)
        item["event_key"] = key
        item["event_family"] = family
        if not power:
            all_event_keys.append(key)
        groups.setdefault(key, []).append(item)


    for family, record in list(power_cache.items()):
        key = hashlib.sha256(("family|" + family).encode("utf-8")).hexdigest()[:28]
        if key in seen_event_keys:
            power_cache.pop(family, None)
            continue
        for item in record["items"]:
            if not isinstance(item, dict):
                continue
            obj = dict(item)
            if _power_event(obj) and _power_event(obj)["family"] == family:
                obj["event_family"] = family
                obj["event_key"] = key
                groups.setdefault(key, []).append(obj)

    new_groups = {}
    current_levels = dict(seen_event_levels)
    current_action_levels = dict(seen_action_levels)
    for key, items in groups.items():
        family = next((str(item.get("event_family") or "") for item in items if item.get("event_family")), "")
        if family.startswith("honam_power_"):
            # Never call one newspaper a confirmed LNG plant or signed PPA.
            evidence = {}
            for it in items:
                src = _power_source(it)
                if not src:
                    continue
                evidence[(src, str(it.get("url") or ""))] = it
            items = list(evidence.values())
            groups[key] = items
            level = _power_verification(items)
            if level < 2:
                power_cache[family] = {
                    "updated_at_utc": now_utc.isoformat(timespec="seconds"),
                    "items": [dict(it) for it in items[:8]],
                }
                continue
            power_cache.pop(family, None)
            all_event_keys.append(key)
        else:
            level = _verification_level(items)
        action_level = max((_action_level(item) for item in items), default=0)
        baseline_action = int(KNOWN_FAMILY_ACTION_LEVELS.get(family, 0))
        previous_level = int(seen_event_levels.get(key, 0))
        previous_action = max(int(seen_action_levels.get(key, 0)), baseline_action)

        current_levels[key] = max(level, previous_level)
        current_action_levels[key] = max(action_level, previous_action)

        is_new_key = key not in seen_event_keys
        action_upgrade = action_level > previous_action
        verification_upgrade = (
            previous_action > baseline_action
            and action_level >= previous_action
            and previous_level < 3
            and level == 3  # only a new primary official confirmation is an upgrade
        )
        genuinely_new = is_new_key and action_level > baseline_action

        # 새 기사/새 도메인만으로는 알리지 않는다.
        # 기존 기준선보다 행동·공식상태가 올라가거나, 이미 올라간 사건의 검증등급이 상승할 때만 재알림한다.
        if action_upgrade or verification_upgrade or genuinely_new:
            new_groups[key] = items

    final_news, final_official = [], []
    for key, items in new_groups.items():
        merged = _merge_group(items)
        merged["event_key"] = key
        merged["verification_upgrade"] = 0 < int(seen_event_levels.get(key, 0)) < 3 and int(merged.get("verification_level", 0)) == 3
        if any(i.get("_kind") == "official" or i.get("source_status") == "공식자료" for i in items):
            merged.pop("_kind", None)
            final_official.append(merged)
        else:
            merged.pop("_kind", None)
            final_news.append(merged)

    pending["seen_event_keys"] = list(dict.fromkeys(all_event_keys + list(seen_event_keys)))[:3000]
    pending["event_status_levels"] = current_levels
    pending["event_action_levels"] = current_action_levels
    pending["power_pending_evidence"] = power_cache
    pending["unresolved_visit_count_last_check"] = unresolved_visits
    pending["alert_basis"] = "topic_event_official_state_change"
    pending["article_role"] = "evidence_and_crosscheck_only"
    pending["baseline_guard"] = "canonical_url_title_dedupe_plus_family_action_level_state_machine"
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if unresolved_visits:
        print(f"event_filter: quarantined_undated_visit={unresolved_visits} reason=missing_event_date")
    if power_cache:
        print(f"event_filter: pending_power_evidence={len(power_cache)} waiting_for_independent_source")

    if not final_news and not final_official:
        ALERT_PATH.unlink(missing_ok=True)
        print(f"event_filter: suppressed={len(candidates)} reason=no_new_event_state")
        return

    alert["new_items"] = final_news
    alert["official_changes"] = final_official
    alert["new_count"] = len(final_news) + len(final_official)
    alert["alert_basis"] = "주제·사건·공식 상태 변화"
    alert["article_role"] = "감지 근거·교차검증"
    ALERT_PATH.write_text(json.dumps(alert, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"event_filter: new_events={alert['new_count']} evidence_candidates={len(candidates)}")


if __name__ == "__main__":
    main()
