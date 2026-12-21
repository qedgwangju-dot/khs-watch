#!/usr/bin/env python3
"""High-signal physical-AI / robotics supply-chain watcher.

Tracks four investment-relevant lanes:
1) ROBOTIS / DYNAMIXEL / AI Sapiens / Pollen Robotics / logistics deployments
2) Korean battery materials and cells entering humanoid-robot supply chains
3) Tesla Optimus supplier orders, production ramp, yield and capacity
4) BYD / PaXini tactile sensing, dexterous hands and factory-data flywheel

Google News RSS is the broad discovery layer. The first scheduled run seeds a
baseline; later runs only emit genuinely new, high-signal items. FORCE_SUMMARY=1
emits a current diversified summary for manual testing.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html
import json
import os
import pathlib
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "data" / "robotis_physical_ai_watch_state.json"
OUT_DIR = ROOT / "out"
PENDING_PATH = OUT_DIR / "robotis_physical_ai_watch_pending_state.json"
ALERT_PATH = OUT_DIR / "robotis_physical_ai_watch_telegram.txt"
STATUS_PATH = OUT_DIR / "robotis_physical_ai_watch_status.md"

KST = ZoneInfo("Asia/Seoul")
NOW = dt.datetime.now(dt.timezone.utc)
FORCE = os.getenv("FORCE_SUMMARY", "").strip().lower() in {"1", "true", "yes", "on"}
MAX_ALERTS = 8

QUERIES = [
    # ROBOTIS / DYNAMIXEL / actual deployment
    '로보티즈 (휴머노이드 OR "AI 사피엔스" OR K1 OR "AI Worker" OR 액추에이터 OR 다이나믹셀 OR 우즈베키스탄 OR CJ대한통운)',
    'ROBOTIS (humanoid OR "AI Sapiens" OR K1 OR DYNAMIXEL OR actuator OR Uzbekistan OR "CJ Logistics")',
    '(Microduck OR "Reachy Mini") (ROBOTIS OR Dynamixel OR actuator OR "Pollen Robotics")',
    '("Pollen Robotics" OR "Hugging Face") (Dynamixel OR ROBOTIS OR Microduck OR actuator)',
    '("Goldman Sachs" OR 골드만삭스) (ROBOTIS OR 로보티즈 OR Microduck OR actuator OR 액추에이터)',
    '로보티즈 (블록딜 OR 외국계 OR 기관 OR 지분 OR 수주잔고 OR 생산능력 OR 출하량 OR 완판 OR 공급계약 OR 양산)',
    '(DYNAMIXEL-Q OR "DYNAMIXEL Q" OR XL330) (humanoid OR robot OR Microduck OR 로봇)',

    # Korean battery -> humanoid / physical AI supply chain
    '(휴머노이드 OR humanoid OR 피지컬AI OR "physical AI") (배터리 OR battery OR 하이니켈 OR "high nickel" OR 전고체 OR "solid-state") (에코프로 OR EcoPro OR LG에너지솔루션 OR "LG Energy Solution" OR 삼성SDI OR "Samsung SDI" OR SK온 OR "SK On" OR 포스코퓨처엠 OR "POSCO Future M" OR 엘앤에프 OR L&F)',
    '(EcoPro OR 에코프로) (humanoid OR 휴머노이드 OR robot OR 로봇) (battery OR 배터리 OR high-nickel OR 하이니켈 OR sulfide OR 황화물 OR solid-state OR 전고체)',
    '(삼성SDI OR "Samsung SDI") (SolidStack OR 전고체 OR "all-solid-state") (휴머노이드 OR humanoid OR "physical AI" OR 피지컬AI OR 로봇) (샘플 OR sample OR 검증 OR qualification OR 승인 OR "design win" OR 수주 OR 공급계약 OR 양산 OR "mass production" OR SOP OR 수율 OR yield OR 지연 OR delay)',
    '(삼성SDI OR "Samsung SDI") (SolidStack OR 전고체 OR "all-solid-state") (울산 OR Ulsan OR "S-line" OR S라인) (신규시설투자 OR 설비투자 OR 장비 OR equipment OR 반입 OR 설치 OR 시운전 OR commissioning OR 생산능력 OR capacity OR GWh)',
    '"Korean Battery Sector" humanoid robots EcoPro',

    # Tesla Optimus production / supplier orders / yield
    '(Tesla OR 테슬라) (Optimus OR 옵티머스) (supplier OR 공급업체 OR 공급망 OR order OR 발주 OR 주문 OR 양산 OR 생산 OR 수율 OR yield OR capacity OR 생산능력 OR shipment OR 출하)',
    '(特斯拉 OR Tesla) (Optimus OR 擎天柱) (5000 OR 订单 OR 供应商 OR 量产 OR 良率 OR 产能 OR 出货)',
    '(Optimus OR 옵티머스) (5000 OR 5,000 OR 수천 OR batch OR 일괄 OR 대량) (order OR 발주 OR 주문 OR supplier OR 공급업체)',

    # BYD / PaXini tactile-data flywheel
    '(BYD OR 비야디 OR 比亚迪) (PaXini OR 파시니 OR 帕西尼) (robot OR 로봇 OR 机器人 OR tactile OR 촉각 OR 触觉 OR data OR 데이터 OR 数据 OR factory OR 공장 OR 工厂)',
    '(PaXini OR 帕西尼) (BYD OR 比亚迪) (dexterous hand OR 로봇손 OR 灵巧手 OR tactile sensor OR 촉각센서 OR 触觉传感器)',
]

OFFICIAL_OR_PRIMARY = {
    "ROBOTIS", "CJ대한통운", "Pollen Robotics", "Hugging Face", "EcoPro",
    "에코프로", "삼성SDI", "Samsung SDI", "BYD", "比亚迪", "Tesla",
}

TRUSTED = {
    "Reuters", "Bloomberg", "블룸버그", "The Wall Street Journal", "Financial Times",
    "파이낸셜뉴스", "연합뉴스", "한국경제", "매일경제", "전자신문",
    "ZDNet Korea", "시사저널e", "뉴스핌", "로봇신문", "서울경제",
    "界面新闻", "Jiemian", "Jiemian Global", "第一财经", "新浪财经",
    "The Auto Wire", "CnEVPost",
}

LOW_QUALITY_SOURCES = {
    "데일리머니",
}

HIGH = [
    r"공급계약|수주|주문|수주잔고|backlog|order|contract|supply|발주|订单",
    r"양산|생산능력|캐파|capa|capacity|factory|plant|공장|출하|shipment|production|产能|量产|出货",
    r"고객|customer|채택|adopt|qualification|인증|검증|deployment|투입|배치|供应商",
    r"완판|sold out|예약|preorder|사전주문|판매|launch|출시",
    r"액추에이터|actuator|DYNAMIXEL|다이나믹셀|XL330|DYNAMIXEL-Q",
    r"Microduck|Reachy Mini|Pollen Robotics|Hugging Face",
    r"AI 사피엔스|AI Sapiens|\bK1\b|AI Worker|세미 휴머노이드|humanoid|휴머노이드",
    r"우즈베키스탄|Uzbekistan|CJ대한통운|CJ Logistics|올리브영|Olive Young",
    r"Goldman Sachs|골드만삭스|목표주가|price target|리포트|report",
    r"블록딜|block deal|외국계|기관|institution|지분|stake|5%",
    r"배터리|battery|하이니켈|high[- ]nickel|전고체|solid[- ]state|황화물|sulfide|에너지 밀도|energy density",
    r"Optimus|옵티머스|擎天柱|5000|5,000|수천|良率|yield|주간 생산|weekly production",
    r"BYD|비야디|比亚迪|PaXini|파시니|帕西尼|촉각|tactile|灵巧手|dexterous hand|로봇손|데이터|data",
]

NUMERIC = re.compile(
    r"(?:\b\d+(?:\.\d+)?\s*(?:만|억|조|백만|million|billion|%|대|개|달러|원|USD|KRW|톤|GWh|MWh)\b|"
    r"\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b)", re.I
)

TITLE_NOISE = re.compile(
    r"오늘의 종목|급등주|상한가 종목|테마주 정리|관련주 정리|단순 추천|"
    r"stock to buy|top stocks|technical analysis", re.I
)

DIRECT_EVENT = re.compile(
    r"공급계약|수주|발주|주문|order|contract|양산|생산|production|출하|shipment|"
    r"배치|투입|deployment|협력|partnership|전략적 협력|상업 생산|commercial production|"
    r"수율|yield|생산능력|capacity|공장|factory|지분|stake|블록딜|block deal|"
    r"완판|sold out|예약|preorder|订单|量产|良率|合作", re.I
)

SAMSUNG_SDI_RE = re.compile(r"삼성SDI|Samsung\s*SDI", re.I)
SOLIDSTACK_RE = re.compile(r"SolidStack|전고체|all[-\s]*solid[-\s]*state|ASB", re.I)
ROBOT_BATTERY_RE = re.compile(r"휴머노이드|humanoid|physical\s*AI|피지컬\s*AI|robotics?|로봇", re.I)
SDI_ASB_SAMPLE = re.compile(
    r"(?:SolidStack|전고체|all[-\s]*solid[-\s]*state).{0,100}(?:샘플|sample).{0,60}(?:공급\s*(?:개시|시작|완료)|출하|전달|ship|deliver)|"
    r"(?:샘플|sample).{0,60}(?:공급\s*(?:개시|시작|완료)|출하|전달|ship|deliver).{0,100}(?:SolidStack|전고체|all[-\s]*solid[-\s]*state)",
    re.I,
)
SDI_ASB_QUAL = re.compile(
    r"(?:SolidStack|전고체|all[-\s]*solid[-\s]*state).{0,120}(?:고객\s*(?:검증|승인)|qualification|validation|인증).{0,40}(?:통과|완료|승인|pass|complete|approved)|"
    r"(?:고객\s*(?:검증|승인)|qualification|validation).{0,40}(?:통과|완료|승인|pass|complete|approved).{0,120}(?:SolidStack|전고체|all[-\s]*solid[-\s]*state)",
    re.I,
)
SDI_ASB_ORDER = re.compile(
    r"(?:SolidStack|전고체|all[-\s]*solid[-\s]*state).{0,140}(?:공급\s*계약|본계약|수주|발주|design\s*win|supplier\s*(?:selected|nominated)|고객\s*선정)|"
    r"(?:공급\s*계약|본계약|수주|발주|design\s*win|supplier\s*(?:selected|nominated)|고객\s*선정).{0,140}(?:SolidStack|전고체|all[-\s]*solid[-\s]*state)",
    re.I,
)
SDI_ASB_SOP = re.compile(
    r"(?:SolidStack|전고체|all[-\s]*solid[-\s]*state).{0,120}(?:양산\s*(?:개시|시작|돌입)|SOP\s*(?:개시|시작)|mass\s*production\s*(?:started|began|commenced))|"
    r"(?:양산\s*(?:개시|시작|돌입)|SOP\s*(?:개시|시작)|mass\s*production\s*(?:started|began|commenced)).{0,120}(?:SolidStack|전고체|all[-\s]*solid[-\s]*state)",
    re.I,
)
SDI_ASB_EQUIPMENT = re.compile(
    r"(?:울산|Ulsan|S[-\s]*라인|S[-\s]*line).{0,140}(?:전고체|SolidStack|all[-\s]*solid[-\s]*state).{0,120}(?:장비\s*(?:발주|반입|설치)|equipment\s*(?:order|move[-\s]*in|install)|시운전|commissioning|신규시설투자\s*(?:결정|공시))|"
    r"(?:전고체|SolidStack|all[-\s]*solid[-\s]*state).{0,120}(?:울산|Ulsan|S[-\s]*라인|S[-\s]*line).{0,120}(?:장비\s*(?:발주|반입|설치)|equipment\s*(?:order|move[-\s]*in|install)|시운전|commissioning|신규시설투자\s*(?:결정|공시))",
    re.I,
)
SDI_ASB_CAPACITY = re.compile(
    r"(?:SolidStack|전고체|all[-\s]*solid[-\s]*state).{0,120}(?:생산\s*능력|capacity).{0,60}\d[\d,.]*\s*(?:GWh|MWh)|"
    r"\d[\d,.]*\s*(?:GWh|MWh).{0,80}(?:SolidStack|전고체|all[-\s]*solid[-\s]*state)",
    re.I,
)
SDI_ASB_DELAY = re.compile(
    r"(?:SolidStack|전고체|all[-\s]*solid[-\s]*state).{0,120}(?:양산|샘플|검증|공급).{0,80}(?:지연|연기|미뤄|delay|postpon|push[-\s]*out)|"
    r"(?:지연|연기|미뤄|delay|postpon|push[-\s]*out).{0,100}(?:SolidStack|전고체|all[-\s]*solid[-\s]*state)",
    re.I,
)
SDI_ASB_BASELINE = re.compile(
    r"2027.{0,40}(?:하반기|second\s*half).{0,60}(?:양산|mass\s*production)|"
    r"(?:양산|mass\s*production).{0,60}2027.{0,40}(?:하반기|second\s*half)|"
    r"(?:첫\s*상용화|first\s*commercial).{0,80}(?:휴머노이드|humanoid).{0,80}(?:가능성|candidate|협의|discussion)|"
    r"(?:고객|customers?).{0,80}(?:협의|논의|discussion).{0,80}(?:SolidStack|전고체|humanoid|휴머노이드)",
    re.I,
)
SDI_ROBOT_CUSTOMERS = [
    ("tesla", re.compile(r"Tesla|테슬라", re.I)),
    ("figure", re.compile(r"Figure\s*AI|Figure\s*0?\d|피겨\s*AI", re.I)),
    ("apptronik", re.compile(r"Apptronik|Apollo", re.I)),
    ("boston-dynamics", re.compile(r"Boston\s*Dynamics|보스턴\s*다이내믹스", re.I)),
    ("agility", re.compile(r"Agility\s*Robotics|Digit", re.I)),
    ("hyundai", re.compile(r"Hyundai|현대차|현대자동차|현대모비스", re.I)),
    ("mercedes", re.compile(r"Mercedes|메르세데스|벤츠", re.I)),
    ("bmw", re.compile(r"\bBMW\b", re.I)),
]


def fetch(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 khs-watch/2.0",
        "Accept": "application/rss+xml, application/xml, text/xml, */*",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def norm(v: str | None) -> str:
    v = html.unescape(v or "")
    v = re.sub(r"<[^>]+>", " ", v)
    return re.sub(r"\s+", " ", v).strip()


def parse_date(v: str | None) -> dt.datetime | None:
    if not v:
        return None
    try:
        x = email.utils.parsedate_to_datetime(v)
        if x.tzinfo is None:
            x = x.replace(tzinfo=dt.timezone.utc)
        return x.astimezone(dt.timezone.utc)
    except Exception:
        return None


def query_news(q: str) -> list[dict]:
    p = urllib.parse.urlencode({"q": q, "hl": "ko", "gl": "KR", "ceid": "KR:ko"})
    root = ET.fromstring(fetch(f"https://news.google.com/rss/search?{p}"))
    if root.tag != "rss" or root.find("./channel") is None:
        # An HTML challenge or provider error document can be valid XML.
        # It is NOT a successful empty news feed.
        raise ET.ParseError("Invalid Google News RSS root or missing channel")
    out: list[dict] = []
    for it in root.findall("./channel/item")[:35]:
        title = norm(it.findtext("title"))
        link = norm(it.findtext("link"))
        desc = norm(it.findtext("description"))
        pub = parse_date(it.findtext("pubDate"))
        src_node = it.find("source")
        src = norm(src_node.text if src_node is not None else "")
        if title and link:
            out.append({
                "title": title,
                "link": link,
                "description": desc,
                "published": pub.isoformat() if pub else None,
                "source": src,
                # Keep publisher provenance from RSS; it does not mean that
                # the original article body has been fetched or verified.
                "source_url": norm(src_node.get("url") if src_node is not None else ""),
            })
    return out


def key(item: dict) -> str:
    text = f"{item.get('title','')} {item.get('description','')} {item.get('source','')}"
    if _is_sdi_solidstack_robot(text):
        stage = _sdi_solidstack_stage(text)
        context = _sdi_solidstack_context(text)
        return hashlib.sha256(f"samsung-sdi|solidstack-humanoid|{stage}|{context}".encode()).hexdigest()
    title = re.sub(r"\s+-\s+[^-]+$", "", item["title"].lower()).strip()
    base = f"{title}|{item.get('source','').lower()}"
    return hashlib.sha256(base.encode()).hexdigest()


def _is_sdi_solidstack_robot(text: str) -> bool:
    return bool(SAMSUNG_SDI_RE.search(text) and SOLIDSTACK_RE.search(text) and ROBOT_BATTERY_RE.search(text))


def _sdi_solidstack_stage(text: str) -> str:
    if not _is_sdi_solidstack_robot(text):
        return ""
    if SDI_ASB_DELAY.search(text):
        return "delay"
    if SDI_ASB_SOP.search(text):
        return "mass_production"
    if SDI_ASB_ORDER.search(text):
        return "customer_order"
    if SDI_ASB_QUAL.search(text):
        return "customer_qualification"
    if SDI_ASB_SAMPLE.search(text):
        return "sample_supply"
    if SDI_ASB_EQUIPMENT.search(text):
        return "equipment_movein"
    if SDI_ASB_CAPACITY.search(text):
        return "capacity"
    if SDI_ASB_BASELINE.search(text):
        return "baseline"
    return "development"


def _sdi_solidstack_context(text: str) -> str:
    customers = [name for name, rx in SDI_ROBOT_CUSTOMERS if rx.search(text)]
    specs = re.findall(r"\d[\d,.]*\s*(?:GWh|MWh|kWh|Wh|Ah)", text, re.I)
    parts = customers + [re.sub(r"\s+", "", x.lower()) for x in specs[:2]]
    return "-".join(parts) if parts else "unnamed"


def topic_group(text: str) -> str | None:
    if re.search(r"로보티즈|ROBOTIS|DYNAMIXEL|다이나믹셀|Microduck|Reachy Mini|Pollen Robotics", text, re.I):
        return "robotis"

    battery_company = re.search(
        r"에코프로|EcoPro|LG에너지솔루션|LG Energy Solution|삼성SDI|Samsung SDI|SK온|SK On|"
        r"포스코퓨처엠|POSCO Future M|엘앤에프|L&F|한국 배터리|Korean Battery", text, re.I
    )
    battery_robot = re.search(
        r"휴머노이드|humanoid|피지컬AI|physical AI|robot|로봇", text, re.I
    )
    battery_term = re.search(
        r"배터리|battery|하이니켈|high[- ]nickel|전고체|solid[- ]state|황화물|sulfide|양극재|음극재|전해질", text, re.I
    )
    if battery_company and battery_robot and battery_term:
        return "battery"

    if re.search(r"Tesla|테슬라|特斯拉", text, re.I) and re.search(r"Optimus|옵티머스|擎天柱", text, re.I):
        return "tesla"

    if re.search(r"BYD|비야디|比亚迪", text, re.I) and re.search(r"PaXini|파시니|帕西尼", text, re.I):
        return "byd_paxini"

    return None


def score(item: dict) -> int:
    title = item["title"]
    text = f"{title} {item.get('description','')} {item.get('source','')}"
    source = item.get("source") or ""
    group = topic_group(text)
    if group is None:
        return -20
    if source in LOW_QUALITY_SOURCES:
        return -30
    if TITLE_NOISE.search(title) and not DIRECT_EVENT.search(text):
        return -20

    s = {
        "robotis": 6,
        "battery": 7,
        "tesla": 8,
        "byd_paxini": 7,
    }[group]

    for pat in HIGH:
        if re.search(pat, text, re.I):
            s += 1
    if NUMERIC.search(text):
        s += 3
    if source in OFFICIAL_OR_PRIMARY:
        s += 5
    elif source in TRUSTED:
        s += 3
    if DIRECT_EVENT.search(text):
        s += 4

    if group == "tesla" and re.search(r"5000|5,000|수천|千台|订单|batch|발주|주문", text, re.I):
        s += 5
    if group == "battery" and _is_sdi_solidstack_robot(text):
        stage = _sdi_solidstack_stage(text)
        if stage in {"baseline", "development"}:
            return 0
        s = max(s, 18)
        s += {
            "sample_supply": 10,
            "customer_qualification": 12,
            "customer_order": 16,
            "equipment_movein": 10,
            "capacity": 10,
            "mass_production": 18,
            "delay": 14,
        }.get(stage, 0)
    elif group == "battery" and re.search(r"상업 생산|commercial production|40톤|하이니켈|high[- ]nickel|전고체|solid[- ]state", text, re.I):
        s += 4
    if group == "byd_paxini" and re.search(r"공장|factory|工厂|데이터|data|数据|촉각|tactile|触觉|지분|stake", text, re.I):
        s += 4
    if group == "robotis" and re.search(r"수주|고객|양산|출하|완판|생산능력|우즈베키스탄|블록딜", text, re.I):
        s += 4
    return s


def category(text: str, group: str) -> str:
    if group == "battery" and _is_sdi_solidstack_robot(text):
        stage = _sdi_solidstack_stage(text)
        return {
            "sample_supply": "삼성SDI SolidStack · 휴머노이드 샘플 공급",
            "customer_qualification": "삼성SDI SolidStack · 휴머노이드 고객 검증",
            "customer_order": "삼성SDI SolidStack · 휴머노이드 고객 수주·선정",
            "equipment_movein": "삼성SDI SolidStack · 울산 양산설비 반입·설치",
            "capacity": "삼성SDI SolidStack · 양산 생산능력 확정",
            "mass_production": "삼성SDI SolidStack · 휴머노이드 양산 개시",
            "delay": "삼성SDI SolidStack · 양산·고객검증 일정 지연",
        }.get(stage, "휴머노이드 배터리 공급망")
    if group == "battery":
        return "휴머노이드 배터리 공급망"
    if group == "tesla":
        if re.search(r"5000|5,000|수천|order|주문|발주|订单", text, re.I):
            return "Optimus 양산·발주"
        return "Optimus 생산·공급망"
    if group == "byd_paxini":
        return "촉각·로봇 데이터"

    if re.search(r"블록딜|block deal|외국계|institution|지분|stake", text, re.I):
        return "수급·지분"
    if re.search(r"Goldman Sachs|골드만삭스|목표주가|price target|리포트", text, re.I):
        return "리서치·재평가"
    if re.search(r"우즈베키스탄|Uzbekistan|생산능력|capa|capacity|공장|factory|plant", text, re.I):
        return "생산능력·원가"
    if re.search(r"CJ대한통운|CJ Logistics|올리브영|Olive Young|투입|배치|deployment", text, re.I):
        return "현장 배치·고객 검증"
    if re.search(r"공급계약|수주|order|contract|customer|고객|납품|supply", text, re.I):
        return "수주·고객"
    if re.search(r"Microduck|Reachy Mini|Pollen Robotics|XL330", text, re.I):
        return "대당 액추에이터 탑재가치"
    if re.search(r"AI 사피엔스|AI Sapiens|\bK1\b|완판|sold out|판매|launch", text, re.I):
        return "완제품·플랫폼"
    return "액추에이터·피지컬AI"


def tag_for(group: str) -> str:
    return {
        "robotis": "로보티즈",
        "battery": "배터리",
        "tesla": "테슬라옵티머스",
        "byd_paxini": "촉각·로봇데이터",
    }[group]


def meaning(cat: str) -> str:
    mapping = {
        "휴머노이드 배터리 공급망": "EV 외 수요처가 휴머노이드로 넓어지는 신호입니다. 고에너지 밀도·경량화 요구가 하이니켈·전고체 소재의 신규 매출 경로로 이어지는지 봅니다.",
        "삼성SDI SolidStack · 휴머노이드 샘플 공급": "2027년 하반기 양산 목표라는 반복 가이던스에서 실제 고객용 샘플 출하로 한 단계 전진한 신호입니다. 고객 실명·셀 규격·샘플 수량·검증기간을 추적합니다.",
        "삼성SDI SolidStack · 휴머노이드 고객 검증": "샘플 공급을 넘어 고객 성능·안전·수명 검증을 통과하는 단계입니다. 검증 완료가 디자인윈·공급계약·양산 물량으로 이어지는지 확인합니다.",
        "삼성SDI SolidStack · 휴머노이드 고객 수주·선정": "휴머노이드가 첫 상용화 후보라는 기대가 실제 고객선정·공급계약으로 바뀌는 가장 강한 매출 전환 신호입니다. 로봇 대수×배터리 용량×평균판매단가로 잠재매출을 추적합니다.",
        "삼성SDI SolidStack · 울산 양산설비 반입·설치": "울산 전고체 계획이 실제 장비 발주·반입·설치·시운전으로 넘어가는 자본집행 신호입니다. 투자액·감가상각·시험생산·수율 램프를 함께 봅니다.",
        "삼성SDI SolidStack · 양산 생산능력 확정": "전고체 생산능력이 GWh 단위로 구체화되는 신호입니다. 고객 물량과 가동률이 뒤따르는지 확인해 과잉설비와 실제 매출 가능성을 구분합니다.",
        "삼성SDI SolidStack · 휴머노이드 양산 개시": "개발·샘플·고객검증을 넘어 실제 SOP에 들어간 단계입니다. 초기 수율·출하량·고객 배치와 반복수주를 확인합니다.",
        "삼성SDI SolidStack · 양산·고객검증 일정 지연": "2027년 하반기 목표나 고객 검증 일정이 뒤로 밀리는 역방향 시간표 신호입니다. 장비·수율·고객 승인 중 지연 원인을 분리해 봅니다.",
        "Optimus 양산·발주": "샘플·시험물량에서 배치 단위 발주로 넘어가는 신호입니다. 공급업체 생산능력 확대와 실제 부품 매출의 시간표를 앞당길 수 있습니다.",
        "Optimus 생산·공급망": "Fremont 생산라인 수율·주간 생산량·내부 출하가 공급망 주문으로 연결되는지 확인하는 신호입니다.",
        "촉각·로봇 데이터": "BYD 공장이 PaXini의 실제 산업 검증·데이터 수집장으로 바뀌는 구조입니다. 촉각센서·로봇손뿐 아니라 현장 데이터 자체가 자산화되는지 봅니다.",
        "수급·지분": "본업 매출보다 외국인·기관 수급과 오버행을 바꾸는 신호입니다. 기관 실명·보호예수·추가 지분변동을 확인합니다.",
        "리서치·재평가": "로봇 출하량뿐 아니라 로봇 1대당 액추에이터 수·탑재금액이 늘어나는 이중 물량 레버리지를 숫자로 확인하는 신호입니다.",
        "생산능력·원가": "현재 수요보다 생산능력이 병목인지를 확인합니다. 실제 가동률·수율·외부 OEM 주문이 매출과 총자산이익률을 좌우합니다.",
        "현장 배치·고객 검증": "연구용 시연에서 실제 물류·산업 작업으로 넘어가는 신호입니다. 소수 실증이 수십·수백대로 확대되는지가 핵심입니다.",
        "수주·고객": "테마가 실제 고객·수주·반복발주로 바뀌는 가장 강한 매출 확인 신호입니다.",
        "대당 액추에이터 탑재가치": "로봇 고도화로 관절 수가 늘면 완제품 출하 증가와 별개로 로봇 1대당 ROBOTIS 부품 매출 기회가 커집니다.",
        "완제품·플랫폼": "K1 자체 매출보다 연구자가 DYNAMIXEL-Q와 제어환경에 락인돼 향후 외부 OEM 액추에이터 수요로 이어지는지가 중요합니다.",
        "액추에이터·피지컬AI": "DYNAMIXEL이 연구용 부품에서 휴머노이드 양산 부품으로 전환되는지를 확인하는 신호입니다.",
    }
    return mapping[cat]


def risk(cat: str) -> str:
    mapping = {
        "휴머노이드 배터리 공급망": "아직 휴머노이드 대량 양산이 초기 단계라 소재 채택·셀 규격·고객 실명이 확정되지 않으면 실제 매출까지 시간이 걸릴 수 있습니다.",
        "삼성SDI SolidStack · 휴머노이드 샘플 공급": "샘플 출하는 양산 승인이나 매출 계약이 아닙니다. 고에너지밀도뿐 아니라 충방전 수명·출력·저온·충격·안전 검증이 실패하면 고객 채택이 지연될 수 있습니다.",
        "삼성SDI SolidStack · 휴머노이드 고객 검증": "고객 검증 통과 전까지 수율·수명·고출력 발열·팩 설계 문제가 남습니다. 검증 완료와 실제 발주를 별도 단계로 봅니다.",
        "삼성SDI SolidStack · 휴머노이드 고객 수주·선정": "고객 선정 뒤에도 로봇 자체 양산이 지연되면 셀 출하량이 작을 수 있습니다. 계약 물량·납기·로봇 1대당 용량과 반복발주를 확인합니다.",
        "삼성SDI SolidStack · 울산 양산설비 반입·설치": "장비 투입이 고객 수요보다 앞서면 감가상각과 총자산이익률 부담이 먼저 커질 수 있습니다. 시험생산 수율과 실제 고객 승인 시차가 핵심입니다.",
        "삼성SDI SolidStack · 양산 생산능력 확정": "명목 생산능력과 양품 생산량은 다릅니다. 전고체는 계면·압력·수율·검사시간 병목 때문에 초기 실효 생산능력이 낮을 수 있습니다.",
        "삼성SDI SolidStack · 휴머노이드 양산 개시": "SOP 시작과 안정 양산은 다릅니다. 초기 수율·불량률·보증·고객 로봇 양산속도가 예상보다 낮으면 매출 램프가 느려질 수 있습니다.",
        "삼성SDI SolidStack · 양산·고객검증 일정 지연": "일정 지연이 장비 문제인지 셀 수율인지 고객 로봇 일정인지 구분해야 합니다. 같은 2027년 목표 반복보다 실제 새 일정과 원인을 우선합니다.",
        "Optimus 양산·발주": "공급망 보도는 Tesla 공식 발주 공시와 다릅니다. 공급업체 실명·수량·납기·실제 출하를 추가 확인해야 합니다.",
        "Optimus 생산·공급망": "생산 수율이 계획보다 늦게 오르면 부품 발주와 공급업체 증설이 함께 지연될 수 있습니다.",
        "촉각·로봇 데이터": "전략협력과 대규모 상용매출은 다릅니다. 실제 로봇 배치 대수·데이터 유료화·촉각센서 반복수주를 확인해야 합니다.",
        "생산능력·원가": "증설보다 고객 채택이 늦으면 감가상각·운전자본 부담이 먼저 커질 수 있습니다.",
        "현장 배치·고객 검증": "작업 성공률·가동률·안전 검증이 낮으면 고객 확대가 지연될 수 있습니다.",
        "수급·지분": "클럽딜·외국계 인수만으로 장기 보유를 확정할 수 없으며 보호예수 미확인이 핵심 역풍입니다.",
        "리서치·재평가": "증권사 탑재가치는 실제 OEM 납품단가가 아니며 액추에이터 평균판매단가 상승과 혼동하면 안 됩니다.",
        "대당 액추에이터 탑재가치": "대량양산 과정에서 저가 대체품이나 자체 액추에이터로 전환되면 탑재가치가 낮아질 수 있습니다.",
        "수주·고객": "수주 규모·납기·반복 주문이 작으면 테마 대비 실적 민감도가 낮을 수 있습니다.",
        "완제품·플랫폼": "초기 연구용 수요가 산업용 대량 주문으로 이어지지 않으면 자체 완제품 매출은 제한적일 수 있습니다.",
        "액추에이터·피지컬AI": "실제 고객명·납품량·반복주문이 확인되지 않으면 기대감에 그칠 수 있습니다.",
    }
    return mapping[cat]


def verification(item: dict, group: str, text: str) -> str:
    source = item.get("source") or ""
    if group == "battery" and _is_sdi_solidstack_robot(text):
        stage = _sdi_solidstack_stage(text)
        if stage in {"baseline", "development"}:
            return "삼성SDI 공식 2027년 하반기 양산 목표·휴머노이드 적용 개발은 기준선 · 새 샘플/검증/수주/설비/양산 변화 아님"
        if source in OFFICIAL_OR_PRIMARY:
            return "삼성SDI 공식·1차 자료 · 샘플/고객검증/수주/설비/양산 단계 확인"
        return "보도 단계 · 삼성SDI·고객사 공식자료로 단계 변화 교차확인"
    if group == "tesla" and re.search(r"5000|5,000|수천|订单|order|발주|주문", text, re.I):
        return "공급망 보도 · Tesla 공식 확인 전"
    if source in OFFICIAL_OR_PRIMARY:
        return "공식·1차 자료"
    if source in TRUSTED:
        return "신뢰 매체 보도"
    return "보도 단계 · 추가 교차검증 필요"


def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"seen": [], "seeded": False}


def clean_title(title: str, source: str) -> str:
    if source:
        suffix = f" - {source}"
        if title.endswith(suffix):
            return title[:-len(suffix)].strip()
    return title.strip()


def esc_text(value: str) -> str:
    return html.escape(value or "", quote=False)


def esc_attr(value: str) -> str:
    return html.escape(value or "", quote=True)


def select_diverse(items: list[dict], seen: set[str], force: bool, limit: int) -> list[dict]:
    candidates = items if force else [x for x in items if x["key"] not in seen]
    if not candidates:
        return []

    chosen: list[dict] = []
    used_keys: set[str] = set()
    groups = ["tesla", "battery", "robotis", "byd_paxini"]

    # First pass: make sure one high-signal item from each lane can surface.
    for group in groups:
        for x in candidates:
            if x.get("group") == group and x["key"] not in used_keys:
                chosen.append(x)
                used_keys.add(x["key"])
                break
        if len(chosen) >= limit:
            return chosen

    # Second pass: fill by score / freshness.
    for x in candidates:
        if x["key"] in used_keys:
            continue
        chosen.append(x)
        used_keys.add(x["key"])
        if len(chosen) >= limit:
            break
    return chosen


def _source_row_key(item):
    """Stable retry identity for a public article, independent of partial classification."""
    if not isinstance(item, dict):
        return hashlib.sha256(repr(item).encode()).hexdigest()
    fields = (item.get("link"), item.get("title"), item.get("source"))
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, default=str).encode()).hexdigest()


def _error_label(exc):
    """Report exception kind and failing code location, not URLs or credentials."""
    import traceback
    frames = traceback.extract_tb(exc.__traceback__)
    location = ""
    if frames:
        last = frames[-1]
        location = f" at {pathlib.Path(last.filename).name}:{last.lineno}:{last.name}"
    http = f" HTTP_{exc.code}" if isinstance(exc, urllib.error.HTTPError) else ""
    return type(exc).__name__ + http + location


def _transient_feed_error(exc):
    # Existing Dec-05 retry already covers a first retry. Do not repeatedly
    # hit a blocked/rate-limited source, or retry programming exceptions.
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (408, 425, 500, 502, 503, 504)
    if isinstance(exc, urllib.error.URLError):
        return isinstance(exc.reason, (TimeoutError, ConnectionError))
    return isinstance(exc, (TimeoutError, ConnectionError, ET.ParseError))


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    state = load_state()
    seen = set(state.get("seen", []))
    all_items: dict[str, dict] = {}
    errors: list[str] = []
    ok_queries = 0

    # RSS discovery is I/O-bound. Keep result processing in original query
    # order, but overlap a few slow network reads so one feed cannot stall
    # all other feeds until the 18-minute GitHub Actions job limit.
    # Wrappers only collect; dedup and source grading remain single-threaded.
    from concurrent.futures import ThreadPoolExecutor
    import time

    def _fetch_one(q):
        started = time.monotonic()
        try:
            return query_news(q), None, time.monotonic() - started
        except Exception as exc:
            return None, exc, time.monotonic() - started

    failed_items = {}
    recovered_items = set()
    fetched_queries = 0
    fetch_failures = []
    processing_failures = []
    failed_feeds = []
    retry_successes = 0

    def _process_item(item, qid, query_label=None):
        rid = _source_row_key(item)
        try:
            x = dict(item)
            text = f"{x['title']} {x.get('description','')} {x.get('source','')}"
            group = topic_group(text)
            if group is not None:
                k = key(x)
                x["key"] = k
                x["group"] = group
                x["score"] = score(x)
                prev = all_items.get(k)
                if prev is None or x["score"] > prev["score"]:
                    all_items[k] = x
            failed_items.pop(rid, None)
            recovered_items.add(rid)
            return True
        except Exception as exc:
            label = _error_label(exc)
            # Preserve the original public row, never a partially mutated key
            # or a sent flag. Other rows in the feed must still be processed.
            if rid not in recovered_items:
                if isinstance(item, dict):
                    failed_items[rid] = {"item": dict(item), "error": label}
                else:
                    failed_items[rid] = {"item": {"raw_invalid_row": repr(item)}, "error": label}
            errors.append(f"{query_label or qid}: {label} (item {rid[:12]})")
            print(f"ROBOTIS article_processing_error query_hash={qid} item_hash={rid[:12]} error={label}", flush=True)
            return False

    def _process_feed(q, items):
        nonlocal ok_queries, fetched_queries
        qid = hashlib.sha256(q.encode()).hexdigest()[:12]
        fetched_queries += 1
        complete = True
        for item in items:
            if not _process_item(item, qid, q):
                complete = False
        if complete:
            ok_queries += 1
        else:
            processing_failures.append(qid)

    # Replay known processing failures even if the RSS row has disappeared.
    # The ordinary freshness, source grading, selection and delivery gates
    # still apply; replay is not a forced historical send.
    for entry in state.get("source_retry_items") or []:
        if isinstance(entry, dict) and isinstance(entry.get("item"), dict):
            _process_item(entry["item"], "retained")

    with ThreadPoolExecutor(max_workers=max(1, min(3, len(QUERIES)))) as pool:
        for i, (q, outcome) in enumerate(zip(QUERIES, pool.map(_fetch_one, QUERIES)), 1):
            items, fetch_error, elapsed = outcome
            qid = hashlib.sha256(q.encode()).hexdigest()[:12]
            print(f"ROBOTIS feed {i}/{len(QUERIES)} query_hash={qid} duration_sec={elapsed:.1f} result={'error' if fetch_error else 'ok'}", flush=True)
            if fetch_error is not None:
                print(f"ROBOTIS feed_error query_hash={qid} error={_error_label(fetch_error)}", flush=True)
                failed_feeds.append((q, fetch_error))
                continue
            _process_feed(q, items)

    # A bounded second pass only for unresolved transient feed failures.
    # No new retries for HTTP 401/403/429 or programming exceptions.
    eligible = [i for i, (_, exc) in enumerate(failed_feeds) if _transient_feed_error(exc)][:6]
    retry_results = {}
    if eligible:
        time.sleep(1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            for i, outcome in zip(eligible, pool.map(_fetch_one, [failed_feeds[j][0] for j in eligible])):
                retry_results[i] = outcome
    for i, (q, exc) in enumerate(failed_feeds):
        qid = hashlib.sha256(q.encode()).hexdigest()[:12]
        if i in retry_results:
            items, retry_error, elapsed = retry_results[i]
            if retry_error is None:
                retry_successes += 1
                print(f"ROBOTIS recovery_retry query_hash={qid} result=recovered", flush=True)
                _process_feed(q, items)
                continue
            exc = retry_error
        label = _error_label(exc)
        fetch_failures.append({"query_hash": qid, "error": label})
        errors.append(f"{q}: {label} (feed {qid})")
        print(f"ROBOTIS unresolved_feed query_hash={qid} error={label}", flush=True)

    source_health = {
        "checked_at_utc": NOW.isoformat(), "queries_total": len(QUERIES),
        "queries_fetched": fetched_queries, "queries_complete": ok_queries,
        "fetch_failures": fetch_failures, "processing_failed_queries": processing_failures,
        "unresolved_items": len(failed_items), "recovered_feeds": retry_successes,
    }
    complete = ok_queries == len(QUERIES) and not failed_items
    source_health["outcome"] = "complete" if complete else ("failed" if ok_queries == 0 else "partial")
    (OUT_DIR / "robotis_physical_ai_watch_source_health.json").write_text(
        json.dumps(source_health, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"ROBOTIS source audit fetched={fetched_queries}/{len(QUERIES)} complete={ok_queries}/{len(QUERIES)} fetch_failed={len(fetch_failures)} processing_failed={len(processing_failures)} unresolved_items={len(failed_items)} recovered_feeds={retry_successes}", flush=True)

    if ok_queries == 0:
        raise SystemExit("All source queries failed to fetch or process")

    cutoff = NOW - dt.timedelta(days=4)
    recent: list[dict] = []
    for x in all_items.values():
        pub = None
        if x.get("published"):
            try:
                pub = dt.datetime.fromisoformat(x["published"])
            except Exception:
                pass
        if pub and pub < cutoff:
            continue
        if x["score"] >= 11:
            recent.append(x)
    recent.sort(key=lambda x: (x["score"], x.get("published") or ""), reverse=True)

    # Preserve public candidate evidence for audits even when a later retry
    # meets source throttling. Do not require another live fetch to explain
    # selection, overflow, or a suspected reprint.
    candidate_audit = {
        "checked_at_utc": NOW.isoformat(),
        "queries_ok": ok_queries, "queries_total": len(QUERIES),
        "source_health": source_health,
        "events": [dict(
            {field: x.get(field) for field in
             ("key", "group", "score", "title", "link", "source", "source_url", "published")},
            description_excerpt=str(x.get("description") or "")[:1200],
            previously_seen=x["key"] in seen,
        ) for x in recent],
    }
    (OUT_DIR / "robotis_physical_ai_watch_candidates.json").write_text(
        json.dumps(candidate_audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    first = not bool(state.get("seeded"))
    if first and not FORCE:
        selected: list[dict] = []
    else:
        selected = select_diverse(recent, seen, FORCE, MAX_ALERTS)

    # Initial no-alert seeding still marks the discovery baseline.
    # Thereafter only candidates actually selected for possible delivery may
    # become seen; never retire overflow items merely because MAX_ALERTS
    # excluded them from this run's Telegram payload.
    for x in (recent if first and not FORCE else selected):
        seen.add(x["key"])
    seen_list = list(seen)[-3500:]
    pending = {
        "seeded": True,
        "updated_at": NOW.isoformat(),
        "seen": seen_list,
        "last_selected": [x["key"] for x in selected],
        "last_selected_events": [
            {field: x.get(field) for field in
             ("key", "group", "title", "link", "source", "source_url", "published")}
            for x in selected
        ],
        "groups": sorted({x.get("group", "") for x in recent}),
        "source_health": source_health,
        "source_retry_items": list(failed_items.values()),
        "last_complete_source_check_utc": NOW.isoformat() if complete else state.get("last_complete_source_check_utc"),
    }
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2), encoding="utf-8")

    lines: list[str] = []
    if selected:
        lines.extend([
            "🚨 <b>피지컬AI·로봇 공급망 구조 변화 감지</b>",
            f"<b>신규 고신호 {len(selected)}건</b>",
            "━━━━━━━━━━━━━━━━━━",
            "",
        ])

        for i, x in enumerate(selected, 1):
            text = f"{x['title']} {x.get('description','')}"
            group = x["group"]
            cat = category(text, group)
            when = ""
            if x.get("published"):
                try:
                    date_format = "%Y-%m-%d" if x.get("published_precision") == "day" else "%m/%d %H:%M"
                    when = dt.datetime.fromisoformat(x["published"]).astimezone(KST).strftime(date_format)
                except Exception:
                    pass

            source = x.get("source") or "미상"
            title = clean_title(x["title"], source)
            # Final user-facing safeguard: if a module leaves a Chinese/Japanese
            # headline untranslated, fall back to the already-Korean event category
            # instead of exposing foreign prose. Product/company identifiers may
            # remain in Latin script inside Korean titles.
            if re.search(r'[\u3400-\u9fff]', title) and not re.search(r'[가-힣]', title):
                title = cat
            source_time = esc_text(source)
            if when:
                source_time += f" · {esc_text(when)} KST"

            lines.extend([
                f"<b>{i}. {esc_text(tag_for(group))} {esc_text(title)}</b>",
                f"<b>분류</b>  {esc_text(cat)}",
                f"<b>출처</b>  {source_time}",
                f"<b>확인</b>  {esc_text(verification(x, group, text))}",
                "",
                f"💡 <b>핵심</b>  {esc_text(meaning(cat))}",
            ])
            if x.get("component_demand_note"):
                lines.append(f"📦 <b>부품 물량 환산</b>  {esc_text(x['component_demand_note'])}")
            lines.extend([
                f"⚠️ <b>체크</b>  {esc_text(risk(cat))}",
                f"<a href=\"{esc_attr(x['link'])}\"><b>원문</b></a>",
                "",
                "──────────────────",
                "",
            ])

        lines.append(
            "<b>판정 기준</b>  실적·수급·시간표를 바꾸는 새 사실만 알림. 단순 주가·ETF·테마 반복은 제외."
        )

    ALERT_PATH.write_text("\n".join(lines).strip(), encoding="utf-8")

    counts: dict[str, int] = {}
    for x in recent:
        counts[x["group"]] = counts.get(x["group"], 0) + 1

    status = [
        "# Physical AI Supply Chain Watch",
        f"- checked_at_kst: {NOW.astimezone(KST).isoformat()}",
        f"- queries_ok: {ok_queries}/{len(QUERIES)}",
        f"- source_outcome: {source_health['outcome']}",
        f"- queries_fetched: {fetched_queries}/{len(QUERIES)}",
        f"- fetch_failures: {len(fetch_failures)}",
        f"- processing_failed_queries: {len(processing_failures)}",
        f"- unresolved_items: {len(failed_items)}",
        f"- high_signal_recent: {len(recent)}",
        f"- selected_new: {len(selected)}",
        f"- first_seed: {first}",
        f"- force_summary: {FORCE}",
        f"- group_counts: {json.dumps(counts, ensure_ascii=False)}",
        "- telegram_format: HTML",
        "- original_link_emoji: none",
    ]
    if errors:
        status.append("- errors:")
        status.extend(f"  - {e}" for e in errors)
    STATUS_PATH.write_text("\n".join(status) + "\n", encoding="utf-8")


def reconcile_pending_with_rendered(pre_state: dict) -> None:
    """Only retire selected events that survive all final message filters.

    Historical keys are immutable, and first-run silent seeding is unchanged.
    Public event provenance is kept alongside the hashes for subsequent audits.
    Delivery is still committed only after the workflow verifies send receipts.
    """
    if not pre_state.get("seeded") or not PENDING_PATH.exists():
        return
    pending = json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    events = pending.get("last_selected_events")
    if not isinstance(events, list):
        return
    rendered = ALERT_PATH.read_text(encoding="utf-8") if ALERT_PATH.exists() else ""
    links = {html.unescape(url) for url in
             re.findall(r'''href=["']([^"']+)["']''', rendered)}
    kept = [event for event in events if event.get("link") in links]
    kept_keys = {event.get("key") for event in kept}
    rejected = set(pending.get("last_selected") or []) - kept_keys
    old_seen = set(pre_state.get("seen") or [])
    pending["seen"] = list(dict.fromkeys(
        list(pre_state.get("seen") or []) +
        [key for key in pending.get("seen", []) if key not in rejected]
    ))
    pending["last_selected"] = [key for key in pending.get("last_selected", [])
                                if key in kept_keys]
    pending["last_selected_events"] = kept
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
    print(f"ROBOTIS final rendering: {len(kept)} retained, "
          f"{len(rejected - old_seen)} unsent keys remain eligible", flush=True)


if __name__ == "__main__":
    main()

