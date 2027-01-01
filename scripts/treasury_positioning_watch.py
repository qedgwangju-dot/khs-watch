#!/usr/bin/env python3
import datetime as dt
import html
import json
import math
import os
import pathlib
import re
from statistics import median
import urllib.parse
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from global_rates_watch import (
    _curve_points, _fetch_ust_curve_records, fetch_ust_curve_with_history,
)
from market_time_windows import format_monthly_rate_line, select_monthly_anchors
from us_positioning_fx import collect_fx

KST = ZoneInfo("Asia/Seoul")
NY = ZoneInfo("America/New_York")
ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE = ROOT / "data" / "treasury_positioning_state.json"
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)
STATE.parent.mkdir(exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

CFTC_URL = "https://publicreporting.cftc.gov/resource/gpe5-46if.json"
CFTC_HTML_URL = "https://www.cftc.gov/dea/futures/financial_lf.htm"
H10_URL = "https://www.federalreserve.gov/releases/h10/current/default.htm"
OFR_URL = "https://data.financialresearch.gov/v1/series/full"
OFR_TIMESERIES_URL = "https://data.financialresearch.gov/v1/series/timeseries"
NYFED_SOFR_URL = "https://markets.newyorkfed.org/api/rates/secured/sofr/last/10.json"
NYFED_TGCR_URL = "https://markets.newyorkfed.org/api/rates/secured/tgcr/last/10.json"

CONTRACTS = {
    "2년": {"code": "042601", "name": "UST 2Y NOTE"},
    "5년": {"code": "044601", "name": "UST 5Y NOTE"},
    "10년": {"code": "043602", "name": "UST 10Y NOTE"},
    "30년": {"code": "020601", "name": "UST BOND"},
    "초장기(UB)": {"code": "020604", "name": "ULTRA UST BOND"},
}
# TFF 초장기(UB) 결과는 별도 표시하고, 기존 2·5·10·30년 종합 판정의
# 모집단·임계값은 종전과 동일하게 유지한다.
CORE_CONTRACTS = ("2년", "5년", "10년", "30년")
CME_CTD_EDUCATION_URL = "https://www.cmegroup.com/articles/2023/navigating-higher-yields-the-role-of-treasury-futures-in-todays-market.html"
CME_CTD_ANALYTICS_URL = "https://www.cmegroup.com/tools-information/quikstrike/quikstrike-treasury-analytics-user-guide.html"


def load_state():
    if not STATE.exists():
        return {}
    try:
        state=json.loads(STATE.read_text(encoding="utf-8"))
        if not isinstance(state,dict):
            raise ValueError("state is not an object")
        return state
    except Exception as exc:
        raise RuntimeError("Treasury positioning state unreadable; do not reset or resend") from exc


def save_state(state):
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def num(v):
    try:
        return float(v)
    except Exception:
        return 0.0


def _observed_contract_count(value, *, signed=False):
    """Keep missing contract fields distinct from an observed zero."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        n = float(value)
        if (not signed and n < 0) or not n.is_integer() or not math.isfinite(n):
            return None
        return int(n)
    except (TypeError, ValueError, OverflowError):
        return None


def parse_h10_usdkrw(document):
    """Read the most recent published Korean won observation in the H.10 table."""
    soup = BeautifulSoup(document, "html.parser")
    release = re.search(r"Release Date:\s+(\w+\s+\d{1,2},\s+\d{4})", soup.get_text(" ", strip=True))
    if not release:
        raise ValueError("H.10 release date missing")
    released = dt.datetime.strptime(release.group(1), "%B %d, %Y").date()
    matches = []
    for table in soup.find_all("table"):
        table_rows = table.find_all("tr")
        if not table_rows:
            continue
        headers = [cell.get_text(" ", strip=True) for cell in table_rows[0].find_all(["th", "td"])]
        for tr in table_rows[1:]:
            cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
            if len(cells) != len(headers) or len(cells) < 3 or cells[0].upper() != "SOUTH KOREA" or cells[1].upper() != "WON":
                continue
            for label, raw in zip(headers[2:], cells[2:]):
                try:
                    value = float(raw.replace(",", ""))
                    day = dt.datetime.strptime(f"{label.replace('.', '')} {released.year}", "%b %d %Y").date()
                    if day > released:
                        day = day.replace(year=day.year - 1)
                    if value > 0 and math.isfinite(value) and 0 <= (released - day).days <= 14:
                        matches.append((day, value))
                except (TypeError, ValueError):
                    continue
    if not matches:
        raise ValueError("H.10 Korean won observation missing")
    day, value = max(matches, key=lambda x: x[0])
    return {"date":day.isoformat(), "release_date":released.isoformat(),
            "krw_per_usd":value, "source":H10_URL}


def get_h10_usdkrw():
    response = requests.get(H10_URL, headers=HEADERS, timeout=(8, 25))
    response.raise_for_status()
    return parse_h10_usdkrw(response.content)


def _ints(text):
    return [int(x.replace(",", "")) for x in re.findall(r"[-+]?\d[\d,]*", text or "")]


def ensure_recent_date(label, raw_date, max_days):
    try:
        d = dt.date.fromisoformat(str(raw_date)[:10])
    except Exception as exc:
        raise RuntimeError(f"{label} date invalid: {raw_date}") from exc
    age = (dt.datetime.now(KST).date() - d).days
    if age < 0 or age > max_days:
        raise RuntimeError(f"{label} stale: {raw_date} ({age} days)")
    return age


def fetch_positioning_ust_curve_with_history(now_kst=None):
    """Use the last published Treasury year before the first new-year row.

    Treasury's XML endpoint returns HTTP 404 for a year with no observations.
    Restrict fallback to the first week of January. The caller still checks
    the latest observation's freshness before any report or send.
    """
    today = (now_kst or dt.datetime.now(KST)).astimezone(KST).date()
    try:
        return fetch_ust_curve_with_history()
    except urllib.error.HTTPError as exc:
        if exc.code != 404 or today.month != 1 or today.day > 7:
            raise
        records = _fetch_ust_curve_records(today.year - 1, "daily_treasury_yield_curve")
        if not records:
            raise RuntimeError("Prior-year Treasury observations unavailable") from exc
        print(f"treasury_new_year_fallback=true source_year={today.year - 1}")
        return _curve_points(records[-1]), records, {}


def _nth_weekday(year, month, weekday, nth):
    first = dt.date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + dt.timedelta(days=offset + 7 * (nth - 1))


def _last_weekday(year, month, weekday):
    next_month = dt.date(year + 1, 1, 1) if month == 12 else dt.date(year, month + 1, 1)
    last = next_month - dt.timedelta(days=1)
    return last - dt.timedelta(days=(last.weekday() - weekday) % 7)


def _sunday_observed(year, month, day):
    target = dt.date(year, month, day)
    return target + dt.timedelta(days=1) if target.weekday() == 6 else target


def nyfed_closed(date):
    """NY Fed bank closure calendar, not the NYSE equity trading calendar.

    NY Fed observes Sunday fixed-date holidays on Monday. A Saturday federal
    holiday is not automatically a Friday bank closure; do not silently
    invent an extra SOFR holiday.
    """
    if date.weekday() >= 5:
        return True
    y = date.year
    dates = {
        _sunday_observed(y, 1, 1),
        _nth_weekday(y, 1, 0, 3),
        _nth_weekday(y, 2, 0, 3),
        _last_weekday(y, 5, 0),
        _sunday_observed(y, 6, 19),
        _sunday_observed(y, 7, 4),
        _nth_weekday(y, 9, 0, 1),
        _nth_weekday(y, 10, 0, 2),
        _sunday_observed(y, 11, 11),
        _nth_weekday(y, 11, 3, 4),
        _sunday_observed(y, 12, 25),
    }
    return date in dates


def completed_publication_days(raw_date, publish_hour, now_ny=None):
    """Count only days whose official rate publication deadline has passed.

    SOFR/TGCR are published around 8am ET; OFR repo data around 3pm ET.
    Holidays and weekends are not counted as missing publication days.
    """
    now = now_ny or dt.datetime.now(NY)
    if now.tzinfo is None:
        raise RuntimeError("NY-aware timestamp required for funding freshness")
    today = now.astimezone(NY).date()
    try:
        observed = dt.date.fromisoformat(str(raw_date)[:10])
    except Exception as exc:
        raise RuntimeError(f"Funding observation date invalid: {raw_date}") from exc
    if observed > today:
        raise RuntimeError(f"Funding observation future-dated: {raw_date}")
    lag = 0
    day = observed + dt.timedelta(days=1)
    while day <= today:
        if not nyfed_closed(day) and (
            day < today or (now.astimezone(NY).hour, now.astimezone(NY).minute) >= (publish_hour, 15)
        ):
            lag += 1
        day += dt.timedelta(days=1)
    return lag


def ensure_recent_funding_date(label, raw_date, publish_hour, max_lag, now_ny=None):
    lag = completed_publication_days(raw_date, publish_hour, now_ny=now_ny)
    if lag > max_lag:
        raise RuntimeError(
            f"{label} publication lag: {raw_date} ({lag} NY Fed business "
            f"publication days; permitted {max_lag}; {publish_hour}:00 ET release)"
        )
    return lag


def nyfed_rate(url, expected_type):
    r = requests.get(url, headers=HEADERS, timeout=(8, 30))
    r.raise_for_status()
    rows = (r.json() or {}).get("refRates") or []
    rows = [x for x in rows if str(x.get("type") or "").upper() == expected_type.upper()]
    if not rows:
        raise RuntimeError(f"NY Fed {expected_type} data unavailable")
    rows.sort(key=lambda x: str(x.get("effectiveDate") or ""))
    row = rows[-1]
    return {
        "date": str(row.get("effectiveDate") or "")[:10],
        "rate": float(row.get("percentRate")),
        "revision": str(row.get("revisionIndicator") or ""),
        "source": url,
    }


def get_cftc_official_html():
    r = requests.get(CFTC_HTML_URL, headers=HEADERS, timeout=(8, 45))
    r.raise_for_status()
    plain = BeautifulSoup(r.text, "html.parser").get_text("\n")
    report_m = re.search(
        r"Traders in Financial Futures\s*-\s*Futures Only Positions as of\s+([A-Za-z]+\s+\d{1,2},\s+20\d{2})",
        plain,
        re.I,
    )
    if not report_m:
        raise RuntimeError("CFTC official HTML report date unavailable")
    report_date = dt.datetime.strptime(report_m.group(1), "%B %d, %Y").date().isoformat()

    out = {}
    for label, meta in CONTRACTS.items():
        # Classic 'UST BOND' must not match the substring inside 'ULTRA UST BOND'.
        # Anchor the full exchange contract name at the start of its own line.
        pattern = r"(?m)^\s*" + re.escape(meta["name"]) + r"\s*-\s*CHICAGO BOARD OF TRADE\b"
        m = re.search(pattern, plain, re.I)
        if not m:
            raise RuntimeError(f"CFTC official HTML contract missing: {label}")
        block = plain[m.start():m.start() + 4500]
        oi_m = re.search(r"Open Interest is\s*([\d,]+)", block, re.I)
        pos_m = re.search(r"Positions\s+([\s\S]*?)\s+Changes from:", block, re.I)
        if not oi_m or not pos_m:
            raise RuntimeError(f"CFTC official HTML fields missing: {label}")
        vals = _ints(pos_m.group(1))
        if len(vals) < 14:
            raise RuntimeError(f"CFTC official HTML positions parse failed: {label}")
        out[label] = {
            "oi": int(oi_m.group(1).replace(",", "")),
            "long": vals[6],
            "short": vals[7],
        }
    return report_date, out


def validate_cftc_crosscheck(latest, rows, html_latest, html_rows):
    if html_latest != latest:
        raise RuntimeError(f"CFTC source date mismatch: API={latest}, HTML={html_latest}")
    for label in CONTRACTS:
        a = rows[label]
        b = html_rows.get(label) or {}
        for key in ("oi", "long", "short"):
            if int(round(float(a.get(key) or 0))) != int(b.get(key) or 0):
                raise RuntimeError(
                    f"CFTC source mismatch {label} {key}: API={a.get(key)} HTML={b.get(key)}"
                )
    return True


def select_week_reference(points):
    if len(points) < 2:
        raise RuntimeError("weekly comparison history insufficient")
    latest_date, latest_value = points[-1]
    target = dt.date.fromisoformat(latest_date) - dt.timedelta(days=7)
    eligible = [(d, v) for d, v in points[:-1] if dt.date.fromisoformat(d) <= target]
    if not eligible:
        raise RuntimeError("weekly comparison anchor unavailable")
    old_date, old_value = eligible[-1]
    return latest_date, latest_value, old_date, old_value


def cftc_weekly_anchor(date, history):
    """Find an actual observation near seven days earlier, including holidays.

    CFTC now publishes twice a week. The preceding *report* can be only two
    days old, so it cannot serve as a weekly comparison. Never interpolate.
    """
    day = dt.date.fromisoformat(date)
    candidates = []
    for row in history:
        if None in (row.get("long"), row.get("short"), row.get("net")):
            continue
        gap = (day - dt.date.fromisoformat(row["date"])).days
        if 5 <= gap <= 10:
            candidates.append((abs(gap - 7), gap < 7, row))
    if not candidates:
        return None
    return min(candidates, key=lambda x: (x[0], x[1]))[2]


def cftc_position_delta(current, anchor):
    long_change = current["long"] - anchor["long"]
    short_change = current["short"] - anchor["short"]
    return {"long_change": long_change, "short_change": short_change,
            "net_change": long_change - short_change}


def _weekly_comparison(current, prior):
    """Compare weekly changes, using at most one observation per calendar week.

    The pre-transition history is Tuesday-based. Select the observation closest
    to the current weekday in each week and calculate from actual positions.
    """
    day = dt.date.fromisoformat(current["date"])
    week_start = day - dt.timedelta(days=day.weekday())
    weeks = {}
    for row in prior:
        if None in (row.get("long"), row.get("short"), row.get("net")):
            continue
        row_day = dt.date.fromisoformat(row["date"])
        monday = row_day - dt.timedelta(days=row_day.weekday())
        if monday >= week_start:
            continue
        rank = (abs(row_day.weekday() - day.weekday()), -row_day.toordinal())
        if monday not in weeks or rank < weeks[monday][0]:
            weeks[monday] = (rank, row)
    sample = []
    for monday in sorted(weeks, reverse=True):
        row = weeks[monday][1]
        anchor = cftc_weekly_anchor(row["date"], prior)
        if anchor is not None:
            sample.append((row["date"], cftc_position_delta(row, anchor)))
        if len(sample) >= 156:
            break
    if len(sample) < 52:
        return {"sample_n": len(sample), "metrics": {}}
    observed = cftc_position_delta(current, cftc_weekly_anchor(current["date"], prior))
    metrics = {}
    for key in ("net_change", "long_change", "short_change"):
        values = [abs(delta[key]) for _, delta in sample]
        metrics[key] = {
            "median_contracts": median(values),
            "percentile": 100 * sum(value <= abs(observed[key]) for value in values) / len(values),
        }
    return {"sample_n": len(sample), "from": sample[-1][0],
            "through": sample[0][0], "metrics": metrics}


def get_cftc_positions():
    codes = {meta["code"] for meta in CONTRACTS.values()}
    code_filter = ",".join(f"'{code}'" for code in sorted(codes))
    fields = (
        "report_date_as_yyyy_mm_dd", "cftc_contract_market_code", "lev_money_positions_long",
        "lev_money_positions_short", "open_interest_all", "change_in_lev_money_long",
        "change_in_lev_money_short", "pct_of_oi_lev_money_long", "pct_of_oi_lev_money_short",
    )
    r = requests.get(
        CFTC_URL,
        params={"$where": f"cftc_contract_market_code in ({code_filter})",
                "$select": ",".join(fields), "$limit": 850,
                "$order": "report_date_as_yyyy_mm_dd DESC, cftc_contract_market_code"},
        headers=HEADERS,
        timeout=(8, 45),
    )
    r.raise_for_status()
    rows = r.json()
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("CFTC TFF data unavailable")

    by_code = {code: {} for code in codes}
    for row in rows:
        code = str(row.get("cftc_contract_market_code") or "")
        if code not in by_code:
            continue
        date = str(row.get("report_date_as_yyyy_mm_dd") or "")[:10]
        try:
            date = dt.date.fromisoformat(date).isoformat()
        except ValueError:
            continue
        long_pos = _observed_contract_count(row.get("lev_money_positions_long"))
        short_pos = _observed_contract_count(row.get("lev_money_positions_short"))
        oi = _observed_contract_count(row.get("open_interest_all"))
        net = None if long_pos is None or short_pos is None else long_pos - short_pos
        long_change = _observed_contract_count(row.get("change_in_lev_money_long"), signed=True)
        short_change = _observed_contract_count(row.get("change_in_lev_money_short"), signed=True)
        item = {
            "date": date,
            "long": long_pos, "short": short_pos, "oi": oi,
            "net": net,
            "net_oi_pct": net / oi * 100 if oi and net is not None else None,
            "long_change": long_change, "short_change": short_change,
            "net_change": None if None in (long_change, short_change) else long_change - short_change,
            "reported_long_oi_pct": row.get("pct_of_oi_lev_money_long"),
            "reported_short_oi_pct": row.get("pct_of_oi_lev_money_short"),
        }
        existing = by_code[code].get(date)
        if existing is not None and existing != item:
            raise RuntimeError(f"CFTC conflicting rows: contract {code}, date {date}")
        by_code[code][date] = item

    common_dates = sorted(set.intersection(*(set(x) for x in by_code.values())), reverse=True)
    if len(common_dates) < 2:
        raise RuntimeError("CFTC common report dates insufficient")
    latest, prev = common_dates[0], common_dates[1]

    result = {}
    for label, meta in CONTRACTS.items():
        vals = by_code[meta["code"]]
        cur, old = vals[latest], vals[prev]
        if None in (cur["net"], old["net"]) or not cur["oi"] or not old["oi"]:
            raise RuntimeError(f"CFTC position fields unavailable: {label}")
        change = (cur["long"] - old["long"], cur["short"] - old["short"])
        if change != (cur["long_change"], cur["short_change"]):
            raise RuntimeError(f"CFTC published previous-report changes differ from position rows: {label}")
        for direction in ("long", "short"):
            ratio = float(cur[f"reported_{direction}_oi_pct"])
            if abs(cur[direction] / cur["oi"] * 100 - ratio) > 0.050001:
                raise RuntimeError(f"CFTC published {direction} OI share mismatch: {label}")
        prior = [row for date, row in sorted(vals.items(), reverse=True) if date < latest]
        anchor = cftc_weekly_anchor(latest, prior)
        if anchor is None:
            raise RuntimeError(f"CFTC weekly comparison unavailable: {label}")
        result[label] = {
            **cur,
            "published_previous_report_changes": {
                key: cur[key] for key in ("long_change", "short_change", "net_change")
            },
            "previous_report_date": prev,
            "weekly_comparison_date": anchor["date"],
            "weekly_comparison_days": (dt.date.fromisoformat(latest) - dt.date.fromisoformat(anchor["date"])).days,
            **cftc_position_delta(cur, anchor),
            "previous_net": anchor["net"],
            "weekly_comparison": _weekly_comparison(cur, prior),
            "trend_history": [
                {"date": date, "net": item["net"]}
                for date, item in sorted(vals.items())
                if dt.date.fromisoformat(latest) - dt.timedelta(days=91) <= dt.date.fromisoformat(date) <= dt.date.fromisoformat(latest)
            ],
        }

    ensure_recent_date("CFTC", latest, 10)
    html_latest, html_rows = get_cftc_official_html()
    validate_cftc_crosscheck(latest, result, html_latest, html_rows)
    comparison_dates = {row["weekly_comparison_date"] for row in result.values()}
    if len(comparison_dates) != 1:
        raise RuntimeError("CFTC weekly comparison dates differ across contracts")
    return latest, comparison_dates.pop(), result


def extract_points(payload):
    found = []

    def walk(obj):
        if isinstance(obj, list):
            if obj and all(
                isinstance(x, list)
                and len(x) >= 2
                and isinstance(x[0], str)
                and len(x[0]) >= 10
                and x[0][4:5] == "-"
                for x in obj
            ):
                for x in obj:
                    try:
                        found.append((x[0][:10], float(x[1])))
                    except Exception:
                        pass
            else:
                for x in obj:
                    walk(x)
        elif isinstance(obj, dict):
            for v in obj.values():
                walk(v)

    walk(payload)
    if not found:
        raise RuntimeError("OFR series data not found")
    dedup = {}
    for d, v in found:
        dedup[d] = v
    return sorted(dedup.items())


def ofr_series(mnemonic, days=45, endpoint=OFR_URL):
    start = (dt.datetime.now(KST).date() - dt.timedelta(days=days)).isoformat()
    r = requests.get(
        endpoint,
        params={"mnemonic": mnemonic, "start_date": start},
        headers=HEADERS,
        timeout=(8, 30),
    )
    r.raise_for_status()
    return extract_points(r.json())


def repo_snapshot():
    sofr = dict(ofr_series("FNYR-SOFR-A", days=160))
    tgcr = dict(ofr_series("FNYR-TGCR-A", days=160))
    common = sorted(set(sofr) & set(tgcr))
    if len(common) < 2:
        raise RuntimeError("SOFR/TGCR common dates insufficient")
    d, prev = common[-1], common[-2]
    s, t = sofr[d], tgcr[d]
    spread_bp = (s - t) * 100.0
    move_bp = (s - sofr[prev]) * 100.0

    ny_sofr = nyfed_rate(NYFED_SOFR_URL, "SOFR")
    ny_tgcr = nyfed_rate(NYFED_TGCR_URL, "TGCR")
    if ny_sofr["date"] != d or ny_tgcr["date"] != d:
        raise RuntimeError(
            f"Repo source date mismatch: OFR={d}, NYFed SOFR={ny_sofr['date']}, TGCR={ny_tgcr['date']}"
        )
    if abs(float(ny_sofr["rate"]) - float(s)) > 1e-9 or abs(float(ny_tgcr["rate"]) - float(t)) > 1e-9:
        raise RuntimeError(
            f"Repo source value mismatch: OFR SOFR/TGCR={s}/{t}, NYFed={ny_sofr['rate']}/{ny_tgcr['rate']}"
        )
    ensure_recent_funding_date("SOFR/TGCR", d, publish_hour=8, max_lag=1)

    monthly_rows = [{"date": day, "SOFR": sofr[day], "TGCR": tgcr[day]} for day in common]
    sofr_monthly = format_monthly_rate_line("SOFR", s, d, monthly_rows, "SOFR")
    tgcr_monthly = format_monthly_rate_line("TGCR", t, d, monthly_rows, "TGCR")

    if spread_bp >= 10 or move_bp >= 10:
        state = "스트레스"
    elif spread_bp >= 5 or move_bp >= 5:
        state = "주의"
    else:
        state = "안정"

    dvp = ofr_series("REPO-DVP_TV_TOT-P", 45)
    dvp_check = ofr_series("REPO-DVP_TV_TOT-P", 45, endpoint=OFR_TIMESERIES_URL)
    dvp_date, dvp_value, old_date, old_value = select_week_reference(dvp)
    check_map = dict(dvp_check)
    if dvp_date not in check_map or abs(float(check_map[dvp_date]) - float(dvp_value)) > 0.01:
        raise RuntimeError(
            f"OFR DVP endpoint mismatch: full={dvp_date}/{dvp_value}, timeseries={check_map.get(dvp_date)}"
        )
    ensure_recent_funding_date("OFR DVP Repo", dvp_date, publish_hour=15, max_lag=2)
    dvp_week_pct = (dvp_value / old_value - 1.0) * 100.0 if old_value else 0.0
    prior_dvp = [(day, value) for day, value in dvp if day < dvp_date and value > 0][-20:]
    dvp_comparison = None
    if len(prior_dvp) == 20:
        dvp_median = median(value for _, value in prior_dvp)
        dvp_comparison = {
            "sample_n": len(prior_dvp), "from": prior_dvp[0][0], "through": prior_dvp[-1][0],
            "median_usd": dvp_median, "percentile": sum(value <= dvp_value for _, value in prior_dvp) / 20 * 100,
            "difference_usd": dvp_value - dvp_median, "difference_pct": (dvp_value / dvp_median - 1) * 100,
        }

    return {
        "state": state,
        "date": d,
        "sofr": s,
        "tgcr": t,
        "spread_bp": spread_bp,
        "move_bp": move_bp,
        "nyfed_verified": True,
        "nyfed_sofr_revision": ny_sofr["revision"],
        "nyfed_tgcr_revision": ny_tgcr["revision"],
        "trend_history": monthly_rows[-80:],
        "monthly_comparisons": {
            "convention": "same calendar date minus 1/2/3 months; latest common official observation on/before target, maximum 7 calendar days earlier; no interpolation",
            "sofr": select_monthly_anchors(monthly_rows, d),
            "tgcr": select_monthly_anchors(monthly_rows, d),
            "sofr_line": sofr_monthly,
            "tgcr_line": tgcr_monthly,
        },
        "dvp_date": dvp_date,
        "dvp_value": dvp_value,
        "dvp_old_date": old_date,
        "dvp_old_value": old_value,
        "dvp_week_pct": dvp_week_pct,
        "dvp_crosscheck_verified": True,
        "dvp_prior20": dvp_comparison,
        "dvp_trend_history": [{"date": day, "usd": value} for day, value in dvp if day <= dvp_date],
    }


def jpm_30y_signal(y30):
    if y30 >= 6.00:
        return "6.00% 이상 → 장기금리 극단 스트레스"
    if y30 >= 5.78:
        return "5.78% 이상 → JPM Equal Swings 약세 목표 구간"
    if y30 >= 5.59:
        return "5.59% 이상 유지 → 채권 약세 수준(신규 돌파 여부는 일별 비교로 별도 판정)"
    if y30 > 5.25:
        return "5.59% 아래·5.25% 위 → 반전 미확인"
    if y30 > 5.15:
        return "5.25% 이하 유지 → 숏커버·CTA 매수전환 후보(신규 돌파 아님)"
    return "5.15% 이하 → 채권 반전 신호 강화"


def technical_positioning(rows, repo, y30):
    reductions = sum(1 for name in CORE_CONTRACTS if rows[name]["net"] < 0 and rows[name]["net_change"] > 0)
    expansions = sum(1 for name in CORE_CONTRACTS if rows[name]["net"] < 0 and rows[name]["net_change"] < 0)

    if y30 >= 6.00:
        return "극단 장기금리 스트레스", "30년물 6%대 → 채권·고밸류 성장주 할인율 부담 극대화"
    if y30 >= 5.78:
        return "장기채 약세 2차 목표 구간", f"30년물 {y30:.2f}% + 순숏 확대 {expansions}개 → JPM 5.78% 목표구간 진입"
    if y30 >= 5.59 and expansions >= 2:
        return "기술 약세 + 숏 확대", f"30년물 {y30:.2f}%가 5.59% 이상 + 순숏 확대 {expansions}개 → 금리상승 추세 우세"
    if y30 <= 5.15 and reductions >= 2 and repo["state"] == "안정":
        return "채권 반전 신호 강화", f"30년물 {y30:.2f}% ≤ 5.15% + 숏 축소 {reductions}개 + Repo 안정 → CTA·재량 숏커버 동시 가능성"
    if y30 <= 5.25 and reductions >= 2 and repo["state"] == "안정":
        return "숏커버·CTA 전환 후보", f"30년물 {y30:.2f}% ≤ 5.25% + 숏 축소 {reductions}개 + Repo 안정 → 채권 반등 확인 단계"
    if reductions >= 2 and repo["state"] in ("주의", "스트레스"):
        return "강제 디레버리징 경계", f"숏 축소 {reductions}개지만 Repo {repo['state']} → 질서 있는 커버보다 자금조달 압박 가능성 점검"
    return "기술·포지셔닝 혼조", f"30년물 {y30:.2f}% / 숏 확대 {expansions}개·축소 {reductions}개 / Repo {repo['state']}"


def gross_position_driver(row):
    """Distinguish actual gross short reductions from net improvement by new longs.

    CFTC TFF Leveraged Funds include basis trades, so gross movements are
    descriptive observations rather than proof of CTA trading.
    """
    required = ("long_change", "short_change", "net_change")
    if any(k not in row for k in required):
        raise ValueError("gross long/short changes unavailable")
    try:
        long_delta = int(row["long_change"])
        short_delta = int(row["short_change"])
        net_delta = int(row["net_change"])
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("gross long/short changes invalid") from exc
    if long_delta - short_delta != net_delta:
        raise ValueError("gross long/short and net changes inconsistent")
    if short_delta < 0:
        if long_delta > 0:
            if abs(short_delta) >= long_delta:
                return "숏 축소 우세·롱 증가 동반"
            return "롱 증가 우세·숏 축소 동반"
        if abs(short_delta) > max(-long_delta, 0):
            return "숏 축소 우세(신규 롱 증가 아님)"
        return "롱 축소 우세·숏 축소 동반"
    if short_delta > 0:
        if long_delta > short_delta:
            return "롱 증가 중심(숏 축소 아님)"
        if long_delta < 0:
            return "숏 증가·롱 축소 동반"
        if long_delta == 0:
            return "숏 증가(롱 변화 없음)"
        return "숏 증가가 롱 증가 앞섬"
    if long_delta > 0:
        return "롱 증가 중심(숏 축소 아님)"
    if long_delta < 0:
        return "롱 축소(숏 변화 없음)"
    return "총롱·총숏 변화 없음"


def position_note(row):
    if all(k in row for k in ("long_change", "short_change", "net_change")):
        return gross_position_driver(row)
    # Older diagnostic fixtures and non-gross snapshots keep their
    # conservative net-position wording; do not call this evidence of cover.
    cur, ch = row["net"], row["net_change"]
    if cur < 0:
        return "순숏 축소(원인 미확인)" if ch > 0 else "순숏 확대" if ch < 0 else "변화 없음"
    if cur > 0:
        return "순롱 확대" if ch > 0 else "순롱 축소" if ch < 0 else "변화 없음"
    return "중립"


def fmt_contracts(v):
    sign = "+" if v > 0 else "" if v < 0 else "±"
    return f"{sign}{v:,.0f}계약"


def classify(rows, repo):
    reductions = sum(1 for name in CORE_CONTRACTS if rows[name]["net"] < 0 and rows[name]["net_change"] > 0)
    expansions = sum(1 for name in CORE_CONTRACTS if rows[name]["net"] < 0 and rows[name]["net_change"] < 0)

    if reductions >= 3 and repo["state"] in ("주의", "스트레스"):
        return (
            "강제 디레버리징 경계",
            f"핵심 만기 {reductions}개에서 레버리지 펀드 순숏이 줄고 Repo가 {repo['state']} → 단순 숏커버보다 자금조달 압박 동반 여부 확인",
        )
    if reductions >= 3 and repo["state"] == "안정":
        return (
            "질서 있는 숏·베이시스 축소 가능성",
            f"핵심 만기 {reductions}개 순숏 축소 + Repo 안정 → 강제청산보다 가격 틈 축소에 따른 포지션 정리 가능성 우세",
        )
    if expansions >= 3 and repo["dvp_week_pct"] > 5:
        return (
            "숏·레버리지 확대 가능성",
            f"핵심 만기 {expansions}개 순숏 확대 + DVP Repo 거래량 약 1주 {repo['dvp_week_pct']:+.1f}% → 베이시스·레버리지 확대 여부 점검",
        )
    if expansions >= 3:
        return (
            "국채선물 숏 확대",
            f"핵심 만기 {expansions}개에서 레버리지 펀드 순숏 확대 → 방향성 금리상승 베팅과 베이시스 숏을 Repo와 함께 구분 필요",
        )
    return (
        "혼조·추가 확인",
        "만기별 레버리지 펀드 포지션이 한 방향으로 정렬되지 않음",
    )


def fmt_html(text):
    bold_prefixes = (
        "전체 판정:",
        "기술·포지셔닝:",
        "JPM 30년 기술선:",
        "2년:",
        "5년:",
        "10년:",
        "30년:",
        "Repo:",
        "DVP Repo:",
        "베이시스 해석:",
        "다음 확인:",
    )
    out = []
    for line in text.splitlines():
        e = html.escape(line, quote=False)
        bold = line in ("[미 국채 포지셔닝 Watch]", "[CFTC Leveraged Funds]") or line.startswith(bold_prefixes)
        out.append(f"<b>{e}</b>" if bold else e)
    return "\n".join(out)


def send_telegram(text):
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_id:
        raise RuntimeError("Telegram secrets missing")

    payload = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": fmt_html(text),
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError("Telegram send failed")
    delivered = result.get("result") or {}
    message_id = delivered.get("message_id")
    receipt_chat = delivered.get("chat") or {}
    returned_chat_id = receipt_chat.get("id")
    if type(message_id) is not int or message_id <= 0:
        raise RuntimeError("Telegram send result missing valid message_id")
    if type(returned_chat_id) is not int:
        raise RuntimeError("Telegram send result missing valid chat.id")
    if chat_id.lstrip("-").isdigit():
        matched = str(returned_chat_id) == chat_id
    elif chat_id.startswith("@"):
        matched = str(receipt_chat.get("username") or "").lower() == chat_id[1:].lower()
    else:
        matched = False
    if not matched:
        raise RuntimeError("Telegram send result chat does not match configured recipient")
    return message_id



def image_caption(verification):
    c=verification["cftc"];repo=verification["repo"]
    head=verification["classification"]["overall"]
    return (f"<b>미 국채 포지셔닝 Watch</b>\n"
            f"CFTC {c['latest']} · 레포 {repo['date']}\n"
            f"{html.escape(head)}\n"
            "수치·비교·판정은 이미지에 수록. "
            "베이시스·CTA·CTD 실제 거래 여부는 별도 확인.\n"
            f'<a href="{CFTC_HTML_URL}">CFTC</a> · '
            f'<a href="{H10_URL}">연준 H.10</a> · '
            '<a href="https://home.treasury.gov/resource-center/data-chart-center/interest-rates">미 재무부</a> · '
            '<a href="https://www.newyorkfed.org/markets/reference-rates">뉴욕 연은</a> · '
            '<a href="https://www.financialresearch.gov/short-term-funding-monitor/">OFR</a> · '
            '<a href="https://ecos.bok.or.kr/">한국은행 ECOS</a> · '
            f'<a href="{CME_CTD_EDUCATION_URL}">CME 방법론</a> · '
            f'<a href="{CME_CTD_ANALYTICS_URL}">CTD·DV01</a>')


class PhotoAcknowledgementUnavailable(RuntimeError):
    """The request may have reached Telegram."""


def send_telegram_photo(path, caption):
    """Single image delivery; never retry ambiguous Telegram acceptance."""
    token=(os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat=(os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat:
        raise RuntimeError("Telegram secrets missing")
    if len(caption)>1024:
        raise RuntimeError("Telegram image caption exceeds safe size")
    try:
        with pathlib.Path(path).open("rb") as handle:
            response=requests.post(
                f"https://api.telegram.org/bot{token}/sendPhoto",
                data={"chat_id":chat,"caption":caption,"parse_mode":"HTML"},
                files={"photo":("treasury_positioning.png",handle,"image/png")},
                timeout=(8,40))
    except requests.RequestException:
        raise PhotoAcknowledgementUnavailable("Telegram photo response unavailable") from None
    # Avoid exposing the token-containing request URL in an exception.
    try:
        result = response.json()
    except ValueError:
        raise PhotoAcknowledgementUnavailable("Telegram photo response malformed") from None
    if not isinstance(result, dict):
        raise PhotoAcknowledgementUnavailable("Telegram photo response malformed")
    if 400 <= response.status_code < 500 and result.get("ok") is False:
        raise RuntimeError(f"Telegram photo rejected (HTTP {response.status_code})")
    obj = result.get("result")
    obj = obj if isinstance(obj, dict) else {}
    target = obj.get("chat")
    target = target if isinstance(target, dict) else {}
    mid=obj.get("message_id");rid=target.get("id")
    if (response.status_code != 200 or result.get("ok") is not True or
            type(mid) is not int or mid <= 0 or type(rid) is not int):
        raise PhotoAcknowledgementUnavailable("Telegram photo receipt missing")
    matched=(str(rid)==chat if chat.lstrip("-").isdigit() else
             str(target.get("username") or "").lower()==chat[1:].lower() if chat.startswith("@") else False)
    if not matched:
        raise PhotoAcknowledgementUnavailable("Telegram photo recipient mismatch")
    photos=obj.get("photo")
    if not isinstance(photos,list) or not photos or not any(
        isinstance(p,dict) and isinstance(p.get("file_id"),str) and p["file_id"] for p in photos):
        raise PhotoAcknowledgementUnavailable("Telegram photo attachment not confirmed")
    return {"message_id":mid,"chat_id_returned":True,"chat_id_match":True,
            "delivery_type":"photo","photo_returned":True}


def get_dvp_fx(repo):
    # Only same-day official KRW reference rate, with optional conversion.
    # This reader does not persist the private API key or upstream URL errors.
    class Reader:
        def get(self,url,*,evidence_url=None):
            response=requests.get(url,headers=HEADERS,timeout=(5,10))
            response.raise_for_status()
            return response.text
    return collect_fx(Reader(),repo["dvp_date"])

def main():
    latest, prev, rows = get_cftc_positions()
    repo = repo_snapshot()
    head, reason = classify(rows, repo)
    curve, curve_history, curve_history_errors = fetch_positioning_ust_curve_with_history()
    y30 = curve["ust30"].value
    y30_date = curve["ust30"].date
    y10 = curve["ust10"].value
    y10_date = curve["ust10"].date
    y2 = curve["ust2"].value
    y2_date = curve["ust2"].date
    try:
        h10_fx = get_h10_usdkrw()
    except Exception as exc:
        h10_fx = None
        print(f"h10_krw_notional_unavailable={type(exc).__name__}")
    ensure_recent_date("U.S. Treasury 30Y", y30_date, 4)
    jpm_signal = jpm_30y_signal(y30)
    tech_head, tech_reason = technical_positioning(rows, repo, y30)

    lines = [
        "[미 국채 포지셔닝 Watch]",
        f"기준: CFTC TFF {latest} (주간 비교 {prev}) | Repo {repo['date']}",
        "",
        f"전체 판정: {head}",
        f"→ {reason}",
        f"기술·포지셔닝: {tech_head}",
        f"→ {tech_reason}",
        f"JPM 30년 기술선: 현재 {y30:.2f}% ({y30_date}) | {jpm_signal} | 상단 5.59→5.78→6.00 / 하단 5.25→5.15",
        "미 재무부 공식 국채금리(달력월 비교; bp는 현재−과거):",
        format_monthly_rate_line("10년", y10, y10_date, curve_history, "10Y", precision=3, delta_precision=1),
        format_monthly_rate_line("30년", y30, y30_date, curve_history, "30Y", precision=3, delta_precision=1),
        "",
        "[CFTC Leveraged Funds]",
    ]
    for label in (*CORE_CONTRACTS, "초장기(UB)"):
        x = rows[label]
        pct = f"{x['net_oi_pct']:+.1f}%" if x["net_oi_pct"] is not None else "확인 대기"
        lines.append(
            f"{label}: 순포지션 {fmt_contracts(x['net'])} | OI 대비 {pct} | 주간 {fmt_contracts(x['net_change'])} 변화 → {position_note(x)}"
        )
        if x["previous_report_date"] != x["weekly_comparison_date"]:
            published = x["published_previous_report_changes"]
            lines.append(
                f"  직전 보고({x['previous_report_date']}) 대비 순 {fmt_contracts(published['net_change'])}"
                f" / 롱 {fmt_contracts(published['long_change'])} / 숏 {fmt_contracts(published['short_change'])}"
            )

    spread_sign = "+" if repo["spread_bp"] >= 0 else ""
    move_sign = "+" if repo["move_bp"] >= 0 else ""
    lines += [
        "",
        f"Repo: {repo['state']} | SOFR {repo['sofr']:.2f}% / TGCR {repo['tgcr']:.2f}% | 스프레드 {spread_sign}{repo['spread_bp']:.0f}bp | SOFR 전일 {move_sign}{repo['move_bp']:.0f}bp",
        f"Repo 금리 달력월 비교: {repo['monthly_comparisons']['sofr_line']} | {repo['monthly_comparisons']['tgcr_line']}",
        "DVP Repo: $" + f"{repo['dvp_value']/1e12:.2f}T | 약 1주 {repo['dvp_week_pct']:+.1f}% ({repo['dvp_old_date']}→{repo['dvp_date']}) | {repo['dvp_date']}",
        "",
        "베이시스 해석: CFTC 선물 숏만으로 금리상승 베팅으로 단정하지 않음",
        "→ 숏↓ + Repo 안정 = 질서 있는 베이시스 축소 가능성",
        "→ 숏↓ + Repo 스트레스 = 강제 디레버리징 경계",
        "→ 숏↑ + Repo 거래량↑ = 레버리지 확대 가능성 보조 신호",
        "",
        "CTD·금리 민감도 확인:",
        "→ 전통 30년 국채선물(ZB)과 초장기 국채선물(UB)은 별도 상품이며 인도 가능한 국채도 다릅니다.",
        "→ 6%는 CME 환산계수 계산의 기준 수익률과 관련된 관찰구간이지, CTD가 자동으로 교체되는 확정선이 아닙니다.",
        "→ 실제 CTD 교체·선물 DV01 증감·인도채권별 순베이시스는 CME 거래자료로 별도 검증 전까지 확인 불가입니다.",
        "→ 실제 CTD·DV01 변화와 SOFR·TGCR 조달압박 및 CFTC 레버리지 포지션 축소가 동반될 때만 청산 위험을 높게 판단합니다.",
        "→ 순숏 감소 하나로 강제 매도나 베이시스 청산을 확정하지 않습니다.",
        "→ 위험도 예시: 100계약의 계약당 DV01이 25% 늘면 동일 금리위험을 유지하려면 80계약으로 조정(가정·실제 CTD 교체 미확인).",
        f"CTD 공식 설명: {CME_CTD_EDUCATION_URL}",
        f"CME CTD·DV01 조회 안내: {CME_CTD_ANALYTICS_URL}",
        "",
        "다음 확인: 다음 CFTC TFF(30년 ZB·초장기 UB 구분) + SOFR/TGCR + OFR DVP Repo + 30년 5.59/5.78/6.00·5.25/5.15",
        "출처: CFTC TFF 선물만 · OFR/NY Fed 레포 · 미 재무부 · CME CTD 방법론 · JPM 기술기준(사용자 제공 2026-09-29 자료)",
    ]
    if curve_history_errors:
        lines.append(
            "금리 과거 원자료 조회 실패: " + ", ".join(
                f"{year}년 {reason}" for year, reason in sorted(curve_history_errors.items())
            )
        )
    text = "\n".join(lines).replace("/공표 ", "/관측 ")

    verification = {
        "checked_at_kst": dt.datetime.now(KST).isoformat(),
        "cftc": {
            "latest": latest,
            "previous": prev,
            "official_api_html_crosscheck": True,
            "rows": rows,
        },
        "repo": repo,
        "h10_fx": h10_fx,
        "treasury_curve_history": curve_history[-80:],
        "treasury_10y": {"date": y10_date, "yield": y10, "source": curve["ust10"].source},
        "treasury_2y": {"date": y2_date, "yield": y2, "source": curve["ust2"].source},
        "jpm_30y_signal": jpm_signal,
        "position_drivers": {name:position_note(row) for name,row in rows.items()},
        "dvp_fx": get_dvp_fx(repo),
        "treasury_30y": {
            "date": y30_date,
            "yield": y30,
            "source": curve["ust30"].source,
        },
        "treasury_curve_monthly_comparisons": {
            "date": y30_date,
            "source": curve["ust10"].source,
            "calendar_month_convention": "same calendar date minus 1/2/3 months; latest official observation on/before target, maximum 7 calendar days earlier; no interpolation",
            "comparison_unit": "yield percent; current minus prior in basis points",
            "history_fetch_errors": curve_history_errors,
            "10Y": select_monthly_anchors(curve_history, y10_date),
            "2Y": select_monthly_anchors(curve_history, y2_date),
            "30Y": select_monthly_anchors(curve_history, y30_date),
        },
        "ctd_verification": {
            "ctd_switch_confirmed": None,
            "futures_dv01_verified": False,
            "contracts_distinguished": ["ZB", "UB"],
            "cme_reference": CME_CTD_EDUCATION_URL,
            "reason": "인도 가능채권별 현물·선물·환산계수·조달금리 동시 검증 부재. 6% 금리만으로 전환을 추론하지 않음.",
        },
        "classification": {
            "overall": head,
            "reason": reason,
            "technical": tech_head,
            "technical_reason": tech_reason,
        },
    }
    OUT.joinpath("treasury_positioning_watch.txt").write_text(text + "\n", encoding="utf-8")
    # Import the renderer only for this report, not for the separate JPM crossing watcher.
    from treasury_positioning_image import render_image
    image_path=OUT/"treasury_positioning_watch.png"
    image_path.unlink(missing_ok=True)
    verification["image_report"]=render_image(verification,text,image_path)
    print("treasury_positioning_image="+json.dumps(verification["image_report"],ensure_ascii=False))
    OUT.joinpath("treasury_positioning_verification.json").write_text(
        json.dumps(verification, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    audit_only = (os.getenv("AUDIT_ONLY") or "").lower() in ("1", "true", "yes")
    if audit_only:
        print(
            f"audit_only=true cftc={latest} repo={repo['date']} dvp={repo['dvp_date']} "
            f"dvp_week={repo['dvp_week_pct']:+.2f}% y30={y30:.2f}@{y30_date} classification={head}"
        )
        return

    state = load_state()
    force = (os.getenv("FORCE_SEND") or "").lower() in ("1", "true", "yes")
    if not force and state.get("last_sent_cftc_date") == latest:
        print(f"no_new_cftc_data=true date={latest}")
        return

    if (state.get("unconfirmed_photo") or {}).get("cftc_date") == latest:
        print(f"treasury_positioning_photo=held_unconfirmed date={latest}")
        return

    delivery_path = OUT / "treasury_positioning_delivery.json"
    try:
        photo_receipt = send_telegram_photo(image_path, image_caption(verification))
    except PhotoAcknowledgementUnavailable as exc:
        pending = {
            "status": "unconfirmed", "cftc_date": latest,
            "image_sha256": verification["image_report"]["sha256"], "reason": str(exc),
            "recorded_at_kst": dt.datetime.now(KST).isoformat(),
        }
        state["unconfirmed_photo"] = pending
        delivery_path.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        save_state(state)
        print(f"::warning::treasury_positioning_photo=unconfirmed date={latest}")
        return
    mid=photo_receipt["message_id"]
    delivery = {
        **photo_receipt,
        "status": "confirmed",
        "image_sha256": verification["image_report"]["sha256"],
        "chart_format": verification["image_report"]["chart_format"],
        "cftc_date": latest,
        "confirmed_at_kst": dt.datetime.now(KST).isoformat(),
    }
    delivery_path.write_text(
        json.dumps(delivery, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    state.update({
        "last_sent_cftc_date": latest,
        "last_message_id": mid,
        "image_sha256": delivery["image_sha256"],
        "chart_format": delivery["chart_format"],
        "updated_at_kst": delivery["confirmed_at_kst"],
    })
    save_state(state)
    print(f"telegram_delivery_confirmed=true delivery=photo chat_id_match=true photo_returned=true message_id={mid} cftc_date={latest} classification={head}")


if __name__ == "__main__":
    main()
