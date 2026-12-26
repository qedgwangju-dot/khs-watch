from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
from email.utils import parsedate_to_datetime
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE = ROOT / "data" / "optogenetics_translation_watch_state.json"
PENDING = ROOT / "out" / "optogenetics_translation_watch_pending_state.json"
ALERT = ROOT / "out" / "optogenetics_translation_alert.md"
STATUS = ROOT / "out" / "optogenetics_translation_status.md"

KST = ZoneInfo("Asia/Seoul")
UA = "Mozilla/5.0 (compatible; khs-watch-optogenetics/1.0)"

KI_NOBEL = "https://news.ki.se/the-2026-nobel-prize-in-physiology-or-medicine-to-peter-hegemann-georg-nagel-and-karl-deisseroth"
NANOSCOPE_NEWS = "https://nanostherapeutics.com/nanoscope-press-release/"
RAY_NEWS = "https://raytherapeutics.com/category/press-release/"
RAY_FEED = "https://raytherapeutics.com/feed/"
RAY_GOOGLE_QUERY = '"Ray Therapeutics" (RTx-015 OR RTx-021 OR optogenetic) (FDA OR EMA OR RMAT OR PRIME OR trial OR phase OR dosing OR data OR results OR financing OR partnership)'
GENSIGHT_NEWS = "https://www.gensight-biologics.com/investors/financial-press-releases/"
RESTORE_VISION_NEWS = "https://restore-vis.com/en/news/2026/"
AUGELUX_NEWS = "https://www.augeluxtherapeutics.com/en/news/"
MAPLIGHT_RSS = "https://ir.maplightrx.com/rss/news-releases.xml"
MAPLIGHT_NEWS = "https://ir.maplightrx.com/news-events/news-releases"
MAPLIGHT_TRACK_VERSION = 3
MAPLIGHT_INVALID_PLANNED_KEYS = {
    "maplight|ml007|vista-results",
    "maplight|ml007|zephyr2-results",
}
MAPLIGHT_BASELINE_MILESTONES = {
    "maplight|nobel-optogenetics-bridge",
    "maplight|ml007|zephyr-phase2-positive",
    "maplight|ml004|iris-phase2-results",
    "maplight|ml007|adp-fast-track",
    "maplight|financing|pipe-150m",
    "maplight|portfolio|discovery-paused",
}
JRCT_RV001 = "https://jrct.mhlw.go.jp/en-latest-detail/jRCT2033240611"
JRCT_RV001_PORTAL = "https://rctportal.mhlw.go.jp/en/detail?trial_id=jRCT2033240611"

TRIALS = {
    "NCT06460844": {"company": "Ray Therapeutics", "program": "RTx-015"},
    "NCT07439887": {"company": "Ray Therapeutics", "program": "RTx-021/AURORA"},
    "NCT06162585": {"company": "Nanoscope Therapeutics", "program": "MOGENRY/MCO-010 장기추적"},
    "NCT04945772": {"company": "Nanoscope Therapeutics", "program": "MOGENRY/MCO-010 RESTORE"},
    "NCT05417126": {"company": "Nanoscope Therapeutics", "program": "MOGENRY/MCO-010 STARLIGHT"},
    "NCT03326336": {"company": "GenSight Biologics", "program": "GS030"},
    "NCT04278131": {"company": "Bionic Sight", "program": "BS01"},
    "NCT06292650": {"company": "Augelux Therapeutics", "program": "ZM-02/MOON"},
    "NCT07282457": {"company": "Augelux Therapeutics", "program": "ZM-02/PRISM"},
}

COMPANY_SOURCES = [
    ("Nanoscope Therapeutics", NANOSCOPE_NEWS, ("mogenry", "mco-010", "sonpiretigene", "optogen")),
    ("GenSight Biologics", GENSIGHT_NEWS, ("gs030", "optogen")),
    ("Restore Vision", RESTORE_VISION_NEWS, ("rv-001", "optogen", "chimeric rhodopsin")),
    ("Augelux Therapeutics", AUGELUX_NEWS, ("zm-02", "optogen", "moon", "prism")),
]

ACTION_TERMS = (
    "fda", "bla", "pdufa", "approval", "approved", "acceptance", "accepted", "priority review",
    "complete response", "crl", "rmat", "prime", "pmda", "mhlw", "nda", "sakigake",
    "phase 1", "phase 2", "phase 3", "phase 2/3", "clinical trial", "trial", "dosing", "dosed",
    "patient", "topline", "data", "results", "endpoint", "manufacturing", "commercial",
    "launch", "partnership", "license", "licensing", "financing", "series b", "series c",
    "first patient", "first-in-human", "interim", "52-week", "52 week", "ind clearance", "ind cleared",
    "orphan drug", "grant", "cgmp", "commercial supply", "priority review", "late-stage", "late stage",
    "advisory committee", "adcom", "clinical hold", "hold lifted", "serious adverse event", "sae",
    "fast track", "end-of-phase 2", "end of phase 2", "eop2", "registrational",
    "dose-limiting toxicity", "dlt", "inspection", "pre-approval inspection", "cmc", "validation",
)

RETINAL_TERMS = (
    "retina", "retinal", "retinitis", "vision", "visual", "blind", "stargardt",
    "choroideremia", "macular", "geographic atrophy", "eye", "ophthalm",
)


class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href = ""
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() == "a":
            self._href = dict(attrs).get("href", "")
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._href:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href:
            text = " ".join(" ".join(self._text).split())
            if text:
                self.links.append((text, self._href))
            self._href = ""
            self._text = []


def fetch_text(url: str, timeout: int = 25) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        raw = response.read(2_000_000)
        enc = response.headers.get_content_charset() or "utf-8"
    return raw.decode(enc, errors="replace")



MAPLIGHT_TRANSIENT_HTTP = {408, 425, 429, 500, 502, 503, 504}


def source_error_detail(exc: Exception) -> str:
    """Keep diagnostics useful without logging response bodies or credentials."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTPError status={exc.code} retryable={str(exc.code in MAPLIGHT_TRANSIENT_HTTP).lower()}"
    if isinstance(exc, urllib.error.URLError):
        return f"URLError reason={type(exc.reason).__name__}"
    if isinstance(exc, MapLightFetchError):
        return str(exc)
    if isinstance(exc, ValueError) and str(exc).startswith(("MapLight ClinicalTrials", "MapLight discovery")):
        return f"ValueError: {exc}"
    return type(exc).__name__


class MapLightFetchError(RuntimeError):
    pass


def maplight_retry_delay(exc: Exception, attempt: int) -> float | None:
    """Retry transient failures only, respecting a bounded Retry-After budget."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code not in MAPLIGHT_TRANSIENT_HTTP:
            return None
        retry_after = (exc.headers or {}).get("Retry-After")
        if retry_after:
            try:
                delay = float(retry_after)
            except ValueError:
                try:
                    when = parsedate_to_datetime(retry_after)
                    if when.tzinfo is None:
                        when = when.replace(tzinfo=dt.timezone.utc)
                    delay = max(0.0, (when - dt.datetime.now(dt.timezone.utc)).total_seconds())
                except (TypeError, ValueError, OverflowError):
                    return None
            # Do not retry sooner than the provider permits; defer to a later run.
            if not 0 <= delay <= 30:
                return None
            return max(delay, float(2 ** attempt))
    elif not isinstance(exc, (TimeoutError, ConnectionError)):
        if not isinstance(exc, urllib.error.URLError) or not isinstance(exc.reason, (TimeoutError, ConnectionError)):
            return None
    return float(2 ** attempt)


def fetch_maplight_rss() -> str:
    for attempt in range(3):
        try:
            return fetch_text(MAPLIGHT_RSS, timeout=35)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            delay = maplight_retry_delay(exc, attempt)
            if delay is None or attempt == 2:
                raise MapLightFetchError(
                    f"{source_error_detail(exc)} attempts={attempt + 1}; source={MAPLIGHT_RSS}"
                ) from exc
            time.sleep(delay)



def fetch_maplight_official_html_as_rss() -> str:
    """Restore official news coverage after a 403, without accepting partial archives.

    The source remains MapLight's own investor-relations site. Fail closed on
    missing pagination, missing releases, or unreadable release details.
    """
    found: dict[str, str] = {}
    total: int | None = None
    for page in range(5):
        index_url = MAPLIGHT_NEWS if page == 0 else f"{MAPLIGHT_NEWS}?page={page}"
        index_html = fetch_text(index_url, timeout=35)
        index_plain = clean(re.sub(r"<[^>]*>", " ", index_html))
        count = re.search(
            r"(?:Displaying|Showing)\s+(\d+)\s*(?:-|–|to)\s*(\d+)\s+of\s+(\d+)",
            index_plain, re.I,
        )
        if not count:
            raise MapLightFetchError("MapLight official news index count unavailable; refusing partial coverage")
        first, last, reported_total = map(int, count.groups())
        if not 1 <= reported_total <= 40 or first != len(found) + 1 or not first <= last <= reported_total:
            raise MapLightFetchError("MapLight official news pagination inconsistent; refusing partial coverage")
        if total is None:
            total = reported_total
        elif reported_total != total:
            raise MapLightFetchError("MapLight official news count changed mid-collection")

        parser = LinkParser()
        parser.feed(index_html)
        page_entries: dict[str, str] = {}
        for title, href in parser.links:
            url = urljoin(index_url, html.unescape(href))
            parsed = urllib.parse.urlparse(url)
            if (
                parsed.scheme != "https"
                or parsed.netloc.lower() != "ir.maplightrx.com"
                or "/news-releases/news-release-details/" not in parsed.path
            ):
                continue
            title = clean(title)
            if len(title) < 25 or title.lower() in {"read more", "pdf version"}:
                continue
            page_entries.setdefault(url, title)
        if len(page_entries) != last - first + 1 or any(url in found for url in page_entries):
            raise MapLightFetchError("MapLight official news index items incomplete or duplicated")
        found.update(page_entries)
        if len(found) == total:
            break
    if total is None or len(found) != total:
        raise MapLightFetchError("MapLight official news pagination incomplete; refusing checkpoint")

    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "MapLight Therapeutics official news releases"
    for url, title in found.items():
        detail = fetch_text(url, timeout=35)
        detail = re.sub(r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>", " ", detail, flags=re.I | re.S)
        text = clean(re.sub(r"<[^>]+>", " ", detail))
        offset = text.casefold().find(title.casefold())
        if offset < 0:
            raise MapLightFetchError("MapLight official news detail title mismatch; refusing checkpoint")
        body = text[offset:]
        for stop in ("About MapLight Therapeutics", "Investor Contact", "Subscribe to our Email Alerts"):
            position = body.casefold().find(stop.casefold(), len(title))
            if position >= 150:
                body = body[:position]
                break
        if len(body) < 140 or "maplight" not in body.lower():
            raise MapLightFetchError("MapLight official news detail body incomplete; refusing checkpoint")
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = title
        ET.SubElement(item, "link").text = url
        ET.SubElement(item, "description").text = body[:60000]
    return ET.tostring(rss, encoding="unicode")


def fetch_json(url: str, timeout: int = 25) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def clean(value: str) -> str:
    return " ".join(html.unescape(value or "").split())


def key_for(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


def load_state() -> dict:
    if not STATE.exists():
        return {}
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or type(state.get("initialized")) is not bool:
            raise ValueError("initialized flag missing or invalid")
        if state["initialized"]:
            for key in ("seen_event_keys",):
                if not isinstance(state.get(key), list) or any(not isinstance(item, str) for item in state[key]):
                    raise ValueError("dedupe checkpoint missing or invalid")
            if not isinstance(state.get("trial_snapshots"), dict):
                raise ValueError("trial checkpoint missing or invalid")
            version = state.get("maplight_track_version", 0)
            if type(version) is not int:
                raise ValueError("MapLight version is invalid")
            if version:
                if not isinstance(state.get("maplight_trial_snapshots"), dict):
                    raise ValueError("MapLight trial checkpoint missing or invalid")
                keys = state.get("maplight_seen_milestone_keys")
                if not isinstance(keys, list) or any(not isinstance(key, str) for key in keys):
                    raise ValueError("MapLight dedupe checkpoint missing or invalid")
        return state
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeError("Optogenetics persisted state is invalid; refusing rebaseline") from exc


def save_json(path: pathlib.Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def classify_press(title: str) -> tuple[str, str]:
    low = title.lower()
    if "end-of-phase 2" in low or "end of phase 2" in low or "eop2" in low:
        return "FDA 임상2상 종료 미팅", "FDA와 후기임상 설계·허가 경로를 조율하는 임상2상 종료 미팅 단계 변화"
    if "fast track" in low:
        return "FDA Fast Track", "FDA 신속개발·심사 지원 지정으로 규제 시간표가 구체화"
    if "clinical hold" in low:
        return "임상 보류", "규제기관 임상 보류로 개발 일정·안전성 위험이 확대"
    if "hold lifted" in low:
        return "임상 보류 해제", "규제기관 임상 보류 해제로 임상 재개 가능"
    if "advisory committee" in low or "adcom" in low:
        return "FDA 자문위원회", "FDA 자문위원회 일정·권고가 허가 확률과 심사 시간표를 변경"
    if "serious adverse event" in low or re.search(r"\bsae\b", low) or "dose-limiting toxicity" in low or re.search(r"\bdlt\b", low):
        return "임상 안전성", "중대한 이상반응 또는 용량제한독성 변화"
    if "pre-approval inspection" in low or ("inspection" in low and ("fda" in low or "manufactur" in low)) or re.search(r"\bcmc\b", low):
        return "CMC·제조심사", "허가 전 제조·품질·CMC 심사 또는 실사 단계 변화"
    if ("fda" in low and "bla" in low and ("accept" in low or "file" in low)):
        return "FDA 허가심사", "FDA가 생물의약품 허가신청(BLA)을 접수·심사 단계로 전환"
    if "ind" in low and ("clear" in low or "cleared" in low):
        return "IND 임상허가", "규제기관이 임상시험계획(IND)을 허용해 인간 임상 진입이 가능해짐"
    if "first patient" in low or "first-in-human" in low or "first in human" in low:
        return "첫 환자 투여", "최초 인간 투여 또는 첫 환자 투여로 임상 실행 단계 진입"
    if "pdufa" in low:
        return "FDA 심사기한", "FDA 심사기한(PDUFA) 또는 심사 일정 변화"
    if ("fda" in low and ("approval" in low or "approved" in low)):
        return "FDA 허가", "FDA 판매허가 결정"
    if "complete response" in low or re.search(r"\bcrl\b", low):
        return "FDA 보완요구", "FDA 보완요구서(CRL) 또는 허가 지연"
    if "pmda" in low and "priority" in low:
        return "일본 우선심사", "일본 PMDA 접수·우선심사 단계 변화"
    if "mhlw" in low and ("approval" in low or "approved" in low):
        return "일본 허가", "일본 후생노동성 허가 결정"
    if "rmat" in low:
        return "FDA RMAT", "FDA 재생의료첨단치료제(RMAT) 지정"
    if "prime" in low:
        return "EMA PRIME", "유럽의약품청(EMA) PRIME 지정"
    if re.search(r"phase\s*(?:2/3|3)", low):
        return "후기 임상", "2/3상·3상 진입 또는 임상 결과"
    if re.search(r"phase\s*2", low):
        return "2상 임상", "2상 진입 또는 임상 결과"
    if re.search(r"phase\s*1", low):
        return "1상 임상", "1상 진입·첫 환자 투여 또는 초기 결과"
    if any(x in low for x in ("topline", "endpoint", "results", "data")):
        return "임상 데이터", "유효성·안전성 임상 데이터 공개"
    if any(x in low for x in ("manufacturing", "commercial", "launch", "cgmp", "commercial supply")):
        return "상용화 준비", "제조·cGMP·상용공급·출시 준비 단계 변화"
    if any(x in low for x in ("partnership", "license", "licensing")):
        return "사업협력", "기술이전·라이선스·사업협력 변화"
    if any(x in low for x in ("financing", "series b", "series c", "grant")):
        return "개발자금", "임상·제조·상용화를 위한 신규 자금조달·지원금"
    return "광유전학 임상", "광유전학 임상·규제 단계 변화"


def program_label(company: str, low_title: str) -> str:
    if company == "MapLight Therapeutics":
        if "ml-007c-ma" in low_title or "zephyr" in low_title or "vista" in low_title:
            return "ML-007C-MA · 광유전학 기반 약물발굴(간접)"
        if "ml-004" in low_title or "iris" in low_title:
            return "ML-004 · 광유전학 기반 약물발굴(간접)"
        if "ml-009" in low_title:
            return "ML-009 · 광유전학 기반 회로지도 후속 파이프라인"
        if "ml-055" in low_title:
            return "ML-055 · 광유전학 기반 회로지도 후속 파이프라인"
        if "ml-021" in low_title:
            return "ML-021 · 광유전학 기반 회로지도 후속 파이프라인"
        return "회로지도 기반 약물발굴 · 광유전학 간접 상용화"
    if company == "Ray Therapeutics":
        return "RTx-015/RTx-021"
    if "mogenry" in low_title or "mco-010" in low_title:
        return "MOGENRY/MCO-010"
    if "rtx-015" in low_title or "rtx-021" in low_title:
        return "RTx-015/RTx-021"
    if "gs030" in low_title:
        return "GS030"
    return "광유전학"


# Publication age is independent of the time this job runs. A bounded
# 30-day catch-up is retained for missed material releases, with its original
# date displayed; undated, future and older archive entries cannot be news.
PRESS_MAX_AGE_DAYS = 30
PRESS_SOURCE_ERRORS: list[str] = []
# These three keys were added by run 48949364738 but were not in its eight
# transmitted report rows. Keep the historical keys, distinguish non-delivery.
AUDITED_UNSENT_20261212 = {
    "248eefc134d5efee57f03e1c", "c181e3156c2bcf601528b28d",
    "d33a97f1e6d1585363fcbc66",
}
COMPANY_KO = {
    "Nanoscope Therapeutics": "나노스코프 테라퓨틱스",
    "Ray Therapeutics": "레이 테라퓨틱스",
    "GenSight Biologics": "젠사이트 바이올로직스",
    "Restore Vision": "리스토어 비전",
    "Augelux Therapeutics": "아우젤룩스 테라퓨틱스",
    "Bionic Sight": "바이오닉 사이트",
    "MapLight Therapeutics": "MapLight",
}


def publication_day(value: str) -> str:
    value = clean(value)
    if not value:
        return ""
    try:
        return dt.date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (ValueError, TypeError, OverflowError):
        return ""


def url_publication_day(url: str) -> str:
    path = urllib.parse.urlsplit(url).path
    m = re.search(r"/(20\d{2})/(\d{2})/(\d{2})(?:/|$)", path)
    if m:
        return publication_day("-".join(m.groups()))
    # Augelux's release slugs begin with the original calendar date.
    # Use only this verified issuer-specific URL shape, not arbitrary dates
    # embedded in a report title or an uploaded PDF filename.
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host in {"www.augeluxtherapeutics.com", "augeluxtherapeutics.com"}:
        m = re.search(r"/news/press/(20\d{2}-\d{2}-\d{2})(?:-|/|$)", path)
        if m:
            return publication_day(m[1])
    return ""


def fresh_publication(day: str, now: dt.date | None = None) -> bool:
    try:
        age = ((now or dt.datetime.now(KST).date()) - dt.date.fromisoformat(day)).days
        return 0 <= age <= PRESS_MAX_AGE_DAYS
    except (ValueError, TypeError):
        return False


class PublishedMeta(HTMLParser):
    def __init__(self):
        super().__init__()
        self.dates = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        label = str(a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
        if tag.lower() == "meta" and label in {"article:published_time", "datepublished", "date_published", "pubdate", "publishdate"}:
            self.dates.append(publication_day(a.get("content") or ""))


def canonical_press_url(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    path = re.sub(r"^/(?:en|ja)(?=/20\d{2}/)", "", p.path).rstrip("/")
    # Keep functional queries (some official announcements use an id), drop tracking.
    query = urllib.parse.urlencode([(k, v) for k, v in urllib.parse.parse_qsl(p.query)
                                  if not k.lower().startswith("utm_")])
    return urllib.parse.urlunsplit(("https", p.netloc.lower().removeprefix("www."), path, query, ""))


def same_official_host(url: str, domain: str) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    domain = domain.lower().removeprefix("www.")
    return host == domain or host.endswith("." + domain)


def fetch_press_detail(url: str, domain: str) -> tuple[str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=12) as response:
        final = response.geturl()
        if not same_official_host(final, domain):
            raise ValueError("press detail did not resolve to official domain")
        page = response.read(2_000_000).decode(response.headers.get_content_charset() or "utf-8", errors="replace")
    return page, final


def press_detail_fields(page: str, final: str, title: str, rss_date: str = "") -> tuple[str, str]:
    meta = PublishedMeta()
    meta.feed(page)
    published = {d for d in meta.dates if d}
    published.update(d for v in re.findall(r'"datePublished"\s*:\s*"([^"]+)"', page, re.I)
                     if (d := publication_day(v)))
    url_day = url_publication_day(final)
    if url_day:
        published.add(url_day)
    body = clean(re.sub(r"<[^>]+>", " ", re.sub(r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>", " ", page, flags=re.I | re.S)))
    # Strip website navigation, boilerplate and pipeline recaps from the evidence.
    offset = body.casefold().find(clean(title).casefold())
    if offset < 0:
        raise ValueError("official detail headline mismatch")
    # Restore Vision explicitly prints "May. 01 2026" immediately
    # before the article heading. Restrict that date extraction to this
    # issuer's article layout; never read dates mentioned in the article.
    host = (urllib.parse.urlsplit(final).hostname or "").lower()
    if host in {"restore-vis.com", "www.restore-vis.com"}:
        prefix = body[max(0, offset-100):offset].strip()
        match = re.search(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(20\d{2})\s*$", prefix)
        if match:
            for fmt in ("%b %d %Y", "%B %d %Y"):
                try:
                    published.add(dt.datetime.strptime(" ".join(match.groups()), fmt).date().isoformat())
                    break
                except ValueError:
                    continue
    if len(published) > 1:
        raise ValueError("conflicting original publication dates")
    day = next(iter(published), publication_day(rss_date))
    if not day:
        raise ValueError("original publication date unavailable")
    body = body[offset + len(clean(title)):]
    for stop in ("About Nanoscope", "About Ray Therapeutics", "About GenSight", "About Restore Vision", "About Augelux", "Forward-Looking Statements", "Investor Contact"):
        end = body.casefold().find(stop.casefold())
        if end >= 0:
            body = body[:end]
    if len(body) < 80:
        raise ValueError("official release body incomplete")
    return day, body


def verified_press_fact(title: str, body: str) -> tuple[str, str] | None:
    """Actual events only. A generic keyword or scheduled presentation is not evidence."""
    t, b = title.lower(), body.lower()
    combined = t + " " + b
    if re.search(r"\b(?:to present|to participate|to speak|to be featured|plans? to|intends? to|expected to)\b", t):
        return None
    if any(x in t for x in ("natural history", "preclinical", "animal model", "appoints", "nobel prize")):
        return None
    if "publication" in t and not re.search(r"\b(?:phase|trial|clinical)\b", t):
        return None
    if "uniphar" in t and "mogenry" in t:
        if all(x in combined for x in ("exclusive", "named patient", "commercialization", "saudi arabia", "oman")) and re.search(r"entered into an agreement|under the agreement|appointed", b):
            return "지역 상용화 계약", "유니파와 걸프협력회의 6개국 독점 지정환자 공급·상용화 계약 체결; 현지 허가 전 공급은 개별 법규·의사 요청 조건이며 판매허가 확정은 아님."
        raise ValueError("Uniphar agreement body not verified")
    if "nippon shinyaku" in t and "commercialization" in t:
        if "exclusive commercialization agreement" in combined and "japan" in combined and re.search(r"entered into|agreement positions", b):
            return "독점 상용화 계약", "일본신약과 일본 내 MCO-010 독점 상용화 계약 체결; 현지 판매허가 및 실제 판매는 별개."
        raise ValueError("Japan agreement body not verified")
    if re.search(r"rolling submission|rolling filing", t) and re.search(r"initiat|began|commenc|start", t) and re.search(r"biologics license application|\bbla\b", combined):
        return "FDA 허가신청 순차 제출", "생물의약품 허가신청(BLA)의 순차 제출 개시; 전체 제출 완료·심사 접수·판매허가와 구별."
    if re.search(r"accept(?:ance|ed|s)|\bfiled\b", t) and re.search(r"biologics license application|\bbla\b", t) and "fda" in combined:
        return "FDA 허가심사 접수", "미국 생물의약품 허가신청 접수·심사 진입; 판매허가 결정과 구별."
    if "pmda" in t and "priority review" in t and re.search(r"accept", t):
        return "일본 우선심사", "일본 의약품의료기기종합기구가 허가신청을 접수하고 우선심사 대상으로 전환; 최종 판매허가와 구별."
    if re.search(r"\b(?:grants?|granted|receives?|received|secures?|secured|awarded)\b", t) and "designation" in t:
        stage, _ = classify_press(title)
        kinds = []
        for token, label in (("rmat", "미국 재생의료첨단치료제 지정"), ("prime", "유럽 우선지원 지정"), ("fast track", "미국 신속개발지원 지정"), ("orphan", "희귀의약품 지정"), ("sakigake", "일본 선구적 의약품 지정")):
            if token in t:
                kinds.append(label)
        if kinds:
            return stage, " · ".join(kinds) + "; 허가 자체는 아님."
    if ("pdufa" in t or "action date" in t) and re.search(r"assign|set|announc|extend", t):
        m = re.search(r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+20\d{2}", body, re.I)
        # Do not use the article dateline as a PDUFA date.
        m = re.search(r"(?:pdufa|action date|target date)[^.;]{0,100}?((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+20\d{2})", body, re.I)
        if m:
            day = dt.datetime.strptime(m[1], "%B %d, %Y").date().isoformat()
            return "FDA 허가 결정 예정일", "허가 결정 예정일: " + day + "; 실제 결정 전."
    if ("clinical hold" in t or "hold lifted" in t) and re.search(r"placed|lifted|imposed|receiv|announc", t):
        return ("임상 보류 해제", "규제기관의 임상 보류 해제; 실제 재투여 확인 필요.") if "lift" in t else ("임상 보류", "규제기관의 임상 보류 발표; 안전성·후속 일정 확인 필요.")
    if re.search(r"first patient|first participant|first subject", t) and re.search(r"dosed|treated|enrolled|dosing", t):
        return ("첫 환자 투여", "첫 환자 실제 투여 발표; 전체 등록 및 유효성 검증과 구별.") if re.search(r"dosed|treated|dosing", t) else ("첫 환자 등록", "첫 환자 등록 발표; 실제 투여와 구별.")
    if re.search(r"end[- ]of[- ]phase 2|end of phase 2|\beop2\b", t) and re.search(r"completed|held|conducted|concluded|meeting with", t) and re.search(r"completed|held|conducted|met with|agreed|alignment", b):
        return "FDA 임상2상 종료 미팅", "임상2상 종료 미팅 진행 및 후기 임상·허가 경로 협의; 후기 임상 개시와 구별."
    if re.search(r"(?:phase\s*[123]|trial|study)", t) and re.search(r"results|data|findings", t):
        facts = []
        if re.search(r"(?:met|achieved) (?:its |the )?primary endpoint", b) and not re.search(r"did not meet (?:its |the )?primary endpoint", b):
            facts.append("1차 평가변수 달성 발표")
        if re.search(r"did not meet (?:its |the )?primary endpoint", b):
            facts.append("1차 평가변수 미달 발표")
        if re.search(r"no (?:treatment-related |drug-related )?serious adverse events", b):
            facts.append("원문에서 중대한 이상반응 미발생을 보고")
        m = re.search(r"\b(\d{1,4})\s+(?:patients|participants|subjects)\b", b)
        if m:
            facts.append("원문 환자·참여자 수 언급: " + m[1] + "명(해당 분석 분모 원문 확인)")
        if facts:
            return "임상 추적·결과", " · ".join(facts) + "; 새로운 투여 시작 또는 허가가 아님."
        raise ValueError("clinical result requires verified numerical or endpoint summary")
    if re.search(r"entered into|signed|executed|expand(?:s|ed)? partnership|licenses", t) and re.search(r"agreement|partnership|commercial supply|licens", combined):
        return "사업협력 체결·확대", "회사 발표상 계약 체결 또는 기존 협력 확대 확인; 계약 대상·세부금액·실제 매출은 원문 확인."
    if re.search(r"fda|mhlw", t) and re.search(r"\bapproves\b|\bgrants\b.{0,30}\bapproval\b|\breceives\b.{0,35}\bapproval\b", t) and not re.search(r"if approved|seeking approval|approval application", t):
        return "판매허가 결정", "회사 발표상 판매허가 결정; 허가 적응증과 실제 출시·매출은 구별."
    if re.search(r"initiates?|begins?|commences?|launches?", t) and re.search(r"phase\s*[123]|clinical trial", t):
        if re.search(r"initiated|began|commenced|enrollment has begun|first patient", b):
            return "인간 임상 개시", "회사 발표에서 임상 실행 단계 진입 확인; 첫 투여·모집 완료와 구별."
    # A keyword match alone is not a report. Keep uncertain material candidates
    # visible as source/interpretation errors rather than claiming no new event.
    if any(term in t for term in ACTION_TERMS):
        raise ValueError("material release classification unverified")
    return None


def verified_press_candidate(company: str, title: str, url: str, domain: str, rss_date: str = "") -> dict | None:
    # Dated historical paths may be discarded before spending an HTTP request.
    hinted_day = url_publication_day(url)
    if hinted_day and not fresh_publication(hinted_day):
        return None
    if re.search(r"\b(?:to present|to participate|to speak|to be featured|plans? to|intends? to)\b", title, re.I):
        return None
    if re.search(r"\b(?:natural history|preclinical|appoints|nobel prize)\b", title, re.I):
        return None
    page, final = fetch_press_detail(url, domain)
    # Google News adds an issuer suffix; remove only that exact suffix.
    original_title = re.sub(r"\s+-\s+" + re.escape(company) + r"\s*$", "", title, flags=re.I)
    day, body = press_detail_fields(page, final, original_title, rss_date)
    if not fresh_publication(day):
        return None
    fact = verified_press_fact(original_title, body)
    if not fact:
        return None
    stage, meaning = fact
    canonical = canonical_press_url(final)
    return {
        "key": key_for(company, canonical, day),
        "legacy_keys": [
            key_for(company, url.rstrip("/"), title.lower()),
            key_for(company, final.rstrip("/"), original_title.lower()),
            key_for(company, original_title.lower(), "official-index"),
        ],
        "company": company, "program": program_label(company, original_title.lower()),
        "stage": stage, "meaning": meaning, "title": original_title,
        "url": final, "source": "회사 공식 본문", "published": day,
    }


def verified_candidate_or_error(company: str, title: str, url: str, domain: str, rss_date: str = "") -> dict | None:
    try:
        return verified_press_candidate(company, title, url, domain, rss_date)
    except Exception as exc:
        PRESS_SOURCE_ERRORS.append(company + " 원문·날짜·사건 검증: " + source_error_detail(exc) + " / " + urllib.parse.urlsplit(url).path[:240])
        return None


def press_is_unseen(item: dict, old_seen: set[str], recovery: set[str]) -> bool:
    keys = {item["key"], *item.get("legacy_keys", [])}
    return not bool(keys & (old_seen - recovery))


def select_alert_batch(groups: list[list[dict]], now: dt.datetime) -> tuple[list[list[dict]], int]:
    """Keep one Telegram message, with every selected event represented in state.
    Overflow remains on its prior checkpoint and is eligible on later polls.
    """
    chosen = [[] for _ in groups]
    total = sum(map(len, groups))
    for i, rows in enumerate(groups):
        for row in rows:
            chosen[i].append(row)
            if len(render_alert(*chosen, now).encode("utf-16-le")) // 2 > 3400:
                chosen[i].pop()
                # Preserve order; do not consume an event that wasn't reported.
                break
    if total and not any(chosen):
        raise RuntimeError("optogenetics alert exceeds bounded single-message size")
    return chosen, total - sum(map(len, chosen))


def meaningful_rss_links(company: str, feed_url: str, program_terms: tuple[str, ...]) -> list[dict]:
    root = ET.fromstring(fetch_text(feed_url))
    if root.tag.lower() not in ("rss", "feed"):
        raise ValueError("official feed schema invalid")
    out = {}
    domain = urllib.parse.urlsplit(feed_url).hostname or ""
    for item in root.findall(".//item"):
        title = clean(item.findtext("title") or "")
        link = clean(item.findtext("link") or "")
        low = title.lower()
        if not title or not link or not any(t in low for t in program_terms) or not any(t in low for t in ACTION_TERMS):
            continue
        day = publication_day(item.findtext("pubDate") or "")
        if day and not fresh_publication(day):
            continue
        event = verified_candidate_or_error(company, title, link, domain, item.findtext("pubDate") or "")
        if event:
            out[event["key"]] = event
    return list(out.values())


def meaningful_google_official_links(company: str, query: str, official_domain: str, program_terms: tuple[str, ...]) -> list[dict]:
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({
        "q": query, "hl": "en-US", "gl": "US", "ceid": "US:en",
    })
    root = ET.fromstring(fetch_text(url))
    out = {}
    for item in root.findall("./channel/item")[:30]:
        title = clean(item.findtext("title") or "")
        link = clean(item.findtext("link") or "")
        src = item.find("source")
        source_url = clean(src.attrib.get("url", "") if src is not None else "")
        day = publication_day(item.findtext("pubDate") or "")
        low = title.lower()
        if not same_official_host(source_url, official_domain) or not day or not fresh_publication(day):
            continue
        if not any(t in low for t in program_terms) or not any(t in low for t in ACTION_TERMS):
            continue
        event = verified_candidate_or_error(company, title, link, official_domain, item.findtext("pubDate") or "")
        if event:
            out[event["key"]] = event
    return list(out.values())


def meaningful_press_links(company: str, base_url: str, program_terms: tuple[str, ...]) -> list[dict]:
    page = fetch_text(base_url)
    parser = LinkParser()
    parser.feed(page)
    if not parser.links:
        raise ValueError("official index links unavailable")
    out = {}
    seen_urls = set()
    domain = urllib.parse.urlsplit(base_url).hostname or ""
    for title, href in parser.links:
        title = clean(title)
        low = title.lower()
        if len(title) < 18 or not any(t in low for t in program_terms) or not any(t in low for t in ACTION_TERMS):
            continue
        url = urljoin(base_url, href)
        if not same_official_host(url, domain) or urllib.parse.urlsplit(url).scheme != "https":
            continue
        canonical = canonical_press_url(url)
        if canonical in seen_urls:
            continue
        seen_urls.add(canonical)
        event = verified_candidate_or_error(company, title, url, domain)
        if event:
            out[event["key"]] = event
    return list(out.values())


def trial_snapshot(nct: str) -> tuple[dict, dict]:
    data = fetch_json(f"https://clinicaltrials.gov/api/v2/studies/{nct}")
    p = data.get("protocolSection") or {}
    ident = p.get("identificationModule") or {}
    status = p.get("statusModule") or {}
    design = p.get("designModule") or {}
    contacts = p.get("contactsLocationsModule") or {}
    conds = (p.get("conditionsModule") or {}).get("conditions") or []
    phases = design.get("phases") or []
    enrollment = (design.get("enrollmentInfo") or {}).get("count")
    snap = {
        "brief_title": clean(ident.get("briefTitle") or ""),
        "overall_status": status.get("overallStatus") or "",
        "phases": phases,
        "enrollment": enrollment,
        "start_date": (status.get("startDateStruct") or {}).get("date") or "",
        "primary_completion": (status.get("primaryCompletionDateStruct") or {}).get("date") or "",
        "study_completion": (status.get("completionDateStruct") or {}).get("date") or "",
        "last_update": (status.get("lastUpdatePostDateStruct") or {}).get("date") or "",
        "conditions": conds,
        "locations": len(contacts.get("locations") or []),
    }
    if ident.get("nctId") != nct or not snap["overall_status"] or not snap["last_update"] or not snap["brief_title"]:
        raise ValueError("ClinicalTrials study identity or checkpoint incomplete")
    return data, snap


def trial_changes(old: dict, new: dict) -> list[str]:
    labels = {
        "overall_status": "모집·진행상태",
        "phases": "임상 단계",
        "enrollment": "등록 환자수",
        "primary_completion": "1차 완료 예정",
        "study_completion": "전체 완료 예정",
        "locations": "임상기관 수",
    }
    changes = []
    for key, label in labels.items():
        if key not in old:
            continue
        if new.get(key) in (None, "") or old.get(key) in (None, ""):
            continue
        if old.get(key) != new.get(key):
            changes.append(f"{label}: {old.get(key)} → {new.get(key)}")
    return changes


def parse_rv001_registry(page: str, url: str) -> dict:
    text = clean(re.sub(r"<[^>]+>", " ", re.sub(r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>", " ", page, flags=re.I | re.S)))
    low = text.lower()
    # Read the labelled field rather than the first word "recruiting"
    # anywhere in a page, which may refer to help text or another study.
    status = ""
    for candidate in ("Active, not recruiting", "Not yet recruiting", "Suspended", "Terminated", "Withdrawn", "Completed", "Recruiting"):
        if re.search(r"\bRecruitment status\s*:?\s*" + re.escape(candidate) + r"\b", text, re.I):
            status = candidate
            break
    m = re.search(r"Target sample size\s*:?\s*([0-9,]+)\b", text, re.I)
    sample = int(m[1].replace(",", "")) if m else None
    modified = ""
    m = re.search(r"Last modified on\s*:?\s*([A-Za-z]+\.?\s*[0-9]{1,2},?\s*[0-9]{4})", text, re.I)
    if m:
        modified = clean(m[1])
    if ("jrct2033240611" not in low or "rv-001" not in low or "restore vision" not in low
            or not status or sample is None or sample <= 0):
        raise ValueError("RV-001 official registry fields incomplete")
    return {"trial_id": "jRCT2033240611", "company": "Restore Vision", "program": "RV-001",
            "status": status, "target_sample_size": sample, "last_modified": modified,
            "registry_source": url, "last_modified_verified": bool(modified)}


def rv001_registry_snapshot() -> dict:
    errors = []
    for url in (JRCT_RV001, JRCT_RV001_PORTAL):
        try:
            return parse_rv001_registry(fetch_text(url, timeout=15), url)
        except Exception as exc:
            errors.append(type(exc).__name__)
    raise RuntimeError("RV-001 official registry and government portal unavailable: " + ", ".join(errors))


def registry_changes(old: dict, new: dict) -> list[str]:
    labels = {
        "status": "모집·진행상태",
        "target_sample_size": "목표 환자수",
    }
    changes = []
    for key, label in labels.items():
        if key in old and old.get(key) != new.get(key):
            changes.append(f"{label}: {old.get(key)} → {new.get(key)}")
    return changes


def discover_nonretinal_trials() -> list[dict]:
    url = "https://clinicaltrials.gov/api/v2/studies?" + urllib.parse.urlencode({
        "format": "json",
        "pageSize": 100,
        "query.term": "optogenetic OR optogenetics",
    })
    data = fetch_json(url)
    out = []
    for row in data.get("studies") or []:
        p = row.get("protocolSection") or {}
        ident = p.get("identificationModule") or {}
        design = p.get("designModule") or {}
        status = p.get("statusModule") or {}
        conds = (p.get("conditionsModule") or {}).get("conditions") or []
        title = clean(ident.get("briefTitle") or "")
        nct = ident.get("nctId") or ""
        study_type = design.get("studyType") or p.get("designModule", {}).get("studyType") or ""
        blob = " ".join([title] + [str(x) for x in conds]).lower()
        interventions = (p.get("armsInterventionsModule") or {}).get("interventions") or []
        if not nct or study_type != "INTERVENTIONAL" or "optogen" not in json.dumps(interventions).lower():
            continue
        if all(term not in blob for term in ("brain", "neuro", "parkinson", "epilep", "psychi", "spinal", "motor cortex", "cns")):
            continue
        if any(term in blob for term in RETINAL_TERMS) and not any(term in blob for term in ("brain", "parkinson", "epilep", "spinal", "motor cortex")):
            continue
        out.append({
            "nct": nct,
            "title": title,
            "conditions": conds,
            "status": status.get("overallStatus") or "",
            "phases": design.get("phases") or [],
            "study_type": study_type,
            "first_posted": (status.get("studyFirstPostDateStruct") or {}).get("date") or "",
        })
    return out


def discover_maplight_trials() -> list[dict]:
    url = "https://clinicaltrials.gov/api/v2/studies?" + urllib.parse.urlencode({
        "format": "json",
        "pageSize": 100,
        "query.term": '"MapLight Therapeutics"',
    })
    data = fetch_json(url)
    if not isinstance(data, dict) or not isinstance(data.get("studies"), list):
        raise ValueError("MapLight ClinicalTrials studies payload missing or invalid")
    if data.get("nextPageToken"):
        raise ValueError("MapLight ClinicalTrials discovery is paginated; refusing a partial checkpoint")
    out: list[dict] = []
    for row in data["studies"]:
        if not isinstance(row, dict) or not isinstance(row.get("protocolSection"), dict):
            raise ValueError("MapLight ClinicalTrials study schema invalid")
        p = row.get("protocolSection") or {}
        sponsor = ((p.get("sponsorCollaboratorsModule") or {}).get("leadSponsor") or {}).get("name") or ""
        if "maplight therapeutics" not in sponsor.lower():
            continue
        blob = json.dumps(row, ensure_ascii=False).lower()
        if "ml-007c-ma" in blob:
            program = "ML-007C-MA"
        elif "ml-004" in blob:
            program = "ML-004"
        elif "ml-009" in blob:
            program = "ML-009"
        elif "ml-055" in blob:
            program = "ML-055"
        elif "ml-021" in blob:
            program = "ML-021"
        else:
            continue
        ident = p.get("identificationModule") or {}
        status = p.get("statusModule") or {}
        design = p.get("designModule") or {}
        contacts = p.get("contactsLocationsModule") or {}
        conds = (p.get("conditionsModule") or {}).get("conditions") or []
        nct = ident.get("nctId") or ""
        if not re.fullmatch(r"NCT\d{8}", nct) or not ident.get("briefTitle") or not status.get("overallStatus") or not (status.get("lastUpdatePostDateStruct") or {}).get("date"):
            raise ValueError("MapLight ClinicalTrials tracked study checkpoint fields missing")
        snapshot = {
            "brief_title": clean(ident.get("briefTitle") or ""),
            "overall_status": status.get("overallStatus") or "",
            "phases": design.get("phases") or [],
            "enrollment": (design.get("enrollmentInfo") or {}).get("count"),
            "start_date": (status.get("startDateStruct") or {}).get("date") or "",
            "primary_completion": (status.get("primaryCompletionDateStruct") or {}).get("date") or "",
            "study_completion": (status.get("completionDateStruct") or {}).get("date") or "",
            "last_update": (status.get("lastUpdatePostDateStruct") or {}).get("date") or "",
            "conditions": conds,
            "locations": len(contacts.get("locations") or []),
        }
        out.append({
            "nct": nct,
            "program": program,
            "title": snapshot["brief_title"],
            "snapshot": snapshot,
        })
    return out


def validate_nobel() -> bool:
    text = clean(re.sub(r"<[^>]+>", " ", fetch_text(KI_NOBEL))).lower()
    required = ("2026", "peter hegemann", "georg nagel", "karl deisseroth", "optogenetics", "channelrhodopsin")
    return all(x in text for x in required)


def maplight_milestone_keys(title: str, body: str) -> list[str]:
    text = clean(f"{title} {body}").lower()
    keys: list[str] = []

    def add(key: str) -> None:
        if key not in keys:
            keys.append(key)

    if "nobel prize" in title.lower() and "optogen" in text:
        add("maplight|nobel-optogenetics-bridge")

    if "ml-007c-ma" in text or "zephyr" in text or "vista" in text:
        if "zephyr" in text and re.search(r"positive.{0,80}(topline|results)|met (?:its )?primary endpoint", text, re.I):
            add("maplight|ml007|zephyr-phase2-positive")
        if "vista" in text and "fast track" in text and re.search(r"received|granted|designation", text, re.I):
            add("maplight|ml007|adp-fast-track")
        if re.search(
            r"(?:completed|held|conducted|concluded)\s+(?:its\s+|the\s+|an\s+)?(?:fda\s+)?(?:end[- ]of[- ]phase\s*2|\beop2\b)(?:\s+meeting)?|(?:end[- ]of[- ]phase\s*2|\beop2\b)\s+meeting\s+(?:was\s+)?(?:completed|held|concluded)",
            text, re.I,
        ):
            add("maplight|ml007|fda-eop2-completed")
        if re.search(
            r"zephyr[- ]2.{0,110}(?:initiated|began|started|first patient|first participant|first subject|dosed|enrollment (?:has )?begun|recruiting)|(?:initiated|began|started|first patient|first participant|first subject|dosed).{0,110}zephyr[- ]2",
            text, re.I,
        ):
            add("maplight|ml007|zephyr2-started")
        if "zephyr-2" in text and (
            re.search(r"(?:announc(?:e|es|ed)|report(?:s|ed)?|releas(?:e|es|ed)).{0,30}(?:positive )?(?:topline )?results.{0,40}(?:from|for|of).{0,30}zephyr-2", text, re.I)
            or re.search(r"zephyr-2.{0,100}(?:met|did not meet).{0,30}(?:its )?primary endpoint", text, re.I)
            or re.search(r"zephyr-2.{0,100}(?:topline )?results (?:show|showed|demonstrate|demonstrated|were)", text, re.I)
        ):
            add("maplight|ml007|zephyr2-results")
        if re.search(r"\bvista\b[^.;\n]{0,100}(?:enrollment (?:has been |is )?completed?|completed enrollment|fully enrolled)|(?:completed enrollment|fully enrolled)\s+(?:in|for|of)\s+(?:the\s+)?\bvista\b", text, re.I):
            add("maplight|ml007|vista-enrollment-complete")
        if "vista" in text and (
            re.search(r"(?:announc(?:e|es|ed)|report(?:s|ed)?|releas(?:e|es|ed)).{0,30}(?:positive )?(?:topline )?results.{0,40}(?:from|for|of).{0,30}vista", text, re.I)
            or re.search(r"vista.{0,100}(?:met|did not meet).{0,30}(?:its )?primary endpoint", text, re.I)
            or re.search(r"vista.{0,100}(?:topline )?results (?:show|showed|demonstrate|demonstrated|were)", text, re.I)
        ):
            add("maplight|ml007|vista-results")
        if re.search(r"new drug application|\bnda\b", text, re.I) and re.search(r"submit|submission|filed|accepted|review", text, re.I):
            add("maplight|ml007|nda")

    if "ml-004" in text or "iris" in text:
        if "iris" in text and re.search(r"did not meet.{0,80}primary endpoint|topline results", text, re.I):
            add("maplight|ml004|iris-phase2-results")
        if re.search(
            r"(?:completed|held|conducted|concluded)\s+(?:its\s+|the\s+|an\s+)?(?:fda\s+)?(?:end[- ]of[- ]phase\s*2|\beop2\b)(?:\s+meeting)?|(?:end[- ]of[- ]phase\s*2|\beop2\b)\s+meeting\s+(?:was\s+)?(?:completed|held|concluded)",
            text, re.I,
        ):
            add("maplight|ml004|fda-eop2-completed")
        if re.search(r"phase\s*3|registrational", text, re.I) and re.search(
            r"initiated|began|started|first patient|first participant|first subject|dosed|enrollment (?:has )?begun",
            text,
            re.I,
        ):
            add("maplight|ml004|phase3-started")
        if re.search(r"(?:entered into|signed|executed|formed|announced)\s+(?:a |an |the |new )?(?:strategic )?(?:partnership|collaboration|licens(?:e|ing)(?: agreement)?)", text, re.I):
            add("maplight|ml004|partnering")

    if re.search(r"clinical hold|hold placed|suspend(?:ed)?|terminate(?:d)?|discontinue(?:d)?", text, re.I):
        program = "ml007" if ("ml-007c-ma" in text or "zephyr" in text or "vista" in text) else "ml004" if ("ml-004" in text or "iris" in text) else "pipeline"
        add(f"maplight|{program}|hold-stop")

    if re.search(r"\$150\s*million|150\s*million", text, re.I) and re.search(r"private placement|pipe|financing", text, re.I):
        add("maplight|financing|pipe-150m")
    if re.search(r"paus(?:e|ed|ing).{0,80}(preclinical|discovery)|foregoing advancement", text, re.I):
        add("maplight|portfolio|discovery-paused")
    if re.search(r"resum(?:e|ed|ing)|restart(?:ed|ing)?", text, re.I) and re.search(r"preclinical|discovery|ml-009|ml-055|ml-021", text, re.I):
        add("maplight|portfolio|discovery-resumed")

    # No generic program-release key: plans, conferences and old results recaps
    # cannot substitute for an explicit actual milestone.
    return keys


def maplight_stage_and_meaning(keys: list[str], title: str) -> tuple[str, str]:
    joined = " ".join(keys)
    if "fda-eop2-completed" in joined:
        return "FDA EOP2 완료", "FDA와 후기임상·허가 경로가 실제로 조율된 단계 변화"
    if "zephyr2-started" in joined or "phase3-started" in joined:
        return "3상 실행", "계획이 아니라 등록 임상 실행 단계로 전환"
    if "zephyr2-results" in joined or "vista-results" in joined:
        return "핵심 임상 결과", "후기 임상 유효성·안전성 결과가 기업가치와 허가 확률을 직접 변경"
    if "vista-enrollment-complete" in joined:
        return "임상 모집 완료", "VISTA 데이터 판독 시간표의 불확실성이 낮아짐"
    if "|nda" in joined:
        return "NDA 허가경로", "신약허가신청 제출·접수 단계로 상용화 시간표가 전진"
    if "hold-stop" in joined:
        return "개발 중단·보류", "임상 또는 파이프라인 일정이 후퇴하는 핵심 실패 신호"
    if "partnering" in joined:
        return "사업협력", "ML-004의 자체개발 외 자금·파트너 경로가 구체화"
    if "discovery-resumed" in joined:
        return "후속 파이프라인 재개", "중단했던 회로기반 초기 파이프라인의 투자 재개"
    return classify_press(title)


def validate_maplight_bridge_and_events() -> tuple[bool, list[dict]]:
    # MapLight's IR HTML pages can intermittently time out from GitHub-hosted runners.
    # Use the company's own Q4-hosted RSS feed as the primary machine-readable official source.
    source_label = "MapLight Therapeutics 공식 RSS"
    try:
        xml = fetch_maplight_rss()
    except MapLightFetchError as exc:
        if "status=403" not in str(exc):
            raise
        try:
            xml = fetch_maplight_official_html_as_rss()
        except Exception as fallback_error:
            raise MapLightFetchError(
                "MapLight RSS HTTP 403; official newsroom fallback: "
                + source_error_detail(fallback_error)
            ) from fallback_error
        source_label = "MapLight Therapeutics 공식 보도자료"
    low = clean(re.sub(r"<[^>]+>", " ", xml)).lower()
    bridge_required = ("maplight", "karl deisseroth", "optogenetics", "circuit")
    pipeline_ok = "ml-007c-ma" in low and any(x in low for x in ("zephyr", "vista", "schizophrenia"))
    bridge_ok = all(x in low for x in bridge_required) and pipeline_ok

    root = ET.fromstring(xml)
    out: list[dict] = []
    seen: set[str] = set()
    terms = ("ml-007c-ma", "ml-004", "ml-009", "ml-055", "ml-021", "zephyr", "iris", "vista")
    for item in root.findall(".//item"):
        title = clean(item.findtext("title") or "")
        link = clean(item.findtext("link") or "")
        description = clean(re.sub(r"<[^>]+>", " ", item.findtext("description") or ""))
        content_parts = []
        for child in list(item):
            if child.tag.endswith("encoded") and child.text:
                content_parts.append(clean(re.sub(r"<[^>]+>", " ", child.text)))
        body = clean(" ".join([description] + content_parts))
        combined = f"{title} {body}".lower()
        if not title or not link:
            continue
        if not any(term in combined for term in terms):
            continue
        milestone_keys = maplight_milestone_keys(title, body)
        if not milestone_keys:
            continue
        if "nobel prize" in title.lower():
            milestone_keys = [k for k in milestone_keys if k != "maplight|nobel-optogenetics-bridge"]
            if not milestone_keys:
                continue
        event_identity = "|".join(sorted(milestone_keys))
        k = key_for("MapLight Therapeutics", event_identity)
        if k in seen:
            continue
        seen.add(k)
        stage, meaning = maplight_stage_and_meaning(milestone_keys, title)
        out.append({
            "key": k,
            "milestone_keys": milestone_keys,
            "company": "MapLight Therapeutics",
            "program": program_label("MapLight Therapeutics", combined),
            "stage": stage,
            "meaning": meaning,
            "title": title,
            "url": link,
            "source": source_label,
        })
    return bridge_ok, out


def render_alert(
    items: list[dict],
    trial_updates: list[dict],
    registry_updates: list[dict],
    maplight_press_updates: list[dict],
    maplight_updates: list[dict],
    new_maplight_trials: list[dict],
    new_cns_trials: list[dict],
    now: dt.datetime,
) -> str:
    non_maplight_count = len(items) + len(trial_updates) + len(registry_updates) + len(new_cns_trials)
    maplight_count = len(maplight_press_updates) + len(maplight_updates) + len(new_maplight_trials)
    header = (
        "[바이오 감시] MapLight(MPLT) 광유전학 기반 약물발굴 전환"
        if maplight_count and not non_maplight_count
        else "[바이오 감시] 광유전학 임상·허가 구조 변화"
    )
    lines = [
        header,
        f"조회 시각: {now.strftime('%Y-%m-%d %H:%M')} 한국시간",
        "",
        "판정 원칙: 노벨상·논문·행사 자체는 재알림하지 않고, 인간 임상·허가·환자투여·유효성·제조·상용화 단계가 실제로 바뀔 때만 알립니다.",
    ]
    idx = 1
    for item in items:
        lines += [
            "",
            f"**{idx}. {COMPANY_KO.get(item['company'], item['company'])} · {item['program']}**",
            f"- 발표일: {item['published']}" + (" (누락 복구 확인)" if (now.date() - dt.date.fromisoformat(item["published"])).days > 7 else ""),
            f"- 단계: {item['stage']}",
            f"- 변화: {item['meaning']}",
            "- 확인 수준: 회사 공식 본문 직접 확인",
            f"- 원문: {item['url']}",
        ]
        idx += 1
    for item in trial_updates:
        meta = TRIALS[item["nct"]]
        lines += [
            "",
            f"{idx}. {meta['company']} · {meta['program']} · {item['nct']}",
            "- 단계: ClinicalTrials.gov 공식 임상등록 변경",
            f"- 변화: {' / '.join(item['changes'])}",
            "- 확인 수준: 미국 국립의학도서관 ClinicalTrials.gov 공식 등록",
            f"- 원문: https://clinicaltrials.gov/study/{item['nct']}",
        ]
        idx += 1
    for item in registry_updates:
        lines += [
            "",
            f"{idx}. Restore Vision · RV-001 · {item['trial_id']}",
            "- 단계: 일본 jRCT 공식 임상등록 변경",
            f"- 변화: {' / '.join(item['changes'])}",
            "- 확인 수준: 일본 임상연구등제출·공개시스템(jRCT) 공식 등록",
            f"- 원문: {JRCT_RV001}",
        ]
        idx += 1
    if maplight_press_updates or maplight_updates or new_maplight_trials:
        lines += [
            "",
            "[MapLight(MPLT) 전용 추적]",
            "- 구분: 직접 광치료가 아니라 optogenetics·회로지도 → 표적 발굴 → 경구 CNS 약물 임상의 간접 상용화",
        ]
    for item in maplight_press_updates:
        lines += [
            "",
            f"{idx}. MapLight Therapeutics · {item['program']}",
            f"- 단계: {item['stage']}",
            f"- 변화: {item['meaning']}",
            "- 확인 수준: MapLight 공식 IR RSS",
            f"- 원문: {item['url']}",
        ]
        idx += 1
    for item in maplight_updates:
        lines += [
            "",
            f"{idx}. MapLight Therapeutics · {item['program']} · {item['nct']}",
            "- 단계: 광유전학 기반 회로지도 → 경구 CNS 약물의 간접 상용화",
            f"- 변화: {' / '.join(item['changes'])}",
            "- 확인 수준: ClinicalTrials.gov 공식 등록",
            "- 구분: 직접 광치료가 아니라 광유전학으로 찾은 회로·표적을 약물로 번역하는 간접 사업",
            f"- 원문: https://clinicaltrials.gov/study/{item['nct']}",
        ]
        idx += 1
    for item in new_maplight_trials:
        lines += [
            "",
            f"{idx}. MapLight Therapeutics · {item['program']} · {item['nct']}",
            "- 단계: 신규 인간 임상 등록",
            f"- 변화: 광유전학 기반 회로지도에서 도출된 약물 후보의 신규 임상 등록 · 상태 {item['snapshot']['overall_status']} · 임상단계 {item['snapshot']['phases']}",
            "- 확인 수준: ClinicalTrials.gov 공식 등록",
            "- 구분: 직접 광치료가 아니라 광유전학 기반 약물발굴의 간접 상용화",
            f"- 원문: https://clinicaltrials.gov/study/{item['nct']}",
        ]
        idx += 1
    for item in new_cns_trials:
        lines += [
            "",
            f"{idx}. 비망막 중추신경계 광유전학 인간 임상 신규 등록 · {item['nct']}",
            "- 단계: BCI·신경조절 임상 전환 감시",
            f"- 변화: 신규 인간 대상 임상 등록 · 상태 {item['status']} · 임상단계 {item['phases']}",
            f"- 적응증: {', '.join(item['conditions'][:4])}",
            "- 확인 수준: ClinicalTrials.gov 공식 등록",
            f"- 원문: https://clinicaltrials.gov/study/{item['nct']}",
        ]
        idx += 1
    lines += [
        "",
        "투자 해석",
        "- 망막 광유전학: MOGENRY 허가결정·RTx-015 후기임상 전환이 가장 가까운 상용화 검증 신호입니다.",
        "- 뇌·BCI: 아직 인간 치료의 중심은 전기식 BCI·DBS이며, 일반 BCI 뉴스를 광유전학 수혜로 묶지 않습니다. 비망막 인간 광유전학 임상 등록·IND·첫 환자투여가 생길 때만 별도 핵심 알림으로 올립니다.",
        "- 시각복원: MOGENRY·RTx-015/021·GS030·BS01·ZM-02·RV-001은 opsin·표적세포·보조광학장치 의존성이 서로 달라 한 묶음으로 보지 않습니다.",
        "- MapLight(MPLT): 별도 하위 감시로 분리합니다. FDA EOP2 실제 완료, 3상 등록·첫 환자, VISTA·ZEPHYR-2 결과, ML-004 후기개발·파트너링, 개발중단·재개만 핵심 알림으로 올리고 노벨상 재탕·행사·단순 계획 반복은 제외합니다.",
        "- 연구장비: Bruker/Inscopix·레이저·광섬유 같은 연구도구는 직접 임상·상용화 매출과 분리하며, 단순 노벨상 테마 뉴스에는 알림하지 않습니다.",
    ]
    return "\n".join(lines).strip() + "\n"


def self_test() -> None:
    stage, _ = classify_press("Nanoscope FDA Acceptance of BLA for MOGENRY")
    assert stage == "FDA 허가심사"
    stage, _ = classify_press("Ray Therapeutics Receives FDA RMAT Designation for RTx-015")
    assert stage == "FDA RMAT"
    stage, _ = classify_press("MOGENRY PDUFA Date Announced")
    assert stage == "FDA 심사기한"
    stage, _ = classify_press("MapLight ML-007C-MA End-of-Phase 2 Meeting with FDA")
    assert stage == "FDA 임상2상 종료 미팅"
    stage, _ = classify_press("MapLight Therapeutics Receives Fast Track Designation for ML-007C-MA")
    assert stage == "FDA Fast Track"
    assert program_label("MapLight Therapeutics", "positive zephyr results for ml-007c-ma").startswith("ML-007C-MA")
    planned = "MapLight plans to engage with FDA at an End-of-Phase 2 meeting for ML-007C-MA"
    completed = "MapLight completed its End-of-Phase 2 meeting with FDA for ML-007C-MA"
    assert "maplight|ml007|fda-eop2-completed" not in maplight_milestone_keys(planned, "")
    assert "maplight|ml007|fda-eop2-completed" in maplight_milestone_keys(completed, "")
    phase3 = "MapLight initiates ZEPHYR-2 Phase 3 and doses first patient with ML-007C-MA"
    assert "maplight|ml007|zephyr2-started" in maplight_milestone_keys(phase3, "")
    planned_result = "ZEPHYR-2 topline results expected in 2028 and VISTA topline results expected in 2H 2027"
    planned_keys = maplight_milestone_keys("MapLight business update", planned_result)
    assert "maplight|ml007|zephyr2-results" not in planned_keys
    assert "maplight|ml007|vista-results" not in planned_keys
    actual_result = "MapLight announces positive topline results from ZEPHYR-2; the trial met its primary endpoint"
    assert "maplight|ml007|zephyr2-results" in maplight_milestone_keys(actual_result, "")
    generic_financial = "MapLight reports second quarter financial results. VISTA topline results expected in 2H 2027. ZEPHYR-2 topline results expected in 2028."
    generic_keys = maplight_milestone_keys("MapLight reports second quarter financial results", generic_financial)
    assert "maplight|ml007|vista-results" not in generic_keys
    assert "maplight|ml007|zephyr2-results" not in generic_keys
    nobel_only = "MapLight celebrates Nobel Prize for optogenetics"
    assert maplight_milestone_keys(nobel_only, "") == ["maplight|nobel-optogenetics-bridge"]
    assert not any(x in "2026 nobel prize for optogenetics".lower() for x in ("pdufa", "approval", "phase 3"))

    # 2026-12-12 production incident: all eight URLs are old; title and
    # lookup date alone must not generate a fresh event.
    day = dt.date(2026, 12, 12)
    for old_day in ("2025-11-04", "2025-09-02", "2025-08-14", "2025-07-14",
                    "2024-10-31", "2024-10-10", "2024-09-30", "2024-09-12", "", "2026-12-13"):
        assert not fresh_publication(old_day, day)
    assert fresh_publication("2026-11-19", day)
    assert url_publication_day("https://nanostherapeutics.com/2025/07/14/old/") == "2025-07-14"
    assert publication_day("Fri, 11 Dec 2026 08:00:00 GMT") == "2026-12-11"
    assert not same_official_host("https://nanostherapeutics.com.evil.example/old", "nanostherapeutics.com")
    assert verified_press_fact("Nanoscope to Present Four-Year Retinitis Pigmentosa Data", "event planned") is None
    assert verified_press_fact("Nanoscope announces publication of the largest longitudinal natural history study", "observational registry") is None
    assert verified_press_fact("Nanoscope Initiates Rolling Submission of Biologics License Application to FDA for MCO-010", "biologics license application submission initiated")[0] == "FDA 허가신청 순차 제출"
    assert verified_press_fact("Nanoscope Announces Plans to Submit BLA for MCO-010", "will submit") is None
    assert verified_press_fact("Nanoscope Reports Five-Year Safety Results from Phase 1/2a Follow-Up Study", "There were no treatment-related serious adverse events in 10 patients.")[0] == "임상 추적·결과"
    assert press_is_unseen({"key": "new", "legacy_keys": ["old"]}, {"old"}, set()) is False
    assert press_is_unseen({"key": "new", "legacy_keys": ["old"]}, {"old"}, {"old"}) is True
    fixture = {
        "key": "a", "company": "Nanoscope Therapeutics", "program": "MOGENRY/MCO-010",
        "stage": "허가심사", "meaning": "검증된 새로운 사실 " + "임상 " * 120,
        "published": "2026-12-12", "url": "https://nanostherapeutics.com/2026/12/12/fixture/",
    }
    batch, overflow = select_alert_batch([[dict(fixture, key=str(i)) for i in range(12)], [], [], [], [], [], []],
                                         dt.datetime(2026, 12, 12, tzinfo=KST))
    assert 0 < len(batch[0]) < 12 and overflow == 12 - len(batch[0])
    assert "발표일: 2026-12-12" in render_alert(*batch, dt.datetime(2026, 12, 12, tzinfo=KST))
    assert not any("program-release" in key for key in maplight_milestone_keys("MapLight reports ML-004 plans", "The company may consider future plans."))
    print("optogenetics_archive_date_and_delivery_batch_regressions=passed", flush=True)



def main() -> int:
    self_test()
    ROOT.joinpath("out").mkdir(exist_ok=True)
    ROOT.joinpath("data").mkdir(exist_ok=True)
    ALERT.unlink(missing_ok=True)
    PENDING.unlink(missing_ok=True)

    old = load_state()
    if old.get("optogenetics_delivery_pending"):
        STATUS.write_text("광유전학 이전 전송 응답 미확인 — 실제 발송 기록 대조 전 자동 재발송·기준선 갱신 금지\n", encoding="utf-8")
        raise RuntimeError("optogenetics prior delivery unconfirmed; reconcile existing receipt before retry")
    PRESS_SOURCE_ERRORS.clear()
    initialized = bool(old.get("initialized"))
    old_seen = set(old.get("seen_event_keys") or [])
    recovery_keys = set(old.get("legacy_unsent_keys", AUDITED_UNSENT_20261212))
    old_trials = old.get("trial_snapshots") or {}
    old_rv001 = old.get("rv001_registry_snapshot") or {}
    old_maplight = old.get("maplight_trial_snapshots") or {}
    old_maplight_milestones = (
        set(old.get("maplight_seen_milestone_keys") or []) - set(MAPLIGHT_INVALID_PLANNED_KEYS)
    ) | set(MAPLIGHT_BASELINE_MILESTONES)
    old_maplight_version = int(old.get("maplight_track_version") or 0)
    old_cns = set(old.get("cns_trial_ids") or [])

    errors: list[str] = []
    successful = 0
    events: list[dict] = []

    nobel_ok = False
    try:
        nobel_ok = validate_nobel()
        successful += 1
        if not nobel_ok:
            errors.append("Karolinska Institutet 노벨상 공식문구 검증 실패")
    except Exception as exc:
        errors.append(f"Karolinska Institutet: {type(exc).__name__}")

    maplight_bridge_ok = False
    maplight_rss_ok = False
    maplight_events: list[dict] = []
    maplight_errors: list[str] = []
    try:
        maplight_bridge_ok, maplight_events = validate_maplight_bridge_and_events()
        maplight_rss_ok = True
        if not maplight_bridge_ok:
            maplight_errors.append("MapLight 광유전학→회로지도→약물발굴 공식 연결 검증 실패")
    except Exception as exc:
        maplight_errors.append(f"MapLight 공식 RSS: {source_error_detail(exc)}")

    for company, url, terms in COMPANY_SOURCES:
        try:
            events.extend(meaningful_press_links(company, url, terms))
            successful += 1
        except Exception as exc:
            errors.append(f"{company}: {source_error_detail(exc)}")
        if company == "Nanoscope Therapeutics":
            try:
                events.extend(meaningful_press_links(company, "https://nanostherapeutics.com/news/nanoscope-press-release-archive/", terms))
            except Exception as exc:
                errors.append("Nanoscope 공식 보관소: " + source_error_detail(exc))

    ray_official_index_ok = False
    try:
        ray_rows = meaningful_google_official_links(
            "Ray Therapeutics",
            RAY_GOOGLE_QUERY,
            "raytherapeutics.com",
            ("rtx-015", "rtx-021", "optogen"),
        )
        events.extend(ray_rows)
        ray_official_index_ok = True
        successful += 1
    except Exception as exc:
        errors.append(f"Ray Therapeutics 공식도메인 색인: {source_error_detail(exc)}")
    errors.extend(PRESS_SOURCE_ERRORS)
    # Same verified official URL/date must not be duplicated across index routes.
    events = list({item["key"]: item for item in events}.values())

    snapshots: dict[str, dict] = {}
    trial_updates: list[dict] = []
    for nct in TRIALS:
        try:
            _, snap = trial_snapshot(nct)
            snapshots[nct] = snap
            successful += 1
            if initialized and nct in old_trials:
                changes = trial_changes(old_trials[nct], snap)
                if changes:
                    trial_updates.append({"nct": nct, "changes": changes})
        except Exception as exc:
            errors.append(f"{nct}: {type(exc).__name__}")

    rv001_snapshot: dict = {}
    rv001_updates: list[dict] = []
    try:
        rv001_snapshot = rv001_registry_snapshot()
        successful += 1
        if initialized and old_rv001:
            changes = registry_changes(old_rv001, rv001_snapshot)
            if changes:
                rv001_updates.append({"trial_id": "jRCT2033240611", "changes": changes})
    except Exception as exc:
        errors.append(f"jRCT RV-001: {type(exc).__name__}")

    maplight_trials: list[dict] = []
    maplight_snapshots: dict[str, dict] = {}
    maplight_updates: list[dict] = []
    new_maplight_trials: list[dict] = []
    maplight_trials_ok = False
    try:
        maplight_trials = discover_maplight_trials()
        maplight_snapshots = {item["nct"]: item["snapshot"] for item in maplight_trials}
        if not set(old_maplight).issubset(maplight_snapshots):
            raise ValueError("MapLight discovery omitted previously tracked trials; refusing incomplete checkpoint")
        maplight_trials_ok = True
        if initialized:
            for item in maplight_trials:
                nct = item["nct"]
                if nct not in old_maplight:
                    new_maplight_trials.append(item)
                    continue
                changes = trial_changes(old_maplight[nct], item["snapshot"])
                if changes:
                    maplight_updates.append({
                        "nct": nct,
                        "program": item["program"],
                        "changes": changes,
                    })
    except Exception as exc:
        maplight_errors.append(f"ClinicalTrials MapLight discovery: {source_error_detail(exc)}")

    cns_trials: list[dict] = []
    try:
        cns_trials = discover_nonretinal_trials()
        successful += 1
    except Exception as exc:
        errors.append(f"ClinicalTrials optogenetics discovery: {type(exc).__name__}")

    expected_sources = 1 + len(COMPANY_SOURCES) + 1 + len(TRIALS) + 1 + 1
    minimum_successful = max(8, (expected_sources * 2 + 2) // 3)
    maplight_health_ok = maplight_rss_ok and maplight_bridge_ok and maplight_trials_ok
    if successful < minimum_successful:
        STATUS.write_text(
            "# 광유전학 임상·허가 감시 상태\n\n"
            f"- 공식 소스 정상 조회: {successful}/{expected_sources} · 최소 통과 {minimum_successful}\n"
            f"- 노벨상 공식 검증: {'성공' if nobel_ok else '실패'}\n"
            f"- MapLight 전용 감시: {'정상' if maplight_health_ok else '독립 보류 — 기존 MapLight 기준선 유지'}\n"
            "- 상태 기준선: 갱신하지 않음\n"
            "- Telegram: 송출하지 않음\n"
            + ("\n".join(f"- 오류: {e}" for e in errors) + "\n" if errors else ""),
            encoding="utf-8",
        )
        raise RuntimeError("optogenetics source health failed; baseline intentionally not advanced")

    new_items = sorted([x for x in events if press_is_unseen(x, old_seen, recovery_keys)], key=lambda x: (x["published"], x["key"])) if initialized else []
    new_cns = [x for x in cns_trials if x["nct"] not in old_cns and fresh_publication(x.get("first_posted", ""))] if initialized else []

    maplight_press_updates: list[dict] = []
    current_maplight_milestones = set(old_maplight_milestones)
    if maplight_health_ok:
        for item in maplight_events:
            keys = set(item.get("milestone_keys") or [])
            unseen = keys - old_maplight_milestones
            if initialized and old_maplight_version >= MAPLIGHT_TRACK_VERSION and unseen:
                maplight_press_updates.append(item)
            current_maplight_milestones.update(keys)
    else:
        maplight_snapshots = old_maplight
        maplight_updates = []
        new_maplight_trials = []

    source_version = int(old.get("source_version") or 0)
    if initialized and source_version < 6:
        # Source coverage expanded after the first baseline. Do not replay
        # historical GS030/Nanoscope/Ray/Restore Vision/Augelux/MapLight items as new events.
        new_items = []
        rv001_updates = []
        maplight_updates = []
        new_maplight_trials = []

    if old_maplight_version < MAPLIGHT_TRACK_VERSION:
        maplight_press_updates = []
        maplight_updates = []
        new_maplight_trials = []

    now = dt.datetime.now(KST)
    # Preserve failed individual sources and defer overflow without advancing its seen key or snapshot.
    snapshots = {**old_trials, **snapshots}
    rv001_snapshot = rv001_snapshot or old_rv001
    groups = [new_items, trial_updates, rv001_updates, maplight_press_updates, maplight_updates, new_maplight_trials, new_cns]
    chosen, deferred = select_alert_batch(groups, now) if initialized else ([[] for _ in groups], 0)
    report_items, report_trials, report_rv, report_map_press, report_map_trials, report_new_map, report_cns = chosen
    chosen_trials = {x["nct"] for x in report_trials}
    for row in trial_updates:
        if row["nct"] not in chosen_trials:
            snapshots[row["nct"]] = old_trials[row["nct"]]
    if rv001_updates and not report_rv:
        rv001_snapshot = old_rv001
    chosen_map_trials = {x["nct"] for x in report_map_trials}
    for row in maplight_updates:
        if row["nct"] not in chosen_map_trials:
            maplight_snapshots[row["nct"]] = old_maplight[row["nct"]]
    chosen_new_map = {x["nct"] for x in report_new_map}
    for row in new_maplight_trials:
        if row["nct"] not in chosen_new_map:
            maplight_snapshots.pop(row["nct"], None)
    chosen_map_press = {k for x in report_map_press for k in x.get("milestone_keys", [])}
    if initialized and old_maplight_version >= MAPLIGHT_TRACK_VERSION:
        current_maplight_milestones = old_maplight_milestones | chosen_map_press
    represented = report_items if initialized else events
    current_keys = sorted(old_seen | {x["key"] for x in represented})
    for row in report_items:
        recovery_keys.difference_update(row.get("legacy_keys", []))
    cns_ids = sorted(old_cns | {x["nct"] for x in (report_cns if initialized else cns_trials)})
    pending = {
        "initialized": True,
        "version": 1,
        "source_version": 10,
        "legacy_unsent_keys": sorted(recovery_keys),
        "deferred_report_events": deferred,
        "ray_official_index_verified": ray_official_index_ok,
        "maplight_track_version": MAPLIGHT_TRACK_VERSION if maplight_health_ok else old_maplight_version,
        "maplight_last_successful_check_kst": dt.datetime.now(KST).isoformat(timespec="seconds") if maplight_health_ok else old.get("maplight_last_successful_check_kst"),
        "maplight_health_ok": maplight_health_ok,
        "maplight_optogenetics_bridge_verified": maplight_bridge_ok,
        "maplight_seen_milestone_keys": sorted(current_maplight_milestones) if maplight_health_ok else list(old.get("maplight_seen_milestone_keys") or []),
        "last_checked_kst": dt.datetime.now(KST).isoformat(timespec="seconds"),
        "nobel_2026_verified": bool(nobel_ok or old.get("nobel_2026_verified")),
        "seen_event_keys": current_keys,
        "trial_snapshots": snapshots,
        "rv001_registry_snapshot": rv001_snapshot,
        "maplight_trial_snapshots": maplight_snapshots,
        "cns_trial_ids": cns_ids,
        "relevant_press_events": len(events),
        "source_errors": errors,
        "maplight_source_errors": maplight_errors,
    }
    for k in ("last_successful_delivery_kst", "telegram_message_ids", "bot_username"):
        if old.get(k) is not None:
            pending[k] = old[k]
    save_json(PENDING, pending)

    if initialized and any(chosen):
        report = render_alert(*chosen, now)
        # Use existing Korean quality validation, not a bypass of the shared sender.
        from bio_korean_guard_strict_v2 import ensure_korean_text
        report = ensure_korean_text(report)
        if len(report.encode("utf-16-le")) // 2 > 3400:
            raise RuntimeError("translated report exceeds bounded one-message size")
        ALERT.write_text(report, encoding="utf-8")
        # This local reservation does NOT advance seen keys. The existing always()
        # state commit preserves it on sender error; a successful receipt replaces
        # it with PENDING. A runner crash before git persistence is still a limit.
        reserved = dict(old)
        reserved["optogenetics_delivery_pending"] = {
            "status": "delivery_unconfirmed",
            "run_id": os.environ.get("GITHUB_RUN_ID", ""),
            "reserved_at_kst": now.isoformat(timespec="seconds"),
            "report_digest": key_for(report),
        }
        save_json(STATE, reserved)

    STATUS.write_text(
        "# 광유전학 임상·허가 감시 상태\n\n"
        f"- 노벨상 공식 검증: **{'성공' if nobel_ok else '실패'}**\n"
        f"- MapLight 전용 감시: **{'정상' if maplight_health_ok else '보류 — MapLight 기준선 미갱신'}**\n"
        f"- MapLight 광유전학 기반 약물발굴 연결: **{'성공' if maplight_bridge_ok else '실패'}**\n"
        f"- 공식 소스 정상 조회: **{successful}/{expected_sources}** · 최소 통과 **{minimum_successful}**\n"
        f"- 공식 기업 이벤트 기준선: **{len(events)}건**\n"
        f"- 추적 ClinicalTrials.gov 임상: **{len(snapshots)}건**\n"
        f"- 일본 jRCT RV-001 등록: **{'확인' if rv001_snapshot else '확인 실패'}**\n"
        f"- MapLight 광유전학 기반 약물발굴 임상: **{len(maplight_snapshots)}건**\n"
        f"- MapLight 신규 변화: **{len(maplight_press_updates) + len(maplight_updates) + len(new_maplight_trials)}건**\n"
        f"- 비망막 중추신경계 광유전학 임상: **{len(cns_trials)}건**\n"
        f"- 이번 알림 포함: **{sum(map(len, chosen))}건** · 미발송 유지: **{deferred}건**\n"
        f"- 일반 자료 상태: **{'일부 조회·판정 실패' if errors else '확인'}**\n"
        + "".join(f"- 일반 오류 상세: {error}\n" for error in errors)
        + f"- 일반 소스 오류: **{len(errors)}건** · MapLight 소스 오류: **{len(maplight_errors)}건**\n"
        + "".join(f"- MapLight 오류 상세: {error}\n" for error in maplight_errors),
        encoding="utf-8",
    )

    print(
        f"optogenetics_watch initialized_before={initialized} press={len(events)} "
        f"trial_updates={len(trial_updates)} rv001_updates={len(rv001_updates)} "
        f"maplight_press={len(maplight_press_updates)} maplight_updates={len(maplight_updates)} "
        f"maplight_new={len(new_maplight_trials)} maplight_health={int(maplight_health_ok)} cns_new={len(new_cns)} "
        f"alert={int(ALERT.exists())} errors={len(errors)} maplight_errors={len(maplight_errors)}"
    )
    if errors:
        print("optogenetics_source_errors=" + json.dumps(errors, ensure_ascii=False))
    if maplight_errors:
        print("maplight_source_errors=" + json.dumps(maplight_errors, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        self_test()
        raise SystemExit(0)
    raise SystemExit(main())

