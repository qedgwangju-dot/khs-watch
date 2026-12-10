#!/usr/bin/env python3
"""Japan -> U.S. Treasury spillover monitor.

This lane watches the transmission channels that are easy to conflate:
1) Japanese residents' foreign long-term debt flows (MOF weekly, not equity+bond subtotal),
2) JGB auction demand from 2Y through 40Y,
3) foreign-official/FIMA repo usage in Fed H.4.1,
4) a conservative Treasury basis/repo-stress proxy using SOFR-IORB and 10Y/30Y yields.

It deliberately does NOT treat Japan's TIC holdings, hedge-fund gross Treasury exposure,
or MMF AUM as directly comparable pools of final-duration demand.
"""
from __future__ import annotations

import csv
import datetime as dt
import html
import io
import json
import pathlib
import re
import urllib.parse
import urllib.request
import math
import zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from khs_source_fetch import fetch_text, record_source_failure
from krw_fx import format_krw, latest_jpy_krw

KST = ZoneInfo("Asia/Seoul")
ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "out"
DATA.mkdir(exist_ok=True)
OUT.mkdir(exist_ok=True)

STATE_PATH = DATA / "japan_treasury_spillover_state.json"
PENDING_PATH = OUT / "japan_treasury_spillover_pending.json"
ALERT_PATH = OUT / "japan_treasury_spillover_alert.html"
DETAIL_PATH = OUT / "japan_treasury_spillover_detail.html"
TITLE_PATH = OUT / "japan_treasury_spillover_title.txt"
STATUS_PATH = OUT / "japan_treasury_spillover_status.md"
EVENTS_PATH = OUT / "japan_treasury_spillover_events.json"
DELIVERY_PATH = DATA / "japan_treasury_spillover_delivery.json"

UA = "Mozilla/5.0 khs-japan-treasury-spillover/1.0"
MOF_WEEK = "https://www.mof.go.jp/policy/international_policy/reference/itn_transactions_in_securities/week.csv"
MOF_JGB_YIELDS = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv"
MOF_JGB_NEWS = "https://www.mof.go.jp/english/public_relations/whats_new/2026jgbs.html"
FED_H41 = "https://www.federalreserve.gov/releases/h41/current/"
FED_FIMA = "https://www.federalreserve.gov/monetarypolicy/fima-repo-facility-faqs.htm"
FED_HF = "https://www.federalreserve.gov/econres/notes/feds-notes/decomposing-hedge-funds-u-s-treasury-exposures-20260622.html"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv"
TREASURY_XML = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
TREASURY_TABLE = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?data=yield&page=0"
BOJ_FX_LIST = "https://www.boj.or.jp/statistics/market/forex/fxdaily/fxlist/"
NYFED_SOFR = "https://markets.newyorkfed.org/api/rates/secured/sofr/last/30.json"
IORB_XML = "https://www.federalreserve.gov/releases/prates/data/FRB_PRATES_xml.zip"
IORB_CSV = "https://www.federalreserve.gov/datadownload/Output.aspx?rel=PRATES&series=c27939ee810cb2e929a920a6bd77d9f6&lastobs=&from=&to=&filetype=csv&label=include&layout=seriescolumn&type=package"
TENORS = (2, 10, 20, 30, 40)

LT_DEBT_WEEKLY_SELL_TRILLION_YEN = -0.50
LT_DEBT_TWO_WEEK_SELL_TRILLION_YEN = -1.00
JGB_BTC_WEAK = 3.0
JGB_BTC_DROP_PCT = -15.0
JGB_TAIL_BP = 2.5
JGB_TAIL_WIDEN_BP = 1.0
FIMA_HIGH_BN_USD = 1.0
REPO_SPREAD_BP = 10.0
REPO_SPREAD_JUMP_BP = 5.0
UST_LONG_YIELD_JUMP_BP = 8.0
JGB2_UP_BP = 5.0
YEN_STRENGTH_PCT = -1.0


def num(value) -> float | None:
    if value is None:
        return None
    text = str(value).strip().replace(",", "").replace("%", "").replace("−", "-").replace("△", "-")
    text = re.sub(r"\s+", "", text)
    if text in {"", ".", "-", "+"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {}
    value = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise RuntimeError("invalid spillover state; refusing to reset delivery baseline")
    return value


def source(name: str, url: str, now: dt.datetime, *, accept: str = "text/html,application/xhtml+xml,*/*") -> str:
    text, error = fetch_text(url, UA, timeout=20, attempts=2, accept=accept)
    if error or not text:
        record_source_failure(
            lane="japan_treasury_spillover",
            source_name=name,
            source_url=url,
            error=error or "empty response",
            checked_at=now,
        )
        raise RuntimeError(error or f"{name}: empty response")
    return text


def normalize_week(label: str) -> str:
    parts = [int(x) for x in re.findall(r"\d+", label)]
    if len(parts) >= 5 and parts[0] >= 2000:
        return f"{parts[0]:04d}-{parts[1]:02d}-{parts[2]:02d}~{parts[3]:02d}-{parts[4]:02d}"
    return re.sub(r"\s+", " ", label.strip())


@dataclass(frozen=True)
class MofFlow:
    latest_week: str
    previous_week: str
    latest_lt_debt_trillion_yen: float
    previous_lt_debt_trillion_yen: float
    two_week_lt_debt_trillion_yen: float
    latest_equity_plus_lt_trillion_yen: float


def parse_mof_week_csv(text: str) -> MofFlow:
    rows: list[tuple[str, float, float]] = []
    for row in csv.reader(io.StringIO(text.lstrip("\ufeff"))):
        if len(row) < 12 or not any(ch.isdigit() for ch in (row[0] or "")):
            continue
        lt = num(row[6])
        subtotal = num(row[7])
        if lt is None or subtotal is None:
            continue
        rows.append((normalize_week(row[0]), lt / 10000.0, subtotal / 10000.0))
    if len(rows) < 2:
        raise RuntimeError(f"MOF week.csv needs >=2 complete rows, got {len(rows)}")
    prev, cur = rows[-2], rows[-1]
    return MofFlow(
        latest_week=cur[0],
        previous_week=prev[0],
        latest_lt_debt_trillion_yen=cur[1],
        previous_lt_debt_trillion_yen=prev[1],
        two_week_lt_debt_trillion_yen=cur[1] + prev[1],
        latest_equity_plus_lt_trillion_yen=cur[2],
    )


def norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def parse_jgb_yields(text: str) -> tuple[dict, dict]:
    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    header_i = next((i for i, row in enumerate(rows[:12]) if any(norm(c) == "date" for c in row)), None)
    if header_i is None:
        raise RuntimeError("MOF JGB yield header not found")
    header = [c.strip() for c in rows[header_i]]
    nh = [norm(c) for c in header]

    def col(*candidates: str) -> int:
        wanted = {norm(x) for x in candidates}
        for index, key in enumerate(nh):
            if key in wanted:
                return index
        raise RuntimeError(f"JGB column missing {candidates}; header={header}")

    idx = {
        "date": col("Date"),
        "jgb2": col("2", "2Y", "2 year", "2-year"),
        "jgb10": col("10", "10Y", "10 year", "10-year"),
        "jgb20": col("20", "20Y", "20 year", "20-year"),
        "jgb30": col("30", "30Y", "30 year", "30-year"),
        "jgb40": col("40", "40Y", "40 year", "40-year"),
    }
    good: list[dict] = []
    for row in rows[header_i + 1 :]:
        if not row or len(row) <= max(idx.values()):
            continue
        item = {"date": row[idx["date"]].strip()}
        ok = bool(item["date"])
        for key in ("jgb2", "jgb10", "jgb20", "jgb30", "jgb40"):
            item[key] = num(row[idx[key]])
            ok = ok and item[key] is not None
        if ok:
            good.append(item)
    if len(good) < 2:
        raise RuntimeError("MOF JGB yield CSV has fewer than two complete rows")
    return good[-2], good[-1]


@dataclass(frozen=True)
class Auction:
    tenor: int
    date: str
    url: str
    bids_bn_yen: float
    accepted_bn_yen: float
    low_yield: float
    avg_yield: float | None

    @property
    def btc(self) -> float:
        return self.bids_bn_yen / self.accepted_bn_yen

    @property
    def tail_bp(self) -> float | None:
        return None if self.avg_yield is None else (self.low_yield - self.avg_yield) * 100.0


def absolute(base: str, href: str) -> str:
    return urllib.parse.urljoin(base, href)


def parse_auction(text: str, url: str, tenor: int) -> Auction:
    soup = BeautifulSoup(text, "html.parser")
    for tr in soup.find_all("tr"):
        cells = [" ".join(td.stripped_strings) for td in tr.find_all(["td", "th"])]
        if not cells or len(cells) < 13:
            continue
        if not re.fullmatch(rf"{tenor}-Year", cells[0].strip(), re.I):
            continue
        bids = num(cells[6])
        accepted = num(cells[7])
        low_y = num(cells[9])
        avg_y = num(cells[12])
        # 40Y Dutch-style results do not publish a weighted-average yield/tail.
        if None not in (bids, accepted, low_y) and (avg_y is not None or tenor == 40):
            return Auction(tenor, cells[2].strip(), url, float(bids), float(accepted), float(low_y), None if avg_y is None else float(avg_y))
    raise RuntimeError(f"auction row not found: {tenor}Y {url}")


def latest_two_auctions(news_text: str, tenor: int, now: dt.datetime) -> tuple[Auction, Auction] | None:
    soup = BeautifulSoup(news_text, "html.parser")
    pattern = re.compile(rf"Auction Result of {tenor}-Year JGBs", re.I)
    links: list[str] = []
    for anchor in soup.find_all("a", href=True):
        label = " ".join(anchor.stripped_strings)
        if pattern.search(label) and "Market Special Participants" not in label:
            url = absolute(MOF_JGB_NEWS, anchor["href"])
            if url not in links:
                links.append(url)
    if len(links) < 2:
        return None
    new_url, old_url = links[0], links[1]
    new_text = source(f"MOF {tenor}Y auction new", new_url, now)
    old_text = source(f"MOF {tenor}Y auction old", old_url, now)
    return parse_auction(old_text, old_url, tenor), parse_auction(new_text, new_url, tenor)


@dataclass(frozen=True)
class FimaProxy:
    release_date: str
    level_bn_usd: float
    weekly_change_bn_usd: float | None


def parse_h41_foreign_official_repo(text: str) -> FimaProxy:
    soup = BeautifulSoup(text, "html.parser")
    plain = " ".join(soup.stripped_strings)
    release_match = re.search(r"Release Date:\s*([A-Z][a-z]+\s+\d{1,2},\s+20\d{2})", plain)
    release_date = release_match.group(1) if release_match else "unknown"
    in_repo = False
    for tr in soup.find_all("tr"):
        cells = [" ".join(td.stripped_strings) for td in tr.find_all(["td", "th"])]
        if not cells:
            continue
        first = cells[0].strip().lower()
        if "reverse repurchase" in first:
            in_repo = False
        elif first.startswith("repurchase agreements"):
            in_repo = True
            continue
        if in_repo and first == "foreign official":
            values = [num(cell) for cell in cells[1:]]
            values = [x for x in values if x is not None]
            if not values:
                break
            level = values[0] / 1000.0
            change = values[1] / 1000.0 if len(values) > 1 else None
            return FimaProxy(release_date, level, change)
    match = re.search(
        r"Repurchase agreements(?:\s+\d+)?\s+[^A-Za-z]{0,80}Foreign official\s+([+\-]?\s*[\d,]+)\s+([+\-]?\s*[\d,]+)",
        plain,
        re.I,
    )
    if match:
        level = num(match.group(1))
        change = num(match.group(2))
        if level is not None:
            return FimaProxy(release_date, level / 1000.0, None if change is None else change / 1000.0)
    raise RuntimeError("Fed H.4.1 foreign official repo row not found")


def fred_map(series: str, now: dt.datetime) -> dict[str, float]:
    today = now.astimezone(dt.timezone.utc).date()
    start = today - dt.timedelta(days=45)
    url = FRED + "?" + urllib.parse.urlencode({"id": series, "cosd": start.isoformat(), "coed": today.isoformat()})
    text = source(f"FRED {series}", url, now, accept="text/csv,text/plain,*/*")
    out: dict[str, float] = {}
    for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        date = (row.get("DATE") or row.get("observation_date") or "").strip()
        value = num(row.get(series))
        if date and value is not None:
            out[date] = value
    if not out:
        raise RuntimeError(f"FRED {series}: no observations")
    return out


def latest_two(values: dict[str, float]) -> tuple[tuple[str, float], tuple[str, float]]:
    keys = sorted(values)
    if len(keys) < 2:
        raise RuntimeError("series needs two observations")
    return (keys[-2], values[keys[-2]]), (keys[-1], values[keys[-1]])


def _iso_date(value):
    try:
        return dt.date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        for fmt in ("%m/%d/%Y", "%Y/%m/%d"):
            try:
                return dt.datetime.strptime(str(value).strip(), fmt).date().isoformat()
            except ValueError:
                pass
    return None


def _finite(value):
    v = num(value)
    return v if v is not None and math.isfinite(v) else None


def parse_fred_series(text, series):
    out = {}
    for row in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        day = _iso_date(row.get("DATE") or row.get("observation_date"))
        value = _finite(row.get(series))
        if day and value is not None:
            out[day] = value
    # FRED plain-text alternative (same source, not independent evidence).
    if not out:
        for line in text.splitlines():
            m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\s+([-+]?\d+(?:\.\d+)?)\s*", line.strip())
            if m:
                out[m.group(1)] = float(m.group(2))
    return out


def _validated(name, url, now, parser, max_weekdays=1):
    parsed = None
    def validate(body):
        nonlocal parsed
        try:
            candidate = parser(body)
            if len(candidate) < 2:
                return "fewer than two complete observations"
            days = sorted(candidate)
            if not is_recent_market_date(days[-1], now, max_weekdays=max_weekdays):
                return f"stale observation {days[-1]}"
            parsed = candidate
            return None
        except Exception as exc:
            return f"invalid response: {type(exc).__name__}: {exc}"
    body, err = fetch_text(url, UA, timeout=15, attempts=1,
                           accept="text/csv,text/plain,application/json,application/xml,text/html,*/*",
                           response_validator=validate)
    if body and not err:
        # Parse the accepted body again; the shared racing validator can run in two threads.
        candidate = parser(body)
        if len(candidate) >= 2 and is_recent_market_date(sorted(candidate)[-1], now, max_weekdays=max_weekdays):
            return candidate
        err = "accepted body failed final freshness validation"
    record_source_failure(lane="japan_treasury_spillover", source_name=name, source_url=url,
                          error=err or "empty response", checked_at=now)
    raise RuntimeError(err or "empty response")


def fresh_fred(series, now, max_weekdays=1):
    today = now.astimezone(dt.timezone.utc).date()
    params = urllib.parse.urlencode({"id": series, "cosd": (today-dt.timedelta(days=45)).isoformat(),
                                    "coed": today.isoformat()})
    routes = [FRED+"?"+params, "https://fred.stlouisfed.org/data/"+series+".txt"]
    errors = []
    for url in routes:
        try:
            return _validated("FRED "+series, url, now, lambda t: parse_fred_series(t, series), max_weekdays)
        except Exception as exc:
            errors.append(str(exc))
    raise RuntimeError(series+": "+" | ".join(errors))


def parse_treasury_rates(text):
    out = {}
    if text.lstrip().startswith(("<?xml", "<feed")):
        root = ET.fromstring(text)
        for prop in root.iter():
            if prop.tag.split("}")[-1] != "properties":
                continue
            row = {x.tag.split("}")[-1]: x.text for x in prop}
            day = _iso_date(row.get("NEW_DATE"))
            vals = tuple(_finite(row.get(k)) for k in ("BC_2YEAR", "BC_10YEAR", "BC_30YEAR"))
            if day and all(v is not None for v in vals):
                out[day] = vals
    else:
        for table in BeautifulSoup(text, "html.parser").find_all("table"):
            header = None
            for tr in table.find_all("tr"):
                cells = [" ".join(c.stripped_strings) for c in tr.find_all(["th", "td"])]
                keys = [norm(c) for c in cells]
                if all(k in keys for k in ("date", "2yr", "10yr", "30yr")):
                    header = [keys.index(k) for k in ("date", "2yr", "10yr", "30yr")]
                    continue
                if header is None or len(cells) <= max(header):
                    continue
                day = _iso_date(cells[header[0]])
                vals = tuple(_finite(cells[i]) for i in header[1:])
                if day and all(v is not None for v in vals):
                    out[day] = vals
    return out


def treasury_rates(now):
    # Treasury's official curve supplies all maturities on the same observation dates.
    url = TREASURY_XML+"?"+urllib.parse.urlencode(
        {"data":"daily_treasury_yield_curve","field_tdr_date_value":now.year})
    routes = [(url, "미 재무부 공식 XML"), (TREASURY_TABLE, "미 재무부 공식 표")]
    for url, label in routes:
        try:
            return _validated(label, url, now, parse_treasury_rates), label, url
        except Exception:
            continue
    with ThreadPoolExecutor(max_workers=3) as ex:
        values = list(ex.map(lambda s: fresh_fred(s, now), ("DGS2","DGS10","DGS30")))
    common = sorted(set(values[0]) & set(values[1]) & set(values[2]))
    if len(common) < 2 or not is_recent_market_date(common[-1], now):
        raise RuntimeError("Treasury and FRED: no two recent common dates")
    return {d:tuple(v[d] for v in values) for d in common}, "연준 FRED 일별", "https://fred.stlouisfed.org/series/DGS10"


def parse_sofr_json(text):
    return {r["effectiveDate"]: float(r["percentRate"]) for r in json.loads(text)["refRates"]
            if _iso_date(r.get("effectiveDate")) and _finite(r.get("percentRate")) is not None}


def parse_iorb_sdmx(text):
    root = ET.fromstring(text)
    values = {}
    for series in root.iter():
        if series.tag.split("}")[-1].lower() != "series":
            continue
        if not any(v == "RESBM_N.D" or v.endswith("/RESBM_N.D") for v in series.attrib.values()):
            continue
        for obs in series.iter():
            if obs.tag.split("}")[-1].lower() != "obs":
                continue
            a = {k.split("}")[-1].upper():v for k,v in obs.attrib.items()}
            day = _iso_date(a.get("TIME_PERIOD") or a.get("TIME"))
            value = _finite(a.get("OBS_VALUE") or a.get("VALUE"))
            if day and value is not None and 0 <= value <= 30:
                values[day] = value
    return values


def parse_iorb_csv(text):
    header = None
    values = {}
    for row in csv.reader(io.StringIO(text.lstrip("\ufeff"))):
        if "RESBM_N.D" in row and any(v.lower() in ("time period","date") for v in row):
            header = (next(i for i,v in enumerate(row) if v.lower() in ("time period","date")),row.index("RESBM_N.D"))
            continue
        if header is None or len(row)<=max(header):
            continue
        day,value = _iso_date(row[header[0]]),_finite(row[header[1]])
        if day and value is not None and 0 <= value <= 30:
            values[day] = value
    return values


def official_iorb(now):
    try:
        req=urllib.request.Request(IORB_XML,headers={"User-Agent":UA,"Accept":"application/zip,*/*"})
        with urllib.request.urlopen(req,timeout=15) as r:
            raw=r.read(5_000_001)
        if len(raw)>5_000_000 or not raw.startswith(b"PK"):
            raise RuntimeError("invalid official PRATES zip")
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            values={}
            for member in archive.infolist():
                if member.filename.lower().endswith(".xml") and member.file_size<30_000_000:
                    values.update(parse_iorb_sdmx(archive.read(member)))
        today=now.astimezone(dt.timezone.utc).date().isoformat()
        values={d:v for d,v in values.items() if d<=today}
        if len(values)<2 or not is_recent_market_date(max(values),now,2):
            raise RuntimeError("PRATES lacks recent RESBM_N.D observations")
        return values,"연준 PRATES 공식 XML"
    except Exception as exc:
        record_source_failure(lane="japan_treasury_spillover",source_name="Fed PRATES XML",
                              source_url=IORB_XML,error=str(exc),checked_at=now)
    try:
        return _validated("Fed PRATES CSV",IORB_CSV,now,parse_iorb_csv,2),"연준 PRATES 공식 CSV"
    except Exception:
        return fresh_fred("IORB",now,2),"연준 FRED IORB"


def repo_rates(now):
    try:
        so = _validated("NY Fed SOFR", NYFED_SOFR, now, parse_sofr_json, 2)
    except Exception:
        so = fresh_fred("SOFR", now, 2)
    io_,iorb_source = official_iorb(now)
    common = sorted(set(so) & set(io_))
    if len(common) < 2 or not is_recent_market_date(common[-1], now, max_weekdays=2):
        raise RuntimeError("SOFR/IORB common observation delayed")
    p,c = common[-2:]
    prev,cur = (so[p]-io_[p])*100, (so[c]-io_[c])*100
    return {"sofr_iorb_date":c,"sofr_iorb_bp":cur,"sofr_iorb_change_bp":cur-prev,
            "sofr_rate":so[c],"iorb_rate":io_[c],"iorb_source":iorb_source}


def parse_boj_fx_text(text, day):
    # BOJ Tokyo 17:00 bid/offer; not an intraday quote.
    dates = (day.strftime("%B")+" "+str(day.day)+", "+str(day.year),
             day.strftime("%Y/%m/%d"), f"{day.year}年{day.month}月{day.day}日")
    compact = re.sub(r"\s+", "", text)
    if not any(re.sub(r"\s+", "", d) in compact for d in dates):
        raise ValueError("BOJ PDF date mismatch")
    for line in text.splitlines():
        if "17:00" not in line and "17時" not in line:
            continue
        m = re.search(r"(\d{2,3}\.\d{2})\s*[-–—−~～]\s*(\d{2})(?![\d.])", line)
        if not m:
            continue
        bid = float(m[1])
        ask = math.floor(bid) + int(m[2])/100
        if ask < bid:
            ask += 1
        if 50 <= bid <= 300 and 0 <= ask-bid <= 0.25:
            return (bid+ask)/2
    raise ValueError("BOJ 17:00 USD/JPY bid/ask row missing")


def boj_fx_reference(now):
    from pypdf import PdfReader
    vals = {}
    errors = []
    for offset in range(8):
        day = now.astimezone(KST).date()-dt.timedelta(days=offset)
        if day.weekday() >= 5 or (offset == 0 and now.astimezone(KST).hour < 18):
            continue
        url = BOJ_FX_LIST+"fx"+day.strftime("%y%m%d")+".pdf"
        try:
            req = urllib.request.Request(url, headers={"User-Agent":UA,"Accept":"application/pdf"})
            with urllib.request.urlopen(req, timeout=8) as r:
                content = r.read(2_000_001)
            if not content.startswith(b"%PDF") or len(content)>2_000_000:
                raise ValueError("invalid BOJ PDF")
            page = PdfReader(io.BytesIO(content)).pages[0]
            try:
                value = parse_boj_fx_text(page.extract_text(extraction_mode="layout"), day)
            except Exception:
                value = parse_boj_fx_text(page.extract_text() or "", day)
            vals[day.isoformat()] = value
            if len(vals) >= 3:
                break
        except Exception as exc:
            errors.append(f"{day}: {type(exc).__name__}: {exc}")
    if len(vals)<2 or not is_recent_market_date(max(vals),now):
        raise RuntimeError("BOJ 17:00 reference unavailable: "+" | ".join(errors))
    (p,pv),(c,cv) = latest_two(vals)
    return {"usdjpy_date":c,"usdjpy":cv,"usdjpy_change_pct":pct(cv,pv),
            "fx_history":vals,"fx_source":"BOJ 17:00 공식 기준값", "fx_url":BOJ_FX_LIST+"fx"+c[2:].replace("-","")+".pdf"}


def fx_reference(now):
    try:
        return boj_fx_reference(now)
    except Exception as exc:
        record_source_failure(lane="japan_treasury_spillover",source_name="BOJ daily FX",
                              source_url=BOJ_FX_LIST,error=str(exc),checked_at=now)
    values=fresh_fred("DEXJPUS",now)
    (p,pv),(c,cv)=latest_two(values)
    return {"usdjpy_date":c,"usdjpy":cv,"usdjpy_change_pct":pct(cv,pv),
            "fx_history":{d:values[d] for d in sorted(values)[-4:]},
            "fx_source":"FRED 뉴욕 정오 일별 기준값","fx_url":"https://fred.stlouisfed.org/series/DEXJPUS"}


def market_snapshot(now: dt.datetime, errors=None) -> dict:
    errors = [] if errors is None else errors
    result = {}
    def curve():
        rows,label,url = treasury_rates(now)
        (p,prev),(c,cur) = latest_two(rows)
        out = {"rate_source":label,"rate_url":url,"rate_previous_date":p}
        for key,old,new in zip(("dgs2","dgs10","dgs30"),prev,cur):
            out.update({key:new,key+"_date":c,key+"_change_bp":bp(new,old)})
        return out
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [(label,pool.submit(fn)) for label,fn in
                   (("미국채",curve),("레포",lambda:repo_rates(now)),("환율 기준값",lambda:fx_reference(now)))]
        for label,future in futures:
            try:
                result.update(future.result())
            except Exception as exc:
                errors.append(f"{label} 조회 실패: {type(exc).__name__}: {exc}")
    history=result.get("fx_history") or {}
    rd=result.get("dgs10_date")
    prior=result.get("rate_previous_date")
    if rd in history and prior in history and prior<rd:
        result["aligned_fx_date"]=rd
        result["aligned_fx_change_pct"]=pct(history[rd],history[prior])
    dates = [result.get(k) for k in ("dgs10_date","sofr_iorb_date","usdjpy_date") if result.get(k)]
    result["market_date"] = max(dates) if dates else None
    return result


def pct(new: float, old: float) -> float:
    return (new / old - 1.0) * 100.0


def bp(new: float, old: float) -> float:
    return (new - old) * 100.0


def fmt_trillion_yen(value: float, quote) -> str:
    won = value * 1_000_000_000_000.0 * quote.krw_per_yen
    return f"{value:+,.2f}조엔 (약 {format_krw(won)})"


def fmt_usd_bn(value: float, quote) -> str:
    won = value * 1_000_000_000.0 * quote.usdkrw
    return f"{value:,.2f}십억달러 (약 {format_krw(won)})"


def classify_events(*, first: bool, state: dict, flow: MofFlow | None, yields: tuple[dict, dict] | None,
                    auctions: dict[str, dict], fima: FimaProxy | None, market: dict | None,
                    now: dt.datetime | None = None) -> list[dict]:
    events: list[dict] = []
    old_sources = state.get("source_dates") or {}
    old_snap = state.get("snapshot") or {}

    flow_new = bool(flow and flow.latest_week != old_sources.get("mof_week"))
    market_fresh = bool(market and market.get("dgs10_date") == market.get("dgs30_date")
                         and market.get("dgs10_change_bp") is not None and market.get("dgs30_change_bp") is not None
                         and (now is None or (
        is_recent_market_date(market.get("dgs10_date"), now)
        and is_recent_market_date(market.get("dgs30_date"), now)
    )))
    fx_fresh = bool(market and market.get("usdjpy_change_pct") is not None and (now is None or is_recent_market_date(market.get("usdjpy_date"), now)))
    repo_fresh = bool(market and market.get("sofr_iorb_bp") is not None and market.get("sofr_iorb_change_bp") is not None
                      and (now is None or is_recent_market_date(market.get("sofr_iorb_date"), now, 2)))
    if not first and flow_new and flow:
        if (flow.latest_lt_debt_trillion_yen <= LT_DEBT_WEEKLY_SELL_TRILLION_YEN or
                flow.two_week_lt_debt_trillion_yen <= LT_DEBT_TWO_WEEK_SELL_TRILLION_YEN):
            events.append({"kind": "lt_debt_sale", "severity": "WATCH"})

    if not first:
        for tenor, row in auctions.items():
            old_date = ((state.get("auctions") or {}).get(tenor) or {}).get("date")
            if row.get("date") == old_date or (_iso_date(old_date) and _iso_date(row.get("date")) and _iso_date(row.get("date")) < _iso_date(old_date)):
                continue
            weak = (
                row["btc"] < JGB_BTC_WEAK
                or row["btc_drop_pct"] <= JGB_BTC_DROP_PCT
                or (row.get("tail_bp") is not None and row.get("tail_widen_bp") is not None
                    and row["tail_bp"] >= JGB_TAIL_BP and row["tail_widen_bp"] >= JGB_TAIL_WIDEN_BP)
            )
            if weak:
                sev = "HIGH" if int(tenor) in (2, 10) else "WATCH"
                events.append({"kind": "jgb_auction", "severity": sev, "tenor": int(tenor)})

    if not first and fima and fima.release_date != old_sources.get("h41"):
        old_level = float(old_snap.get("fima_bn_usd") or 0.0)
        if fima.level_bn_usd > 0 and (old_level <= 0 or fima.level_bn_usd > old_level):
            sev = "HIGH" if fima.level_bn_usd >= FIMA_HIGH_BN_USD else "WATCH"
            events.append({"kind": "fima", "severity": sev})

    prior_market=old_snap.get("market") or {}
    if not first and market_fresh and repo_fresh and market and market.get("sofr_iorb_date")==market.get("dgs10_date") and (
            (market.get("dgs10_date"),market.get("sofr_iorb_date")) !=
            (prior_market.get("dgs10_date"),prior_market.get("sofr_iorb_date"))):
        repo_stress = (
            market["sofr_iorb_bp"] >= REPO_SPREAD_BP
            or market["sofr_iorb_change_bp"] >= REPO_SPREAD_JUMP_BP
        )
        long_yield_jump = max(market["dgs10_change_bp"], market["dgs30_change_bp"]) >= UST_LONG_YIELD_JUMP_BP
        if repo_stress and long_yield_jump:
            events.append({"kind": "basis_proxy", "severity": "HIGH"})

    # Recover a composite missed during an earlier partial fetch, without replaying the weekly alert.
    old_market = old_snap.get("market") or {}
    old_rate_fresh = bool(old_market.get("dgs10_date") and old_market.get("dgs30_date") and
                          (now is None or (is_recent_market_date(old_market["dgs10_date"], now) and
                                           is_recent_market_date(old_market["dgs30_date"], now))))
    old_fx_fresh = bool(old_market.get("usdjpy_date") and (now is None or is_recent_market_date(old_market["usdjpy_date"], now)))
    recovered = (not old_rate_fresh or not old_fx_fresh) and market_fresh and fx_fresh
    aligned_move=None
    if market:
        if market.get("aligned_fx_date")==market.get("dgs10_date"):
            aligned_move=market.get("aligned_fx_change_pct")
        elif market.get("usdjpy_date")==market.get("dgs10_date"):
            aligned_move=market.get("usdjpy_change_pct")
    new_aligned=bool(market_fresh and aligned_move is not None and (
        (market.get("dgs10_date"),market.get("aligned_fx_date") or market.get("usdjpy_date")) !=
        (prior_market.get("dgs10_date"),prior_market.get("aligned_fx_date") or prior_market.get("usdjpy_date"))))
    if not first and (flow_new or recovered or new_aligned) and flow and yields and market and market_fresh and fx_fresh and aligned_move is not None:
        prev_y, cur_y = yields
        jgb2_up = bp(cur_y["jgb2"], prev_y["jgb2"])
        if now is not None and cur_y.get("date") and _iso_date(cur_y["date"]) != market.get("dgs10_date"):
            jgb2_up = float("-inf")
        selling = (
            flow.latest_lt_debt_trillion_yen <= LT_DEBT_WEEKLY_SELL_TRILLION_YEN
            or flow.two_week_lt_debt_trillion_yen <= LT_DEBT_TWO_WEEK_SELL_TRILLION_YEN
        )
        yen_strong = aligned_move <= YEN_STRENGTH_PCT
        ust_up = max(market["dgs10_change_bp"], market["dgs30_change_bp"]) >= UST_LONG_YIELD_JUMP_BP
        if selling and jgb2_up >= JGB2_UP_BP and yen_strong:
            events.append({"kind": "repatriation_combo", "severity": "CRITICAL"})
        elif selling and ust_up:
            events.append({"kind": "ust_spillover", "severity": "HIGH"})

    kinds = {event["kind"] for event in events}
    if "fima" in kinds and ({"lt_debt_sale", "repatriation_combo", "basis_proxy"} & kinds):
        # H.4.1 is a global proxy, not proof of Japanese official financing.
        # Its increase may mitigate securities sales; never escalate it alone to CRITICAL.
        events.append({"kind": "official_private_overlap", "severity": "WATCH"})
    return events


def event_text(event: dict) -> str:
    kind = event["kind"]
    if kind == "lt_debt_sale":
        return "일본 거주자의 해외 중장기채 순매도가 임계치를 넘음"
    if kind == "jgb_auction":
        return f"JGB {event['tenor']}년 입찰 수요 약화"
    if kind == "fima":
        return "Fed H.4.1 외국공식 레포 사용 증가 — FIMA 사용 가능성 프록시"
    if kind == "basis_proxy":
        return "SOFR-IORB와 미국 10·30년 금리가 함께 긴장 — 베이시스/레포 스트레스 프록시"
    if kind == "repatriation_combo":
        return "해외 중장기채 매도 + JGB2 상승 + 엔화 강세가 동시 발생 — 본국회귀 위험"
    if kind == "ust_spillover":
        return "일본 해외채 매도와 미국 장기금리 상승이 동시 발생"
    if kind == "official_private_overlap":
        return "외국 공식 레포와 일본 민간 해외채 매도가 같은 기간 변동 — 일본 관련성 미확인"
    return kind



def is_recent_market_date(value: str | None, now: dt.datetime, max_weekdays: int = 1) -> bool:
    """Reject old daily-market observations, even if a different input is newer."""
    try:
        day = dt.date.fromisoformat(str(value or ""))
    except ValueError:
        return False
    today = now.astimezone(KST).date()
    if day > today:
        return False
    weekdays = sum((day + dt.timedelta(days=offset)).weekday() < 5 for offset in range(1, (today - day).days + 1))
    return weekdays <= max_weekdays


def fchr_tail(value: float | None) -> str:
    return "미공개(40년물 방식)" if value is None else f"{value:.1f}bp"


def fetch_current_usdjpy(now: dt.datetime) -> dict | None:
    """Optional current quote on alert events. Stale or failed quotes cannot set direction."""
    try:
        from yen_carry_alert import SYMBOLS
        from yen_carry_market_data_v2 import fetch_quote
        q = fetch_quote(SYMBOLS["usd_jpy"])
        quote_time = dt.datetime.fromtimestamp(q.timestamp_epoch, tz=dt.timezone.utc)
        # The original run-start clock predates the network request; use the clock at receipt.
        age_seconds = (dt.datetime.now(dt.timezone.utc) - quote_time).total_seconds()
        if not (0 <= age_seconds <= 2700):
            return None
        return {"value": q.price, "change_pct": q.change_pct,
                "observed_kst": quote_time.astimezone(KST).strftime("%Y-%m-%d %H:%M")}
    except Exception as exc:
        record_source_failure(lane="japan_treasury_spillover", source_name="USDJPY live quote",
                              source_url="https://finance.yahoo.com/quote/JPY=X/",error=str(exc),checked_at=now)
        return None


def build_brief_alert(events: list[dict], flow: MofFlow | None, yields: tuple[dict, dict] | None,
                      auctions: dict[str, dict], fima: FimaProxy | None, market: dict | None,
                      quote, now: dt.datetime, live_fx: dict | None = None) -> tuple[str, str]:
    """Short, direction-first Telegram alert. Full evidence remains in DETAIL_PATH."""
    severity = max((x["severity"] for x in events), key=lambda x: {"WATCH":1,"HIGH":2,"CRITICAL":3}[x])
    icon = {"WATCH":"🟡","HIGH":"🟠","CRITICAL":"🔴"}[severity]
    auction_events = [x for x in events if x["kind"]=="jgb_auction"]
    tenors = "·".join(str(x["tenor"]) for x in auction_events)
    title = f"{icon} 일본→미국채 | "+(f"일본 {tenors}년물 입찰 경계" if tenors else "일본발 자금흐름 변화")
    m = market or {}
    rd = m.get("dgs10_date")
    rate_current = bool(rd and rd==m.get("dgs30_date") and is_recent_market_date(rd,now)
                        and all(m.get(k) is not None for k in ("dgs10","dgs30","dgs10_change_bp","dgs30_change_bp")))
    repo_current = bool(m.get("sofr_iorb_bp") is not None and m.get("sofr_iorb_change_bp") is not None
                        and is_recent_market_date(m.get("sofr_iorb_date"),now,2))
    repo_stress = repo_current and (m["sofr_iorb_bp"]>=REPO_SPREAD_BP or m["sofr_iorb_change_bp"]>=REPO_SPREAD_JUMP_BP)
    two_sell = bool(flow and flow.two_week_lt_debt_trillion_yen<=LT_DEBT_TWO_WEEK_SELL_TRILLION_YEN)
    if rate_current and m["dgs10_change_bp"]>=6 and m["dgs30_change_bp"]>=6:
        direction = "🟠 전이 위험 상승(원인 미확정)" if repo_stress and two_sell and m.get("sofr_iorb_date")==rd else "🟡 장기금리 상승 · 일본 영향 미확정"
        equity = "할인율 부담 확대 가능"
    elif rate_current and max(m["dgs10_change_bp"],m["dgs30_change_bp"])<=0:
        direction = "🟢 장기금리 안정·하락 · 전이 증거 약함"
        equity = "직전 공식 금리 기준 할인율 부담 완화 방향(현재 주가·장중 미확인)"
    elif rate_current:
        direction = "↔ 장기금리 혼조 · 일본 영향 미확정"
        equity = "추가 방향 확인"
    else:
        direction = f"⚪ 미국채 전이 현재 판정 보류({rd or '조회 실패'})"
        equity = "판정 보류"
    lines = ["<b>한눈에 보는 방향</b>",f"• 미국채: {direction}"]
    if flow:
        week,prev,two = flow.latest_lt_debt_trillion_yen,flow.previous_lt_debt_trillion_yen,flow.two_week_lt_debt_trillion_yen
        if week<0 and two>0:
            call = "1주 매도지만 2주 순매수"
        elif two_sell:
            call = "2주 누적 매도 경계"
        elif two<0:
            call = "2주 순매도 · 지속성 추가 확인"
        elif two>0:
            call = "2주 순매수"
        else:
            call = "2주 보합"
        trend = "매도 확대" if week<prev and week<0 else "매도 축소/매수 개선" if week>prev else "변화 없음"
        lines.append(f"• 일본 해외채: {call} / {trend}")
    else:
        lines.append("• 일본 해외채: 조회 실패")
    if live_fx:
        move = live_fx["change_pct"]
        fx_dir = "엔화 약세" if move>0.1 else "엔화 강세" if move<-.1 else "보합"
        lines.append(f"• 엔화: {fx_dir} {live_fx['value']:.2f} ({move:+.2f}%, {live_fx['observed_kst']} KST)")
    elif m.get("usdjpy") is not None and is_recent_market_date(m.get("usdjpy_date"),now):
        move=m.get("usdjpy_change_pct")
        fx_dir="엔화 약세" if move is not None and move>0.1 else "엔화 강세" if move is not None and move<-.1 else "보합"
        lines.append(f"• 엔화: {fx_dir} {m['usdjpy']:.2f} ({move:+.2f}%, {m['usdjpy_date']} {m.get('fx_source','일별')}) · 실시간 청산·재구축 판정 보류")
    else:
        lines.append(f"• 엔화: 실시간 미확보(참고 FRED {m.get('usdjpy_date') or '확인 불가'}) · 현재 청산·재구축 판정 보류")
    lines += [f"• 증시: {equity}", "", "<b>핵심 수치 | 이전 → 현재</b>"]
    if flow:
        scale=max(abs(week),abs(prev),0.000001)
        def bar(v):
            return ("←" if v<0 else "→" if v>0 else "·")+("■"*max(1,round(abs(v)/scale*8)) if v else "·")
        def amt(v):
            return f"{v:+.4f}조엔 (약 {format_krw(v*1e12*quote.krw_per_yen)})" if quote else f"{v:+.4f}조엔(원화 환산 미확인)"
        lines += [f"해외 중장기채 ({html.escape(flow.latest_week)}까지)",
                  f"직전 {bar(prev)} {amt(prev)}",
                  f"이번 {bar(week)} {amt(week)}",
                  f"2주 합계 {amt(two)} · 변화 {amt(week-prev)}"]
    if rate_current:
        for n in (2,10,30):
            k=f"dgs{n}"
            if m.get(k) is not None and m.get(k+"_change_bp") is not None:
                change=m[k+"_change_bp"]
                arrow="↑" if change>0.0001 else "↓" if change<-.0001 else "→"
                lines.append(f"미 {n}년 {m[k]-change/100:.2f}% → <b>{m[k]:.2f}%</b> {arrow} {change:+.1f}bp")
        lines.append(f"  └ {rd} {m.get('rate_source','공식 일별')} · 장중 아님")
    else:
        lines.append(f"미 10·30년: 최신 공식 일별 미확보 ({rd or '조회 실패'})")
    if yields:
        p,c=yields
        if c.get("date") and is_recent_market_date(_iso_date(c["date"]),now):
            lines.append("일본 국채 2·10·30년 ("+html.escape(c["date"])+"): "+ " / ".join(
                f"{c[k]:.3f}%({bp(c[k],p[k]):+.1f}bp)" for k in ("jgb2","jgb10","jgb30")))
    if repo_current:
        lines.append(f"레포 SOFR-IORB {m['sofr_iorb_bp']:+.1f}bp ({m['sofr_iorb_change_bp']:+.1f}bp, {m['sofr_iorb_date']}) · {'긴장' if repo_stress else '경보선 미만'}")
    else:
        lines.append("레포: 최신 비교자료 미확보")
    for event in auction_events:
        r=auctions[str(event["tenor"])]
        lines.append(f"일본 {event['tenor']}년 입찰: 직전 {r['prev_btc']:.2f}배 → {r['btc']:.2f}배 ({r['btc_drop_pct']:+.1f}%) · 꼬리 {fchr_tail(r.get('tail_bp'))} ({r['date']})")
    if fima and fima.level_bn_usd>0:
        amt_f=fmt_usd_bn(fima.level_bn_usd,quote) if quote else f"{fima.level_bn_usd:.2f}십억달러"
        lines.append(f"외국 공식 레포 {amt_f} · {fima.release_date} · 일본 단독 아님")
    lines += ["","<b>앞으로 어떻게 될까</b>",
              "악화: 해외채 매도 지속 + 미국 장기금리·레포 동반 상승",
              "완화: 해외채 매도 축소 + 장기금리 안정",
              "",f"<a href=\"{MOF_WEEK}\">일본 해외채</a> · <a href=\"{TREASURY_TABLE}\">미국채</a> · <a href=\"{BOJ_FX_LIST}\">환율</a> · <a href=\"{FED_H41}\">연준</a>"]
    if not rate_current or not live_fx:
        lines.append("※ 자료별 기준시점 분리 · 미확인은 중립/0으로 처리하지 않음")
    lines.append(f"조회 {now.strftime('%m/%d %H:%M')} KST")
    return title,"\n".join(lines)+"\n"


def event_key(event, flow, auctions, fima, market):
    kind=event["kind"]
    if kind=="jgb_auction":
        identity=f"{event['tenor']}:{auctions[str(event['tenor'])]['date']}"
    elif kind=="fima":
        identity=fima.release_date if fima else "unknown"
    elif kind=="basis_proxy":
        identity=(market or {}).get("dgs10_date")
    elif kind=="official_private_overlap":
        identity=f"{fima.release_date if fima else 'unknown'}:{flow.latest_week if flow else (market or {}).get('market_date')}"
    else:
        identity=flow.latest_week if flow else (market or {}).get("market_date")
    return f"{kind}:{identity}"


def filter_delivery_events(events, ledger, flow, auctions, fima, market):
    allowed,held=[],[]
    for e in events:
        key=event_key(e,flow,auctions,fima,market)
        status=(ledger.get("events",{}).get(key) or {}).get("status")
        if status in ("inflight","unknown","confirmed"):
            held.append((key,status))
        else:
            allowed.append({**e,"delivery_key":key})
    return allowed,held


def merge_market_history(previous,current):
    # Retain last verified observations separately from the current fetch.
    result=dict(previous or {})
    current=current or {}
    groups=(
        ("dgs10_date",("dgs2","dgs2_date","dgs2_change_bp","dgs10","dgs10_date","dgs10_change_bp","dgs30","dgs30_date","dgs30_change_bp","rate_source","rate_url","rate_previous_date")),
        ("sofr_iorb_date",("sofr_iorb_date","sofr_iorb_bp","sofr_iorb_change_bp","sofr_rate","iorb_rate","iorb_source")),
        ("usdjpy_date",("usdjpy_date","usdjpy","usdjpy_change_pct","fx_history","fx_source","fx_url")),
        ("aligned_fx_date",("aligned_fx_date","aligned_fx_change_pct")),
    )
    for date_key,keys in groups:
        if current.get(date_key) and current[date_key]>=(result.get(date_key) or ""):
            for k in keys:
                if k in current:
                    result[k]=current[k]
    dates=[result[k] for k in ("dgs10_date","sofr_iorb_date","usdjpy_date") if result.get(k)]
    result["market_date"]=max(dates) if dates else None
    return result


def main() -> int:
    now = dt.datetime.now(KST)
    for path in (ALERT_PATH, TITLE_PATH, DETAIL_PATH, EVENTS_PATH, PENDING_PATH):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    state = load_state()
    first = not bool(state.get("initialized"))
    errors: list[str] = []

    flow = None
    yields = None
    fima = None
    market = None
    auctions: dict[str, dict] = {}

    try:
        flow = parse_mof_week_csv(source("Japan MOF weekly securities", MOF_WEEK, now, accept="text/csv,text/plain,*/*"))
        prior_week=(state.get("source_dates") or {}).get("mof_week")
        if prior_week and re.fullmatch(r"\d{4}-\d{2}-\d{2}~\d{2}-\d{2}", prior_week) and flow.latest_week < prior_week:
            raise RuntimeError("MOF observation regressed")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}~\d{2}-\d{2}",flow.latest_week):
            week_start=dt.date.fromisoformat(flow.latest_week[:10])
            if (now.date()-week_start).days>16:
                raise RuntimeError("MOF weekly observation delayed; publication status not assumed")
    except Exception as exc:
        flow=None
        errors.append(f"MOF weekly: {type(exc).__name__}: {exc}")

    try:
        yields = parse_jgb_yields(source("Japan MOF JGB yields", MOF_JGB_YIELDS, now, accept="text/csv,text/plain,*/*"))
    except Exception as exc:
        errors.append(f"JGB yields: {type(exc).__name__}: {exc}")

    try:
        news = source("Japan MOF JGB what's new", MOF_JGB_NEWS, now)
        for tenor in TENORS:
            try:
                pair = latest_two_auctions(news, tenor, now)
                if pair is None:
                    raise RuntimeError("fewer than two result links")
                old, new = pair
            except Exception as exc:
                errors.append(f"JGB {tenor}Y: {type(exc).__name__}: {exc}")
                continue
            auctions[str(tenor)] = {
                "date": new.date,
                "url": new.url,
                "btc": new.btc,
                "btc_drop_pct": pct(new.btc, old.btc),
                "tail_bp": new.tail_bp,
                "tail_widen_bp": (new.tail_bp - old.tail_bp) if new.tail_bp is not None and old.tail_bp is not None else None,
                "prev_date": old.date,
                "prev_btc": old.btc,
                "prev_tail_bp": old.tail_bp,
            }
    except Exception as exc:
        errors.append(f"JGB auctions: {type(exc).__name__}: {exc}")

    try:
        fima = parse_h41_foreign_official_repo(source("Federal Reserve H.4.1", FED_H41, now))
    except Exception as exc:
        errors.append(f"FIMA/H41: {type(exc).__name__}: {exc}")

    try:
        market = market_snapshot(now, errors)
    except Exception as exc:
        errors.append(f"market: {type(exc).__name__}: {exc}")

    try:
        quote = latest_jpy_krw()
    except Exception as exc:
        quote = None
        errors.append(f"FX conversion: {type(exc).__name__}: {exc}")

    now = dt.datetime.now(KST)
    events = classify_events(
        first=first,
        state=state,
        flow=flow,
        yields=yields,
        auctions=auctions,
        fima=fima,
        market=market,
        now=now,
    )

    ledger = json.loads(DELIVERY_PATH.read_text(encoding="utf-8")) if DELIVERY_PATH.exists() else {}
    events, held = filter_delivery_events(events, ledger, flow, auctions, fima, market)
    old_sources = state.get("source_dates") or {}
    old_snapshot = state.get("snapshot") or {}
    source_dates = {
        "mof_week": flow.latest_week if flow else None,
        "jgb_yield": yields[1]["date"] if yields else None,
        "h41": fima.release_date if fima else None,
        "market": market.get("market_date") if market else None,
    }
    # Partial source failure must not erase the prior watermark: that caused
    # duplicate alerts on recovery in the previous implementation.
    source_dates = {**old_sources,**{key: value if value is not None else old_sources.get(key) for key, value in source_dates.items()}}
    if old_sources.get("market") and (not source_dates.get("market") or old_sources["market"]>source_dates["market"]):
        source_dates["market"]=old_sources["market"]
    snapshot = {
        "lt_debt_week_trillion_yen": flow.latest_lt_debt_trillion_yen if flow else None,
        "lt_debt_two_week_trillion_yen": flow.two_week_lt_debt_trillion_yen if flow else None,
        "equity_plus_lt_week_trillion_yen": flow.latest_equity_plus_lt_trillion_yen if flow else None,
        "fima_bn_usd": fima.level_bn_usd if fima else None,
        "fima_weekly_change_bn_usd": fima.weekly_change_bn_usd if fima else None,
        "market": merge_market_history(old_snapshot.get("market"),market),
        "market_health": {k:bool((market or {}).get(k)) for k in ("dgs10_date","sofr_iorb_date","usdjpy_date")},
    }
    snapshot = {**old_snapshot,**{key: value if value is not None else old_snapshot.get(key) for key, value in snapshot.items()}}
    auctions = {**(state.get("auctions") or {}), **{k:v for k,v in auctions.items()
                if _iso_date(v.get("date")) and _iso_date(v.get("date"))>=(_iso_date(((state.get("auctions") or {}).get(k) or {}).get("date")) or "")}}
    pending = {
        "initialized": True,
        "updated_at_kst": now.isoformat(timespec="seconds"),
        "source_dates": source_dates,
        "snapshot": snapshot,
        "auctions": auctions,
    }
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    status_lines = [
        "# 일본→미국채 복합 수급 감시",
        "",
        f"- 조회: {now.isoformat(timespec='seconds')}",
        f"- 상태: {'초기 기준선 생성 — 발송 안 함' if first else ('경보 생성' if events else '새 복합 경보 없음')}",
        "- 소스: MOF 해외 중장기채·JGB 2/10/20/30/40년 입찰·Fed H.4.1 외국공식 레포·FRED SOFR/IORB/UST/JPY",
    ]
    if held:
        status_lines += ["", "## 이미 확인/전송 미확인 보류"] + [f"- {key}: {status}" for key,status in held]
    if errors:
        status_lines += ["", "## 부분 조회 실패(공식 미발표와 구분)"] + [f"- {html.escape(err)}" for err in errors]
    for label in ("dgs10_date","dgs30_date","sofr_iorb_date","usdjpy_date"):
        status_lines.append(f"- {label}: {(market or {}).get(label) or '조회 실패'}")
    for key in ("dgs2","dgs10","dgs30","sofr_iorb_bp","usdjpy"):
        if (market or {}).get(key) is not None:
            status_lines.append(f"- {key}={(market or {})[key]}")
    status_lines.append(f"- 해외채: {('새 관측' if flow.latest_week != old_sources.get('mof_week') else '동일 관측')+' '+flow.latest_week if flow else '조회 실패(공식 미발표 단정 금지)'}")
    print("\n".join(status_lines))
    STATUS_PATH.write_text("\n".join(status_lines) + "\n", encoding="utf-8")

    if first or not events:
        import os
        if os.environ.get("SPILLOVER_VALIDATION_PREVIEW")=="true" and flow:
            fx=fetch_current_usdjpy(now)
            title,preview=build_brief_alert([{"kind":"lt_debt_sale","severity":"WATCH"}],flow,yields,auctions,fima,market,quote,now,fx)
            (OUT/"japan_treasury_spillover_preview.html").write_text(title+"\n"+preview,encoding="utf-8")
            print("validation_preview_only=true live_fx="+("available" if fx else "not available"))
            print(BeautifulSoup(preview,"html.parser").get_text())
        return 0

    rank = {"WATCH": 1, "HIGH": 2, "CRITICAL": 3}
    severity = max((event["severity"] for event in events), key=lambda x: rank[x])
    badge = {"WATCH": "🟡", "HIGH": "🟠", "CRITICAL": "🔴"}[severity]
    TITLE_PATH.write_text(f"{badge} 일본→미국채 복합 수급 {severity}", encoding="utf-8")

    lines: list[str] = [
        "<b>핵심 판단</b>",
        *[f"• {html.escape(event_text(event))}" for event in events],
        "",
        "<b>확정 숫자</b>",
    ]
    if flow:
        latest = fmt_trillion_yen(flow.latest_lt_debt_trillion_yen, quote) if quote else f"{flow.latest_lt_debt_trillion_yen:+.2f}조엔"
        two = fmt_trillion_yen(flow.two_week_lt_debt_trillion_yen, quote) if quote else f"{flow.two_week_lt_debt_trillion_yen:+.2f}조엔"
        lines += [
            f"• 일본 거주자 해외 중장기채: {html.escape(flow.latest_week)} <b>{latest}</b>",
            f"  └ 최근 2주 합계 <b>{two}</b> · 2014년 이후 +는 순매수, -는 순매도",
        ]
    if yields:
        prev_y, cur_y = yields
        lines.append(
            f"• JGB: 2년 {cur_y['jgb2']:.3f}% ({bp(cur_y['jgb2'], prev_y['jgb2']):+.1f}bp) / "
            f"10년 {cur_y['jgb10']:.3f}% ({bp(cur_y['jgb10'], prev_y['jgb10']):+.1f}bp) / "
            f"30년 {cur_y['jgb30']:.3f}% ({bp(cur_y['jgb30'], prev_y['jgb30']):+.1f}bp)"
        )
    for event in events:
        if event["kind"] == "jgb_auction":
            row = auctions[str(event["tenor"])]
            lines.append(
                f"• JGB {event['tenor']}년 입찰: BTC <b>{row['btc']:.3f}배</b> "
                f"(직전 대비 {row['btc_drop_pct']:+.1f}%) / 꼬리 "
                f"{fchr_tail(row.get('tail_bp'))}"
            )
    if fima:
        fima_text = fmt_usd_bn(fima.level_bn_usd, quote) if quote else f"{fima.level_bn_usd:.2f}십억달러"
        change = "확인 불가" if fima.weekly_change_bn_usd is None else f"{fima.weekly_change_bn_usd:+.2f}십억달러"
        lines.append(f"• Fed 외국공식 레포: <b>{fima_text}</b> / 주간 {change} · H.4.1 {html.escape(fima.release_date)}")
    if market:
        lines += [f"• {html.escape(str(k))}: {html.escape(str(v))}" for k,v in market.items()]

    lines += [
        "",
        "<b>왜 이 조합을 보는가</b>",
        "• 일본의 미국채 보유액과 헤지펀드의 미국채 총 롱은 성격이 다릅니다. 이 알림은 ‘규모 비교’가 아니라 실제 자금 이동 경로를 추적합니다.",
        "• Fed 2026 분석의 대형 헤지펀드 미국채 롱 2.4조달러 중 현선물 베이시스 거래만 약 0.83조달러로, 레포·선물과 묶인 레버리지 포지션이 큽니다.",
        "• H.4.1 ‘외국공식 레포’는 일본 단독 사용액이 아니므로 <b>FIMA 사용 가능성 프록시</b>로만 표시합니다.",
        "",
        "<b>실패 경로·먼저 볼 지표</b>",
        "• 가장 현실적인 경로: BOJ 긴축 → 엔화 강세·JGB 단기금리 상승 → 일본 해외채 순매도 → 미국 장기금리 상승 → 레포/베이시스 포지션 축소.",
        "• 먼저 보이는 지표: 일본 해외 <b>중장기채</b> 순매도, JGB 2년 입찰 BTC/꼬리, SOFR-IORB, H.4.1 외국공식 레포.",
        "",
        "<b>원문</b>",
        f"• <a href=\"{MOF_WEEK}\">일본 재무성 해외증권투자 주간 CSV</a>",
        f"• <a href=\"{MOF_JGB_NEWS}\">일본 재무성 JGB 입찰</a>",
        f"• <a href=\"{FED_H41}\">Fed H.4.1</a> · <a href=\"{FED_FIMA}\">FIMA 설명</a>",
        f"• <a href=\"{FED_HF}\">Fed 헤지펀드 미국채 노출 분석</a>",
        "",
        f"조회 {now.strftime('%Y-%m-%d %H:%M:%S')} KST",
    ]
    DETAIL_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    live_fx = fetch_current_usdjpy(now)
    alert_title, brief = build_brief_alert(events, flow, yields, auctions, fima, market, quote, now, live_fx)
    TITLE_PATH.write_text(alert_title + "\n", encoding="utf-8")
    ALERT_PATH.write_text(brief, encoding="utf-8")
    EVENTS_PATH.write_text(json.dumps([e["delivery_key"] for e in events], ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
