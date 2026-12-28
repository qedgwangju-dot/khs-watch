#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from collections import defaultdict
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

OUT = Path("out")
STATE = Path("data/us_hyperscaler_company_risk_state.json")
PENDING = OUT / "us_hyperscaler_company_risk_pending_state.json"
ALERT = OUT / "us_hyperscaler_company_risk_alert.txt"
STATUS = OUT / "us_hyperscaler_company_risk_status.md"

FORMAT_VERSION = 4
LOOKBACK_DAYS = 10
MAX_ALERT_AGE_DAYS = 7
SIGNAL_WINDOW_DAYS = 30
HEADERS = {"User-Agent": "khs-watch/1.0 (+https://github.com/qedgwangju-dot/khs-watch)"}
NJDEP_DATAONE = "https://dep.nj.gov/newsrel/26_0044/"
NEBIUS_MICROSOFT = "https://nebius.com/newsroom/nebius-announces-multi-billion-dollar-agreement-with-microsoft-for-ai-infrastructure"

TRACKED = {
    "Amazon/AWS": ("amazon", "aws"),
    "Microsoft": ("microsoft", "azure", "nebius", "dataone", "data one", "vineland"),
    "Alphabet/Google": ("google", "alphabet"),
    "Meta": ("meta", "facebook"),
    "Oracle": ("oracle",),
    "Alibaba": ("alibaba", "aliyun"),
    "ByteDance": ("bytedance", "tiktok", "douyin"),
    "Tencent": ("tencent",),
    "xAI": ("xai", "x.ai", "colossus"),
    "CoreWeave": ("coreweave",),
    "Nebius": ("nebius", "dataone", "data one", "vineland"),
}

SEARCHES = {
    "Amazon/AWS": [
        '"Amazon" data center fine permit violation generator environmental safety',
        '"AWS" data center stop work lawsuit emissions water fire generator',
    ],
    "Microsoft": [
        '"Microsoft" data center fine permit violation generator environmental safety',
        '"Nebius" Microsoft data center fine permit generator',
        '"DataOne" Vineland Microsoft data center generator permit',
    ],
    "Alphabet/Google": [
        '"Google" data center fine permit violation generator environmental safety',
        '"Google" data center water lawsuit gas plant permit',
    ],
    "Meta": [
        '"Meta" data center fine permit violation generator environmental safety',
        '"Meta" data center water lawsuit gas power permit',
    ],
    "Oracle": [
        '"Oracle" data center fine permit violation generator environmental safety',
        '"Stargate" data center permit violation lawsuit power',
    ],
    "Alibaba": [
        '"Alibaba Cloud" data center fine permit violation environmental safety',
    ],
    "ByteDance": [
        '"ByteDance" data center fine permit violation environmental safety',
    ],
    "Tencent": [
        '"Tencent" data center fine permit violation environmental safety',
    ],
    "xAI": [
        '"xAI" data center fine permit violation generator environmental safety',
        '"Colossus" Memphis gas turbine permit violation fine',
    ],
    "CoreWeave": [
        '"CoreWeave" data center fine permit violation generator environmental safety',
    ],
    "Nebius": [
        '"Nebius" data center fine permit violation generator environmental safety',
        '"DataOne" Vineland Nebius data center generator permit',
    ],
}

RISK_TERMS = (
    "fine", "fined", "penalty", "violation", "violating", "unpermitted", "without permit",
    "permit violation", "air pollution", "emission", "environmental", "stop work", "stop-work",
    "shutdown", "cease operations", "lawsuit", "sue", "sued", "court ruling", "investigation", "regulator", "enforcement",
    "generator", "gas turbine", "fire", "explosion", "safety", "water", "moratorium",
    "zoning", "community opposition", "local opposition", "ratepayer", "curtailment", "noise",
    "delay", "delayed", "denied", "rejected", "force majeure", "injunction", "appeal",
    "interconnection", "grid connection", "power shortage", "pipeline", "permit denied",
)

REPUTABLE = (
    "reuters", "associated press", "ap news", "bloomberg", "financial times", "wall street journal",
    "the guardian", "ars technica", "whyy", "new jersey monitor", "inquirer", "6abc", "utility dive",
    "data center dynamics", "datacenterdynamics", "the register", "s&p global", "cnbc",
)
OFFICIAL_HINTS = (
    "department of environmental protection", "dep", "governor", "city of ", "county",
    "public utility commission", "public service commission", "ferc", "epa", "tceq",
    "planning board", "state of ",
)

STOP = {
    "data","center","centers","centre","centres","datacenter","ai","the","a","an","and","or","of","to",
    "for","in","on","with","from","new","says","over","after","as","at","its","us","u","s","2026",
    "microsoft","amazon","aws","google","meta","oracle","alibaba","bytedance","tencent","xai","coreweave",
    "nebius",
}

def norm(v: str | None) -> str:
    return re.sub(r"\s+", " ", v or "").strip()

def sha(v: str) -> str:
    return hashlib.sha256(v.encode("utf-8")).hexdigest()

def parse_date(v: str) -> dt.datetime | None:
    try:
        d = parsedate_to_datetime(v)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(dt.timezone.utc)
    except Exception:
        return None

def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise RuntimeError("Existing hyperscaler risk state unreadable; refusing baseline reset") from exc

def fetch_json(url: str, timeout=20):
    r = requests.get(url, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    return r.json()

def fx_rate(old=None) -> tuple[float | None, str]:
    for url, parser, name in (
        ("https://open.er-api.com/v6/latest/USD", lambda x: x["rates"]["KRW"], "ER-API"),
        ("https://api.frankfurter.app/latest?from=USD&to=KRW", lambda x: x["rates"]["KRW"], "Frankfurter"),
    ):
        try:
            v = float(parser(fetch_json(url)))
            if 500 < v < 3000:
                return v, name
        except Exception:
            pass
    return (float(old), "직전 저장값") if old else (None, "확인 불가")

def krw(usd: float, fx: float) -> str:
    won = usd * fx
    eok = round(won / 100_000_000)
    jo, rem = divmod(eok, 10000)
    if jo and rem:
        return f"약 {jo:,}조 {rem:,}억원"
    if jo:
        return f"약 {jo:,}조원"
    return f"약 {rem:,}억원"

def _rss_rows(content: bytes, fallback_source: str) -> list[dict]:
    root = ET.fromstring(content)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=MAX_ALERT_AGE_DAYS)
    rows = []
    for item in root.findall(".//item")[:50]:
        title = norm(item.findtext("title"))
        link = norm(item.findtext("link"))
        pub = norm(item.findtext("pubDate"))
        source = ""
        for child in list(item):
            if str(child.tag).lower().endswith("source"):
                source = norm(child.text)
                if source:
                    break
        if not source and " - " in title:
            source = norm(title.rsplit(" - ", 1)[-1])
        source = source or fallback_source
        d = parse_date(pub)
        if not title or not link or d is None or d < cutoff:
            continue
        low = title.lower()
        if not any(k in low for k in RISK_TERMS):
            continue
        rows.append({"title": title, "link": link, "source": source, "published": d.isoformat()})
    return rows


def google_news(query: str) -> list[dict]:
    google_url = "https://news.google.com/rss/search?" + urllib.parse.urlencode({
        "q": query + f" when:{LOOKBACK_DAYS}d",
        "hl": "en-US",
        "gl": "US",
        "ceid": "US:en",
    })
    try:
        r = requests.get(google_url, headers=HEADERS, timeout=12)
        r.raise_for_status()
        return _rss_rows(r.content, "Google News")
    except Exception as google_exc:
        # GitHub-hosted runners can be rate-limited by Google News RSS.
        # Use an independent RSS fallback rather than silently losing the company scan.
        bing_url = "https://www.bing.com/news/search?" + urllib.parse.urlencode({
            "q": query,
            "format": "RSS",
        })
        try:
            r = requests.get(
                bing_url,
                headers={**HEADERS, "User-Agent": "Mozilla/5.0 (compatible; khs-watch/1.0)"},
                timeout=12,
            )
            r.raise_for_status()
            return _rss_rows(r.content, "Bing News")
        except Exception as bing_exc:
            raise RuntimeError(
                f"news RSS failed: Google={type(google_exc).__name__}, Bing={type(bing_exc).__name__}"
            ) from bing_exc

def tokens(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", title.lower())
    return {w for w in words if len(w) >= 3 and w not in STOP}

def similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)

def source_class(source: str) -> str:
    low = source.lower()
    # Short substrings such as dep must never classify Claim Depot as a regulator.
    if low.strip() in {"dep", "epa", "ferc", "tceq"} or re.match(r"^(?:city|county|state) of ", low) or any(x in low for x in ("department of environmental protection", "public utility commission", "public service commission", "planning board", "office of the governor")):
        return "공식"
    if any(x in low for x in REPUTABLE):
        return "신뢰보도"
    return "기타"

def direct_discovery_url(link: str) -> str:
    # Bing RSS often contains the publisher URL as an explicit parameter.
    # Resolve that locally; never treat an aggregator as a publisher.
    p = urllib.parse.urlsplit(link)
    if (p.hostname or "").lower() in {"bing.com", "www.bing.com"} and p.path == "/news/apiclick.aspx":
        values = urllib.parse.parse_qs(p.query).get("url", [])
        if len(values) == 1 and original_url_allowed(values[0]):
            return values[0]
    return link

def resolve(link: str) -> str:
    link = direct_discovery_url(link)
    if "news.google.com" not in link:
        return link
    try:
        # Decoder is optional. Dependency/API breakage must not stop the watcher.
        from googlenewsdecoder import gnewsdecoder
        result = gnewsdecoder(link, interval=0.1)
        if isinstance(result, dict) and result.get("status") and result.get("decoded_url"):
            return str(result["decoded_url"])
    except Exception:
        pass
    return link

def clean_title(title: str, source: str) -> str:
    value = html.unescape(re.sub(r"<[^>]+>", " ", title))
    value = re.sub(r"\s+", " ", value).strip()
    if " - " in value:
        head, tail = value.rsplit(" - ", 1)
        if re.sub(r"\W+", "", tail.lower()) in re.sub(r"\W+", "", source.lower()):
            value = head.strip()
    return value

def companies_for(text: str) -> list[str]:
    low = text.lower()
    out = []
    for company, aliases in TRACKED.items():
        if any(alias in low for alias in aliases):
            out.append(company)
    return out

def event_fingerprint(company: str, titles: list[str]) -> str:
    counts = defaultdict(int)
    for t in titles:
        for tok in tokens(t):
            counts[tok] += 1
    common = sorted(k for k, v in counts.items() if v >= max(1, min(2, len(titles))))[:18]
    return sha(company + "|" + "|".join(common))


# Incident identity is independent of the company used to search for coverage.
# Case 1:26-cv-15404 is verified from the filed complaint (2026-12-02),
# WHYY, the Philadelphia Inquirer and New Jersey Monitor. The seven legacy
# hashes below were reconciled against successful production receipts in runs
# 1219, 1220, 1221 and 1225. Never mark a new event sent merely by seeing it.
VINELAND_CASE = "us-njd-1-26-cv-15404-filed-20261202"
VINELAND_LEGACY = frozenset({
    "3508a62f60d8c277236703b9a1240ec0aa3c7fa8690b84db3d3e5725734ee509",
    "096c17ff6b33874d13849faca931fddd192df2a88ef854b66f451b905f5fb435",
    "708d64c1a916fee7175edd446ce8ae09af4db56425e84cf5f6065ca6748f2e83",
    "cbee4be0fd71efac564e02120b0f438a36bdb62d5c4f604341e6e5175563c73f",
    "91c07f3fc1594eab79fd9550c2fc9e6c9690c374ced9423984e099541ec1101b",
    "3375f11fba4f61ed0a7cb2cfe4a9871f241eefdf506a56f9600032dcf1912f44",
    "25585a5f6045f12d0863e4e4e723758cc1439ab77fff4bd0c8b0c56b9b135f7b",
    # Reconciled with actual delivery #1269, 2026-12-08 11:28:31 UTC.
    "event-0bd302b540149415c00eda4ec398851b3d0f1bbfa249c77b75dd779a4c1d3103",
    "dbdf27c1302abdb736c6fb8e18af428a60ffd9209a459bd19695440420f3df9e",
})
VINELAND_HEADLINES = (
    "Vineland residents sue Microsoft over data center noise, reduced property values",
    "Noise from Vineland data center is ‘pervasive and inescapable,’ new lawsuit says",
    "Vineland residents sue the companies behind a massive data center over ‘inescapable’ noise",
    "Cumberland County residents sue the companies behind a massive data center over ‘inescapable’ noise",
    "Microsoft sued by families sick of data center’s 24/7 noise, high-pitched squealing",
    "Vineland NJ residents sue over Microsoft data center",
    "Vineland neighbors sue Microsoft, Nebius and DataOne over AI data center noise",
    "Lieff Cabraser and Co-Counsel Announce Federal Class Action Lawsuit for Data Center Harms Against Microsoft, Nebius, and DataOne",
)
ENFORCEMENT_KEY = "dataone-vineland-generator-enforcement-20260922"
# Preserve the key actually delivered in Actions #1541, 2026-12-28 20:30 UTC.
# This is a later administrative settlement, not the September notice or December civil suit.
SETTLEMENT_KEY = "event-a9f7d0ebfd60ddab626805ed1dc4fb49e716fd420dbef5be34c0706b268f0380"
SETTLEMENT_NJDEP = "https://dep.nj.gov/newsrel/26_0058/"
SETTLEMENT_CORRECTION_KEY = "dataone-vineland-20261221-official-amount-generator-deadlines-correction-v1"
SETTLEMENT_MEDIA = (
    ("The Philadelphia Inquirer", "South Jersey data center owner to pay nearly $2 million after clean-air violations", "https://www.inquirer.com/news/new-jersey/vineland-data-center-dataone-violation-fine-20261221.html"),
    ("WHYY", "Vineland data center to pay $2 million to New Jersey over environmental violations", "https://whyy.org/articles/vineland-data-center-fine-environmental-violations/"),
)
FIXED_INCIDENTS = frozenset({VINELAND_CASE, ENFORCEMENT_KEY})
# These redistributors appeared in the actual false-positive reports.
# They may be discovery leads, but cannot establish independent corroboration.
REDISTRIBUTORS = (
    "newsbreak", "tradersunion", "tokenpost", "wisevoter",
    "google news", "bing news", "msn", "yahoo", "businesswire",
    "prnewswire", "globenewswire",
)

def headline_id(title):
    return " ".join(re.findall(r"[a-z0-9]+", html.unescape(title or "").lower()))

def publisher_id(source):
    key = re.sub(r"[^a-z0-9]", "", (source or "").lower())
    if "inquirer" in key:
        return "philadelphiainquirer"
    if key in {"ap", "apnews", "associatedpress"}:
        return "associatedpress"
    return key

# A court filing is identified by docket and procedural stage, not by headlines.
VERIFIED_CASE_TITLES = (
    "AI data center class action alleges noise, pollution affect New Jersey residents",
    "Vineland, New Jersey residents sue DataOne, Nebius and Microsoft over data center noise",
    "Vineland residents sue DataOne, Nebius and Microsoft over data center noise",
    "Vineland Residents Sue Microsoft, Nebius and DataOne Over Data Center Noise and Pollution",
    "Data Center Lawsuit Alleges New Jersey DataOne Facility Harms Nearby Residents with Constant Industrial Noise",
    "Weitz & Luxenberg Sues Microsoft and Others Over Data Center Noise in Vineland, NJ",
)
VERIFIED_CASE_URLS = {
    "claimdepot.com/cases/vineland-class-action-alleges-ai-data-center-with-62-unpermitted-generators-creates-inescapable-noise",
    "6abc.com/post/vineland-new-jersey-residents-sue-dataone-nebius-microsoft-data-center-noise/20118849",
    "news.ssbcrack.com/vineland-residents-sue-microsoft-nebius-and-dataone-over-data-center-noise-and-pollution",
    "classaction.org/news/data-center-lawsuit-alleges-new-jersey-dataone-facility-harms-nearby-residents-with-constant-industrial-noise",
    "weitzlux.com/firm-news/vineland-nj-data-center-noise-lawsuit",
}
CASE_RE = re.compile(r"\b(\d{1,2})\s*:\s*(20\d{2}|\d{2})\s*-?\s*cv\s*-?\s*(\d{3,7})\b", re.I)
KNOWN_DOCKET = "1:26-cv-15404"

def docket_ids(text):
    return {f"{int(d)}:{y[-2:]}-cv-{int(n)}" for d, y, n in CASE_RE.findall(text or "")}

def material_legal_update(title):
    t = headline_id(title)
    return bool(re.search(
        r"\b(?:judge|court)\b.{0,90}\b(?:orders?|ordered|rules?|ruled|grants?|granted|denies|denied|dismisses|dismissed|certifies|certified)\b"
        r"|\b(?:settles?|settled|settlement reached|settlement approved|appeal filed|appeals ruling|files appeal|filed an appeal|class certified|motion filed|files motion|amended complaint filed|files amended complaint|moves to dismiss|motion to dismiss filed|sets hearing|hearing scheduled|files response|filed a response|injunction granted|injunction denied|judgment entered|counterclaim filed|suit dismissed)\b", t))

def filing_alias(title):
    return headline_id(title) in {headline_id(x) for x in VINELAND_HEADLINES + VERIFIED_CASE_TITLES}

def url_id(url):
    p = urllib.parse.urlsplit(url or "")
    return (p.hostname or "").lower().removeprefix("www.") + p.path.rstrip("/")

def event_case_decision(event, originals=()):
    titles = list(event.get("titles", [])) + [event.get("title", "")]
    lead = event.get("title", "")
    keys = {event.get("event_key"), event.get("fp"), *event.get("legacy_keys", [])}
    if VINELAND_CASE in keys or keys.intersection(VINELAND_LEGACY):
        return "same"
    # Explicit future procedural action always takes precedence over a recap.
    if material_legal_update(lead):
        return "update"
    article_ids = set().union(*(docket_ids(x.get("body", "")) for x in originals))
    title_ids = docket_ids(" ".join(titles))
    ids = article_ids | title_ids
    if len(ids) > 1:
        return "hold"  # an article may refer to a different, earlier lawsuit
    if ids and KNOWN_DOCKET not in ids:
        return "other"
    if filing_alias(lead) or url_id(event.get("url")) in VERIFIED_CASE_URLS:
        return "same"
    filing_context = bool(re.search(r"\b(?:sue[sd]?|lawsuits?|class action|complaint|litigation)\b", headline_id(" ".join(titles))))
    if article_ids == {KNOWN_DOCKET} and filing_context:
        for a in originals:
            body = headline_id(a.get("body", ""))
            if KNOWN_DOCKET in docket_ids(a.get("body", "")) and ("vineland" in body or ("new jersey" in body and "dataone" in body)):
                return "same"
    # Match an original article with the actual filed date and all defendants,
    # rather than infer a new case from changing publisher/headline metadata.
    for a in originals:
        if url_id(a.get("url")) in VERIFIED_CASE_URLS:
            return "same"
        body = headline_id(a.get("body", ""))
        if (filing_context and "vineland" in body and all(x in body for x in ("dataone", "nebius", "microsoft"))
            and re.search(r"\b(?:filed|filing)\b.{0,100}\b(?:december|dec) 2 2026\b", body)
            and re.search(r"\b(?:hernandez|ayrer|freeman)\b", body)):
            return "same"
    blob = headline_id(" ".join(titles) + " " + " ".join(a.get("body", "") for a in originals))
    legal = re.search(r"\b(?:sue[sd]?|lawsuits?|class action|complaint|litigation)\b", blob)
    place = re.search(r"\b(?:vineland|cumberland county|new jersey)\b", blob)
    harm = re.search(r"\b(?:noise|pollution|nuisance|vibrations?|generators?)\b", blob)
    parties = sum(bool(re.search(r"\b" + x + r"\b", blob)) for x in ("dataone", "nebius", "microsoft"))
    if legal and harm and (place or parties >= 2) and (filing_context or not stage_signature(lead)):
        return "hold"  # never turn an unidentified potentially related filing into a new event
    return "other"

def canonical_case_record(event):
    record = vineland_filing()
    record["legacy_keys"] = sorted(set(record["legacy_keys"]) | {x for x in [event.get("event_key"), event.get("fp"), *event.get("legacy_keys", [])] if x})
    record["observed_headlines"] = list(dict.fromkeys(event.get("observed_headlines", []) + event.get("titles", []) + [event.get("title", "")]))
    return record

def body_shingles(body):
    words = headline_id(body).split()[:1200]
    return {tuple(words[i:i+5]) for i in range(max(0, len(words)-4))}

def independent_originals(originals):
    selected = []
    for a in originals:
        host = url_id(a.get("url", "")).split("/", 1)[0]
        shingles = body_shingles(a.get("body", ""))
        if not host or len(shingles) < 25:
            continue
        duplicate = False
        for b in selected:
            bh = url_id(b.get("url", "")).split("/", 1)[0]
            bs = body_shingles(b.get("body", ""))
            overlap = len(shingles & bs) / max(1, min(len(shingles), len(bs)))
            if host == bh or overlap >= 0.60 or (a.get("origin") and a["origin"] == b.get("origin")):
                duplicate = True
                break
        if not duplicate:
            selected.append(a)
    return selected

def candidate_verdict(event, originals):
    decision = event_case_decision(event, originals)
    if decision == "same":
        return "same", []
    independent = independent_originals(originals)
    if decision == "hold" or len(independent) < 2:
        return "hold", independent
    # A separate lawsuit needs positive evidence; a different title isn't enough.
    if decision == "update" and not all(material_legal_update(x.get("title", "")) for x in independent[:2]):
        return "hold", independent
    ids = [docket_ids(x.get("body", "")) for x in independent[:2]]
    if ids[0] and ids[1] and not ids[0].intersection(ids[1]):
        return "hold", independent
    return "new", independent

def filing_headline(title):
    return filing_alias(title)

def stage_signature(title):
    t = headline_id(title)
    for stage, pattern in (
        ("settlement", r"\b(settles?|settled|settlement)\b"),
        ("appeal", r"\b(appeals?|appealed)\b"),
        ("court_order", r"\b(judge|court)\b.*\b(orders?|ordered|rules?|ruled|denies|denied|dismisses|dismissed|grants?|granted)\b"),
        ("court_order", r"\b(injunction granted|injunction denied|court ruling)\b"),
        ("filing", r"\b(sues?|sued|lawsuits?|complaints?|class action)\b"),
        ("enforcement", r"\b(fine[ds]?|penalt(y|ies)|unpermitted|without permit)\b"),
        ("incident", r"\b(fire|explosion)\b"),
        ("permit", r"\b(permit denied|permit denial|stop work|moratorium)\b"),
    ):
        if re.search(pattern, t):
            return stage
    return ""

def compatible_stage(a, b):
    sa, sb = stage_signature(a), stage_signature(b)
    return not (sa and sb and sa != sb)

def credible_rows(cluster):
    # Count distinct publisher origins AND distinct headline text. Identical
    # syndicated copies do not satisfy the two-source gate by themselves.
    selected = []
    publishers, headlines = set(), set()
    for row in sorted(cluster, key=lambda x: (
        0 if source_class(x["source"]) == "공식" else 1 if source_class(x["source"]) == "신뢰보도" else 2,
        x["published"], x["source"],
    )):
        pub = publisher_id(row["source"])
        title = headline_id(clean_title(row["title"], row["source"]))
        if not pub or not title or pub in publishers or title in headlines:
            continue
        if any(re.sub(r"[^a-z0-9]", "", name) in pub for name in REDISTRIBUTORS):
            continue
        selected.append(row)
        publishers.add(pub)
        headlines.add(title)
    return selected

def direct_title_companies(titles):
    # Search query membership alone is not evidence of company involvement.
    blob = " " + " ".join(headline_id(t) for t in titles) + " "
    out = []
    for company, aliases in TRACKED.items():
        if company == "Microsoft":
            aliases = ("microsoft", "azure")
        elif company == "Nebius":
            aliases = ("nebius",)
        for alias in aliases:
            if " " + headline_id(alias) + " " in blob:
                out.append(company)
                break
    return out

def event_titles(event):
    return {headline_id(t) for t in event.get("titles", []) + [event.get("title", "")] if headline_id(t)}

def same_incident(a, b):
    ka, kb = a.get("event_key"), b.get("event_key")
    if ka in FIXED_INCIDENTS or kb in FIXED_INCIDENTS:
        return ka == kb
    if ka and kb and ka == kb:
        return True
    if material_legal_update(a.get("title", "")) != material_legal_update(b.get("title", "")):
        return False
    urls_a = {url_id(x.get("url")) for x in a.get("original_sources", []) if x.get("url")}
    urls_b = {url_id(x.get("url")) for x in b.get("original_sources", []) if x.get("url")}
    return bool(event_titles(a) & event_titles(b) or urls_a & urls_b)

def vineland_filing():
    return {
        "event_key": VINELAND_CASE,
        "companies": ["Microsoft", "Nebius"],
        "confirmed_companies": ["Microsoft", "Nebius"],
        "company": "Microsoft·Nebius",
        "title": "미국 뉴저지 연방법원, Vineland 데이터센터 소음 관련 집단소송 제기(2026-12-02, 1:26-cv-15404)",
        "url": "https://newjerseymonitor.com/wp-content/uploads/2026/12/Vineland-data-center-lawsuit.pdf",
        "published": "2026-12-02T00:00:00+00:00",
        "date_basis": "소장 접수일(미국 현지 날짜)",
        "sources": ["뉴저지 연방법원 소장", "WHYY", "The Philadelphia Inquirer", "New Jersey Monitor"],
        "titles": list(VINELAND_HEADLINES + VERIFIED_CASE_TITLES),
        "legacy_keys": sorted(VINELAND_LEGACY),
        "driver": "환경",
    }

def combine_history(previous, incoming):
    # Preserve the first established identity and date. Do not refresh the
    # 30-day window when an old story is syndicated or re-indexed.
    if incoming.get("event_key") == VINELAND_CASE:
        combined = canonical_case_record(incoming)
        for name in ("legacy_keys", "observed_headlines"):
            combined[name] = list(dict.fromkeys(previous.get(name, []) + combined.get(name, [])))
        return combined
    if incoming.get("event_key") in FIXED_INCIDENTS:
        return dict(incoming)
    if incoming.get("event_key") == SETTLEMENT_KEY and incoming.get("official_settlement_verified"):
        # Enrich the already-delivered record, retaining all historic aliases
        # and discovery/receipt-related metadata. No new alert key.
        merged = {**previous, **incoming}
        for name in ("sources", "titles", "legacy_keys"):
            merged[name] = list(dict.fromkeys(incoming.get(name, []) + previous.get(name, [])))
        return merged
    merged = dict(previous)
    for name in ("companies", "confirmed_companies", "sources", "titles", "legacy_keys"):
        merged[name] = list(dict.fromkeys(previous.get(name, []) + incoming.get(name, [])))
    merged["company"] = "·".join(sorted(merged["companies"]))
    dates = [v for v in (previous.get("published"), incoming.get("published")) if v]
    merged["published"] = min(dates) if dates else ""
    return merged

def restore_history(old, current):
    # Legacy state remains intact; only derived incident identities migrate.
    saved = old.get("event_registry")
    previous = list(saved.values()) if isinstance(saved, dict) else []
    if not previous:
        for company, rows in old.get("active_issues_by_company", {}).items():
            for row in rows:
                key = row.get("fingerprint")
                if not key or key in VINELAND_LEGACY or filing_headline(row.get("summary", "")):
                    continue
                title = row.get("summary", "")
                previous.append({
                    "event_key": key, "companies": [company],
                    "confirmed_companies": direct_title_companies([title]), "company": company,
                    "title": title, "titles": [title], "url": row.get("url", ""),
                    "published": row.get("published", ""), "sources": row.get("sources", []),
                    "date_basis": "기존 기사 게시일(사건일 미확인)", "legacy_keys": [key],
                })
    history = {}
    seen = set(old.get("seen_events", []))
    if seen & VINELAND_LEGACY:
        seen.add(VINELAND_CASE)
    for event in previous + current:
        key = event.get("event_key")
        if not key:
            continue
        if event_case_decision(event) == "same":
            event = canonical_case_record(event)
            key = VINELAND_CASE
        match = next((k for k, v in history.items() if same_incident(v, event)), key)
        entry = dict(event)
        entry["legacy_keys"] = list(dict.fromkeys(entry.get("legacy_keys", []) + [key]))
        if match in history:
            entry = combine_history(history[match], entry)
        entry["event_key"] = match
        history[match] = entry
        if match in seen or key in seen or seen.intersection(entry.get("legacy_keys", [])):
            seen.add(match)
    return history, seen

def select_new(history, seen, now, baseline=False):
    cutoff = now - dt.timedelta(days=MAX_ALERT_AGE_DAYS)
    selected = []
    for event in history.values():
        if event["event_key"] in seen:
            continue
        try:
            published = dt.datetime.fromisoformat(event["published"])
            if published.tzinfo is None:
                published = published.replace(tzinfo=dt.timezone.utc)
        except (TypeError, ValueError, KeyError):
            continue
        if published > now + dt.timedelta(days=1):
            continue
        if published >= cutoff or event.get("queued_at_utc") or (
            baseline and event["event_key"] == ENFORCEMENT_KEY
        ):
            event.setdefault("queued_at_utc", now.isoformat(timespec="seconds"))
            selected.append(event)
    return sorted(selected, key=lambda e: (e["published"], e["event_key"]))[:8]


def retain_discovery_rows(previous, incoming, now, max_rows=400):
    """Retain unpaired RSS leads across scans; never authorize a send here."""
    cutoff = now - dt.timedelta(days=MAX_ALERT_AGE_DAYS)
    future = now + dt.timedelta(days=1)
    cache = {}
    stats = {"received": 0, "retained": 0, "overflow": 0}
    previous = previous if isinstance(previous, dict) else {}
    for company in TRACKED:
        fresh = incoming.get(company, [])
        stats["received"] += len(fresh)
        candidates = previous.get(company, [])
        candidates = candidates if isinstance(candidates, list) else []
        unique = {}
        for row in candidates + fresh:
            if not isinstance(row, dict):
                continue
            title, source, link = (norm(row.get(k)) for k in ("title", "source", "link"))
            published = article_date(row.get("published"))
            if not title or not source or not link or not published or published > future:
                continue
            if filing_headline(clean_title(title, source)):
                continue
            key = (headline_id(clean_title(title, source)), publisher_id(source), link)
            old = unique.get(key)
            # Re-indexing a URL must not refresh the age of a saved article.
            if old is None or published < article_date(old["published"]):
                unique[key] = {"title": title, "source": source, "link": link,
                               "published": published.isoformat()}
        rows = sorted((r for r in unique.values() if article_date(r["published"]) >= cutoff),
                      key=lambda r: (r["published"], r["link"]), reverse=True)
        stats["overflow"] += max(0, len(rows) - max_rows)
        cache[company] = rows[:max_rows]
        stats["retained"] += len(cache[company])
    return cache, stats


def cluster_company(company: str, rows: list[dict]) -> list[dict]:
    clusters: list[list[dict]] = []
    for row in sorted(rows, key=lambda x: x["published"], reverse=True):
        if filing_headline(clean_title(row["title"], row["source"])):
            continue  # separately verified canonical filing below
        placed = False
        for cluster in clusters:
            if all(compatible_stage(row["title"], x["title"]) for x in cluster) and any(
                similarity(clean_title(row["title"], row["source"]), clean_title(x["title"], x["source"])) >= 0.23
                for x in cluster
            ):
                cluster.append(row)
                placed = True
                break
        if not placed:
            clusters.append([row])

    out = []
    for cluster in clusters:
        cluster = credible_rows(cluster)
        independent = {publisher_id(x["source"]): x["source"] for x in cluster}
        classes = {source_class(s) for s in independent.values()}
        if len(independent) < 2 or not classes.intersection({"공식", "신뢰보도"}):
            continue

        titles = [clean_title(x["title"], x["source"]) for x in cluster]
        best = sorted(
            cluster,
            key=lambda x: (
                0 if source_class(x["source"]) == "공식" else 1 if source_class(x["source"]) == "신뢰보도" else 2,
                -len(x["title"]),
            ),
        )[0]
        out.append({
            "company": company,
            "fp": event_fingerprint(company, titles),
            "title": clean_title(best["title"], best["source"]),
            "source": best["source"],
            "url": best["link"],  # Decode only in the bounded original-verification stage.
            "published": min(x["published"] for x in cluster),
            "confirmed_companies": direct_title_companies(titles),
            "sources": list(independent.values())[:5],
            "titles": titles[:8],
            "article_rows": [{"title": clean_title(x["title"], x["source"]), "source": x["source"], "link": x["link"], "published": x["published"]} for x in cluster[:12]],
        })
    return out

def canonical_event_key(event: dict) -> str:
    blob = " ".join(event.get("titles", []) + [event.get("title", "")]).lower()
    dataone_signal = (
        ("vineland" in blob)
        or ("$1.07" in blob)
        or ("$1.1m" in blob)
        or ("$1 million" in blob and "new jersey" in blob)
    )
    generator_enforcement = (
        ("generator" in blob)
        and any(k in blob for k in ("fine", "fined", "penalty", "unpermitted", "without permit"))
    )
    if event_case_decision(event) == "same":
        return VINELAND_CASE
    # Do not absorb a new lawsuit or a later enforcement action into September.
    historical_amount = bool(re.search(r"\$\s*1\.(?:07|1)\s*(?:million|m)\b|\$\s*1\s*million\b", blob))
    if dataone_signal and generator_enforcement and historical_amount and not any(
        stage_signature(t) in {"filing", "court_order", "appeal", "settlement"}
        or re.search(r"\b(new fine|second fine|another fine|again fined|additional fine)\b", headline_id(t))
        for t in event.get("titles", []) + [event.get("title", "")]
    ):
        return ENFORCEMENT_KEY
    return "event-" + sha(headline_id(event.get("title", "")) or blob)


def merge_cross_company(events: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        key = canonical_event_key(event)
        event = {**event, "event_key": key}
        for prior_key, group in grouped.items():
            if any(same_incident(event, prior) for prior in group):
                key = prior_key
                break
        grouped[key].append(event)

    merged = []
    for key, group in grouped.items():
        companies = sorted({x["company"] for x in group})
        confirmed = sorted({c for x in group for c in x.get("confirmed_companies", [])})
        companies = sorted(set(companies) | set(confirmed))
        sources, titles = [], []
        for x in group:
            sources.extend(x.get("sources", []))
            titles.extend(x.get("titles", []))
        sources = list(dict.fromkeys(sources))
        titles = list(dict.fromkeys(titles))

        if key == "dataone-vineland-generator-enforcement-20260922":
            companies = ["Microsoft", "Nebius"]
            confirmed = companies[:]
            sources = list(dict.fromkeys(["New Jersey Department of Environmental Protection"] + sources))
            titles = list(dict.fromkeys([
                "NJDEP fined DataOne Vineland $1.07 million for installing and operating 62 1,982-kW natural-gas generators without required permits"
            ] + titles))
            title = "NJDEP, DataOne Vineland에 무허가 천연가스 발전기 62기 운영으로 107만달러 벌금"
            url = NJDEP_DATAONE
            published = "2026-09-22T00:00:00+00:00"
        else:
            best = sorted(
                group,
                key=lambda x: (
                    0 if source_class(x.get("source", "")) == "공식" else 1 if source_class(x.get("source", "")) == "신뢰보도" else 2,
                    -len(x.get("title", "")),
                ),
            )[0]
            title, url = best["title"], best["url"]
            published = min(x.get("published", "") for x in group)

        merged.append({
            "event_key": key,
            "companies": companies,
            "confirmed_companies": confirmed,
            "company": "·".join(companies),
            "legacy_keys": list(dict.fromkeys(x.get("fp") for x in group if x.get("fp"))),
            "date_basis": "최초 확인 기사 게시일(실제 사건일 미확인)",
            "title": title,
            "url": url,
            "published": published,
            "sources": sources[:8],
            "titles": titles[:12],
            "article_rows": list({x["link"]: x for g in group for x in g.get("article_rows", [])}.values())[:16],
        })
    return sorted(merged, key=lambda x: x["published"], reverse=True)



# Original article verification is bounded per run. Never write article bodies to
# the public state file; only provenance, dates, identifiers and pending URLs.
MAX_ORIGINAL_READS = 8

def article_date(value):
    try:
        stamp = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (stamp if stamp.tzinfo else stamp.replace(tzinfo=dt.timezone.utc)).astimezone(dt.timezone.utc)
    except (ValueError, TypeError):
        return parse_date(str(value or ""))

def original_url_allowed(url):
    try:
        p = urllib.parse.urlsplit(url)
        host = (p.hostname or "").lower()
        if p.scheme not in {"https", "http"} or p.username or p.password or p.port not in {None, 80, 443}:
            return False
        if "." not in host or host.endswith((".local", ".internal", ".localhost")):
            return False
        import ipaddress
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return not re.fullmatch(r"[\d.]+", host)
    except (ValueError, TypeError):
        return False

def structured_article(soup, title):
    # Read only NewsArticle/Article metadata that belongs to the actual headline.
    def walk(value):
        if isinstance(value, list):
            for item in value:
                yield from walk(item)
        elif isinstance(value, dict):
            kind = value.get("@type", [])
            if isinstance(kind, str):
                kind = [kind]
            if any(str(x).lower().endswith("article") or str(x).lower() == "blogposting" for x in kind):
                yield value
            if "@graph" in value:
                yield from walk(value["@graph"])
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            obj = json.loads(tag.string or tag.get_text())
            for article in walk(obj):
                heading = norm(article.get("headline") or article.get("name"))
                if heading and (headline_id(heading) == headline_id(title) or similarity(heading, title) >= 0.55):
                    return article
        except (ValueError, TypeError, AttributeError):
            continue
    return {}

def read_original(row):
    # Existing decoder is optional. An unresolved aggregator link is not proof.
    try:
        url = resolve(row["link"])
        for _ in range(3):
            if not original_url_allowed(url) or "news.google.com" in url_id(url):
                return None
            r = requests.get(url, headers=HEADERS, timeout=(4, 7), allow_redirects=False)
            if r.is_redirect:
                url = urllib.parse.urljoin(url, r.headers.get("Location", ""))
                continue
            r.raise_for_status()
            break
        else:
            return None
        if r.is_redirect or "html" not in r.headers.get("Content-Type", "").lower():
            return None
        soup = BeautifulSoup(r.content[:2500000], "html.parser")
        node = soup.select_one("meta[property='og:title']")
        title = norm(node.get("content")) if node else norm(soup.h1.get_text(" ", strip=True)) if soup.h1 else ""
        if not title or (headline_id(title) != headline_id(row["title"]) and similarity(title, row["title"]) < 0.35):
            return None
        metadata = structured_article(soup, title)
        date_node = soup.select_one("meta[property='article:published_time'], meta[itemprop='datePublished'], meta[name='pubdate'], time[itemprop='datePublished'][datetime]")
        published = article_date(date_node.get("content") or date_node.get("datetime")) if date_node else None
        published = published or article_date(metadata.get("datePublished"))
        for tag in soup.select("script, style, nav, footer, aside"):
            tag.decompose()
        body_node = soup.find("article") or soup.find("main")
        body = norm(" ".join(p.get_text(" ", strip=True) for p in body_node.find_all("p")))[:22000] if body_node else ""
        if len(body_shingles(body)) < 25 and isinstance(metadata.get("articleBody"), str):
            body = norm(metadata["articleBody"])[:22000]
        if len(body_shingles(body)) < 25:
            return None
        wire = re.search(r"\b(?:by|reporting by|source:|copyright)\s+(?:the\s+)?(reuters|associated press)\b", title + " " + body[:2000], re.I)
        return {"url": url, "title": title, "body": body, "source": row["source"],
                "published": published.isoformat() if published else "", "origin": wire.group(1).lower() if wire else ""}
    except Exception:
        return None

def merge_candidate_rows(previous, current):
    result = dict(current)
    result["article_rows"] = list({r["link"]: r for r in previous.get("article_rows", []) + current.get("article_rows", []) if r.get("link")}.values())[:24]
    result["titles"] = list(dict.fromkeys(previous.get("titles", []) + current.get("titles", [])))[:24]
    result["legacy_keys"] = list(dict.fromkeys(previous.get("legacy_keys", []) + current.get("legacy_keys", []) + [previous.get("event_key"), current.get("event_key")]))
    result["legacy_keys"] = [x for x in result["legacy_keys"] if x]
    result["first_observed_utc"] = previous.get("first_observed_utc") or current.get("first_observed_utc")
    result["last_verification_attempt"] = previous.get("last_verification_attempt", "")
    result["verified_original_rows"] = previous.get("verified_original_rows", [])
    result["verification_offset"] = previous.get("verification_offset", 0)
    return result

def original_candidate_rows(event):
    """Prioritize direct URLs and different publishers over repeated RSS copies."""
    unique = {}
    for row in event.get("article_rows", []):
        direct = direct_discovery_url(row["link"])
        publisher = publisher_id(row["source"])
        key = (publisher, headline_id(clean_title(row["title"], row["source"])))
        item = {**row, "link": direct}
        rank = (int("news.google.com" in direct or "bing.com/news/apiclick" in direct),
                0 if source_class(row["source"]) == "공식" else 1 if source_class(row["source"]) == "신뢰보도" else 2)
        if key not in unique or rank < unique[key][0]:
            unique[key] = (rank, item)
    ordered = [v[1] for v in sorted(unique.values(), key=lambda v:(v[0],v[1]["published"],v[1]["link"]))]
    if not ordered: return []
    offset = int(event.get("verification_offset",0)) % len(ordered)
    ordered = ordered[offset:] + ordered[:offset]
    prior = event.get("verified_original_rows") or []
    # Previously successful source is re-read, not treated as a cached proof.
    first, extra, pubs, urls = [], [], set(), set()
    for row in prior + ordered:
        key = url_id(row["link"])
        publisher = publisher_id(row["source"])
        if key in urls: continue
        urls.add(key)
        if publisher not in pubs:
            first.append(row); pubs.add(publisher)
        else: extra.append(row)
    return first + extra

def verify_candidates(old, incoming, history, seen, now, reader=None):
    reader = reader or read_original
    pending = dict(old.get("verification_pending_events") or {})
    approved = []
    for event in incoming:
        key = event["event_key"]
        if key in FIXED_INCIDENTS or event_case_decision(event) == "same":
            approved.append(canonical_case_record(event) if event_case_decision(event) == "same" else event)
            continue
        if any(same_incident(v, event) for v in history.values()) or key in seen:
            # Existing incident evidence is preserved; new RSS metadata cannot
            # change its verified date, responsibility or risk classification.
            continue
        match = next((k for k, v in pending.items() if same_incident(v, event)), key)
        event = {**event, "first_observed_utc": now.isoformat(timespec="seconds")}
        pending[match] = merge_candidate_rows(pending.get(match, {}), event)
    budget = MAX_ORIGINAL_READS
    attempted = 0
    for key, event in sorted(list(pending.items()), key=lambda x: (x[1].get("last_verification_attempt", ""), x[1].get("first_observed_utc", ""), x[0])):
        if event_case_decision(event) == "same":
            approved.append(canonical_case_record(event))
            pending.pop(key)
            continue
        if any(same_incident(v, event) for v in history.values()) or key in seen:
            pending.pop(key)
            continue
        if budget < 2:
            break
        originals = []
        rows = original_candidate_rows(event)
        # Rotate the discovery pool; reread previously accessible sources first.
        offset = int(event.get("verification_offset", 0))
        used = 0
        accessible = []
        for row in rows[:min(4, budget)]:
            used += 1
            a = reader(row)
            if a:
                originals.append(a)
                if a.get("url") and a.get("title") and a.get("source"):
                    accessible.append({**row, "link": a["url"], "title": a["title"], "source": a["source"]})
            verdict_now, distinct_now = candidate_verdict(event, originals)
            if verdict_now == "same" or (verdict_now == "new" and len(distinct_now) >= 2):
                break
        # Store only source pointers/metadata, never full article text.
        event["verified_original_rows"] = accessible[:2]
        budget -= used
        attempted += used
        event["last_verification_attempt"] = now.isoformat(timespec="seconds")
        event["verification_offset"] = offset + used
        verdict, independent = candidate_verdict(event, originals)
        if verdict == "same":
            approved.append(canonical_case_record(event))
            pending.pop(key)
            continue
        dates = [article_date(a.get("published")) for a in independent]
        if verdict != "new" or len(dates) < 2 or any(d is None for d in dates) or any(d > now + dt.timedelta(days=1) for d in dates):
            event["verification_status"] = "identity_or_original_evidence_pending"
            event["verified_original_count"] = len(independent)
            continue
        original_date = min(dates)
        event = {**event, "published": original_date.isoformat(),
                 "url": independent[0]["url"],
                 "sources": list(dict.fromkeys(a["source"] for a in independent)),
                 "original_sources": [{"url": a["url"], "title": a["title"], "published": a["published"]} for a in independent],
                 "date_basis": "원문 게시일(사건일 별도 확인 필요)",
                 "verification_status": "originals_checked"}
        # If two originals explicitly identify the same New Jersey federal
        # docket, use that case ID for filings, not the publisher's headline.
        ids = [docket_ids(a["body"]) for a in independent[:2]]
        if (ids[0] and ids[0] == ids[1] and len(ids[0]) == 1 and
            all("new jersey" in headline_id(a["body"]) and "district court" in headline_id(a["body"]) for a in independent[:2]) and
            not material_legal_update(event["title"]) and stage_signature(event["title"]) == "filing"):
            event["legacy_keys"] = list(dict.fromkeys(event.get("legacy_keys", []) + [event["event_key"]]))
            event["event_key"] = "us-njd-" + next(iter(ids[0])) + "-filed"
        observed = article_date(event.get("first_observed_utc"))
        if observed and original_date >= observed - dt.timedelta(days=MAX_ALERT_AGE_DAYS):
            event.setdefault("queued_at_utc", event["first_observed_utc"])
        approved.append(event)
        pending.pop(key)
    return approved, pending, attempted


def settlement_facts(body):
    """Extract a complete, internally reconciled NJDEP settlement. Reject
    a rounded headline, another case, or a partial/ambiguous official release."""
    t = norm(body).lower()
    if not all(x in t for x in ("dataone", "vineland", "administrative consent order", "environmental mitigation", "fuel cells")):
        return None
    def number(pattern):
        m = re.search(pattern, t, re.I)
        return int(m.group(1).replace(",", "")) if m else None
    fine = number(r"settled amount of\s+\$([\d,]+)")
    mitigation = number(r"additional\s+\$([\d,]+)\s+to support environmental mitigation")
    total = number(r"in total,\s+the state is securing\s+\$([\d,]+)")
    if (fine, mitigation, total) != (486000,1485000,1971000) or fine + mitigation != total:
        return None
    if not (re.search(r"16 of the 58 generators.*?january 1,\s*2027", t) and
            re.search(r"by april 16,?\s+all 58 generators", t) and
            re.search(r"\$4,000 per day per operating generator", t) and
            re.search(r"\$10,000 per day per generator", t)):
        return None
    return {"fine_usd":fine,"mitigation_usd":mitigation,"total_usd":total,
            "first_stop":16,"total_generators":58,"first_deadline":"2027-01-01","final_deadline":"2027-04-16",
            "first_daily_usd":4000,"final_daily_usd":10000,"replacement":"연료전지 설치 중"}

def verify_vineland_settlement(old, errors, reader=None, official_body=None):
    """A direct official-source recovery for the already monitored enforcement.
    The corrected NJDEP body must reconcile and an independent original must
    confirm the same stage, fine and deadlines. No format-only replay."""
    saved=(old.get("event_registry") or {}).get(SETTLEMENT_KEY) or {}
    if saved.get("official_settlement_verified"):
        return None
    # Historical enrichment is only attempted for an already tracked incident.
    # Do not resurrect unrelated old news on a new installation.
    if not saved and SETTLEMENT_KEY not in (old.get("seen_events") or []):
        return None
    reader = reader or read_original
    try:
        if official_body is None:
            for source_url in (SETTLEMENT_NJDEP,SETTLEMENT_NJDEP.rstrip("/")):
                try:
                    response=requests.get(source_url,headers=HEADERS,timeout=(4,7))
                    response.raise_for_status()
                    if urllib.parse.urlsplit(response.url).hostname != "dep.nj.gov":
                        raise ValueError("unexpected NJDEP host")
                    body=BeautifulSoup(response.content[:2000000],"html.parser").get_text(" ",strip=True)
                    if settlement_facts(body):
                        official_body=body
                        break
                except (requests.RequestException,ValueError):
                    continue
        facts=settlement_facts(official_body or "")
        if facts is None: raise ValueError("NJDEP settlement facts incomplete")
    except Exception as exc:
        errors.append("DataOne NJDEP 최종 합의 공식 원문: "+type(exc).__name__)
        return None
    checked=None
    for source,title,url in SETTLEMENT_MEDIA:
        article=reader({"source":source,"title":title,"link":url,"published":"2026-12-21T00:00:00+00:00"})
        if not article: continue
        body=headline_id(article.get("title","")+" "+article.get("body",""))
        stamp=article_date(article.get("published"))
        from zoneinfo import ZoneInfo
        if (stamp and (stamp.date()==dt.date(2026,12,21) or stamp.astimezone(ZoneInfo("America/New_York")).date()==dt.date(2026,12,21)) and
            all(x in body for x in ("dataone","vineland","486 000","april 16","generators")) and
            ("jan 1" in body or "january 1" in body) and "nebius" in body and "microsoft" in body):
            checked=article; break
    if not checked:
        errors.append("DataOne NJDEP 최종 합의: 독립 원문 검증 대기")
        return None
    return {**saved,"event_key":SETTLEMENT_KEY,"companies":["Microsoft","Nebius"],"confirmed_companies":["Microsoft","Nebius"],
            "company":"Microsoft·Nebius","title":"뉴저지 환경보호국, DataOne Vineland 무허가 발전기 최종 합의·철거 명령",
            "url":SETTLEMENT_NJDEP,"published":"2026-12-21T00:00:00+00:00","date_basis":"뉴저지 환경보호국 공식 발표일(미국 현지 날짜)",
            "sources":["New Jersey Department of Environmental Protection",checked["source"]],
            "titles":list(dict.fromkeys(saved.get("titles",[])+[checked["title"]])),
            "original_sources":[{"url":SETTLEMENT_NJDEP,"title":"NJDEP DataOne 최종 합의","published":"2026-12-21"},
                                {"url":checked["url"],"title":checked["title"],"published":checked["published"]}],
            "verification_status":"originals_checked","official_settlement_verified":True,"settlement_facts":facts,
            "driver":"전력·인허가","incident_group":ENFORCEMENT_KEY}

def pending_settlement_correction(old,history):
    """Only enrich an actually delivered incomplete report with a distinct,
    material correction. Do not create another incident in the registry."""
    seen=set(old.get("seen_events") or [])
    event=history.get(SETTLEMENT_KEY) or {}
    if (SETTLEMENT_KEY not in seen or SETTLEMENT_CORRECTION_KEY in seen or
        not event.get("official_settlement_verified")):
        return None
    return {**event,"correction_notice":True}

def authoritative_seed_events() -> list[dict]:
    # Official enforcement + official commercial link. This is deliberately
    # separate from news search so a Google RSS outage cannot hide a material
    # regulator action.
    return [{
        "event_key": "dataone-vineland-generator-enforcement-20260922",
        "companies": ["Microsoft", "Nebius"],
        "company": "Microsoft·Nebius",
        "title": "NJDEP, DataOne Vineland에 무허가 천연가스 발전기 62기 운영으로 107만달러 벌금",
        "url": NJDEP_DATAONE,
        "published": "2026-09-22T00:00:00+00:00",
        "sources": [
            "New Jersey Department of Environmental Protection",
            "Nebius",
        ],
        "titles": [
            "NJDEP fined DataOne Vineland $1.07 million for installing and operating 62 1,982-kW natural-gas generators without required permits",
            "Nebius provides dedicated AI infrastructure capacity to Microsoft from its Vineland New Jersey data center under a five-year agreement",
        ],
    }]


def active_issue_payload(event: dict, company: str) -> dict:
    cat, relation = classify_event(event)
    if event.get("official_settlement_verified") and event.get("event_key")==SETTLEMENT_KEY:
        relationship = "파트너·고객 연계" if company=="Microsoft" else "사업·운영 연계"
        summary = event["title"] + " · 직접 행정처분 DataOne, 최종 197.1만달러·2027-04-16 전체 철거"
    elif event.get("event_key") == "dataone-vineland-generator-enforcement-20260922":
        if company == "Microsoft":
            relationship = "파트너·고객 연계"
            summary = (
                "DataOne Vineland(NJ), 62대×1,982kW 천연가스 발전기 무허가 설치·운영으로 "
                "NJDEP 107만달러 벌금·45일 내 허가 취득 또는 가동중단 명령. "
                "Microsoft는 직접 벌금 대상이 아니라 Nebius의 Vineland 전용 GPU 용량 고객."
            )
        elif company == "Nebius":
            relationship = "사업·운영 연계"
            summary = (
                "DataOne이 건설·운영하는 Nebius Vineland 시설에서 62대 천연가스 발전기 "
                "무허가 설치·운영이 적발돼 NJDEP가 107만달러 벌금과 시정명령을 부과."
            )
        else:
            relationship = "기업 연관"
            summary = event["title"]
    elif event.get("event_key") == VINELAND_CASE:
        relationship = "민사소송 피고(위법·배상책임 미확정)"
        summary = event["title"]
    else:
        relationship = "기사 제목에 명시 · 책임 미확인" if company in event.get("confirmed_companies", []) else "검색 연관 후보 · 원문 확인 필요"
        summary = event["title"]

    return {
        "fingerprint": event["event_key"],
        "company": company,
        "label": cat,
        "relationship": relationship,
        "summary": summary,
        "published": event["published"],
        "url": event["url"],
        "sources": event.get("sources", [])[:5],
    }


def classify_event(event: dict) -> tuple[str, str]:
    if event.get("official_settlement_verified") and event.get("event_key")==SETTLEMENT_KEY:
        return "규제·환경 위반", "직접 행정처분: DataOne / Nebius 시설 운영 연계 / Microsoft 전용 용량 고객"
    if event.get("event_key") == VINELAND_CASE:
        return "환경·지역사회", "민사소송 피고: DataOne·Nebius·Microsoft / 소장상 주장, 위법·배상책임 미확정"
    blob = " ".join(event["titles"]).lower()
    if any(k in blob for k in ("fine", "fined", "penalty", "violation", "unpermitted", "without permit", "enforcement")):
        cat = "규제·환경 위반"
    elif any(k in blob for k in ("fire", "explosion", "safety")):
        cat = "안전"
    elif any(k in blob for k in ("water", "air pollution", "emission", "noise")):
        cat = "환경·지역사회"
    elif any(k in blob for k in ("lawsuit", "investigation", "subpoena")):
        cat = "법적·조사"
    else:
        cat = "허가·운영"

    if event.get("event_key") == "dataone-vineland-generator-enforcement-20260922":
        relation = "직접 위반: DataOne / 연결: Nebius 인프라 → Microsoft GPU 용량 고객"
    else:
        mentioned = event.get("confirmed_companies", [])
        relation = ("기사 제목에 명시: " + "·".join(mentioned) + " / 책임 여부 원문 확인") if mentioned else "검색 연관 후보 · 당사자 여부 원문 확인 필요"
        uncertain = sorted(set(event.get("companies", [])) - set(mentioned))
        if mentioned and uncertain:
            relation += " / 검색 연관 후보: " + "·".join(uncertain)
    return cat, relation

def risk_driver(event: dict) -> str:
    if event.get("driver"):
        return event["driver"]
    blob = " ".join(event.get("titles", []) + [event.get("title", "")]).lower()
    if any(k in blob for k in (
        "interconnection", "grid connection", "power shortage", "generator", "gas turbine",
        "pipeline", "force majeure", "permit denied", "denied", "rejected",
    )):
        return "전력·인허가"
    if any(k in blob for k in ("fire", "explosion", "safety")):
        return "안전"
    if any(k in blob for k in ("zoning", "community opposition", "local opposition", "moratorium")):
        return "지역사회·입지"
    if any(k in blob for k in ("water", "air pollution", "emission", "noise", "environmental")):
        return "환경"
    if any(k in blob for k in ("lawsuit", "investigation", "injunction", "appeal")):
        return "법적·소송"
    if any(k in blob for k in ("fine", "fined", "penalty", "violation", "enforcement", "unpermitted")):
        return "규제·허가"
    return "기타"


def signal_assessment(events: list[dict]) -> dict:
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=SIGNAL_WINDOW_DAYS)
    active = []
    for event in events:
        try:
            published = dt.datetime.fromisoformat(event.get("published", ""))
            if published.tzinfo is None:
                published = published.replace(tzinfo=dt.timezone.utc)
        except Exception:
            continue
        if cutoff <= published <= dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1):
            active.append(event)

    by_driver: dict[str, dict[str, set[str]]] = defaultdict(
        lambda: {"events": set(), "companies": set()}
    )
    for event in active:
        driver = risk_driver(event)
        by_driver[driver]["events"].add(event.get("incident_group") or event.get("event_key", ""))
        by_driver[driver]["companies"].update(event.get("confirmed_companies", event.get("companies", [])))

    if not by_driver:
        return {
            "label": "개별 노이즈",
            "driver": "없음",
            "driver_event_count": 0,
            "driver_company_count": 0,
            "active_event_count": 0,
            "window_days": SIGNAL_WINDOW_DAYS,
        }

    driver, bucket = max(
        by_driver.items(),
        key=lambda kv: (len(kv[1]["events"]), len(kv[1]["companies"]), kv[0]),
    )
    event_count = len(bucket["events"])
    company_count = len(bucket["companies"])
    if event_count >= 3 and company_count >= 3:
        label = "산업 위험 신호"
    elif event_count >= 2 and company_count >= 2:
        label = "확산 주의"
    else:
        label = "개별 노이즈"

    return {
        "label": label,
        "driver": driver,
        "driver_event_count": event_count,
        "driver_company_count": company_count,
        "active_event_count": len({x.get("incident_group") or x.get("event_key", "") for x in active}),
        "window_days": SIGNAL_WINDOW_DAYS,
    }


def extract_facts(event: dict, fx: float | None) -> list[str]:
    if event.get("official_settlement_verified") and event.get("event_key")==SETTLEMENT_KEY:
        f=event["settlement_facts"]
        def money(n):
            return f"${n:,} ("+f"{n*fx/1e8:,.2f}억원)" if fx else f"${n:,} (환산 미확인)"
        return [
            f"최종 합의 {money(f['total_usd'])} = 벌금 {money(f['fine_usd'])} + 환경개선 {money(f['mitigation_usd'])}",
            f"기존 107만달러 제재의 후속 합의 · {f['first_deadline']} 16기 중단 / {f['final_deadline']} 전체 58기 중단·철거",
            f"기한 미준수 시 발전기당 하루 {money(f['first_daily_usd'])} → 최종기한 이후 {money(f['final_daily_usd'])} · 연료전지 설치 중",
        ]
    blob = " ".join(event["titles"])
    facts = []
    # Monetary fines / penalties
    m = re.search(r"\$\s*([0-9]+(?:\.[0-9]+)?)\s*(million|m|billion|b)\b", blob, re.I)
    if m and fx:
        val = float(m.group(1))
        usd = val * (1e9 if m.group(2).lower().startswith("b") else 1e6)
        facts.append(f"금액 {m.group(0)} = {krw(usd, fx)}")
    # generator count
    m = re.search(r"\b(\d{1,3})\s+(?:natural[- ]gas|gas)?\s*generators?\b", blob, re.I)
    if m:
        facts.append(f"발전기 {m.group(1)}기")
    # MW/GW
    m = re.search(r"\b([0-9]+(?:\.[0-9]+)?)\s*(MW|GW)\b", blob, re.I)
    if m:
        facts.append(f"규모 {m.group(1)}{m.group(2).upper()}")
    return facts[:3]

def render(events: list[dict], fx: float | None, fx_source: str, signal: dict) -> str:
    signal_label = signal.get("label", "개별 노이즈")
    driver = signal.get("driver", "기타")
    driver_events = int(signal.get("driver_event_count", 0) or 0)
    driver_companies = int(signal.get("driver_company_count", 0) or 0)
    lines = [
        "<b>🚨 하이퍼스케일러 기업별 규제·환경·안전 변화</b>",
        "직접 위반 당사자와 연결된 하이퍼스케일러를 분리해서 표시합니다.",
        "",
        f"<b>📡 산업 확산 판정: {html.escape(signal_label)}</b>",
        f"• 최근 {SIGNAL_WINDOW_DAYS}일 핵심 원인축: {html.escape(driver)} · 독립 사건 {driver_events}건 · 연관 기업 {driver_companies}개",
        "• 동일 사건이 파트너·고객 여러 기업에 연결돼도 독립 사건 1건으로만 계산",
        "• 독립 사건·확인 연관 기업 각각 2개 이상이면 확산 주의, 각각 3개 이상이면 산업 위험 신호",
        "• 이 판정은 규제·전력·허가 위험의 확산 폭이며 AI 데이터센터 수요 사이클 전체 판정은 아님",
        "",
    ]
    for event in events[:8]:
        cat, direct = classify_event(event)
        facts = extract_facts(event, fx)
        if event.get("correction_notice"):
            lines.append("<b>중요 정정 · 12월 29일 수신한 DataOne 보고</b>")
            lines.append("• 기존 약 200만달러 보도의 확정 금액·직접 책임자·철거 일정을 보완합니다. 동일 사건의 새 발생이 아닙니다.")
        lines.append(f"<b>{html.escape(event['company'])}</b> · {html.escape(cat)}")
        lines.append(f"• 당사자 구분: <b>{html.escape(direct)}</b>")
        lines.append(f"• {html.escape(event['title'])}")
        if facts:
            lines.append("• " + " · ".join(html.escape(x) for x in facts))
        source_label = "교차검증" if event.get("event_key") in FIXED_INCIDENTS else "서로 다른 원문 대조(재배포 중복 검사)" if event.get("verification_status") == "originals_checked" else "기존 확인 출처"
        lines.append(f"• {source_label}: {len(event['sources'])}개 · " + ", ".join(html.escape(x) for x in event["sources"][:4]))
        if event.get("date_basis"):
            lines.append(f"• 기준일: {html.escape(event['published'][:10])} · {html.escape(event['date_basis'])}")
        if event.get("event_key") == VINELAND_CASE:
            lines.append("• 같은 12월 2일 소송의 후속 기사이며, 9월 DataOne 행정처분과 별개 사건입니다.")
        if event.get("event_key")==SETTLEMENT_KEY and event.get("official_settlement_verified"):
            lines.append("• 최종 합의는 9월 행정처분의 후속 단계이며 12월 민사소송과 구분합니다. 전력 대체·가동 중단 여부를 추적합니다.")
            for original in event.get("original_sources",[])[1:]:
                lines.append(f'• <a href="{html.escape(original["url"],quote=True)}">독립 확인 원문</a>')
        lines.append(f'• <a href="{html.escape(event["url"], quote=True)}">원문</a>')
        if event.get("event_key") == "dataone-vineland-generator-enforcement-20260922":
            ms_usd = 17.4e9
            ms_krw = f" = {krw(ms_usd, fx)}" if fx else ""
            lines.append(f"• 계약 연결: Nebius가 Vineland에서 Microsoft에 전용 GPU 용량 공급 · 기본 계약가 약 $17.4B{ms_krw}")
            lines.append("• 책임 구분: NJDEP 벌금 대상은 DataOne이며 Microsoft나 Nebius에 부과된 벌금이 아닙니다.")
        lines.append("")

    lines += [
        "<b>📌 판정 기준</b>",
        "• 벌금·허가위반·환경법·공사중지·화재·폭발·물·대기·소송·규제조사만 추적",
        "• 서로 다른 2개 이상 출처가 확인될 때만 신규 알림",
        "• 고객·임차인·계약 상대방은 직접 위반 당사자로 표시하지 않음",
        "• 같은 사건 재인용·오래된 기사 재발견은 중복 차단",
    ]
    if fx:
        lines += ["", f"💱 1달러 = {fx:,.2f}원 · {html.escape(fx_source)}"]
    return "\n".join(lines).strip() + "\n"


def _risk_regression():
    # Pure, offline regression: no requests, state writes or Telegram.
    case = vineland_filing()
    now = dt.datetime(2026, 12, 5, tzinfo=dt.timezone.utc)
    previous = {"initialized": True, "seen_events": sorted(VINELAND_LEGACY | {ENFORCEMENT_KEY})}
    history, seen = restore_history(previous, [case])
    assert VINELAND_CASE in seen and len(history) == 1
    assert not select_new(history, seen, now)
    assert case["published"] == "2026-12-02T00:00:00+00:00"
    assert case["confirmed_companies"] == ["Microsoft", "Nebius"]
    assert canonical_event_key({"title": VINELAND_HEADLINES[1], "titles": [VINELAND_HEADLINES[1]]}) == VINELAND_CASE
    ruling = "Judge grants injunction in Vineland data center noise lawsuit"
    assert not filing_headline(ruling)
    assert not compatible_stage(VINELAND_HEADLINES[1], ruling)
    assert canonical_event_key({"title": ruling, "titles": [ruling]}) != VINELAND_CASE
    assert risk_driver(case) == "환경"
    assert "미확정" in classify_event(case)[1]
    def row(title, source):
        return {"title": title, "source": source, "link": "https://example.invalid/", "published": "2026-12-03T00:00:00+00:00"}
    assert len(credible_rows([row("A fine", "WHYY"), row("A fine", "NewsBreak: Local News & Alerts")])) == 1
    assert len(credible_rows([row("A fine", "WHYY"), row("A fine", "Other paper")])) == 1
    assert len(credible_rows([row("A fine", "WHYY"), row("B penalty", "New Jersey Monitor")])) == 2
    a = {**case, "event_key": "a", "title": "Example distinct facility fine", "titles": ["Example distinct facility fine"], "legacy_keys": [], "published": "2026-12-01T00:00:00+00:00"}
    b = {**a, "event_key": "b", "published": "2026-12-04T00:00:00+00:00"}
    h, _ = restore_history({"event_registry": {"a": a}}, [b])
    assert len(h) == 1 and h["a"]["published"] == a["published"]
    h, _ = restore_history({"event_registry": h}, [])
    assert "a" in h  # feed disappearance or failure cannot erase 30-day history
    many = {str(i): {**a, "event_key": str(i), "title": str(i), "titles": [str(i)]} for i in range(10)}
    first = select_new(many, set(), now)
    assert len(first) == 8
    assert len(select_new(many, {x["event_key"] for x in first}, now)) == 2

    # Reproduce the real 2026-12-08 #1269 erroneous registry plus unseen paraphrase.
    replay = {"event_key": "event-0bd302b540149415c00eda4ec398851b3d0f1bbfa249c77b75dd779a4c1d3103",
              "title": VERIFIED_CASE_TITLES[0], "titles": list(VERIFIED_CASE_TITLES[:4]),
              "legacy_keys": ["dbdf27c1302abdb736c6fb8e18af428a60ffd9209a459bd19695440420f3df9e"],
              "companies": ["Nebius"], "published": "2026-12-04T22:43:39+00:00"}
    old2 = {"initialized": True, "seen_events": [VINELAND_CASE, replay["event_key"]],
            "event_registry": {VINELAND_CASE: case, replay["event_key"]: replay}}
    h, seen2 = restore_history(old2, [case])
    assert len(h) == 1 and VINELAND_CASE in seen2 and replay["event_key"] in seen2
    assert replay["event_key"] in h[VINELAND_CASE]["legacy_keys"] and not select_new(h, seen2, now)
    ambiguous = {"event_key": "unseen-paraphrase", "title": "New Jersey homeowners bring class action over data center pollution and noise",
                 "titles": [], "article_rows": [row("New Jersey homeowners bring class action over data center pollution and noise", "WHYY")]}
    assert candidate_verdict(ambiguous, [])[0] == "hold"
    assert candidate_verdict(ambiguous, [{"body": "Vineland case 1:2026-cv-15404"}])[0] == "same"
    assert event_case_decision({"title": "California residents sue a different data center"}, [{"body": "California case 1:26-cv-15404"}]) != "same"
    assert event_case_decision({"title": "Judge sets hearing in Vineland data center noise lawsuit"}, [{"body": "Vineland case 1:26-cv-15404"}]) == "update"
    assert source_class("Claim Depot") != "공식"
    approved, held, _ = verify_candidates({}, [ambiguous], h, seen2, now, reader=lambda _: None)
    assert not approved and len(held) == 1
    approved, held, _ = verify_candidates({"verification_pending_events": held}, [], h, seen2, now,
                                         reader=lambda _: {"body": "Vineland case 1:26-cv-15404"})
    assert len(approved) == 1 and approved[0]["event_key"] == VINELAND_CASE and not held
    assert not select_new(restore_history(old2, approved)[0], seen2, now)
    print("hyperscaler_docket_original_gate_regression=passed")


    # Single-source candidates must survive a run boundary, but cannot send
    # until the original two-source gate and original-content checks pass.
    discovery_now = dt.datetime(2026, 12, 9, 7, tzinfo=dt.timezone.utc)
    lead_a = {"title": "Microsoft data center court hearing", "source": "WHYY",
              "link": "https://example.invalid/first", "published": (discovery_now - dt.timedelta(hours=1)).isoformat()}
    lead_b = {"title": "Microsoft data center court hearing continues", "source": "Reuters",
              "link": "https://example.invalid/second", "published": discovery_now.isoformat()}
    cached, stats = retain_discovery_rows({}, {"Microsoft": [lead_a]}, discovery_now)
    assert stats["retained"] == 1 and not cluster_company("Microsoft", cached["Microsoft"])
    retained, stats = retain_discovery_rows(cached, {}, discovery_now)
    assert retained == cached and stats["received"] == 0
    reindex = dict(lead_a, published=discovery_now.isoformat())
    retained, _ = retain_discovery_rows(cached, {"Microsoft": [reindex]}, discovery_now)
    assert retained["Microsoft"] == [lead_a]
    joined, _ = retain_discovery_rows(cached, {"Microsoft": [lead_b]}, discovery_now)
    candidates = cluster_company("Microsoft", joined["Microsoft"])
    assert len(candidates) == 1 and len(candidates[0]["article_rows"]) == 2
    expired = dict(lead_a, published=(discovery_now - dt.timedelta(days=8)).isoformat())
    retained, _ = retain_discovery_rows({"Microsoft": [expired]}, {"Microsoft": [reindex]}, discovery_now)
    assert not retained["Microsoft"]
    retained, stats = retain_discovery_rows(joined, {}, discovery_now, max_rows=1)
    assert stats["overflow"] == 1 and len(retained["Microsoft"]) == 1
    print("hyperscaler_discovery_cache_regression=passed")

    # Regression: Bing duplicates cannot consume every original read.
    direct="https://example.com/article"
    wrapped="http://www.bing.com/news/apiclick.aspx?url="+urllib.parse.quote(direct,safe="")
    assert direct_discovery_url(wrapped)==direct
    e={"article_rows":[dict(lead_a,link=wrapped),dict(lead_a,link=direct),dict(lead_b,link="https://other.example.com/story")]}
    assert len(original_candidate_rows(e))==2
    # Verify the actual reported settlement stage without network or replay.
    body=("DataOne Vineland Administrative Consent Order settled amount of $486,000 "
          "and pay an additional $1,485,000 to support environmental mitigation. "
          "In total, the state is securing $1,971,000. Stop operations on 16 of the 58 generators "
          "by January 1, 2027. $4,000 per day per operating generator. By April 16, all 58 generators "
          "must stop operations. $10,000 per day per generator. fuel cells.")
    assert settlement_facts(body)["total_usd"]==1971000
    assert settlement_facts(body.replace("1,485,000","1,450,000")) is None
    delivered={"event_key":SETTLEMENT_KEY,"companies":["Microsoft","Nebius"],"title":"Vineland data center to pay state nearly $2M over unpermitted gas turbines","titles":["Vineland data center to pay state nearly $2M over unpermitted gas turbines"],"published":"2026-12-21T20:08:59+00:00","sources":["The Philadelphia Inquirer"],"url":SETTLEMENT_MEDIA[0][2]}
    prior={"event_registry":{SETTLEMENT_KEY:delivered},"seen_events":[SETTLEMENT_KEY]}
    err=[]
    confirmed=verify_vineland_settlement(prior,err,reader=lambda row:{"source":row["source"],"url":row["link"],"title":row["title"],"published":"2026-12-21T20:20:09+00:00","body":"DataOne Vineland $486,000 generators April 16 Jan. 1 Nebius Microsoft"},official_body=body)
    assert confirmed and not err and "DataOne" in classify_event(confirmed)[1]
    assert "1,971,000" in extract_facts(confirmed,1333.80)[0]
    hh,ss=restore_history(prior,[confirmed])
    assert hh[SETTLEMENT_KEY]["official_settlement_verified"] and SETTLEMENT_KEY in ss
    assert not select_new(hh,ss,dt.datetime(2026,12,29,tzinfo=dt.timezone.utc))
    assert pending_settlement_correction(prior,hh)["correction_notice"]
    assert pending_settlement_correction(dict(prior,seen_events=[SETTLEMENT_KEY,SETTLEMENT_CORRECTION_KEY]),hh) is None
    assert pending_settlement_correction({"seen_events":[]},hh) is None
    corrected=render([pending_settlement_correction(prior,hh)],1333.8,"fixture",{})
    assert "중요 정정" in corrected and "1,971,000" in corrected and "2027-04-16" in corrected
    print("hyperscaler_original_priority_settlement_no_replay_regression=passed")
    print("hyperscaler_company_risk_regression=passed")


def main() -> int:
    _risk_regression()
    OUT.mkdir(exist_ok=True)
    for p in (PENDING, ALERT, STATUS):
        if p.exists():
            p.unlink()

    try:
        old = load_state()
    except RuntimeError:
        # Keep unreadable existing state byte-for-byte; do not issue a fresh baseline.
        PENDING.write_bytes(STATE.read_bytes())
        STATUS.write_text("기존 상태파일 해석 실패 · 기준선 유지 · 신규 발송 보류\n", encoding="utf-8")
        print("hyperscaler_company_risk state_error=True alert=False baseline_held=True")
        return 0
    fx, fx_source = fx_rate(old.get("last_fx_krw_per_usd"))
    raw: dict[str, list[dict]] = defaultdict(list)
    errors = []
    successful_queries = 0
    for company, queries in SEARCHES.items():
        primary = TRACKED[company][0]
        dynamic_queries = list(queries) + [
            f'"{primary}" data center permit delay interconnection local opposition force majeure'
        ]
        for q in dynamic_queries:
            try:
                raw[company].extend(google_news(q))
                successful_queries += 1
            except Exception as exc:
                errors.append(f"{company}: {q}: {type(exc).__name__}")

    now = dt.datetime.now(dt.timezone.utc)
    discovery_cache, discovery_stats = retain_discovery_rows(old.get("rss_discovery_rows"), raw, now)
    events = []
    for company, rows in discovery_cache.items():
        events.extend(cluster_company(company, rows))

    events = merge_cross_company(events)
    candidate_groups = len(events)
    paired_links = {row["link"] for event in events for row in event.get("article_rows", [])}
    unpaired_rows = sum(1 for rows in discovery_cache.values() for row in rows if row["link"] not in paired_links)
    seeds = authoritative_seed_events() + [vineland_filing()]
    settlement = verify_vineland_settlement(old, errors)
    if settlement:
        seeds.append(settlement)
    prior, prior_seen = restore_history(old, seeds)
    approved, verification_pending, original_attempts = verify_candidates(old, events, prior, prior_seen, now)
    history, seen = restore_history(old, seeds + approved)
    events = sorted(history.values(), key=lambda x: x["published"], reverse=True)
    signal = signal_assessment(events)
    baseline = not old.get("initialized")
    new_events = select_new(history, seen, now, baseline)
    correction = pending_settlement_correction(old,history)
    if correction:
        # Real correction to the already received #1541 report; no test send.
        new_events = [correction]+new_events[:7]
    # This is pending only. Shared workflow saves it after successful delivery.
    # Unrendered events remain queued in history; no format-only replay.
    all_seen = list(dict.fromkeys(old.get("seen_events", []) + sorted(seen) + [
        SETTLEMENT_CORRECTION_KEY if x.get("correction_notice") else x["event_key"] for x in new_events]))
    active_cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=30)
    active_issues_by_company = defaultdict(list)
    for event in events:
        try:
            published = dt.datetime.fromisoformat(event["published"])
        except Exception:
            continue
        if published < active_cutoff:
            continue
        for company in event.get("companies", []):
            active_issues_by_company[company].append(active_issue_payload(event, company))

    scan_status = ("source_error" if not successful_queries else "partial_source_error") if errors else ("new_change" if new_events else "verification_pending" if verification_pending else "discovery_pending" if unpaired_rows or discovery_stats["overflow"] else "no_meaningful_change")
    pending = {
        **old,
        "initialized": True,
        "format_version": FORMAT_VERSION,
        "seen_events": all_seen,
        "event_registry": history,
        "verification_pending_events": verification_pending,
        "rss_discovery_rows": discovery_cache,
        "rss_rows_received": discovery_stats["received"],
        "rss_rows_retained": discovery_stats["retained"],
        "rss_unpaired_rows": unpaired_rows,
        "rss_cache_overflow": discovery_stats["overflow"],
        "rss_candidate_groups": candidate_groups,
        "original_read_attempts": original_attempts,
        "last_check_status": scan_status,
        "successful_queries": successful_queries,
        "failed_queries": len(errors),
        "active_issues_by_company": dict(active_issues_by_company),
        "signal_assessment": signal,
        "last_fx_krw_per_usd": fx,
        "fx_source": fx_source,
        "last_event_count": len(events),
        "last_errors": errors[:20],
        "updated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    PENDING.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if new_events:
        ALERT.write_text(render(new_events, fx, fx_source, signal), encoding="utf-8")

    STATUS.write_text(
        "# 하이퍼스케일러 기업별 규제·환경·안전 감시\n\n"
        f"- 검증 사건: **{len(events)}건**\n"
        f"- 신규 사건: **{len(new_events)}건**\n"
        f"- 알림: **{'예' if new_events else '아니오'}**\n"
        f"- 산업 확산 판정: **{signal.get('label','개별 노이즈')}** · {signal.get('driver','기타')} · 독립 사건 {signal.get('driver_event_count',0)}건\n"
        f"- 조회 상태: **{scan_status}**\n"
        f"- 검색 성공: **{successful_queries}건** / 오류: **{len(errors)}건**\n"
        f"- 원문·사건 식별 검증 대기: **{len(verification_pending)}건** / 원문 조회 시도 **{original_attempts}건**\n"
        f"- RSS 수신 {discovery_stats['received']}행 / 보존 {discovery_stats['retained']}행 / 교차검증 이전 후보 {unpaired_rows}행 / 보존 한도 초과 {discovery_stats['overflow']}행\n",
        encoding="utf-8",
    )
    print(f"hyperscaler_company_risk events={len(events)} new={len(new_events)} baseline={baseline} errors={len(errors)} scan={scan_status} successful_queries={successful_queries} verification_pending={len(verification_pending)} original_attempts={original_attempts} rss_received={discovery_stats['received']} rss_retained={discovery_stats['retained']} rss_unpaired={unpaired_rows} rss_overflow={discovery_stats['overflow']}")
    return 0

if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["--self-test"]:
        _risk_regression()
    else:
        raise SystemExit(main())
