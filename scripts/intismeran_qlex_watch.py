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


def rss(query: str, engine: str) -> list[Item]:
    if engine == "Google News":
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    else:
        url = "https://www.bing.com/news/search?" + urllib.parse.urlencode({"q": query, "format": "rss"})
    root = ET.fromstring(fetch(url, timeout=8))
    if root.tag.rsplit("}", 1)[-1].lower() not in ("rss", "feed"):
        raise ValueError("invalid news feed")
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
SOURCE_SUCCEEDED = 0
ISSUER_QUERY_OK: bool | None = None


def collect() -> list[Item]:
    global SOURCE_SUCCEEDED, ISSUER_QUERY_OK
    SOURCE_ERRORS.clear()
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
                SOURCE_ERRORS.append(f"{engine} {q}: {type(exc).__name__}")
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


def prepare_candidate(item: Item) -> str | PriorityEvidence:
    import intismeran_structured_telegram_send as sender
    from bio_korean_guard_strict_v2 import ensure_korean_text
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
    if clinical_guard.priority_title_001(item.title):
        # A verified reprint is compared with a confirmed official milestone
        # by the caller; it cannot silently turn into a melanoma results alert.
        record = clinical_guard.priority_record_001(item.title, body, resolved, day, require_issuer=False)
        if record is None:
            raise ValueError("priority article action/date evidence incomplete")
        return PriorityEvidence(record)
    report = sender.build_structured_summary(item.title, body, resolved, day)
    if not report.strip():
        raise ValueError("verified article summary empty")
    # Language errors are also confined to this candidate before any send.
    return ensure_korean_text(report)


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


def prepare_independent_batch(state: dict, items: list[Item], now: dt.datetime, related: dict | None = None):
    seen = set(state.get("seen") or [])
    semantic = set(state.get("seen_semantic") or [])
    events = set(state.get("seen_event_keys") or [])
    # Deferred originals remain eligible after falling out of the RSS window.
    existing = {candidate_from_record(row).key: row for row in merge_candidate_records(state, items)}
    queue = {}
    eligible = []
    regulatory_events = state.get("verified_regulatory_events") or {}
    previously_related = state.get("verified_related_regulatory_sources") or {}
    if related is None:
        related = {}
    delivered_005 = clinical_guard.EVENT_005 in (state.get("verified_clinical_events") or {})
    for key, row in existing.items():
        item = candidate_from_record(row)
        ekey = event_key(item)
        if key in seen or key in previously_related or item.semantic_key in semantic or (ekey and ekey in events):
            continue
        if delivered_005 and is_recovery_story(item):
            continue
        queue[key] = row
        retry = parse_published(row.get("retry_at", ""))
        if retry and retry > now:
            continue
        eligible.append((item, row))
    ready_to_check = candidate_selection(eligible)

    def check(item):
        try:
            return item, prepare_candidate(item), ""
        except Exception as exc:
            # Do not log an exception URL containing private query credentials.
            return item, "", type(exc).__name__

    prepared = []
    accepted = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(check, ready_to_check))
    for item, report, error in results:
        if not error and isinstance(report, PriorityEvidence):
            key = report.record["key"]
            if key in regulatory_events:
                related[item.key] = {"event": key, "status": "verified_same_regulatory_event",
                                     "source": report.record["source"], "publication": report.record["publication"]}
                queue.pop(item.key, None)
                continue
            error = "official_regulatory_event_pending"
        if error:
            attempts = int(queue[item.key].get("attempt_count") or 0) + 1
            delay = min(24*60, RETRY_MINUTES * 2**min(attempts-1, 6))
            queue[item.key] = carry_retry_metadata(deferred_candidate(
                item, error, (now + dt.timedelta(minutes=delay)).isoformat(timespec="seconds")), queue[item.key])
            queue[item.key]["attempt_count"] = attempts
            continue
        ekey = event_key(item)
        # Multiple independently read copies in this batch may share one
        # clinical-event key; only the reported one advances it on receipt.
        if item.semantic_key in semantic or (ekey and ekey in events):
            accepted.append(item.key)
            continue
        prepared.append(report)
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
            state, items, dt.datetime.now(UTC), related)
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
                              "regulatory_priority": priority_status, "issuer_list_verified": ISSUER_QUERY_OK}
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

