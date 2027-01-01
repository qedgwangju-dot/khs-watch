from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor

import intismeran_program_guard as clinical_guard

KST = ZoneInfo("Asia/Seoul")
UTC = dt.timezone.utc
UA = "Mozilla/5.0 (compatible; IntismeranQlexWatch/1.1)"
STATE = Path("data/intismeran_qlex_watch_state.json")
OUT = Path("out")
PENDING = OUT / "intismeran_qlex_watch_state_pending.json"
ALERT = OUT / "intismeran_qlex_alert.md"
STATUS = OUT / "intismeran_qlex_status.md"
NEWS_MAX_AGE_DAYS = 10

QUERIES = [
    '"INTerpath-001" intismeran RFS DMFS',
    '"INTerpath-001" phase 3 topline',
    '"INTerpath-001" hazard ratio',
    '"intismeran autogene" FDA submission melanoma',
    '"mRNA-4157" FDA submission melanoma',
    '"intismeran" FDA approval KEYTRUDA',
    '"INTerpath-014" pembrolizumab berahyaluronidase',
    '"INTerpath-014" KEYTRUDA QLEX',
    '"인티스메란" 3상 흑색종',
    '"INTerpath-001" FDA',
    '"INTerpath-005" (interim OR results OR threshold OR expansion)',
    '"Merck" "Moderna" (bladder OR urothelial) (vaccine OR intismeran OR shot)',
    '(intismeran OR V940 OR mRNA-4157) (renal OR kidney OR bladder OR urothelial) (interim OR results OR threshold)',
    '(intismeran OR V940) (lung OR melanoma OR bladder OR kidney) (phase 2 OR phase 3 OR enrollment OR data)',
    'site:merck.com/news/ (intismeran OR INTerpath) (results OR interim OR expansion OR trial)',
    'site:modernatx.com (intismeran OR INTerpath) (results OR interim OR expansion OR trial)',
    '인티스메란 (방광암 OR 신장암 OR 폐암) (임상 OR 중간 OR 결과)',
]

OFFICIAL_DOMAINS = ("merck.com", "modernatx.com", "investors.modernatx.com", "clinicaltrials.gov", "fda.gov")
TRIGGER_TERMS = (
    "interpath-001", "intismeran", "mrna-4157", "v940",
    "interpath-014", "nct05933577", "nct07513376",
    *("interpath-" + code for code in clinical_guard.TRIAL_IDS),
    *(nct.lower() for nct in clinical_guard.TRIAL_IDS.values()),
)
MATERIAL_TERMS = (
    "phase 3", "3상", "topline", "rfs", "dmfs", "overall survival", "os ",
    "hazard ratio", "hr=", "hr ", "met primary", "met the primary", "primary endpoint",
    "fda", "submission", "filed", "filing", "accepted", "pdufa", "approval", "approved",
    "regulatory", "sbla", "bla", "supplemental biologics license",
    "subcutaneous", "berahyaluronidase", "keytruda qlex", "피하주사", "허가",
    "phase 2", "2상", "interim", "disease-free survival", "dfs", "threshold",
    "program expansion", "clinical program", "중간 평가", "무질병생존", "최종 결과",
    "enrollment", "first patient", "trial results", "모집", "환자 등록",
)


@dataclass
class Item:
    source: str
    title: str
    url: str
    published: str = ""
    text: str = ""

    @property
    def full(self) -> str:
        return f"{self.title} {self.text}".strip()

    @property
    def canonical(self) -> str:
        return canonicalize_url(self.url)

    @property
    def key(self) -> str:
        day = ""
        stamp = parse_published(self.published)
        if stamp:
            day = stamp.date().isoformat()
        return digest(f"{normalize(self.title)}|{day}|{self.canonical}")

    @property
    def semantic_key(self) -> str:
        nums = "|".join(metric_tokens(self.full))
        return digest(f"{normalize(self.title)}|{nums}")


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]


def normalize(value: str) -> str:
    value = html.unescape(value).lower()
    value = re.sub(r"[^0-9a-z가-힣]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def canonicalize_url(url: str) -> str:
    try:
        p = urllib.parse.urlparse(html.unescape(url))
        host = p.netloc.lower()
        if host.endswith("bing.com") and p.path.endswith("/news/apiclick.aspx"):
            target = urllib.parse.parse_qs(p.query).get("url", [""])[0]
            if target.startswith(("http://", "https://")):
                return canonicalize_url(target)
        q = [
            (k, v) for k, v in urllib.parse.parse_qsl(p.query)
            if not k.lower().startswith("utm_") and k.lower() not in {"ocid", "ref", "source"}
        ]
        return urllib.parse.urlunparse((p.scheme.lower(), host, p.path.rstrip("/"), "", urllib.parse.urlencode(q), ""))
    except Exception:
        return url


def parse_published(value: str) -> dt.datetime | None:
    if not value:
        return None
    try:
        try:
            stamp = parsedate_to_datetime(value)
        except (ValueError, TypeError):
            stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        return stamp.astimezone(UTC)
    except Exception:
        return None


def fetch(url: str, timeout: int = 25) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9,ko;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        enc = r.headers.get_content_charset() or "utf-8"
    return raw.decode(enc, errors="replace")


def strip_html(value: str) -> str:
    value = re.sub(r"(?is)<script.*?</script>|<style.*?</style>", " ", value)
    value = re.sub(r"(?s)<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def fetch_news_xml(url: str) -> str:
    """One bounded retry for transient read failures, never for denied access.
    Respect Retry-After; a long/invalid delay remains a real source failure.
    No POST or shared network policy is touched.
    """
    import time
    import urllib.error
    import ssl
    try:
        return fetch(url, timeout=8)
    except (urllib.error.URLError, TimeoutError, ConnectionResetError) as exc:
        delay = 0.5
        if isinstance(exc, urllib.error.HTTPError):
            if exc.code not in {408, 425, 429, 500, 502, 503, 504}:
                raise
            header = exc.headers.get("Retry-After") if exc.headers else None
            if exc.code == 429 and not header:
                raise
            if header:
                try:
                    delay = float(header)
                except (ValueError, TypeError):
                    raise exc
                if not 0 <= delay <= 2:
                    raise exc
        elif isinstance(exc, urllib.error.URLError):
            if isinstance(exc.reason, ssl.SSLCertVerificationError) or not isinstance(exc.reason, (TimeoutError, ConnectionResetError)):
                raise
        time.sleep(delay)
        return fetch(url, timeout=8)


def parse_news_feed(document: str):
    # Never treat an HTML challenge, incomplete XML or arbitrary XML as a
    # successful empty search. The parser receives the original feed body.
    root = ET.fromstring(document)
    kind = root.tag.rsplit("}", 1)[-1].lower()
    if kind not in ("rss", "feed"):
        raise ValueError("invalid news feed")
    if kind == "rss" and root.find("channel") is None:
        raise ValueError("news feed channel missing")
    return root


def read_news_feed(url: str, query: str, engine: str):
    try:
        return parse_news_feed(fetch_news_xml(url))
    except (ET.ParseError, ValueError) as first:
        # One alternate request for malformed responses. Preserve the query
        # and engine. No bypass of authentication or access-denied responses.
        if engine == "Bing News":
            alternate = "https://www.bing.com/news/search?" + urllib.parse.urlencode(
                {"q": query, "format": "rss", "mkt": "en-US", "setlang": "en"})
        else:
            alternate = url
        try:
            root = parse_news_feed(fetch_news_xml(alternate))
        except (ET.ParseError, ValueError) as exc:
            raise exc from first
        SOURCE_RECOVERIES.append({"engine": engine, "query": query,
                                  "initial_error": safe_candidate_error(first),
                                  "validated_alternative": True})
        return root


def rss(query: str, engine: str) -> list[Item]:
    if engine == "Google News":
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    else:
        url = "https://www.bing.com/news/search?" + urllib.parse.urlencode({"q": query, "format": "rss"})
    root = read_news_feed(url, query, engine)
    out: list[Item] = []
    if root.tag.rsplit("}", 1)[-1].lower() == "feed":
        for node in root.findall("{*}entry")[:30]:
            link = next((x.get("href", "") for x in node.findall("{*}link") if x.get("rel", "alternate") == "alternate"), "")
            if link:
                out.append(Item(engine, node.findtext("{*}title") or "", link,
                                node.findtext("{*}published") or "", strip_html(node.findtext("{*}summary") or "")))
        return out
    if root.find("channel") is None:
        raise ValueError("news feed channel missing")
    for node in root.findall(".//item")[:30]:
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        pub = (node.findtext("pubDate") or "").strip()
        desc = strip_html(node.findtext("description") or "")
        if link:
            out.append(Item(engine, title, link, pub, desc))
    return out


def issuer_news() -> list[Item]:
    """Query issuer originals directly so search-index lag cannot hide releases."""
    url = "https://www.merck.com/wp-json/wp/v2/news_item?" + urllib.parse.urlencode({
        "search": "intismeran", "per_page": 8, "orderby": "date", "order": "desc",
        "_fields": "id,status,link,title,content,date_gmt",
    })
    rows = json.loads(fetch(url, timeout=8))
    if not isinstance(rows, list):
        raise ValueError("issuer news list missing")
    items = []
    for row in rows:
        link = row.get("link", "")
        if row.get("status") != "publish" or clinical_guard.host_group(link) != "merck.com":
            raise ValueError("issuer article identity incomplete")
        published = row.get("date_gmt", "")
        if not parse_published(published):
            raise ValueError("issuer publication date missing")
        title = strip_html((row.get("title") or {}).get("rendered", ""))
        body = strip_html((row.get("content") or {}).get("rendered", ""))
        if not title or not body:
            raise ValueError("issuer article body missing")
        items.append(Item("Merck 공식", title, link, published + "Z", body))
    return items


def clinical_trial(nct: str) -> dict:
    return json.loads(fetch(f"https://clinicaltrials.gov/api/v2/studies/{nct}"))


def trial_snapshot(nct: str) -> dict:
    try:
        data = clinical_trial(nct)
        p = data.get("protocolSection", {})
        design = p.get("designModule", {})
        status = p.get("statusModule", {})
        if (p.get("identificationModule", {}).get("nctId") != nct or not status.get("overallStatus")
                or not (status.get("lastUpdatePostDateStruct") or {}).get("date")):
            raise ValueError("official trial checkpoint incomplete")
        return {
            "nct": nct,
            "overallStatus": status.get("overallStatus"),
            "enrollment": (design.get("enrollmentInfo") or {}).get("count"),
            "enrollmentType": (design.get("enrollmentInfo") or {}).get("type"),
            "startDate": (status.get("startDateStruct") or {}).get("date"),
            "primaryCompletion": (status.get("primaryCompletionDateStruct") or {}).get("date"),
            "completion": (status.get("completionDateStruct") or {}).get("date"),
            "lastUpdate": (status.get("lastUpdatePostDateStruct") or {}).get("date"),
            "firstPosted": (status.get("studyFirstPostDateStruct") or {}).get("date"),
        }
    except Exception as exc:
        return {"nct": nct, "error": type(exc).__name__}


def metric_tokens(text: str) -> list[str]:
    pats = (
        r"\bHR\s*[=:]?\s*0?\.\d+",
        r"\b\d{1,3}(?:\.\d+)?\s*%",
        r"\bN\s*[=:]?\s*\d{2,5}\b",
        r"\b\d{3,5}\s*(?:participants|patients|명)\b",
        r"\b20\d{2}-\d{2}-\d{2}\b",
    )
    vals: list[str] = []
    for pat in pats:
        for m in re.finditer(pat, text, re.I):
            v = re.sub(r"\s+", " ", m.group(0)).strip()
            if v not in vals:
                vals.append(v)
    return vals[:15]


def is_recent(item: Item) -> bool:
    stamp = parse_published(item.published)
    if stamp is None:
        return False
    age = dt.datetime.now(UTC) - stamp
    return dt.timedelta(hours=-1) <= age <= dt.timedelta(days=NEWS_MAX_AGE_DAYS)


def is_relevant(item: Item) -> bool:
    low = item.full.lower()
    return (clinical_guard.bladder_005_candidate(low)
            or (any(t in low for t in TRIGGER_TERMS) and any(t.lower() in low for t in MATERIAL_TERMS)))


def source_class(item: Item) -> str:
    host = urllib.parse.urlparse(item.canonical).netloc.lower()
    if any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS):
        return "공식"
    return "2차 자료"


def extract_hr(text: str, label: str) -> str | None:
    patterns = [
        rf"{label}[^\n]{{0,220}}?HR\s*[=:]?\s*(0?\.\d+)",
        rf"HR\s*[=:]?\s*(0?\.\d+)[^\n]{{0,220}}?{label}",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            return m.group(1)
    return None


def looks_like_phase3_result(item: Item) -> bool:
    low = item.full.lower()
    title = item.title.lower()
    if clinical_guard.priority_title_001(item.title) or clinical_guard.bladder_005_candidate(title) or re.search(r"\binterpath[- ]?(?!001\b)\d{3}\b", title):
        return False
    return "interpath-001" in low and ("phase 3" in low or "3상" in low) and any(
        k in low for k in ("rfs", "dmfs", "primary endpoint", "topline", "met endpoint", "meets endpoint")
    )


def looks_like_regulatory(item: Item) -> bool:
    low = item.full.lower()
    return any(k in low for k in ("fda", "sbla", "submission", "filing", "accepted", "pdufa", "approval", "허가")) and any(
        k in low for k in ("intismeran", "mrna-4157", "v940", "interpath-001")
    )


def looks_like_sc_link(item: Item) -> bool:
    low = item.full.lower()
    return "interpath-014" in low and any(k in low for k in ("subcutaneous", "berahyaluronidase", "keytruda qlex", "피하주사"))


def event_key(item: Item) -> str | None:
    """Deduplicate one clinical/regulatory event across many news outlets, while allowing official upgrades/new HRs."""
    low = item.full.lower()
    klass = source_class(item)
    hrs = sorted(set(re.findall(r"\bHR\s*[=:]?\s*(0?\.\d+)", item.full, re.I)))

    # This exact December 12 retrospective was read and compared with Merck's
    # October 22 INTerpath-001 release (0.58/0.62; 24.6 months; 1,137 people).
    # Bind only this verified reprint to the previously delivered event. A
    # different URL, title, publication day, or first numerical disclosure is
    # not covered by this alias. Bing dates this one a day before its original.
    reprint = urllib.parse.urlsplit(item.canonical)
    reprint_day = parse_published(item.published)
    if (reprint.hostname in {"www.findarticles.com", "findarticles.com"}
            and reprint.path.rstrip("/") == "/intismeran-pembrolizumab-melanoma-phase-3-recurrence-results"
            and normalize(item.title) == "intismeran plus pembrolizumab lowers melanoma recurrence in phase 3 trial"
            and reprint_day and reprint_day.date() in {dt.date(2026, 12, 11), dt.date(2026, 12, 12)}):
        return digest("interpath001_phase3_endpoints_met|2차 자료")

    title = item.title.lower()
    if clinical_guard.priority_title_001(item.title):
        # The official record owns the actual event identity, including PDUFA.
        # Never consume a legacy acceptance/HR key from a priority headline.
        return None
    explicit = re.search(r"\b(?:interpath|v940)[- ]?(\d{3})\b", title)
    if explicit and explicit[1] in clinical_guard.TRIAL_IDS and explicit[1] not in {"001", "014"}:
        code = explicit[1]
        stage = ("interim" if "interim" in title or "중간" in title else
                 "final" if "final" in title or "최종" in title else
                 "enrollment" if "enroll" in title or "모집" in title else
                 "results" if any(x in title for x in ("result", "data", "결과")) else "")
        if stage:
            stamp = parse_published(item.published)
            if stamp:
                return digest(f"intismeran|{clinical_guard.TRIAL_IDS[code]}|{stage}|{stamp.date().isoformat()}|{'_'.join(hrs)}")
        return None
    if clinical_guard.bladder_005_candidate(title):
        return None  # do not consume a melanoma regulatory/result key
    if looks_like_phase3_result(item):
        if hrs:
            base = "interpath001_phase3_hr_" + "_".join(hrs)
        else:
            base = "interpath001_phase3_endpoints_met"
        return digest(f"{base}|{klass}")

    if looks_like_regulatory(item):
        if "approved" in low or "approval" in low:
            stage = "approved"
        elif "pdufa" in low:
            stage = "pdufa"
        elif "accepted" in low:
            stage = "accepted"
        elif "submission" in low or "filed" in low or "filing" in low:
            stage = "submitted"
        else:
            stage = "regulatory"
        return digest(f"interpath001_{stage}|{klass}")

    if looks_like_sc_link(item):
        nums = "|".join(metric_tokens(item.full))
        return digest(f"interpath014_sc_update|{nums}|{klass}")

    return None


def load_state() -> dict:
    if STATE.exists():
        try:
            state = json.loads(STATE.read_text(encoding="utf-8"))
            if not isinstance(state, dict) or type(state.get("initialized")) is not bool:
                raise ValueError("invalid checkpoint")
            return state
        except (OSError, ValueError, TypeError) as exc:
            raise RuntimeError("Intismeran state unreadable; refusing rebaseline") from exc
    return {"initialized": False, "seen": [], "seen_semantic": [], "seen_event_keys": [], "trials": {}}


def cap(values: set[str], limit: int = 5000) -> list[str]:
    return sorted(values)[-limit:]


SOURCE_ERRORS: list[str] = []
SOURCE_RECOVERIES: list[dict] = []
SOURCE_SUCCEEDED = 0
ISSUER_QUERY_OK: bool | None = None


def collect() -> list[Item]:
    global SOURCE_SUCCEEDED, ISSUER_QUERY_OK
    SOURCE_ERRORS.clear()
    SOURCE_RECOVERIES.clear()
    SOURCE_SUCCEEDED = 0
    ISSUER_QUERY_OK = None
    items: list[Item] = []
    tasks = [(q, engine) for q in QUERIES for engine in ("Google News", "Bing News")]
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [(q, engine, pool.submit(rss, q, engine)) for q, engine in tasks]
        futures.append(("intismeran", "Merck 공식", pool.submit(issuer_news)))
        for q, engine, future in futures:
            try:
                rows = future.result()
                if engine == "Merck 공식":
                    if not rows:
                        raise ValueError("issuer list unexpectedly empty")
                    ISSUER_QUERY_OK = True
                items.extend(rows)
                SOURCE_SUCCEEDED += 1
            except Exception as exc:
                if engine == "Merck 공식":
                    ISSUER_QUERY_OK = False
                SOURCE_ERRORS.append(f"{engine} {q}: {safe_candidate_error(exc)}")
    unique = {item.key: item for item in items}
    if SOURCE_ERRORS:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "intismeran_qlex_errors.log").write_text("\n".join(SOURCE_ERRORS) + "\n", encoding="utf-8")
    return list(unique.values())


def is_recovery_story(item: Item) -> bool:
    # Reprints of the same December 17 interim result are owned by the
    # verified event path; a later final result is not swallowed by this key.
    stamp = parse_published(item.published)
    # Search-index timestamps can precede the issuer's actual publication by
    # one day. This tolerance routes candidates for verification/deduplication;
    # the report still requires the original publisher's December 17 date.
    if not stamp or not -1 <= (stamp.date() - clinical_guard.RECOVERY_DAY).days <= NEWS_MAX_AGE_DAYS:
        return False
    if item.canonical == canonicalize_url(clinical_guard.OFFICIAL_005_URL):
        return True  # Exact verified issuer original, even if an index truncates its title.
    # The four December 17 failed-run candidates are two syndicated headlines
    # for the already verified interim event. Match the complete headline,
    # allowing a publisher suffix, not arbitrary "bladder cancer" coverage.
    headline = normalize(item.title.split(" - ", 1)[0])
    if stamp.date() == clinical_guard.RECOVERY_DAY and headline in {
        "why is moderna stock up today its cancer vaccine with merck passed an early test in bladder cancer",
        "moderna and merck say bladder cancer vaccine trial suggests broader use shares rise",
    }:
        return True
    # Directly read on December 17: this market-reaction headline reports the
    # same interim program-expansion event, with no new bladder-cancer outcome
    # numbers. Its 42% figure explicitly belongs to historical melanoma data.
    # Bind the exact URL/title/day only; never suppress stock news generally.
    reprint = urllib.parse.urlsplit(item.canonical)
    if (reprint.hostname in {"invezz.com", "www.invezz.com"}
            and reprint.path.rstrip("/") == "/news/2026/12/17/why-is-moderna-stock-rallying-22-in-premarket-trading-on-thursday"
            and normalize(item.title) == "why is moderna stock rallying 22 in premarket trading on thursday"
            and stamp.date() == clinical_guard.RECOVERY_DAY):
        return True
    low = item.full.lower()
    title = item.title.lower()
    title_codes = set(re.findall(r"\b(?:interpath|v940)[- ]?(\d{3})\b", title))
    if (title_codes - {"005"} or "non-muscle-invasive" in title
            or any(nct.lower() in title for code, nct in clinical_guard.TRIAL_IDS.items() if code != "005")):
        return False
    if not clinical_guard.bladder_005_candidate(low):
        return False
    # New final results, safety/regulatory actions and recruitment milestones
    # are separate events even when a December 17 interim result is background.
    if (re.search(r"\bfinal\s+(?:analysis|results)\b", title)
            or re.search(r"\b(?:failed|fails|missed|misses|negative|halted|suspended|terminated|approved|approval|filed|enrollment|enrolment|recruitment|toxicity|adverse)\b", title)
            or any(term in title for term in ("최종 결과", "최종 분석", "모집 완료", "임상 중단", "허가 승인"))):
        return False
    if re.search(r"final (?:analysis|results).{0,40}(?:met|showed|demonstrated|reported)", low):
        return False
    return (clinical_guard.verified_interim_005(low) or any(x in low for x in (
        "interim", "threshold", "program expansion", "encouraging", "advances bladder", "중간", "개발 확대",
        "met criteria", "met the criteria", "program expa", "shows promise", "early promise",
        "promising", "sign of efficacy", "advances in bladder", "vaccine's success",
    )) or bool(re.search(r"\bexpand\w*\b.{0,80}\bbladder\b.{0,80}\b(?:trial|program)", title))
         or bool(re.search(r"\bearly\b.{0,100}\b(?:data|results)\b|\badvances?\b.{0,25}\bbladder\b", low)))


def recover_bladder_005(state: dict, candidates: list[Item]) -> tuple[str, str]:
    delivered = state.get("verified_clinical_events") or {}
    if clinical_guard.EVENT_005 in delivered:
        return "", "previously_delivered"
    today = dt.datetime.now(KST).date()
    if not 0 <= (today - clinical_guard.RECOVERY_DAY).days <= NEWS_MAX_AGE_DAYS:
        return "", "outside_recovery_window"
    # Fetch verified issuer originals or two independent dated reports. A
    # manually supplied headline alone never advances the event checkpoint.
    from qlex_telegram_send import fetch_response, extract_article_text, resolve_google_news_url
    urls = list(clinical_guard.RECOVERY_URLS)
    for item in candidates:
        if not is_recovery_story(item):
            continue
        url = item.canonical
        if clinical_guard.host_group(url):
            urls.append(url)
        if len(set(urls)) >= 8:
            break
    # At most two search-index redirects; the final publisher and body must match.
    indexed = [item for item in candidates if is_recovery_story(item)
               and "news.google.com" in urllib.parse.urlsplit(item.canonical).netloc
               and re.search(r"merck|moderna", item.title, re.I)]
    for item in indexed[:2]:
        try:
            resolved = resolve_google_news_url(item.title, item.url)
            if clinical_guard.host_group(resolved):
                urls.append(resolved)
        except Exception:
            pass

    def read_original(url):
        try:
            page, final, ctype = fetch_response(url, timeout=8)
            final = final or url
            if not clinical_guard.host_group(final):
                return None
            if url == clinical_guard.OFFICIAL_005_API:
                return clinical_guard.issuer_api_row(json.loads(page), url)
            day = clinical_guard.article_publication_day(page, final)
            body = extract_article_text(page)
            if day is None or len(body) < 120:
                return None
            return {"url": final, "day": day, "body": body}
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [row for row in pool.map(read_original, list(dict.fromkeys(urls))[:10]) if row]
    evidence = clinical_guard.corroborated_005(rows, today)
    if not evidence:
        return "", "source_or_event_verification_incomplete"
    try:
        registry = clinical_guard.validate_registry_005(clinical_trial(clinical_guard.TRIAL_IDS["005"]))
    except Exception:
        return "", "official_trial_verification_failed"
    return clinical_guard.report_005(evidence, registry), "verified"


def write_recovery_report(state: dict, message: str) -> None:
    pending = dict(state)
    delivered = dict(state.get("verified_clinical_events") or {})
    delivered[clinical_guard.EVENT_005] = {"publication": clinical_guard.RECOVERY_DAY.isoformat(),
                                           "event": "interim_dfs_threshold", "trial": clinical_guard.TRIAL_IDS["005"]}
    pending["verified_clinical_events"] = delivered
    pending["verified_report_sha256"] = clinical_guard.report_digest(message)
    pending["last_check_kst"] = dt.datetime.now(KST).isoformat(timespec="seconds")
    pending["bladder_005_source_status"] = "verified"
    # Only the existing runner may copy this candidate state after the
    # dedicated sender writes its verified receipt.
    ALERT.write_text(message + "\n", encoding="utf-8")
    PENDING.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    STATUS.write_text("인티스메란 방광암 중간 평가 검증 완료 — 실제 발송 확인 전 기준선 미반영\n", encoding="utf-8")


def build_alert(new_items: list[Item], trial_changes: list[str]) -> str:
    lines = ["[바이오 감시] Intismeran·KEYTRUDA QLEX 새 데이터", ""]
    idx = 1
    for item in new_items[:8]:
        klass = source_class(item)
        rfs = extract_hr(item.full, "RFS")
        dmfs = extract_hr(item.full, "DMFS")
        os_hr = extract_hr(item.full, "OS")
        lines.append(f"{idx}. {item.title}")
        lines.append(f"- 출처 구분: {klass}")
        if item.published:
            lines.append(f"- 발표/게시: {item.published}")
        if looks_like_phase3_result(item):
            lines.append("- 핵심: INTerpath-001 3상 효능 결과 후보입니다. 2b상 KEYNOTE-942의 기존 HR과 섞지 않습니다.")
            if rfs:
                lines.append(f"- 3상 RFS HR 후보: {rfs}")
            if dmfs:
                lines.append(f"- 3상 DMFS HR 후보: {dmfs}")
            if os_hr:
                lines.append(f"- 3상 OS HR 후보: {os_hr}")
        if looks_like_regulatory(item):
            lines.append("- 허가 경로: FDA 제출·접수·PDUFA·승인 중 어느 단계인지 구분해 추적합니다.")
        if looks_like_sc_link(item):
            lines.append("- 알테오젠 연결: INTerpath-014는 Intismeran과 Pembrolizumab+berahyaluronidase alfa 피하주사를 직접 시험하는 별도 3상입니다.")
        if klass == "공식":
            lines.append("- 판정: 공식자료 확인치")
        else:
            lines.append("- 판정: 2차 자료. Merck·Moderna·ClinicalTrials.gov·FDA 중 최소 1곳의 공식 확인 전에는 확정하지 않습니다.")
        lines.append("- 알테오젠 관점: Intismeran 성공은 KEYTRUDA 병용 수요 기반을 넓힐 수 있지만, 곧바로 QLEX 매출이 늘어난다는 뜻은 아닙니다. 실제 QLEX/피하주사 적용 적응증·임상·허가 확대가 확인돼야 판매 마일스톤·후속 로열티 기반으로 연결됩니다.")
        lines.append(f"- 원문: {item.canonical}")
        lines.append("")
        idx += 1
    if trial_changes:
        lines.append("임상등록 변경")
        for change in trial_changes:
            lines.append(f"- {change}")
        lines.append("")
    lines.append("판정")
    lines.append("- 암종·임상번호·평가단계별로 사건을 구분하며, 과거 다른 시험의 위험비를 이번 결과로 사용하지 않습니다.")
    lines.append("- 임상등록의 계획 인원과 회사 발표의 실제 분석 인원, 평가 완료 예정일과 결과 발표일은 구별합니다.")
    return "\n".join(lines).strip() + "\n"



# Candidate isolation is local to Intismeran. An unverified article never
# advances a seen key, and must not prevent another verified item from sending.
VERIFIED_BATCH_HEADER = "[바이오 감시] 인티스메란·키트루다 임상 업데이트"
MAX_CANDIDATES_PER_RUN = 8
RETRY_MINUTES = 30



# Read-only evidence reconciliation for the exact observations audited on
# December 26. This is not a headline blacklist or a sent-event migration.
# A changed URL, timestamp, headline or snippet requires a new verification.
AUDITED_DEC26 = json.loads(r'''{"7fa22ba7d4995a368dd017dd4eb5d12b0901814d74086a5650af0c73b675b5e9":{"source":"https://www.proactiveinvestors.com/companies/news/1103769/moderna-and-merck-cancer-vaccine-clears-early-test-in-bladder-cancer-1103769.html","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"same_clinical_event","reason":"Same 210-person interim cohort; no efficacy estimate; market reaction is historical.","audit_date":"2026-12-26"},"627f468c525b6a637aff5d2c8b02abe769a6a121d79926aad6bd4b9447421971":{"source":"https://www.biopharminternational.com/view/intismeran-pembrolizumab-bladder-cancer-merck-moderna","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"same_clinical_event","reason":"Same interim DFS threshold, no hazard ratio or formal statistical test; trial design is historical.","audit_date":"2026-12-26"},"2a1c2e41a7bffb2c1f449b9f978353ef3b4c82901c3dd9ab218ddc2199640ac6":{"source":"https://finance.yahoo.com/healthcare/articles/moderna-merck-vaccine-shows-early-171300637.html","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"verified_syndicated_context","reason":"BioPharma Dive syndicated article: same interim result, analyst interpretation and market reaction, not a new readout.","audit_date":"2026-12-26"},"eea7f9c061e2b53f2d8ca9c1783f26e7f89157aeb5257d076fed2e42812629d0":{"source":"https://www.briefs.co/news/merck-moderna-say-personalized-mrna-vaccine-with-keytruda-ma/","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"same_clinical_event","reason":"Same administrative interim analysis; safety consistent; no new efficacy data.","audit_date":"2026-12-26"},"89e9b835bd1a75d55dd45a600e7e90fdf3aa1ca708e27df42d8ff745f67f64ab":{"source":"https://www.tradingview.com/news/seekingalpha%3Ae20480af6094b%3A0-moderna-retreats-as-analysts-curb-expectations-for-cancer-shot-in-bladder-cancer/","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"verified_analysis_context","reason":"Seeking Alpha syndicated analysis: RBC/Citi/Barclays caution that no HR or formal testing was disclosed; low-mutation cancers remain unproven. Not a new clinical stage.","audit_date":"2026-12-26"},"1a258a63e89cd8c6b8daf5e1999226fe222795d7b4f3019d7141106cf5f5c5b0":{"source":"https://www.targetedonc.com/view/intismeran-pembrolizumab-urothelial-cancer-interpath-005","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"same_clinical_event","reason":"Same phase 2 interim; 210 randomized 1:1, no disclosed hazard ratio; established dosing/design.","audit_date":"2026-12-26"},"9bf5ddf8ea6e90a13ceebec2394272b126feec5bb7513805c9944c67e20a1752":{"source":"https://www.briefs.co/news/merck-moderna-say-vaccine-with-keytruda-shows-signs-of-delay/","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"same_clinical_event","reason":"Same intermediate readout and earlier trial design, no final data.","audit_date":"2026-12-26"},"de5b9cbb66777d2805d96b6db152cae6f86e8ff97f44b5856fc9f96ea3d9aacf":{"source":"https://www.briefs.co/news/merck-moderna-say-vaccine-with-keytruda-shows-signs-of-delay/","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"same_clinical_event","reason":"Same article as alternate indexed headline.","audit_date":"2026-12-26"},"73b7939a5af7db1e5f21c63e44b797e03875219f87ed7cb3ead8bbca2a50ff7a":{"source":"https://www.yakup.com/news/index.html/samsunghospital.com/home/info/bit.ly/www2.nsf.org/%EC%9D%B8%EC%87%84%ED%95%98%EA%B8%B0?cat=all&cat2=&cat3=&mode=view&nid=336846&num_start=0&pmode=","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"same_clinical_event","reason":"Same publisher and nid 336846, December 18 story about December 17 interim.","audit_date":"2026-12-26"},"c241220410b8a9cc122ac449ce1318d9af610f3e2158cc8044706bcaf0412e4c":{"source":"https://www.thebionews.net/news/articleView.html?idxno=31559","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"same_clinical_event","reason":"Full issuer-based article: same 210 cohort, no disclosed risk reduction, historical 9 studies and dosing.","audit_date":"2026-12-26"},"75ce77d424efc762e0cb94beb733cd43f026458d0783a150a7d0f5c2216ac2b7":{"source":"https://www.indianpharmapost.com/clinical-trials/merck-and-moderna-advance-personalised-cancer-vaccine-programme-after-positive-bladder-cancer-trial-results-22672","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"same_clinical_event","reason":"Same prespecified interim analysis and nine-program context.","audit_date":"2026-12-26"},"a106528d9fac08c3b33bfddd0de04f840402efb793a5aabf9ba162ad1740580c":{"source":"https://kalkine.com.au/news/healthcare/what-does-the-interpath-005-result-mean-for-moderna-nasdaqmrna-and-its-individualized-cancer-therapy","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"same_clinical_event","reason":"Analysis explicitly cites December 17 announcement; final testing remains ahead.","audit_date":"2026-12-26"},"8bac9b45be3800576ec07de1304fc20f1a4ea0fffec397df033944bbd7fe8025":{"source":"https://ca.finance.yahoo.com/news/phase-2-bladder-cancer-results-180908291.html","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"verified_analysis_context","reason":"Historical investor narrative and valuation/expiry commentary; same clinical interim.","audit_date":"2026-12-26"},"b2879990b5b9cd8f0b8fd89e392f40f9c0b15b3ef53c5500326138d2ddba9074":{"source":"https://www.investing.com/news/stock-market-news/moderna-and-merck-say-midstage-bladder-cancer-vaccine-trial-results-encouraging-shares-jump-5092688","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"verified_syndicated_context","reason":"Reuters matching article title, wire text and actual December 17 date; same interim and analyst caution.","audit_date":"2026-12-26"},"96bb17d5eec3c9160ca867f3df05152ddea5524e6d9f27f7523225ac7d071dc2":{"source":"https://www.hankyung.com/article/2026121774847","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"verified_syndicated_context","reason":"Matching Hankyung title and article body cites Reuters December 17; market reaction not new clinical event.","audit_date":"2026-12-26"},"341ac80f373584ff264866a4f47c63ed6e2c6de683f50a35ce6ce6ada3cf2f81":{"source":"https://www.marketscreener.com/news/merck-and-moderna-win-fda-priority-review-for-intismeran-plus-keytruda-in-melanoma-ce7850d3d18aff26","event":"intismeran|NCT05933577|FDA|priority_review|2027-06-28","status":"same_regulatory_event","reason":"Same BLA acceptance, priority review and June 28 2027 action date.","audit_date":"2026-12-26"},"c6583d99f729d58de18ab59fce5815268688e657f2d6e4b76a3e678e9792de29":{"source":"https://sg.finance.yahoo.com/news/trial-success-might-change-case-121006045.html","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"verified_analysis_context","reason":"December 22 investor analysis describes December 17 interim; not a further trial result.","audit_date":"2026-12-26"},"e822398213e1ff43315099d9911e4c7f64b41bbab51f10766181b9ba6a519772":{"source":"https://www.koreadaily.com/article/20261222223732075","event":"intismeran|NCT05933577|FDA|priority_review|2027-06-28","status":"verified_syndicated_context","reason":"Matching original JoongAng headline and article lead; same December 22 priority review, December 17 bladder background.","audit_date":"2026-12-26"},"1112b6c08d610548d6e24d311b1359da18f31cac019a1021f62d164fa3ffac7b":{"source":"https://www.koreadaily.com/article/20261222223732075","event":"intismeran|NCT05933577|FDA|priority_review|2027-06-28","status":"verified_syndicated_context","reason":"Matching original JoongAng headline and article lead; same December 22 priority review, December 17 bladder background.","audit_date":"2026-12-26"},"16ddd1bbcb1395f7f15bd0bd886a4e5eb89ee94694d4ee553b103e24cf173984":{"source":"https://www.tikr.com/blog/moderna-soars-14-in-a-week-on-cancer-vaccine-wins-its-valuation-is-hard-to-justify-per-rbc","event":"intismeran|NCT05933577|FDA|priority_review|2027-06-28","status":"verified_analysis_context","reason":"RBC valuation concern and need for kidney cancer results; covers both already delivered December events, no further clinical milestone.","audit_date":"2026-12-26"},"7dd9f7221093f37b42231b0570b79bd532ae80cc3866e9ab9075c406fc0e054d":{"source":"https://finance.yahoo.com/news/priority-review-countdown-begins-moderna-124055560.html","event":"intismeran|NCT05933577|FDA|priority_review|2027-06-28","status":"verified_syndicated_context","reason":"Matching Pharmaceutical Technology author and syndication; same June 28 date, December 23 commentary; earlier duplicate receipt not repeated.","audit_date":"2026-12-26"},"64e568ef352cb556f483da71741b490a749731b6e4b8a332510eb539a51d3ed6":{"source":"https://www.targetedonc.com/view/intismeran-pembrolizumab-urothelial-cancer-interpath-005","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"same_clinical_event","reason":"Same phase 2 interim; 210 randomized 1:1, no disclosed hazard ratio; established dosing/design.","audit_date":"2026-12-26"},"8dfccae8d9d5020ccf8ee9a38455bca523fe4f29bdc09bae3875a29049c31c44":{"source":"https://oncodaily.com/science/guru-sonpavde-bladder-cancer-655572","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","status":"same_clinical_event","reason":"Investigator reiterates 210-person design and same interim result; no new readout.","audit_date":"2026-12-26"},"71e53f053432620d8631854a1ad6293619308a9c9ba72ab5beaf7b694bfd6f4f":{"source":"https://www.pharmabiz.com/PrintArticle.aspx?aid=192809","event":"intismeran|NCT05933577|FDA|priority_review|2027-06-28","status":"same_regulatory_event","reason":"Same press-release article ID 192809, republished December 24; identical action date.","audit_date":"2026-12-26"},"3f04c1a72b3b343e988a6e5cd93dfc1222e5f04d3b741acd4462571418060f35":{"source":"https://vohnetwork.com/news/precision-medicine/fda-priority-review-intismeran-pembrolizumab-resected-melanoma","event":"intismeran|NCT05933577|FDA|priority_review|2027-06-28","status":"same_regulatory_event","reason":"Same BLA acceptance, PDUFA and historical 42%/38% and 58%/50% analysis.","audit_date":"2026-12-26"},"7164ba3e5d12ab3d32a74b315c99d29119462bb945f81cf0bf74da6bb081bf3f":{"source":"https://www.merck.com/news/merck-and-moderna-receive-u-s-fda-priority-review-for-intismeran-autogene-plus-keytruda-pembrolizumab-as-adjuvant-therapy-for-completely-resected-stage-iib-iv-melanoma/","event":"intismeran|NCT05933577|FDA|priority_review|2027-06-28","status":"same_regulatory_event","reason":"Exact issuer release title and actual publication timestamp; source original checked directly.","audit_date":"2026-12-26"}}''')


def source_observation_fingerprint(item: Item) -> str:
    return hashlib.sha256("\x1f".join((item.source, item.title, item.url,
                                       item.published, item.text)).encode("utf-8")).hexdigest()


def confirmed_event_keys(state: dict) -> set[str]:
    return (set(state.get("verified_clinical_events") or {})
            | set(state.get("verified_regulatory_events") or {})
            | set(state.get("delivered_original_articles") or {}))


def audited_related_source(item: Item, state: dict, row: dict) -> dict | None:
    fingerprint = source_observation_fingerprint(item)
    audit = AUDITED_DEC26.get(fingerprint)
    if not audit or audit["event"] not in confirmed_event_keys(state):
        return None
    return {**audit, "fingerprint": fingerprint, "observation": row,
            "delivered_as_new_event": False}



# Jan 2 backlog reconciliation: reviewed actual publisher pages against
# already delivered issuer events. Exact original index observation only.
# Keep all original source observations, dates and independent commentary;
# no fabricated receipt and no broad title-based exclusion.
AUDITED_JAN02_ROWS = json.loads(r'''[{"observation":{"source":"Google News","title":"Morning Movers: Moderna and Merck gain after INTerpath-005 trial results - TipRanks","url":"https://news.google.com/rss/articles/CBMivgFBVV95cUxQNG9EeXlpdFU2SS1NeTNsYk9zeGZVV0hfUENhWWVqbFlPbm1PX0ZhczUxVTN0aU0yTlZWZ1lYSmswalBDQ3V2TTJPWGFrRmxzTUZpcFM3eWYwTzB5RHpPZEl4c0R1ekdKblg2dGxoNldaVmtGYnNwQTVjaE0tUmZUaW94QXZ0RUxSZkhfRTUzYTN6b3BFVWdKcWl1dVBueWx1aXA3Z0pRM21mb0YyQ3RDamJqdGk1dUdYMHZhWm9B?oc=5","published":"Thu, 17 Dec 2026 14:08:38 GMT","text":"Morning Movers: Moderna and Merck gain after INTerpath-005 trial results TipRanks"},"source":"https://www.tipranks.com/news/the-fly/morning-movers-moderna-and-merck-gain-after-interpath-005-trial-results-thefly-news","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","publication":"2026-12-17","status":"verified_market_context","reason":"Original article lead attributes the share move to the December 17 interim expansion criterion, not a further readout. Other market news is outside the clinical watch.","audit_date":"2027-01-02","confirmation_source":"https://www.merck.com/news/merck-and-moderna-announce-phase-2-interpath-005-trial-evaluating-intismeran-autogene-plus-keytruda-pembrolizumab-in-patients-with-radically-resected-high-risk-muscle-invasive-urothelial-cance/"},{"observation":{"source":"Google News","title":"Moderna Stock Price Forecast — MRNA ($268) $310 Upside Target on Bladder Cancer Vaccine Win With Merck - TradingNEWS","url":"https://news.google.com/rss/articles/CBMizAFBVV95cUxNbzVvU2RVeWpyLW9ZTkVNblFHQU5mOGY5M1JtMWFyNU9VbVBLc3ZTVGFpQTRUbU01aUNpQXRWZE1jdTQ5TWtlMDhPd0ZSYW1fNFBuUkZlUjBPMWF1TDhlTmIyU2VhcHpfeWlGdXI0Z0wzbXpjcWVZRFA3R1g4RHdTeGZFQmpVTUlfaW5BY0xzaXNlMzhpNG9KSmVZdkM2akMtYWQ5YWE2LVVvM1k5Y2k0MjBpblNqZEJSLVJCRzdnOVhmRHFCVDRwaDUyOXk?oc=5","published":"Thu, 17 Dec 2026 17:34:06 GMT","text":"Moderna Stock Price Forecast — MRNA ($268) $310 Upside Target on Bladder Cancer Vaccine Win With Merck TradingNEWS"},"source":"https://www.tradingnews.com/news/moderna-mrna-268-jumps-21-percent-on-merck-bladder-cancer-data-310-usd-target-above-the-280-80-high","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","publication":"2026-12-17","status":"verified_analysis_context","reason":"Same 210-patient interim criterion with hazard ratio undisclosed; historical market, Q3 and valuation commentary. The $310 target is the article's technical scenario, not a new clinical outcome.","audit_date":"2027-01-02","confirmation_source":"https://www.merck.com/news/merck-and-moderna-announce-phase-2-interpath-005-trial-evaluating-intismeran-autogene-plus-keytruda-pembrolizumab-in-patients-with-radically-resected-high-risk-muscle-invasive-urothelial-cance/"},{"observation":{"source":"Google News","title":"Moderna expands Phase 2 INTerpath-005 trial: Can MRNA recover above the MA-50? - Traders Union","url":"https://news.google.com/rss/articles/CBMijgFBVV95cUxPSHo4aWhiMEZQRmdCbnJGWFBzSW1xdmFzSE9KX0RwVTdTRS03am81TmdzYlk5MnI0Q3dRVVh6dUwtNG1qYXBoUzl2aVhWNjNtVFl5aDV3T0kwQ2VDVWNMdTROWnpueGdRN0RkX2lQWDJsajluSC01dFpqa3dYR1Vab3lsUjlLc1gxRTJJeVBR?oc=5","published":"Thu, 17 Dec 2026 12:21:31 GMT","text":"Moderna expands Phase 2 INTerpath-005 trial: Can MRNA recover above the MA-50? Traders Union"},"source":"https://tradersunion.com/news/companies/show/4748374-moderna-stock-rises-1percent-to/","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","publication":"2026-12-17","status":"verified_analysis_context","reason":"Same criterion for program expansion and future final analysis; article's technical forecasts do not establish actual trial expansion.","audit_date":"2027-01-02","confirmation_source":"https://www.merck.com/news/merck-and-moderna-announce-phase-2-interpath-005-trial-evaluating-intismeran-autogene-plus-keytruda-pembrolizumab-in-patients-with-radically-resected-high-risk-muscle-invasive-urothelial-cance/"},{"observation":{"source":"Google News","title":"Moderna Shares Jump After Early Bladder Cancer Vaccine Readout; Merck Also Rises - Briefs Finance","url":"https://news.google.com/rss/articles/CBMikgFBVV95cUxPcGNhX2pYMl9OY0FIMk5wYWRIQlNHRXg3RWxCYlRickp5c3M3MmhPYzZ1R2EzblNicEFQYnZnMFQwRjhtRW1iczlRbE1vYjROcmhTQk5aUHVlRFFBT3gtVUlYVVRwbE92OVlvSHQ4MktRTlY3RW1GUXA2TmZETElMRC10Z2RiODJsdmRkUnl5bnZxdw?oc=5","published":"Fri, 18 Dec 2026 04:44:00 GMT","text":"Moderna Shares Jump After Early Bladder Cancer Vaccine Readout; Merck Also Rises Briefs Finance"},"source":"https://www.briefs.co/news/moderna-shares-jump-after-early-bladder-cancer-vaccine-reado/","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","publication":"2026-12-17","status":"verified_syndicated_context","reason":"Actual dated publisher article (23:44 EST Dec 17, UTC Dec 18) restates administrative interim without formal testing. No distinct clinical action.","audit_date":"2027-01-02","confirmation_source":"https://www.merck.com/news/merck-and-moderna-announce-phase-2-interpath-005-trial-evaluating-intismeran-autogene-plus-keytruda-pembrolizumab-in-patients-with-radically-resected-high-risk-muscle-invasive-urothelial-cance/"},{"observation":{"source":"Bing News","title":"Merck And Moderna Receive U.S. FDA Priority Review For Intismeran Autogene Plus KEYTRUDA As Adjuvant Therapy For Completely Resected Stage IIB-IV Melanoma","url":"http://www.bing.com/news/apiclick.aspx?ref=FexRss&aid=&tid=6b2fc00df9834886abf31d1960561e7c&url=https%3a%2f%2fwww.marketscreener.com%2fnews%2fmerck-and-moderna-receive-u-s-fda-priority-review-for-intismeran-autogene-plus-keytruda-as-adjuvant-ce7959dada81f620&c=3155365563789574437&mkt=en-us","published":"Tue, 22 Dec 2026 01:00:00 GMT","text":"Merck and Moderna announced the U.S. Food and Drug Administration (FDA) has accepted and granted priority review for a Biologics License Application (BLA) for intismeran autogene (intismeran), a novel ..."},"source":"https://www.marketscreener.com/news/merck-and-moderna-receive-u-s-fda-priority-review-for-intismeran-autogene-plus-keytruda-as-adjuvant-ce7959dada81f620","event":"intismeran|NCT05933577|FDA|priority_review|2027-06-28","publication":"2026-12-22","status":"same_regulatory_event","reason":"Original S&P Capital IQ article dates same acceptance and priority review to Dec 22, with June 28 2027 decision date; 42/38 and 58/50 efficacy comparisons are historical.","audit_date":"2027-01-02","confirmation_source":"https://www.merck.com/news/merck-and-moderna-receive-u-s-fda-priority-review-for-intismeran-autogene-plus-keytruda-pembrolizumab-as-adjuvant-therapy-for-completely-resected-stage-iib-iv-melanoma/"},{"observation":{"source":"Bing News","title":"Merck, Moderna receive US FDA priority review for Intismeran as adjuvant therapy for completely resected stage IIB-IV melanoma","url":"http://www.bing.com/news/apiclick.aspx?ref=FexRss&aid=&tid=6b3046d0d8f948558cc69342a598232c&url=https%3a%2f%2fwww.pharmabiz.com%2fArticleDetails.aspx%3faid%3d192809%26sid%3d2&c=10273665030626416766&mkt=en-us","published":"Thu, 24 Dec 2026 01:00:00 GMT","text":"Merck, Moderna receive US FDA priority review for Intismeran as adjuvant therapy for completely resected stage IIB-IV melanoma: Rahway, New Jersey & Cambridge, Massachusetts Thurs ..."},"source":"https://www.pharmabiz.com/ArticleDetails.aspx?aid=192809&sid=2","event":"intismeran|NCT05933577|FDA|priority_review|2027-06-28","publication":"2026-12-24","status":"same_regulatory_event","reason":"Actual Dec 24 publisher article repeats the Dec 22 issuer release. PDUFA June 28 2027 unchanged; no fresh regulatory decision.","audit_date":"2027-01-02","confirmation_source":"https://www.merck.com/news/merck-and-moderna-receive-u-s-fda-priority-review-for-intismeran-autogene-plus-keytruda-pembrolizumab-as-adjuvant-therapy-for-completely-resected-stage-iib-iv-melanoma/"},{"observation":{"source":"Google News","title":"Piper Sandler Sees Moderna-Merck Cancer Vaccine Expanding Beyond Bladder Cancer as MRNA Stock Surges 750% This Year - BigGo Finance","url":"https://news.google.com/rss/articles/CBMidkFVX3lxTE9YV1lSbENaVTZxejc0N3djOTRxdThwVmd6YVUxM01uZ2VoZTU2U1p4N295M3NDdjc5ZXA2eE1qMG9jeTFmR1NyYlpfT0pNWFZ2YkdINTJmc2luaHV5RHZEekhSdlphTEdpWU9aTmRXZDZhOHNqaGc?oc=5","published":"Mon, 28 Dec 2026 14:35:00 GMT","text":"Piper Sandler Sees Moderna-Merck Cancer Vaccine Expanding Beyond Bladder Cancer as MRNA Stock Surges 750% This Year BigGo Finance"},"source":"https://finance.biggo.com/news/c5ebbc36-e2e6-467e-b044-0460f58e2351","event":"intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17","publication":"2026-12-28","status":"verified_analysis_context","reason":"Original article repeats Dec 28 Piper Sandler Overweight/$305 target, prior Citi Sell/$80 and RBC Sector Perform/$145, earlier interim and priority review; technical stock performance is historical; no new trial result.","audit_date":"2027-01-02","confirmation_source":"https://www.merck.com/news/merck-and-moderna-announce-phase-2-interpath-005-trial-evaluating-intismeran-autogene-plus-keytruda-pembrolizumab-in-patients-with-radically-resected-high-risk-muscle-invasive-urothelial-cance/"}]''')


def audited_jan02_source(item: Item, state: dict, row: dict) -> dict | None:
    key = source_observation_fingerprint(item)
    for audit in AUDITED_JAN02_ROWS:
        if audit["event"] not in confirmed_event_keys(state):
            continue
        original = candidate_from_record(audit["observation"])
        if key != source_observation_fingerprint(original):
            continue
        return {**audit, "audit_original_observation": audit["observation"],
                "observation": row, "fingerprint": key, "delivered_as_new_event": False}
    return None



# Keep original search failure and manually verified original linked pages as
# separate evidence. Only this exact archived observation can be reconciled.
PAPER_TIMELINE_AUDIT = json.loads(r'''{"observation":{"source":"Google News","title":"Intismeran mRNA therapy plus pembrolizumab Phase 3 melanoma results published in NEJM - NewsBreak: Local News & Alerts","url":"https://news.google.com/rss/articles/CBMiV0FVX3lxTE9xT2lSbkNBZ29WMURVMzctbkVEY1RPZmVuLVVXU0xHbHpjdl9UdTdzYmhLOFlxc1ZOYWFrS3dCekRPSDN2Zmx4WVV0TlpqUDVOemloZWNlZw?oc=5","published":"Thu, 24 Dec 2026 13:20:22 GMT","text":"Intismeran mRNA therapy plus pembrolizumab Phase 3 melanoma results published in NEJM NewsBreak: Local News & Alerts"},"source":"https://www.newsbreak.com/live/e/ev_1ILNa4q3","publication":"2026-12-24","event":"intismeran|NCT05933577|NEJMoa2609762|detailed_safety_os_v1","status":"verified_paper_timeline_related_context","audit_date":"2027-01-02","source_access":"Timeline and both listed update originals opened in manual audit; server 404 retained as separate historical evidence.","supporting_sources":["https://www.onclive.com/view/dr-mehnert-on-interpath-001-efficacy-and-safety-data-with-mrna-based-intismeran-autogene-in-resected-melanoma","https://oncodaily.com/science/ali-max-erturk-melanoma-658331","https://pubmed.ncbi.nlm.nih.gov/43013837/"],"additional_context_not_sent":{"source_date":"2026-12-23","treated_denominator":[755,380],"pyrexia_pct":[52.2,8.2],"injection_site_pain_pct":[51,9.5],"influenza_like_illness_pct":[25.4,9.2],"note":"Investigator described reactogenicity tending to decrease after dose 5 or 6; potential candidates include those without major pathologic response after neoadjuvant therapy. These are historical detail and investigator opinion, not new trial results or a new indication."},"reason":"Timeline lists Dec 22 paper commentary and Dec 23 investigator explanation of the same INTerpath-001 results; actual paper detail supplement delivered Jan 2. Additional lower-grade adverse-event details retained, not falsely marked delivered."}''')


def audited_paper_timeline(item: Item, state: dict, row: dict) -> dict | None:
    audit = PAPER_TIMELINE_AUDIT
    if (audit["event"] not in (state.get("delivered_original_articles") or {})
            or state.get("recipient_verified") is not True
            or not state.get("last_successful_delivery_kst")):
        return None
    if source_observation_fingerprint(item) != source_observation_fingerprint(candidate_from_record(audit["observation"])):
        return None
    return {**audit, "observation": row, "audit_original_observation": audit["observation"],
            "fingerprint": source_observation_fingerprint(item), "delivered_as_new_event": False}


def previous_related_matches(item: Item, record: dict, state: dict) -> bool:
    return (isinstance(record, dict)
            and record.get("fingerprint") == source_observation_fingerprint(item)
            and (record.get("event") in confirmed_event_keys(state) or same_registry_reference(record, state)))



def matching_audited_observation(item: Item, state: dict, row: dict) -> dict | None:
    """Reuse actual verified publisher evidence for identical index copies.
    Different source, article, wording or a materially different date never
    inherits a receipt. Preserve the original observation, not just the key.
    """
    stamp = parse_published(item.published)
    if stamp is None or not item.canonical:
        return None
    def plain(value):
        return " ".join(html.unescape(value).split())
    for prior in (state.get("verified_related_regulatory_sources") or {}).values():
        if not isinstance(prior, dict) or prior.get("event") not in confirmed_event_keys(state):
            continue
        observation = prior.get("audit_original_observation") or prior.get("observation")
        if not isinstance(observation, dict):
            continue
        try:
            original = candidate_from_record(observation)
        except (KeyError, TypeError, ValueError):
            continue
        old_stamp = parse_published(original.published)
        if (old_stamp is None or abs((stamp.date() - old_stamp.date()).days) > 1
                or item.source != original.source or item.canonical != original.canonical
                or plain(item.title) != plain(original.title)
                or plain(item.text) != plain(original.text)):
            continue
        # Only records with a genuine original publisher URL and audit proof
        # can stand in for another index observation.
        publisher = urllib.parse.urlsplit(str(prior.get("source") or ""))
        if publisher.scheme != "https" or not publisher.hostname or publisher.hostname == "news.google.com":
            continue
        return {**prior, "fingerprint": source_observation_fingerprint(item),
                "audit_original_observation": observation, "observation": row,
                "alias": "same_verified_url_title_text_index_date_variation",
                "delivered_as_new_event": False}
    return None


def dated_priority_reprint(item: Item, body: str, url: str, day: dt.date) -> dict | None:
    # A headline may say only "priority review countdown"; bind the full
    # publisher lead to the actual regulatory decision, not historical HRs.
    # For this known action date we accept only affirmative wording and a
    # publication in the immediate report window. Later/changed events must
    # enter the normal verification path, not this dated reprint rule.
    if not 0 <= (day - clinical_guard.PRIORITY_001_DAY).days <= NEWS_MAX_AGE_DAYS:
        return None
    title = clinical_guard.normalize_text(item.title)
    lead = clinical_guard.normalize_text(body)[:1800]
    if "priority review" not in title or not all(x in lead for x in ("fda", "intismeran", "melanoma", "priority review")):
        return None
    if re.search(r"\b(?:withdrawn|withdraws|rejects|rejected|refused|granted approval|approves|approved|extended|extends|delays|delayed|final results|clinical hold)\b", title):
        return None
    if not re.search(r"\b(?:granted|grant(?:s|ed)?|received|receives|obtained|won|accepted)\b.{0,90}\bpriority review\b", lead):
        return None
    if re.search(r"\b(?:not granted|did not grant|not yet|seeks?|expects?|requested|may receive)\b.{0,45}\bpriority review\b", lead):
        return None
    date_context = re.findall(r"(?:pdufa|target action|target date)[^.;]{0,160}", clinical_guard.normalize_text(body)[:4500])
    date_match = any(re.search(r"\bjune\s+28,\s*2027\b|\b28\s+june\s+2027\b|\b28\s+june\s+next\s+year\b|\bjune\s+28\s+next\s+year\b", value)
                     for value in date_context)
    if not date_match or ("next year" in " ".join(date_context) and day.year != 2026):
        return None
    return {"key": clinical_guard.PRIORITY_001_KEY, "trial": clinical_guard.TRIAL_IDS["001"],
            "stage": "priority_review", "pdufa": "2027-06-28",
            "publication": day.isoformat(), "source": url}


def safe_candidate_error(exc: Exception) -> str:
    # Keep diagnostic detail without leaking a request URL, token or response.
    import urllib.error
    if isinstance(exc, urllib.error.HTTPError):
        return "HTTPError:" + str(exc.code)
    if isinstance(exc, ValueError):
        known = {
            "invalid news feed", "news feed channel missing",
            "issuer publication date missing", "publisher original unavailable",
            "original publication date or full article unavailable",
            "resolved article trial identity mismatch",
            "original publication date is in the future",
            "index and original publication dates conflict",
            "priority article action/date evidence incomplete",
            "verified article summary empty",
            "no verified material clinical or business statement",
            "material statement numeric translation incomplete",
            "direct publisher identity mismatch", "direct publisher body unavailable",
            "undated registry reference identity mismatch", "clinical paper identity incomplete",
            "clinical paper congress identity incomplete", "clinical paper details cross-check incomplete",
            "clinical paper timeline identity incomplete",
        }
        if str(exc) in known:
            return "ValueError:" + str(exc)
    if isinstance(exc, RuntimeError) and "한국어" in str(exc):
        return "RuntimeError:한국어 검증 실패"
    return type(exc).__name__



# Dec 29 incident audit: the exact Yahoo/Stocktwits article is a December 28
# analyst opinion, not a new clinical readout. The user received this article
# three times, and the last successful route receipt was independently checked.
# Preserve those observations as related context, not as a new sent milestone.
PIPER_AUDIT_DAY = dt.date(2026, 12, 28)
PIPER_AUDIT_URL = "https://finance.yahoo.com/healthcare/articles/moderna-merck-cancer-vaccine-shows-141223036.html"
PIPER_ORIGINAL_URL = "https://stocktwits.com/news-articles/markets/equity/moderna-merck-cancer-vaccine-shows-potential-beyond-melanoma-bladder-cancer-piper-sandler-says/cNdMFHSRaaR"
PIPER_AUDIT_ROWS = json.loads(r'''[{"source":"Google News","title":"Moderna-Merck Cancer Vaccine Shows Potential Beyond Melanoma, Bladder Cancer, Piper Sandler Says - Yahoo Finance","url":"https://news.google.com/rss/articles/CBMimwFBVV95cUxOa3djcTdyRXBVb1lCUjR1T0ZvZjZCMXVmYThGdHl1b1ptUzY0WUFFMFJTUkw2d295UXVhd0RTd0Y1TDhLUF9xZVY5NFNhXy1qOURHalVyYjNXR0dQYmRvX2NrZzJEaEM5eG14QnJxeG9FNlgzM0MtMUs4VjdCLW5naUtfSVNXc0hOekEyYTFYNndtTnVCMVg2YndMdw?oc=5","published":"Mon, 28 Dec 2026 14:12:23 GMT","text":"Moderna-Merck Cancer Vaccine Shows Potential Beyond Melanoma, Bladder Cancer, Piper Sandler Says Yahoo Finance"},{"source":"Google News","title":"Moderna-Merck Cancer Vaccine Shows Potential Beyond Melanoma, Bladder Cancer, Piper Sandler Says - Stocktwits","url":"https://news.google.com/rss/articles/CBMi7wFBVV95cUxOYTlpbnIzaXRrblVMWGh3UHVDOXFGZkpHSWpWTEFSeUlmOXlkZUhvUHA3RkRaNFliOUNfXzJyU3dieFBYZTNtRGJhOGhfYTB3MGFsOVRXVUJSZWxwZWg5Rm9mSmVnM2kzakZXRWR4NHhEcGZzNV8xbUFtMzR0alRRT3JBQXczaXFsQWZZNFFVbDNpY3BHV09ULVhKMWJWRV9PdGxVSUh0aDZ5d2Y1QTB5dkF2MVdLUGtMRE5EY3NPWkxHQ2FHLUs3ZnlYeG9wUjh0VF9UTDRRYzVTc295RVRwazltLVRnT0hZb0tBT1R4cw?oc=5","published":"Mon, 28 Dec 2026 14:12:00 GMT","text":"Moderna-Merck Cancer Vaccine Shows Potential Beyond Melanoma, Bladder Cancer, Piper Sandler Says Stocktwits"}]''')
PIPER_AUDIT_HEADING = "Moderna-Merck Cancer Vaccine Shows Potential Beyond Melanoma, Bladder Cancer, Piper Sandler Says"


@dataclass
class VerifiedArticle:
    report: str
    record: dict
    title: str = ""
    body: str = ""


def verified_article_record(resolved: str, day: dt.date, body: str, kind: str = "clinical") -> dict:
    # Use verified original body, not the volatile RSS title/translation.
    # Identical publisher text across different index URLs or publishers is
    # one observation. A changed body/date remains eligible for verification.
    import unicodedata
    clean_body = " ".join(unicodedata.normalize("NFKC", html.unescape(body))
                          .translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"',
                                                    "–": "-", "—": "-"})).casefold().split())
    if not clean_body:
        raise ValueError("verified article body empty")
    url = canonicalize_url(resolved)
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.hostname == "news.google.com":
        raise ValueError("publisher original unavailable")
    body_hash = hashlib.sha256(clean_body.encode("utf-8")).hexdigest()
    content_key = "article|" + hashlib.sha256((day.isoformat() + "|" + body_hash).encode("utf-8")).hexdigest()
    return {"key": content_key, "source": url, "publication": day.isoformat(),
            "body_sha256": body_hash, "kind": kind}


def audited_piper_observation(item: Item, state: dict, row: dict) -> dict | None:
    if not {clinical_guard.EVENT_005, clinical_guard.PRIORITY_001_KEY}.issubset(confirmed_event_keys(state)):
        return None
    # A legacy observation is reconciled only if all fields match the
    # independently audited original-index observation. It is not marked sent.
    exact = any(source_observation_fingerprint(item) ==
                source_observation_fingerprint(candidate_from_record(observed))
                for observed in PIPER_AUDIT_ROWS)
    if not exact:
        return None
    return {"source": PIPER_ORIGINAL_URL, "event": clinical_guard.EVENT_005,
            "also_related_event": clinical_guard.PRIORITY_001_KEY,
            "status": "audited_analyst_context_not_new_clinical_event",
            "audit_date": "2026-12-29", "publication": PIPER_AUDIT_DAY.isoformat(),
            "analyst_context": "Piper Sandler reiterated Overweight and $305 target; expects new studies beyond lung and kidney cancer. Citi $80 Sell and RBC $145 Sector Perform cited as earlier counterviews. No new clinical milestone in this article.",
            "fingerprint": source_observation_fingerprint(item), "observation": row,
            "delivered_as_new_event": False}


def analyst_context_article(title: str, body: str) -> bool:
    # Source's lead must attribute an opinion to an analyst. Do not classify
    # an issuer announcement or a trial result as an analyst note merely
    # because an analyst appears in the background.
    heading = clinical_guard.normalize_text(title)
    lead = clinical_guard.normalize_text(body)[:1400]
    broker = r"(?:piper sandler|td cowen|jefferies|citi|rbc capital|barclays|deutsche bank|jpmorgan|needham|william blair|morgan stanley|analysts?|brokerage)"
    if not re.search(broker, heading):
        return False
    return bool(re.search(broker, lead) and re.search(
        r"\b(?:in a note|note to investors|reiterat\w*|maintain\w*|price target|rating|expects?|sees|believes?|forecast\w*)\b", lead))


def piper_recap_evidence(title: str, body: str, url: str, day: dt.date) -> dict | None:
    # Scope to the exact dated article, not every future Piper commentary.
    if day != PIPER_AUDIT_DAY or canonicalize_url(url) not in {
            canonicalize_url(PIPER_AUDIT_URL), canonicalize_url(PIPER_ORIGINAL_URL)}:
        return None
    if not analyst_context_article(title, body):
        return None
    low = clinical_guard.normalize_text(body)
    if (not all(token in low for token in ("piper sandler", "interpath-005", "priority review", "305", "june 28, 2027"))
            or not re.search(r"\bearlier this month\b.{0,400}\binterim analysis\b", low)
            or not re.search(r"\b(?:expects?|expecting)\b.{0,160}\bnew studies\b", low)):
        return None
    # If the original has been substantively updated with a new result or
    # different action, don't silently consume it as the old commentary.
    if re.search(r"\b(?:newly announced|today announced|final results (?:show|were|met)|clinical hold|withdrawn|complete response letter|first patient (?:dosed|enrolled))\b", low):
        return None
    return {"key": clinical_guard.EVENT_005, "trial": clinical_guard.TRIAL_IDS["005"],
            "source": canonicalize_url(url), "publication": day.isoformat(),
            "stage": "analyst_context", "status": "audited_analyst_context_not_new_clinical_event",
            "also_related_event": clinical_guard.PRIORITY_001_KEY}


def build_analyst_context_report(title: str, body: str, url: str, day: dt.date) -> str:
    import intismeran_structured_telegram_send as sender
    # Take attributed analyst claims instead of recycling a trial's background
    # paragraphs. Preserve genuine analyst changes and numbers as opinions.
    broker = r"\b(?:piper sandler|td cowen|jefferies|citi|rbc capital|barclays|deutsche bank|jpmorgan|needham|william blair|morgan stanley|analysts?|brokerage|the firm)\b"
    action = r"\b(?:reiterat\w*|maintain\w*|raise[sd]?|lower\w*|downgrad\w*|upgrad\w*|price target|rating|expect\w*|believ\w*|sees|caution\w*|skeptic\w*|forecast\w*)\b"
    sentences = []
    for sentence in sender.sentence_candidates(body[:6500]):
        if (30 <= len(sentence) <= 700 and re.search(broker, sentence, re.I)
                and re.search(action, sentence, re.I) and sentence not in sentences):
            sentences.append(sentence)
    if not sentences:
        raise ValueError("analyst opinion details unavailable")
    # Do not turn an unverifiable translation into a successful checkpoint.
    lines = ["**인티스메란 관련 증권사 분석 — 신규 임상 발표와 구별**",
             "- **원문 발표일:** " + day.isoformat(),
             "- **구분:** 증권사 의견·전망이며 회사의 신규 임상 또는 허가 발표가 아닙니다."]
    lines.extend("- **증권사 의견:** " + sender.source_excerpt_ko(s) for s in sentences)
    lines += ["- **해석:** 실제 새 임상 등록·환자 투여·유효성 결과·규제기관 결정을 별도로 확인해야 합니다.",
              "- 원문: " + url]
    return "\n".join(lines)



JAN01_RECAP_DATE = dt.date(2027, 1, 1)
JAN01_RECAP_URLS = (
    "https://finance.yahoo.com/markets/stocks/articles/moderna-soared-765-2026-ceo-120701181.html",
    "https://www.tikr.com/blog/moderna-soared-765-in-2026-its-ceo-thinks-it-will-work-in-more-cancers-than-melanoma-too-late-to-buy",
)
JAN01_RECAP_HEADING = 'Moderna Soared 765% in 2026. Its CEO Thinks It Will "Work in More Cancers Than Melanoma." Too Late to Buy?'


def jan01_recap_evidence(title: str, body: str, url: str, day: dt.date) -> dict | None:
    """Reconcile the verified historical investment column, not future CEO news.

    Exact publisher path/date + old quoted interview + both previously
    delivered clinical/regulatory facts are mandatory. A changed article
    reporting a material action stays eligible for further verification.
    """
    if (day != JAN01_RECAP_DATE or canonicalize_url(url) not in
            {canonicalize_url(x) for x in JAN01_RECAP_URLS}):
        return None
    heading = normalize(title)
    if normalize(JAN01_RECAP_HEADING) not in heading:
        return None
    low = clinical_guard.normalize_text(body)
    required = ("765%", "more cancers than melanoma", "oct. 26", "aug. 19",
                "42%", "bladder cancer", "priority review", "june 28, 2027",
                "kidney cancer", "early 2027", "analysts")
    if not all(value in low for value in required):
        return None
    # The verified column contains no newly announced patient/efficacy or
    # regulatory result. Do not use this narrow reconciliation if a later
    # update contains a new event.
    if re.search(r"\b(?:today announced|newly announced|new data (?:show|were|demonstrat)|"
                 r"first patient (?:dosed|enrolled)|clinical hold|complete response letter|"
                 r"trial (?:terminated|suspended)|final results (?:show|met|were)|"
                 r"(?:kidney cancer|renal cell carcinoma) (?:results|data) (?:showed|met|were released|have been released)|"
                 r"INTerpath[- ]?004.{0,50}(?:met|missed|failed to meet|enrolled|dosed|terminated))\b", low, re.I):
        return None
    return {"key": clinical_guard.EVENT_005, "also_related_event": clinical_guard.PRIORITY_001_KEY,
            "source": canonicalize_url(url), "publication": day.isoformat(),
            "stage": "historical_market_context",
            "status": "verified_jan01_recap_not_new_clinical_event",
            "context": "Historical 2026 stock return, Oct 26 CEO remarks, Aug/Oct melanoma data, Dec 17 bladder interim and Dec 22 priority review. Kidney readout timing is analyst expectation, not a new result.",
            "audit_source": JAN01_RECAP_URLS[1]}


# A new article is not a new clinical event. Generic article candidates
# require at least one actual material statement in the verified body.
# When that distinction cannot be made safely, preserve the source for
# retry; do not turn a placeholder into a transmitted clinical report.
HISTORICAL_CLAUSE = re.compile(
    r"\b(?:previously|earlier this (?:month|year)|last (?:year|month)|historical|background|"
    r"as previously reported|in retrospect|back in|past results|prior results|"
    r"earlier results|previous results|reiterated (?:the|its) (?:prior|previous))\b", re.I)
MATERIAL_CLAUSE = re.compile(
    r"\b(?:met|missed|achieved|failed to meet|did not meet|reduced|increased|improved|"
    r"demonstrated|reported|showed|enrolled|randomized|randomised|dosed|"
    r"began|initiated|started|completed|terminated|suspended|halted|resumed|"
    r"submitted|filed|accepted|granted|approved|rejected|denied|withdrawn|"
    r"assigned|extended|delayed|signed|entered into|expanded|will initiate|"
    r"will begin|plans? to initiate|expects? to report|expects? to release|"
    r"will report|will release|will present|no new safety signals|"
    r"serious adverse events?|clinical hold|complete response letter)\b", re.I)
DETAIL_CLAUSE = re.compile(
    r"\b(?:primary endpoint|secondary endpoint|efficacy threshold|disease[- ]free survival|"
    r"recurrence[- ]free survival|distant metastasis|overall survival|hazard ratio|"
    r"HR\s*[=:]?\s*\d|first patient|patient enrollment|enrolment|enrollment|"
    r"recruitment|phase\s*(?:[123]|i{1,3})\b|clinical hold|complete response letter|"
    r"priority review|PDUFA|biologics license application|regulatory submission|"
    r"FDA approval|licen[cs]ing agreement|supply agreement|collaboration agreement|"
    r"\d[\d,.]*\s*(?:%|patients|participants|months|weeks|doses)|"
    r"(?:early|late|mid[- ]?)?\s*20\d{2})", re.I)
PROGRAM_CLAUSE = re.compile(r"\b(?:intismeran|v940|mrna-4157|interpath[- ]?\d{3}|NCT\d{8})\b", re.I)
INDICATION_CLAUSE = re.compile(
    r"\b(?:melanoma|bladder cancer|urothelial|renal cell|kidney cancer|"
    r"non[- ]small[- ]cell lung cancer|NSCLC|lung cancer|solid tumors?|cancer)\b", re.I)


def original_material_evidence(title: str, body: str, url: str, day: dt.date) -> list[str]:
    """Return traceable source sentences; reject mere market/valuation recaps.

    This is an evidence gate, not proof that a third-party claim is true.
    Keep unresolved claims eligible instead of asserting there was no news.
    """
    import intismeran_structured_telegram_send as sender
    market_heading = bool(re.search(
        r"\b(?:too late to buy|time to buy|should you buy|stock (?:soared|surged|rallied|ripped)|"
        r"stock price forecast|investment story|valuation|year in review|why is .+ stock)\b", title, re.I))
    title_codes = set(sender.source_trial_codes(title))
    # Do not cut the article at a character or sentence-count boundary.
    # Each retained sentence must itself contain program/indication evidence.
    facts = []
    for sentence in sender.sentence_candidates(body):
        if HISTORICAL_CLAUSE.search(sentence):
            continue
        codes = set(sender.source_trial_codes(sentence))
        bound = bool(codes.intersection(clinical_guard.TRIAL_IDS))
        named = bool(PROGRAM_CLAUSE.search(sentence) and INDICATION_CLAUSE.search(sentence))
        if not (bound or named):
            continue
        if not MATERIAL_CLAUSE.search(sentence) or not DETAIL_CLAUSE.search(sentence):
            continue
        # On a valuation column, only an explicitly new attributed action
        # is eligible. An old interview cited in a fresh column is not one.
        if market_heading and not re.search(
                r"\b(?:today announced|announced today|newly announced|on this day|"
                r"first reported today|issued today)\b", sentence, re.I):
            continue
        # Check a past event's explicit month/day when it appears as the
        # announcement date, not a future FDA deadline or follow-up date.
        m = re.search(
            r"\bon\s+(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
            r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+"
            r"(\d{1,2})(?:,\s*(20\d{2}))?\b", sentence, re.I)
        if m:
            try:
                month = dt.datetime.strptime(m[1][:3].title(), "%b").month
                year = int(m[3]) if m[3] else day.year
                if not m[3] and month > day.month + 1:
                    year -= 1
                occurrence = dt.date(year, month, int(m[2]))
                if occurrence < day - dt.timedelta(days=2):
                    continue
            except ValueError:
                continue
        # Unattributed speculation about positive results is not data.
        if re.search(r"\b(?:could|might|may|would)\s+(?:meet|improve|reduce|show|work|succeed)\b", sentence, re.I):
            continue
        if codes and title_codes and not codes.intersection(title_codes):
            continue
        if sentence not in facts:
            facts.append(sentence)
    return facts


def build_source_fact_report(article: VerifiedArticle) -> str:
    """Use the actual source statements rather than a generic failed template."""
    import intismeran_structured_telegram_send as sender
    facts = article.record.get("material_evidence") or []
    if not facts:
        raise ValueError("no verified material clinical or business statement")
    codes = sorted({code for sentence in facts for code in sender.source_trial_codes(sentence)
                    if code in clinical_guard.TRIAL_IDS})
    official = clinical_guard.host_group(article.record["source"]) in ("merck.com", "msd.com", "modernatx.com")
    lines = ["**인티스메란 신규 정보 — " + ("회사 공식 발표" if official else "원문 보도") + "**", "",
             "- **발표일:** " + article.record["publication"]]
    if codes:
        lines.append("- **시험:** " + " · ".join("INTerpath-" + code + " (" + clinical_guard.TRIAL_IDS[code] + ")" for code in codes))
    lines.append("- **신규 원문 사실:**")
    for fact in facts:
        translated = sender.source_excerpt_ko(fact)
        # Commas and percent formatting can change; numerical values may not
        # disappear. If a translation spells out a number or is incomplete,
        # defer it rather than transmit an unchecked paraphrase.
        nums = lambda value: set(re.findall(r"\d+(?:\.\d+)?", value.replace(",", "")))
        if not nums(fact).issubset(nums(translated)):
            raise ValueError("material statement numeric translation incomplete")
        if not translated.strip():
            raise ValueError("verified article summary empty")
        lines.extend(("", "- " + translated))
    # Keep concrete trial design / safety / follow-up evidence in addition
    # to the newly attributed action. These are not labelled as new results.
    # Only explicitly identified trial material may be added in a multi-trial
    # article; don't inherit the melanoma figures as kidney-cancer data.
    extras = []
    for sentence in sender.sentence_candidates(article.body):
        if sentence in facts or HISTORICAL_CLAUSE.search(sentence):
            continue
        scodes = set(sender.source_trial_codes(sentence))
        if not scodes or not scodes.issubset(set(codes)):
            continue
        if not re.search(r"\b(?:randomi[sz]ation|randomi[sz]ed|comparator|placebo|"
                         r"control arm|study population|follow[- ]up|confidence interval|"
                         r"adverse events?|safety profile|tolerability|dose|dosing|"
                         r"median|primary endpoint|secondary endpoint|overall survival|"
                         r"data readout|analysis plan|manufactur|commercial)\b", sentence, re.I):
            continue
        if sentence not in extras:
            extras.append(sentence)
    if extras:
        lines.extend(("", "- **같은 시험의 세부 근거:**"))
        for fact in extras:
            translated = sender.source_excerpt_ko(fact)
            if not translated.strip() or not nums(fact).issubset(nums(translated)):
                raise ValueError("material statement numeric translation incomplete")
            lines.append("- " + translated)
    if official:
        lines.extend(clinical_guard.issuer_mechanism_lines(article.body))
    lines.extend(("", "- **확인 수준:** " + ("회사 공식 발표 본문." if official else "언론 원문에 명시된 내용; 공식 발표 및 독립 확인과 구별합니다."),
                  "- **알테오젠 관점:** 해당 시험의 피하주사 적용·계약 수익은 별도 확인 대상입니다.",
                  "- 원문: " + article.record["source"]))
    return "\n".join(lines)



# Direct publisher alternatives for precisely identified observations. An
# undated hospital listing is not a dated clinical event. A clinical-paper
# supplement is not a new readout; it still requires verified source data.
DIRECT_SOURCE_REVISION = "20270102-direct-source-v1"
DIRECT_SOURCE_ALIASES = json.loads(r'''[{"observation":{"source":"Bing News","title":"A Study of V940 With or Without MK-3475A in People With Lung Cancer","url":"http://www.bing.com/news/apiclick.aspx?ref=FexRss&aid=&tid=6b2ccedae8ff4f1cbc624ce77df43b65&url=https%3a%2f%2fwww.mskcc.org%2fcancer-care%2fclinical-trials%2f26-398&c=14642171022892284395&mkt=en-us","published":"Mon, 21 Dec 2026 14:03:00 GMT","text":"Full Title A Phase 3, Randomized, Placebo-Controlled Study of Adjuvant Intismeran Autogene Plus Subcutaneous Pembrolizumab and Berahyaluronidase Alfa (MK-3475A) or Intismeran Autogene Monotherapy ..."},"url":"https://www.mskcc.org/cancer-care/clinical-trials/26-398","kind":"registry"},{"observation":{"source":"Google News","title":"FDA Grants Priority Review to Intismeran/Pembrolizumab in Melanoma - OncLive","url":"https://news.google.com/rss/articles/CBMimwFBVV95cUxPaWpnSWlEWVNCYkdXakZBM3dnWGxLaU5mZFVSWHhEbXVWc1VwYzBBb094Q1gxcmg4T3liLWY5bk1LTV9mWVQzMWJNLTFQQ0d3cWNWUF95T095WmczS3BUYlV3cjhrUVVXaDMxREdFRmg2REFGWjRLSHROUHhtLXA0R2c1aE9TdG0yOE1xMGtVZHF6ZVpnUUJxOVFFOA?oc=5","published":"Tue, 22 Dec 2026 19:01:45 GMT","text":"FDA Grants Priority Review to Intismeran/Pembrolizumab in Melanoma OncLive"},"url":"https://www.onclive.com/view/fda-grants-priority-review-to-intismeran-pembrolizumab-in-melanoma","kind":"paper"},{"observation":{"source":"Google News","title":"Intismeran mRNA therapy plus pembrolizumab Phase 3 melanoma results published in NEJM - NewsBreak: Local News & Alerts","url":"https://news.google.com/rss/articles/CBMiV0FVX3lxTE9xT2lSbkNBZ29WMURVMzctbkVEY1RPZmVuLVVXU0xHbHpjdl9UdTdzYmhLOFlxc1ZOYWFrS3dCekRPSDN2Zmx4WVV0TlpqUDVOemloZWNlZw?oc=5","published":"Thu, 24 Dec 2026 13:20:22 GMT","text":"Intismeran mRNA therapy plus pembrolizumab Phase 3 melanoma results published in NEJM NewsBreak: Local News & Alerts"},"url":"https://www.newsbreak.com/live/e/ev_1ILNa4q3","kind":"paper"}]''')
PAPER_URL = "https://www.nejm.org/doi/abs/10.1056/NEJMoa2609762"
PAPER_PUBMED_API = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id=43013837&retmode=xml"
PAPER_ONCLIVE = "https://www.onclive.com/view/fda-grants-priority-review-to-intismeran-pembrolizumab-in-melanoma"
PAPER_CONGRESS = "https://www.esmo.org/insights-by-esmo/all-news/first-positive-phase-iii-trial-data-for-an-individualised-mrna-based-neoantigen-therapy"
PAPER_TARGETED = "https://www.targetedonc.com/view/esmo-2026-presidential-symposium-i-late-breaking-recap"
PAPER_DETAIL_KEY = "intismeran|NCT05933577|NEJMoa2609762|detailed_safety_os_v1"
HOSPITAL_014 = "https://www.mskcc.org/cancer-care/clinical-trials/26-398"


def direct_source_alias(item: Item) -> dict | None:
    fingerprint = source_observation_fingerprint(item)
    return next((row for row in DIRECT_SOURCE_ALIASES
                 if fingerprint == source_observation_fingerprint(candidate_from_record(row["observation"]))), None)


def direct_body(url: str) -> str:
    from qlex_telegram_send import fetch_response
    page, final, kind = fetch_response(url, timeout=10)
    def identity(value):
        p = urllib.parse.urlsplit(value)
        return ((p.hostname or "").lower().removeprefix("www."), p.path.rstrip("/"))
    if identity(final or url) != identity(url):
        # Allow only the identical journal DOI, not a different document.
        if not (url == PAPER_URL and identity(final)[0] == "nejm.org"
                and identity(final)[1].lower().endswith("/10.1056/nejmoa2609762")):
            raise ValueError("direct publisher identity mismatch")
    body = strip_html(page)
    if len(body) < 100:
        raise ValueError("direct publisher body unavailable")
    return body


def registry_reference_014(page: str, payload: dict) -> dict:
    low = clinical_guard.normalize_text(page)
    if not all(x in low for x in ("interpath-014", "nct07513376", "subcutaneous pembrolizumab",
                                  "berahyaluronidase alfa", "stage i non-small cell lung cancer")):
        raise ValueError("undated registry reference identity mismatch")
    p = payload["protocolSection"]
    ident = p["identificationModule"]
    title = clinical_guard.normalize_text(ident.get("officialTitle", ""))
    if ident.get("nctId") != "NCT07513376" or "interpath-014" not in title or "berahyaluronidase alfa" not in title:
        raise ValueError("undated registry reference identity mismatch")
    s = p["statusModule"]
    first = s["studyFirstPostDateStruct"]["date"]
    updated = s["lastUpdatePostDateStruct"]["date"]
    dt.date.fromisoformat(first)
    dt.date.fromisoformat(updated)
    return {"key": "registry_reference|NCT07513376|" + updated, "registry_reference": True,
            "trial": "NCT07513376", "status": "verified_undated_registry_reference",
            "source": HOSPITAL_014, "publication": None, "first_posted": first,
            "registry_update": updated, "registry_status": s["overallStatus"],
            "enrollment": p["designModule"]["enrollmentInfo"]["count"],
            "registry_source": "https://clinicaltrials.gov/study/NCT07513376",
            "context": "Undated hospital trial listing; not evidence of a new enrollment start or first patient dose."}


def same_registry_reference(record: dict, state: dict) -> bool:
    snap = (state.get("trials") or {}).get(record.get("trial"), {})
    return bool(record.get("registry_reference") and record.get("trial") == "NCT07513376"
                and snap.get("firstPosted") == record.get("first_posted")
                and snap.get("lastUpdate") == record.get("registry_update")
                and snap.get("overallStatus") == record.get("registry_status")
                and snap.get("enrollment") == record.get("enrollment"))


def paper_pair(body: str, label: str, first: str, second: str) -> bool:
    low = clinical_guard.normalize_text(body)
    return bool(re.search(r"(?:" + label + r").{0,200}?" + re.escape(first)
                          + r"(?=%|\s|[),;]).{0,250}?" + re.escape(second)
                          + r"(?=%|\s|[),;])", low))


def verify_paper_details(primary: str, clinical: str, extra: str = "") -> bool:
    p, q, e = map(clinical_guard.normalize_text, (primary, clinical, extra))
    if not all(x in p for x in ("intismeran", "melanoma")) or not all(x in q for x in ("intismeran", "interpath-001")):
        return False
    efficacy = (paper_pair(p, r"recurrence[- ]free survival", "82.2", "70.0")
                and paper_pair(p, r"distant[- ]metastasis.{0,8}free survival", "88.5", "80.2"))
    primary_safety = paper_pair(p, r"grade 3", "23.6", "20.3")
    if not primary_safety:
        primary_safety = (bool(e) and paper_pair(e, r"grade 3", "23.6", "20.3")
                          and paper_pair(e, r"discontinuation", "16.6", "9.5")
                          and "0.77" in e)
    # Each numeric detail is tied to the appropriate clinical endpoint.
    os_ok = bool(re.search(r"overall survival.{0,350}?\bhr\s*[,=:]?\s*0\.77\b"
                           r".{0,100}?0\.45\s*-\s*1\.31.{0,80}?\bp\s*[=:]?\s*0?\.33\b", q))
    safety = (paper_pair(q, r"grade 3", "23.6", "20.3")
              and paper_pair(q, r"treatment[- ]related", "14.2", "13.4")
              and paper_pair(q, r"discontinuation", "16.6", "9.5")
              and bool(re.search(r"(?:fatal|death).{0,100}\b8 patients\b.{0,100}\b(?:none|0)\b", q))
              and "5 preceded the initial intismeran dose" in q
              and "did not attribute any deaths to intismeran" in q)
    identities = ("24.6 months" in q and ("1137" in q or "1,137" in q)
                  and "755" in q and "380" in q and "1.1%" in q)
    return bool(efficacy and primary_safety and os_ok and safety and identities
                and ("did not meet" in q or "did not reach" in q))


def verified_paper_detail() -> VerifiedArticle:
    primary_url = PAPER_URL
    extra = ""
    try:
        p = direct_body(PAPER_URL)
        low = clinical_guard.normalize_text(p)
        if not all(x in low for x in ("nejmoa2609762", "november 11, 2026", "nct05933577")):
            raise ValueError("clinical paper identity incomplete")
    except Exception:
        try:
            root = ET.fromstring(fetch(PAPER_PUBMED_API, timeout=10))
            if root.findtext(".//MedlineCitation/PMID") != "43013837":
                raise ValueError("clinical paper identity incomplete")
            ids = ["".join(x.itertext()).lower() for x in root.findall(".//ArticleId")]
            if "10.1056/nejmoa2609762" not in ids:
                raise ValueError("clinical paper identity incomplete")
            p = " ".join(" ".join(x.itertext()) for x in root.findall(".//Abstract/AbstractText"))
            if "nct05933577" not in p.lower():
                raise ValueError("clinical paper identity incomplete")
            primary_url = "https://pubmed.ncbi.nlm.nih.gov/43013837/"
        except Exception:
            p = direct_body(PAPER_CONGRESS)
            if "interpath-001" not in p.lower():
                raise ValueError("clinical paper congress identity incomplete")
            extra = direct_body(PAPER_TARGETED)
            primary_url = PAPER_CONGRESS
    q = direct_body(PAPER_ONCLIVE)
    if "december 22, 2026" not in q.lower() or not verify_paper_details(p, q, extra):
        raise ValueError("clinical paper details cross-check incomplete")
    report = "\n\n".join([
        "**흑색종 3상 상세 자료 보완 — 기존 결과, 신규 발표 아님**",
        "■ 시험: INTerpath-001(NCT05933577), 무작위 배정 1,137명, 중앙 추적관찰기간 24.6개월. 논문 온라인 공개 2026-11-11, 학술지 게재 2026-12-17.",
        "■ 24개월 무재발생존율: 병용군 82.2%·대조군 70.0%, 12.2%포인트 차이. 원격전이 없는 생존율 88.5%·80.2%, 8.3%포인트 차이.",
        "■ 전체생존기간: 중간 위험비 0.77, 95% 신뢰구간 0.45~1.31, 유의확률 0.33. 사전 설정 통계 기준에 미달해 생존 연장 확정이 아닙니다.",
        "■ 안전성 분석: 병용군 755명·대조군 380명. 3~5등급 이상반응 23.6%·20.3%(3.3%포인트 차이), 3~5등급 치료 관련 이상반응 14.2%·13.4%(0.8%포인트 차이).",
        "■ 이상반응에 따른 하나 이상의 시험약 중단: 16.6%·9.5%(7.1%포인트 차이).",
        "■ 치명적 이상반응: 병용군 8명(1.1%)·대조군 0명. 병용군 8명 중 5명은 인티스메란 첫 투여 전 발생했고 연구진은 인티스메란에 직접 기인한 사망은 없다고 판단했습니다.",
        "■ 해석: 기존 효능·우선심사 발표의 위험 정보 보완입니다. 최종 전체생존기간·안전성·허가 결정은 별도 추적합니다.",
        "■ 검증: " + ("학회 공식 자료와 두 전문매체 원문 대조. 학술지 전문 직접 확인 전." if extra else "학술지 초록과 전문매체 원문 대조."),
        "- 원문: " + primary_url, "- 원문: " + PAPER_ONCLIVE,
    ] + (["- 원문: " + PAPER_TARGETED] if extra else []))
    from bio_korean_guard_strict_v2 import ensure_korean_text
    report = ensure_korean_text(report)
    return VerifiedArticle(report, {"key": PAPER_DETAIL_KEY, "kind": "historical_clinical_detail",
         "source": primary_url, "publication": "2026-11-11", "trial": "NCT05933577",
         "body_sha256": hashlib.sha256((p + q + extra).encode("utf-8")).hexdigest(),
         "secondary_source": PAPER_ONCLIVE})


def prepare_direct_alias(alias: dict):
    if alias["kind"] == "registry":
        return PriorityEvidence(registry_reference_014(direct_body(alias["url"]), clinical_trial("NCT07513376")))
    if "newsbreak.com" in alias["url"]:
        text = clinical_guard.normalize_text(direct_body(alias["url"]))
        if not all(x in text for x in ("intismeran", "interpath-001", "1,137", "dec 24, 2026", "this event has gone quiet", "2 updates")):
            raise ValueError("clinical paper timeline identity incomplete")
    return verified_paper_detail()


def prepare_candidate(item: Item) -> str | PriorityEvidence | VerifiedArticle:
    import intismeran_structured_telegram_send as sender
    alias = direct_source_alias(item)
    if alias:
        return prepare_direct_alias(alias)
    # The issuer collector has already obtained the official released article,
    # date, publisher and full body through its validated first-party API.
    if item.source == "Merck 공식" and clinical_guard.host_group(item.canonical) == "merck.com" and len(item.text) >= 120:
        stamp = parse_published(item.published)
        if stamp is None:
            raise ValueError("issuer publication date missing")
        day, body, resolved = stamp.date(), item.text, item.canonical
    else:
        base = sender.base
        resolved = base.resolve_google_news_url(item.title, item.url)
        page, final, ctype = base.fetch_response(resolved, timeout=12)
        resolved = base.clean_source_url(final or resolved)
        host = (urllib.parse.urlsplit(resolved).hostname or "").lower()
        if not host or host == "news.google.com" or not ("html" in ctype or "<html" in page[:1000].lower()):
            raise ValueError("publisher original unavailable")
        day = clinical_guard.article_publication_day(page, resolved)
        body = base.extract_article_text(page)
        if day is None or len(body) < 350:
            raise ValueError("original publication date or full article unavailable")
        title_codes = set(sender.source_trial_codes(item.title))
        lead_codes = set(sender.source_trial_codes(body[:1800]))
        if title_codes and lead_codes and not title_codes.intersection(lead_codes):
            raise ValueError("resolved article trial identity mismatch")
    if day > dt.datetime.now(UTC).date():
        raise ValueError("original publication date is in the future")
    stamp = parse_published(item.published)
    if stamp is None or abs((stamp.date() - day).days) > 2:
        raise ValueError("index and original publication dates conflict")
    replay = dated_priority_reprint(item, body, resolved, day)
    if replay is not None:
        return PriorityEvidence(replay)
    if clinical_guard.priority_title_001(item.title):
        # A verified reprint is compared with a confirmed official milestone
        # by the caller; it cannot silently turn into a melanoma results alert.
        record = clinical_guard.priority_record_001(item.title, body, resolved, day, require_issuer=False)
        if record is None:
            raise ValueError("priority article action/date evidence incomplete")
        return PriorityEvidence(record)
    recap = (jan01_recap_evidence(item.title, body, resolved, day)
             or piper_recap_evidence(item.title, body, resolved, day))
    if recap is not None:
        return PriorityEvidence(recap)
    analyst = analyst_context_article(item.title, body)
    record = verified_article_record(resolved, day, body, "analyst_context" if analyst else "clinical")
    if not analyst:
        facts = original_material_evidence(item.title, body, resolved, day)
        if not facts:
            raise ValueError("no verified material clinical or business statement")
        record["material_evidence"] = facts
    # Return verified identity first. A duplicate must never need translation,
    # which can itself fail or produce a different headline on every poll.
    return VerifiedArticle("", record, item.title, body)


def render_verified_article(article: VerifiedArticle) -> str:
    import intismeran_structured_telegram_send as sender
    from bio_korean_guard_strict_v2 import ensure_korean_text
    if article.report:
        sender.validate_alert_content(article.report)
        return article.report
    day = dt.date.fromisoformat(article.record["publication"])
    url = article.record["source"]
    report = (build_analyst_context_report(article.title, article.body, url, day)
              if article.record["kind"] == "analyst_context"
              else build_source_fact_report(article))
    if not report.strip():
        raise ValueError("verified article summary empty")
    report = ensure_korean_text(report)
    sender.validate_alert_content(report)
    return report


def deferred_candidate(item: Item, reason: str = "", retry_at: str = "") -> dict:
    return {"source": item.source, "title": item.title, "url": item.url,
            "published": item.published, "text": item.text, "reason": reason,
            "retry_at": retry_at}


def candidate_from_record(row: dict) -> Item:
    return Item(*(str(row[k]) for k in ("source", "title", "url", "published", "text")))


def persist_deferred_only(state: dict, rows: list[dict], health: dict, related: dict | None = None) -> None:
    # This is metadata for retry, not a delivered checkpoint. The original
    # seen keys, trials, receipt, and last successful check remain unchanged.
    current = load_state()
    if current != state:
        raise RuntimeError("Intismeran checkpoint changed during candidate preparation")
    from intismeran_structured_telegram_send import atomic_json
    current["deferred_candidates"] = rows
    current["candidate_retry_health"] = health
    if related:
        current["verified_related_regulatory_sources"] = {**(current.get("verified_related_regulatory_sources") or {}), **related}
    atomic_json(STATE, current)



def merge_candidate_records(state: dict, items: list[Item]) -> list[dict]:
    """Retain the original queue and fresh discoveries across priority sends.

    Only coalesce observations of the same canonical publisher URL, identical
    headline and identical source snippet. Keep every original observation
    in the surviving record. A modified headline or snippet stays eligible.
    This is source-identity deduplication, not a delivered-event checkpoint.
    """
    existing = {}
    for row in state.get("deferred_candidates") or []:
        item = candidate_from_record(row)
        existing[item.key] = dict(row)
    for item in items:
        existing.setdefault(item.key, deferred_candidate(item))
    groups = {}
    output = []
    for row in existing.values():
        item = candidate_from_record(row)
        identity = (item.canonical, normalize(item.title), normalize(item.text))
        if not item.canonical or identity not in groups:
            groups[identity] = row
            output.append(row)
            continue
        kept = groups[identity]
        observations = list(kept.get("duplicate_index_observations") or [])
        for observed in [row, *(row.get("duplicate_index_observations") or [])]:
            observation = {k: observed.get(k) for k in ("source", "url", "published", "reason", "retry_at")}
            if observation not in observations:
                observations.append(observation)
        kept["duplicate_index_observations"] = observations
    return output


def carry_retry_metadata(updated: dict, previous: dict) -> dict:
    # Retain source audit observations even when a new retry is scheduled.
    if previous.get("duplicate_index_observations"):
        updated["duplicate_index_observations"] = previous["duplicate_index_observations"]
    return updated


def observe_registry_clock(checkpoint: dict, current_trials: dict,
                           trial_errors: list[str], now: str, health: dict) -> None:
    checkpoint["last_attempt_health"] = health
    checkpoint["last_registry_attempt_kst"] = now
    if (not trial_errors and all(current_trials.get(nct, {}).get("overallStatus")
            and current_trials.get(nct, {}).get("lastUpdate") for nct in clinical_guard.TRIAL_IDS.values())):
        checkpoint["last_registry_check_kst"] = now
    if health.get("issuer_list_verified") is True:
        checkpoint["last_issuer_check_kst"] = now
    if health.get("regulatory_priority") == "verified" or (
            health.get("issuer_list_verified") is True and
            health.get("regulatory_priority") == "no_new_verified_priority"):
        checkpoint["last_regulatory_check_kst"] = now


def prepare_independent_batch(state: dict, items: list[Item], now: dt.datetime, related: dict | None = None, article_updates: dict | None = None):
    seen = set(state.get("seen") or [])
    semantic = set(state.get("seen_semantic") or [])
    events = set(state.get("seen_event_keys") or [])
    # Deferred originals remain eligible after falling out of the RSS window.
    existing = {candidate_from_record(row).key: row for row in merge_candidate_records(state, items)}
    queue = {}
    eligible = []
    regulatory_events = confirmed_event_keys(state)
    previously_related = state.get("verified_related_regulatory_sources") or {}
    if related is None:
        related = {}
    if article_updates is None:
        article_updates = {}
    delivered_articles = state.get("delivered_original_articles") or {}
    delivered_005 = clinical_guard.EVENT_005 in (state.get("verified_clinical_events") or {})
    for key, row in existing.items():
        item = candidate_from_record(row)
        ekey = event_key(item)
        prior = previously_related.get(key)
        if previous_related_matches(item, prior, state):
            continue
        audit = (audited_piper_observation(item, state, row) or audited_related_source(item, state, row)
                 or audited_jan02_source(item, state, row) or audited_paper_timeline(item, state, row)
                 or matching_audited_observation(item, state, row))
        if audit is not None:
            related[key] = audit
            continue
        if key in seen or item.semantic_key in semantic or (ekey and ekey in events):
            continue
        if delivered_005 and is_recovery_story(item):
            continue
        queue[key] = row
        retry = parse_published(row.get("retry_at", ""))
        direct_due = bool(direct_source_alias(item) and row.get("direct_source_revision") != DIRECT_SOURCE_REVISION)
        if retry and retry > now and not direct_due:
            continue
        eligible.append((item, row))
    ready_to_check = candidate_selection(eligible)

    def check(item):
        try:
            return item, prepare_candidate(item), ""
        except Exception as exc:
            # Do not log an exception URL containing private query credentials.
            return item, "", safe_candidate_error(exc)

    prepared = []
    accepted = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(check, ready_to_check))
    # Translate at most one representative of each new verified body.
    # A failed translation leaves every associated candidate retryable; it
    # cannot block independently verified originals or registry changes.
    to_render = {}
    for item, result, error in results:
        if not error and isinstance(result, VerifiedArticle):
            key = result.record["key"]
            if key not in delivered_articles and key not in article_updates:
                to_render.setdefault(key, result)

    def render_one(pair):
        key, article = pair
        try:
            return key, (render_verified_article(article), "")
        except Exception as exc:
            return key, ("", safe_candidate_error(exc))

    with ThreadPoolExecutor(max_workers=4) as pool:
        rendered = dict(pool.map(render_one, to_render.items()))

    for item, report, error in results:
        if not error and isinstance(report, VerifiedArticle):
            key = report.record["key"]
            if key in rendered and rendered[key][1]:
                error = rendered[key][1]
        if not error and isinstance(report, PriorityEvidence):
            key = report.record["key"]
            if report.record.get("registry_reference"):
                if same_registry_reference(report.record, state):
                    related[item.key] = {**report.record, "event": key,
                        "fingerprint": source_observation_fingerprint(item), "observation": queue[item.key],
                        "delivered_as_new_event": False}
                    queue.pop(item.key, None)
                    continue
                error = "registry_reference_checkpoint_changed"
            also = report.record.get("also_related_event")
            if key in regulatory_events and (not also or also in regulatory_events):
                related[item.key] = {"event": key, "status": report.record.get("status", "verified_same_regulatory_event"),
                                     "source": report.record["source"], "publication": report.record["publication"],
                                     "fingerprint": source_observation_fingerprint(item),
                                     "observation": queue[item.key], "delivered_as_new_event": False,
                                     **{k: report.record[k] for k in ("also_related_event", "context", "audit_source") if k in report.record}}
                queue.pop(item.key, None)
                continue
            error = error or "official_regulatory_event_pending"
        if (not error and isinstance(report, VerifiedArticle)
                and report.record.get("kind") == "historical_clinical_detail"
                and clinical_guard.PRIORITY_001_KEY not in regulatory_events):
            error = "prior_priority_receipt_unverified"
        if error:
            attempts = int(queue[item.key].get("attempt_count") or 0) + 1
            delay = min(24*60, RETRY_MINUTES * 2**min(attempts-1, 6))
            queue[item.key] = carry_retry_metadata(deferred_candidate(
                item, error, (now + dt.timedelta(minutes=delay)).isoformat(timespec="seconds")), queue[item.key])
            queue[item.key]["attempt_count"] = attempts
            if direct_source_alias(item):
                queue[item.key]["direct_source_revision"] = DIRECT_SOURCE_REVISION
            continue
        original = report.record if isinstance(report, VerifiedArticle) else None
        if original is not None:
            original_key = original["key"]
            if original_key in delivered_articles:
                related[item.key] = {"event": original_key, "status": "same_receipt_verified_original_body",
                    "source": original["source"], "publication": original["publication"],
                    "fingerprint": source_observation_fingerprint(item), "observation": queue[item.key],
                    "delivered_as_new_event": False}
                queue.pop(item.key, None)
                continue
            if original_key in article_updates:
                # A second copy in this same batch can only be removed on
                # receipt of the first copy. Keep it in the live retry queue.
                accepted.append(item.key)
                continue
            report = rendered[original_key][0]
        detail = bool(original and original.get("kind") == "historical_clinical_detail")
        ekey = None if detail else event_key(item)
        # Multiple independently read copies in this batch may share one
        # clinical-event key; only the reported one advances it on receipt.
        if not detail and (item.semantic_key in semantic or (ekey and ekey in events)):
            accepted.append(item.key)
            continue
        prepared.append(report)
        if original is not None:
            article_updates[original["key"]] = original
        accepted.append(item.key)
        seen.add(item.key)
        semantic.add(item.semantic_key)
        if ekey:
            events.add(ekey)
    # Keep even ready candidates in the live retry queue until the sender's
    # existing receipt gate promotes PENDING. A failure cannot lose them.
    retry_rows = list(queue.values())
    remaining = [row for key, row in queue.items() if key not in accepted]
    return prepared, seen, semantic, events, retry_rows, remaining


def build_verified_batch(reports: list[str], trial_changes: list[str], deferred: list[dict]) -> str:
    lines = [VERIFIED_BATCH_HEADER, *reports]
    if trial_changes:
        registry = ["**임상등록 변경**"]
        for change in trial_changes:
            nct = re.search(r"\bNCT\d{8}\b", change)
            if not nct or nct[0] not in clinical_guard.TRIAL_IDS.values():
                raise ValueError("unknown registry change")
            registry += [change, "- 원문: https://clinicaltrials.gov/study/" + nct[0], ""]
        lines.append("\n".join(registry).strip())
    if deferred:
        lines.append(f"■ 자료 확인 상태: 미확인 후보 {len(deferred)}건은 별도 재확인 중이며 이번 발송 완료 기록에 포함하지 않았습니다.")
    return "\n\n".join(lines).strip() + "\n"



def prepare_005_context(state: dict, today: dt.date) -> tuple[str, str]:
    if not clinical_guard.context_005_eligible(state, today):
        return "", "not_due"
    try:
        # Use the same first-party API used to verify the original report.
        row = clinical_guard.issuer_api_row(
            json.loads(fetch(clinical_guard.OFFICIAL_005_API, timeout=8)),
            clinical_guard.OFFICIAL_005_API,
        )
        from bio_korean_guard_strict_v2 import ensure_korean_text
        report = ensure_korean_text(clinical_guard.report_005_context(row))
        return report, "verified"
    except Exception as exc:
        # No fabricated event, no duplicate clinical result and no blocking
        # of other verified news. The supplemental key remains pending.
        return "", "source_or_format_incomplete:" + type(exc).__name__



@dataclass
class PriorityEvidence:
    record: dict


def read_priority_original() -> Item:
    """Read the exact issuer article independently of the general RSS queue."""
    url = clinical_guard.PRIORITY_001_URL
    slug = urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
    api = "https://www.merck.com/wp-json/wp/v2/news_item?" + urllib.parse.urlencode({
        "slug": slug, "_fields": "id,status,link,title,content,date_gmt",
    })
    try:
        rows = json.loads(fetch(api, timeout=8))
        if not isinstance(rows, list) or len(rows) != 1:
            raise ValueError("priority issuer API article missing")
        row = rows[0]
        if row.get("status") != "publish" or canonicalize_url(row.get("link", "")) != canonicalize_url(url):
            raise ValueError("priority issuer article identity mismatch")
        stamp = parse_published(row.get("date_gmt", ""))
        if stamp is None or stamp.date() != clinical_guard.PRIORITY_001_DAY:
            raise ValueError("priority issuer original date mismatch")
        title = strip_html((row.get("title") or {}).get("rendered", ""))
        body = strip_html((row.get("content") or {}).get("rendered", ""))
        if clinical_guard.priority_record_001(title, body, url, stamp.date()):
            return Item("Merck 공식", title, url, stamp.isoformat(), body)
    except Exception:
        pass
    from qlex_telegram_send import fetch_response, extract_article_text
    page, final, ctype = fetch_response(url, timeout=12)
    if canonicalize_url(final or url) != canonicalize_url(url):
        raise ValueError("priority issuer page redirected to different article")
    titles = re.findall(r"<h1\b[^>]*>(.*?)</h1>", page, re.I | re.S)
    title = next((strip_html(x) for x in titles if clinical_guard.priority_title_001(strip_html(x))), "")
    day = clinical_guard.article_publication_day(page, url)
    if day is None:
        # Only the exact visible original dateline on this article is accepted.
        plain = strip_html(page)
        m = re.search(r"\bDecember\s+22,\s+2026\s+6:45\s+am\s+EST\b", plain, re.I)
        if m:
            day = clinical_guard.PRIORITY_001_DAY
    body = extract_article_text(page)
    if day != clinical_guard.PRIORITY_001_DAY or not clinical_guard.priority_record_001(title, body, url, day):
        raise ValueError("priority official original/date/action incomplete")
    return Item("Merck 공식", title, url, day.isoformat(), body)


def prepare_priority_reports(state: dict, candidates: list[Item], today: dt.date):
    """Independent first-party milestone lane; no old article may consume it."""
    delivered = state.get("verified_regulatory_events") or {}
    originals = [item for item in candidates
                 if item.source == "Merck 공식"
                 and clinical_guard.priority_title_001(item.title)]
    need_known = (clinical_guard.PRIORITY_001_KEY not in delivered
                  and 0 <= (today - clinical_guard.PRIORITY_001_DAY).days <= NEWS_MAX_AGE_DAYS
                  and (clinical_guard.legacy_priority_001_receipt(state)
                       or any(clinical_guard.priority_title_001(item.title) for item in candidates)))
    found = {}
    failed = False

    def inspect(item):
        nonlocal failed
        stamp = parse_published(item.published)
        if stamp is None or not 0 <= (today - stamp.date()).days <= NEWS_MAX_AGE_DAYS:
            failed = True
            return
        record = clinical_guard.priority_record_001(item.title, item.text, item.url, stamp.date())
        if record is None:
            failed = True
            return
        if record["key"] not in delivered:
            found[record["key"]] = (record, item.text)

    for item in originals:
        inspect(item)
    if need_known and clinical_guard.PRIORITY_001_KEY not in found:
        try:
            inspect(read_priority_original())
        except Exception:
            failed = True
    reports, records = [], {}
    from bio_korean_guard_strict_v2 import ensure_korean_text
    for key, (record, body) in sorted(found.items()):
        try:
            reports.append(ensure_korean_text(clinical_guard.report_priority_001(
                record, body, legacy=(key == clinical_guard.PRIORITY_001_KEY
                                      and clinical_guard.legacy_priority_001_receipt(state)))))
            records[key] = record
        except Exception:
            failed = True
    status = "verified" if records and not failed else "partial" if records else "source_incomplete" if failed else "no_new_verified_priority"
    return reports, records, status


def write_priority_batch(state: dict, reports: list[str], records: dict, status: str) -> None:
    pending = dict(state)
    events = dict(state.get("verified_regulatory_events") or {})
    events.update(records)
    pending["verified_regulatory_events"] = events
    pending["last_regulatory_check_kst"] = dt.datetime.now(KST).isoformat(timespec="seconds")
    pending["regulatory_source_status"] = status
    pending["last_regulatory_scan_health"] = {"news_succeeded": SOURCE_SUCCEEDED, "news_failed": len(SOURCE_ERRORS)}
    # Existing report/checkpoint binding, Telegram recipient and message-ID
    # verification promote this PENDING only after actual delivery.
    report = build_verified_batch(reports, [], state.get("deferred_candidates") or [])
    pending["verified_generic_report_sha256"] = clinical_guard.report_digest(report)
    pending.pop("verified_report_sha256", None)
    ALERT.write_text(report, encoding="utf-8")
    PENDING.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    STATUS.write_text("인티스메란 공식 허가 단계 검증 — 기존 기사 대기열과 분리, 발송 확인 전 상태 미확정\n", encoding="utf-8")


def candidate_selection(eligible: list[tuple[Item, dict]]) -> list[Item]:
    # Reserve slots for fresh discoveries and for due retries. Old failures
    # cannot monopolize every run, and new arrivals cannot starve old records.
    fresh = [(item, row) for item, row in eligible if not row.get("reason")]
    retries = [(item, row) for item, row in eligible if row.get("reason")]
    floor = dt.datetime.min.replace(tzinfo=UTC)
    fresh.sort(key=lambda pair: (pair[0].source == "Merck 공식",
                                 clinical_guard.priority_title_001(pair[0].title),
                                 parse_published(pair[0].published) or floor), reverse=True)
    retries.sort(key=lambda pair: parse_published(pair[1].get("retry_at", "")) or floor)
    half = MAX_CANDIDATES_PER_RUN // 2
    first = min(len(fresh), half)
    second = min(len(retries), half)
    selected = fresh[:first] + retries[:second]
    selected += (fresh[first:] + retries[second:])[:MAX_CANDIDATES_PER_RUN-len(selected)]
    return [item for item, _ in selected]


def save_registry_attempt(current_trials: dict, trial_errors: list, now: str, health: dict) -> None:
    # This metadata records actual source coverage, not overall success.
    # Only called when there is no material registry change waiting for POST.
    from intismeran_structured_telegram_send import atomic_json
    live = load_state()
    observe_registry_clock(live, current_trials, trial_errors, now, health)
    if live.get("last_registry_check_kst") == now:
        live["trials"] = current_trials
    atomic_json(STATE, live)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    ALERT.unlink(missing_ok=True)
    PENDING.unlink(missing_ok=True)
    state = load_state()
    if state.get("intismeran_delivery_pending"):
        STATUS.write_text("이전 인티스메란 전송 응답 미확인 — 발송 기록 대조 전 자동 재발송 금지\n", encoding="utf-8")
        print("intismeran delivery_unconfirmed: previous receipt requires reconciliation")
        return 2
    candidates = [x for x in collect() if is_recent(x) and is_relevant(x)]
    priority_reports, priority_records, priority_status = prepare_priority_reports(state, candidates, dt.datetime.now(KST).date())
    recovery, recovery_status = recover_bladder_005(state, candidates)
    if recovery and not priority_reports and state.get("initialized"):
        write_recovery_report(state, recovery)
        return 0
    items = [x for x in candidates if not is_recovery_story(x)]
    with ThreadPoolExecutor(max_workers=5) as pool:
        current_trials = dict(zip(clinical_guard.TRIAL_IDS.values(),
                                  pool.map(trial_snapshot, clinical_guard.TRIAL_IDS.values())))
    previous_trials = state.get("trials") or {}
    trial_errors = [nct for nct, snap in current_trials.items() if snap.get("error")]
    current_trials = {**previous_trials, **{nct: snap for nct, snap in current_trials.items() if not snap.get("error")}}

    seen = set(state.get("seen") or [])
    seen_semantic = set(state.get("seen_semantic") or [])
    seen_events = set(state.get("seen_event_keys") or [])
    now = dt.datetime.now(KST).isoformat(timespec="seconds")

    if not state.get("initialized"):
        if SOURCE_SUCCEEDED == 0 or trial_errors:
            STATUS.write_text("인티스메란 초기 조회 불완전 — 기준선을 생성하지 않음\n", encoding="utf-8")
            return 2
        state["initialized"] = True
        state["initialized_at_kst"] = now
        state["seen"] = cap({x.key for x in items})
        state["seen_semantic"] = cap({x.semantic_key for x in items})
        state["seen_event_keys"] = cap({k for x in items if (k := event_key(x))})
        state["trials"] = current_trials
        state["last_check_kst"] = now
        PENDING.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        STATUS.write_text("Intismeran 감시 초기 기준선 저장 완료 — 기존 2b상 자료는 새 알림으로 보내지 않음.\n", encoding="utf-8")
        return 0

    # Migration from pre-event-dedupe state: mark all currently visible repeated stories as already represented.
    if "seen_event_keys" not in state:
        seen_events.update(k for x in items if (k := event_key(x)))

    related = {}
    article_updates = {}
    if priority_reports:
        # A verified priority report must not wait for eight unrelated article
        # translations. Registry queries above still run, and the entire
        # remaining queue survives for the next actual scan.
        prepared = list(priority_reports)
        retry_rows = merge_candidate_records(state, items)
        remaining = [row for row in retry_rows
                     if candidate_from_record(row).key not in seen]
    else:
        prepared, seen, seen_semantic, seen_events, retry_rows, remaining = prepare_independent_batch(
            state, items, dt.datetime.now(UTC), related, article_updates)
    retry_health = {"unverified": sum(bool(row.get("reason")) for row in remaining),
                    "deferred": len(remaining), "prepared": len(prepared)}
    # State is a shallow copy after any metadata-only persistence; receipt and
    # existing success history must never be replaced by candidate keys.
    if retry_rows or state.get("deferred_candidates") or related:
        persist_deferred_only(state, retry_rows, retry_health, related)
    state = dict(state)
    if related:
        state["verified_related_regulatory_sources"] = {**(state.get("verified_related_regulatory_sources") or {}), **related}
    state["deferred_candidates"] = remaining
    state["candidate_retry_health"] = retry_health
    if article_updates:
        # Only PENDING receives these delivery-dependent records. The existing
        # verified Telegram receipt gate is required to publish this state.
        state["delivered_original_articles"] = {**(state.get("delivered_original_articles") or {}), **article_updates}
    if priority_records:
        state["verified_regulatory_events"] = {**(state.get("verified_regulatory_events") or {}), **priority_records}
        state["regulatory_source_status"] = priority_status
        state["last_regulatory_scan_health"] = {"news_succeeded": SOURCE_SUCCEEDED, "news_failed": len(SOURCE_ERRORS)}
    context, context_status = prepare_005_context(state, dt.datetime.now(KST).date())
    if context:
        prepared.insert(0, context)
        # Only the existing confirmed Telegram receipt promotes PENDING.
        # This key is distinct from the original December 17 trial event.
        supplements = dict(state.get("supplemental_reports") or {})
        supplements[clinical_guard.CONTEXT_005_KEY] = {
            "event": clinical_guard.EVENT_005,
            "kind": "dated_context_supplement",
            "source": clinical_guard.OFFICIAL_005_URL,
        }
        state["supplemental_reports"] = supplements

    trial_changes: list[str] = []
    for nct, snap in current_trials.items():
        prev = previous_trials.get(nct) or {}
        labels = {"overallStatus": "모집 상태", "enrollment": "등록 인원", "enrollmentType": "인원 구분",
                  "primaryCompletion": "주요 평가 완료일", "completion": "전체 완료일"}
        status_ko = {"RECRUITING": "모집 중", "ACTIVE_NOT_RECRUITING": "진행 중·신규 모집 종료",
                     "NOT_YET_RECRUITING": "모집 전", "COMPLETED": "완료", "SUSPENDED": "일시 중단",
                     "TERMINATED": "조기 종료", "WITHDRAWN": "철회", "ENROLLING_BY_INVITATION": "초청 모집",
                     "ESTIMATED": "예상", "ACTUAL": "실제", "UNKNOWN": "미확인"}
        for field, label in labels.items():
            before, after = prev.get(field), snap.get(field)
            if before not in (None, "") and after in (None, ""):
                snap[field] = before
            elif before not in (None, "") and after not in (None, "") and before != after:
                trial_changes.append(f"{nct} {label}: {status_ko.get(before, before)} → {status_ko.get(after, after)}")

    state.pop("verified_generic_report_sha256", None)
    if prepared or trial_changes:
        report = build_verified_batch(prepared, trial_changes, remaining)
        state["verified_generic_report_sha256"] = clinical_guard.report_digest(report)
        ALERT.write_text(report, encoding="utf-8")
    elif ALERT.exists():
        ALERT.unlink()

    state["seen"] = cap(seen)
    state["seen_semantic"] = cap(seen_semantic)
    state["seen_event_keys"] = cap(seen_events)
    state["trials"] = current_trials
    state["last_check_kst"] = now
    state["source_health"] = {"news_succeeded": SOURCE_SUCCEEDED, "news_failed": len(SOURCE_ERRORS),
                              "trial_failed": trial_errors, "bladder_005": recovery_status,
                              "candidate_retry": retry_health, "context_005": context_status,
                              "regulatory_priority": priority_status, "issuer_list_verified": ISSUER_QUERY_OK,
                              "news_error_details": list(SOURCE_ERRORS),
                              "news_schema_recoveries": list(SOURCE_RECOVERIES)}
    observe_registry_clock(state, current_trials, trial_errors, now, state["source_health"])
    state.pop("verified_report_sha256", None)
    if not ALERT.exists() and (remaining or SOURCE_SUCCEEDED == 0 or SOURCE_ERRORS or trial_errors
            or priority_status in ("source_incomplete", "partial")
            or context_status.startswith("source_or_format_incomplete")
            or recovery_status in ("source_or_event_verification_incomplete", "official_trial_verification_failed")):
        save_registry_attempt(current_trials, trial_errors, now, state["source_health"])
        detail = "인티스메란 조회 불완전 — 새 발표 없음으로 판정하지 않음; " + str(state["source_health"])
        STATUS.write_text(detail + "\n", encoding="utf-8")
        print(f"Intismeran candidate verification incomplete; deferred={len(remaining)}; trial_errors={len(trial_errors)}; source_failed={len(SOURCE_ERRORS)}", flush=True)
        return 2
    # Do not call this full source coverage simply because a verified alert
    # was ready to send. The shared receipt gate still promotes only PENDING.
    if not (remaining or SOURCE_ERRORS or trial_errors or SOURCE_SUCCEEDED == 0
            or priority_status in ("source_incomplete", "partial")
            or context_status.startswith("source_or_format_incomplete")
            or recovery_status in ("source_or_event_verification_incomplete", "official_trial_verification_failed")):
        state["last_complete_check_kst"] = now
    PENDING.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    STATUS.write_text(
        f"인티스메란 조회 {'일부 실패' if SOURCE_ERRORS or trial_errors or remaining or context_status.startswith('source_or_format_incomplete') or recovery_status.endswith('incomplete') or recovery_status.endswith('failed') else '완료'} — {now}; 신규={len(prepared)}, 미확인·보류={len(remaining)}, 임상등록변경={len(trial_changes)}, 사건중복키={len(seen_events)}; 자료상태={state['source_health']}\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    import sys
    if "--self-test" in sys.argv:
        clinical_guard.self_test()
        raise SystemExit(0)
    raise SystemExit(main())

