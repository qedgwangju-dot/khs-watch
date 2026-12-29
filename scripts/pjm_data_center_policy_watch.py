#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

OUT = Path("out")
STATE = Path("data/pjm_data_center_policy_state.json")
ALERT = OUT / "pjm_data_center_policy_alert.txt"
PENDING = OUT / "pjm_data_center_policy_pending_state.json"
STATUS = OUT / "pjm_data_center_policy_status.md"
GRID_ALERT = OUT / "us_grid_emergency_alert.txt"

PJM_HOME = "https://www.pjm.com/"
PJM_RBP = "https://www.pjm.com/committees-and-groups/cifp-rbp"
PJM_BASELINE = "https://insidelines.pjm.com/pjm-reliability-backstop-proposal-outlines-steps-to-secure-new-supply-and-maintain-reliability/"
FERC_DECISIONS = "https://www.ferc.gov/news-events/news/decisions-notices"
FR_API = "https://www.federalregister.gov/api/v1/documents.json"

DOCKETS = ("ER26-3380", "ER26-3515")
KEYWORDS = (
    "reliability backstop", "rbp", "interim resource adequacy", "iras",
    "large load", "data center", "data centre", "elcc",
    "bring your own new capacity", "byonc", "resource adequacy",
    "capacity shortfall", "backstop procurement",
)
NEWS_QUERIES = (
    'PJM "Reliability Backstop Procurement"',
    'PJM "Interim Resource Adequacy Service"',
    'PJM data center large load FERC',
)
TRUSTED_NEWS_DOMAINS = (
    "pjm.com", "ferc.gov", "reuters.com", "energy-storage.news",
    "utilitydive.com", "rtoinsider.com", "publicpower.org",
    "federalregister.gov", "govinfo.gov",
)
HEADERS = {"User-Agent": "khs-watch/1.0 (+https://github.com/qedgwangju-dot/khs-watch)"}
FORMAT_VERSION = 2
NEWS_ALERT_MAX_AGE_DAYS = 7
SEEN_ID_LIMIT = 5000
PJM_SOURCE_ERRORS: list[str] = []


def fetch(url: str, timeout: int = 35):
    r = requests.get(url, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    return r


def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def normalize(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def absurl(base: str, href: str) -> str:
    return urllib.parse.urljoin(base, href or "")


def sig(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:20]


def relevant(text: str) -> bool:
    low = (text or "").lower()
    return any(k in low for k in KEYWORDS) or any(d.lower() in low for d in DOCKETS)


def h(text) -> str:
    return html.escape(str(text), quote=True)


def a(label: str, url: str) -> str:
    return f'<a href="{h(url)}">{h(label)}</a>'


def fx_rate(old=None):
    sources = [
        ("https://open.er-api.com/v6/latest/USD", lambda d: d["rates"]["KRW"], "ER-API"),
        ("https://api.frankfurter.app/latest?from=USD&to=KRW", lambda d: d["rates"]["KRW"], "Frankfurter"),
    ]
    for url, parser, name in sources:
        try:
            v = float(parser(fetch(url, 20).json()))
            if 500 < v < 3000:
                return v, name
        except Exception:
            pass
    if old:
        return float(old), "직전 저장값"
    return None, "조회 실패"


def krw_from_usd(usd: float, fx: float | None) -> str:
    if not fx:
        return "원화 환산 확인 불가"
    eok = round(usd * fx / 100_000_000)
    jo, rem = divmod(eok, 10000)
    if jo and rem:
        return f"약 {jo:,}조 {rem:,}억원"
    if jo:
        return f"약 {jo:,}조원"
    return f"약 {rem:,}억원"


def krw_unit(usd: float, fx: float | None, suffix: str) -> str:
    if not fx:
        return "원화 환산 확인 불가"
    return f"약 {usd * fx:,.0f}원/{suffix}"


def usd_korean(usd: float) -> str:
    # Exact dollar amount in Korean-readable units, with $B for identification.
    eok_usd = round(usd / 100_000_000)
    jo, rem_eok = divmod(eok_usd, 10000)
    if jo:
        korean = f"{jo:,}조 {rem_eok:,}억달러" if rem_eok else f"{jo:,}조달러"
    else:
        korean = f"{eok_usd:,}억달러"
    return f"{korean} (${usd/1e9:,.3f}B)"


def parse_baseline():
    text = normalize(BeautifulSoup(fetch(PJM_BASELINE).text, "html.parser").get_text(" "))
    target = None
    price = None
    years = None
    start_date = None
    m = re.search(r"([0-9,]+)\s*MW shortfall", text, re.I)
    if m:
        target = int(m.group(1).replace(",", ""))
    m = re.search(r"\$([0-9,]+)\s*/\s*MW-day", text, re.I)
    if m:
        price = float(m.group(1).replace(",", ""))
    m = re.search(r"terms of up to\s+(\d+)\s+years", text, re.I)
    if m:
        years = int(m.group(1))
    if re.search(r"Sept\.\s*30,\s*2026", text, re.I):
        start_date = "2026-09-30"
    return {
        "target_mw": target,
        "max_price_usd_mw_day": price,
        "max_years": years,
        "planned_start": start_date,
    }


def is_group_navigation(url: str) -> bool:
    # Group indexes are discovery locations, not dated decisions or filings.
    p = urllib.parse.urlsplit(url)
    host = (p.hostname or "").lower()
    path = urllib.parse.unquote(p.path).lower().rstrip("/")
    if host == "pjm.com" or host.endswith(".pjm.com"):
        if path.startswith("/forms/registration/") or path.endswith("/meeting registration.aspx"):
            return True
    return (host == "pjm.com" or host.endswith(".pjm.com")) and bool(re.fullmatch(
        r"/committees-and-groups/(?:closed-groups|workshops|task-forces|committees|subcommittees)/[^/]+(?:\.aspx)?", path
    )) and not p.query

def collect_pjm_page(url: str, label: str):
    soup = BeautifulSoup(fetch(url).text, "html.parser")
    items = []
    seen_url_title = set()

    # Only evaluate the anchor itself. Using a large parent container can make
    # hundreds of unrelated links look relevant when one keyword occurs nearby.
    for link in soup.find_all("a"):
        text = normalize(link.get_text(" "))
        href = absurl(url, link.get("href"))
        if not text or not href.startswith("http") or is_group_navigation(href):
            continue
        blob = f"{text} {href}"
        if not relevant(blob) or not policy_news_is_material(text):
            continue
        # Bare agenda/meeting administration is not a new policy decision.
        # Explicit updated proposals or decisions remain eligible.
        if re.fullmatch(r"(?:meeting\s+)?(?:agenda(?:\s*[-–]\s*updated)?|minutes|attendance|registration)(?:\s*[-–]?\s*(?:pdf|docx?|xls[x]?))*",text,re.I):
            continue
        key = (text.lower(), href)
        if key in seen_url_title:
            continue
        seen_url_title.add(key)
        items.append({
            "id": sig(label, text, href),
            "source": label,
            "title": text[:240],
            "url": href,
            "official": True,
        })

    # Capture docket mentions that are not linked directly.
    body = normalize(soup.get_text(" "))
    for docket in DOCKETS:
        for match in re.finditer(re.escape(docket), body, re.I):
            frag = body[max(0, match.start() - 120):match.end() + 260]
            items.append({
                "id": sig(label, docket, frag),
                "source": label,
                "title": frag[:360],
                "url": url,
                "official": True,
            })

    return list({x["id"]: x for x in items}.values())


def dated_pjm_document(url):
    p=urllib.parse.urlsplit(url)
    host=(p.hostname or "").lower()
    path=urllib.parse.unquote(p.path).lower()
    if not (host=="pjm.com" or host.endswith(".pjm.com")): return None
    match=re.search(r"/documents/ferc/(filings|orders)/20\d{2}/(20\d{6})[-_][^/]+\.pdf$",path)
    if not match: return None
    try: day=dt.datetime.strptime(match.group(2),"%Y%m%d").date()
    except ValueError: return None
    return (path,day,match.group(1))

def collect_pjm_library():
    """Official operator index, not a substitute for a FERC final decision.
    Only recent, dated, tracked-docket filing/order documents are selected."""
    label="PJM 공식 문서목록"
    url="https://www.pjm.com/library"
    soup=BeautifulSoup(fetch(url,20).text,"html.parser")
    now=dt.datetime.now(dt.timezone.utc).date()
    out=[]
    for a_tag in soup.find_all("a",href=True):
        href=absurl(url,a_tag["href"])
        title=normalize(a_tag.get_text(" "))
        info=dated_pjm_document(href)
        if not info or not any(d.lower() in (title+" "+href).lower() for d in DOCKETS):
            continue
        path,day,kind=info
        if not (now-dt.timedelta(days=7)<=day<=now): continue
        stage="PJM/FERC 제출 문서" if kind=="filings" else "FERC 결정 문서 목록"
        out.append({"id":sig(label,title,href),"source":label,
            "title":f"{day.isoformat()} {title} · {stage} (공식 목록 확인·본문 검토 필요)",
            "url":href,"official":True,"raw_title":title,"published_utc":day.isoformat()})
    if not any(dated_pjm_document(absurl(url,a_tag["href"])) for a_tag in soup.find_all("a",href=True)):
        PJM_SOURCE_ERRORS.append("PJM 공식 문서목록: 날짜가 확인되는 문서 링크 추출 실패")
    return out

def coalesce_documents(items,old_ids):
    """Stable document identity across page/title variants, while respecting
    previous source-specific keys. Never mark a newly discovered doc delivered."""
    groups={}; others=[]
    for row in items:
        info=dated_pjm_document(row.get("url","")) if row.get("official") else None
        if not info:
            others.append(row); continue
        path,day,kind=info
        groups.setdefault(path,[]).append(row)
    for path,rows in groups.items():
        key=sig("PJM official dated document",path)
        aliases={key}
        for row in rows:
            aliases.add(row["id"])
            title=row.get("raw_title") or row["title"]
            for label in ("PJM 최신 공시·명령","PJM RBP 공식 페이지","FERC 결정·명령","PJM 공식 문서목록"):
                aliases.add(sig(label,title,row["url"]))
        # Prefer a substantive source title, not a menu label. Retain all
        # legacy IDs so migrating keys cannot replay a known delivered document.
        selected=max(rows,key=lambda r:(r.get("source")=="PJM 공식 문서목록",len(r["title"])))
        selected={**selected,"id":key,"delivery_aliases":sorted(aliases),
                  "previously_seen":bool(aliases & old_ids)}
        others.append(selected)
    return others

def collect_federal_register():
    out = []
    for docket in DOCKETS:
        params = {"per_page": 20, "order": "newest", "conditions[term]": docket}
        try:
            data = fetch(FR_API + "?" + urllib.parse.urlencode(params), 30).json()
            for row in data.get("results", []):
                try:
                    published_day = dt.date.fromisoformat(str(row.get("publication_date") or ""))
                except ValueError:
                    PJM_SOURCE_ERRORS.append(f"연방관보 {docket}: 공표일 미확인")
                    continue
                # Keep official filings recoverable after an outage. Only suppress
                # pre-installation history for the newly added November dockets.
                if published_day > dt.datetime.now(dt.timezone.utc).date():
                    continue
                if docket.startswith("ER27-") and published_day < dt.date(2026, 11, 23):
                    continue
                title = normalize(
                    f"{row.get('publication_date', '')} {row.get('title', '')} {row.get('abstract', '')}"
                )
                url = row.get("html_url") or row.get("pdf_url") or "https://www.federalregister.gov/"
                if docket.lower() in title.lower() or relevant(title):
                    out.append({
                        "id": sig("Federal Register", docket, row.get("document_number", ""), title),
                        "source": "Federal Register",
                        "title": title[:420],
                        "url": url,
                        "official": True,
                    })
        except Exception as exc:
            PJM_SOURCE_ERRORS.append(f"연방관보 {docket}: {type(exc).__name__}")
    return list({x["id"]: x for x in out}.values())


def policy_news_is_material(title: str) -> bool:
    """Suppress headline-only routine discussions, not actual proposals or orders."""
    low = normalize(html.unescape(title)).casefold()
    discussion = bool(re.search(r"\b(?:discuss(?:es|ed|ion|ions)?|dialogue|dialog|priorities|feedback|workshop|webinar|training|education session|meeting recap)\b", low))
    action = bool(re.search(
        r"\b(?:file[sd]?|filing|submit(?:s|ted)?|approv(?:e[sd]?|al)|reject(?:s|ed|ion)?|adopt(?:s|ed|ion)?|"
        r"vote[sd]?|order(?:s|ed)?|direct(?:s|ed|ive)?|rule(?:s|making)?|amend(?:s|ed|ment)?|"
        r"propos(?:e[sd]?|al)|award(?:s|ed)?|clear(?:s|ed|ing)?|"
        r"delay(?:s|ed)?|postpon(?:e[sd]?|ement)|complaint|waiver|withdraw(?:s|n|al)?|"
        r"deadline|effective|cancel(?:s|led|ed)?|procures?|secures?)\b", low
    ))
    numeric = bool(re.search(r"\b\d[\d,.]*\s*(?:mw|gw|mw-day|%)\b", low))
    if discussion and not (action or numeric):
        return False
    return True


def policy_news_regression() -> None:
    assert not policy_news_is_material("PJM Stakeholders, Board Discuss Resource Adequacy Priorities - RTO Insider")
    assert not policy_news_is_material("PJM stakeholder feedback and board discussion on resource adequacy")
    assert policy_news_is_material("PJM Board approves new resource adequacy rules after discussion")
    assert policy_news_is_material("PJM files revised reliability backstop procurement at FERC")
    assert policy_news_is_material("Consumer advocates file complaint seeking postponement of PJM capacity auction")
    assert policy_news_is_material("PJM proposes Fast Energization process for large loads")
    for path in ("closed-groups/llaw", "closed-groups/rbpw", "closed-groups/rastf", "workshops/rbpw"):
        assert is_group_navigation("https://www.pjm.com/committees-and-groups/" + path)
    assert not is_group_navigation("https://www.pjm.com/-/media/DotCom/committees-groups/workshops/20261229-rbp-order.pdf")
    assert not is_group_navigation("https://www.pjm.com/committees-and-groups/issue-tracking/issue-tracking-details.aspx?Issue=example")
    registration="https://www.pjm.com/forms/registration/Meeting%20Registration.aspx?ID=%7B55b90112-b552-4e36-ab8d-bc62ae6fdc0c%7D"
    assert is_group_navigation(registration)
    assert not policy_news_is_material("Interim Resource Adequacy Service (IRAS) Workshop")
    assert policy_news_is_material("Interim Resource Adequacy Service Updated Proposal - Presentation")
    from types import SimpleNamespace
    from unittest.mock import patch
    source='<a href="'+registration+'">Interim Resource Adequacy Service (IRAS) Workshop</a>'
    source+='<a href="/-media/iras-agenda.pdf">Agenda PDF</a>'
    source+='<a href="/-media/iras-updated-proposal.pdf">Interim Resource Adequacy Service Updated Proposal - Presentation</a>'
    with patch.dict(globals(),{"fetch":lambda *args:SimpleNamespace(text=source)}):
        selected=collect_pjm_page(PJM_RBP,"fixture")
        assert len(selected)==1 and "Updated Proposal" in selected[0]["title"]
    href="https://www.pjm.com/-/media/DotCom/documents/ferc/filings/2026/20261222-er27-454-000.pdf"
    a={"id":sig("PJM 최신 공시·명령","Docket No. ER27-454-000 PDF",href),"source":"PJM 최신 공시·명령","title":"Docket No. ER27-454-000 PDF","url":href,"official":True}
    b=dict(a,id="fixture-other",source="PJM 공식 문서목록",raw_title=a["title"])
    assert len(coalesce_documents([a,b],set()))==1
    assert coalesce_documents([b],{a["id"]})[0]["previously_seen"]
    assert not coalesce_documents([a,b],set())[0]["previously_seen"]
    print("pjm_registration_noise_and_material_proposal_regression=passed")


def collect_google_news():
    out = []
    for query in NEWS_QUERIES:
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
            {"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"}
        )
        try:
            root = ET.fromstring(fetch(url, 30).content)
            for item in root.findall("./channel/item")[:15]:
                title = normalize(item.findtext("title") or "")
                link = normalize(item.findtext("link") or "")
                pub = normalize(item.findtext("pubDate") or "")
                if pub:
                    try:
                        published = parsedate_to_datetime(pub)
                        if published.tzinfo is None:
                            published = published.replace(tzinfo=dt.timezone.utc)
                        age = dt.datetime.now(dt.timezone.utc) - published.astimezone(dt.timezone.utc)
                        if age > dt.timedelta(days=NEWS_ALERT_MAX_AGE_DAYS) or age < -dt.timedelta(hours=2):
                            continue
                    except Exception:
                        # If Google emits an unparsable date, do not promote it
                        # to a "new" event through this feed.
                        continue
                else:
                    continue
                source_el = item.find("source")
                source = normalize(source_el.text if source_el is not None else "")
                source_url = normalize(source_el.attrib.get("url", "") if source_el is not None else "")
                domain = urllib.parse.urlparse(source_url).netloc.lower()
                if not any(domain == d or domain.endswith("." + d) for d in TRUSTED_NEWS_DOMAINS):
                    continue
                if not relevant(title + " " + source) or not policy_news_is_material(title):
                    continue
                out.append({
                    "id": sig("News", title, link),
                    "source": source or domain,
                    "title": title[:320],
                    "url": link,
                    "published_utc": published.astimezone(dt.timezone.utc).date().isoformat(),
                    # RSS headline/source label is discovery, not direct official text verification.
                    "official": False,
                })
        except Exception as exc:
            PJM_SOURCE_ERRORS.append(f"뉴스 RSS [{query}]: {type(exc).__name__}")
    return list({x["id"]: x for x in out}.values())


def event_priority(item):
    low = item["title"].lower()
    if any(k in low for k in (
        "order", "approved", "accept", "reject", "denied", "effective",
        "award", "selected", "procurement result", "ferc",
    )):
        return 0
    if any(d.lower() in low for d in DOCKETS):
        return 1
    if any(k in low for k in (
        "elcc", "participant", "training", "manual", "rfi", "rfp",
        "large load", "data center", "data centre",
    )):
        return 2
    return 3


def source_short(source: str) -> str:
    s = source.lower()
    if "pjm" in s:
        return "PJM"
    if "federal register" in s:
        return "Federal Register"
    if "utility dive" in s:
        return "Utility Dive"
    if "rto" in s:
        return "RTO Insider"
    if "reuters" in s:
        return "Reuters"
    if "energy-storage" in s:
        return "Energy-Storage.News"
    if "public power" in s:
        return "Public Power"
    return source[:40]


def concise_title(title: str, max_len: int = 150) -> str:
    text = normalize(title)
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


OUT.mkdir(exist_ok=True)
for p in (ALERT, PENDING, STATUS, GRID_ALERT):
    if p.exists():
        p.unlink()

policy_news_regression()
old = load_state()
fx, fx_source = fx_rate(old.get("last_fx_krw_per_usd"))
if fx is None:
    raise SystemExit("KRW exchange rate unavailable; refusing to create a monetary alert without KRW")
fx_checked = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

baseline = parse_baseline()
items = []
errors = PJM_SOURCE_ERRORS
for url, label in (
    (PJM_HOME, "PJM 최신 공시·명령"),
    (PJM_RBP, "PJM RBP 공식 페이지"),
):
    try:
        items += collect_pjm_page(url, label)
    except Exception as exc:
        errors.append(f"{label}: {type(exc).__name__}")
try:
    items += collect_pjm_library()
except Exception as exc:
    errors.append(f"PJM 공식 문서목록: {type(exc).__name__}")
try:
    items += collect_federal_register()
except Exception as exc:
    errors.append(f"Federal Register: {type(exc).__name__}")
try:
    items += collect_google_news()
except Exception as exc:
    errors.append(f"News: {type(exc).__name__}")

items = list({x["id"]: x for x in items}.values())
items.sort(key=lambda x: (event_priority(x), 0 if x.get("official") else 1, x["source"], x["title"]))
old_seen = list(old.get("seen_ids", []))
old_ids = set(old_seen)
items = coalesce_documents(items,old_ids)
new_items = [x for x in items if x["id"] not in old_ids and not x.get("previously_seen")]
baseline_run = not old.get("initialized")
format_upgrade = int(old.get("format_version", 0) or 0) < FORMAT_VERSION

# The existing grid-emergency alert now has its own execution and receipt ledger.
# Preserve historical keys here, but never collect or send that alert twice.
grid_seen = list(old.get("grid_emergency_seen_ids", []))
grid_errors = list(old.get("grid_emergency_source_errors", []))

changes = []
for key, label in (
    ("target_mw", "RBP 목표 부족분"),
    ("max_price_usd_mw_day", "RBP 최대 지급의향가격"),
    ("max_years", "최대 계약기간"),
    ("planned_start", "RBP 개시 목표일"),
):
    old_v = old.get("baseline", {}).get(key)
    new_v = baseline.get(key)
    if (key == "hr9340_stage" and old_v == "하원 통과·상원 절차 대기"
            and new_v == "하원 통과·9월30일 상원 절차표결 57대43 부결·심의동의 철회"):
        # Correct historical context without generating a synthetic new bill event.
        continue
    if old_v is not None and new_v is not None and old_v != new_v:
        changes.append((label, old_v, new_v))

# Every selected material item is rendered. The existing Telegram sender
# splits long messages; never silently acknowledge invisible items.
should_alert = baseline_run or format_upgrade or bool(changes) or bool(new_items)

seen = list(dict.fromkeys(old_seen + [key for x in items for key in (x.get("delivery_aliases") or [x["id"]])]))[-SEEN_ID_LIMIT:]
pending = {
    "initialized": True,
    "format_version": FORMAT_VERSION,
    "baseline": baseline,
    "seen_ids": seen,
    "last_fx_krw_per_usd": fx,
    "fx_source": fx_source,
    "fx_checked_utc": fx_checked,
    "updated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    "source_errors": errors,
    "grid_emergency_initialized": True,
    "grid_emergency_seen_ids": grid_seen,
    "grid_emergency_source_errors": grid_errors,
}
PENDING.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

if should_alert:
    target = baseline.get("target_mw")
    price = baseline.get("max_price_usd_mw_day")
    years = baseline.get("max_years")
    annual_usd = target * price * 365 if target and price else None
    total_usd = annual_usd * years if annual_usd and years else None

    if baseline_run:
        title = "✅ PJM 데이터센터 전력정책 감시 연결 완료"
    elif format_upgrade and not changes and not new_items:
        title = "✅ PJM 데이터센터 전력정책 알림 표시방식 업그레이드 완료"
    else:
        title = "🚨 PJM 데이터센터 전력정책 변화"

    msg = [f"<b>{h(title)}</b>", ""]

    msg += ["<b>📌 현재 공식 기준</b>"]
    if target:
        msg.append(f"• 신뢰도 부족분  <b>{target:,}MW</b>")
    if price:
        msg.append(
            f"• RBP 최대가격  <b>${price:,.0f}/MW-day</b> = <b>{h(krw_unit(price, fx, 'MW-day'))}</b>"
        )
    if years:
        msg.append(f"• 최대 계약기간  <b>{years}년</b>")
    if baseline.get("planned_start"):
        msg.append(f"• 개시 목표  <b>{h(baseline['planned_start'])}</b> · FERC 승인 전제")

    if annual_usd or total_usd:
        msg += ["", "<b>💰 비용 감각</b>"]
    if annual_usd:
        msg.append(
            f"• 1년 단순상단  <b>{h(usd_korean(annual_usd))}</b> = <b>{h(krw_from_usd(annual_usd, fx))}</b>"
        )
    if total_usd:
        msg.append(
            f"• {years}년 단순상단  <b>{h(usd_korean(total_usd))}</b> = <b>{h(krw_from_usd(total_usd, fx))}</b>"
        )
        msg.append("• <i>실제 낙찰가격·목표MW·계약기간은 달라질 수 있어 확정비용이 아닙니다.</i>")

    if changes:
        msg += ["", "<b>🔄 숫자 변경</b>"]
        for label, old_v, new_v in changes:
            msg.append(f"• {h(label)}  <b>{h(old_v)} → {h(new_v)}</b>")

    if new_items:
        official_count = sum(1 for x in new_items if x.get("official"))
        news_count = len(new_items) - official_count
        msg += ["", "<b>🆕 신규 확인</b>"]
        msg.append(
            f"• 새 자료 <b>{len(new_items)}건</b> · 공식 <b>{official_count}건</b> · 신뢰보도 <b>{news_count}건</b>"
        )
        shown = new_items
        for x in shown:
            src = source_short(x["source"])
            title_text = normalize(x["title"])
            if x.get("published_utc"):
                title_text = f"{title_text} (보도일 {x['published_utc']} UTC)"
            badge = "공식" if x.get("official") else "보도"
            msg.append(
                f"• <b>[{h(badge)}] {h(src)}</b> · {h(title_text)}  {a('원문', x['url'])}"
            )
        if len(new_items) > len(shown):
            msg.append(
                f"• 나머지 <b>{len(new_items)-len(shown)}건</b>은 중복방지용 상태에 저장하고 다음 변화 판정에 반영합니다."
            )
    elif baseline_run or format_upgrade:
        msg += [
            "",
            "<b>👀 감시 범위</b>",
            "• FERC/PJM RBP·IRAS 승인·반려·발효일",
            "• 9월 30일 RBP 개시 여부와 일정 변경",
            "• 실제 목표MW → 낙찰MW → 낙찰가격 → 계약기간",
            "• BESS·가스·원전·청정에너지 낙찰 기술과 사업자",
            "• BESS ELCC·대형부하 등록·BYONC·비상 감축 규칙",
            "• 데이터센터 비용부담·송전/변전 비용 사회화 변화",
        ]

    msg += [
        "",
        "<b>📊 투자 해석</b>",
        "• <b>가장 먼저 볼 숫자:</b> 부족분 MW → 실제 RBP 목표MW → 낙찰MW → 상업운전 MW",
        "• BESS는 빠른 건설·입지 유연성이 장점이지만 <b>6,831MW 전부를 배터리 수주로 보지 않습니다.</b>",
        "• 발전원과 대형부하의 위치가 다르면 송전·변전 증설비가 별도 병목이 될 수 있습니다.",
        "",
        "<b>💱 환율</b>",
        f"• <b>1달러 = {fx:,.2f}원</b> · {h(fx_source)} · {h(fx_checked)} UTC",
        "• 외화 금액은 전부 같은 환율로 원화 환산합니다.",
        "",
        "<b>🔗 공식 원문</b>",
        f"• {a('PJM RBP 원문', PJM_RBP)}",
        f"• {a('PJM 기준 설명', PJM_BASELINE)}",
        f"• {a('FERC Decisions', FERC_DECISIONS)}",
    ]

    # Preserve every selected source; the existing sender performs line-safe splitting.
    text = "\n".join(msg)
    if new_items and any(h(x["url"]) not in text for x in new_items):
        raise RuntimeError("PJM material source row missing before Telegram preparation")
    if any(len(line) > 3000 for line in msg):
        raise RuntimeError("PJM source line exceeds safe Telegram split length")

    ALERT.write_text(text + "\n", encoding="utf-8")

STATUS.write_text(
    "# PJM 데이터센터 전력정책 감시\n\n"
    f"- 형식 버전: **{FORMAT_VERSION}**\n"
    f"- RBP 기준 부족분: **{baseline.get('target_mw')} MW**\n"
    f"- 최대가격: **${baseline.get('max_price_usd_mw_day')}/MW-day**\n"
    f"- 최대 계약기간: **{baseline.get('max_years')}년**\n"
    f"- 개시 목표: **{baseline.get('planned_start')}**\n"
    f"- 현재 신규 자료: **{len(new_items)}건**\n"
    f"- 숫자 변경: **{len(changes)}건**\n"
    f"- 알림: **{'예' if should_alert else '아니오'}**\n"
    f"- 원천 오류: **{'; '.join(errors) if errors else '없음'}**\n"
    "- PJM·DOE 비상운영: 기존 알림의 독립 실행 경로에서 조회·전송·상태 확인\n",
    encoding="utf-8",
)
print(
    f"pjm_policy format={FORMAT_VERSION} baseline={baseline} "
    f"new_items={len(new_items)} changes={len(changes)} format_upgrade={format_upgrade} "
    f"grid_emergency=delegated alert={should_alert}"
)
