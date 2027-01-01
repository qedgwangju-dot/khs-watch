#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import calendar
import hashlib
import json
import os
import pathlib
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from decimal import Decimal
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "data" / "crypto_liquidity_watch_state.json"
OUT_DIR = ROOT / "out"
PENDING_STATE = OUT_DIR / "crypto_liquidity_watch_pending_state.json"
ALERT_PATH = OUT_DIR / "crypto_liquidity_watch_telegram.txt"
STATUS_PATH = OUT_DIR / "crypto_liquidity_watch_status.md"
CHART_HISTORY_PATH = OUT_DIR / "crypto_etf_chart_history.json"

TREASURY_BUYBACK_XML = "https://home.treasury.gov/system/files/221/Tentative-Buyback-Schedule.xml"
TREASURY_BUYBACK_PAGE = "https://www.treasurydirect.gov/auctions/announcements-data-results/buy-backs/"
TREASURY_XML_BASE = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
TREASURY_RATES_URL = TREASURY_XML_BASE + "?data=daily_treasury_yield_curve&field_tdr_date_value"
TREASURY_NS = {
    "a": "http://www.w3.org/2005/Atom",
    "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
    "d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
}
FARSIDE_BTC_ETF_URL = "https://farside.co.uk/btc/"
FARSIDE_BTC_HISTORY_URL = "https://farside.co.uk/bitcoin-etf-flow-all-data/"
FUND_TICKERS = ("IBIT", "FBTC", "BITB", "ARKB", "BTCO", "EZBC", "BRRR", "HODL", "BTCW", "MSBT", "GBTC", "BTC")
# ARKB was renamed TBIT effective 2026-12-15; keep a stable historical series key.
ARKB_TBIT_RENAME_EFFECTIVE_DATE = dt.date(2026, 12, 15)
FUND_TICKER_HEADER_ALIASES = {"TBIT": "ARKB"}

UA = "Mozilla/5.0 (compatible; khs-watch/1.0; +https://github.com/qedgwangju-dot/khs-watch)"
KST = ZoneInfo("Asia/Seoul")


def fetch(url: str, timeout: int = 35) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {}
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def atomic_write(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def discard_chart_history() -> None:
    try:
        CHART_HISTORY_PATH.unlink(missing_ok=True)
    except OSError as exc:
        print(f"::warning::BTC ETF chart cleanup unavailable ({type(exc).__name__}); text alert continues")


def sha256_bytes(data: bytes) -> str:
    normalized = b"\n".join(line.strip() for line in data.replace(b"\r\n", b"\n").split(b"\n") if line.strip())
    return hashlib.sha256(normalized).hexdigest()


def parse_number(text: str) -> float | None:
    s = (text or "").strip().replace(",", "").replace("$", "")
    if not s or s in {"-", "—", "N/A", "n/a"}:
        return None
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1]
    m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    if not m:
        return None
    value = float(m.group(0))
    return -abs(value) if neg else value


def parse_date(text: str) -> dt.date | None:
    s = " ".join((text or "").split())
    for fmt in ("%m/%d/%Y", "%d %b %Y", "%d %B %Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def canonical_fund_ticker_header(cells: list[str]) -> list[str] | None:
    if len(cells) < len(FUND_TICKERS) + 2:
        return None
    source_tickers = [str(value).strip().upper() for value in cells[1:1 + len(FUND_TICKERS)]]
    if len(source_tickers) != len(FUND_TICKERS) or len(set(source_tickers)) != len(FUND_TICKERS):
        return None
    canonical = [FUND_TICKER_HEADER_ALIASES.get(value, value) for value in source_tickers]
    if len(set(canonical)) != len(FUND_TICKERS) or tuple(canonical) != FUND_TICKERS:
        return None
    return canonical


def fund_ticker_labels_for_date(day: dt.date) -> list[str]:
    return [
        "TBIT" if ticker == "ARKB" and day >= ARKB_TBIT_RENAME_EFFECTIVE_DATE else ticker
        for ticker in FUND_TICKERS
    ]


def _treasury_rows(period: str, today: dt.date, evidence: list[dict]) -> dict:
    """Read one Treasury par-yield Atom feed. Never drop a malformed observation."""
    url = TREASURY_RATES_URL + ("_month=" if len(period) == 6 else "=") + period
    record = {"url": url, "period": period}
    evidence.append(record)
    raw = fetch(url)
    record.update(sha256=hashlib.sha256(raw).hexdigest(), fetched_at_kst=dt.datetime.now(KST).isoformat(timespec="seconds"))
    root = ET.fromstring(raw)
    ns = TREASURY_NS
    if (root.tag != f"{{{ns['a']}}}feed"
            or root.findtext("a:title", namespaces=ns) != "DailyTreasuryYieldCurveRateData"
            or root.findtext("a:id", namespaces=ns) != TREASURY_XML_BASE + "-item?data=daily_treasury_yield_curve"
            or root.find("a:link[@rel='next']", ns) is not None):
        raise ValueError("Unexpected or paginated Treasury par yield curve feed")
    rows = {}
    for entry in root.findall("a:entry", ns):
        properties = entry.findall("a:content/m:properties", ns)
        if len(properties) != 1:
            raise ValueError("Invalid Treasury properties")
        values = []
        for field in ("NEW_DATE", "BC_10YEAR", "BC_30YEAR"):
            cells = properties[0].findall("d:" + field, ns)
            if (len(cells) != 1 or len(cells[0]) or not cells[0].text
                    or cells[0].get(f"{{{ns['m']}}}null", "false") != "false"):
                raise ValueError(f"Missing or ambiguous Treasury {field}")
            values.append(cells[0].text.strip())
        date_text, y10, y30 = values
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T00:00:00", date_text):
            raise ValueError("Invalid Treasury observation date")
        day = dt.date.fromisoformat(date_text[:10])
        if day in rows or day > today or day.weekday() >= 5 or not day.strftime("%Y%m").startswith(period):
            raise ValueError(f"Duplicate, future or out-of-period Treasury date {day}")
        if not all(re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]{1,2})?", value) for value in (y10, y30)):
            raise ValueError(f"Invalid Treasury yield on {day}")
        rows[day] = Decimal(y10), Decimal(y30)
    record.update(row_count=len(rows), latest_date=max(rows).isoformat() if rows else None)
    return rows


def treasury_rates(*, today: dt.date | None = None, evidence: list[dict] | None = None) -> dict:
    today = today or dt.datetime.now(ZoneInfo("America/New_York")).date()
    evidence = evidence if evidence is not None else []
    current_period_unavailable = False
    try:
        rows = _treasury_rows(str(today.year), today, evidence)
    except urllib.error.HTTPError as exc:
        # The new-year feed can return 404 before its first publication.
        # Require the same response from the monthly endpoint as well.
        # A 404 is recorded as unavailable, never as proof of no publication.
        if exc.code != 404 or (today.month, today.day) != (1, 1):
            raise
        evidence[-1].update(http_status=404, status="unavailable")
        try:
            _treasury_rows(today.strftime("%Y%m"), today, evidence)
        except urllib.error.HTTPError as monthly_exc:
            if monthly_exc.code != 404:
                raise
            evidence[-1].update(http_status=404, status="unavailable")
        else:
            raise ValueError("Treasury annual feed unavailable while monthly feed is available") from exc
        rows = {}
        current_period_unavailable = True
    if today.month == 1 and len(rows) < 6:
        rows.update(_treasury_rows(str(today.year - 1), today, evidence))
    days = sorted(rows)[-6:]
    if len(days) != 6:
        raise ValueError("Need six distinct Treasury observations")
    # A Friday observation may remain current through a Monday holiday and Tuesday morning.
    if any((end - start).days > 4 for start, end in zip(days, days[1:] + [today])):
        raise ValueError("Stale or discontinuous Treasury observations")
    # Check the current calendar month too, even before its first observation.
    for month in sorted({d.strftime("%Y%m") for d in days + [today]}):
        if current_period_unavailable and month == today.strftime("%Y%m"):
            continue  # The independent monthly 404 is already recorded above.
        monthly = _treasury_rows(month, today, evidence)
        if monthly != {d: row for d, row in rows.items() if d.strftime("%Y%m") == month}:
            raise ValueError(f"Treasury annual/monthly mismatch for {month}")
    latest, prev, prev5 = days[-1], days[-2], days[-6]
    return {
        "date": latest.isoformat(), "prev_date": prev.isoformat(), "prev5_date": prev5.isoformat(),
        "observation_dates": [d.isoformat() for d in days],
        "10y": float(rows[latest][0]), "30y": float(rows[latest][1]),
        "prev_10y": float(rows[prev][0]), "prev_30y": float(rows[prev][1]),
        "prev5_10y": float(rows[prev5][0]), "prev5_30y": float(rows[prev5][1]),
        "daily_10y_bp": float((rows[latest][0] - rows[prev][0]) * 100),
        "daily_30y_bp": float((rows[latest][1] - rows[prev][1]) * 100),
        "five_day_10y_bp": float((rows[latest][0] - rows[prev5][0]) * 100),
        "five_day_30y_bp": float((rows[latest][1] - rows[prev5][1]) * 100),
        **({"current_period_status": "annual_and_monthly_http_404"} if current_period_unavailable else {}),
    }


def months_before(date: dt.date, months: int) -> dt.date:
    number = date.year * 12 + date.month - 1 - months
    year, month_index = divmod(number, 12)
    month = month_index + 1
    return dt.date(year, month, min(date.day, calendar.monthrange(year, month)[1]))


def flow_direction(previous: float, current: float) -> str:
    if previous >= 0 > current:
        return "순유입→순유출 전환"
    if previous <= 0 < current:
        return "순유출→순유입 전환"
    if previous > 0 and current > 0:
        return "순유입 확대" if current > previous else "순유입 둔화" if current < previous else "유지"
    if previous < 0 and current < 0:
        return "순유출 축소" if current > previous else "순유출 확대" if current < previous else "유지"
    return "혼조"


# NYSE officially published full-day closures; never assume weekends alone.
# https://www.nyse.com/trade/hours-calendars
# Unlisted years fail closed until the exchange calendar is officially verified.
NYSE_HOLIDAYS = {
    2025: frozenset((
        "2025-01-01", "2025-01-20", "2025-02-17", "2025-04-18",
        "2025-05-26", "2025-06-19", "2025-07-04", "2025-09-01",
        "2025-11-27", "2025-12-25",
    )),
    2026: frozenset((
        "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03",
        "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07",
        "2026-11-26", "2026-12-25",
    )),
    2027: frozenset((
        "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26",
        "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06",
        "2027-11-25", "2027-12-24",
    )),
    2028: frozenset((
        "2028-01-17", "2028-02-21", "2028-04-14", "2028-05-29",
        "2028-06-19", "2028-07-04", "2028-09-04", "2028-11-23",
        "2028-12-25",
    )),
}


def expected_nyse_dates(start: dt.date, end: dt.date) -> list[dt.date] | None:
    if any(year not in NYSE_HOLIDAYS for year in range(start.year, end.year + 1)):
        return None
    excluded = {
        dt.date.fromisoformat(value)
        for year in range(start.year, end.year + 1)
        for value in NYSE_HOLIDAYS[year]
    }
    days: list[dt.date] = []
    day = start
    while day <= end:
        if day.weekday() < 5 and day not in excluded:
            days.append(day)
        day += dt.timedelta(days=1)
    return days


def calendar_period(rows: list[dict], start: dt.date, end: dt.date, minimum: int) -> dict:
    # A missing ordinary session invalidates a month sum even when there are
    # enough other observations to pass a naive '>= 12 trading days' check.
    selected = [
        row for row in rows
        if start <= row["date"] <= end and row["total_validated"]
        and row["status"] in ("partial", "complete")
    ]
    dates = sorted(row["date"] for row in selected)
    expected = expected_nyse_dates(start, end)
    if expected is None:
        valid = False
        missing_dates: list[dt.date] = []
        extra_dates: list[dt.date] = []
        issue = "NYSE 휴장일 공식 달력이 해당 연도에 검증되지 않음"
    else:
        missing_dates = sorted(set(expected) - set(dates))
        extra_dates = sorted(set(dates) - set(expected))
        valid = bool(len(dates) >= minimum and not missing_dates and not extra_dates)
        if missing_dates:
            issue = "원자료 누락 거래일: " + ", ".join(d.isoformat() for d in missing_dates[:6])
        elif extra_dates:
            issue = "비거래일 자료가 포함됨: " + ", ".join(d.isoformat() for d in extra_dates[:6])
        elif len(dates) < minimum:
            issue = "비교에 필요한 거래일 수 부족"
        else:
            issue = ""
    return {
        "valid": valid, "start": start.isoformat(), "end": end.isoformat(),
        "trading_days": len(selected),
        "expected_trading_days": len(expected) if expected is not None else None,
        "missing_trading_dates": [d.isoformat() for d in missing_dates],
        "unexpected_trading_dates": [d.isoformat() for d in extra_dates],
        "validation_issue": issue,
        "partial_days": sum(row["status"] == "partial" for row in selected),
        "partial_dates": [row["date"].isoformat() for row in selected if row["status"] == "partial"],
        "value_usd_m": round(sum(row["total"] for row in selected), 1) if valid else None,
    }


def calendar_windows(rows: list[dict], latest: dt.date) -> dict:
    result = {}
    for months, label, minimum in ((1, "1m", 12), (2, "2m", 25), (3, "3m", 40)):
        start = months_before(latest, months) + dt.timedelta(days=1)
        prev_end = start - dt.timedelta(days=1)
        prev_start = months_before(prev_end, months) + dt.timedelta(days=1)
        current = calendar_period(rows, start, latest, minimum)
        previous = calendar_period(rows, prev_start, prev_end, minimum)
        valid = current["valid"] and previous["valid"]
        current.update({
            "valid": valid,
            "prev_start": prev_start.isoformat(), "prev_end": prev_end.isoformat(),
            "prev_trading_days": previous["trading_days"],
            "prev_partial_days": previous["partial_days"],
            "prev_partial_dates": previous["partial_dates"],
            "prev_expected_trading_days": previous["expected_trading_days"],
            "prev_missing_trading_dates": previous["missing_trading_dates"],
            "validation_issue": current.get("validation_issue") or previous.get("validation_issue") or "",
            "prev_value_usd_m": previous["value_usd_m"] if valid else None,
            "change_usd_m": round(current["value_usd_m"] - previous["value_usd_m"], 1) if valid else None,
            "direction": flow_direction(previous["value_usd_m"], current["value_usd_m"]) if valid else "확인 불가",
            "status": "잠정" if (current["partial_days"] or previous["partial_days"]) else "집계완료(수정가능)",
            "avg_usd_m_per_session": round(current["value_usd_m"] / current["trading_days"], 1) if valid else None,
            "prev_avg_usd_m_per_session": round(previous["value_usd_m"] / previous["trading_days"], 1) if valid else None,
        })
        if not valid:
            current["value_usd_m"] = None
            current["status"] = "확인 불가"
        result[label] = current
    return result


def btc_etf_flow(chart_history_path: pathlib.Path | None = None) -> dict:
    # /btc/ carries the latest rolling rows; the all-data endpoint is required
    # for true 1/3-calendar-month and previous-period comparisons.
    html = fetch(FARSIDE_BTC_ETF_URL)
    history_error = ""
    try:
        historical_html = fetch(FARSIDE_BTC_HISTORY_URL)
    except Exception as exc:
        historical_html = None
        history_error = f"Farside historical source unavailable: {exc}"
    table_rows: list[tuple[str, list[str]]] = []
    history_row_count = 0
    for source, raw in (("live", html), ("all-data", historical_html)):
        if raw is None:
            continue
        soup = BeautifulSoup(raw.decode("utf-8", errors="replace"), "html.parser")
        original_rows = [
            [" ".join(td.get_text(" ", strip=True).split()) for td in tr.find_all(["td", "th"])]
            for tr in soup.find_all("tr")
        ]
        # The all-data source sometimes has malformed/unclosed <tr> tags:
        # one BeautifulSoup row can contain thousands of sequential cells.
        # Reconstruct exact date+12-funds+total records, never guess columns.
        page_rows = []
        for cells in original_rows:
            if len(cells) <= len(FUND_TICKERS) + 2:
                page_rows.append(cells)
                continue
            dates = [i for i, cell in enumerate(cells) if parse_date(cell) is not None]
            if not dates:
                page_rows.append(cells)
                continue
            if dates[0]:
                page_rows.append(cells[:dates[0]])
            for index, offset in enumerate(dates):
                boundary = dates[index + 1] if index + 1 < len(dates) else len(cells)
                record = cells[offset:offset + 14]
                if len(record) != 14 or (index + 1 < len(dates) and boundary != offset + 14):
                    raise RuntimeError(
                        f"Farside {source} historical record width invalid at {cells[offset]}"
                    )
                page_rows.append(record)
        header_verified = False
        normalized_page_rows = []
        for row in page_rows:
            canonical_header = canonical_fund_ticker_header(row)
            if canonical_header is not None:
                row = row.copy()
                row[1:1 + len(FUND_TICKERS)] = canonical_header
                header_verified = True
            normalized_page_rows.append(row)
        if not header_verified:
            raise RuntimeError(f"Farside {source} 12-ETF header not verified")
        page_rows = normalized_page_rows
        if source == "all-data":
            # Nested tables may repeat rows. Count unique dates for the guard.
            history_row_count = len({d for row in page_rows if row
                                     if (d := parse_date(row[0])) is not None})
        table_rows += [(source, cells) for cells in page_rows]
    # A layout change must never silently move totals between funds or treat
    # a missing fund report as a literal zero.
    header_matches = [
        cells for source, cells in table_rows
        if all(ticker in cells for ticker in FUND_TICKERS)
        and [cells.index(ticker) for ticker in FUND_TICKERS]
            == sorted(cells.index(ticker) for ticker in FUND_TICKERS)
    ]
    if not header_matches:
        raise RuntimeError("Farside BTC fund ticker header not verified; table layout may have changed")

    rows: list[dict] = []
    for source, cells in table_rows:
        if len(cells) < 3:
            continue
        d = parse_date(cells[0])
        if not d:
            continue

        fund_cells = cells[1:-1]
        if len(fund_cells) != len(FUND_TICKERS):
            raise RuntimeError(
                f"Farside BTC fund column drift on {d}: {len(fund_cells)} != {len(FUND_TICKERS)}"
            )
        normalized = [x.strip() for x in fund_cells]
        numeric_funds = [parse_number(x) for x in normalized if x not in {"", "-", "—"}]
        reported_count = sum(v is not None for v in numeric_funds)
        missing_count = sum(x in {"", "-", "—"} for x in normalized)
        if reported_count + missing_count != len(FUND_TICKERS):
            raise RuntimeError(f"Farside unknown BTC fund cell on {d}: {normalized}")
        chart_ticker_labels = fund_ticker_labels_for_date(d)
        missing_tickers = [
            ticker for ticker, value in zip(chart_ticker_labels, normalized)
            if value in {"", "-", "—"}
        ]
        total = parse_number(cells[-1])
        recomputed_total = round(sum(v for v in numeric_funds if v is not None), 1) if numeric_funds else None

        # Farside sometimes pre-fills a future date with a handful of "0.0"
        # values while most funds remain unreported. That is NOT a 0-flow day.
        all_reported_zero = (
            reported_count > 0
            and all(v is None or abs(float(v)) < 1e-12 for v in numeric_funds)
        )
        zero_only_partial_placeholder = (
            missing_count > 0
            and all_reported_zero
            and (total is None or abs(float(total)) < 1e-12)
        )
        if (reported_count == 0 and missing_count == len(normalized)) or zero_only_partial_placeholder:
            status = "pending"
            total = None
            total_gap = None
            total_validated = False
        else:
            status = "partial" if missing_count > 0 else "complete"
            total_gap = round(total - recomputed_total, 1) if total is not None and recomputed_total is not None else None
            total_validated = total_gap is not None and abs(total_gap) <= 0.6

        rows.append({
            "date": d,
            "total": total,
            "status": status,
            "reported_funds": reported_count,
            "missing_funds": missing_count,
            "missing_tickers": missing_tickers,
            "chart_ticker_labels": chart_ticker_labels,
            "zero_only_partial_placeholder": zero_only_partial_placeholder,
            "recomputed_total": recomputed_total,
            "total_gap": total_gap,
            "total_validated": total_validated,
            "source": source,
            "chart_source_cells": normalized + [cells[-1].strip()],
        })

    if not rows:
        raise RuntimeError("Farside BTC ETF flow rows could not be parsed")

    dedup: dict[dt.date, dict] = {}
    for row in rows:
        date = row["date"]
        existing = dedup.get(date)
        if existing is None:
            dedup[date] = row
            continue
        a, b = existing["reported_funds"], row["reported_funds"]
        if row["total_validated"] and not existing["total_validated"]:
            dedup[date] = row
        elif b > a:
            dedup[date] = row
        elif b == a and row["total_validated"] and existing["total_validated"]:
            if abs(row["total"] - existing["total"]) >= 0.1:
                raise RuntimeError(
                    f"Farside live/all-data disagreement on {date}: "
                    f"{existing['total']} vs {row['total']} (both {a}/12)"
                )
    rows = [dedup[d] for d in sorted(dedup)]
    source_latest = rows[-1]
    valid_rows = [
        x for x in rows
        if x["total"] is not None and x["status"] != "pending" and x.get("total_validated")
    ]
    if not valid_rows:
        raise RuntimeError("Farside has no validated BTC ETF flow rows")

    latest_valid = valid_rows[-1]
    prev_valid = valid_rows[-2] if len(valid_rows) >= 2 else latest_valid

    last5 = valid_rows[-5:]
    prev5 = valid_rows[-10:-5] if len(valid_rows) >= 10 else []
    last5_sum = round(sum(x["total"] for x in last5), 1)
    prev5_sum = round(sum(x["total"] for x in prev5), 1) if prev5 else None

    day_change = round(latest_valid["total"] - prev_valid["total"], 1)
    day_change_pct = (
        round(day_change / abs(prev_valid["total"]) * 100, 1)
        if prev_valid["total"] not in (None, 0)
        else None
    )
    five_day_compare_valid = len(last5) == 5 and len(prev5) == 5
    five_day_change = round(last5_sum - prev5_sum, 1) if five_day_compare_valid and prev5_sum is not None else None
    five_day_change_pct = (
        round(five_day_change / abs(prev5_sum) * 100, 1)
        if five_day_compare_valid and prev5_sum not in (None, 0) and last5_sum * prev5_sum > 0
        else None
    )
    five_day_direction = None
    if five_day_compare_valid and prev5_sum is not None:
        if prev5_sum < 0 < last5_sum:
            five_day_direction = "순유출→순유입 전환"
        elif prev5_sum > 0 > last5_sum:
            five_day_direction = "순유입→순유출 전환"
        elif last5_sum > prev5_sum:
            five_day_direction = "순자금흐름 개선"
        elif last5_sum < prev5_sum:
            five_day_direction = "순자금흐름 악화"
        else:
            five_day_direction = "변화 없음"

    if not history_error and history_row_count < 120:
        history_error = f"Farside historical source incomplete: {history_row_count} unique dates (<120)"
    windows = calendar_windows(valid_rows, latest_valid["date"])
    if history_error or history_row_count < 120:
        for window in windows.values():
            window.update({
                "valid": False, "value_usd_m": None, "prev_value_usd_m": None,
                "change_usd_m": None, "direction": "확인 불가",
                "status": "확인 불가",
                "avg_usd_m_per_session": None, "prev_avg_usd_m_per_session": None,
                "error": history_error or "1·2·3개월 계산에 필요한 과거 원자료 미확보",
            })

    # The chart uses the exact rows parsed in this collection, without a
    # second network request or adding historical rows to the durable state.
    # If month comparisons lack enough verified history, retain the latest
    # validated daily observations and mark those comparisons unavailable.
    if chart_history_path is not None and valid_rows:
        if windows["3m"].get("valid"):
            start = windows["3m"]["start"]
            chart_source_rows = [
                row for row in valid_rows
                if start <= row["date"].isoformat() <= latest_valid["date"].isoformat()
            ]
        else:
            chart_source_rows = valid_rows[-64:]
        chart_rows = [
            {"date": row["date"].isoformat(), "total_usd_m": row["total"],
             "source_cells": row["chart_source_cells"],
             "ticker_labels": row["chart_ticker_labels"]}
            for row in chart_source_rows
        ]
        try:
            atomic_write(chart_history_path, json.dumps({
                "source": "Farside Investors", "source_url": FARSIDE_BTC_HISTORY_URL,
                "run_id": os.getenv("GITHUB_RUN_ID", ""),
                "ticker_order": list(FUND_TICKERS), "rows": chart_rows,
            }, ensure_ascii=False, indent=2) + "\n")
        except Exception as exc:
            print(f"::warning::BTC ETF chart history unavailable ({type(exc).__name__}); text alert continues")

    return {
        "date": latest_valid["date"].isoformat(),
        "total_usd_m": latest_valid["total"],
        "status": latest_valid["status"],
        "reported_funds": latest_valid["reported_funds"],
        "missing_funds": latest_valid["missing_funds"],
        "missing_tickers": latest_valid["missing_tickers"],
        "prev_date": prev_valid["date"].isoformat(),
        "prev_total_usd_m": prev_valid["total"],
        "day_change_usd_m": day_change,
        "day_change_pct": day_change_pct,
        "source_latest_date": source_latest["date"].isoformat(),
        "source_latest_status": source_latest["status"],
        "pending_date": source_latest["date"].isoformat() if source_latest["status"] == "pending" else None,
        "latest_recomputed_total_usd_m": latest_valid.get("recomputed_total"),
        "latest_total_gap_usd_m": latest_valid.get("total_gap"),
        "latest_total_validated": latest_valid.get("total_validated"),
        "last5_usd_m": last5_sum,
        "last5_dates": [x["date"].isoformat() for x in last5],
        "last5_values_usd_m": [x["total"] for x in last5],
        "prev5_usd_m": prev5_sum,
        "prev5_dates": [x["date"].isoformat() for x in prev5],
        "prev5_values_usd_m": [x["total"] for x in prev5],
        "five_day_compare_valid": five_day_compare_valid,
        "five_day_change_usd_m": five_day_change,
        "five_day_change_pct": five_day_change_pct,
        "five_day_direction": five_day_direction,
        "windows": windows,
        "history_source": FARSIDE_BTC_HISTORY_URL,
        "history_row_count": history_row_count,
        "history_error": history_error,
    }


def buyback_schedule() -> dict:
    xml = fetch(TREASURY_BUYBACK_XML)
    text = xml.decode("utf-8", errors="replace")
    compact = " ".join(re.sub(r"<[^>]+>", " ", text).split())
    snippets = []
    for pattern in (r".{0,100}10.{0,12}20.{0,160}", r".{0,100}20.{0,12}30.{0,160}"):
        m = re.search(pattern, compact, flags=re.I)
        if m:
            snippets.append(m.group(0).strip())
    return {
        "sha256": sha256_bytes(xml),
        "bytes": len(xml),
        "long_bucket_summary": " | ".join(snippets)[:700],
    }


def signed_millions(value: float) -> str:
    sign = "+" if value > 0 else ""
    return f"{sign}{value:,.1f}백만달러"


def signed_pct(value: float | None) -> str:
    if value is None:
        return "비교 불가"
    sign = "+" if value > 0 else ""
    return f"{sign}{value:,.1f}%"


def _partial_snapshot(etf: dict, observed_at_kst: str) -> dict:
    reported = int(etf.get("reported_funds", 0) or 0)
    missing = int(etf.get("missing_funds", 0) or 0)
    return {
        "observed_at_kst": observed_at_kst,
        "total_usd_m": float(etf.get("total_usd_m", 0.0) or 0.0),
        "reported_funds": reported,
        "missing_funds": missing,
        "coverage": f"{reported}/{reported + missing}" if (reported + missing) else "",
    }


def _same_snapshot(a: dict, b: dict) -> bool:
    return (
        round(float(a.get("total_usd_m", 0.0) or 0.0), 1)
        == round(float(b.get("total_usd_m", 0.0) or 0.0), 1)
        and int(a.get("reported_funds", 0) or 0) == int(b.get("reported_funds", 0) or 0)
        and int(a.get("missing_funds", 0) or 0) == int(b.get("missing_funds", 0) or 0)
    )


def carry_partial_history(old_state: dict, etf: dict, observed_at_kst: str) -> dict:
    old_etf = old_state.get("btc_etf") or {}
    new_date = str(etf.get("date") or "")
    old_date = str(old_etf.get("date") or "")
    history: list[dict] = []

    if new_date and new_date == old_date:
        history = [
            x for x in (old_etf.get("provisional_history") or [])
            if isinstance(x, dict)
        ]
        if old_etf.get("status") == "partial":
            old_snapshot = _partial_snapshot(
                old_etf,
                str(old_state.get("updated_at_kst") or observed_at_kst),
            )
            if not history or not _same_snapshot(history[-1], old_snapshot):
                history.append(old_snapshot)

    if etf.get("status") == "partial":
        current_snapshot = _partial_snapshot(etf, observed_at_kst)
        if not history or not _same_snapshot(history[-1], current_snapshot):
            history.append(current_snapshot)

    etf["provisional_history"] = history[-12:]
    return etf


def reject_etf_source_regression(old_etf: dict, new_etf: dict) -> str | None:
    """Reject stale CDN snapshots without treating a report as an outflow change."""
    if not old_etf or not new_etf:
        return None
    old_date, new_date = str(old_etf.get("date") or ""), str(new_etf.get("date") or "")
    if old_date and (not new_date or new_date < old_date):
        return f"Farside stale trade date {new_date or 'missing'} < {old_date}"
    if old_date != new_date:
        return None
    old_count = int(old_etf.get("reported_funds", 0) or 0)
    new_count = int(new_etf.get("reported_funds", 0) or 0)
    if new_count < old_count:
        return f"Farside same-day coverage regression {new_count}/{len(FUND_TICKERS)} < {old_count}/{len(FUND_TICKERS)}"
    if old_etf.get("status") == "complete" and new_etf.get("status") != "complete":
        return "Farside complete-day snapshot regressed to partial"
    old_missing = set(old_etf.get("missing_tickers") or [])
    new_missing = set(new_etf.get("missing_tickers") or [])
    if old_missing and new_missing and not new_missing.issubset(old_missing):
        return f"Farside missing-fund set changed unexpectedly: {sorted(old_missing)} -> {sorted(new_missing)}"
    return None


def market_read(rates: dict, etf: dict) -> str:
    if rates.get("current_period_status"):
        return "종합판정 보류: 당해 연도 미 국채 원천 조회 실패"
    rate_date = rates.get("date")
    etf_date = etf.get("date")
    if not rate_date or not etf_date:
        return "종합판정 보류: 기준일 확인 불가"
    if rate_date != etf_date:
        return f"종합판정 보류: 기준일 불일치(미 국채 {rate_date} / BTC ETF {etf_date})"
    if etf.get("status") != "complete":
        return f"종합판정 보류: BTC ETF {etf_date} 집계 미완료"

    r10 = rates.get("daily_10y_bp", 0.0)
    r30 = rates.get("daily_30y_bp", 0.0)
    flow = etf.get("total_usd_m", 0.0)
    if r10 <= 0 and r30 <= 0 and flow > 0:
        return f"{rate_date} 기준 위험자산에 우호적: 장기금리 하락 + BTC ETF 순유입"
    if r10 >= 0 and r30 >= 0 and flow < 0:
        return f"{rate_date} 기준 위험자산에 불리: 장기금리 상승 + BTC ETF 순유출"
    return f"{rate_date} 기준 혼조: 금리와 ETF 자금흐름이 같은 방향이 아님"


def dated_values(obj: dict) -> dict[str, float]:
    result: dict[str, float] = {}
    for dates_key, values_key in (("prev5_dates", "prev5_values_usd_m"), ("last5_dates", "last5_values_usd_m")):
        for d, value in zip(obj.get(dates_key) or [], obj.get(values_key) or []):
            if d is not None and value is not None:
                result[str(d)] = float(value)
    return result


SOURCE_ERROR_LABELS = {
    "buyback": "미 재무부 바이백",
    "rates": "미 국채 금리",
    "btc_etf": "BTC ETF",
    "btc_etf_history": "BTC ETF 과거 이력",
}


def source_error_keys(state: dict) -> set[str]:
    return {
        str(error).split(":", 1)[0]
        for error in (state.get("errors") or [])
        if str(error).split(":", 1)[0] in SOURCE_ERROR_LABELS
    }


def operational_triggers(old: dict, new: dict, now_kst: str) -> list[str]:
    """Collect source transitions and gap notes. A gap alone is not a data alert."""
    triggers: list[str] = []
    old_errors = source_error_keys(old)
    new_errors = source_error_keys(new)
    for keys, heading in (
        (new_errors - old_errors, "원천자료 조회 이상"),
        (old_errors - new_errors, "원천자료 조회 복구"),
    ):
        if keys:
            sources = ", ".join(SOURCE_ERROR_LABELS[key] for key in sorted(keys))
            triggers.append(f"{heading}: {sources}")

    try:
        previous = dt.datetime.fromisoformat(str(old.get("updated_at_kst") or ""))
        current = dt.datetime.fromisoformat(now_kst)
        gap_seconds = (current - previous).total_seconds()
    except (TypeError, ValueError):
        gap_seconds = 0
    if gap_seconds >= 45 * 60:
        minutes = int(round(gap_seconds / 60))
        triggers.append(
            f"감시 실행 공백: 직전 조회 {previous.isoformat(timespec='seconds')} 이후 "
            f"{minutes}분 (설정 15분 간격)"
        )
    return triggers


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ALERT_PATH.unlink(missing_ok=True)
    discard_chart_history()

    old = load_state()
    now_kst = dt.datetime.now(KST).isoformat(timespec="seconds")
    errors: list[str] = []

    try:
        buyback = buyback_schedule()
    except Exception as e:
        errors.append(f"buyback: {e}")
        buyback = old.get("buyback") or {}

    rate_evidence: list[dict] = []
    old_rates = old.get("rates") or {}
    last_rate_date = old.get("last_verified_rate_date") or old_rates.get("date")
    rate_day = dt.datetime.fromisoformat(now_kst).astimezone(ZoneInfo("America/New_York")).date()
    try:
        rates = treasury_rates(today=rate_day, evidence=rate_evidence)
        if last_rate_date and rates["date"] < last_rate_date:
            raise ValueError(f"Treasury date regressed from {last_rate_date} to {rates['date']}")
        last_rate_date = rates["date"]
        if rates.get("current_period_status"):
            errors.append("rates: 당해 연도 연간·월간 원천 HTTP 404, 직전 연도 확인값만 표시")
    except Exception as e:
        errors.append(f"rates: {e}")
        # Keep the date watermark across outages, never old numbers as this poll's rates.
        rates = {}
    rates_url = TREASURY_RATES_URL + "=" + rates.get("date", rate_day.isoformat())[:4]
    rate_status = (f"{rates['10y']:.2f}% / {rates['30y']:.2f}% ({rates['date']})"
                   if rates else "조회·검증 실패로 확인 불가")
    if rates.get("current_period_status"):
        rate_status += " · 당해 연도 HTTP 404, 직전 연도 공식 확인값"

    try:
        etf = btc_etf_flow(chart_history_path=CHART_HISTORY_PATH)
        if etf.get("history_error"):
            errors.append(f"btc_etf_history: {etf['history_error']}")
        regression = reject_etf_source_regression(old.get("btc_etf") or {}, etf)
        if regression:
            discard_chart_history()
            errors.append(f"btc_etf: {regression}; prior validated snapshot retained")
            etf = old.get("btc_etf") or {}
    except Exception as e:
        discard_chart_history()
        errors.append(f"btc_etf: {e}")
        # A failed live fetch can prevent the history request from running.
        # Keep its previous failure until a successful history check proves recovery.
        errors.extend(
            str(error) for error in (old.get("errors") or [])
            if str(error).split(":", 1)[0] == "btc_etf_history"
        )
        etf = old.get("btc_etf") or {}

    etf = carry_partial_history(old, etf, now_kst)

    correction_pending = bool(old.get("correction_pending"))
    new_state = {
        "updated_at_kst": now_kst,
        "correction_pending": False,
        "buyback": buyback,
        "rates": rates,
        "last_verified_rate_date": last_rate_date,
        "treasury_rate_evidence": rate_evidence,
        "btc_etf": etf,
        "sources": {
            "treasury_buyback_xml": TREASURY_BUYBACK_XML,
            "treasury_buyback_page": TREASURY_BUYBACK_PAGE,
            "treasury_rates": rates_url,
            "farside_btc_etf": FARSIDE_BTC_ETF_URL,
            "farside_btc_etf_all": FARSIDE_BTC_HISTORY_URL,
        },
        "errors": errors,
    }
    atomic_write(PENDING_STATE, json.dumps(new_state, ensure_ascii=False, indent=2) + "\n")

    if not old:
        status = [
            "# 크립토 유동성 웹감시",
            "",
            "- 상태: 최초 기준값 저장 예정(텔레그램 미전송)",
            f"- 조회시각(KST): {now_kst}",
            f"- 미 국채 10Y/30Y: {rate_status}",
            f"- BTC 현물 ETF 최신/직전: {signed_millions(etf.get('total_usd_m', 0.0)) if etf else 'N/A'} / {signed_millions(etf.get('prev_total_usd_m', 0.0)) if etf else 'N/A'} ({etf.get('date', 'N/A') if etf else 'N/A'} / {etf.get('prev_date', 'N/A') if etf else 'N/A'})",
            f"- BTC ETF 최근5/이전5: {signed_millions(etf.get('last5_usd_m', 0.0)) if etf else 'N/A'} / {signed_millions(etf.get('prev5_usd_m', 0.0)) if etf and etf.get('prev5_usd_m') is not None else 'N/A'}",
            f"- 오류: {'; '.join(errors) if errors else '없음'}",
        ]
        atomic_write(STATUS_PATH, "\n".join(status) + "\n")
        return

    observations = operational_triggers(old, new_state, now_kst)
    gaps = [item for item in observations if item.startswith("감시 실행 공백:")]
    triggers = [item for item in observations if item not in gaps]
    if correction_pending:
        triggers.append(
            "BTC 현물 ETF 종합해석 정정: 10월 9일 기준 최근 5거래일은 "
            "순유입 둔화가 아니라 순유입→순유출 전환. "
            "미 국채는 10Y 상승·30Y 보합으로 구분"
        )

    old_buyback = old.get("buyback") or {}
    if buyback and old_buyback and buyback.get("sha256") != old_buyback.get("sha256"):
        triggers.append("미 재무부 공식 바이백 일정 XML 변경")

    if (rates and not rates.get("current_period_status") and old_rates and "rates" not in source_error_keys(old)
            and rates.get("date") != old_rates.get("date")
            and all(old_rates.get(key) is not None for key in ("date", "10y", "30y"))):
        d10 = (Decimal(str(rates["10y"])) - Decimal(str(old_rates["10y"]))) * 100
        d30 = (Decimal(str(rates["30y"])) - Decimal(str(old_rates["30y"]))) * 100
        if max(abs(d10), abs(d30)) >= 10.0:
            triggers.append(f"미 국채 장기금리 큰 변동: 10Y {d10:+.1f}bp / 30Y {d30:+.1f}bp")

    old_etf = old.get("btc_etf") or {}
    if etf and old_etf:
        old_date = old_etf.get("date")
        new_date = etf.get("date")
        pending_date = etf.get("pending_date")
        legacy_pending_zero = (
            pending_date
            and old_date == pending_date
            and float(old_etf.get("total_usd_m", 0.0) or 0.0) == 0.0
            and new_date != old_date
        )

        same_day_value_changed = (
            new_date == old_date
            and abs(
                etf.get("total_usd_m", 0.0)
                - old_etf.get("total_usd_m", etf.get("total_usd_m", 0.0))
            ) >= 0.1
        )
        partial_to_complete = (
            new_date == old_date
            and old_etf.get("status") == "partial"
            and etf.get("status") == "complete"
        )

        if new_date != old_date and not legacy_pending_zero:
            qualifier = "잠정 집계" if etf.get("status") == "partial" else "현재 전체 집계"
            triggers.append(
                f"BTC 현물 ETF 새 일간 자금흐름({qualifier}): "
                f"{signed_millions(etf.get('total_usd_m', 0.0))}"
            )
        elif partial_to_complete:
            history = etf.get("provisional_history") or []
            first_partial = history[0] if history else _partial_snapshot(
                old_etf, str(old.get("updated_at_kst") or now_kst)
            )
            last_partial = history[-1] if history else first_partial
            final_reported = int(etf.get("reported_funds", 0) or 0)
            final_missing = int(etf.get("missing_funds", 0) or 0)
            final_total = final_reported + final_missing
            first_cov = str(first_partial.get("coverage") or "")
            last_cov = str(last_partial.get("coverage") or "")
            final_cov = f"{final_reported}/{final_total}" if final_total else ""
            if same_day_value_changed:
                first_amount = float(first_partial.get("total_usd_m", 0.0) or 0.0)
                last_amount = float(last_partial.get("total_usd_m", 0.0) or 0.0)
                distinct_mid = abs(first_amount - last_amount) >= 0.1 or first_cov != last_cov
                middle = (
                    f"직전 잠정 {signed_millions(last_amount)}"
                    f"{f' ({last_cov})' if last_cov else ''} → "
                    if distinct_mid else ""
                )
                triggers.append(
                    "BTC 현물 ETF 보고 완료: "
                    f"최초 잠정 {signed_millions(first_amount)}"
                    f"{f' ({first_cov})' if first_cov else ''} → "
                    f"{middle}"
                    f"보고 합계 {signed_millions(etf.get('total_usd_m', 0.0))}"
                    f"{f' ({final_cov})' if final_cov else ''}"
                )
            else:
                triggers.append(
                    "BTC 현물 ETF 보고 완료(값 동일): "
                    f"직전 잠정 {signed_millions(float(last_partial.get('total_usd_m', 0.0) or 0.0))}"
                    f"{f' ({last_cov})' if last_cov else ''} → "
                    f"보고 합계 {signed_millions(etf.get('total_usd_m', 0.0))}"
                    f"{f' ({final_cov})' if final_cov else ''}"
                )
        elif same_day_value_changed:
            qualifier = "잠정 집계" if etf.get("status") == "partial" else "현재 집계"
            triggers.append(
                f"BTC 현물 ETF 당일 합계 수정({qualifier}): "
                f"{signed_millions(old_etf.get('total_usd_m', 0.0))} → "
                f"{signed_millions(etf.get('total_usd_m', 0.0))}"
            )

        # One-time upgrade notice is explicitly a new indicator, not a new
        # market-flow event. Revisions to older dates still affect monthly sums.
        old_windows = old_etf.get("windows") or {}
        new_windows = etf.get("windows") or {}
        if not old_windows and all((new_windows.get(key) or {}).get("valid") for key in ("1m", "3m")):
            if (new_windows.get("2m") or {}).get("valid"):
                triggers.append("BTC 현물 ETF 1·2·3개월 누적 지표 검증 완료(신규 표시)")
            else:
                triggers.append("BTC 현물 ETF 1개월·3개월 누적 지표 검증 완료(신규 표시)")
        elif "2m" not in old_windows and (new_windows.get("2m") or {}).get("valid"):
            triggers.append("BTC 현물 ETF 2개월 누적 지표 검증 완료(신규 표시)")
        elif new_date == old_date and not same_day_value_changed and not partial_to_complete:
            for key, amount in (("1m", 20.0), ("2m", 35.0), ("3m", 50.0)):
                old_window = old_windows.get(key) or {}
                new_window = new_windows.get(key) or {}
                if (old_window.get("valid") and new_window.get("valid")
                        and old_window.get("start") == new_window.get("start")):
                    before = float(old_window["value_usd_m"])
                    after = float(new_window["value_usd_m"])
                    if abs(after - before) >= amount or before * after < 0:
                        triggers.append(
                            f"BTC 현물 ETF {key.upper()} 과거 누적 재계산: "
                            f"{signed_millions(before)} → {signed_millions(after)}"
                        )

        old_values = dated_values(old_etf)
        new_values = dated_values(etf)
        revisions = []
        for d in sorted(set(old_values) & set(new_values)):
            # The current trading day's partial→final update is already reported
            # above. Only genuinely older dates belong in "과거 원자료 수정".
            if d == new_date:
                continue
            old_value = old_values[d]
            new_value = new_values[d]
            if abs(new_value - old_value) >= 0.1:
                revisions.append(f"{d} {signed_millions(old_value)} → {signed_millions(new_value)}")
        if revisions:
            triggers.append("BTC 현물 ETF 과거 원자료 수정: " + " / ".join(revisions))

        if new_date != old_date and old_etf.get("last5_usd_m") is not None and etf.get("last5_usd_m") is not None:
            d_last5 = round(etf.get("last5_usd_m") - old_etf.get("last5_usd_m"), 1)
            d_prev5 = (
                round(etf.get("prev5_usd_m") - old_etf.get("prev5_usd_m"), 1)
                if old_etf.get("prev5_usd_m") is not None and etf.get("prev5_usd_m") is not None
                else None
            )
            movement = (
                f"최근5 {signed_millions(old_etf.get('last5_usd_m', 0.0))} → {signed_millions(etf.get('last5_usd_m', 0.0))} ({signed_millions(d_last5)})"
            )
            if d_prev5 is not None:
                movement += (
                    f" / 이전5 {signed_millions(old_etf.get('prev5_usd_m', 0.0))} → {signed_millions(etf.get('prev5_usd_m', 0.0))} ({signed_millions(d_prev5)})"
                )
            triggers.append("BTC 현물 ETF 5거래일 구간 이동: " + movement)

    if triggers:
        lines = [
            "[크립토 유동성 변화 감지]",
            f"조회시각(KST): {now_kst}",
            "",
            *[f"• {x}" for x in triggers],
            *[f"• {x}" for x in gaps],
            "",
        ]
        if rates:
            lines += [
                f"미 국채 — 미 재무부 공식 수익률곡선 기준일 {rates.get('date', 'N/A')}",
                f"• 10Y {rates.get('10y', 0):.2f}% | 직전 공식일({rates.get('prev_date', 'N/A')}) 대비 {rates.get('daily_10y_bp', 0):+.1f}bp | 5거래일 {rates.get('five_day_10y_bp', 0):+.1f}bp",
                f"• 30Y {rates.get('30y', 0):.2f}% | 직전 공식일({rates.get('prev_date', 'N/A')}) 대비 {rates.get('daily_30y_bp', 0):+.1f}bp | 5거래일 {rates.get('five_day_30y_bp', 0):+.1f}bp",
                "※ 미 재무부 일일 수익률은 장중 실시간 시세가 아니라 약 3:30 PM ET 시장 호가를 바탕으로 산출되는 공식 일일값",
                "",
            ]
            if rates.get("current_period_status"):
                lines += ["※ 당해 연도 연간·월간 원천 HTTP 404. 위 값은 직전 연도 공식 원천 확인값이며 종합판정은 보류합니다.", ""]
        else:
            lines += ["미 국채 — 이번 조회 검증 실패로 금리 및 종합판정 보류", ""]
        if etf:
            etf_status = "잠정 집계" if etf.get("status") == "partial" else "현재 집계 완료(추후 수정 가능)"
            lines += [
                f"BTC 현물 ETF — Farside 기준 최신 유효일 {etf.get('date')}",
                f"• 최신: {etf.get('date')} {signed_millions(etf.get('total_usd_m', 0.0))} ({etf_status}, 개별 ETF 합계 재검산 {'일치' if etf.get('latest_total_validated') else '불일치'})",
                f"• 직전: {etf.get('prev_date')} {signed_millions(etf.get('prev_total_usd_m', 0.0))}",
                f"• 전일 대비: {signed_millions(etf.get('day_change_usd_m', 0.0))} ({signed_pct(etf.get('day_change_pct'))})",
            ]
            if etf.get("five_day_compare_valid"):
                last5_dates = etf.get("last5_dates") or []
                prev5_dates = etf.get("prev5_dates") or []
                last5_range = f"{last5_dates[0]}~{last5_dates[-1]}" if len(last5_dates) == 5 else "기간 확인 불가"
                prev5_range = f"{prev5_dates[0]}~{prev5_dates[-1]}" if len(prev5_dates) == 5 else "기간 확인 불가"
                direction = etf.get("five_day_direction") or "판정 불가"
                lines += [
                    f"• 최근 5거래일({last5_range}): {signed_millions(etf.get('last5_usd_m', 0.0))}",
                    f"• 이전 5거래일({prev5_range}): {signed_millions(etf.get('prev5_usd_m', 0.0))}",
                    f"• 5거래일 구간 대비: {signed_millions(etf.get('five_day_change_usd_m', 0.0))} | {direction}",
                ]
                if etf.get("five_day_change_pct") is not None:
                    lines += [f"• 5거래일 변화율: {signed_pct(etf.get('five_day_change_pct'))}"]
                elif etf.get("prev5_usd_m", 0.0) * etf.get("last5_usd_m", 0.0) < 0:
                    lines += ["• 5거래일 변화율: 부호 전환 구간이라 % 비교하지 않음"]
            else:
                lines += ["• 5거래일 구간 대비: 검증된 10개 거래일이 확보될 때까지 계산 보류"]
            # Rolling 1M/2M/3M are literal calendar-month windows, not assumed session counts.
            for label in ("1m", "2m", "3m"):
                item = ((etf.get("windows") or {}).get(label) or {})
                if item.get("valid"):
                    lines.append(
                        f"• 최근 {label.upper()} 달력기간({item['start']}~{item['end']}, "
                        f"{item['trading_days']}거래일): {signed_millions(item['value_usd_m'])} "
                        f"({item['status']}, 미보고 거래일 {item['partial_days']}일)"
                    )
                    lines.append(
                        f"• 직전 {label.upper()} 달력기간({item['prev_start']}~{item['prev_end']}, "
                        f"{item['prev_trading_days']}거래일): {signed_millions(item['prev_value_usd_m'])} "
                        f"| 차이 {signed_millions(item['change_usd_m'])} · {item['direction']}"
                    )
                else:
                    lines.append(f"• {label.upper()} 누적: 원자료 미확보 · 계산 보류")
            if etf.get("pending_date"):
                lines += [f"※ {etf.get('pending_date')}: 전 ETF 미보고(-) → 0.0으로 간주하지 않고 미집계 처리"]
            lines += [""]
        if rates and etf and "btc_etf" not in source_error_keys(new_state):
            lines += [f"판단: {market_read(rates, etf)}"]
        lines += [
            "",
            "공식·데이터 원천:",
            f'• 미 재무부 바이백: <a href="{TREASURY_BUYBACK_PAGE}">원문</a>',
            f'• 미 국채 금리: <a href="{rates_url.replace("&", "&amp;")}">원문</a>',
            f'• BTC 현물 ETF: <a href="{FARSIDE_BTC_ETF_URL}">원문</a>',
            "",
            "※ CLARITY Act는 기존 별도 공식 웹감시가 계속 담당합니다.",
        ]
        atomic_write(ALERT_PATH, "\n".join(lines).strip() + "\n")

    status = [
        "# 크립토 유동성 웹감시",
        "",
        f"- 조회시각(KST): {now_kst}",
        f"- 알림 트리거: {len(triggers)}개",
        *[f"- {x}" for x in gaps],
        f"- 바이백 XML 변경: {'예' if (buyback and old_buyback and buyback.get('sha256') != old_buyback.get('sha256')) else '아니오'}",
        f"- 미 국채 10Y/30Y: {rate_status}",
        f"- BTC 현물 ETF: {signed_millions(etf.get('total_usd_m', 0.0)) if etf else 'N/A'} ({etf.get('date', 'N/A') if etf else 'N/A'})",
        f"- ETF 1M: {((etf.get('windows') or {}).get('1m') or {}).get('value_usd_m', 'unavailable')} (status: {((etf.get('windows') or {}).get('1m') or {}).get('status', 'unknown')})",
        f"- ETF 2M: {((etf.get('windows') or {}).get('2m') or {}).get('value_usd_m', 'unavailable')} (status: {((etf.get('windows') or {}).get('2m') or {}).get('status', 'unknown')})",
        f"- ETF 3M: {((etf.get('windows') or {}).get('3m') or {}).get('value_usd_m', 'unavailable')} (status: {((etf.get('windows') or {}).get('3m') or {}).get('status', 'unknown')})",
        f"- ETF history: {etf.get('history_row_count', 0)} rows; {etf.get('history_error') or 'OK'}",
        f"- 오류: {'; '.join(errors) if errors else '없음'}",
    ]
    atomic_write(STATUS_PATH, "\n".join(status) + "\n")


if __name__ == "__main__":
    main()
