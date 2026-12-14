#!/usr/bin/env python3
"""Official-source Atlanta Fed GDPNow + U.S. long-rate event watcher.

Triggers on a new Atlanta Fed GDPNow contribution-history observation.
Sources:
- Atlanta Fed GDPNow official Excel workbook (Contributions)
- Atlanta Fed official commentary page
- U.S. Treasury official daily par yield curve
- FRED DFII10 / T10YIE (Federal Reserve data)

Outputs:
- out/gdpnow_long_rates_status.md
- out/gdpnow_long_rates_alert.html (only when a new GDPNow observation appears)
- out/gdpnow_long_rates_pending_state.json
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
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any
from zoneinfo import ZoneInfo

from openpyxl import load_workbook

KST = ZoneInfo("Asia/Seoul")
ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
OUT.mkdir(parents=True, exist_ok=True)
STATE_PATH = ROOT / "data" / "gdpnow_long_rates_state.json"

GDP_XLSX = "https://www.atlantafed.org/-/media/Documents/cqer/researchcq/gdpnow/GDPTrackingModelDataAndForecasts.xlsx"
GDP_XLSX_MIRROR = "https://www.frbatlanta.org/-/media/Documents/cqer/researchcq/gdpnow/GDPTrackingModelDataAndForecasts.xlsx?hash=DE4A6EB66372475C6C2F19BDAF791C0D&la=en"
FRED_GDPNOW_URL = "https://fred.stlouisfed.org/series/GDPNOW"
FRED_EVENT_META: dict[str, Any] = {}
GDP_COMMENTARY = "https://www.atlantafed.org/research-and-data/data/gdpnow/current-and-past-gdpnow-commentaries"
TREASURY_XML_BASE = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
USER_AGENT = "khs-watch-gdpnow-rates/1.0 (+https://github.com/qedgwangju-dot/khs-watch)"


@dataclass
class GdpRow:
    date: str
    release: str
    gdp: float
    pce: float | None
    equipment: float | None
    ipp: float | None
    nonres: float | None
    residential: float | None
    govt: float | None
    net_exports: float | None
    cipi: float
    quarter: str | None = None


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        text = re.sub(r"\s+", " ", data).strip()
        if text:
            self.parts.append(text)


def http_get(url: str, timeout: int = 35) -> bytes:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "*/*", "Cache-Control": "no-cache"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def norm(v: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(v or "").lower())


def fnum(v: Any) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("%", "").replace(",", "")
    if s in {"", ".", "NA", "N/A", "ND", "#N/A"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def fmt_date(v: Any) -> str:
    if isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, dt.date):
        return v.isoformat()
    return str(v or "").strip()


def fetch_contrib_rows() -> list[GdpRow]:
    """Read the current flat Contributions table from the official workbook.

    Atlanta Fed changed ContribHistory in 2026 to a matrix with dates across
    columns. The workbook's Contributions sheet is the stable row-oriented
    current-quarter table and contains the same aggregate contribution series
    needed by this alert.

    For backward compatibility with the existing GdpRow consumers, the
    `equipment` slot carries aggregate nonresidential fixed investment (BFI),
    while `ipp` and `nonres` are set to zero. Consumers only use the sum
    pce+equipment+ipp+nonres+residential, so this exactly equals
    PCE + nonresidential fixed investment + residential investment.
    """
    raw = None
    fetch_errors = []
    for url in (GDP_XLSX, GDP_XLSX_MIRROR):
        try:
            candidate = http_get(url, timeout=22)
            if not candidate.startswith(bytes.fromhex("504b0304")):
                raise ValueError("non-XLSX response (HTML/redirect): " + repr(candidate[:30]))
            raw = candidate
            break
        except Exception as exc:
            fetch_errors.append(f"{url.split('?')[0]}: {type(exc).__name__}: {exc}")
    if raw is None:
        raise RuntimeError(" | ".join(fetch_errors))
    wb = load_workbook(io.BytesIO(raw), read_only=False, data_only=True)
    if "Contributions" not in wb.sheetnames:
        raise RuntimeError(f"Contributions sheet not found; sheets={wb.sheetnames}")
    ws = wb["Contributions"]

    header_row = None
    headers: list[str] = []
    for r in range(1, min(ws.max_row, 20) + 1):
        vals = [norm(ws.cell(r, c).value) for c in range(1, min(ws.max_column, 40) + 1)]
        required = {"date", "gdpforecast", "changeinprivateinventories", "datareleases"}
        if required.issubset(set(vals)):
            header_row = r
            headers = vals
            break
    if header_row is None:
        preview = [
            [ws.cell(r, c).value for c in range(1, min(ws.max_column, 16) + 1)]
            for r in range(1, min(ws.max_row, 5) + 1)
        ]
        raise RuntimeError(f"Could not locate Contributions header row; preview={preview}")

    def idx(name: str) -> int:
        key = norm(name)
        try:
            return headers.index(key)
        except ValueError as exc:
            raise RuntimeError(f"Missing Contributions column: {name}; header={headers}") from exc

    i_date = idx("Date")
    i_pce = idx("Consumer spending (PCE)")
    i_bfi = idx("Nonresidential fixed investment")
    i_res = idx("Residential investment")
    i_cipi = idx("Change in private inventories")
    i_net = idx("Net exports")
    i_gov = idx("Government spending")
    i_gdp = idx("GDP forecast")
    i_release = idx("Data Releases")

    rows: list[GdpRow] = []
    width = min(ws.max_column, 40)
    for r in range(header_row + 1, ws.max_row + 1):
        vals = [ws.cell(r, c).value for c in range(1, width + 1)]
        date_v = vals[i_date] if i_date < len(vals) else None
        gdp = fnum(vals[i_gdp]) if i_gdp < len(vals) else None
        cipi = fnum(vals[i_cipi]) if i_cipi < len(vals) else None
        if date_v in (None, "") or gdp is None or cipi is None:
            continue
        pce = fnum(vals[i_pce]) if i_pce < len(vals) else None
        bfi = fnum(vals[i_bfi]) if i_bfi < len(vals) else None
        residential = fnum(vals[i_res]) if i_res < len(vals) else None
        net_exports = fnum(vals[i_net]) if i_net < len(vals) else None
        govt = fnum(vals[i_gov]) if i_gov < len(vals) else None
        release = str(vals[i_release] or "").strip() if i_release < len(vals) else ""
        rows.append(
            GdpRow(
                date=fmt_date(date_v),
                release=release,
                gdp=gdp,
                pce=pce,
                equipment=bfi,
                ipp=0.0 if bfi is not None else None,
                nonres=0.0 if bfi is not None else None,
                residential=residential,
                govt=govt,
                net_exports=net_exports,
                cipi=cipi,
            )
        )
    if not rows:
        raise RuntimeError("No usable Contributions observations")
    rows.sort(key=lambda x: x.date)
    return rows



def fetch_contrib_rows_fred() -> list[GdpRow]:
    """Independent official Atlanta-Fed-via-FRED recovery route.

    IMPORTANT: FRED series observations are revised IN PLACE within the current
    quarter. Their quarterly observation date is NOT a release date.
    This implementation obtains the release date from the FRED Updated metadata,
    validates the component sum, and never invents a historical intraday quote.
    """
    FRED_EVENT_META.clear()
    series = [
        "GDPNOW", "PCECONTRIBNOW", "EQUIPCONTRIBNOW",
        "IPPCONTRIBNOW", "STRUCTCONTRIBNOW", "RESCONTRIBNOW",
        "GOVCONTRIBNOW", "CHNGNETEXPORTSCONTRIBNOW",
        "CHNGNETINVENTCONTRIBNOW",
    ]
    url = FRED_CSV + "?" + urllib.parse.urlencode({"id": ",".join(series)})
    parsed: dict[str, float] = {}
    period = ""
    errors = []
    try:
        raw = http_get(url, timeout=24).decode("utf-8-sig", errors="replace")
        for item in csv.DictReader(io.StringIO(raw)):
            vals = {k: fnum(item.get(k)) for k in series}
            if all(v is not None for v in vals.values()):
                period = str(item.get("observation_date") or item.get("DATE") or "")
                parsed = {k: float(v) for k, v in vals.items() if v is not None}
    except Exception as exc:
        errors.append("batch: " + str(exc))
    if not parsed:
        try:
            individually = {k: fetch_fred_latest(k) for k in series}
            period = individually["GDPNOW"][0]
            if any(d != period for d, _ in individually.values()):
                raise RuntimeError("inconsistent FRED observation quarters")
            parsed = {k: v for k, (d, v) in individually.items()}
        except Exception as exc:
            errors.append("individual: " + str(exc))
            raise RuntimeError("FRED official fallback failed: " + " | ".join(errors)) from exc
    if not re.fullmatch(r"\d{4}-\d{2}-01", period):
        raise RuntimeError(f"invalid FRED current-quarter observation period: {period}")
    if period[5:7] not in ("01", "04", "07", "10"):
        raise RuntimeError(f"invalid FRED quarter: {period}")
    parts = [parsed[k] for k in series[1:]]
    mismatch = abs(parsed["GDPNOW"] - sum(parts))
    if mismatch > 0.14:
        raise RuntimeError(f"FRED component reconciliation failed: discrepancy {mismatch:.4f}%p; refusing mixed vintages")
    release_date = None
    try:
        raw = http_get(FRED_GDPNOW_URL, timeout=16).decode("utf-8", errors="replace")
        parser = TextExtractor()
        parser.feed(raw)
        message = " ".join(parser.parts)
        match = re.search(r"Updated:\s*([A-Za-z]+ \d{1,2}, \d{4})", message, flags=re.I)
        if match:
            release_date = dt.datetime.strptime(match.group(1), "%b %d, %Y").date().isoformat() if len(match.group(1).split()[0]) <= 3 else dt.datetime.strptime(match.group(1), "%B %d, %Y").date().isoformat()
        # Reuse the exact timestamp from this same source request only when
        # its displayed quarter and headline agree with the component data.
        if release_date:
            timing = re.search(r"Updated:\s*([A-Za-z]+\s+\d{1,2},\s+\d{4}\s+\d{1,2}:\d{2}\s+[AP]M)\s+(C[DS]T)", message, re.I)
            qnum=(int(period[5:7])-1)//3+1
            headline=re.search(rf"\bQ{qnum}\s+{period[:4]}:\s*(-?\d+(?:\.\d+)?)",message,re.I)
            if not headline or abs(float(headline.group(1))-parsed["GDPNOW"]) > .00011:
                errors.append("FRED timestamp page does not match current GDP/quarter; date not used")
                release_date=None
            if release_date and timing:
                for fmt in ("%b %d, %Y %I:%M %p","%B %d, %Y %I:%M %p"):
                    try:
                        ts=dt.datetime.strptime(timing.group(1),fmt).replace(tzinfo=ZoneInfo("America/Chicago"))
                        if ts.date().isoformat()==release_date and ts.tzname()==timing.group(2).upper():
                            FRED_EVENT_META.update(date=release_date,quarter=f"{period[:4]}-Q{qnum}",gdp=parsed["GDPNOW"],
                                                   timestamp=ts.isoformat(timespec="seconds"),source=FRED_GDPNOW_URL)
                        break
                    except ValueError:
                        continue
    except Exception as exc:
        errors.append("FRED timestamp: " + str(exc))
    if not release_date:
        try:
            meta = fetch_commentary_meta()
            expected_quarter=f"{period[:4]}-Q{(int(period[5:7])-1)//3+1}"
            candidates=[v for v in meta.get("history",[]) if v.get("quarter")==expected_quarter]
            if candidates:
                current=max(candidates,key=lambda x:x["date"])
                if abs(float(current["gdp"])-parsed["GDPNOW"])<=.051:
                    release_date=current["date"]
        except Exception as exc:
            errors.append("Atlanta Fed commentary timestamp: " + str(exc))
    if not release_date:
        raise RuntimeError("GDPNow updated-date unverified; refuse to invent an event date: " + " | ".join(errors))
    if (dt.datetime.now(KST).date()-dt.date.fromisoformat(release_date)).days > 14:
        raise RuntimeError(f"FRED GDPNow data is stale: {release_date}")
    current = GdpRow(
        date=release_date,
        release="FRED/Atlanta Fed 공식 GDPNow",
        gdp=parsed["GDPNOW"], pce=parsed["PCECONTRIBNOW"],
        equipment=parsed["EQUIPCONTRIBNOW"], ipp=parsed["IPPCONTRIBNOW"],
        nonres=parsed["STRUCTCONTRIBNOW"], residential=parsed["RESCONTRIBNOW"],
        govt=parsed["GOVCONTRIBNOW"],
        net_exports=parsed["CHNGNETEXPORTSCONTRIBNOW"],
        cipi=parsed["CHNGNETINVENTCONTRIBNOW"],
        quarter=f"{period[:4]}-Q{(int(period[5:7])-1)//3+1}",
    )
    older = (load_state().get("latest") or {})
    result = []
    if older.get("date") and older.get("date") != current.date and older.get("gdp") is not None and older.get("cipi") is not None:
        def oldnum(k: str) -> float | None:
            return fnum(older.get(k))
        result.append(GdpRow(
            date=str(older["date"]), release=str(older.get("release") or "이전 저장 관측"),
            gdp=float(older["gdp"]), pce=oldnum("pce"),
            equipment=oldnum("equipment"), ipp=oldnum("ipp"),
            nonres=oldnum("nonres"), residential=oldnum("residential"),
            govt=oldnum("govt"), net_exports=oldnum("net_exports"),
            cipi=float(older["cipi"]),
            quarter=str(older.get("quarter") or "") or None,
        ))
    result.append(current)
    return result


def parse_commentary_history(text: str) -> list[dict]:
    """Read actual dated paragraphs, not quarterly observation dates or chart pixels."""
    pattern=r"The (?:initial )?GDPNow model estimate for real GDP growth \(seasonally adjusted annual rate\) in the (first|second|third|fourth) quarter of (\d{4}) is (-?[0-9.]+) percent on ([A-Za-z]+ \d{1,2})"
    matches=list(re.finditer(pattern,text,re.I))
    out=[]
    qmap={"first":"Q1","second":"Q2","third":"Q3","fourth":"Q4"}
    for i,m in enumerate(matches):
        # Actual full release date comes from the heading. No guessed year.
        prefix=text[max(0,m.start()-180):m.start()]
        heading=re.search(r"([A-Za-z]+ \d{1,2}, \d{4})\s*$",prefix)
        if not heading:
            continue
        try:
            day=dt.datetime.strptime(heading.group(1),"%B %d, %Y").date()
            if day.strftime("%B")+" "+str(day.day)!=m.group(4):
                continue
            value=float(m.group(3))
        except ValueError:
            continue
        body=text[m.end():matches[i+1].start() if i+1<len(matches) else m.end()+1800]
        body=body.split("The next GDPNow update")[0][:1400]
        growth=[]
        for label,phrase in (("주택투자","residential investment growth"),
                             ("민간소비","personal consumption expenditures growth"),
                             ("민간 총투자","gross private domestic investment growth"),
                             ("비주택 고정투자","nonresidential fixed investment growth")):
            match=re.search(r"\b"+phrase+r"\s+(?:decreased|increased|fell|rose|changed)\s+from\s+(-?\d+(?:\.\d+)?)\s+percent\s+to\s+(-?\d+(?:\.\d+)?)\s+percent",body,re.I)
            if match:
                growth.append({"label":label,"previous":float(match.group(1)),"latest":float(match.group(2))})
        out.append({"date":day.isoformat(),"quarter":f"{m.group(2)}-{qmap[m.group(1).lower()]}",
                    "gdp":value,"precision":1,"growth_changes":growth})
    return out


def fetch_commentary_meta() -> dict[str, Any]:
    raw = http_get(GDP_COMMENTARY).decode("utf-8", errors="replace")
    p = TextExtractor()
    p.feed(raw)
    text = " ".join(p.parts)
    out: dict[str, Any] = {"history":parse_commentary_history(text)}
    m = re.search(
        r"The GDPNow model estimate for real GDP growth \(seasonally adjusted annual rate\) in the "
        r"(first|second|third|fourth) quarter of (\d{4}) is (-?[0-9.]+) percent on ([A-Za-z]+ \d{1,2})",
        text,
        flags=re.I,
    )
    if m:
        qmap = {"first": "Q1", "second": "Q2", "third": "Q3", "fourth": "Q4"}
        out.update(
            quarter=qmap[m.group(1).lower()],
            year=m.group(2),
            headline=m.group(3),
            commentary_date=m.group(4),
        )
        p = re.match(r"\s*,?\s*(?:up|down|unchanged)\s+from\s+(-?[0-9.]+) percent on ([A-Za-z]+ \d{1,2})", text[m.end():], flags=re.I)
        if p:
            out["previous_headline"], out["previous_commentary_date"] = p.groups()
    n = re.search(r"The next GDPNow update is ([^.]+)\.", text, flags=re.I)
    if n:
        out["next_update"] = re.sub(r"\s+", " ", n.group(1)).strip()
    return out


def localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def fetch_treasury() -> dict[str, tuple[str, float]]:
    year = dt.datetime.now(KST).year
    params = urllib.parse.urlencode(
        {"data": "daily_treasury_yield_curve", "field_tdr_date_value": str(year)}
    )
    url = f"{TREASURY_XML_BASE}?{params}"
    root = ET.fromstring(http_get(url))
    records: list[dict[str, str]] = []
    for entry in root.iter():
        if localname(entry.tag) != "entry":
            continue
        rec: dict[str, str] = {}
        for node in entry.iter():
            if localname(node.tag) == "properties":
                for child in list(node):
                    rec[localname(child.tag)] = (child.text or "").strip()
                break
        if rec:
            records.append(rec)
    if not records:
        raise RuntimeError("Treasury XML returned no records")

    def dkey(rec: dict[str, str]) -> str:
        return (rec.get("NEW_DATE") or rec.get("QUOTE_DATE") or "")[:10]

    rec = sorted(records, key=dkey)[-1]
    d = dkey(rec)
    out: dict[str, tuple[str, float]] = {}
    for key, name in [("BC_10YEAR", "ust10"), ("BC_30YEAR", "ust30")]:
        v = fnum(rec.get(key))
        if v is None:
            raise RuntimeError(f"Treasury missing {key}")
        out[name] = (d, v)
    previous=[x for x in records if dkey(x)<d and fnum(x.get("BC_10YEAR")) is not None and fnum(x.get("BC_30YEAR")) is not None]
    if previous:
        rec0=max(previous,key=dkey)
        out["ust10_previous"]=(dkey(rec0),fnum(rec0["BC_10YEAR"]))
        out["ust30_previous"]=(dkey(rec0),fnum(rec0["BC_30YEAR"]))
    return out


def fetch_fred_latest(series: str) -> tuple[str, float]:
    url = f"{FRED_CSV}?{urllib.parse.urlencode({'id': series})}"
    text = http_get(url).decode("utf-8-sig", errors="replace")
    rows = []
    for row in csv.DictReader(io.StringIO(text)):
        d = (row.get("DATE") or row.get("observation_date") or "").strip()
        v = fnum(row.get(series))
        if d and v is not None:
            rows.append((d, v))
    if not rows:
        raise RuntimeError(f"FRED {series} returned no data")
    return rows[-1]


def load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {}
    try:
        x = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return x if isinstance(x, dict) else {}
    except Exception:
        return {}


def equivalent_gdpnow_observation(state: dict[str, Any], latest: GdpRow, current_private: float | None) -> bool:
    """Compare economic content, not data-provider labels or display formatting.

    Same headline and inventory figures can conceal meaningful changes in
    consumption/fixed investment; such changes must alert ONCE, then advance
    the persisted snapshot even though its headline key is unchanged.
    """
    old_key = str(state.get("observation_key") or "")
    obs_key = f"{latest.date}|{latest.gdp:.4f}|{latest.cipi:.4f}"
    if "|".join(old_key.split("|")[:3]) != obs_key:
        return False
    old_row = state.get("latest") or {}
    if not old_row:
        return True
    fixed = [fnum(old_row.get(k)) for k in ("pce", "equipment", "ipp", "nonres", "residential")]
    old_private = sum(fixed) if all(x is not None for x in fixed) else None
    comparands = (
        (fnum(old_row.get("pce")), latest.pce),
        (fnum(old_row.get("net_exports")), latest.net_exports),
        (fnum(old_row.get("govt")), latest.govt),
        (old_private, current_private),
    )
    return not any(a is not None and b is not None and abs(a-b) > 0.0002 for a, b in comparands)



def official_previous_date(meta: dict[str, str], latest: GdpRow) -> str | None:
    """Use the prior date only when the commentary identifies this same update."""
    try:
        current = dt.date.fromisoformat(latest.date)
        if latest.quarter and latest.quarter != f"{meta['year']}-{meta['quarter']}":
            return None
        if abs(float(meta["headline"]) - latest.gdp) > 0.051:
            return None
        stated = dt.datetime.strptime(f"{meta['commentary_date']} {current.year}", "%B %d %Y").date()
        if stated != current:
            return None
        previous = dt.datetime.strptime(f"{meta['previous_commentary_date']} {current.year}", "%B %d %Y").date()
        if previous > current:
            previous = previous.replace(year=current.year-1)
        return previous.isoformat() if previous < current else None
    except (ValueError, KeyError, TypeError):
        return None


def resolve_release_history(rows: list[GdpRow], meta: dict[str, str], saved_date: str) -> tuple[GdpRow | None, str, list[dict]]:
    """A cached last-sent observation is not necessarily the prior official release.
    Keep the verified current alert alive even when historical recovery fails.
    """
    latest = rows[-1]
    cached = rows[-2] if len(rows) > 1 else None
    if not saved_date or saved_date >= latest.date:
        return cached, "", []
    if cached and cached.quarter and latest.quarter and cached.quarter != latest.quarter:
        return cached, "", []
    expected = official_previous_date(meta, latest)
    fred = latest.release.startswith("FRED/Atlanta Fed")
    if fred and cached and expected == cached.date:
        stated=fnum(meta.get("previous_headline"))
        if stated is None or abs(stated-cached.gdp)<=.051:
            return cached, "", []
        # Same date alone is insufficient when official prior value was revised.
    try:
        history = fetch_contrib_rows() if fred else rows
        same = [r for r in history if r.date == latest.date]
        if not same:
            raise ValueError("latest date absent in official history")
        anchor = same[-1]
        if abs(anchor.gdp-latest.gdp) > 0.015 or abs(anchor.cipi-latest.cipi) > 0.015:
            raise ValueError("official history does not match current GDP/inventory")
        before = [r for r in history if r.date < latest.date]
        if not before:
            raise ValueError("prior release absent in official history")
        prior = before[-1]
        if expected and prior.date != expected:
            raise ValueError("official commentary/history prior dates disagree")
        stated=fnum(meta.get("previous_headline")) if expected else None
        if stated is not None and abs(stated-prior.gdp)>.051:
            raise ValueError("official commentary/history prior values disagree")
        if prior.date < saved_date:
            raise ValueError("prior history precedes last confirmed observation")
        if latest.quarter:
            prior.quarter = latest.quarter
        missing = []
        for row in before:
            if saved_date < row.date:
                if latest.quarter:
                    row.quarter = latest.quarter
                missing.append(dict(row.__dict__, delivery_status="발송 기록 확인 필요"))
        if missing:
            dates = ", ".join(f"{r['date']} {r['gdp']:.2f}%" for r in missing)
            return prior, f"저장 누락 후보 공식 발표: {dates}; 개별 발송 기록 확인 필요. 최신 비교는 실제 직전 {prior.date} 기준.", missing
        return prior, "", []
    except Exception as exc:
        expected_text = f"공식 직전 발표 {expected}" if expected else "공식 직전 발표일 미확인"
        note = f"{expected_text}; 구성 원자료 검증 실패({type(exc).__name__}). 마지막 저장일 {saved_date}을 직전 발표로 대체하지 않음. 금리 방향 판단 보류."
        missing = [{"from": saved_date, "to": latest.date, "expected_previous_date": expected, "delivery_status": "공식 이력·발송 기록 확인 필요"}]
        return None, note, missing


def main() -> int:
    now = dt.datetime.now(KST)
    errors: list[str] = []
    rows: list[GdpRow] = []
    try:
        # FRED republishes all nine Atlanta-Fed GDPNow components; validate
        # they reconcile and use the verified update date, not quarter start.
        rows = fetch_contrib_rows_fred()
    except Exception as e:
        errors.append(f"FRED/Atlanta Fed component route: {type(e).__name__}: {e}")
        try:
            rows = fetch_contrib_rows()
            errors.append("공식 Atlanta Fed Excel 경로로 복구 (FRED 조회 실패)")
        except Exception as fallback_error:
            errors.append(f"Atlanta Fed Excel secondary route: {type(fallback_error).__name__}: {fallback_error}")

    meta: dict[str, str] = {}
    try:
        meta = fetch_commentary_meta()
    except Exception as e:
        errors.append(f"Atlanta Fed commentary: {type(e).__name__}: {e}")

    treasury: dict[str, tuple[str, float]] = {}
    try:
        treasury = fetch_treasury()
    except Exception as e:
        errors.append(f"U.S. Treasury: {type(e).__name__}: {e}")

    real10 = bei10 = None
    try:
        real10 = fetch_fred_latest("DFII10")
    except Exception as e:
        errors.append(f"FRED DFII10: {type(e).__name__}: {e}")
    try:
        bei10 = fetch_fred_latest("T10YIE")
    except Exception as e:
        errors.append(f"FRED T10YIE: {type(e).__name__}: {e}")

    if not rows:
        status = [
            "# 미국 GDPNow·장기금리 감시 상태",
            "",
            f"- 조회시각(KST): {now.isoformat(timespec='seconds')}",
            "- 상태: 확인 불가 — Atlanta Fed 공식 Contributions 표를 읽지 못함",
        ]
        if errors:
            status += ["", "## 오류"] + [f"- {x}" for x in errors]
        (OUT / "gdpnow_long_rates_status.md").write_text(
            "\n".join(status) + "\n", encoding="utf-8"
        )
        return 2

    latest = rows[-1]
    prev = rows[-2] if len(rows) >= 2 else None
    if not latest.quarter and meta.get("year") and meta.get("quarter"):
        # Fallback Excel lacks a stable quarter label. Use verified official
        # commentary only if its headline matches the workbook estimate.
        try:
            if abs(float(meta.get("headline", "999")) - latest.gdp) < 0.15:
                latest.quarter = f"{meta['year']}-{meta['quarter']}"
        except ValueError:
            pass
    state = load_state()
    saved_date = str((state.get("latest") or {}).get("date") or "")
    if saved_date and latest.date < saved_date:
        raise RuntimeError("Official source predates confirmed GDPNow state; refuse stale replay")
    prev, comparison_note, historical_gaps = resolve_release_history(rows, meta, saved_date)
    is_rollover = bool(prev and latest.quarter and prev.quarter and latest.quarter != prev.quarter)
    comparison_prev = None if is_rollover else prev
    if latest.gdp != latest.gdp or latest.cipi != latest.cipi:
        raise RuntimeError("GDPNow contains NaN")
    if dt.date.fromisoformat(latest.date) > now.date():
        raise RuntimeError("GDPNow date is in the future; refusing erroneous source response")
    if (now.date() - dt.date.fromisoformat(latest.date)).days > 14:
        raise RuntimeError("GDPNow source older than 14 days; refusing stale alerts")
    final_sales = latest.gdp - latest.cipi
    cipi_share = (latest.cipi / latest.gdp * 100.0) if abs(latest.gdp) > 0.05 else None
    fixed_components = [latest.equipment, latest.ipp, latest.nonres, latest.residential]
    private_final = (
        latest.pce + sum(v for v in fixed_components if v is not None)
        if latest.pce is not None and all(v is not None for v in fixed_components)
        else None
    )

    prior_key = str(state.get("observation_key") or "")
    # Economic values determine identity; a provider label change alone does not.
    obs_key = f"{latest.date}|{latest.gdp:.4f}|{latest.cipi:.4f}"
    same_core = equivalent_gdpnow_observation(state, latest, private_final)
    is_baseline = not prior_key
    is_new = bool(prior_key) and not same_core

    # Migrate older baseline records to an explicit model quarter without
    # emitting a synthetic "new GDPNow" message.
    metadata_upgrade = bool(same_core and latest.quarter and not (state.get("latest") or {}).get("quarter"))
    if same_core and not metadata_upgrade:
        pending = state
    else:
        pending = {
            "observation_key": obs_key,
            "latest": {
                "date": latest.date,
                "release": latest.release,
                "quarter": latest.quarter,
                "gdp": latest.gdp,
                "cipi": latest.cipi,
                "final_sales": final_sales,
                "pce": latest.pce, "equipment": latest.equipment,
                "ipp": latest.ipp, "nonres": latest.nonres,
                "residential": latest.residential, "govt": latest.govt,
                "net_exports": latest.net_exports,
            },
            "checked_at_kst": now.isoformat(timespec="seconds"),
        }
    if not same_core or metadata_upgrade:
        old_gaps = list(state.get("history_gap_candidates") or [])
        for gap in historical_gaps:
            if gap not in old_gaps:
                old_gaps.append(gap)
        if old_gaps:
            pending["history_gap_candidates"] = old_gaps
    (OUT / "gdpnow_long_rates_rows.json").write_text(
        json.dumps({"latest": latest.__dict__, "previous": prev.__dict__ if prev else None,
                    "commentary_history":meta.get("history",[]),
                    "fred_event_meta":dict(FRED_EVENT_META) if FRED_EVENT_META.get("date")==latest.date and FRED_EVENT_META.get("quarter")==latest.quarter and FRED_EVENT_META.get("gdp")==latest.gdp else {},
                    "treasury_daily":treasury,
                    "same_date_revision":state.get("latest") if is_new and latest.date==saved_date else None,
                    "history_gap_candidates":historical_gaps}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (OUT / "gdpnow_long_rates_pending_state.json").write_text(
        json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    status = [
        "# 미국 GDPNow·장기금리 감시 상태",
        "",
        f"- 조회시각(KST): {now.isoformat(timespec='seconds')}",
        f"- GDPNow 최신 관측: {latest.date} / {latest.gdp:.2f}% SAAR",
        f"- 재고 기여도(CIPI): {latest.cipi:+.2f}%p",
        f"- 재고 제외 최종판매(자체 계산): {final_sales:.2f}%",
        f"- 신규 업데이트: {'예' if is_new else '아니오'}",
    ]
    if comparison_note:
        status.append("- 공식 발표 이력 검증: " + comparison_note)
    if is_baseline:
        status.append("- 기준선: 상태 파일이 비어 있어 현재 공식 최신값만 저장하고 과거 자료는 재송출하지 않음")
    if meta.get("headline"):
        try:
            official_headline = float(meta["headline"])
            status.append(f"- Atlanta Fed 본문 헤드라인: {official_headline:.1f}%")
            if abs(official_headline - latest.gdp) > 0.15:
                errors.append(
                    f"Atlanta Fed headline/workbook mismatch: commentary={official_headline:.1f}, workbook={latest.gdp:.2f}"
                )
        except ValueError:
            pass
    if treasury:
        status.append(
            f"- UST 10Y/30Y: {treasury['ust10'][1]:.2f}% / {treasury['ust30'][1]:.2f}% ({treasury['ust10'][0]})"
        )
    if errors:
        status += ["", "## 부분 확인 오류"] + [f"- {x}" for x in errors]
    (OUT / "gdpnow_long_rates_status.md").write_text(
        "\n".join(status) + "\n", encoding="utf-8"
    )

    alert_path = OUT / "gdpnow_long_rates_alert.html"
    if alert_path.exists():
        alert_path.unlink()
    if not is_new:
        return 0

    quarter = f"{meta.get('year', '')} {meta.get('quarter', '')}".strip() or "현재 분기"
    delta = latest.gdp - comparison_prev.gdp if comparison_prev else None
    inv_delta = latest.cipi - comparison_prev.cipi if comparison_prev else None
    final_prev = (comparison_prev.gdp - comparison_prev.cipi) if comparison_prev else None
    final_delta = final_sales - final_prev if final_prev is not None else None

    verdicts: list[str] = []
    if cipi_share is not None and cipi_share >= 40:
        verdicts.append(f"헤드라인 성장의 약 {cipi_share:.0f}%가 재고 기여라 4분기 되돌림 위험이 큼")
    elif cipi_share is not None and cipi_share <= -20:
        verdicts.append("재고가 성장률을 크게 깎아 헤드라인보다 최종수요가 강할 수 있음")
    if final_sales >= 2.5:
        verdicts.append(f"재고를 제외한 최종판매도 {final_sales:.1f}%로 약하지 않음")
    if private_final is not None and private_final >= 3.0:
        verdicts.append(f"민간소비+고정투자 기여 합계가 약 {private_final:.1f}%p로 국내 민간수요가 강함")
    if latest.net_exports is not None and latest.net_exports <= -1.0:
        verdicts.append(f"순수출이 {latest.net_exports:.2f}%p를 깎아 강한 내수 일부가 수입으로 빠지는 구조")
    if treasury and (treasury["ust10"][1] >= 4.75 or treasury["ust30"][1] >= 5.0):
        verdicts.append("장기금리가 높은 구간이라 성장 호조가 성장주의 할인율 부담으로도 작동")
    if not verdicts:
        verdicts.append("헤드라인보다 재고·최종수요·순수출 구성을 함께 봐야 하는 구간")

    lines = [
        "📊 <b>미국 GDPNow·장기금리 업데이트</b>",
        "",
        f"조회: {now.strftime('%Y-%m-%d %H:%M:%S KST')}",
        f"분기: {html.escape(quarter)}",
        f"업데이트: {html.escape(latest.date)} · {html.escape(latest.release or '공식 기여도 갱신')}",
        "",
        "<b>핵심 숫자</b>",
        f"• GDPNow: <b>{latest.gdp:.2f}% SAAR</b>"
        + (f" (직전 {comparison_prev.gdp:.2f}%, {delta:+.2f}%p)" if comparison_prev else ""),
        f"• 재고 기여도(CIPI): <b>{latest.cipi:+.2f}%p</b>"
        + (f" (직전 대비 {inv_delta:+.2f}%p)" if inv_delta is not None else ""),
        f"• 재고 제외 최종판매: <b>{final_sales:.2f}%</b> = GDP {latest.gdp:.2f} - CIPI {latest.cipi:.2f}"
        + (f" (직전 대비 {final_delta:+.2f}%p)" if final_delta is not None else ""),
    ]
    if cipi_share is not None:
        lines.append(f"• 재고가 헤드라인 성장에서 차지하는 비중: 약 <b>{cipi_share:.1f}%</b>")
    if latest.pce is not None:
        lines.append(f"• 민간소비 기여도: {latest.pce:+.2f}%p")
    if private_final is not None:
        lines.append(f"• 민간소비+고정투자 기여 합계(자체 계산): 약 {private_final:+.2f}%p")
    if latest.net_exports is not None:
        lines.append(f"• 순수출 기여도: {latest.net_exports:+.2f}%p")

    lines += ["", "<b>장기금리 확인</b>"]
    if treasury:
        lines.append(
            f"• 미국 10Y {treasury['ust10'][1]:.2f}% · 30Y {treasury['ust30'][1]:.2f}% (미 재무부 {treasury['ust10'][0]})"
        )
    else:
        lines.append("• 미국 10Y/30Y: 확인 불가")
    if real10:
        lines.append(f"• 미국 10Y 실질금리 {real10[1]:.2f}% (FRED {real10[0]})")
    if bei10:
        lines.append(f"• 미국 10Y 기대인플레이션 {bei10[1]:.2f}% (FRED {bei10[0]})")

    lines += ["", "<b>판정</b>"] + [f"• {html.escape(v)}" for v in verdicts]
    lines += [
        "",
        "<b>주의</b>",
        "• GDPNow는 Atlanta Fed의 실시간 모형 추정치이며 공식 FOMC 전망이 아님.",
        "• Final sales는 BEA 정의에 따라 GDP에서 민간재고 변화를 뺀 보조 계산.",
        "• 최대 반전 경로: 재고 축적이 실제 판매로 이어지지 않으면서 소비가 둔화하면 다음 분기 CIPI가 마이너스로 반전하고 장기금리도 빠르게 되돌릴 수 있음.",
    ]
    if comparison_note:
        lines.append("• " + html.escape(comparison_note))
    for gap in historical_gaps:
        if "gdp" in gap:
            private = [gap.get(k) for k in ("pce", "equipment", "ipp", "nonres", "residential")]
            detail = f"• 중간 공식 관측 {gap['date']}: GDPNow {gap['gdp']:.2f}%, 재고 {gap['cipi']:+.2f}%p, 재고 제외 {gap['gdp']-gap['cipi']:.2f}%"
            if all(v is not None for v in private):
                detail += f", 민간 최종수요 {sum(private):+.2f}%p"
            detail += " (당시 시장값·개별 발송 기록 미확인)"
            lines.append(html.escape(detail))
    if meta.get("next_update"):
        lines.append(f"• 다음 Atlanta Fed 업데이트: {html.escape(meta['next_update'])}")
    lines += [
        "",
        "<b>공식 출처</b>",
        f"• <a href=\"{html.escape(GDP_COMMENTARY, quote=True)}\">Atlanta Fed GDPNow</a>",
        f"• <a href=\"{html.escape(GDP_XLSX, quote=True)}\">Atlanta Fed 기여도 원자료</a>",
        f"• <a href=\"{html.escape(TREASURY_XML_BASE, quote=True)}\">미 재무부 국채금리</a>",
        "• <a href=\"https://fred.stlouisfed.org/series/DFII10\">FRED 10Y 실질금리</a>",
        "• <a href=\"https://fred.stlouisfed.org/series/T10YIE\">FRED 10Y 기대인플레이션</a>",
    ]
    alert_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
