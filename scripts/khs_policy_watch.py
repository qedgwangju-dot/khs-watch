#!/usr/bin/env python3
"""KHS policy/regulatory high-impact watch.

Runs in GitHub Actions. Source-first watcher for official policy, legal,
regulatory, offshore wind permit, SEC EDGAR, and trusted policy signals.
"""

from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html
import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    import khs_policy_document_facts as document_facts
except ImportError:
    from scripts import khs_policy_document_facts as document_facts

try:
    from khs_policy_alert_explainer import ensure_explained, explanation_lines, is_state_smr_moc_policy
    from khs_article_detail import extract_article_detail
    from khs_source_fetch import fetch_text as shared_fetch_text, record_source_failure
    from khs_china_robot_export_control import is_notice_63_listing, extract_mofcom_article
except ImportError:  # pragma: no cover - supports module-style local tests.
    from scripts.khs_policy_alert_explainer import ensure_explained, explanation_lines, is_state_smr_moc_policy
    from scripts.khs_article_detail import extract_article_detail
    from scripts.khs_source_fetch import fetch_text as shared_fetch_text, record_source_failure
    from scripts.khs_china_robot_export_control import is_notice_63_listing, extract_mofcom_article

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "out"
DATA_DIR = ROOT / "data"
SEEN_PATH = DATA_DIR / "khs_policy_watch_seen.json"
PENDING_SEEN_PATH = OUT_DIR / "khs_policy_watch_pending_seen.json"
GRID_SCALED_EVENT_KEY = "us-doe-grid-scaled-funding-opportunity-2026-10-30"
FCC_UPPER_C_BAND_COORDINATOR_EVENT_KEY = "us-fcc-upper-c-band-relocation-coordinator-rsm-2026-11-24"
FCC_ACAM_EXTENSION_EVENT_KEY = "us-fcc-acam-i-support-extension-2026-11-16"
GRID_SCALED_NEWS_URL = (
    "https://www.energy.gov/articles/"
    "energy-department-announces-over-230-million-funding-opportunity-strengthen-americas-grid"
)
GRID_SCALED_OFFICIAL_SOURCES = (
    ("DOE news", GRID_SCALED_NEWS_URL),
    ("Grants.gov", "https://www.grants.gov/search-results-detail/364174"),
    ("Grants.gov simpler", "https://simpler.grants.gov/opportunity/f5ae758f-11a7-4897-81c2-553821ff2270"),
)

KST = ZoneInfo("Asia/Seoul")
UTC = dt.timezone.utc

SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "KHS-policy-watch/0.2 contact=please-set-SEC_USER_AGENT")
MAX_ALERTS = int(os.getenv("KHS_WATCH_MAX_ALERTS", "5"))
MAX_SOURCE_AGE_HOURS = int(os.getenv("KHS_SOURCE_MAX_AGE_HOURS", "72"))
WHITEHOUSE_MAX_AGE_HOURS = int(os.getenv("KHS_WHITEHOUSE_MAX_AGE_HOURS", "120"))
WHITEHOUSE_DETAIL_LIMIT = int(os.getenv("KHS_WHITEHOUSE_DETAIL_LIMIT", "56"))
WHITEHOUSE_DETAIL_PER_SOURCE = int(os.getenv("KHS_WHITEHOUSE_DETAIL_PER_SOURCE", "8"))
MOFCOM_YEAR = dt.datetime.now(tz=KST).year

SEC_COMPANY_WATCHLIST = {
    "NVDA": "0001045810",
    "MU": "0000723125",
    "AVGO": "0001730168",
    "AMD": "0000002488",
    "INTC": "0000050863",
    "TSM": "0001046179",
    "ASML": "0000937966",
    "ARM": "0001973239",
    "AAPL": "0000320193",
    "MSFT": "0000789019",
    "ORCL": "0001341439",
}
SEC_WATCH_FORMS = {"8-K", "6-K", "10-Q", "10-K", "20-F", "40-F", "S-3", "424B5", "SC 13D", "SC 13G"}

MAJOR_FILING_KEYWORDS = [
    "material definitive agreement",
    "supply agreement",
    "customer agreement",
    "guidance",
    "contract",
    "merger",
    "acquisition",
    "joint venture",
    "offering",
    "convertible",
    "credit agreement",
]

STAGE_KEYWORDS = {
    "court_order": [
        "court order", "ruling", "injunction", "stay", "vacated", "dismisses appeal",
        "appeal dismissed", "withdraws appeal", "voluntary dismissal", "판결", "항소 취하", "집행정지", "가처분",
    ],
    "final_rule": ["final rule", "finalizes", "effective date", "implementation", "interim final rule", "최종 규칙", "시행일"],
    "permit_restart": [
        "permit", "permitting", "approval", "authorization", "license", "lease", "leasing",
        "outer continental shelf", "ocs", "construction and operations plan", "cop", "record of decision",
        "environmental impact statement", "eis", "restarts", "resumes", "freeze", "pause", "허가", "승인", "동결 해제",
    ],
    "sanctions_tariffs_export": ["sanctions", "tariff", "section 301", "section 232", "export controls", "entity list", "ofac", "bis", "관세", "제재", "수출통제"],
    "china_trade_controls": [
        "export ban", "export bans", "export suspension", "suspend exports", "suspended exports",
        "export restriction", "export restrictions", "export licensing", "dual-use items",
        "anti-dumping", "antidumping", "countervailing", "tariff", "tariffs",
        "出口管制", "暂停出口", "停止出口", "禁止出口", "出口禁令", "出口许可",
        "暂停", "停止", "禁止", "出口",
        "两用物项", "关税", "反倾销", "反补贴", "不可靠实体清单", "管控名单",
    ],
    "agency_order": ["order", "directive", "notice of proposed rulemaking", "nopr", "request for comments", "hearing", "comment deadline", "notice to lessees", "ntls", "명령", "의견수렴", "청문"],
    "energy_security_policy": [
        "department of energy", "doe", "loan", "loans", "loan guarantee", "conditional commitment",
        "low-cost loan", "funding opportunity", "notice of intent", "grant", "award", "selected",
        "prohibit", "prohibition", "restriction", "ban", "efficiency standard", "emergency order",
        "grid deployment", "transmission facilitation", "critical materials", "nuclear fuel",
    ],
    "state_smr_moc_policy": [
        "memorandum of cooperation", "moc", "small modular reactor",
        "small modular reactors", "smr", "bwrx-300", "first program",
        "samsung c&t", "ge vernova", "hitachi", "sge", "smr regional training hub",
    ],
    "agriculture_supply_policy": [
        "fertilizer", "phosphate", "phosphate fertilizer", "agriculture", "farm resilience",
        "regenerative agriculture", "biofuel", "biofuel feedstock", "feedstocks", "food supply",
        "duty-free importation", "temporary duty-free", "비료", "인산", "농업", "바이오연료", "식량",
    ],
    "fcc_decision_notice": [
        "open meeting", "commission meeting", "tentative agenda",
        "sunshine notice", "items on circulation", "circulation", "draft order", "report and order",
        "order on reconsideration", "declaratory ruling", "notice of proposed rulemaking", "nprm",
        "further notice of proposed rulemaking", "fnprm", "notice of inquiry", "noi", "proposed rule",
        "rulemaking", "public notice", "spectrum auction", "spectrum", "broadband", "satellite",
        "space bureau", "wireless telecommunications bureau", "wireline competition bureau",
        "covered list", "equipment authorization", "national security", "foreign adversary",
        "secure equipment", "communications supply chain", "connected device", "connected devices",
        "internet of things", "iot", "cyber trust mark", "inverter", "energy inverter",
        "optical transceiver", "optical transceivers", "fiber optic transceiver", "fiber-optic transceiver",
        "optical module", "optical modules", "3.2t", "1.6t", "800g",
    ],
    "presidential_action": [
        "executive order", "presidential memorandum", "presidential determination", "national security memorandum",
        "national security presidential memorandum", "presidential permit", "proclamation", "administrative order",
        "delegation of authority", "continuation of the national emergency",
        "fact sheet", "remarks by president", "remarks by president trump", "statement from president",
        "president donald j. trump", "president trump", "trump administration",
        "iran", "israel", "middle east", "hormuz", "strait of hormuz", "red sea", "houthi",
        "missile", "strike", "ceasefire", "war powers", "oil", "brent", "wti", "tanker", "shipping",
        "행정명령", "대통령 각서", "대통령 결정", "트럼프 대통령", "백악관 발언",
    ],
    "company_filing": [
        "8-k", "6-k", "10-q", "10-k", "20-f", "material definitive agreement", "supply agreement",
        "customer agreement", "contract", "joint venture", "guidance", "merger", "acquisition", "offering",
        "convertible", "공급계약", "수주", "합작", "가이던스", "단일판매", "유상증자", "전환사채",
        "신주인수권", "자기주식", "타법인주식", "합병", "최대주주", "투자판단",
    ],
    "fda_decision": ["fda approves", "fda approval", "complete response letter", "crl", "rejection"],
    "treasury_borrowing": [
        "marketable borrowing estimates", "privately-held net marketable debt",
        "quarterly refunding", "borrowing estimate", "cash balance",
    ],
}

SECTOR_KEYWORDS = {
    "풍력/해상풍력": ["wind", "offshore wind", "boem", "bsee", "renewable", "ocs", "lease", "cop"],
    "전력망/데이터센터": ["ferc", "doe", "department of energy", "grid", "electric grid", "transmission", "large load", "data center", "power", "inverter", "energy inverter", "grid deployment", "transmission facilitation"],
    "원전/전력기기": [
        "doe", "department of energy", "department of state", "state department",
        "nuclear", "reactor", "uranium", "nuclear fuel", "transformer", "ap1000",
        "smr", "small modular reactor", "small modular reactors", "bwrx-300",
        "first program", "ge vernova", "hitachi", "samsung c&t",
    ],
    "반도체/AI": ["semiconductor", "chips", "bis", "export controls", "nvidia", "hbm", "ai"],
    "2차전지/핵심광물": ["battery", "lithium", "critical minerals", "ira", "ev"],
    "방산/지정학": [
        "sanctions", "missile", "defense", "iran", "israel", "middle east", "hormuz",
        "strait of hormuz", "red sea", "houthi", "strike", "ceasefire", "war powers",
        "russia", "ukraine", "nato", "china", "taiwan", "north korea", "usfk",
    ],
    "정유/화학/해운": [
        "oil", "brent", "wti", "crude", "lng", "natural gas", "hormuz", "strait of hormuz",
        "red sea", "houthi", "tanker", "shipping", "freight", "maritime",
    ],
    "바이오/FDA": ["fda", "clinical", "drug", "crl"],
    "관세/수출주": ["tariff", "section 301", "section 232", "ustr", "customs", "duty", "quota", "safeguard", "anti-dumping"],
    "중국 수출통제/핵심소재": [
        "mofcom", "china ministry of commerce", "chinese ministry of commerce", "商务部",
        "出口管制", "暂停出口", "停止出口", "禁止出口", "出口禁令", "两用物项",
        "helium", "氦", "rare earth", "稀土", "gallium", "镓", "germanium", "锗",
        "graphite", "石墨", "antimony", "锑", "tungsten", "钨", "indium", "铟",
    ],
    "반도체/디스플레이/산업가스": [
        "helium", "氦", "gallium", "镓", "germanium", "锗", "indium", "铟",
        "semiconductor material", "semiconductor materials", "industrial gas", "industrial gases",
    ],
    "비료/농화학/음식료 원가": ["fertilizer", "phosphate", "agriculture", "farm", "regenerative agriculture", "biofuel", "feedstock", "food supply", "비료", "인산", "농업", "바이오연료", "식량"],
    "통신/FCC/위성": [
        "fcc", "federal communications commission", "spectrum", "broadband", "wireless", "wireline",
        "satellite", "space bureau", "net neutrality", "universal service", "equipment authorization",
        "telecommunications", "auction", "covered list", "national security", "foreign adversary",
        "secure equipment", "communications supply chain", "connected device", "connected devices",
        "internet of things", "iot", "cyber trust mark", "inverter",
        "optical transceiver", "optical transceivers", "fiber optic transceiver", "fiber-optic transceiver",
        "optical module", "optical modules", "3.2t", "1.6t", "800g",
    ],
    "광통신/AI 데이터센터": [
        "optical transceiver", "optical transceivers", "fiber optic transceiver", "fiber-optic transceiver",
        "optical module", "optical modules", "3.2t", "1.6t", "800g", "dsp", "laser", "inp substrate",
    ],
    "행정명령/대통령문서": [
        "executive order", "presidential memorandum", "presidential determination", "national security memorandum",
        "presidential permit", "proclamation",
    ],
}

BSEE_STATIC_EXCLUDE = ["approval process", "forms", "about", "faq", "data center", "statistics"]
BSEE_STRONG_TERMS = [
    "notice to lessees", "ntls", "record of decision", "construction and operations plan", "cop",
    "lease sale", "lease area", "final rule", "injunction", "appeal", "vacated", "withdraws", "resumes",
    "restarts", "freeze", "pause", "offshore wind",
]
PRESIDENTIAL_ACTION_STATIC_EXCLUDE = [
    "nominations sent to the senate", "nomination sent to the senate", "nomination and withdrawal",
    "nominations & appointments",
    "privacy policy", "subscribe",
]
PRESIDENTIAL_ACTION_EXACT_EXCLUDE = {
    "all", "releases", "presidential actions", "executive orders", "nominations & appointments",
    "presidential memoranda", "proclamations", "fact sheets", "remarks", "research",
}
TRUMP_MARKET_MOVING_TERMS = [
    "tariff", "tariffs", "section 301", "section 232", "export control", "export controls",
    "sanctions", "china", "taiwan", "korea", "south korea", "north korea", "usfk",
    "defense", "burden sharing", "nato", "semiconductor", "semiconductors", "chip", "chips",
    "ai", "artificial intelligence", "data center", "power grid", "electric grid", "nuclear",
    "reactor", "uranium", "energy", "oil", "brent", "wti", "lng", "natural gas", "iran",
    "israel", "middle east", "hormuz", "strait of hormuz", "red sea", "houthi", "missile",
    "strike", "ceasefire", "war", "war powers", "tanker", "shipping", "russia", "ukraine",
    "fed", "federal reserve", "rate", "rates", "dollar", "steel", "copper", "transformer",
    "pharma", "drug price", "drug prices", "autos", "ev", "supply chain",
]
TRUMP_OFFICIAL_REMARK_STRONG_TERMS = [
    "tariff", "tariffs", "section 301", "section 232", "export control", "export controls",
    "sanctions", "defense spending", "burden sharing", "usfk", "semiconductor", "semiconductors",
    "chip", "chips", "ai", "artificial intelligence", "data center", "power grid", "electric grid",
    "nuclear", "reactor", "uranium", "energy", "oil", "brent", "wti", "lng", "natural gas",
    "hormuz", "strait of hormuz", "red sea", "houthi", "missile", "strike", "ceasefire",
    "war powers", "tanker", "shipping", "fed", "federal reserve", "rate", "rates", "dollar",
    "steel", "copper", "transformer", "pharma", "drug price", "drug prices", "autos", "ev",
    "supply chain",
]
FCC_STATIC_EXCLUDE = [
    "about the fcc", "consumer", "licensing", "forms", "jobs", "contact", "privacy policy",
    "foia", "no fear act", "inspector general", "rss", "subscribe", "archive",
]
FCC_EXACT_EXCLUDE = {
    "home", "about", "proceedings & actions", "licensing & databases", "reports & research",
    "news & events", "for consumers", "browse by category", "daily digest", "public notices",
    "news releases", "speeches", "statements", "open commission meetings",
}
FCC_STRONG_TERMS = [
    "open meeting", "commission meeting", "tentative agenda", "sunshine notice", "items on circulation",
    "draft", "report and order", "order on reconsideration", "declaratory ruling", "notice of proposed rulemaking",
    "nprm", "further notice of proposed rulemaking", "fnprm", "notice of inquiry", "noi", "public notice",
    "proposed rule", "rulemaking", "spectrum", "auction", "broadband", "satellite", "space bureau",
    "wireless", "wireline", "net neutrality", "universal service", "equipment authorization",
    "covered list", "national security", "foreign adversary", "secure equipment",
    "communications supply chain", "inverter", "energy inverter", "solar inverter",
    "optical transceiver", "optical transceivers", "fiber optic transceiver", "fiber-optic transceiver",
    "optical module", "optical modules", "3.2t", "1.6t", "800g",
    "connected device", "connected devices", "internet of things", "iot", "cyber trust mark",
    "drone", "camera", "router", "robocall", "cybersecurity", "emergency alert", "911",
]

FCC_ADMIN_REPORTING_TERMS = [
    "resilient networks",
    "disruptions to communications",
    "disaster information reporting system",
    "dirs",
    "outage reporting",
    "network outage reporting",
    "communications disruption",
    "disaster reporting",
]

@dataclass
class Source:
    name: str
    url: str
    kind: str = "rss"


SOURCES = [
    Source(
        "China MOFCOM announcements",
        "https://www.mofcom.gov.cn/zcjd/index.html",
        "mofcom_html",
    ),
    Source(
        "China MOFCOM announcements",
        f"https://www.mofcom.gov.cn/zcfb/blgg/gg/{MOFCOM_YEAR}/index.html",
        "mofcom_html",
    ),
    Source("Federal Register energy", "https://www.federalregister.gov/documents/search.rss?conditions%5Bterm%5D=energy+permit+final+rule"),
    Source("Federal Register chips export", "https://www.federalregister.gov/documents/search.rss?conditions%5Bterm%5D=semiconductor+export+controls+final+rule"),
    Source("Federal Register tariffs", "https://www.federalregister.gov/documents/search.rss?conditions%5Bterm%5D=tariff+section+301+final+rule"),
    Source("Federal Register Korea trade remedies", "https://www.federalregister.gov/api/v1/documents.json?conditions%5Bterm%5D=Republic+of+Korea+antidumping+countervailing+final+results+administrative+review&order=newest&per_page=20", "federal_register_json"),
    Source("Federal Register polysilicon Section 232", "https://www.federalregister.gov/documents/search.rss?conditions%5Bterm%5D=polysilicon+proclamation+11052+section+232+stockpiling+minimum+import+price"),
    Source("Federal Register Commerce national security", "https://www.federalregister.gov/documents/search.rss?conditions%5Bterm%5D=commerce+national+security+import+export+controls+tariff+semiconductor+robot+inverter"),
    Source("Federal Register DOE FERC NRC power", "https://www.federalregister.gov/documents/search.rss?conditions%5Bterm%5D=doe+ferc+nrc+power+grid+nuclear+data+center+transformer+reactor+loan"),
    Source("Federal Register DOE restrictions loans", "https://www.federalregister.gov/documents/search.rss?conditions%5Bterm%5D=department+of+energy+loan+guarantee+funding+opportunity+restriction+ban+efficiency+standard+critical+materials"),
    Source("Federal Register agriculture supply", "https://www.federalregister.gov/documents/search.rss?conditions%5Bterm%5D=fertilizer+phosphate+agriculture+biofuel+feedstock+food+supply+tariff+emergency"),
    Source("Federal Register FCC", "https://www.federalregister.gov/api/v1/documents.json?conditions%5Bagencies%5D%5B%5D=federal-communications-commission&order=newest&per_page=20", "federal_register_json"),
    Source("Federal Register presidential documents", "https://www.federalregister.gov/api/v1/documents.json?conditions%5Btype%5D%5B%5D=PRESDOCU&order=newest&per_page=20", "federal_register_json"),
    Source("White House executive orders", "https://www.whitehouse.gov/presidential-actions/executive-orders/", "whitehouse_html"),
    Source("White House presidential memoranda", "https://www.whitehouse.gov/presidential-actions/presidential-memoranda/", "whitehouse_html"),
    Source("White House proclamations", "https://www.whitehouse.gov/presidential-actions/proclamations/", "whitehouse_html"),
    Source("White House fact sheets", "https://www.whitehouse.gov/fact-sheets/", "whitehouse_html"),
    Source("White House remarks", "https://www.whitehouse.gov/remarks/", "whitehouse_html"),
    Source("White House videos", "https://www.whitehouse.gov/videos/", "whitehouse_html"),
    Source("White House briefings statements", "https://www.whitehouse.gov/briefings-statements/", "whitehouse_html"),
    Source("State Department office spokesperson", "https://www.state.gov/releases/office-of-the-spokesperson/", "state_html"),
    Source("State Department press releases", "https://www.state.gov/press-releases/", "state_html"),
    Source("FCC open meeting", "https://www.fcc.gov/openmeeting", "fcc_html"),
    Source("FCC open commission meetings", "https://www.fcc.gov/news-events/events/open-commission-meetings", "fcc_html"),
    Source("FCC items on circulation", "https://www.fcc.gov/items-on-circulation", "fcc_html"),
    Source("FCC public notices", "https://www.fcc.gov/news-events/public-notices", "fcc_html"),
    Source("FCC daily digest", "https://www.fcc.gov/news-events/daily-digest", "fcc_html"),
    Source("FCC news releases", "https://www.fcc.gov/news-events/news-releases", "fcc_html"),
    Source("FERC news", "https://www.ferc.gov/news-events/news/rss.xml"),
    Source("DOE news", "https://www.energy.gov/rss.xml"),
    Source("USTR press releases", "https://ustr.gov/about/policy-offices/press-office/press-releases.xml"),
    Source("Commerce news", "https://www.commerce.gov/news/rss.xml"),
    Source("BIS news", "https://www.bis.doc.gov/index.php/newsroom/news-releases?format=feed&type=rss"),
    Source("OFAC recent actions", "https://ofac.treasury.gov/recent-actions/rss.xml"),
    Source(
        "U.S. Treasury press releases",
        "https://home.treasury.gov/news/press-releases",
        "treasury_html",
    ),
    Source(
        "U.S. Treasury press releases",
        "https://home.treasury.gov/news/press-releases/sb0584",
        "treasury_html",
    ),
    Source("SEC press releases", "https://www.sec.gov/news/pressreleases.rss"),
    Source("FTC press releases", "https://www.ftc.gov/news-events/news/press-releases/rss.xml"),
    Source("FDA press announcements", "https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/press-announcements/rss.xml"),
    Source("BOEM news", "https://www.boem.gov/webteam/rss/boem-rss.xml"),
    Source("BSEE news page", "https://www.bsee.gov/newsroom/news-items", "link_html"),
    Source("BSEE notice to lessees page", "https://www.bsee.gov/protection/notices-and-announcements-to-lessees", "link_html"),
    Source("CourtListener wind/order search", "https://www.courtlistener.com/api/rest/v4/search/?q=wind%20permit%20appeal%20injunction%20order&type=o&order_by=score%20desc", "courtlistener"),
    Source("CourtListener BOEM/BSEE wind search", "https://www.courtlistener.com/api/rest/v4/search/?q=BOEM%20BSEE%20offshore%20wind%20permit%20lease%20order&type=o&order_by=score%20desc", "courtlistener"),
    Source("CourtListener export controls search", "https://www.courtlistener.com/api/rest/v4/search/?q=export%20controls%20semiconductor%20injunction%20order&type=o&order_by=score%20desc", "courtlistener"),
]


def now_kst() -> dt.datetime:
    return dt.datetime.now(tz=KST)


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def keyword_in_text(text: str, keyword: str) -> bool:
    keyword = keyword.lower()
    if re.fullmatch(r"[a-z0-9]+", keyword):
        return re.search(rf"\b{re.escape(keyword)}\b", text) is not None
    return keyword in text


def fetch_text(url: str, timeout: int = 8) -> tuple[str | None, str | None]:
    return shared_fetch_text(
        url,
        SEC_USER_AGENT,
        timeout=timeout,
        attempts=1,
        accept="application/rss+xml, application/json, text/xml, text/html;q=0.8, */*;q=0.5",
    )


def parse_date(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    value = value.strip()
    if re.fullmatch(r"\d{8}", value):
        return dt.datetime.strptime(value, "%Y%m%d").replace(tzinfo=KST)
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(KST)
    except Exception:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d"):
        try:
            parsed = dt.datetime.strptime(value[:25], fmt)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return parsed.astimezone(KST)
        except Exception:
            continue
    for fmt in ("%a, %b %d %Y", "%a, %B %d %Y", "%b %d %Y", "%B %d %Y", "%b %d, %Y", "%B %d, %Y", "%m/%d/%Y", "%m-%d-%Y"):
        try:
            parsed = dt.datetime.strptime(value, fmt).replace(tzinfo=UTC)
            return parsed.astimezone(KST)
        except Exception:
            continue
    return None


def parse_rss(text: str, source: Source) -> list[dict]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    items: list[dict] = []
    for item in root.findall(".//item"):
        published = parse_date(item.findtext("pubDate") or item.findtext("date"))
        items.append({"source": source.name, "title": clean_text(item.findtext("title")), "link": clean_text(item.findtext("link")) or source.url, "summary": clean_text(item.findtext("description")), "published_kst": published.isoformat() if published else ""})
    if items:
        return items
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    for entry in root.findall(".//atom:entry", ns):
        link = source.url
        link_node = entry.find("atom:link", ns)
        if link_node is not None and link_node.attrib.get("href"):
            link = link_node.attrib["href"]
        published = parse_date(entry.findtext("atom:updated", namespaces=ns) or entry.findtext("atom:published", namespaces=ns))
        items.append({"source": source.name, "title": clean_text(entry.findtext("atom:title", namespaces=ns)), "link": link, "summary": clean_text(entry.findtext("atom:summary", namespaces=ns) or entry.findtext("atom:content", namespaces=ns)), "published_kst": published.isoformat() if published else ""})
    return items


def parse_courtlistener(text: str, source: Source) -> list[dict]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    items = []
    for row in (data.get("results") or [])[:10]:
        absolute_url = row.get("absolute_url") or ""
        published = parse_date(row.get("dateFiled") or row.get("dateArgued") or row.get("dateReargued"))
        items.append({"source": source.name, "title": clean_text(row.get("caseName") or row.get("caseNameFull") or "CourtListener item"), "link": urllib.parse.urljoin("https://www.courtlistener.com", absolute_url) if absolute_url else source.url, "summary": clean_text(row.get("snippet") or row.get("plain_text") or ""), "published_kst": published.isoformat() if published else ""})
    return items


def parse_federal_register_json(text: str, source: Source) -> list[dict]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    items = []
    for row in (data.get("results") or [])[:20]:
        title = clean_text(str(row.get("title") or row.get("citation") or "Federal Register presidential document"))
        link = clean_text(str(row.get("html_url") or row.get("pdf_url") or source.url))
        published = parse_date(str(row.get("publication_date") or row.get("signing_date") or ""))
        doc_type = clean_text(str(row.get("type") or ""))
        pres_type = clean_text(str(row.get("presidential_document_type") or ""))
        doc_number = clean_text(str(row.get("document_number") or ""))
        abstract = clean_text(str(row.get("abstract") or row.get("excerpt") or ""))
        meta = "; ".join(part for part in (doc_type, pres_type, doc_number) if part)
        summary = clean_text(f"{meta}. {abstract}") or "Federal Register presidential document"
        signing_date = clean_text(str(row.get("signing_date") or ""))
        publication_date = clean_text(str(row.get("publication_date") or ""))
        executive_order_number = clean_text(str(row.get("executive_order_number") or ""))
        items.append(
            {
                "source": source.name,
                "title": title,
                "link": link,
                "summary": summary,
                "published_kst": published.isoformat() if published else "",
                "document_number": doc_number,
                "document_type": doc_type,
                "presidential_document_type": pres_type,
                "executive_order_number": executive_order_number,
                "signing_date": signing_date,
                "publication_date": publication_date,
            }
        )
    return items


def is_fcc_acam_extension_notice(item: dict) -> bool:
    if item.get("source") != "Federal Register FCC":
        return False
    number = str(item.get("document_number") or "")
    parsed = urllib.parse.urlparse(str(item.get("link") or ""))
    return bool(
        (not number or number == "2026-24570")
        and parsed.scheme == "https"
        and parsed.hostname in {"federalregister.gov", "www.federalregister.gov"}
        and parsed.path.startswith("/documents/2026/12/03/2026-24570/")
    )


def fcc_acam_extension_profile(item: dict, raw: str) -> dict | None:
    """Bind the A-CAM I extension and each date to its official notice."""
    if not is_fcc_acam_extension_notice(item) or item.get("publication_date") != "2026-12-03":
        return None
    body = clean_text(raw)
    low = body.lower()
    required = (
        "[fr doc no: 2026-24570]",
        "action: final rule.",
        "fcc 26-79",
        "adopted on november 16, 2026, and released on november 18, 2026",
        "91 fr 34201, june 5, 2026",
        "effective january 4, 2027",
        "terminate at the end of 2026",
        "through december 31, 2028",
        "nine companies",
        "$8 million in annual high-cost support",
        "$16 million over the extension period before any recovery",
        "does not impose new deployment obligations",
        "quarterly network performance testing",
        "annual reporting obligations",
        "maintain voice service",
        "support recovery",
        "december 31, 2026",
        "december 31, 2027, to cure such noncompliance",
    )
    if any(marker not in low for marker in required) or not re.search(r"holding-\s*company level", low):
        return None
    return {
        "body_verified": True,
        "source_body": body,
        "policy_event_key": FCC_ACAM_EXTENSION_EVENT_KEY,
        "title_ko": "FCC, 농촌 통신사 A-CAM I 지원 2028년 말까지 연장",
        "status": "최종 규칙",
        "importance": "중",
        "policy_plain_summary": (
            "FCC가 미국 농촌 음성·초고속 인터넷 지원인 A-CAM I의 종료를 "
            "2026년 말에서 2028년 말로 2년 연장했습니다. 지주회사 기준 9개 회사의 "
            "기존 연간 지원액 약 800만달러가 유지됩니다."
        ),
        "policy_timeline": [
            {"date": "2026-06-05", "stage": "기존 제안규칙 연방관보 게재·의견수렴"},
            {"date": "2026-11-16", "stage": "FCC 최종규칙 채택"},
            {"date": "2026-11-18", "stage": "FCC 결정문 공개"},
            {"date": "2026-12-03", "stage": "이번 최종규칙 연방관보 게재"},
            {"date": "2027-01-04", "stage": "규칙 발효 예정"},
            {"date": "2027-12-31", "stage": "기존 2026년 구축 의무 미이행에 대한 시정기한"},
            {"date": "2028-12-31", "stage": "연장된 A-CAM I 지원 종료 예정"},
        ],
        "policy_timeline_note": "미국 현지 날짜 기준. 장기 후속 지원제도는 별도 검토 중입니다.",
        "impacts": ["기존 지원 유지", "시간표"],
        "paths": ["농촌 통신 서비스", "기존 보편서비스 지원", "정책 타임라인"],
        "sectors": ["미국 농촌 통신사"],
        "korea_value_chain": [],
    }


def enrich_fcc_acam_extension_notice(item: dict) -> dict | None:
    if not is_fcc_acam_extension_notice(item):
        return None
    raw = str(item.get("source_body") or "")
    if raw:
        return fcc_acam_extension_profile(item, raw)
    urls = (
        "https://www.federalregister.gov/documents/full_text/text/2026/12/03/2026-24570.txt",
        "https://www.govinfo.gov/content/pkg/FR-2026-12-03/html/2026-24570.htm",
    )
    for url in urls:
        raw, error = fetch_text(url, timeout=12)
        if error or not raw:
            continue
        profile = fcc_acam_extension_profile(item, raw)
        if profile:
            return {**profile, "verified_body_url": url}
    print("policy_fcc_acam_extension_suppressed reason=official_notice_body_unverified")
    return None


def is_fcc_upper_c_band_auction115_procedures_notice(item: dict) -> bool:
    if item.get("source") != "Federal Register FCC":
        return False
    link = str(item.get("link") or "").lower()
    return (
        str(item.get("document_number") or "") == "2026-24013"
        or "/2026/11/25/2026-24013/" in link
    )


def enrich_fcc_upper_c_band_auction115_procedures_notice(item: dict) -> dict | None:
    """Verify the Auction 115 procedure notice before describing its milestones."""
    if not is_fcc_upper_c_band_auction115_procedures_notice(item):
        return None
    if str(item.get("publication_date") or "") != "2026-11-25":
        return None

    body = clean_text(str(item.get("source_body") or ""))
    verified_url = str(item.get("verified_body_url") or "")
    if not body:
        urls = (
            "https://www.govinfo.gov/content/pkg/FR-2026-11-25/html/2026-24013.htm",
            "https://www.federalregister.gov/documents/full_text/text/2026/11/25/2026-24013.txt",
        )
        for url in urls:
            raw, error = fetch_text(url, timeout=12)
            if error or not raw:
                continue
            candidate = clean_text(raw)
            candidate_low = candidate.lower()
            if "[fr doc no: 2026-24013]" in candidate_low and "da 26-1219" in candidate_low:
                body = candidate
                verified_url = url
                break

    low = body.lower()
    required = (
        "[fr doc no: 2026-24013]",
        "au docket no. 26-191; da 26-1219",
        "released on november 13, 2026",
        "3,248 new flexible-use licenses",
        "at least 100 megahertz of spectrum",
        "3.98-4.14 ghz",
        "160 megahertz",
        "eight 20-megahertz blocks",
        "january 6, 2027",
        "12:00 p.m. eastern",
        "filing window opens",
        "time (et)",
        "january 20, 2027, 6:00 p.m. et",
        "march 18, 2027, 6:00 p.m. et",
        "april 27, 2027",
        "december 30, 2030",
        "june 30, 2031",
        "will be a guard band and not available for auction",
        "15-year, renewable license terms",
        "ascending clock auction format",
        "assignment auction phase",
    )
    if any(marker not in low for marker in required):
        return None

    return {
        "body_verified": True,
        "policy_event_key": "us-fcc-upper-c-band-auction115-procedures-2026-11-25",
        "title_ko": "FCC, Auction 115 최종 절차 확정: 160MHz·3,248개 면허",
        "status": "공식 절차 확정",
        "importance": "상",
        "policy_plain_summary": (
            "FCC가 2027년 4월 27일 시작할 Auction 115의 최종 입찰 절차를 확정했습니다. "
            "대상은 미국 본토 3.98~4.14GHz의 160MHz이며, 3,248개 면허를 경매합니다."
        ),
        "policy_timeline": [
            {"date": "2026-11-13", "stage": "FCC Auction 115 절차 공고(DA 26-1219) 공개"},
            {"date": "2026-11-25", "stage": "연방관보 게재"},
            {"date": "2027-01-06", "stage": "FCC Form 175 신청 개시(12:00 ET)"},
            {"date": "2027-01-20", "stage": "FCC Form 175 신청 마감(18:00 ET)"},
            {"date": "2027-03-18", "stage": "선납금 마감(18:00 ET)"},
            {"date": "2027-04-27", "stage": "입찰 시작 예정"},
            {"date": "2030-12-30", "stage": "1차 위성(FSS) 전환기한(PEA 1-41·43-76)"},
            {"date": "2031-06-30", "stage": "최종 위성(FSS) 전환기한(나머지 대상 PEA)"},
        ],
        "policy_timeline_note": "입찰은 예정 일정이며 낙찰·서비스 개시·사업자별 발주는 아직 발생하지 않았습니다.",
        "impacts": ["시간표", "미국 통신사 CAPEX", "장비 발주"],
        "paths": ["주파수 경매", "통신사 CAPEX", "장비 발주", "정책 타임라인"],
        "sectors": ["미국 이동통신", "통신장비", "안테나/RF"],
        "korea_value_chain": [],
        "verified_body_url": verified_url,
        "source_body": body,
    }


def is_fcc_upper_c_band_coordinator_notice(item: dict) -> bool:
    if item.get("source") != "Federal Register FCC":
        return False
    link = str(item.get("link") or "").lower()
    return (
        str(item.get("document_number") or "") == "2026-23905"
        or "/2026/11/24/2026-23905/" in link
    )


def enrich_fcc_upper_c_band_coordinator_notice(item: dict) -> dict | None:
    """Require the official notice body before describing the RSM comment process."""
    if not is_fcc_upper_c_band_coordinator_notice(item):
        return None

    body = clean_text(str(item.get("source_body") or ""))
    if not body:
        url = "https://www.federalregister.gov/documents/full_text/text/2026/11/24/2026-23905.txt"
        raw, error = fetch_text(url, timeout=12)
        if error or not raw:
            return None
        body = clean_text(raw)

    low = body.lower()
    required = (
        "[fr doc. 2026-23905",
        "gn docket no. 25-59",
        "da 26-1248",
        "november 18, 2026",
        "july 24, 2026",
        "160 megahertz",
        "4.0-4.16 ghz",
        "november 17, 2026",
        "rsm us llp (rsm)",
        "december 3, 2026",
        "december 14, 2026",
        "final order determining whether the selection criteria have been satisfied",
        "selection committee will restart",
    )
    if any(marker not in low for marker in required):
        return None

    return {
        "body_verified": True,
        "source_body": body,
        "policy_event_key": FCC_UPPER_C_BAND_COORDINATOR_EVENT_KEY,
        "title_ko": "FCC, Upper C-band 160MHz 이전조정자 RSM 적격성 의견수렴",
        "policy_plain_summary": (
            "FCC는 위성사업자 3곳이 선정한 RSM의 이전조정자 자격을 심사 중입니다. "
            "기존 위성서비스를 4.0~4.16GHz에서 옮겨 미국 본토 160MHz를 유연사용 대역으로 전환하는 절차입니다."
        ),
        "importance": "중",
        "status": "공식 의견수렴",
        "impacts": ["시간표"],
        "paths": ["정책 타임라인", "위성서비스 이전", "주파수 유연사용"],
        "sectors": ["미국 무선통신/주파수"],
        "policy_timeline": [
            {"date": "2026-07-24", "stage": "FCC Upper C-band R&O 채택: 160MHz 유연사용 전환 규칙"},
            {"date": "2026-11-17", "stage": "적격 위성사업자 3곳이 RSM US LLP를 이전조정자로 선정"},
            {"date": "2026-11-18", "stage": "FCC 공지 DA 26-1248 공개"},
            {"date": "2026-11-24", "stage": "Federal Register 게재: RSM 적격성 의견수렴 공지"},
            {"date": "2026-12-03", "stage": "의견 제출 마감"},
            {"date": "2026-12-14", "stage": "답변의견 제출 마감"},
        ],
        "policy_timeline_note": "의견수렴 후 FCC 최종명령 예정; 명령일 미공개. RSM 부적격 판정 시 조정자 재선정 절차가 다시 시작됩니다.",
        "investment_view": (
            "이번 문서는 조정자 적격성 심사로, 160MHz 전환 일정과 신규 무선서비스 개시 시점에 영향을 줄 수 있습니다."
        ),
        "korea_market_impact": (
            "미국 주파수 전환 절차이며, 이 공지에서 한국 상장사의 직접 수주·매출 연결은 확인되지 않았습니다."
        ),
        "priced_in": "절차 단계라 최종 조정자 승인과 실제 주파수 전환 전입니다.",
        "counter": "FCC의 RSM 승인, 신규 경매, 주파수 사용 개시가 이번 공지로 확정된 것은 아닙니다.",
        "failure_signal": "FCC가 RSM을 승인하지 않거나 재선정·이전 일정이 지연되면 160MHz 활용 시점도 늦어질 수 있습니다.",
    }


def is_fcc_sim_fraud_compliance_notice(item: dict) -> bool:
    if item.get("source") != "Federal Register FCC":
        return False
    if item.get("document_number") in {"2026-23522", "2026-23400"}:
        return True
    return (
        item.get("document_type") == "Rule"
        and str(item.get("title") or "").lower() == "protecting consumers from sim-swap and port-out fraud"
        and "compliance date" in str(item.get("summary") or "").lower()
    )


def fcc_sim_fraud_compliance_profile(item: dict, raw: str) -> dict | None:
    body = clean_text(raw)
    number = re.escape(str(item["document_number"]))
    if not re.search(rf"\[FR Doc No:\s*{number}\]", body):
        return None
    if "WC Docket No. 21-341; FCC 23-95" not in body or not re.search(
        r"\bACTION: Final rule; announcement of (?:effective and )?compliance dates?\.", body, re.I
    ):
        return None
    dates = re.search(
        r"\bDATES:\s*Effective date:\s*(.*?)\s+Compliance date:\s*(.*?)\s+ADDRESSES:", body, re.I
    )
    if not dates:
        return None
    effective_text, compliance_text = dates.groups()
    section = re.search(r"\bamendments to 47 CFR (52\.37|64\.2010\(h\))(?=[,\s])", compliance_text, re.I)
    if not section or section[1] not in effective_text:
        return None

    def day_after(text: str, label: str) -> dt.date | None:
        match = re.search(rf"{label}\s+([A-Za-z]+ \d{{1,2}}, \d{{4}})\.", text, re.I)
        parsed = parse_date(match[1]) if match else None
        return parsed.date() if parsed else None

    effective = day_after(effective_text, r"\bis effective on")
    compliance = day_after(compliance_text, r"\bis required as of")
    approved = day_after(body, r"\bOMB Approval Date:")
    published = dt.date.fromisoformat(item["publication_date"])
    if not effective or not compliance or not approved or not approved <= published <= effective <= compliance:
        return None

    scope = "번호이동" if section[1] == "52.37" else "SIM 교체"
    # These are the milestones of the cited parent order, not dates of this notice.
    timeline = [
        {"date": "2023-11-15", "stage": "FCC 23-95 원규칙 채택"},
        {"date": "2023-11-16", "stage": "FCC 결정문 공개"},
        {"date": "2023-12-08", "stage": "원규칙 연방관보 게재"},
        {"date": "2024-01-08", "stage": "원규칙 일부 발효(정보수집 관련 조항 제외)"},
        {"date": "2024-07-05", "stage": "FCC 준수 유예 결정"},
        {"date": approved.isoformat(), "stage": "미 예산관리국(OMB) 정보수집 승인"},
    ]
    filing = re.search(
        rf"\[FR Doc\. {number} Filed (\d{{1,2}}-\d{{1,2}}-\d{{2}}; \d{{1,2}}:\d{{2}} [ap]m)\]",
        body,
        re.I,
    )
    if filing:
        try:
            filed_et = dt.datetime.strptime(filing[1], "%m-%d-%y; %I:%M %p").replace(
                tzinfo=ZoneInfo("America/New_York")
            )
        except ValueError:
            return None
        timeline.append({
            "date": filed_et.date().isoformat(),
            "stage": "관보 사전공개",
            "detail": f"{filed_et.astimezone(KST):%m/%d %H:%M} KST",
        })
    timeline.append({
        "date": published.isoformat(),
        "stage": "이번 공지 관보 게재·발효" if published == effective else "이번 공지 관보 게재",
    })
    if published != effective:
        timeline.append({"date": effective.isoformat(), "stage": "규정 발효"})
    timeline.append({"date": compliance.isoformat(), "stage": "이동통신사 준수 의무 시작"})
    return {
        "fcc_sim_fraud_section": section[1],
        "body_verified": True,
        "title_ko": f"미 FCC, {scope} 사기 방지 규칙 준수일 공지",
        "policy_plain_summary": f"미 이동통신사에 {scope} 사전 통지와 무료 계정 잠금 제공을 의무화합니다.",
        "policy_timeline": timeline,
        "importance": "중",
        "impacts": ["시간표"],
        "sectors": ["미국 이동통신"],
        "paths": ["규제 준수", "정책 타임라인"],
    }


def enrich_fcc_sim_fraud_compliance_notice(item: dict) -> dict | None:
    number = str(item.get("document_number") or "")
    publication = str(item.get("publication_date") or "")
    if not re.fullmatch(r"\d{4}-\d{5}", number):
        return None
    try:
        date_path = dt.date.fromisoformat(publication).strftime("%Y/%m/%d")
    except ValueError:
        return None
    urls = (
        f"https://www.govinfo.gov/content/pkg/FR-{publication}/html/{number}.htm",
        f"https://www.federalregister.gov/documents/full_text/text/{date_path}/{number}.txt",
    )
    for url in urls:
        raw, error = fetch_text(url)
        if not error and raw:
            profile = fcc_sim_fraud_compliance_profile(item, raw)
            if profile:
                print(f"fcc_sim_fraud_notice=verified document={number} section={profile['fcc_sim_fraud_section']}")
                return {**profile, "source_body": clean_text(raw), "verified_body_url": url}
    print(f"fcc_sim_fraud_notice=unverified document={number} no_generic_alert")
    return None


def enrich_korea_trade_remedy_items(items: list[dict]) -> list[dict]:
    """Fetch the official Federal Register body for Korean AD/CVD review notices."""
    enriched: list[dict] = []
    for item in items:
        title = str(item.get("title") or "")
        low = title.lower()
        if (
            ("republic of korea" not in low and "from korea" not in low)
            or not any(term in low for term in ("antidumping", "countervailing"))
        ):
            enriched.append(item)
            continue
        detail_html, error = fetch_text(str(item.get("link") or ""), timeout=12)
        if error or not detail_html:
            enriched.append(item)
            continue
        detail = extract_article_detail(detail_html, title)
        if not detail.get("body_verified"):
            enriched.append(item)
            continue
        updated = dict(item)
        updated.update(
            {
                "source_title": detail.get("title") or title,
                "source_abstract": detail.get("abstract") or item.get("summary") or "",
                "source_body": detail.get("body") or "",
                "body_verified": True,
            }
        )
        enriched.append(updated)
    return enriched


def apply_korea_trade_remedy_profile(item: dict, text: str) -> None:
    source = str(item.get("source") or "").lower()
    if source != "federal register korea trade remedies":
        return
    low = text.lower()
    if (
        ("republic of korea" not in low and "from korea" not in low)
        or not any(term in low for term in ("antidumping", "countervailing"))
        or not any(term in low for term in ("final results", "preliminary results", "administrative review", "sunset review", "circumvention"))
    ):
        return

    item["importance"] = "상"
    item["impacts"] = ["매출·마진·현금흐름", "수급", "시간표"]
    item["paths"] = ["무역구제", "현금예치율", "수출가격", "정책 타임라인"]
    if any(term in low for term in ("steel", "pipe", "tube", "철강", "강관")):
        item["sectors"] = ["철강/강관", "관세/수출주"]
        item["korea_value_chain"] = ["철강/강관", "미국향 수출주"]
    else:
        item["sectors"] = ["관세/수출주", "미국향 수출기업"]
        item["korea_value_chain"] = ["미국향 수출주", "무역구제 대상 품목"]

    doc_number = str(item.get("document_number") or "")
    is_hwr_2023_2024 = (
        doc_number == "2026-19272"
        or (
            "a-580-880" in low
            and "2023-2024" in low
            and "heavy walled rectangular welded" in low
            and "final results" in low
        )
    )
    if is_hwr_2023_2024:
        item["title_ko"] = "미 상무부, 한국 후육 사각강관 반덤핑 최종마진 3개사 0.00% 확정"
        item["policy_plain_summary"] = (
            "미 상무부 최종결정에서 동아스틸·하이스틸·국제강재의 가중평균 덤핑마진이 모두 0.00%로 확정됐습니다. "
            "예비결과에서 국제강재는 35.11%였으나 최종 0.00%로 변경됐고, 2026년 9월 21일부터 세 회사의 현금예치율도 0.00%가 적용됩니다."
        )
        item["investment_view"] = (
            "핵심은 국제강재의 35.11%→0.00% 급변과 세 회사의 현금예치 부담 제거입니다. "
            "대미 수출 운전자금·가격경쟁력에는 직접적인 개선 요인이지만 판매량·평균판매단가가 따라오는지 확인해야 합니다."
        )
        item["korea_market_impact"] = (
            "직접 당사자는 동아스틸·하이스틸·국제강재입니다. 기타 생산자·수출자의 all-others 현금예치율 3.24%는 유지되므로 한국 철강 전체의 일괄 관세 철폐로 해석하면 안 됩니다."
        )
        item["priced_in"] = "낮음~중간. 최종 관보 확정은 실적 추정의 현금예치·수출가격 가정을 바꿀 수 있지만 실제 수출물량 증가 확인이 남았습니다."
        item["counter"] = (
            "이번 결정은 A-580-880 반덤핑 행정재심 결과입니다. 미국의 별도 Section 232 철강 조치와 다른 제도이고, "
            "향후 행정재심에서 덤핑마진이 다시 바뀔 수 있습니다."
        )
        item["failure_signal"] = (
            "다음 행정재심에서 마진이 재상승하거나 미국향 출하량·평균판매단가가 늘지 않으면 0.00% 판정의 실적 효과가 제한됩니다."
        )
    else:
        stage = "최종결정" if "final results" in low else "예비결정"
        item["title_ko"] = f"미 상무부, 한국산 제품 반덤핑·상계관세 {stage} 공표"
        item["policy_plain_summary"] = (
            f"미 상무부가 한국산 제품의 반덤핑·상계관세 {stage}을 연방관보에 공표했습니다. "
            "회사별 마진·현금예치율·정산지시가 실제 미국향 수출 채산성을 바꿀 수 있는 공식 무역구제 이벤트입니다."
        )
        item["investment_view"] = "회사별 세율의 전기 대비 변화와 현금예치율, 적용일, CBP 정산지시를 우선 확인해야 합니다."
        item["korea_market_impact"] = "한국장에서는 원문에 직접 이름이 나온 생산자·수출자와 해당 품목의 미국향 매출 노출이 확인되는 기업만 연결합니다."
        item["counter"] = "반덤핑·상계관세는 Section 232·Section 301 등 별도 무역조치와 구분해야 하며, 다른 관세가 자동으로 사라지는 것은 아닙니다."
        item["failure_signal"] = "후속 행정재심에서 세율이 재상승하거나 미국향 물량·가격이 개선되지 않으면 실적 효과가 약해집니다."


def parse_whitehouse_html(text: str, source: Source) -> list[dict]:
    link_pattern = re.compile(r"<a\b[^>]*href=[\"'](?P<href>[^\"']+)[\"'][^>]*>(?P<label>.*?)</a>", re.I | re.S)
    policy_terms = {
        kw.lower()
        for group in list(STAGE_KEYWORDS.values()) + list(SECTOR_KEYWORDS.values())
        for kw in group
    } | {
        "ai", "artificial intelligence", "customs", "critical", "infrastructure", "grid", "energy",
        "supply chain", "federal lands", "commercial fishing", "financial system", "regulatory",
        "national emergency", "defense production act", "national security", "sanctions", "tariff",
    }
    if "executive orders" in source.name:
        doc_type = "Executive Order"
    elif "memoranda" in source.name:
        doc_type = "Presidential Memorandum"
    elif "proclamations" in source.name:
        doc_type = "Proclamation"
    elif "fact sheets" in source.name:
        doc_type = "Fact Sheet"
    elif "remarks" in source.name or "videos" in source.name:
        doc_type = "Trump Remarks"
    elif "briefings" in source.name:
        doc_type = "White House Statement"
    else:
        doc_type = "Presidential Action"
    if "fact sheets" in source.name:
        required_path = "/fact-sheets/"
    elif "remarks" in source.name or "videos" in source.name:
        required_path = ("/remarks/", "/videos/")
    elif "briefings" in source.name:
        required_path = "/briefings-statements/"
    else:
        required_path = "/presidential-actions/"
    deduped: dict[str, dict] = {}
    for match in link_pattern.finditer(text):
        title = clean_text(match.group("label"))
        title_lower = title.lower()
        if (
            len(title) < 8
            or title_lower in PRESIDENTIAL_ACTION_EXACT_EXCLUDE
            or any(term in title_lower for term in PRESIDENTIAL_ACTION_STATIC_EXCLUDE)
        ):
            continue
        link = urllib.parse.urljoin(source.url, html.unescape(match.group("href")))
        link_lower = link.lower()
        required_paths = required_path if isinstance(required_path, tuple) else (required_path,)
        if not any(path in link_lower for path in required_paths) or link.rstrip("/") == source.url.rstrip("/"):
            continue
        tail = clean_text(text[match.end(): match.end() + 700])
        date_match = re.search(
            r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December|"
            r"Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},\s+20\d{2}\b",
            tail,
            re.I,
        )
        published = parse_date(date_match.group(0)) if date_match else None
        if not published:
            continue
        published = published.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0)
        haystack = f"{title_lower} {link_lower}"
        if doc_type == "Proclamation" and not any(term in haystack for term in policy_terms):
            continue
        summary = f"White House {doc_type} listing: {title}"
        deduped[link] = {
            "source": source.name,
            "title": title,
            "link": link,
            "summary": summary,
            "published_kst": published.isoformat(),
            "document_type": doc_type,
            "presidential_document_type": doc_type,
            "body_verified": False,
        }
    return list(deduped.values())[:20]


def parse_state_html(text: str, source: Source) -> list[dict]:
    link_pattern = re.compile(r"<a\b[^>]*href=[\"'](?P<href>[^\"']+)[\"'][^>]*>(?P<label>.*?)</a>", re.I | re.S)
    date_pattern = re.compile(
        r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December|"
        r"Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},\s+20\d{2}\b",
        re.I,
    )
    deduped: dict[str, dict] = {}
    for match in link_pattern.finditer(text):
        title = clean_text(match.group("label"))
        title_lower = title.lower()
        if len(title) < 12:
            continue
        link = urllib.parse.urljoin(source.url, html.unescape(match.group("href")))
        link_lower = link.lower()
        if "state.gov" not in link_lower:
            continue
        if not any(path in link_lower for path in ("/releases/", "/press-releases/")):
            continue
        tail = clean_text(text[match.end(): match.end() + 900])
        haystack = f"{title_lower} {link_lower} {tail.lower()}"
        if not any(keyword_in_text(haystack, term) for term in STAGE_KEYWORDS["state_smr_moc_policy"]):
            continue
        date_match = date_pattern.search(f"{title} {tail}")
        published = parse_date(date_match.group(0)) if date_match else None
        if not published:
            month_match = re.search(r"/(20\d{2})/(\d{2})/", link_lower)
            if month_match:
                year, month = month_match.groups()
                current = now_kst()
                if int(year) == current.year and int(month) == current.month:
                    published = current
                else:
                    published = dt.datetime(int(year), int(month), 1, tzinfo=KST)
        summary = clean_text(f"{source.name} official page link: {title}. {tail[:260]}")
        deduped[link] = {
            "source": source.name,
            "title": title,
            "link": link,
            "summary": summary,
            "published_kst": published.isoformat() if published else "",
        }
    return list(deduped.values())[:20]


def parse_treasury_html(text: str, source: Source) -> list[dict]:
    if re.search(r"/news/press-releases/[a-z]{2}\d+$", source.url, re.I):
        body = clean_text(text)
        title = "Treasury Announces Marketable Borrowing Estimates"
        required = (
            "treasury announces marketable borrowing estimates",
            "net marketable",
            "739",
            "950",
        )
        if not all(term in body.lower() for term in required):
            print(
                "treasury_direct_rejected "
                f"body_length={len(body)} matched={[term for term in required if term in body.lower()]!r}"
            )
            return []
        print(f"treasury_direct_verified body_length={len(body)}")
        datetime_matches = re.findall(r'<time\b[^>]*datetime=["\']([^"\']+)', text, re.I)
        published = parse_date(datetime_matches[-1]) if datetime_matches else None
        return [{
            "source": source.name,
            "title": title,
            "source_title": title,
            "link": source.url,
            "summary": clean_text(body[:24000]),
            "source_abstract": body[:600],
            "source_body": body[:24000],
            "published_kst": published.isoformat() if published else "",
            "body_verified": True,
        }]
    link_pattern = re.compile(
        r"<a\b[^>]*href=[\"'](?P<href>[^\"']+)[\"'][^>]*>(?P<label>.*?)</a>",
        re.I | re.S,
    )
    date_pattern = re.compile(
        r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)"
        r"\s+\d{1,2},\s+20\d{2}\b",
        re.I,
    )
    deduped: dict[str, dict] = {}
    for match in link_pattern.finditer(text):
        title = clean_text(match.group("label"))
        link = urllib.parse.urljoin(source.url, html.unescape(match.group("href")))
        if (
            len(title) < 12
            or "home.treasury.gov/news/press-releases/" not in link.lower()
            or link.rstrip("/") == source.url.rstrip("/")
        ):
            continue
        before = text[max(0, match.start() - 600):match.start()]
        datetime_matches = re.findall(r'<time\b[^>]*datetime=["\']([^"\']+)', before, re.I)
        tail = clean_text(text[match.end(): match.end() + 900])
        date_match = date_pattern.search(f"{title} {tail}")
        published = parse_date(datetime_matches[-1]) if datetime_matches else (
            parse_date(date_match.group(0)) if date_match else None
        )
        deduped[link] = {
            "source": source.name,
            "title": title,
            "link": link,
            "summary": f"U.S. Treasury official press release: {title}",
            "published_kst": published.isoformat() if published else "",
            "body_verified": False,
        }
    return list(deduped.values())[:30]


def enrich_treasury_items(items: list[dict]) -> list[dict]:
    enriched: list[dict] = []
    for raw in items:
        item = dict(raw)
        title = str(item.get("title") or "")
        if "marketable borrowing estimates" not in title.lower():
            enriched.append(item)
            continue
        detail_html, detail_error = fetch_text(str(item.get("link") or ""), timeout=16)
        if detail_error or not detail_html:
            item["detail_error"] = detail_error or "empty detail response"
            enriched.append(item)
            continue
        detail = extract_article_detail(detail_html, title)
        if not detail.get("body_verified"):
            item["detail_error"] = "Treasury title/body verification failed"
            enriched.append(item)
            continue
        item.update(
            {
                "source_title": detail.get("title") or title,
                "source_abstract": detail.get("abstract") or "",
                "source_body": detail.get("body") or "",
                "summary": clean_text(
                    f"{detail.get('abstract') or ''} {str(detail.get('body') or '')[:24000]}"
                ),
                "published_kst": item.get("published_kst") or detail.get("published_kst"),
                "body_verified": True,
            }
        )
        enriched.append(item)
    return enriched


def enrich_doe_items(items: list[dict]) -> list[dict]:
    """Read DOE article bodies so project funding, miles and counterparties are not lost."""
    enriched: list[dict] = []
    for raw in items:
        item = dict(raw)
        link = str(item.get("link") or "")
        if "energy.gov/" not in link.lower():
            enriched.append(item)
            continue
        title = str(item.get("title") or "")
        low = f"{title} {item.get('summary') or ''}".lower()
        if not any(term in low for term in (
            "defense production act", "dpa", "transmission", "transformer",
            "grid", "power", "energy security",
        )):
            enriched.append(item)
            continue
        detail_html, detail_error = fetch_text(link, timeout=16)
        if detail_error or not detail_html:
            item["detail_error"] = detail_error or "empty DOE detail response"
            enriched.append(item)
            continue
        detail = extract_article_detail(detail_html, title)
        if not detail.get("body_verified"):
            item["detail_error"] = "DOE title/body verification failed"
            enriched.append(item)
            continue
        item.update(
            {
                "source_title": detail.get("title") or title,
                "source_abstract": detail.get("abstract") or "",
                "source_body": detail.get("body") or "",
                "summary": clean_text(
                    f"{detail.get('abstract') or ''} {str(detail.get('body') or '')[:24000]}"
                ),
                "published_kst": item.get("published_kst") or detail.get("published_kst"),
                "body_verified": True,
            }
        )
        enriched.append(item)
    return enriched


def apply_doe_grid_dpa_profile(item: dict, haystack: str) -> None:
    event_key = doe_grid_dpa_event_key(item, haystack)
    if not event_key:
        return

    if event_key == "us-grid-dpa-beluga-healy-funding-2026-10-05":
        body = clean_text(str(item.get("source_body") or item.get("summary") or ""))
        verified_detail = bool(item.get("body_verified")) and all(
            token in body.lower()
            for token in ("150 million", "268 million", "418 million", "223")
        )
        item.update(
            {
                "importance": "상",
                "status": "확정",
                "title_ko": "미 에너지부, Alaska Beluga-Healy 송전망에 DPA 최대 1.5억달러 지원 추진",
                "policy_plain_summary": (
                    "2026년 10월 5일 신규 변화는 4월의 포괄적 DPA 제303조 지정 재탕이 아니라 "
                    "Alaska Energy Authority의 Beluga-Healy Transmission Project에 DPA 자금을 실제 배치하려는 프로젝트 단계입니다. "
                    + (
                        "공식 원문은 DPA 최대 1.5억달러와 비연방 2.68억달러를 합쳐 예비 총사업비 4.18억달러, "
                        "Beluga-Healy 약 223마일 신규 송전선을 명시합니다."
                        if verified_detail
                        else "세부 금액·거리 숫자는 DOE 원문 본문 직접 검증이 완료될 때만 확정 숫자로 표시합니다."
                    )
                ),
                "impacts": ["돈 버는 능력", "수급", "시간표"],
                "paths": ["전력망 투자", "프로젝트 파이낸싱", "조달", "정책 타임라인"],
                "sectors": ["전력망/전력기기", "송전선/변전설비", "미국 전력 인프라"],
                "investment_view": (
                    "정책 기대 단계에서 특정 송전 프로젝트의 자금 배치 의향 단계로 한 단계 올라왔습니다. "
                    "다만 DOE 표현은 intent to deploy이고 총 4.18억달러도 preliminary planning estimate이므로 "
                    "장비 공급계약·구매약정·벤더 선정이 이미 확정됐다고 해석하면 안 됩니다."
                ),
                "korea_market_impact": (
                    "효성중공업·HD현대일렉트릭·LS ELECTRIC은 미국 전력기기 현지 생산·판매 노출 때문에 전략적 후보가 될 수 있지만, "
                    "이 Beluga-Healy 프로젝트의 직접 공급사로 공식 확인된 것은 아닙니다. "
                    "실제 직접 수혜 승격은 발주 품목·계약 상대방·금액·납기 확인 뒤에만 합니다."
                ),
                "counter": (
                    "최종 자금 배정·조달·인허가·착공이 지연되거나 미국산 조달 요건이 특정 공급사로 좁혀지면 "
                    "한국 기업의 실적 연결은 늦어질 수 있습니다."
                ),
                "failure_signal": (
                    "DOE/Alaska Energy Authority의 최종 자금협약·RFP·계약수주가 나오지 않거나 "
                    "223마일 송전선의 인허가·착공 일정이 밀리면 수주 가시성 상향을 취소합니다."
                ),
                "policy_timeline": [
                    {"date": "2025-01-20", "stage": "기반", "detail": "Executive Order 14156 국가 에너지 비상사태 선언"},
                    {"date": "2026-03-13", "stage": "권한 위임", "detail": "Executive Order 14391 DPA 권한 위임 조정"},
                    {"date": "2026-04-20", "stage": "법적 근거", "detail": "DPA 제303조 전력망·전력기기·공급망 대통령 결정"},
                    {"date": "2026-10-05", "stage": "이번 집행", "detail": "DOE, Beluga-Healy 송전사업 DPA 자금 투입 의향 발표"},
                ],
            }
        )
    elif event_key == "us-grid-dpa-section303-base-2026-04-20":
        item.update(
            {
                "importance": "상",
                "status": "확정",
                "title_ko": "미국, DPA 제303조로 전력망 핵심 장비·공급망을 국가방위 산업자원으로 지정",
                "policy_plain_summary": (
                    "2026년 4월 20일 대통령 결정은 변압기·송전선/도체·변전소·고압차단기·전력제어전자·보호계전·"
                    "커패시터뱅크·전기강판과 관련 원재료·제조장비를 DPA 제303조 지원 대상으로 규정한 기반 정책입니다. "
                    "후속 개별 프로젝트 자금지원과는 별도 사건으로 관리합니다."
                ),
                "impacts": ["시간표", "돈 버는 능력", "수급"],
                "paths": ["정책 타임라인", "국내 생산능력", "구매·구매약정·금융지원"],
                "sectors": ["전력망/전력기기", "송전/변전", "전기강판/전력기기 소재"],
                "investment_view": (
                    "이 문서는 향후 구매·구매약정·금융수단을 허용하는 법적 기반입니다. "
                    "문서 자체를 10월 5일 신규 프로젝트 집행이나 특정 기업 수주로 다시 알리지 않습니다."
                ),
                "counter": "실제 기업 실적은 개별 자금지원·RFP·계약·증설·가동률이 뒤따라야 확인됩니다.",
                "failure_signal": "후속 구매·금융지원·조달이 장기간 나오지 않으면 정책의 실적 전환 속도가 낮아집니다.",
            }
        )




ROBOTICS_232_EVENT_KEY = "us-section232-robotics-machinery-proclamation-2026-10-28"
ROBOTICS_232_PROCLAMATION_URL = (
    "https://www.whitehouse.gov/presidential-actions/2026/10/"
    "adjusting-imports-of-robotics-industrial-machinery-and-their-parts-and-components-into-the-united-states/"
)


def is_robotics_section232_presidential_action(item: dict) -> bool:
    """Verified Oct 28 Section 232 robotics action, not any robotics-related article."""
    if not item.get("body_verified"):
        return False
    link = str(item.get("link") or "").lower()
    source = str(item.get("source") or "").lower()
    if not link.startswith("https://www.whitehouse.gov/") or not source.startswith("white house"):
        return False
    if (
        "adjusting-imports-of-robotics-industrial-machinery-and-their-parts-and-components" not in link
        and "fact-sheet-president-donald-j-trump-adjusts-imports-of-robotics-industrial-machinery" not in link
    ):
        return False
    title = str(item.get("source_title") or item.get("title") or "").lower()
    if "robotics" not in title or "industrial machinery" not in title:
        return False
    body = clean_text(str(item.get("source_body") or "")).lower()
    return (
        "section 232" in body
        and "robotics" in body
        and "industrial machinery" in body
        and ("180 days" in body or "180-day" in body)
    )


def apply_robotics_section232_profile(item: dict) -> None:
    """Facts and dates belong to this signed proclamation, not to a generic tariff template."""
    item.update({
        "policy_event_key": ROBOTICS_232_EVENT_KEY,
        "importance": "상",
        "status": "확정",
        "title_ko": "트럼프, Section 232 로봇·산업기계 국가안보 조사 수용·180일 국가별 협상 지시",
        "signing_date": "2026-10-28",
        "matched": {
            "presidential_action": ["proclamation"],
            "sanctions_tariffs_export": ["section 232"],
        },
        "impacts": ["시간표", "매출·마진·현금흐름", "할인율"],
        "paths": ["Section 232", "국가별 협상", "미국 현지화", "후속 관세·쿼터 검토"],
        "sectors": ["로봇/산업기계", "산업자동화/공작기계", "감속기/액추에이터"],
        "korea_value_chain": ["로봇 완제품", "감속기/모터", "액추에이터", "산업기계 수출"],
        "policy_plain_summary": (
            "2026년 10월 28일 트럼프 대통령은 Section 232 국가안보 조사 결과에 동의하고 "
            "상무부·USTR에 로봇·산업기계·부품의 국가별 협상을 지시했습니다. "
            "180일 이내 진행 상황 보고가 필요하지만 이번 포고문에 신규 관세율·쿼터·수수료를 즉시 확정하지는 않았습니다."
        ),
        "investment_view": (
            "관세·쿼터·수수료 및 미국 내 로봇 제조투자 인센티브는 후속 선택지입니다. "
            "현재 기업별 정부 보조금·수주·관세율이 확정된 것은 아닙니다."
        ),
        "korea_market_impact": (
            "국내 로봇·감속기·모터·산업기계 업체는 미국향 매출, 원산지와 현지생산 능력에 따라 "
            "차등 노출됩니다. 한국산의 관세 면제나 개별 기업 신규 수주는 아직 확정되지 않았습니다."
        ),
        "priced_in": "즉시 관세는 없지만 국가별 협상 결과에 따른 수입원가·현지 생산 유인 변화는 남아 있습니다.",
        "counter": (
            "중국산을 이번 포고문으로 즉시 금지한 것은 아닙니다. 협상 타결·국가별 면제·"
            "추가 수입조치가 기업별 매출과 원가의 방향을 바꿀 수 있습니다."
        ),
        "failure_signal": (
            "2027년 4월 26일 이내 협상 보고서·후속 대통령 조치에서 품목·원산지·"
            "관세율·쿼터·시행일이 확정되지 않으면 직접 실적 영향은 미확정으로 유지합니다."
        ),
        "policy_timeline": [
            {"date": "2025-09-02", "stage": "조사 착수", "detail": "미 상무부, Section 232 로봇·산업기계 수입 국가안보 조사 개시"},
            {"date": "2025-09-26", "stage": "공식 공고", "detail": "미 연방관보 조사 및 의견제출 안내"},
            {"date": "2025-10-17", "stage": "의견 기한", "detail": "상무부 국가안보 조사 의견제출 마감"},
            {"date": "2026-10-28", "stage": "이번 신규 사건", "detail": "대통령 조사 결과 수용 및 국가별 협상 지시·신규 관세 즉시 부과 없음"},
            {"date": "2027-04-26", "stage": "향후 기한", "detail": "180일 이내 협상 진행 상황 보고 예정·관세 자동 발효일 아님"},
        ],
    })
    # An unrelated prior article can leak into the og:description teaser.
    # Keep only the title-aligned, verified official proclamation body.
    if item.get("body_verified") and item.get("source_body"):
        item["source_abstract"] = ""
        item["summary"] = clean_text(str(item["source_body"]))[:24000]


def is_energy_dominance_month_proclamation(item: dict) -> bool:
    return (
        "national-energy-dominance-month-2026" in str(item.get("link") or "").lower()
        and "national energy dominance month" in str(item.get("title") or "").lower()
        and str(item.get("source") or "").lower().startswith("white house")
        and bool(item.get("body_verified"))
    )


def apply_energy_dominance_month_profile(item: dict) -> None:
    text = str(item.get("source_body") or "").lower()
    if "proclaim october 2026 as national energy dominance month" not in text:
        item["importance"] = "하"
        return
    item["importance"] = "상"
    item["title_ko"] = "트럼프, 2026년 10월 국가 에너지 지배력의 달 포고"
    item["document_type"] = "Proclamation"
    item["policy_plain_summary"] = (
        "2026년 10월 7일 대통령 포고문으로 10월을 국가 에너지 지배력의 달로 지정했습니다. "
        "2025년에도 같은 달을 선포한 적이 있으며 이번 문서에는 새로운 세출 승인이나 계약이 없습니다."
    )
    item["policy_timeline"] = [
        {"date": "2025-02-14", "stage": "기반", "detail": "Executive Order 14213 국가 에너지 지배력 위원회 설립"},
        {"date": "2025-10-17", "stage": "과거", "detail": "동일 명칭의 2025년 에너지 지배력의 달 포고"},
        {"date": "2026-02-12", "stage": "기존 집행", "detail": "EPA 차량 온실가스 Endangerment Finding 철회 최종규칙"},
        {"date": "2026-03-04", "stage": "기존 집행", "detail": "Ratepayer Protection Pledge 포고문"},
        {"date": "2026-06-04", "stage": "기존 집행", "detail": "DOE 석탄발전·수출 기반시설 DPA 최대 5억달러 지원 발표"},
        {"date": "2026-08-31", "stage": "기존 발표", "detail": "베네수엘라 원유 관련 NABEP 지분·구매권 백악관 발표"},
        {"date": "2026-10-07", "stage": "이번 신규 사건", "detail": "국가 에너지 지배력의 달 포고문 서명"},
    ]
    item["investment_view"] = (
        "석유·가스·석탄·원전·송변전 정책 방향을 재확인한 선언입니다. "
        "후속 예산 배정·송전 인허가·RFP·실제 계약과 매출 발생은 각각 별도 확인이 필요합니다."
    )
    item["korea_market_impact"] = (
        "효성중공업·HD현대일렉트릭·LS ELECTRIC 등은 전력망 장비 공급망 후보이나 "
        "이번 포고문 자체로 공급계약이 확정된 것은 아닙니다."
    )
    item["counter"] = "시추 6,000건 이상, 석탄 지원 10억달러 이상, 석탄발전소 100곳 이상, 베네수엘라 매장량 650억배럴 이상은 포고문의 기존 성과 주장입니다."
    item["failure_signal"] = "6~12개월 내 신규 집행·인허가·공급계약·전력망 연결이 확인되지 않으면 반복 선언에 머물 수 있습니다."


def apply_treasury_borrowing_profile(item: dict, haystack: str) -> None:
    if not (
        str(item.get("source") or "") == "U.S. Treasury press releases"
        and item.get("body_verified")
        and "marketable borrowing estimates" in haystack
    ):
        return
    body = clean_text(str(item.get("source_body") or item.get("summary") or ""))
    quarter_matches = re.findall(
        r"During the ([A-Za-z]+)[–—-]([A-Za-z]+) (20\d{2}) quarter, Treasury expects to borrow "
        r"\$([\d,.]+) billion.*?cash balance of \$([\d,.]+) billion",
        body,
        re.I,
    )
    change_match = re.search(
        r"borrowing estimate is \$([\d,.]+) billion (higher|lower) than announced",
        body,
        re.I,
    )
    refunding_match = re.search(
        r"Additional financing details relating to Treasury.s Quarterly Refunding will be released "
        r"at ([\d:]+ [ap]\.m\.) on ([A-Za-z]+), ([A-Za-z]+ \d{1,2}, 20\d{2})",
        body,
        re.I,
    )

    def format_billion_usd(value: str) -> str:
        return f"{float(value.replace(',', '')) * 10:,.0f}억달러"

    month_ko = {
        "january": "1월", "february": "2월", "march": "3월", "april": "4월",
        "may": "5월", "june": "6월", "july": "7월", "august": "8월",
        "september": "9월", "october": "10월", "november": "11월", "december": "12월",
    }

    facts = []
    for start, end, year, borrowing, cash in quarter_matches[:2]:
        facts.append(
            f"{year}년 {month_ko[start.lower()]}~{month_ko[end.lower()]} 순시장성 차입 {format_billion_usd(borrowing)}, "
            f"분기말 현금잔고 {format_billion_usd(cash)} 가정"
        )
    if change_match:
        direction = "증가" if change_match.group(2).lower() == "higher" else "감소"
        facts.append(f"이전 전망보다 {format_billion_usd(change_match.group(1))} {direction}")
    if refunding_match:
        refunding_date = parse_date(refunding_match.group(3))
        refunding_date_ko = (
            f"{refunding_date.year}년 {refunding_date.month}월 {refunding_date.day}일"
            if refunding_date else refunding_match.group(3)
        )
        facts.append(
            f"분기 리펀딩 세부안은 {refunding_date_ko} {refunding_match.group(1)}(미 동부시간) 발표"
        )
    summary = ". ".join(facts) + "." if facts else body[:420]
    item.update(
        {
            "importance": "상",
            "status": "확정",
            "title_ko": "미 재무부, 분기별 순시장성 차입 전망 발표",
            "policy_plain_summary": summary,
            "impacts": ["밸류에이션/할인율", "수급", "시간표"],
            "paths": ["미 국채 공급", "장기금리", "달러", "외국인 수급", "분기환급 일정"],
            "sectors": ["미국 국채/금리/달러", "한국 성장주", "반도체/수출주", "금융주"],
            "investment_view": (
                "예상 차입 증가와 장기물 발행 확대는 미 국채 기간프리미엄과 장기금리를 높여 "
                "한국 성장주 할인율과 외국인 수급에 부담이 될 수 있습니다."
            ),
            "korea_market_impact": (
                "한국장에서는 미국 10년·30년 금리, 원/달러, 외국인 선물·현물 수급과 "
                "반도체·고밸류 성장주의 동행 여부를 확인합니다."
            ),
            "priced_in": "중간. 총차입 추정치는 즉시 반영되지만 만기별 발행 규모는 후속 분기환급계획에서 확정됩니다.",
            "counter": "단기물 중심 조달, 연준 수요, 세수 개선 또는 현금잔고 변화가 장기물 공급 충격을 완화할 수 있습니다.",
            "failure_signal": "후속 분기환급계획에서 장기물 경매 규모가 늘지 않고 미 장기금리·달러가 반응하지 않으면 영향이 약해집니다.",
        }
    )


def parse_fcc_html(text: str, source: Source) -> list[dict]:
    link_pattern = re.compile(r"<a\b[^>]*href=[\"'](?P<href>[^\"']+)[\"'][^>]*>(?P<label>.*?)</a>", re.I | re.S)
    date_pattern = re.compile(
        r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December|"
        r"Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},\s+20\d{2}\b"
        r"|\b\d{1,2}[/-]\d{1,2}[/-]20\d{2}\b",
        re.I,
    )
    deduped: dict[str, dict] = {}
    for match in link_pattern.finditer(text):
        title = clean_text(match.group("label"))
        title_lower = title.lower()
        if (
            len(title) < 8
            or title_lower in FCC_EXACT_EXCLUDE
            or any(term in title_lower for term in FCC_STATIC_EXCLUDE)
        ):
            continue
        link = urllib.parse.urljoin(source.url, html.unescape(match.group("href")))
        link_lower = link.lower()
        if "fcc.gov" not in link_lower:
            continue
        if any(skip in link_lower for skip in ("/about/", "/consumer-governmental-affairs/", "/licensing-databases/")):
            continue
        tail = clean_text(text[match.end(): match.end() + 900])
        date_match = date_pattern.search(f"{title} {tail}")
        published = parse_date(date_match.group(0)) if date_match else None
        if not published:
            continue
        published = published.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0)
        haystack = f"{title_lower} {link_lower} {tail.lower()} {source.name.lower()}"
        if not any(keyword_in_text(haystack, term) for term in FCC_STRONG_TERMS):
            continue
        summary_tail = tail[:260]
        summary = clean_text(f"{source.name} official page link: {title}. {summary_tail}")
        deduped[link] = {"source": source.name, "title": title, "link": link, "summary": summary, "published_kst": published.isoformat()}
    return list(deduped.values())[:20]


def parse_link_html(text: str, source: Source) -> list[dict]:
    link_pattern = re.compile(r"<a\b[^>]*href=[\"'](?P<href>[^\"']+)[\"'][^>]*>(?P<label>.*?)</a>", re.I | re.S)
    deduped: dict[str, dict] = {}
    for match in link_pattern.finditer(text):
        title = clean_text(match.group("label"))
        title_lower = title.lower()
        if len(title) < 8:
            continue
        if source.name.startswith("BSEE"):
            if any(term in title_lower for term in BSEE_STATIC_EXCLUDE):
                continue
            if not any(term in title_lower for term in BSEE_STRONG_TERMS):
                continue
        else:
            keyword_pool = [kw.lower() for group in list(STAGE_KEYWORDS.values()) + list(SECTOR_KEYWORDS.values()) for kw in group]
            if not any(keyword in title_lower for keyword in keyword_pool):
                continue
        link = urllib.parse.urljoin(source.url, html.unescape(match.group("href")))
        deduped[link] = {"source": source.name, "title": title, "link": link, "summary": f"{source.name} official page link: {title}", "published_kst": ""}
    return list(deduped.values())[:20]


MOFCOM_ACTION_TERMS = [
    "出口管制", "暂停出口", "停止出口", "禁止出口", "出口禁令", "出口许可",
    "两用物项", "关税", "反倾销", "反补贴", "不可靠实体清单", "管控名单",
    "贸易壁垒调查", "保障措施", "制裁", "禁令",
]
MOFCOM_BROAD_CONTROL_TERMS = [
    "出口管制", "暂停出口", "停止出口", "禁止出口", "出口禁令", "出口许可",
    "两用物项", "不可靠实体清单", "管控名单", "制裁", "禁令",
]
MOFCOM_TRADE_REMEDY_TERMS = ["关税", "反倾销", "反补贴", "保障措施", "贸易壁垒调查"]
MOFCOM_KOREA_OR_STRATEGIC_TERMS = [
    "韩国", "韩国产", "氦", "稀土", "镓", "锗", "石墨", "锑", "钨", "铟", "钼",
    "萤石", "碳化硅", "半导体", "芯片", "电池", "正极", "负极", "钢铁", "变压器",
    "机器人", "无人机", "光伏", "太阳能", "天然气", "石油",
]


def parse_mofcom_html(text: str, source: Source) -> list[dict]:
    """Parse material trade-control announcements from the official MOFCOM index."""
    link_pattern = re.compile(r"<a\b[^>]*href=[\"'](?P<href>[^\"']+)[\"'][^>]*>(?P<label>.*?)</a>", re.I | re.S)
    deduped: dict[str, dict] = {}
    for match in link_pattern.finditer(text):
        title = clean_text(match.group("label"))
        export_action_phrase = "出口" in title and any(term in title for term in ["管制", "暂停", "停止", "禁止", "许可", "禁令"])
        if len(title) < 8 or not (any(term in title for term in MOFCOM_ACTION_TERMS) or export_action_phrase):
            continue
        broad_control = any(term in title for term in MOFCOM_BROAD_CONTROL_TERMS) or export_action_phrase
        material_trade_remedy = (
            any(term in title for term in MOFCOM_TRADE_REMEDY_TERMS)
            and any(term in title for term in MOFCOM_KOREA_OR_STRATEGIC_TERMS)
        )
        if not broad_control and not material_trade_remedy:
            continue
        link = urllib.parse.urljoin(source.url, html.unescape(match.group("href")))
        parsed_link = urllib.parse.urlparse(link)
        if parsed_link.scheme != "https" or parsed_link.hostname != "www.mofcom.gov.cn" or "/art/" not in parsed_link.path:
            continue
        # The source-specific trusted lane owns notice 63, including mirrors.
        if is_notice_63_listing(title, link):
            continue
        if "条件企业名单" in title or "符合申领" in title:
            continue
        tail_html = text[match.end(): match.end() + 260]
        tail = clean_text(re.split(r"</(?:li|div)>|<a\b", tail_html, maxsplit=1, flags=re.I)[0])
        date_match = re.search(r"\b20\d{2}-\d{2}-\d{2}\b", tail)
        published = parse_date(date_match.group(0)) if date_match else None
        if not published:
            continue
        summary = clean_text(f"中国商务部正式公告: {title}")
        deduped[link] = {
            "source": source.name,
            "title": title,
            "link": link,
            "summary": summary,
            "published_kst": published.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0).isoformat(),
        }
    return list(deduped.values())[:30]


def mofcom_duty_extension(title: str, body: str, published_day: str) -> dict | None:
    """Only the operative decision matching the original subject can establish an extension."""
    scope = re.search(r"对原产于([^，。]{1,70}?)的进口([^，。]{1,45}?)所适用反倾销措施的期终复审裁定", title)
    if not scope:
        return None
    origin, product = scope.groups()
    countries = {"美国": "미국", "韩国": "한국", "欧盟": "EU", "日本": "일본", "英国": "영국", "印度": "인도"}
    names = re.split("[、和及]", origin)
    if not all(n in countries for n in names):
        return None
    matches = re.findall(
        r"自(20\d{2})年(\d{1,2})月(\d{1,2})日起[，,]?" + re.escape(f"对原产于{origin}的进口{product}")
        + r"继续征收反倾销税[，,]实施期限为([1-9]\d?)年[。；]", body,
    )
    if len(matches) != 1:
        return None
    year, month, day, years = map(int, matches[0])
    try:
        effective = dt.date(year, month, day)
        if effective < dt.date.fromisoformat(published_day):
            return None
    except ValueError:
        return None
    return {"origin": "·".join(countries[n] for n in names), "product": product,
            "start": effective.isoformat(), "years": years}


def enrich_mofcom_items(items: list[dict], now: dt.datetime) -> list[dict]:
    """Send only a current index entry whose own official page matches its title."""
    verified = []
    for item in items:
        age = item_age_hours(item, now)
        if age is None or age < 0 or age > MAX_SOURCE_AGE_HOURS:
            continue
        raw, error = fetch_text(str(item.get("link") or ""), timeout=10)
        if error or not raw:
            print(f"mofcom_detail_unavailable title={item.get('title')!r}")
            record_source_failure(lane="trusted_policy", source_name="China MOFCOM announcement detail",
                                  source_url=str(item.get("link") or ""), error=str(error or "empty response"), checked_at=now)
            continue
        title_match = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
        listing_title = re.sub(r"\s+", "", clean_text(str(item.get("title") or "")))
        page_title = re.sub(r"\s+", "", clean_text(title_match.group(1) if title_match else ""))
        article_body = extract_mofcom_article(raw)
        if len(listing_title) < 8 or listing_title not in page_title or len(article_body.strip()) < 100:
            print(f"mofcom_detail_rejected title={item.get('title')!r} reason=title_or_body_mismatch")
            record_source_failure(lane="trusted_policy", source_name="China MOFCOM announcement detail",
                                  source_url=str(item.get("link") or ""), error="official index title and detail page did not match",
                                  checked_at=now, failure_kind="source_content_mismatch")
            continue
        candidate = dict(item)
        candidate.update({"body_verified": True, "mofcom_index_verified": True})
        published_day = str(candidate.get("published_kst") or "")[:10]
        candidate["policy_timeline"] = [{"date": published_day, "stage": "중국 상무부 공식 공고일(현지)"}]
        compact_raw = re.sub(r"\s+", "", article_body)
        effective = re.search(r"本公告自(20\d{2})年(\d{1,2})月(\d{1,2})日起(?:正式)?(?:施行|实施)", compact_raw)
        if effective:
            try:
                day = dt.date(*(int(part) for part in effective.groups()))
            except ValueError:
                pass
            else:
                candidate["policy_timeline"].append({"date": day.isoformat(), "stage": "공고상 시행일(중국 현지)"})
        candidate["policy_timeline_note"] = "품목·대상·시행 세부와 후속 변경을 원문에서 추가 확인"
        extension = mofcom_duty_extension(listing_title, compact_raw, published_day)
        if extension:
            candidate["mofcom_extension"] = extension
            candidate["policy_timeline"].append({
                "date": extension["start"], "stage": f"반덤핑관세 {extension['years']}년 연장 적용(중국 현지)",
            })
            candidate["policy_timeline_note"] = "수출업체별 적용 세율·제품 규격과 후속 재심 공고 확인"
        verified.append(candidate)
    return verified


def parse_kind_html(text: str, source: Source, now: dt.datetime) -> list[dict]:
    clean = clean_text(text)
    if "오늘의공시" not in clean and "Disclosure" not in clean:
        return []
    row_pattern = re.compile(r"(?P<date>\d{2}\.\d{2})\s*\([^)]+\)\s*(?P<time>\d{2}:\d{2}).{0,120}?(?P<report>단일판매|공급계약|유상증자|전환사채|자기주식|합병|최대주주|투자판단|소송).{0,120}?", re.S)
    items = []
    for match in row_pattern.finditer(clean):
        month, day = match.group("date").split(".")
        hour, minute = match.group("time").split(":")
        published = now.replace(month=int(month), day=int(day), hour=int(hour), minute=int(minute), second=0, microsecond=0)
        title = clean_text(match.group(0))[:160]
        items.append({"source": source.name, "title": title, "link": source.url, "summary": f"KRX KIND disclosure candidate: {title}", "published_kst": published.isoformat()})
    return items[:20]


def item_age_hours(item: dict, now: dt.datetime) -> float | None:
    value = item.get("published_kst")
    if not value:
        return None
    try:
        published = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    return (now - published).total_seconds() / 3600


DOE_POLICY_ACTION_TERMS = (
    "loan guarantee", "conditional commitment", "funding opportunity", "notice of intent",
    "grant", "award", "selected", "prohibit", "prohibition", "restriction", "ban",
    "efficiency standard", "emergency order", "grid deployment", "transmission facilitation",
    "critical materials", "nuclear fuel",
)


def is_doe_energy_security_policy_item(item: dict, haystack: str) -> bool:
    """Require both DOE authority and a material DOE policy action."""
    source = str(item.get("source") or "").lower()
    link = str(item.get("link") or "").lower()
    authority = (
        "energy.gov/" in link
        or "department of energy" in source
        or keyword_in_text(source, "doe")
        or "department of energy" in haystack
        or keyword_in_text(haystack, "doe")
    )
    action = any(keyword_in_text(haystack, term) for term in DOE_POLICY_ACTION_TERMS)
    return authority and action


SPACE_PV_PIA_BASE_TERMS = (
    "space photovoltaics research and development partnership intermediary agreement",
    "space photovoltaics (pv) research and development partnership intermediary agreement",
    "space-based energy generation",
    "solar panels in space applications",
)
SPACE_PV_STAGE_CHANGE_TERMS = (
    "awardee", "awardees", "recipient", "recipients",
    "selected for award", "selected projects", "announces selections", "announced selections",
    "has selected", "have selected", "selected the following", "awarded to",
    "selection notifications issued", "selection notifications sent", "selection notifications released",
    "awards announced",
)


def doe_grid_dpa_event_key(item: dict, haystack: str) -> str:
    """Stable semantic identity for the DPA grid baseline and project execution stages."""
    text = clean_text(
        " ".join(
            [
                haystack,
                str(item.get("source") or ""),
                str(item.get("title") or ""),
                str(item.get("source_title") or ""),
                str(item.get("source_abstract") or ""),
                str(item.get("source_body") or ""),
                str(item.get("link") or ""),
            ]
        )
    ).lower()

    alaska_project = (
        any(term in text for term in ("beluga-healy", "beluga healy", "alaska railbelt"))
        and any(term in text for term in ("defense production act", "dpa"))
        and any(term in text for term in ("transmission", "high-voltage", "high voltage", "grid"))
    )
    if alaska_project:
        return "us-grid-dpa-beluga-healy-funding-2026-10-05"

    section303_grid = (
        any(term in text for term in ("section 303", "section 303", "50 u.s.c. 4533"))
        and any(term in text for term in (
            "grid infrastructure", "transformers", "transmission lines", "conductors",
            "substations", "high-voltage circuit breakers", "power control electronics",
            "protective relay systems", "capacitor banks", "electrical core steel",
        ))
    )
    if section303_grid:
        return "us-grid-dpa-section303-base-2026-04-20"
    return ""


def is_space_pv_pia_base_rehash_item(item: dict, haystack: str) -> bool:
    """Suppress the Aug. 31 Space-PV PIA base notice even if a feed republishes it with a fresh timestamp."""
    text = clean_text(
        " ".join(
            [
                haystack,
                str(item.get("source") or ""),
                str(item.get("link") or ""),
            ]
        )
    ).lower()
    if not any(term in text for term in SPACE_PV_PIA_BASE_TERMS):
        return False
    return not any(term in text for term in SPACE_PV_STAGE_CHANGE_TERMS)


def is_polysilicon_11052_pra_notice(item: dict, haystack: str) -> bool:
    """The Nov. 6 OMB paperwork comment notice is NOT the Sept. 24 stockpiling rule."""
    source = str(item.get("source") or "").lower()
    link = str(item.get("link") or "").lower()
    title = clean_text(" ".join(
        str(item.get(k) or "") for k in ("title", "source_title")
    )).lower()
    if "2026-22726" in link and ("federalregister.gov" in link or "govinfo.gov" in link):
        return True
    official = ("federal register" in source or "federalregister.gov" in link or "govinfo.gov" in link)
    return bool(
        official
        and "polysilicon" in title
        and ("agency information collection activities" in title
             or "application process to waive the import qualification criteria" in title)
        and ("11052" in haystack or "stockpil" in haystack)
    )


def polysilicon_11052_event_key(item: dict, haystack: str) -> str:
    """Stable semantic key for Proclamation 11052 and its distinct procedural stages."""
    if is_polysilicon_11052_pra_notice(item, haystack):
        return "polysilicon-11052-omb-comment-2026-11-06"
    text = " ".join(
        [
            haystack,
            str(item.get("source") or "").lower(),
            str(item.get("link") or "").lower(),
        ]
    )
    if "polysilicon" not in text:
        return ""
    if "11052" not in text and "proclamation 11052" not in text:
        return ""

    stockpiling_rule = (
        "measures to restrict stockpiling" in text
        or (
            "stockpil" in text
            and (
                "temporary final rule" in text
                or "import prohibition" in text
                or "new importer" in text
                or "waiver" in text
            )
        )
    )
    if stockpiling_rule:
        return "polysilicon-11052-stockpiling-tfr"

    base_action = any(
        term in text
        for term in (
            "adjusting imports of polysilicon",
            "minimum import price",
            "minimum import prices",
            "mip program",
            "15% ad valorem",
            "15 percent ad valorem",
            "onshoring",
        )
    )
    if base_action:
        return "polysilicon-11052-base"
    return ""


def whitehouse_story_key(item: dict) -> str:
    text = clean_text(
        " ".join(
            str(item.get(key) or "")
            for key in ("title", "source_title", "source_abstract", "source_body")
        )
    ).lower()
    if "defense supply chain" in text and "critical material" in text:
        return "defense-critical-materials"
    if (
        "canada" in text
        and "section 338" in text
        and ("additional tariff" in text or "additional duties" in text)
    ):
        return "canada-section-338-tariffs"
    if "jordan" in text and (
        "trade deal with jordan" in text
        or "reciprocal trade" in text
    ):
        return "jordan-reciprocal-trade"
    if "imports of aluminum" in text or "primary aluminum" in text:
        return "aluminum-section-232-onshoring"
    if "commercial aircraft" in text and "jet engine" in text:
        return "commercial-aircraft-imports"
    slug = urllib.parse.urlparse(str(item.get("link") or "")).path.rstrip("/").rsplit("/", 1)[-1]
    slug = re.sub(r"^(?:fact-sheet-)?president-donald-j-trump-", "", slug)
    return slug or hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]


def should_fetch_whitehouse_detail(item: dict) -> bool:
    doc_type = str(item.get("document_type") or "")
    title = str(item.get("title") or "").lower()
    if doc_type == "Trump Remarks":
        return any(keyword_in_text(title, term) for term in TRUMP_MARKET_MOVING_TERMS)
    return doc_type in {
        "Executive Order",
        "Presidential Memorandum",
        "Proclamation",
        "Fact Sheet",
        "White House Statement",
    }


def enrich_whitehouse_items(
    items: list[dict],
    now: dt.datetime,
    detail_budget: dict,
) -> tuple[list[dict], dict[str, int]]:
    stats = {"listed": len(items), "attempted": 0, "verified": 0, "failed": 0, "deferred": 0}
    enriched: list[dict] = []
    for raw in items:
        item = dict(raw)
        age = item_age_hours(item, now)
        if age is None or age > WHITEHOUSE_MAX_AGE_HOURS or not should_fetch_whitehouse_detail(item):
            stats["deferred"] += 1
            enriched.append(item)
            continue
        source_name = str(item.get("source") or "White House")
        per_source = detail_budget.setdefault("by_source", {})
        if (
            int(detail_budget.get("total", 0)) >= WHITEHOUSE_DETAIL_LIMIT
            or int(per_source.get(source_name, 0)) >= WHITEHOUSE_DETAIL_PER_SOURCE
        ):
            stats["deferred"] += 1
            enriched.append(item)
            continue

        detail_budget["total"] = int(detail_budget.get("total", 0)) + 1
        per_source[source_name] = int(per_source.get(source_name, 0)) + 1
        stats["attempted"] += 1
        detail_html, detail_error = fetch_text(str(item.get("link") or ""), timeout=16)
        if detail_error or not detail_html:
            item["detail_error"] = detail_error or "empty detail response"
            stats["failed"] += 1
            enriched.append(item)
            continue

        detail = extract_article_detail(detail_html, str(item.get("title") or ""))
        if not detail.get("body_verified"):
            item["detail_error"] = (
                "title/body verification failed "
                f"title_aligned={detail.get('title_aligned')} body_chars={len(str(detail.get('body') or ''))}"
            )
            stats["failed"] += 1
            enriched.append(item)
            continue

        item.update(
            {
                "source_title": detail.get("title") or item.get("title"),
                "source_abstract": detail.get("abstract") or "",
                "source_body": detail.get("body") or "",
                "summary": clean_text(
                    f"{detail.get('abstract') or ''} {str(detail.get('body') or '')[:24000]}"
                ),
                "published_kst": detail.get("published_kst") or item.get("published_kst"),
                "body_verified": True,
            }
        )
        item["whitehouse_story_key"] = whitehouse_story_key(item)
        stats["verified"] += 1
        enriched.append(item)
    return enriched, stats


def parse_sec_submissions(text: str, ticker: str, cik: str) -> list[dict]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    company_name = clean_text(data.get("name") or ticker)
    recent = data.get("filings", {}).get("recent", {})
    forms = recent.get("form") or []
    dates = recent.get("filingDate") or []
    accessions = recent.get("accessionNumber") or []
    docs = recent.get("primaryDocument") or []
    descriptions = recent.get("primaryDocDescription") or []
    items = []
    for idx in range(min(len(forms), len(dates), len(accessions), len(docs))):
        form = str(forms[idx]).strip()
        if form not in SEC_WATCH_FORMS:
            continue
        accession = str(accessions[idx]).strip()
        doc = str(docs[idx]).strip()
        accession_path = accession.replace("-", "")
        description = clean_text(descriptions[idx] if idx < len(descriptions) else "")
        published = parse_date(str(dates[idx]))
        items.append({"source": f"SEC EDGAR {ticker}", "title": f"{ticker} {company_name} filed {form}{': ' + description if description else ''}", "link": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession_path}/{doc}", "summary": f"SEC EDGAR form {form}; accession {accession}; primary document {doc}", "published_kst": published.isoformat() if published else ""})
    return items[:10]


def collect_sec_filings(now: dt.datetime) -> tuple[list[dict], list[str]]:
    items: list[dict] = []
    notes: list[str] = []
    for ticker, cik in SEC_COMPANY_WATCHLIST.items():
        text, error = fetch_text(f"https://data.sec.gov/submissions/CIK{cik}.json")
        if error:
            notes.append(f"- SEC EDGAR {ticker}: 확인 불가 ({error})")
            continue
        parsed = parse_sec_submissions(text or "", ticker, cik)
        notes.append(f"- SEC EDGAR {ticker}: {len(parsed)}건 확인")
        for item in parsed:
            age = item_age_hours(item, now)
            if age is not None and age <= 96:
                items.append(item)
    return items, notes


def classify_item(item: dict) -> dict | None:
    fact_spec = document_facts.matching_spec(item)
    if fact_spec:
        return document_facts.verify_live(fact_spec)
    release_title = str(item.get("original_title") or item.get("title") or "")
    if (item.get("source") == "Federal Register presidential documents"
            and re.search(r"determination on eligibility of .+ to receive defense (?:articles|services)", release_title, re.I)
            and re.search(r"Arms Export Control Act", release_title, re.I)
            and not (item.get("body_verified") and item.get("source_body") and item.get("policy_event_key")
                     and item.get("policy_plain_summary") and item.get("policy_timeline"))):
        # A statute in the citation does not establish a change to semiconductor export rules.
        print("policy_eligibility_notice_held reason=no_source_verified_subject_and_timeline")
        return None
    fcc_acam_profile = {}
    if is_fcc_acam_extension_notice(item):
        fcc_acam_profile = enrich_fcc_acam_extension_notice(item)
        if fcc_acam_profile is None:
            return None
        item.update(fcc_acam_profile)
    fcc_upper_c_band_auction115_profile = {}
    if is_fcc_upper_c_band_auction115_procedures_notice(item):
        fcc_upper_c_band_auction115_profile = enrich_fcc_upper_c_band_auction115_procedures_notice(item)
        if fcc_upper_c_band_auction115_profile is None:
            print("policy_fcc_upper_c_band_auction115_suppressed reason=official_notice_body_unverified")
            return None
        item.update(fcc_upper_c_band_auction115_profile)
    fcc_sim_profile = {}
    if is_fcc_sim_fraud_compliance_notice(item):
        fcc_sim_profile = enrich_fcc_sim_fraud_compliance_notice(item)
        if fcc_sim_profile is None:
            return None
    fcc_upper_c_band_profile = {}
    if is_fcc_upper_c_band_coordinator_notice(item):
        fcc_upper_c_band_profile = enrich_fcc_upper_c_band_coordinator_notice(item)
        if fcc_upper_c_band_profile is None:
            print("policy_fcc_upper_c_band_suppressed reason=official_notice_body_unverified")
            return None
        item.update(fcc_upper_c_band_profile)
    haystack = " ".join(
        str(item.get(key) or "")
        for key in ("title", "source_title", "source_abstract", "summary", "source_body")
    ).lower()
    source_name = item.get("source", "")
    source_lower = source_name.lower()
    link_lower = str(item.get("link") or "").lower()
    is_whitehouse_source = source_lower.startswith("white house") or "whitehouse.gov/" in link_lower
    if is_whitehouse_source and not item.get("body_verified"):
        return None
    if is_polysilicon_11052_pra_notice(item, haystack):
        # Information collection is not a new TFR or tariff adoption.
        print("policy_admin_notice_suppressed=polysilicon_11052_2026_22726 reason=paperwork_comment_not_tfr")
        return None
    # The dedicated official-source lane owns Grid SCALED; never alert on an unverified RSS teaser.
    if "energy-department-announces-over-230-million-funding-opportunity" in link_lower:
        return None
    if "national-energy-dominance-month-2026" in link_lower:
        if not is_energy_dominance_month_proclamation(item):
            return None
        body = clean_text(str(item.get("source_body") or "")).lower()
        if (
            "proclaim october 2026 as national energy dominance month" not in body
            or "seventh day of october" not in body
        ):
            return None
    is_treasury_source = source_name == "U.S. Treasury press releases"
    if is_treasury_source and not item.get("body_verified"):
        return None
    if is_treasury_source:
        treasury_title = str(item.get("source_title") or item.get("title") or "").lower()
        if "marketable borrowing estimates" not in treasury_title:
            return None
        haystack = " ".join(
            str(item.get(key) or "")
            for key in ("title", "source_title", "source_abstract")
        ).lower()
    is_whitehouse_remark_or_video = (
        source_lower in {"white house remarks", "white house videos"}
        or "whitehouse.gov/remarks/" in link_lower
        or "whitehouse.gov/videos/" in link_lower
    )
    if is_whitehouse_remark_or_video and not any(keyword_in_text(haystack, term) for term in TRUMP_OFFICIAL_REMARK_STRONG_TERMS):
        return None
    if is_space_pv_pia_base_rehash_item(item, haystack):
        return None
    matched = {bucket: [kw for kw in keywords if keyword_in_text(haystack, kw)] for bucket, keywords in STAGE_KEYWORDS.items()}
    if matched.get("state_smr_moc_policy") and not is_state_smr_moc_policy(haystack, item):
        matched["state_smr_moc_policy"] = []
    if matched.get("energy_security_policy") and not is_doe_energy_security_policy_item(item, haystack):
        matched["energy_security_policy"] = []
    if is_treasury_source:
        matched = {"treasury_borrowing": matched.get("treasury_borrowing", [])}
    if "fda_decision" in matched and matched["fda_decision"] and "FDA" not in item.get("source", "") and "fda" not in haystack:
        matched["fda_decision"] = []
    is_fcc_source = source_name.startswith("FCC") or source_name == "Federal Register FCC"
    # "national security" appears in White House memoranda frequently. It is
    # not an FCC signal unless the primary source itself is the FCC.
    if not is_fcc_source:
        matched["fcc_decision_notice"] = []
    matched = {bucket: kws for bucket, kws in matched.items() if kws}
    if fcc_sim_profile:
        matched.setdefault("fcc_decision_notice", []).append("effective date")
    if fcc_upper_c_band_auction115_profile:
        matched.setdefault("fcc_decision_notice", []).append("Auction 115 final procedures")
    if fcc_upper_c_band_profile:
        matched.setdefault("fcc_decision_notice", []).append("upper c-band relocation coordinator comment")
    if fcc_acam_profile:
        matched.setdefault("fcc_decision_notice", []).append("A-CAM I support extension")
    if is_fcc_source and any(keyword_in_text(haystack, term) for term in FCC_STRONG_TERMS):
        matched.setdefault("fcc_decision_notice", ["fcc official decision/notice source"])
    if not matched:
        return None
    stage_score = sum(len(v) for v in matched.values())
    has_major_filing = any(keyword_in_text(haystack, keyword) for keyword in MAJOR_FILING_KEYWORDS)
    is_fcc_admin_reporting = is_fcc_source and any(keyword_in_text(haystack, term) for term in FCC_ADMIN_REPORTING_TERMS)
    if is_fcc_admin_reporting:
        importance = "중"
    elif any(bucket in matched for bucket in ("court_order", "final_rule", "sanctions_tariffs_export", "china_trade_controls", "energy_security_policy", "state_smr_moc_policy", "presidential_action", "fda_decision", "treasury_borrowing")) or ("fcc_decision_notice" in matched and is_fcc_source):
        importance = "상"
    elif "agriculture_supply_policy" in matched:
        importance = "중"
    elif "company_filing" in matched and has_major_filing:
        importance = "중"
    elif stage_score >= 3:
        importance = "중"
    else:
        importance = "하"
    sectors = [sector for sector, keywords in SECTOR_KEYWORDS.items() if any(keyword_in_text(haystack, kw) for kw in keywords)] or ["정책/규제 일반"]
    if is_fcc_admin_reporting:
        sectors = ["미국 통신망 복구/장애보고"]
    impacts: list[str] = []
    paths: list[str] = []
    if is_fcc_admin_reporting:
        impacts.extend(["시간표", "의사결정 영향 제한적"])
        paths.extend(["정책 타임라인", "규제 준수"])
    elif any(bucket in matched for bucket in ("court_order", "final_rule", "permit_restart", "agency_order", "energy_security_policy", "state_smr_moc_policy", "presidential_action", "fcc_decision_notice")):
        impacts.extend(["시간표", "할인율"])
        paths.extend(["정책 타임라인", "할인율"])
    if any(bucket in matched for bucket in ("sanctions_tariffs_export", "china_trade_controls", "energy_security_policy", "state_smr_moc_policy", "agriculture_supply_policy", "company_filing", "fda_decision")):
        impacts.extend(["돈 버는 능력", "수급"])
        paths.extend(["이익", "수급"])
    if "china_trade_controls" in matched:
        impacts.extend(["시간표"])
        paths.extend(["공급망", "정책 타임라인", "원자재 비용"])
    if "state_smr_moc_policy" in matched:
        paths.extend(["계약 가시성", "밸류체인", "프로젝트 파이낸싱"])
    if "company_filing" in matched:
        paths.append("계약 가시성")
    semantic_event_key = (
        ROBOTICS_232_EVENT_KEY if is_robotics_section232_presidential_action(item)
        else "us-energy-dominance-month-proclamation-2026-10-07"
        if is_energy_dominance_month_proclamation(item)
        else doe_grid_dpa_event_key(item, haystack)
        or polysilicon_11052_event_key(item, haystack)
    )
    notice_number = re.search(r"(20\d{2})年第(\d+)号", str(item.get("title") or ""))
    if semantic_event_key:
        fingerprint_input = f"policy-event-v1|{semantic_event_key}"
    elif item.get("mofcom_index_verified") and notice_number:
        fingerprint_input = f"policy-event-v1|china-mofcom-{notice_number.group(1)}-{notice_number.group(2)}"
    elif is_whitehouse_source:
        story_key = item.get("whitehouse_story_key") or whitehouse_story_key(item)
        fingerprint_input = f"whitehouse-detail-v2|{story_key}"
    else:
        fingerprint_input = f"{item.get('source')}|{item.get('title')}|{item.get('link')}"
    fingerprint = hashlib.sha256(fingerprint_input.encode("utf-8")).hexdigest()[:16]
    result = {**item, "fingerprint": fingerprint, "matched": matched, "importance": importance, "status": "예비" if item["source"].startswith(("CourtListener", "KRX KIND")) else "확정", "impacts": list(dict.fromkeys(impacts)) or ["의사결정 영향 제한적"], "paths": list(dict.fromkeys(paths)) or ["정책 타임라인"], "sectors": sectors}
    if semantic_event_key == ROBOTICS_232_EVENT_KEY:
        apply_robotics_section232_profile(result)
    apply_korea_trade_remedy_profile(result, haystack)
    apply_doe_grid_dpa_profile(result, haystack)
    if is_energy_dominance_month_proclamation(result):
        apply_energy_dominance_month_profile(result)
    apply_treasury_borrowing_profile(result, haystack)
    result.update(fcc_sim_profile)
    result.update(fcc_upper_c_band_auction115_profile)
    result.update(fcc_upper_c_band_profile)
    result.update(fcc_acam_profile)
    return result


def load_seen() -> dict:
    if not SEEN_PATH.exists():
        return {"seen": {}, "updated_at_kst": ""}
    try:
        return json.loads(SEEN_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"seen": {}, "updated_at_kst": ""}


def save_seen(seen: dict) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    seen["updated_at_kst"] = now_kst().isoformat(timespec="seconds")
    SEEN_PATH.write_text(json.dumps(seen, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def grid_scaled_document_verified(raw: str, url: str) -> bool:
    """Fail closed: require exact program identity and verified official dollar amount."""
    address = str(url).lower()
    if not any(host in address for host in ("energy.gov/", "grants.gov/")):
        return False
    body = clean_text(raw).lower()
    title_match = (
        "grid supply chain alternatives to lead energy dominance" in body
        or "grid scaled" in body
        or "grid s.c.a.l.e.d." in body
    )
    amount_match = bool(re.search(
        r"(?:\$\s*237\s*million|\$\s*237\s*,\s*000\s*,\s*000|\b237\s*million\b)",
        body,
    ))
    award_identity = "de-foa-0003641" in body
    deadline_identity = (
        "november 20, 2026" in body
        and "february 8, 2027" in body
    )
    return title_match and amount_match and (award_identity or deadline_identity)


def collect_grid_scaled_official(now: dt.datetime) -> tuple[dict | None, str]:
    """Bounded catch-up for an official missed DOE funding notice, never a grant award."""
    if not (dt.date(2026, 10, 30) <= now.date() <= dt.date(2026, 11, 20)):
        return None, "Grid SCALED: 공고 재확인 기간 외"
    errors = []
    for name, url in GRID_SCALED_OFFICIAL_SOURCES:
        body, error = fetch_text(url, timeout=8)
        if error or not body:
            errors.append(f"{name}: {type(error).__name__ if error else 'empty'}")
            continue
        if not grid_scaled_document_verified(body, url):
            errors.append(f"{name}: 원문 명칭·금액·공고번호 또는 기한 불일치")
            continue
        event = {
            "source": name,
            "title": "Grid Supply Chain Alternatives to Lead Energy Dominance (Grid SCALED) Funding Opportunity",
            "title_ko": "미 에너지부, Grid SCALED 전력망 공급망 지원금 2억3,700만달러 신청 공고",
            "link": url,
            "published_kst": "2026-10-30T00:00:00+09:00",
            "policy_event_key": GRID_SCALED_EVENT_KEY,
            "fingerprint": hashlib.sha256(
                f"policy-event-v1|{GRID_SCALED_EVENT_KEY}".encode("utf-8")
            ).hexdigest()[:16],
            "matched": {"energy_security_policy": ["Grid SCALED 공고", "전력망 제조 지원"]},
            "importance": "상",
            "status": "확정",
            "body_verified": True,
            "summary": "미국 에너지부 Grid SCALED 전력망 부품 공급망 지원사업 공고",
            "policy_plain_summary": (
                "2026년 10월 30일 DOE가 Grid SCALED 자금지원 신청을 공고했습니다. "
                "총 2억3,700만달러는 지원 공고액으로 실제 지급·개별 업체 수주액이 아닙니다. "
                "기존 전력망 장비 재생·재사용 최대 5,000만달러, 미국산 대체 소재·부품 최대 1억8,700만달러입니다."
            ),
            "investment_view": (
                "변압기·전력망 부품의 미국 내 제조·재생 능력 확대 유도 정책이며 "
                "실제 매출은 지원대상 선정, 공급계약, 제조·납품, 검수 후 확인됩니다."
            ),
            "korea_market_impact": (
                "한국 전력기기 업체의 직접 수주·지원금 수령은 이번 DOE 공고로 확인되지 않았습니다. "
                "미국 내 제조·조달 조건과 선정기업의 최종 발주를 별도로 검증해야 합니다."
            ),
            "priced_in": "공고 자체가 장비 주문이나 기업별 확정 매출을 뜻하지 않습니다.",
            "counter": "미국산 조달 요건, 신청 심사·선정, 자부담 조건이 실적 연결을 제한할 수 있습니다.",
            "failure_signal": "선정기업, 자금협약, 실제 장비 주문·납품이 확인되지 않으면 정책 기대가 매출로 전환되지 않습니다.",
            "impacts": ["돈 버는 능력", "시간표", "수급"],
            "paths": ["정부 자금지원", "미국 내 제조", "조달", "정책 타임라인"],
            "sectors": ["미국 전력망/변압기", "전력기기 소재·부품", "미국 현지 제조"],
            "korea_value_chain": ["변압기", "배전기기", "전기강판·부품"],
        }
        print(f"grid_scaled_official_verified=true source={name!r} event={GRID_SCALED_EVENT_KEY}")
        return event, f"Grid SCALED: 공식 공고·금액 확인 ({name})"
    print("grid_scaled_official_verified=false source_or_amount_unavailable")
    return None, "Grid SCALED: 공식 원문 미확인 (" + "; ".join(errors[:3]) + ")"


def _self_test_grid_scaled_official_candidate() -> None:
    from unittest.mock import patch

    now = dt.datetime(2026, 11, 1, 12, tzinfo=KST)
    official = (
        "Grid Supply Chain Alternatives to Lead Energy Dominance (Grid SCALED). "
        "The Department of Energy announced a $237 million funding opportunity "
        "on October 30, 2026. Up to $50 million for refurbishment and reuse, "
        "up to $187 million for alternative components. "
        "Concept papers by November 20, 2026. Full applications by February 8, 2027."
    )
    with patch(f"{__name__}.fetch_text", return_value=(official, None)):
        item, note = collect_grid_scaled_official(now)
    assert item and item["policy_event_key"] == GRID_SCALED_EVENT_KEY, note
    assert item["body_verified"] and item["importance"] == "상"
    assert "2억3,700만달러" in item["policy_plain_summary"]
    assert "1억8,700만달러" in item["policy_plain_summary"]
    assert "신청 공고" in item["title_ko"]
    assert grid_scaled_document_verified(official, GRID_SCALED_NEWS_URL)
    assert not grid_scaled_document_verified(
        official.replace("$237 million", "$23 million"), GRID_SCALED_NEWS_URL
    )
    assert not grid_scaled_document_verified(official, "https://example.com/news")
    with patch(f"{__name__}.fetch_text", return_value=("No matching funding notice", None)):
        missing, _ = collect_grid_scaled_official(now)
    assert missing is None, "Unverified grant notice became an alert"
    assert collect_grid_scaled_official(
        dt.datetime(2026, 12, 1, tzinfo=KST)
    )[0] is None, "Stale DOE announcement became a new current event"
    report = render_report([item], [], now)
    for term in (
        "2억3,700만달러", "5,000만달러", "1억8,700만달러",
        "1억2,500만달러", "3억7,500만달러",
        "2026년 11월 20일", "2027년 2월 8일",
    ):
        assert term in report, f"Grid SCALED core fact missing from alert: {term}"
    print("grid_scaled_official_candidate_regression=passed")


def collect_candidates(now: dt.datetime) -> tuple[list[dict], list[str]]:
    if __package__:
        from . import khs_state_business_advisory as advisories
    else:
        import khs_state_business_advisory as advisories
    candidates: list[dict] = []
    source_notes: list[str] = []
    feed, error = advisories.read_feed(fetch_text)
    try:
        business_items = advisories.parse_feed(feed, now) if feed and not error else []
        candidates.extend(business_items)
        source_notes.append(f"- 미 국무부 사업주의보: {error or str(len(business_items)) + '건 원문 확인'}")
    except ET.ParseError:
        source_notes.append("- 미 국무부 사업주의보: 공식 RSS 형식 확인 불가")
    whitehouse_detail_budget = {"total": 0, "by_source": {}}
    whitehouse_totals = {"listed": 0, "attempted": 0, "verified": 0, "failed": 0, "deferred": 0, "classified": 0}
    for source in SOURCES:
        text, error = fetch_text(source.url)
        if error:
            source_notes.append(f"- {source.name}: 확인 불가 ({error})")
            continue
        if source.kind == "courtlistener":
            items = parse_courtlistener(text or "", source)
        elif source.kind == "kind_html":
            items = parse_kind_html(text or "", source, now)
        elif source.kind == "federal_register_json":
            items = parse_federal_register_json(text or "", source)
            if source.name == "Federal Register Korea trade remedies":
                items = enrich_korea_trade_remedy_items(items)
        elif source.kind == "whitehouse_html":
            items = parse_whitehouse_html(text or "", source)
        elif source.kind == "fcc_html":
            items = parse_fcc_html(text or "", source)
        elif source.kind == "state_html":
            items = parse_state_html(text or "", source)
        elif source.kind == "mofcom_html":
            items = enrich_mofcom_items(parse_mofcom_html(text or "", source), now)
        elif source.kind == "treasury_html":
            items = enrich_treasury_items(parse_treasury_html(text or "", source))
        elif source.kind == "link_html":
            items = parse_link_html(text or "", source)
        else:
            items = parse_rss(text or "", source)
            if source.name == "DOE news":
                items = enrich_doe_items(items)
        if source.kind == "whitehouse_html":
            items, detail_stats = enrich_whitehouse_items(items, now, whitehouse_detail_budget)
            for key, value in detail_stats.items():
                whitehouse_totals[key] += value
            print(
                f"whitehouse_source={source.name!r} listed={detail_stats['listed']} "
                f"detail_attempted={detail_stats['attempted']} detail_verified={detail_stats['verified']} "
                f"detail_failed={detail_stats['failed']} detail_deferred={detail_stats['deferred']}"
            )
        source_notes.append(f"- {source.name}: {len(items)}건 확인")
        for item in items:
            age = item_age_hours(item, now)
            if source.kind in {"rss", "courtlistener", "kind_html", "federal_register_json", "whitehouse_html", "fcc_html", "state_html", "mofcom_html", "treasury_html"} and age is None:
                continue
            max_age = 336 if source.name == "Federal Register Korea trade remedies" else (WHITEHOUSE_MAX_AGE_HOURS if source.kind == "whitehouse_html" else MAX_SOURCE_AGE_HOURS)
            if age is not None and age > max_age:
                continue
            classified = classify_item(item)
            if classified:
                ensure_explained(classified)
                classified["age_hours"] = age
                candidates.append(classified)
                if source.kind == "whitehouse_html":
                    whitehouse_totals["classified"] += 1
    for extra_items, extra_notes in (collect_sec_filings(now),):
        source_notes.extend(extra_notes)
        for item in extra_items:
            classified = classify_item(item)
            if classified:
                ensure_explained(classified)
                classified["age_hours"] = item_age_hours(item, now)
                candidates.append(classified)
    source_notes.append(
        "- White House detail verification: "
        f"listed={whitehouse_totals['listed']} attempted={whitehouse_totals['attempted']} "
        f"verified={whitehouse_totals['verified']} failed={whitehouse_totals['failed']} "
        f"deferred={whitehouse_totals['deferred']} classified={whitehouse_totals['classified']}"
    )
    print(
        "whitehouse_totals "
        f"listed={whitehouse_totals['listed']} attempted={whitehouse_totals['attempted']} "
        f"verified={whitehouse_totals['verified']} failed={whitehouse_totals['failed']} "
        f"deferred={whitehouse_totals['deferred']} classified={whitehouse_totals['classified']}"
    )
    return candidates, source_notes


def render_report(alerts: list[dict], source_notes: list[str], now: dt.datetime) -> str:
    lines = [f"🚨 KHS 정책·규제 고충격 워치 · {now:%Y년 %m월 %d일 %H:%M KST}", ""]
    if not alerts:
        lines.extend(["고충격 정책·규제 변경 직접 확인 없음", "", "확인 범위:", *source_notes[:40], "", "💡 워치 판단: 이번 실행에서 매출·마진·현금흐름, 밸류에이션/할인율, 수급, 시간표를 새로 바꾼 확정 이벤트는 직접 확인되지 않았습니다.", "", "투자 조언이 아닌 참고용 정책·규제 알림입니다."])
        return "\n".join(lines) + "\n"
    for idx, alert in enumerate(alerts, 1):
        ensure_explained(alert)
        matched_terms = sorted({term for terms in alert["matched"].values() for term in terms})
        display_title = alert.get("title_ko") or alert["title"]
        extra_lines = (
            [
                "- 세부 지원: 기존 전력망 장비 재생·재사용 최대 5,000만달러, 미국산 대체 소재·부품 최대 1억8,700만달러.",
                "- 예상 효과: 연간 전력회사 비용 절감 추정 1억2,500만달러, 해외 공급업체 대신 미국 내 잔류 기대 금액 연간 5,000만달러.",
                "- 상위 프로그램: Grid Supply Chain Program 지원 한도 최대 3억7,500만달러이며 이번 공고액과 합산하지 않습니다.",
                "- 신청 기한: 2026년 11월 20일 사업개념서, 2027년 2월 8일 최종 신청서 제출.",
                "- 후속: 2027년 차세대 변압기·표준화 관련 추가 공고 예상. 현재 기업별 확정 지원·수주 아님.",
            ]
            if alert.get("policy_event_key") == GRID_SCALED_EVENT_KEY else []
        )
        lines.extend(
            [
                f"## {idx}. [{alert['importance']}·{alert['status']}] {display_title}",
                f"- 원제: {alert['title']}",
                f"- 상태 변화: {', '.join(alert['matched'].keys())} 신호 확인 ({', '.join(matched_terms[:8])})",
                f"- 원문/출처: [{alert['source']}]({alert['link']}) · 원천시각 {alert.get('published_kst') or '확인 불가'} · 조회 {now:%H:%M KST}",
                *extra_lines,
                *explanation_lines(alert),
                "- 즉시 체크: 원문 전문, 시행일/마감일, 한국 밸류체인 노출, 관련 해외 티커·ETF 반응",
                "",
            ]
        )
    lines.extend(["💡 워치 판단: 이번 실행은 매출·마진·현금흐름, 밸류에이션/할인율, 수급, 시간표 중 실제로 바뀐 축과 한국 밸류체인 연결을 기준으로 정책/규제 후보를 선별했습니다.", "", "투자 조언이 아닌 참고용 정책·규제 알림입니다."])
    return "\n".join(lines) + "\n"


def write_outputs(alerts: list[dict], source_notes: list[str], now: dt.datetime) -> None:
    OUT_DIR.mkdir(exist_ok=True)
    report = render_report(alerts, source_notes, now)
    (OUT_DIR / "khs_policy_watch.md").write_text(report, encoding="utf-8")
    if alerts:
        top = alerts[0]
        ensure_explained(top)
        (OUT_DIR / "khs_policy_watch_alert_title.txt").write_text(f"KHS 정책 워치: [{top['importance']}] {(top.get('title_ko') or top['title'])[:70]}\n", encoding="utf-8")
        (OUT_DIR / "khs_policy_watch_alert.md").write_text(report, encoding="utf-8")
        (OUT_DIR / "khs_policy_watch_alerts.json").write_text(json.dumps(alerts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        for path in (
            OUT_DIR / "khs_policy_watch_alert_title.txt",
            OUT_DIR / "khs_policy_watch_alert.md",
            OUT_DIR / "khs_policy_watch_alerts.json",
            PENDING_SEEN_PATH,
        ):
            try:
                path.unlink()
            except FileNotFoundError:
                pass


def write_pending_seen(alerts: list[dict], now: dt.datetime) -> None:
    if not alerts:
        return
    pending = {
        "created_at_kst": now.isoformat(timespec="seconds"),
        "seen": {
            item["fingerprint"]: {
                "title": item["title"],
                "source": item["source"],
                "link": item["link"],
                "first_seen_kst": now.isoformat(timespec="seconds"),
                "importance": item["importance"],
            }
            for item in alerts
        },
    }
    PENDING_SEEN_PATH.write_text(
        json.dumps(pending, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def candidate_source_rank(item: dict) -> int:
    source = str(item.get("source") or "").lower()
    if item.get("policy_event_key") == ROBOTICS_232_EVENT_KEY:
        return 0 if source == "white house proclamations" else 1
    if item.get("whitehouse_story_key"):
        if source == "white house fact sheets":
            return 0
        if source in {
            "white house executive orders",
            "white house presidential memoranda",
            "white house proclamations",
            "white house briefings statements",
        }:
            return 1
    return 2


def dedupe_candidate_fingerprints(candidates: list[dict]) -> list[dict]:
    selected: dict[str, dict] = {}
    order: list[str] = []
    for item in candidates:
        fingerprint = str(item.get("fingerprint") or "").strip()
        key = fingerprint or hashlib.sha256(
            f"{item.get('source')}|{item.get('title')}|{item.get('link')}".encode("utf-8")
        ).hexdigest()[:16]
        if key not in selected:
            selected[key] = item
            order.append(key)
            continue
        current = selected[key]
        if candidate_source_rank(item) < candidate_source_rank(current):
            selected[key] = item
    return [selected[key] for key in order]


def main() -> int:
    now = now_kst()
    seen = load_seen()
    seen_map = seen.setdefault("seen", {})
    requested = os.getenv("KHS_POLICY_DEC31_CORRECTIONS", "false").lower() == "true"
    corrected = document_facts.collect_unseen(seen_map, now, requested=requested)
    if requested:
        # Same lane, pending ledger and receipt finalizer as scheduled delivery.
        write_outputs(corrected, ["- Requested source-verified corrections"], now)
        write_pending_seen(corrected, now)
        print(f"policy_requested_corrections={len(corrected)} expected_unseen="
              f"{sum(document_facts.fingerprint(s) not in seen_map for s in document_facts.SPECS)}")
        return 0
    candidates, source_notes = collect_candidates(now)
    candidates = corrected + candidates
    grid_key = hashlib.sha256(f"policy-event-v1|{GRID_SCALED_EVENT_KEY}".encode("utf-8")).hexdigest()[:16]
    if grid_key not in seen_map and not any(x.get("fingerprint") == grid_key for x in candidates):
        grid_event, grid_note = collect_grid_scaled_official(now)
        source_notes.append("- " + grid_note)
        if grid_event is not None:
            candidates.append(grid_event)
    energy_key = hashlib.sha256(
        b"policy-event-v1|us-energy-dominance-month-proclamation-2026-10-07"
    ).hexdigest()[:16]
    if (
        energy_key not in seen_map
        and not any(x.get("fingerprint") == energy_key for x in candidates)
        and dt.date(2026, 10, 7) <= now.date() <= dt.date(2026, 10, 18)
    ):
        original_url = (
            "https://www.whitehouse.gov/presidential-actions/2026/10/"
            "national-energy-dominance-month-2026/"
        )
        original_html, original_error = fetch_text(original_url, timeout=16)
        if not original_error and original_html:
            detail = extract_article_detail(
                original_html, "National Energy Dominance Month, 2026"
            )
            candidate = {
                "source": "White House proclamations",
                "title": "National Energy Dominance Month, 2026",
                "source_title": str(detail.get("title") or ""),
                "link": original_url,
                "summary": clean_text(str(detail.get("body") or ""))[:24000],
                "source_body": str(detail.get("body") or ""),
                "published_kst": "2026-10-07T00:00:00+09:00",
                "document_type": "Proclamation",
                "presidential_document_type": "Proclamation",
                "body_verified": bool(detail.get("body_verified")),
            }
            verified = classify_item(candidate)
            if verified is not None:
                ensure_explained(verified)
                verified["age_hours"] = item_age_hours(verified, now)
                candidates.append(verified)
                print("energy_month_direct=verified_official_proclamation")
            else:
                print("energy_month_direct=unverified_no_alert")
        else:
            print(f"energy_month_direct=official_fetch_unavailable error={original_error}")
    candidates = dedupe_candidate_fingerprints(candidates)
    grid_pending = any(
        x.get("policy_event_key") == GRID_SCALED_EVENT_KEY
        and x.get("fingerprint") not in seen_map
        for x in candidates
    )
    robotics_pending = any(
        x.get("policy_event_key") == ROBOTICS_232_EVENT_KEY
        and x.get("fingerprint") not in seen_map
        for x in candidates
    )
    # One signed high-impact event, one delivery receipt. A broken unrelated
    # document must not cause the entire mixed-policy bundle to disappear.
    # Other unconfirmed events remain unseen and eligible next scheduled run.
    new_alerts = []
    selected_fingerprints: set[str] = set()
    for item in sorted(candidates, key=lambda x: (
        x.get("policy_event_key") != ROBOTICS_232_EVENT_KEY,
        x.get("fingerprint") != energy_key,
        x["importance"] != "상",
        x.get("age_hours") or 999,
    )):
        if (
            item["importance"] == "하"
            or item["fingerprint"] in seen_map
            or item["fingerprint"] in selected_fingerprints
            or (robotics_pending and item.get("policy_event_key") != ROBOTICS_232_EVENT_KEY)
            or (grid_pending and not robotics_pending and item.get("policy_event_key") != GRID_SCALED_EVENT_KEY)
        ):
            continue
        new_alerts.append(item)
        selected_fingerprints.add(item["fingerprint"])
        if len(new_alerts) >= MAX_ALERTS:
            break
    if robotics_pending:
        print(f"policy_critical_isolated=robotics_section232 pending_other_events={len(candidates)-len(new_alerts)}")
    write_outputs(new_alerts, source_notes, now)
    write_pending_seen(new_alerts, now)
    for item in new_alerts:
        print(
            "policy_selected "
            f"source={item.get('source')!r} title={item.get('title')!r} "
            f"matched={sorted((item.get('matched') or {}).keys())!r}"
        )
    whitehouse_candidates = sum(
        str(item.get("source") or "").lower().startswith("white house")
        for item in candidates
    )
    whitehouse_new = sum(
        str(item.get("source") or "").lower().startswith("white house")
        for item in new_alerts
    )
    whitehouse_seen_filtered = sum(
        str(item.get("source") or "").lower().startswith("white house")
        and item.get("fingerprint") in seen_map
        for item in candidates
    )
    print(
        f"candidates={len(candidates)} new_alerts={len(new_alerts)} "
        f"whitehouse_candidates={whitehouse_candidates} whitehouse_new={whitehouse_new} "
        f"whitehouse_seen_filtered={whitehouse_seen_filtered} seen_state=pending_delivery"
    )
    return 0


def _self_test_doe_grid_dpa_event_model() -> None:
    project = {
        "source": "DOE news",
        "title": "Energy Department Announces Alaska Railbelt Transmission Project to Receive Defense Production Act Funding",
        "link": "https://www.energy.gov/articles/energy-department-announces-alaska-railbelt-transmission-project-receive-defense",
        "summary": (
            "The Alaska Energy Authority Beluga-Healy Transmission Project combines up to $150 million "
            "in DPA funding with $268 million in non-federal funding, planned total investment $418 million, "
            "approximately 223 miles of new transmission line."
        ),
    }
    haystack = " ".join(str(project.get(k) or "") for k in ("title", "summary")).lower()
    assert doe_grid_dpa_event_key(project, haystack) == "us-grid-dpa-beluga-healy-funding-2026-10-05"

    base = {
        "source": "White House presidential memoranda",
        "title": "Presidential Determination Pursuant to Section 303 of the Defense Production Act",
        "link": "https://www.whitehouse.gov/presidential-actions/2026/04/presidential-determination-pursuant-to-section-303-of-the-defense-production-act-of-1950-as-amended-on-grid-infrastructure-equipment-and-supply-chain-capacity/",
        "summary": "Section 303 grid infrastructure transformers transmission lines conductors substations high-voltage circuit breakers capacitor banks electrical core steel.",
    }
    base_haystack = " ".join(str(base.get(k) or "") for k in ("title", "summary")).lower()
    assert doe_grid_dpa_event_key(base, base_haystack) == "us-grid-dpa-section303-base-2026-04-20"



def _self_test_robotics_232_proclamation() -> None:
    assert ROBOTICS_232_EVENT_KEY == "us-section232-robotics-machinery-proclamation-2026-10-28"
    sample = (
        "The Department of Commerce Section 232 investigation finds imports of robotics and industrial machinery "
        "threaten national security. The Secretary of Commerce and USTR shall conduct negotiations. "
        "Within 180 days submit a report to the President. Future tariffs, quotas, and fees are options."
    )
    original = {
        "source": "White House proclamations",
        "title": "ADJUSTING IMPORTS OF ROBOTICS, INDUSTRIAL MACHINERY, AND THEIR PARTS AND COMPONENTS INTO THE UNITED STATES",
        "link": ROBOTICS_232_PROCLAMATION_URL,
        "source_body": sample,
        "body_verified": True,
        "document_type": "Proclamation",
        "published_kst": "2026-10-29T00:00:00+09:00",
    }
    fact = dict(original)
    fact.update({
        "source": "White House fact sheets",
        "title": "Fact Sheet: President Donald J. Trump Adjusts Imports of Robotics, Industrial Machinery, and their Parts and Components into the United States",
        "link": "https://www.whitehouse.gov/fact-sheets/2026/10/fact-sheet-president-donald-j-trump-adjusts-imports-of-robotics-industrial-machinery-and-their-parts-and-components-into-the-united-states/",
        "document_type": "Fact Sheet",
    })
    a, b = classify_item(original), classify_item(fact)
    assert a and b and a["fingerprint"] == b["fingerprint"]
    assert a["policy_event_key"] == ROBOTICS_232_EVENT_KEY
    assert a["signing_date"] == "2026-10-28"
    assert a["policy_timeline"][-1]["date"] == "2027-04-26"
    assert "즉시 확정하지" in a["policy_plain_summary"]
    assert len(dedupe_candidate_fingerprints([b, a])) == 1
    assert dedupe_candidate_fingerprints([b, a])[0]["source"] == "White House proclamations"
    assert classify_item(dict(original, body_verified=False)) is None
    assert not is_robotics_section232_presidential_action(dict(original, source_body="Unrelated robotics article"))
    assert not is_robotics_section232_presidential_action(dict(original, source="Federal Register FCC"))
    print("us_robotics_232_policy_profile=passed")


def _self_test_energy_month_proclamation() -> None:
    url = (
        "https://www.whitehouse.gov/presidential-actions/2026/10/"
        "national-energy-dominance-month-2026/"
    )
    body = (
        "BY THE PRESIDENT OF THE UNITED STATES OF AMERICA. A PROCLAMATION. "
        "We approve over 6,000 drilling permits, over $1 billion in coal, "
        "over 100 coal plants, and Venezuela's 65 billion barrels. "
        "On March 4, 2026, we arranged for the Ratepayer Protection Pledge. "
        "I do hereby proclaim October 2026 as National Energy Dominance Month. "
        "I sign this seventh day of October."
    )
    fixture = {
        "source": "White House proclamations",
        "title": "National Energy Dominance Month, 2026",
        "link": url, "source_body": body, "summary": body,
        "body_verified": True, "document_type": "Proclamation",
        "published_kst": "2026-10-07T00:00:00+09:00",
    }
    result = classify_item(fixture)
    assert result and result["importance"] == "상"
    assert result["document_type"] == "Proclamation"
    assert len(result["policy_timeline"]) == 7
    assert "새로운 세출 승인" in result["policy_plain_summary"]
    assert result["fingerprint"] == classify_item(dict(fixture))["fingerprint"]
    bad = dict(fixture, body_verified=False)
    assert classify_item(bad) is None
    wrong_date = dict(fixture, source_body=body.replace("seventh day of October", "another date"))
    assert classify_item(wrong_date) is None
    previous = dict(fixture, title="National Energy Dominance Month, 2025")
    previous["link"] = url.replace("/2026/10/", "/2025/10/").replace("-2026/", "-2025/")
    assert not is_energy_dominance_month_proclamation(previous)
    print("energy_month_proclamation_classification=passed")


if __name__ == "__main__":
    _self_test_doe_grid_dpa_event_model()
    _self_test_energy_month_proclamation()
    _self_test_robotics_232_proclamation()
    raise SystemExit(main())
