#!/usr/bin/env python3
import datetime as dt
import email.utils
import hashlib
import html
import json
import pathlib
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

try:
    from . import rebellions_partner_currency as currency
except ImportError:
    import rebellions_partner_currency as currency

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE = ROOT / "data" / "rebellions_partner_watch_state.json"
OUT = ROOT / "out"
OUT.mkdir(parents=True, exist_ok=True)
ALERT = OUT / "rebellions_partner_watch_alert.md"
PENDING = OUT / "rebellions_partner_watch_pending_state.json"
STATUS = OUT / "rebellions_partner_watch_status.md"
SOURCE_HEALTH = OUT / "rebellions_partner_watch_source_health.json"

UA = "Mozilla/5.0 (compatible; RebellionsPartnerWatch/1.1; +https://github.com/qedgwangju-dot/khs-watch)"
FETCH_STATS = {}


def reset_fetch_stats():
    FETCH_STATS.clear()
    FETCH_STATS.update({
        "official_ok": 0, "official_content_ok": 0, "official_expected": 10, "official_total_pages": None, "google_ok": 0,
        "official_errors": [], "google_errors": [], "google_results": [],
        "official_blocked": False, "official_skipped": 0, "google_blocked": False,
    })


reset_fetch_stats()

ACTION_TERMS = [
    "협력", "업무협약", "mou", "파트너", "공동개발", "공동 개발", "공동사업", "공동 사업",
    "공급", "수주", "계약", "도입", "채택", "상용", "출시", "양산", "생산",
    "실증", "poc", "검증", "고객", "제휴", "납품", "선정", "탑재", "장착",
    "투자", "지분", "인수", "합병", "유통", "총판", "var"
]
SUBJECT_TERMS = ["리벨리온", "rebellions", "rebel", "atom-max", "atom max", "atom"]

SPECULATION_TERMS = [
    "특징주", "관련주", "부각", "기대감", "가능성", "검토", "논의", "거론",
    "상한가", "급등", "주가", "인수 가능", "ipo 부각"
]

FOREIGN_PARTNER_MARKERS = [
    "arm", "marvell", "기가컴퓨팅", "giga computing", "gigabyte", "페가트론", "pegatron",
    "토멘디바이스", "tomen devices", "aramco", "아람코", "wa'ed", "말레이시아 주정부"
]

KNOWN_KOREAN_PARTNERS = [
    "삼성전자", "sk텔레콤", "skt", "kt cloud", "kt클라우드", "네이버클라우드", "nhn클라우드",
    "세미파이브", "에이디테크놀로지", "코아시아세미", "큐알티", "코난테크놀로지",
    "코오롱베니트", "이글루코퍼레이션", "슈퍼브에이아이", "솔트룩스", "스탠다드에너지",
    "엘리스그룹", "이노뎁", "루닛", "워트인텔리전스", "cck솔루션", "에코피스",
    "베슬ai", "엑셈", "시즐", "라이너", "kb금융", "가비아", "제이디원",
    "아이에이", "아이에이클라우드", "몬드리안에이아이", "스퀴즈비츠", "비투엔", "모레",
    "한국정보통신기술협회", "tta", "한국컴퓨팅산업협회",
    "한국전력", "한국전력공사", "한전", "kepco"
]

GOOGLE_QUERIES = [
    '리벨리온 (협력 OR 업무협약 OR MOU OR 파트너 OR 공동개발 OR 경제협력위원회 OR 경협위)',
    '리벨리온 (공급 OR 수주 OR 계약 OR 도입 OR 채택 OR 상용화 OR 양산)',
    '리벨리온 (NPU OR Rebel OR ATOM) (고객 OR 서버 OR 클라우드 OR 데이터센터 OR 변전소 OR 관제 OR 공공기관 OR 산업단지)',
    'Rebellions (partnership OR MOU OR supply OR contract OR deployment OR production OR equity OR investment OR funding)',
    '리벨리온 (투자 OR 투자유치 OR 지분 OR 출자 OR 인수 OR 합병)',
    '"리벨리온" ("전략적 투자" OR "투자 유치" OR "지분 투자" OR "투자 참여" OR "삼성카탈리스트펀드" OR "삼성 카탈리스트 펀드" OR "Samsung Catalyst Fund")'
]


def now_kst():
    return dt.datetime.now(ZoneInfo("Asia/Seoul"))


def fetch_text(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
        charset = r.headers.get_content_charset() or "utf-8"
    return data.decode(charset, errors="replace")


def norm_text(value):
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    value = re.sub(r"\s+", " ", value).strip()
    return value


def tg_html(value):
    return html.escape(str(value or ""), quote=True)


def norm_title(value):
    v = norm_text(value)
    # An explicit Investing.com syndication byline is not part of the headline.
    # Normalize only this provider's trailing attribution, not arbitrary "by" text.
    v = re.sub(r"\s+By\s+[A-Za-z][A-Za-z0-9 .&]{1,48}\s+-\s+Investing\.com(?:\s+한국어)?$", "", v)
    v = v.lower()
    # RSS providers may change only the publisher suffix (e.g. "- 디일렉" -> "- thelec.kr").
    # Strip that suffix before hashing so the exact same story cannot alert twice.
    v = re.sub(r"\s+-\s+[^-]{2,60}$", "", v)
    v = re.sub(r"\s*[-|]\s*(리벨리온|rebellions).*$", "", v)
    v = re.sub(r"[^0-9a-z가-힣]+", " ", v)
    return re.sub(r"\s+", " ", v).strip()


def key_for(title):
    return hashlib.sha256(norm_title(title).encode("utf-8")).hexdigest()[:24]


def canonical_url(value):
    value = norm_text(value)
    if not value:
        return ""
    try:
        p = urllib.parse.urlsplit(value)
        # Google News repeatedly exposes the same article with cosmetic query changes.
        query = "" if p.netloc.lower() == "news.google.com" else p.query
        return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), query, ""))
    except Exception:
        return value


# This high-materiality, named-investor lane is separate from general speculative
# coverage. An indicative investment amount and a transaction are not the same.
SAMSUNG_CAPITAL_HOSTS = (
    "sedaily.com", "yna.co.kr", "news1.kr", "news.einfomax.co.kr",
    "chosun.com", "koreatimes.co.kr", "hankyung.com", "mk.co.kr",
    "etnews.com", "thelec.kr", "mt.co.kr", "edaily.co.kr", "newsis.com",
    "reuters.com", "bloomberg.com", "rebellions.ai", "samsung.com",
    "samsungcatalyst.com",
)


def samsung_investment_phase(title, summary=""):
    head = norm_text(title).lower()
    text = head + " " + norm_text(summary).lower()
    if not re.search(r"리벨리온|\brebellions\b", head):
        return None
    investor = r"삼성\s*전자|samsung\s+electronics|삼성\s*카탈리스트\s*펀드|samsung\s+catalyst\s+fund"
    if not re.search(investor, head):
        # The short group name is accepted only with an explicitly identified fund.
        if not (re.search(r"삼성|\bsamsung\b", head) and re.search(investor, text)):
            return None
    if not re.search(r"투자|출자|지분|유상증자|\bequity\b|\binvest(?:ment|s|ed|ing)?\b|\bfunding\b|\bfinancing\b", head):
        return None
    if re.search(r"특징주|관련주|테마주|상한가|급등|주가|인수설", head):
        return None
    if re.search(r"시리즈\s*c|series\s*c|삼성벤처투자|삼성증권|samsung ventures", head) and not re.search(r"카탈리스트|catalyst|미국\s*법인|직접\s*투자|2억\s*달러|2655억|3[,.]?000억|3천억", head):
        return None
    if re.search(r"설비투자|시설투자|설비 투자|시설 투자", head) and not re.search(r"지분|출자|펀드|유상증자|equity", head):
        return None
    if re.search(r"(?:투자설|투자|출자|계약|협상)\s*(?:를|을|이|은|는|가)?\s*(?:철회|무산|중단|취소|결렬|부인)|투자\s*검토\s*(?:안|하지\s*않)|\b(?:deal|investment)\s+(?:cancelled|canceled|abandoned|denied)\b", head):
        return "cancelled", 3
    if "투자설" in head:
        return None
    # Require a direct equity/funding relationship, not both names appearing
    # alongside a general industry or equipment investment story.
    if not re.search(r"지분|출자|유상증자|투자금|투자계약|투자 계약|투자\s*유치|리벨리온\s*(?:에|의\s*주식)|\bequity\b|\bfunding\b|\bfinancing\b|invest(?:s|ed|ment)?\s+in\s+rebellions|[\d,.]+\s*(?:억\s*(?:원|달러|불)?|천억)|카탈리스트|catalyst", text, re.I):
        return None
    talks = bool(re.search(r"투자\s*(?:검토|추진|협의|논의|고려|예정|가능성)|(?:검토|협의|논의|협상)\s*(?:중|단계)|세부\s*조건.{0,12}(?:조율|협상|미확정|미정)|조건.{0,8}정해지지|계약.{0,8}(?:미체결|미확정)|\b(?:considering|in talks|plans to invest|potential investment|not finalized)\b", text))
    signing_future = bool(re.search(r"계약.{0,8}(?:체결|서명).{0,5}(?:예정|계획|추진|전망|예상|앞두고|미확인)|계약.{0,8}(?:미체결|미확정)|\b(?:expected|plans?)\s+to\s+sign\b", text))
    payment_future = bool(re.search(r"(?:납입|입금|투자\s*완료|투자\s*집행|투자\s*유치).{0,12}(?:예정|계획|전망|예상|미확인)|미납입|납입.{0,8}되지\s*않|\bexpected to close\b", text))
    approval_future = bool(re.search(r"(?:의결|승인|투자\s*결정|투자\s*확정).{0,5}(?:예정|계획|검토|추진|전망|예상)", text))
    paid = re.search(r"납입\s*완료|투자금.{0,10}(?:납입|수령|입금)\s*(?:완료|했다|확인)|투자\s*(?:집행|유치)\s*완료|투자\s*완료|\b(?:funding|investment|transaction)\s+(?:completed|closed)\b|\bhas raised\b", text)
    signed = re.search(r"(?:투자|출자|지분|신주|유상증자).{0,18}계약\s*(?:체결|서명)|(?:signed|executed)\s+(?:a\s+)?(?:definitive\s+)?(?:investment|equity|subscription)\s+agreement", text)
    approved = re.search(r"이사회.{0,15}(?:의결|승인)|(?:투자|출자)\s*(?:결정|승인|(?:참여\s*)?확정)|\bboard\s+(?:approved|approval)\b", text)
    if paid and not (payment_future or talks or signing_future):
        return "paid_report", 5
    # A signed agreement may legitimately have a future payment date.
    if signed and not (signing_future or talks):
        return "signed_report", 4
    if approved and not approval_future:
        return "decision_report", 3
    # '투자한다', '투자 단행' and a reported stake alone do not prove closing.
    return "negotiation", 2


def samsung_source_allowed(source_url, source=""):
    try:
        parsed = urllib.parse.urlsplit(norm_text(source_url))
        host = (parsed.hostname or "").lower()
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and any(host == domain or host.endswith("." + domain) for domain in SAMSUNG_CAPITAL_HOSTS)


def samsung_signature(title, summary=""):
    phase = samsung_investment_phase(title, summary)
    if not phase:
        return None
    text = norm_text(title).lower()
    # Explicitly distinct new rounds remain distinct from the original negotiation.
    suffix = "|separate_round" if re.search(r"별도\s*(?:신규\s*)?(?:투자|출자)|(?:2차|두\s*번째)\s*(?:투자|출자)|새로운\s*투자\s*라운드", text) else ""
    return "samsung_scf|capital|equity" + suffix + ("|cancelled" if phase[0] == "cancelled" else "")


def samsung_round_anchor(item):
    """Extend the dedup window only for the evidenced Dec-13 investment round."""
    if not samsung_signature(item.get("title"), item.get("summary", "")) == "samsung_scf|capital|equity":
        return None
    raw = item.get("published_kst") or item.get("first_seen_kst")
    try:
        day = dt.datetime.fromisoformat(raw).date()
    except (TypeError, ValueError):
        return None
    if not dt.date(2026, 12, 13) <= day <= dt.date(2027, 3, 31):
        return None
    text = norm_text(item.get("title")) + " " + norm_text(item.get("summary", ""))
    if day == dt.date(2026, 12, 13) or re.search(r"2\s*억\s*(?:달러|불)|2[,.]?655\s*억|3[,.]?000\s*억|3\s*천\s*억|5\s*조|카탈리스트|catalyst", text, re.I):
        return "samsung_scf:2026-12-13"
    return None


def samsung_upgrade(item, prior):
    phase = samsung_investment_phase(item.get("title"), item.get("summary", ""))
    previous = samsung_investment_phase(prior.get("title"), prior.get("summary", ""))
    if not phase or not previous or samsung_signature(item.get("title"), item.get("summary", "")) != samsung_signature(prior.get("title"), prior.get("summary", "")):
        return False
    if phase[1] > previous[1]:
        return True
    return bool(phase[1] == previous[1] and phase[1] >= 3 and item.get("official") and not prior.get("official") and prior.get("source") != "리벨리온 공식 뉴스룸")


def samsung_candidate_key(item):
    key = key_for(item["title"])
    phase = samsung_investment_phase(item["title"], item.get("summary", ""))
    if phase and phase[1] >= 3:
        # Preserve the sent prior version if an article is updated in place.
        return hashlib.sha256((key + "|" + phase[0] + ("|official" if item.get("official") else "")).encode()).hexdigest()[:24]
    return key


def reconcile_samsung_dec13(seen):
    """Correct the business stage, not the immutable historical delivery receipt."""
    for key, entry in seen.items():
        if key not in {"d897626a5b327c27e0af2dc8", "1e458b11e94b1a9c40fd4600"}:
            continue
        if not str(entry.get("first_seen_kst", "")).startswith("2026-12-13"):
            continue
        if not samsung_investment_phase(entry.get("title"), entry.get("summary", "")):
            continue
        entry.setdefault("original_material_stage", entry.get("material_stage"))
        entry["material_stage"] = 2
        entry["event_signature"] = "samsung_scf|capital|equity"
        entry["business_stage_correction"] = "2026-12-13 언론 보도: 투자 세부 조건 협상 중, 계약 및 납입 미확정"
        entry["business_evidence"] = {
            "investment_vehicle_reported": "삼성 카탈리스트 펀드(SCF)",
            "amount_reported": "2억 달러(서울경제 기사 환산 2,655억원); 연합뉴스 약 3,000억원 거론",
            "expected_closing_reported": "이르면 2027년 1분기",
            "valuation_reported": "약 5조원",
            "sources": [
                "https://en.sedaily.com/business/2026/12/13/samsung-electronics-to-invest-200-million-in-rebellions",
                "https://www.yna.co.kr/view/AKR20261213032100003",
                "https://en.sedaily.com/business/2026/12/13/samsung-bets-on-npus-invests-200-million-in-rebellions",
            ],
        }
        if entry.get("suppressed_duplicate"):
            entry["suppressed_duplicate"] = "same_event:samsung_scf|capital|equity"


def capital_event_kind(title):
    """Capital investment is a separate economic event from an earlier commercial MOU."""
    text = norm_text(title).lower()
    if any(x in text for x in [
        "투자 추진", "투자 검토", "투자 협의", "투자 고려", "인수 추진", "인수설",
        "투자할 계획", "출자 검토", "투자 예정", "투자설",
    ]):
        return None
    if "인수" in text and "지분 인수" not in text:
        return "acquisition"
    if "합병" in text:
        return "acquisition"
    if any(x in text for x in ["후속 투자", "추가 투자", "2차 투자", "지분 추가", "후속 출자"]):
        return "followon_equity"
    if any(x in text for x in [
        "투자 유치", "투자를 유치", "투자유치", "전략적 투자", "지분 투자", "지분투자",
        "투자 참여", "투자한다", "투자했다", "투자받", "출자한다", "출자했다", "출자",
        "지분 인수", "투자 완료", "투자 집행",
    ]):
        return "equity"
    return None


def public_ax_outlook(title, summary=""):
    """Recognize the conference/outlook, never a separately reported real milestone."""
    head = norm_text(title).lower()
    text = head + " " + norm_text(summary).lower()
    if not re.search(r"리벨리온|\brebellions\b", head):
        return False
    # Keep fresh orders, contracts, actual deployments and cancellations independent,
    # even if announced at the same conference. Historical examples in the lead
    # are not sufficient to make a conference headline a new commercial event.
    if re.search(r"수주|발주|납품|출하|계약|투자\s*(?:유치|완료|확정)|지분\s*투자|"
                 r"업무협약|mou|공동\s*개발|신규\s*고객|추가\s*(?:도입|공급|설치|발주)|"
                 r"(?:도입|공급|설치|검수|실증|검증|양산|가동|상용화)\s*(?:확정|완료|개시|착수|성공)|"
                 r"(?:\d[\d,]*)\s*(?:대|장|개|억원)\s*(?:도입|공급|납품|발주)|"
                 r"철회|취소|중단|무산|결렬", head):
        return False
    if re.search(r"\bk[\s-]*ai\s*(?:day|데이)\b", text):
        return True
    near = re.search(r"상용화\s*(?:까지\s*)?(?:딱\s*)?(?:단\s*)?(?:한\s*발\s*(?:짝|자국)|눈앞)", head)
    domestic_chip = "국산" in head and re.search(r"\bnpu\b|ai\s*반도체|신경망처리장치", head)
    context = re.search(r"박성현|공공\s*ax|공공\s*부문|공공\s*넘어|대규모", head)
    return bool(near and domestic_chip and context)


def public_ax_cohort(item, now=None):
    """Date-bound conference event key; the verified Dec 15 event includes immediate follow-ups."""
    if conference_signal(item.get("title", ""), item.get("summary", "")) != "forum|rebellions|public_ax":
        return None
    pub = item.get("published_kst") or item.get("first_seen_kst")
    if not pub and item.get("official") and now is not None:
        pub = now.isoformat()
    try:
        stamp = dt.datetime.fromisoformat(str(pub or ""))
        day = stamp.astimezone(ZoneInfo("Asia/Seoul")).date() if stamp.tzinfo else stamp.date()
    except (TypeError, ValueError):
        return None
    # The documented K-AI Day 2026 occurred on Dec 15; its immediate
    # reprints/follow-ups on Dec 16-17 share that dated event.
    anchor = dt.date(2026, 12, 15)
    if 0 <= (day - anchor).days <= 2:
        day = anchor
    return "forum|rebellions|public_ax|" + day.isoformat()


def conference_signal(title, summary=""):
    """A forum's participants are not necessarily each other's contracting parties."""
    head = norm_text(title).lower()
    text = head + " " + norm_text(summary).lower()
    # A later actual deal at/after a conference is a separate event.
    if any(x in head for x in ("공급계약", "공급 계약", "구매계약", "구매 계약",
                               "수주", "발주", "납품", "양산", "업무협약 체결",
                               "mou 체결", "공동개발 계약", "투자 유치", "지분 투자")):
        return None
    if public_ax_outlook(title, summary):
        return "forum|rebellions|public_ax"
    taiwan = any(x in text for x in ("대만", "taiwan", "chinese taipei"))
    forum = any(x in text for x in ("경제협력위원회", "경협위", "한경협", "cieca",
                                    "협력판 키운다", "협력 방향", "공급망 협력 논의"))
    if taiwan and forum:
        number = re.search(r"(?:제\s*)?(\d+)\s*차\s*(?:한.?대만\s*)?(?:경제협력위원회|경협위|회의)", text)
        if number and number.group(1) != "50":
            return "forum|korea_taiwan|ai_supplychain|" + number.group(1)
        return "forum|korea_taiwan|ai_supplychain"
    if any(x in head for x in ("포럼", "간담회", "라운드테이블", "roundtable", "경제협력위원회",
                                "협력 방향", "협력 모색", "협력 확대 논의", "협력판 키운다")):
        return "forum"
    return None


def event_signature(title, summary=""):
    """Underlying event key: separate capital transactions from commercial-stage coverage."""
    text = (norm_text(title) + " " + norm_text(summary)).lower()

    conference = conference_signal(title, summary)
    if conference:
        # Generic forum headlines must not be merged as a commercial customer deal.
        return conference if conference != "forum" else None

    samsung = samsung_signature(title, summary)
    if samsung:
        return samsung

    # Primary counterparty. Put end-customers / adopters before validators and ecosystem bodies.
    partner_aliases = [
        ("kepco", ["한국전력공사", "한국전력", "한전", "kepco"]),
        ("skt", ["sk텔레콤", "skt"]),
        ("ktcloud", ["kt cloud", "kt클라우드"]),
        ("navercloud", ["네이버클라우드"]),
        ("nhncloud", ["nhn클라우드"]),
        ("samsung", ["삼성전자"]),
        ("kb", ["kb금융"]),
        ("gabia", ["가비아"]),
        ("konan", ["코난테크놀로지"]),
        ("kolonbenit", ["코오롱베니트"]),
        ("igloo", ["이글루코퍼레이션"]),
        ("superbai", ["슈퍼브에이아이"]),
        ("saltlux", ["솔트룩스"]),
        ("standardenergy", ["스탠다드에너지"]),
        ("elice", ["엘리스그룹"]),
        ("innodep", ["이노뎁"]),
        ("lunit", ["루닛"]),
        ("wert", ["워트인텔리전스"]),
        ("cck", ["cck솔루션"]),
        ("ecopeace", ["에코피스"]),
        ("vesslai", ["베슬ai", "vessl ai"]),
        ("exem", ["엑셈"]),
        ("sizl", ["시즐"]),
        ("liner", ["라이너"]),
        ("jdone", ["제이디원"]),
        ("ia", ["아이에이클라우드", "아이에이그룹", "아이에이"]),
        ("mondrian", ["몬드리안에이아이"]),
        ("squeezebits", ["스퀴즈비츠"]),
        ("b2en", ["비투엔"]),
        ("moreh", ["모레"]),
        ("semifive", ["세미파이브"]),
        ("adtechnology", ["에이디테크놀로지"]),
        ("coasisemi", ["코아시아세미"]),
        ("qrt", ["큐알티"]),
        ("tta", ["한국정보통신기술협회", "tta"]),
    ]
    partner = next((name for name, aliases in partner_aliases if any(a in text for a in aliases)), None)
    if not partner:
        return None

    capital = capital_event_kind(title)
    if capital:
        return f"{partner}|capital|{capital}"

    if any(x in text for x in ["리벨100", "리벨 100", "리벨-100", "rebel100", "rebel 100", "rebel-100", "'리벨' 칩", "‘리벨’ 칩"]):
        product = "rebel100"
    elif any(x in text for x in ["아톰맥스", "atom-max", "atom max"]):
        product = "atommax"
    elif any(x in text for x in ["리벨랙", "rebelrack"]):
        product = "rebelrack"
    elif any(x in text for x in ["리벨서버", "rebelserver", "ai 서버", "ai server"]):
        product = "server"
    elif any(x in text for x in ["아톰", " atom ", "npu", "ai반도체", "ai 반도체"]):
        product = "npu"
    elif any(x in text for x in ["칩렛", "chiplet"]):
        product = "chiplet"
    else:
        product = "general"

    # Application/project context prevents unrelated deals with the same counterparty from colliding.
    if any(x in text for x in ["변전소", "전력 현장", "전력분야", "전력 분야", "영상분석", "영상 분석", "영상 관제", "ai 관제"]):
        context = "power_video"
    elif any(x in text for x in ["cctv", "관제센터", "관제 센터"]):
        context = "cctv"
    elif any(x in text for x in ["금융", "은행"]):
        context = "finance"
    elif any(x in text for x in ["의료", "병원", "헬스케어"]):
        context = "healthcare"
    elif any(x in text for x in ["클라우드", "cloud", "npuass", "npu as a service"]):
        context = "cloud"
    elif any(x in text for x in ["특허", "patent"]):
        context = "patent"
    elif any(x in text for x in ["데이터센터", "data center", "aidc"]):
        context = "datacenter"
    elif any(x in text for x in ["로봇", "robot"]):
        context = "robot"
    elif any(x in text for x in ["보안", "security"]):
        context = "security"
    else:
        context = "general"

    return f"{partner}|{product}|{context}"


def public_site_counts(title):
    """Counts of substations, not unrelated company or hardware totals."""
    head = norm_text(title).lower()
    return {int(n.replace(",", "")) for n in re.findall(
        r"변전소\s*([\d,]+)\s*(?:곳|개소)|([\d,]+)\s*개\s*변전소", head
    ) for n in n if n}


def quantified_public_deployment(title, summary=""):
    """A named and quantified field deployment can be news without a deal verb."""
    head = norm_text(title).lower()
    if not re.search(r"리벨리온|\brebellions\b", head) or not re.search(r"\bnpu\b|신경망처리장치|ai\s*반도체", head):
        return False
    if re.search(r"수주|발주|계약|납품|출하|신규\s*고객|양산\s*(?:개시|시작)|"
                 r"도입\s*(?:완료|확정)|공급\s*(?:완료|확정)|"
                 r"가능성|전망|예정|계획|추진|검토|논의|기대감|수혜|관련주|주가|취소|무산", head):
        return False
    return bool(re.search(r"한전|한국전력(?:공사)?", head) and public_site_counts(head))


def strategic_analysis_outlook(title):
    """Do not label market/strategy commentary as a signed investment or an order."""
    head = norm_text(title).lower()
    if re.search(r"신규\s*수주|공급\s*계약|구매\s*계약|계약\s*체결|투자\s*(?:완료|납입|확정)|"
                 r"추가\s*발주|납품\s*완료|도입\s*완료", head):
        return False
    return bool(
        ("리벨리온" in head or "rebellions" in head)
        and ((re.search(r"투자\s*축\s*이동", head) and "수혜" in head)
             or (re.search(r"투자.*다중\s*효과", head) and re.search(r"수주\s*늘리", head)))
    )


def material_stage(title, summary=""):
    """Commercial stage; confirmed capital transactions receive their own high-priority stage."""
    samsung = samsung_investment_phase(title, summary)
    if samsung:
        return samsung[1]
    if conference_signal(title, summary) or strategic_analysis_outlook(title):
        return 0
    if quantified_public_deployment(title, summary):
        return 2
    if capital_event_kind(title):
        return 5
    text = (norm_text(title) + " " + norm_text(summary)).lower()
    head = norm_text(title).lower()
    # A plan or an expected delivery is not a completed commercial milestone.
    if any(x in head for x in ("공급 예정", "공급 계획", "공급 추진", "도입 예정", "양산 예정",
                               "계약 논의", "계약 검토", "수주 기대", "발주 예정")):
        return 2
    if re.search(r"(?:서버|카드|칩|랙)\s*[\d,]+\s*(?:대|장|개)\s*공급", head):
        return 5
    if any(x in text for x in [
        "수주", "공급계약", "공급 계약", "구매계약", "구매 계약", "발주",
        "납품 완료", "납품한다", "정식 공급", "계약금액", "계약 금액"
    ]):
        return 5
    if any(x in text for x in [
        "상용화", "상용 서비스", "정식 도입", "전면 도입", "양산 시작", "양산 개시",
        "실제 도입", "운영 개시"
    ]):
        return 4
    if any(x in text for x in ["실증 완료", "검증 완료", "poc 완료", "시범운영 완료"]):
        return 3
    if any(x in text for x in ["실증", "검증", "poc", "시범운영", "시범 운영", "현장 적용", "현장 투입"]):
        return 2
    if any(x in text for x in ["mou", "업무협약", "파트너십", "공동개발", "공동 개발", "협력", "제휴"]):
        return 1
    return 0


def source_rank(source, official=False):
    if official:
        return 100
    text = norm_text(source).lower()
    high = [
        "연합뉴스", "뉴시스", "전자신문", "지디넷", "zdnet", "이데일리", "조선비즈",
        "한국경제", "매일경제", "머니투데이", "서울경제", "뉴스핌", "아시아경제",
        "파이낸셜뉴스", "디지털데일리", "아이뉴스24", "블로터", "thelec", "디일렉"
    ]
    return 80 if any(x in text for x in high) else 50


def seen_time(entry):
    raw = str((entry or {}).get("first_seen_kst") or "")
    try:
        value = dt.datetime.fromisoformat(raw)
        if value.tzinfo is None:
            value = value.replace(tzinfo=ZoneInfo("Asia/Seoul"))
        return value
    except Exception:
        return None


# Anchor this confirmed release to its publication cohort, not to the headline's
# bare nouns ("server", "NPU", "AIDC"). Keep later orders and rollouts separate.
def skt_rebelserver_launch_key(item):
    url = canonical_url(item.get("direct_url") or item.get("url"))
    if urllib.parse.urlsplit(url).netloc == "news.sktelecom.com" and urllib.parse.urlsplit(url).path.rstrip("/") == "/233655":
        return "skt_rebelserver:2026-12-08"
    pub = str(item.get("published_kst") or item.get("first_seen_kst") or "")
    try:
        timestamp = dt.datetime.fromisoformat(pub)
        kst = ZoneInfo("Asia/Seoul")
        day = timestamp.astimezone(kst).date() if timestamp.tzinfo else timestamp.date()
    except ValueError:
        return None
    if day != dt.date(2026, 12, 8):
        return None
    head = norm_text(item.get("title")).lower()
    if not re.search(r"(?<![a-z])skt(?![a-z])|sk\s*텔레콤", head) or "리벨리온" not in head:
        return None
    if "도입" not in head:
        return None
    if re.search(r"추가|신규\s*발주|수주|계약|증설|가동\s*(?:개시|완료)|납품|출하|설치\s*완료|대금|공급가|단가|별도|의료센터|금융센터|r200|nvlink", head):
        return None
    quantities = {int(x.replace(",", "")) for x in re.findall(r"(?<![\d,])([\d,]+)\s*대(?![가-힣])", head)}
    if quantities and quantities != {40}:
        return None
    marker = re.search(r"리벨서버|rebelserver|추론\s*서버|모두의\s*ai|인프라\s*[·ㆍ]\s*서비스", head)
    if marker:
        return "skt_rebelserver:2026-12-08"
    return None


def find_duplicate_event(item, seen, now, semantic_hours=336):
    """Return duplicate reason when this is another article about the same already-seen event."""
    item_url = canonical_url(item.get("url"))
    item_title = norm_title(item.get("title"))
    item_sig = event_signature(item.get("title"), item.get("summary", ""))
    item_stage = material_stage(item.get("title"), item.get("summary", ""))

    for prior in seen.values():
        prior_url = canonical_url(prior.get("url"))
        if samsung_upgrade(item, prior):
            continue
        if item_url and prior_url and item_url == prior_url:
            return "same_url"
        if item_title and item_title == norm_title(prior.get("title")):
            return "same_title"

    cutoff = now - dt.timedelta(hours=semantic_hours)
    if samsung_signature(item.get("title"), item.get("summary", "")):
        anchor = samsung_round_anchor(item)
        matches = []
        for prior in seen.values():
            if not (prior.get("alerted") or prior.get("pending_alert")):
                continue
            if samsung_signature(prior.get("title"), prior.get("summary", "")) != item_sig:
                continue
            stamp = seen_time(prior)
            if (stamp and stamp >= cutoff) or (anchor and samsung_round_anchor(prior) == anchor):
                matches.append(prior)
        if matches:
            # Every already sent/pending report must be weaker to permit a new phase.
            if all(samsung_upgrade(item, prior) for prior in matches):
                return None
            return "same_event:" + item_sig
        return None
    launch_key = skt_rebelserver_launch_key(item)
    if launch_key:
        for prior in seen.values():
            when = seen_time(prior)
            if ((prior.get("alerted") or prior.get("pending_alert")) and when and when >= cutoff
                    and skt_rebelserver_launch_key(prior) == launch_key):
                return f"same_event:{launch_key}"
    if item_sig == "forum|rebellions|public_ax":
        # Recompute old records (the Dec 15 alerts had null signatures).
        # Do not merge distinct later conferences under the generic 14-day window.
        cohort = public_ax_cohort(item, now)
        if cohort:
            for prior in seen.values():
                if not (prior.get("alerted") or prior.get("pending_alert")):
                    continue
                when = seen_time(prior)
                if when and when >= cutoff and public_ax_cohort(prior) == cohort:
                    return "same_event:" + cohort
        return None
    if not item_sig:
        return None

    matching = []
    for prior in seen.values():
        if not (prior.get("alerted") or prior.get("pending_alert")):
            continue
        when = seen_time(prior)
        if not when or when < cutoff:
            continue
        # Recompute for old state records after rules change; stored signatures can be stale.
        prior_sig = event_signature(prior.get("title", ""), prior.get("summary", "")) or prior.get("event_signature")
        if prior_sig != item_sig:
            continue

        # Compare every matching event, including legacy keys computed under old rules.
        # A lower stage encountered first must not hide another already-delivered higher stage.
        prior_stage = material_stage(prior.get("title", ""), prior.get("summary", ""))
        matching.append((prior_stage, prior))
    if not matching:
        return None
    highest = max(stage for stage, _ in matching)
    if quantified_public_deployment(item.get("title", ""), item.get("summary", "")):
        sites = public_site_counts(item.get("title", ""))
        old_sites = set().union(*(public_site_counts(p.get("title", "")) for _, p in matching))
        if sites and sites.isdisjoint(old_sites):
            # New quantified progress at the same named power project is not a reprint.
            return None
    if item_stage >= 3 and item_stage > highest:
        return None
    def server_counts(title):
        return set(re.findall(r"서버\s*([\d,]+)\s*대", norm_text(title)))
    counts = server_counts(item.get("title", ""))
    old_counts = set().union(*(server_counts(p.get("title", "")) for _, p in matching))
    if item_stage >= 4 and counts and old_counts and counts.isdisjoint(old_counts):
        return None
    return f"same_event:{item_sig}"


def resolve_original_url(value):
    """Try canonical publisher URL; do not present Google News as a verified publisher URL."""
    value = norm_text(value)
    if "news.google.com/" not in value:
        return value
    try:
        from googlenewsdecoder import gnewsdecoder
        decoded = gnewsdecoder(value, interval=0)
        final = decoded.get("decoded_url") if isinstance(decoded, dict) and decoded.get("status") else None
        if final and final.startswith(("https://", "http://")) and "news.google.com/" not in final:
            return final
    except Exception:
        pass
    try:
        req = urllib.request.Request(value, headers={"User-Agent": UA, "Accept-Language": "ko,en;q=0.8"})
        with urllib.request.urlopen(req, timeout=12) as r:
            final = r.geturl()
        if final and "news.google.com/" not in final:
            return final
    except Exception:
        pass
    return value


def review_samsung_article(item):
    """Check a material reported stage against the publisher's lead, when available."""
    phase = samsung_investment_phase(item["title"], item.get("summary", ""))
    if not phase or phase[1] < 3 or item.get("official"):
        return item
    result = dict(item)
    result["capital_body_status"] = "본문 미확인·언론 보도 단계"
    try:
        direct = resolve_original_url(item["url"])
        if not samsung_source_allowed(direct):
            return result
        result["direct_url"] = direct
        body = fetch_text(direct, timeout=8)
        soup = BeautifulSoup(body, "html.parser")
        article = soup.find("article") or soup.find("main")
        if article is None:
            return result
        paragraphs = [norm_text(p.get_text(" ", strip=True)) for p in article.find_all("p")]
        lead = " ".join(p for p in paragraphs[:8] if len(p) >= 35)
        if len(lead) < 35 or not re.search(r"리벨리온|\brebellions\b", lead, re.I) or not re.search(r"삼성\s*전자|삼성\s*카탈리스트\s*펀드|samsung", lead, re.I):
            return result
        # Only use the lead to prevent a stronger stage claim when a headline
        # conflicts with the current transaction's reported terms.
        lead = lead[:1600]
        combined = norm_text(item.get("summary", "")) + " " + lead
        revised = samsung_investment_phase(item["title"], combined)
        if revised and revised[1] < phase[1]:
            result["summary"] = combined
            result["capital_body_status"] = "원문 본문에서 미확정 표현 확인·단계 하향"
        else:
            result["capital_body_status"] = "원문 본문 열람·언론 보도 단계(당사자 공식 확인 별도)"
    except (OSError, ValueError, TimeoutError, RuntimeError):
        pass
    return result


def relevant(title, summary=""):
    if quantified_public_deployment(title, summary):
        return True
    if samsung_investment_phase(title, summary):
        return True
    text = (norm_text(title) + " " + norm_text(summary)).lower()
    if any(x in text for x in ("리벨리온 인더스트리즈", "rebellion industries", "rebellions industries")):
        return False
    return any(x in text for x in SUBJECT_TERMS) and any(x in text for x in ACTION_TERMS)


def domestic_candidate(title, summary=""):
    text = (norm_text(title) + " " + norm_text(summary)).lower()
    # Allow a specific material direct-investment negotiation; RSS admission below
    # additionally requires a recognized publisher's domain.
    if samsung_investment_phase(title, summary):
        return True
    # Do not promote preliminary investment reports to completed transactions.
    if any(x in text for x in [
        "투자 추진", "투자 검토", "투자 협의", "투자 고려", "투자설",
        "인수 추진", "인수설", "투자할 계획", "인수를 검토", "출자 검토",
    ]):
        return False
    if conference_signal(title, summary) == "forum|korea_taiwan|ai_supplychain" and (
        "리벨리온" in text or "rebellions" in text
    ) and not any(x in text for x in ("특징주", "관련주", "주가", "급등", "상한가")):
        return True
    if any(x in text for x in SPECULATION_TERMS):
        return False
    if any(x in text for x in KNOWN_KOREAN_PARTNERS):
        return True
    if any(x in text for x in FOREIGN_PARTNER_MARKERS):
        return False
    # Keep new, previously unknown Korean partners discoverable when the article explicitly
    # frames the deal around Korean/domestic AI infrastructure.
    return any(x in text for x in ["국내", "국산", "한국형", "k-ai", "k-npu", "k ai", "k npu"])


def classify(title, summary=""):
    samsung = samsung_investment_phase(title, summary)
    if samsung:
        return {
            "negotiation": "지분투자 협상·검토 보도(계약·납입 미확인)",
            "decision_report": "투자 결정·승인 보도(계약·납입 별도 확인)",
            "signed_report": "투자계약 체결 보도(납입 별도 확인)",
            "paid_report": "투자 납입·완료 보도",
            "cancelled": "투자 협상·거래 중단 보도",
        }[samsung[0]]
    conference = conference_signal(title, summary)
    if conference == "forum|rebellions|public_ax":
        return "상용화 전망·행사 발표(계약 미확정)"
    if conference:
        return "협력 방향·행사 발표(계약 미확정)"
    if strategic_analysis_outlook(title):
        return "산업·전략 해설(신규 계약 미확정)"
    if quantified_public_deployment(title, summary):
        return "도입 현황 보도(시범·계약 단계 별도 확인)"
    if capital_event_kind(title) == "acquisition":
        return "인수·합병"
    if capital_event_kind(title):
        return "투자·지분"
    text = (norm_text(title) + " " + norm_text(summary)).lower()
    has_mou = any(x in text for x in ["mou", "업무협약", "협력", "파트너", "공동개발", "공동 개발", "제휴"])
    has_validation = any(x in text for x in ["실증", "검증", "poc", "시범운영", "시범 운영", "현장 투입"])
    if any(x in text for x in ["수주", "공급계약", "공급 계약", "구매계약", "구매 계약", "납품", "발주", "contract", "order"]):
        return "수주·공급·계약"
    if any(x in text for x in ["도입", "채택", "상용", "출시", "deployment", "adoption"]):
        return "도입·상용화"
    if any(x in text for x in ["양산", "생산", "mass production"]):
        return "양산·생산"
    if material_stage(title, summary) == 5 and re.search(r"(?:서버|카드|칩|랙)\s*[\d,]+\s*(?:대|장|개)\s*공급", norm_text(title)):
        return "공급 발표·납품 완료 미확인"
    if has_mou and has_validation:
        return "협력·실증 보도"
    if has_validation:
        return "실증·검증"
    if has_mou:
        if any(x in text for x in ("mou", "업무협약", "공동개발", "공동 개발", "파트너십 체결", "제휴 체결")):
            return "협력·MOU·공동개발"
        return "협력 보도·계약 단계 미확인"
    if any(x in text for x in ["투자", "지분", "인수", "합병"]):
        return "투자·지분·인수"
    return "기타 핵심 변화"


def article_age_minutes(published_kst, checked_at):
    """Lag measured from publisher/RSS publication time to the actual watcher check."""
    if not published_kst:
        return None
    try:
        published = dt.datetime.fromisoformat(str(published_kst))
        if published.tzinfo is None:
            published = published.replace(tzinfo=ZoneInfo("Asia/Seoul"))
        return max(0, int((checked_at - published).total_seconds() // 60))
    except Exception:
        return None


def parse_pubdate(value):
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(ZoneInfo("Asia/Seoul"))
    except Exception:
        return None


def official_page_count(soup, article_links, url):
    """Reduce the scan limit only with matching article-count and navigation evidence."""
    total = re.search(r"\b([\d,]+)\s+Articles\b", soup.get_text(" ", strip=True), re.I)
    first_page = {urllib.parse.urlsplit(h).path.rstrip("/") for h in article_links}
    if not total or not first_page:
        return None
    count = int(total.group(1).replace(",", ""))
    if count < len(first_page):
        return None
    pages = (count + len(first_page) - 1) // len(first_page)
    links = set()
    for a in soup.find_all("a", href=True):
        href = urllib.parse.urlsplit(urllib.parse.urljoin(url, a["href"]))
        m = re.fullmatch(r"/company/newsroom/page/(\d+)/?", href.path)
        if m and href.hostname == "kr.rebellions.ai":
            number = int(m.group(1))
            if norm_text(a.get_text(" ", strip=True)) == str(number):
                links.add(number)
    if pages == 1 and not links and count == len(first_page):
        return 1
    if pages in links and max(links) == pages:
        return pages
    return None


def collect_official():
    items = []
    seen_urls = set()
    for page in range(1, 11):
        if page > FETCH_STATS["official_expected"]:
            break
        if FETCH_STATS["official_blocked"]:
            FETCH_STATS["official_skipped"] += 1
            continue
        url = "https://kr.rebellions.ai/company/newsroom/" + (f"page/{page}/" if page > 1 else "")
        try:
            body = fetch_text(url)
        except Exception as exc:
            FETCH_STATS["official_errors"].append(source_error(f"official_page_{page}", exc))
            if isinstance(exc, urllib.error.HTTPError) and exc.code in {401, 403, 429}:
                FETCH_STATS["official_blocked"] = True
            continue
        FETCH_STATS["official_ok"] += 1
        soup = BeautifulSoup(body, "html.parser")
        article_links = []
        for a in soup.find_all("a", href=True):
            candidate = urllib.parse.urljoin(url, a["href"])
            parsed = urllib.parse.urlsplit(candidate)
            if parsed.hostname in {"kr.rebellions.ai", "rebellions.ai", "www.rebellions.ai"} and (
                "/newsroom/" in parsed.path and parsed.path.rstrip("/") != "/company/newsroom"
                and not re.search(r"/page/\d+/?$", parsed.path)
                and len(norm_text(a.get_text(" ", strip=True))) >= 8
            ):
                article_links.append(candidate)
        if page == 1 and article_links:
            total_pages = official_page_count(soup, article_links, url)
            if total_pages is not None:
                FETCH_STATS["official_total_pages"] = total_pages
                FETCH_STATS["official_expected"] = min(10, total_pages)
        if article_links:
            FETCH_STATS["official_content_ok"] += 1
        else:
            FETCH_STATS["official_errors"].append({"source": f"official_page_{page}",
                "error_type": "NoValidatedNewsroomLinks"})
        for a in soup.find_all("a", href=True):
            href = urllib.parse.urljoin(url, a["href"])
            if href not in article_links or href in seen_urls:
                continue
            title = norm_text(a.get_text(" ", strip=True))
            if len(title) < 8:
                continue
            seen_urls.add(href)
            if not relevant(title):
                continue
            if not domestic_candidate(title):
                continue
            items.append({
                "title": title,
                "url": href.split("#")[0],
                "source": "리벨리온 공식 뉴스룸",
                "published_kst": None,
                "summary": "",
                "official": True,
            })
    return items


def source_error(source, exc):
    """Keep actionable cause codes without logging response bodies or credentials."""
    error = {"source": source, "error_type": type(exc).__name__}
    if isinstance(exc, urllib.error.HTTPError):
        error["http_status"] = exc.code
    elif isinstance(exc, urllib.error.URLError):
        error["reason_type"] = type(exc.reason).__name__
    return error


def is_transient_source_error(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in {500, 502, 503, 504}
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    return isinstance(reason, (TimeoutError, socket.timeout, ConnectionResetError))


class ProviderAccessBlocked(RuntimeError):
    pass


def fetch_news_feed(url):
    """One bounded retry for transient failures, never for access/rate-limit blocks."""
    errors = []
    for attempt in range(2):
        try:
            # Keep six feeds plus their retries within the workflow's time budget.
            xml = fetch_text(url, timeout=12)
            lowered = xml.lower()
            if "<html" in lowered and any(marker in lowered for marker in (
                "unusual traffic", "/sorry/", "recaptcha",
            )):
                raise ProviderAccessBlocked("Provider challenge page")
            root = ET.fromstring(xml)
            if root.tag != "rss" or root.find("channel") is None:
                raise ValueError("Unexpected RSS document shape")
            return root, errors
        except Exception as exc:
            errors.append(exc)
            if attempt == 0 and is_transient_source_error(exc):
                time.sleep(1)
                continue
            return None, errors


def collect_google_news():
    items = []
    for index, query in enumerate(GOOGLE_QUERIES, start=1):
        source = f"google_query_{index}"
        if FETCH_STATS["google_blocked"]:
            FETCH_STATS["google_results"].append({
                "source": source, "status": "skipped_provider_block", "attempts": 0,
            })
            continue
        url = (
            "https://news.google.com/rss/search?q="
            + urllib.parse.quote(query)
            + "&hl=ko&gl=KR&ceid=KR:ko"
        )
        root, errors = fetch_news_feed(url)
        result = {
            "source": source, "status": "ok" if root is not None else "error",
            "attempts": len(errors) + (1 if root is not None else 0),
            "errors": [source_error(source, exc) for exc in errors],
        }
        FETCH_STATS["google_results"].append(result)
        if root is None:
            FETCH_STATS["google_errors"].append(result["errors"][-1])
            exc = errors[-1]
            if isinstance(exc, ProviderAccessBlocked) or (
                isinstance(exc, urllib.error.HTTPError) and exc.code in {401, 403, 429}
            ):
                FETCH_STATS["google_blocked"] = True
            continue
        FETCH_STATS["google_ok"] += 1
        for node in root.findall(".//item"):
            title = norm_text(node.findtext("title") or "")
            link = norm_text(node.findtext("link") or "")
            summary = norm_text(node.findtext("description") or "")
            source_node = node.find("source")
            source = norm_text(source_node.text if source_node is not None else "Google News")
            source_url = source_node.get("url", "") if source_node is not None else ""
            if samsung_investment_phase(title, summary) and not samsung_source_allowed(source_url, source):
                continue
            pub = parse_pubdate(node.findtext("pubDate"))
            if not relevant(title, summary):
                continue
            if not domestic_candidate(title, summary):
                continue
            items.append({
                "title": title,
                "url": link,
                "source": source or "Google News",
                "source_url": source_url,
                "published_kst": pub.isoformat(timespec="minutes") if pub else None,
                "summary": summary,
                "official": False,
            })
    return items


def write_source_health(now):
    failed = FETCH_STATS["google_ok"] < 2 or FETCH_STATS["google_blocked"]
    partial = FETCH_STATS["official_content_ok"] < FETCH_STATS["official_expected"] or FETCH_STATS["google_ok"] < len(GOOGLE_QUERIES)
    outcome = "failed" if failed else ("partial" if partial else "passed")
    report = {
        "checked_at_kst": now.isoformat(timespec="seconds"),
        "collection_attempted": True, "outcome": outcome,
        "official_expected": FETCH_STATS["official_expected"], "google_expected": len(GOOGLE_QUERIES),
        "minimum_google_feeds": 2,
        "official_validation": "article_links" if FETCH_STATS["official_content_ok"] else "transport_only",
        "official_content_validated": FETCH_STATS["official_content_ok"] == FETCH_STATS["official_expected"],
        "google_validation": "rss_root_and_channel",
        **FETCH_STATS,
    }
    SOURCE_HEALTH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for group in ("official_errors", "google_errors"):
        for error in FETCH_STATS[group]:
            print("rebellions_source_error=" + json.dumps(error, ensure_ascii=False, sort_keys=True))
    if outcome == "partial":
        print("warning=rebellions_source_coverage_partial "
              f"official_pages={FETCH_STATS['official_ok']}/{FETCH_STATS['official_expected']} "
              f"google_feeds={FETCH_STATS['google_ok']}/{len(GOOGLE_QUERIES)}")
    if failed:
        STATUS.write_text(
            "# 리벨리온 협력 웹감시\n\n- 상태: 원천 조회 실패 · 신규 변화 여부 확인 불가\n"
            f"- 원천 조회: 공식 {FETCH_STATS['official_ok']}/{FETCH_STATS['official_expected']} · 뉴스 {FETCH_STATS['google_ok']}/{len(GOOGLE_QUERIES)}\n"
            f"- 제공자 접근 제한: {FETCH_STATS['google_blocked']}\n"
            "- 알림 및 상태 갱신: 중단 (이전 정상 조회 시각 유지)\n"
            "- 진단: rebellions_partner_watch_source_health.json\n"
            f"- 조회시각: {now:%Y-%m-%d %H:%M} KST\n",
            encoding="utf-8",
        )
    return failed


def load_state():
    if not STATE.exists():
        return {"seen": {}, "initialized": False}
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or not isinstance(state.get("seen"), dict):
            raise ValueError("invalid state structure")
        return state
    except Exception as exc:
        raise RuntimeError("Rebellions state unreadable; refusing to reset baseline") from exc


def state_digest(state):
    return hashlib.sha256(json.dumps(state, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()


def write_pending(pending, base_hash, now):
    pending["_scan_base_hash"] = base_hash
    pending["last_scan_transaction"] = hashlib.sha256(
        (base_hash + now.isoformat()).encode()).hexdigest()
    PENDING.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


DEC10_DEPLOYMENT_TITLE = '리벨리온 "한전 변전소 17곳에 국산 NPU…공공시장 공략"[현장] - 아이뉴스24'
DEC10_DEPLOYMENT_URL = "https://app.inews24.com/v/2036161"
DEC10_OFFICIAL_URL = "https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/172520/view"
DEC10_PUBLISHED = "2026-12-10T17:57:00+09:00"


def recover_dec10_deployment(state, now):
    """One audited recovery via the existing queue, never a fabricated new event."""
    if not state.get("initialized"):
        return None
    # Only an already-operating watcher can have missed the dated incident.
    bootstrap = str(state.get("bootstrap_kst") or "")
    if not bootstrap or bootstrap[:10] >= "2026-12-10":
        return None
    if not dt.date(2026, 12, 15) <= now.date() <= dt.date(2026, 12, 22):
        return None
    key = key_for(DEC10_DEPLOYMENT_TITLE)
    if key in (state.get("seen") or {}) or key in (state.get("deferred") or {}):
        return None
    for batch in (state.get("delivery_batches") or {}).values():
        body = norm_text(batch.get("body", ""))
        if batch.get("status") in ("queued", "attempting", "uncertain", "confirmed") and (
            DEC10_DEPLOYMENT_URL in batch.get("body", "") or
            (re.search(r"17\s*개\s*변전소|변전소\s*17\s*곳", body) and re.search(r"358\s*대", body)
             and re.search(r"96\s*장", body))
        ):
            return None
    try:
        article = norm_text(BeautifulSoup(fetch_text(DEC10_DEPLOYMENT_URL, timeout=8),
                                          "html.parser").get_text(" ", strip=True))
        official = norm_text(BeautifulSoup(fetch_text(DEC10_OFFICIAL_URL, timeout=8),
                                           "html.parser").get_text(" ", strip=True))
        article_checks = (
            r"리벨리온", r"17\s*개\s*변전소|변전소\s*17\s*곳", r"358\s*대", r"96\s*장",
            r"48\s*장", r"182\s*억\s*원", r"시범\s*사업",
            r"2026\s*[.\-/년]\s*12\s*[.\-/월]\s*10",
        )
        official_checks = (
            r"리벨리온", r"명지\s*녹산", r"144\s*장",
            r"(?:내년|2027\s*년)\s*2\s*월", r"2026\s*[.\-/년]\s*12\s*[.\-/월]\s*10",
        )
        if not all(re.search(p, article) for p in article_checks) or not all(re.search(p, official) for p in official_checks):
            print("rebellions_dec10_recovery=unverified_source_content; no queue")
            return None
    except Exception as exc:
        print("rebellions_dec10_recovery=source_failure " + type(exc).__name__ + "; no queue")
        return None
    print("rebellions_dec10_recovery=verified_two_sources")
    return {
        "title": DEC10_DEPLOYMENT_TITLE, "url": DEC10_DEPLOYMENT_URL,
        "direct_url": DEC10_DEPLOYMENT_URL, "source": "아이뉴스24",
        "published_kst": DEC10_PUBLISHED, "official": False,
        "summary": "한전 경기관제센터 시범사업에서 NPU 서버 1대로 17개 변전소 CCTV 358대 영상 처리. 명지녹산 제조특화 AI 데이터센터 국산 NPU 144장 구축.",
        "recovery_details": [
            "12월 10일 공개 자료의 누락 복구이며 오늘 신규 수주 발표가 아님.",
            "한전 경기관제센터: 서버 1대로 17개 변전소 CCTV 358대 영상 처리(9월 시작 시범사업, 리벨리온 관계자 설명).",
            "부산 명지녹산 제조특화 AI 데이터센터: 총사업비 182억원, 리벨리온 NPU 96장·퓨리오사AI 48장(언론 보도). 산업부는 국산 AI 반도체 총 144장과 2027년 2월 서비스 계획을 공식 확인; 리벨리온 개별 계약액·납품 완료 미확인.",
        ],
        "recovery_official_url": DEC10_OFFICIAL_URL,
    }


def main():
    reset_fetch_stats()
    for p in (ALERT, PENDING, STATUS, SOURCE_HEALTH):
        if p.exists():
            p.unlink()

    now = now_kst()
    state = load_state()
    base_hash = state_digest(state)
    seen = dict(state.get("seen") or {})
    reconcile_samsung_dec13(seen)
    for prior in seen.values():
        if prior.get("alerted") and prior.get("first_seen_kst") == "2026-12-02T15:55:39+09:00" and prior.get("title", "").startswith("퓨리오사AI·리벨리온·네이버클라우드…대만과 AI 협력판 키운다"):
            prior.setdefault("delivery_receipt", {"message_id": 611, "run_id": 46827901020,
                "confirmed_at_kst": "2026-12-02T15:56:00+09:00", "evidence": "verified workflow job log"})
            prior["event_signature"] = conference_signal(prior["title"], prior.get("summary", ""))
            prior["material_stage"] = 0
            prior["classification_correction"] = "협력 방향·행사 발표(계약 미확정); 원래 송출 이력 보존"

    candidates = collect_official() + collect_google_news()
    print(f"rebellions_source_health official_pages={FETCH_STATS['official_ok']}/{FETCH_STATS['official_expected']} google_feeds={FETCH_STATS['google_ok']}/{len(GOOGLE_QUERIES)} official_content_pages={FETCH_STATS['official_content_ok']}/{FETCH_STATS['official_expected']}")
    if write_source_health(now):
        raise RuntimeError("Rebellions news feeds unavailable or blocked; see source-health diagnostics; no alert or state advancement")
    collection_label = "정상 조회" if (
        FETCH_STATS["official_content_ok"] == FETCH_STATS["official_expected"] and FETCH_STATS["google_ok"] == len(GOOGLE_QUERIES)
    ) else "부분 조회 · 일부 원천 미확인"
    if FETCH_STATS["official_ok"] == 0:
        print("warning=rebellions_official_newsroom_unreachable; Google News is partial fallback")

    # Persist deferred verified candidates so a disappearing RSS entry cannot lose them.
    deferred = dict(state.get("deferred") or {})
    recovery = recover_dec10_deployment(state, now)
    if recovery is not None:
        # The separately verified dated recovery uses the existing retained-candidate
        # path, not a changed stale threshold or a manual Telegram send.
        deferred.setdefault(samsung_candidate_key(recovery), recovery)
    candidates = list(deferred.values()) + candidates
    deduped = {}
    capital_reviews = 0
    for item in candidates:
        phase = samsung_investment_phase(item["title"], item.get("summary", ""))
        if phase and phase[1] >= 3 and not item.get("official") and samsung_candidate_key(item) not in seen and capital_reviews < 2:
            item = review_samsung_article(item)
            capital_reviews += 1
        k = samsung_candidate_key(item)
        old = deduped.get(k)
        if old is None or (item["official"] and not old["official"]):
            deduped[k] = item

    ordered = list(deduped.items())
    ordered.sort(
        key=lambda kv: (
            1 if kv[1]["official"] else 0,
            material_stage(kv[1]["title"], kv[1].get("summary", "")) if samsung_signature(kv[1]["title"], kv[1].get("summary", "")) else 0,
            source_rank(kv[1].get("source", ""), kv[1]["official"]),
            kv[1].get("published_kst") or "",
        ),
        reverse=True,
    )

    if not state.get("initialized"):
        for k, item in ordered:
            seen[k] = {
                "title": item["title"],
                "url": item["url"],
                "summary": item.get("summary", ""),
                "event_signature": event_signature(item["title"], item.get("summary", "")),
                "material_stage": material_stage(item["title"], item.get("summary", "")),
                "first_seen_kst": now.isoformat(timespec="seconds"),
            }
        pending = {
            "initialized": True,
            "bootstrap_kst": now.isoformat(timespec="seconds"),
            "last_checked_kst": now.isoformat(timespec="seconds"),
            "seen": seen,
        }
        write_pending(pending, base_hash, now)
        STATUS.write_text(
            f"# 리벨리온 협력 웹감시\n\n- 상태: 초기 기준선 생성 · {collection_label}\n- 기준선 항목: {len(seen)}개\n- 신규 알림: 0개\n- 원천 조회: 공식 {FETCH_STATS['official_ok']}/{FETCH_STATS['official_expected']} · 뉴스 {FETCH_STATS['google_ok']}/{len(GOOGLE_QUERIES)}\n- 조회시각: {now:%Y-%m-%d %H:%M} KST\n",
            encoding="utf-8",
        )
        return

    last_checked_raw = state.get("last_google_complete_kst") or state.get("last_checked_kst")
    try:
        last_checked = dt.datetime.fromisoformat(last_checked_raw)
        if last_checked.tzinfo is None:
            last_checked = last_checked.replace(tzinfo=ZoneInfo("Asia/Seoul"))
    except Exception:
        last_checked = now - dt.timedelta(hours=48)

    fresh = []
    next_deferred = {}
    duplicate_suppressed = 0
    fx_deferred = 0
    dedupe_seen = dict(seen)
    for k, item in ordered:
        if k in seen:
            continue

        duplicate_reason = find_duplicate_event(item, dedupe_seen, now)
        if duplicate_reason:
            duplicate_suppressed += 1
            duplicate_entry = {
                "title": item["title"],
                "url": item["url"],
                "summary": item.get("summary", ""),
                "event_signature": event_signature(item["title"], item.get("summary", "")),
                "material_stage": material_stage(item["title"], item.get("summary", "")),
                "first_seen_kst": now.isoformat(timespec="seconds"),
                "suppressed_duplicate": duplicate_reason,
            }
            seen[k] = duplicate_entry
            dedupe_seen[k] = duplicate_entry
            continue

        pub = None
        if item.get("published_kst"):
            try:
                pub = dt.datetime.fromisoformat(item["published_kst"])
            except Exception:
                pass
        # Prevent stale RSS reshuffles from causing old-news spam. Official newsroom is always allowed.
        if k not in deferred and not item["official"] and pub and pub < last_checked - dt.timedelta(hours=36):
            seen[k] = {
                "title": item["title"],
                "url": item["url"],
                "first_seen_kst": now.isoformat(timespec="seconds"),
                "suppressed_stale": True,
            }
            continue
        if len(fresh) >= 8:
            next_deferred[k] = item
            continue
        # Convert before reserving an event. A failed quote must not create a
        # sent/pending duplicate record or lose the representative article.
        try:
            display_title, fx_basis = currency.title_and_basis(item["title"])
        except (RuntimeError, ValueError, ArithmeticError) as exc:
            item = dict(item, fx_deferred=True, fx_defer_reason=str(exc)[:250])
            next_deferred[k] = item
            fx_deferred += 1
            print(f"rebellions_fx_deferred=true key={k} error={type(exc).__name__}")
            continue
        item = dict(item, display_title=display_title, fx_basis=fx_basis)
        item.pop("fx_deferred", None)
        item.pop("fx_defer_reason", None)
        fresh.append((k, item))
        # Reserve the event immediately so a second publisher in this very same run is suppressed.
        dedupe_seen[k] = {
            "title": item["title"],
            "url": item["url"],
            "direct_url": item.get("direct_url"),
            "published_kst": item.get("published_kst"),
            "official": item["official"],
            "summary": item.get("summary", ""),
            "event_signature": event_signature(item["title"], item.get("summary", "")),
            "material_stage": material_stage(item["title"], item.get("summary", "")),
            "first_seen_kst": now.isoformat(timespec="seconds"),
            "pending_alert": True,
        }

    batches = dict(state.get("delivery_batches") or {})
    groups = []
    parts, keys = [], []
    def header(count):
        return ("<b>리벨리온 협력·수주·도입 웹감시</b>\n\n"
                f"조회시각: {now:%Y-%m-%d %H:%M} KST\n신규 핵심 변화: {count}건\n\n")
    def close_group():
        if keys:
            body = header(len(keys)) + "\n\n".join(f"{i}. {part}" for i, part in enumerate(parts, 1))
            currency.validate_alert(body)
            batch_id = hashlib.sha256("|".join(keys).encode()).hexdigest()[:32]
            batches[batch_id] = {"status": "queued", "keys": list(keys), "body": body,
                                 "created_at_kst": now.isoformat(timespec="seconds")}
            groups.append(body)
    for k, item in fresh:
        category = tg_html(classify(item["title"], item.get("summary", "")))
        direct_url = item.get("direct_url") or resolve_original_url(item["url"])
        link = tg_html(direct_url)
        label = "원문" if "news.google.com/" not in direct_url else "기사 보기(구글뉴스 경유)"
        lines = [
            f"[{category}] {tg_html(item['display_title'])}",
            "- 출처: " + tg_html(item["source"]) + (" · 공식" if item["official"] else ""),
            "- 공개시각: " + tg_html(item.get("published_kst") or "시각 미공개"),
            "- 확인 수준: " + ("기사 본문·산업부 공식자료 대조" if item.get("recovery_details") else ("공식 뉴스룸 제목" if item["official"] else "언론 제목·요약 기준")),
            f'- <a href="{link}">{label}</a>',
        ]
        if item.get("recovery_details"):
            lines.extend("- " + tg_html(detail) for detail in item["recovery_details"])
            lines.append(f'- <a href="{tg_html(item["recovery_official_url"])}">산업부 공식자료</a>')
        if item.get("fx_basis"):
            lines.append("- 환율 기준: " + tg_html(item["fx_basis"]))
        samsung_phase = samsung_investment_phase(item["title"], item.get("summary", ""))
        if samsung_phase:
            if item.get("capital_body_status"):
                lines.append("- 원문 확인: " + tg_html(item["capital_body_status"]))
            if samsung_phase[0] == "negotiation":
                lines.append("- 투자금액은 보도·협상 단계이며 계약 체결·실제 납입은 확인되지 않았습니다.")
            elif samsung_phase[0] in ("decision_report", "signed_report"):
                lines.append("- 승인·계약과 실제 납입은 별개이며 원천 확인 수준을 유지합니다.")
            elif not item["official"]:
                lines.append("- 언론 보도 단계입니다. 당사자 공식 확인과 구분합니다.")
        if conference_signal(item["title"], item.get("summary", "")):
            lines.append("- 업무협약·수주·납품·매출 확정 아님")
        lag = article_age_minutes(item.get("published_kst"), now)
        if lag is not None and lag >= 90 and not item.get("recovery_details"):
            lines.append(f"- 감지 시차: 공개 후 약 {lag // 60}시간 {lag % 60}분 (예약 실행 또는 검색 색인 지연 점검)")
        part = "\n".join(lines)
        if len(header(1) + part) > 3500:
            # Keep an overlong item for review instead of sending an invalid Telegram message.
            next_deferred[k] = item
            continue
        if keys and len(header(len(keys) + 1) + "\n\n".join(parts + [part])) > 3500:
            close_group()
            parts, keys = [], []
        parts.append(part)
        keys.append(k)
        seen[k] = {
            "title": item["title"], "url": item["url"], "direct_url": direct_url,
            "summary": item.get("summary", ""), "source": item["source"],
            "official": item["official"],
            "capital_body_status": item.get("capital_body_status"),
            **({"recovery_details": item["recovery_details"], "recovery_official_url": item["recovery_official_url"]}
               if item.get("recovery_details") else {}),
            "display_title": item["display_title"], "fx_basis": item.get("fx_basis", ""),
            "published_kst": item.get("published_kst"),
            "event_signature": event_signature(item["title"], item.get("summary", "")),
            "material_stage": material_stage(item["title"], item.get("summary", "")),
            "first_seen_kst": now.isoformat(timespec="seconds"),
            "pending_alert": True, "delivery_status": "queued",
        }
    close_group()
    if groups:
        ALERT.write_text("\n\n".join(groups) + "\n", encoding="utf-8")

    pending = {
        **{k: v for k, v in state.items() if k != "seen"},
        "initialized": True,
        "last_checked_kst": now.isoformat(timespec="seconds"),
        "seen": seen,
        "deferred": next_deferred,
        "fx_deferred_count": fx_deferred,
        "delivery_batches": batches,
        "last_collection_outcome": "passed" if collection_label == "정상 조회" else "partial",
        "last_google_complete_kst": now.isoformat(timespec="seconds") if FETCH_STATS["google_ok"] == len(GOOGLE_QUERIES) else state.get("last_google_complete_kst") or state.get("last_checked_kst"),
        "last_complete_check_kst": now.isoformat(timespec="seconds") if collection_label == "정상 조회" else state.get("last_complete_check_kst") or state.get("last_checked_kst"),
    }
    write_pending(pending, base_hash, now)
    STATUS.write_text(
        f"# 리벨리온 협력 웹감시\n\n- 상태: {collection_label}\n- 후보 항목: {len(ordered)}개\n- 신규 발송 대기: {sum(len(b["keys"]) for b in batches.values() if b.get("status") == "queued")}개\n- 다음 실행 이월: {len(next_deferred)}개\n- 환율 확인 실패 발송 보류: {fx_deferred}개\n- 이번 실행 중복 억제: {duplicate_suppressed}개\n- 누적 중복키: {len(seen)}개\n- 원천 조회: 공식 {FETCH_STATS['official_ok']}/{FETCH_STATS['official_expected']} · 뉴스 {FETCH_STATS['google_ok']}/{len(GOOGLE_QUERIES)}\n- 조회시각: {now:%Y-%m-%d %H:%M} KST\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()

