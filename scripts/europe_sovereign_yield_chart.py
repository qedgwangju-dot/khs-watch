#!/usr/bin/env python3
"""Supplemental chart from the exact pending state; never trigger a new text alert.

No interpolation or mixing providers in the spread; no send without the existing
text ACK. Photo errors never invalidate a confirmed text delivery or cause its
retransmission. Store an independent receipt and do not retry uncertain sends.
"""
from __future__ import annotations

import datetime as dt
import csv
import io
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import pathlib
import struct
import subprocess
import sys
import urllib.request
import uuid
import warnings

from scripts import europe_sovereign_yield_watch as base
from scripts.europe_sovereign_yield_telegram_html import verified_telegram_message_id

OUT = base.OUT
PNG = OUT / "europe_sovereign_yield_chart.png"
RECEIPT = OUT / "europe_sovereign_yield_photo_status.json"
MARKETS = ("uk_mkt", "fr_mkt", "it10", "de_mkt")
LABELS_KO = {"uk_mkt": "영국", "fr_mkt": "프랑스", "it10": "이탈리아", "de_mkt": "독일"}
# All modern Hangul syllables must be supported by the actual normal/bold faces.
HANGUL_GLYPHS = frozenset(range(0xAC00, 0xD7A4))
NANUM_DIR = pathlib.Path("/usr/share/fonts/truetype/nanum")
DAILY_CHART_DAYS = 183
MONTHLY_CHART_MONTHS = 24
MONTHLY_CACHE_MONTHS = 36
MONTHLY_SEED = base.DATA / "europe_sovereign_yield_monthly_seed.json"
OECD_API = "https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_FINMARK,4.0/FRA+DEU+ITA+GBR.M.IRLT.PA....."
OECD_COUNTRY = {"FRA": "fr_mkt", "DEU": "de_mkt", "ITA": "it10", "GBR": "uk_mkt"}
OECD_MONTHLY_SERIES = {"uk_mkt": "IRLTLT01GBM156N", "fr_mkt": "IRLTLT01FRM156N",
                       "it10": "IRLTLT01ITM156N", "de_mkt": "IRLTLT01DEM156N"}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def checked_date(state):
    stamp = dt.datetime.fromisoformat(state["last_checked_kst"])
    if stamp.tzinfo is None:
        raise ValueError("Missing offset-aware observation timestamp")
    return stamp.date()


def number(value):
    if isinstance(value, bool):
        raise ValueError("Not a numeric yield")
    v = float(value)
    if not math.isfinite(v):
        raise ValueError("Non-finite yield")
    return v


def market_rows(state, key, *, days=DAILY_CHART_DAYS):
    """Retain actual dated observations only, limited to the stored as-of date."""
    end = checked_date(state)
    floor = end - dt.timedelta(days=days)
    by_date = {}
    for row in (state.get("history") or {}).get(key, []):
        try:
            day = dt.date.fromisoformat(row["date"])
            value = number(row["value"])
        except (KeyError, ValueError, TypeError):
            continue
        if floor <= day <= end:
            by_date[day] = value
    return sorted(by_date.items())


def same_date_spread(left, right):
    """Only shared periods of comparable series; never mix daily and monthly data."""
    r = dict(right)
    return [(day, round((v-r[day])*100, 6)) for day, v in left if day in r]


def current(state, key):
    if key in (state.get("stale") or []):
        return None
    try:
        day = dt.date.fromisoformat(state["last_source_dates"][key])
        val = number(state["last_values"][key])
        if day <= checked_date(state):
            return day, val
    except (ValueError, TypeError, KeyError):
        pass
    return None


def live_spread(state, left, right):
    a, b = current(state, left), current(state, right)
    return round((a[1] - b[1])*100, 6) if a and b and a[0] == b[0] else None


def text_receipt(path, expected):
    if not path.is_file():
        return None
    ack = load(path)
    if ack.get("recovered_from_journal") is True and ack.get("status") == "confirmed" and ack.get("lane") == "europe_sovereign_yields" and ack.get("chat_id_verified") is True:
        return None  # no raw original message ID in public journal; never duplicate photo
    ids = ack.get("message_ids")
    if (ack.get("status") != "confirmed" or ack.get("lane") != "europe_sovereign_yields"
            or ack.get("chat_id_verified") is not True
            or str(ack.get("bot_username", "")).lower() != expected.lower()
            or not isinstance(ids, list) or not ids
            or any(type(mid) is not int or mid <= 0 for mid in ids)):
        raise ValueError("Missing valid existing text receipt")
    return ids[-1]



def previous_month(day):
    return day.replace(day=1) - dt.timedelta(days=1)


def monthly_bounds(day, months=MONTHLY_CHART_MONTHS):
    end = previous_month(day).replace(day=1)
    n = end.year * 12 + end.month - 1 - (months - 1)
    return dt.date(n // 12, n % 12 + 1, 1), end


def clean_monthly_rows(pairs, day, months=MONTHLY_CHART_MONTHS):
    floor, ceiling = monthly_bounds(day, months)
    by_date = {}
    for raw_date, raw_value in pairs:
        try:
            stamp = dt.date.fromisoformat(str(raw_date).strip())
            value = number(raw_value)
            if stamp.day == 1 and floor <= stamp <= ceiling and -10 < value < 40:
                by_date[stamp] = value
        except (ValueError, TypeError):
            continue
    return sorted(by_date.items())


def parse_monthly_csv(raw, day, months=MONTHLY_CHART_MONTHS):
    reader = csv.DictReader(io.StringIO(raw.lstrip("\ufeff")))
    date_col = next((name for name in (reader.fieldnames or [])
                     if name.strip().lower() in ("date", "observation_date")), None)
    if not date_col:
        raise ValueError("Monthly CSV date column missing")
    rows = list(reader)
    return {key: clean_monthly_rows(
        [(row.get(date_col), row.get(series)) for row in rows], day, months)
        for key, series in OECD_MONTHLY_SERIES.items()}


def parse_monthly_table(raw, series, day, months=MONTHLY_CHART_MONTHS):
    plain = base.strip_html(raw)
    if series not in plain or not re.search(r"Organization for Economic Co-operation and Development|OECD", plain, re.I):
        raise ValueError("FRED table source/series identity missing")
    if not re.search(r"Frequency\s*Monthly", plain, re.I):
        raise ValueError("Not a monthly series")
    # Only dated numeric observations, not header date ranges or chart captions.
    pairs = re.findall(r"\b(\d{4}-\d{2}-01)\s+(-?\d+(?:\.\d+)?)(?=\s|$)", plain)
    return clean_monthly_rows(pairs, day, months)


def parse_oecd_monthly_csv(raw, day):
    reader = csv.DictReader(io.StringIO(raw.lstrip("\ufeff")))
    required = {"REF_AREA", "FREQ", "MEASURE", "UNIT_MEASURE", "ACTIVITY",
                "ADJUSTMENT", "TRANSFORMATION", "TIME_PERIOD", "OBS_VALUE"}
    if not required.issubset(reader.fieldnames or []):
        raise ValueError("OECD CSV dimensions missing")
    pairs = {key: [] for key in MARKETS}
    for row in reader:
        key = OECD_COUNTRY.get(row.get("REF_AREA"))
        if not key or any(row.get(k) != v for k, v in
                          {"FREQ":"M", "MEASURE":"IRLT", "UNIT_MEASURE":"PA",
                           "ACTIVITY":"_Z", "ADJUSTMENT":"_Z", "TRANSFORMATION":"_Z"}.items()):
            continue
        stamp = row.get("TIME_PERIOD", "")
        if re.fullmatch(r"\d{4}-\d{2}", stamp):
            stamp += "-01"
        pairs[key].append((stamp, row.get("OBS_VALUE")))
    return {key: clean_monthly_rows(rows, day, MONTHLY_CACHE_MONTHS)
            for key, rows in pairs.items()}


def fetch_monthly_context(state, fetch=None, metadata=None):
    """Read public OECD/FRED sources independently; never feeds market triggers."""
    day = checked_date(state)
    floor, end = monthly_bounds(day, MONTHLY_CACHE_MONTHS)
    if fetch is None:
        def fetch(url):
            try:
                return base.fetch(url, tries=1, timeout=12)
            except Exception:
                from scripts.khs_source_fetch import fetch_text
                body, err = fetch_text(url, base.UA, timeout=10, attempts=1,
                                       accept="text/csv,text/html,*/*")
                if err is not None or not body:
                    raise RuntimeError("public source unavailable")
                return body
    source = {key: [] for key in MARKETS}
    routes, failures = {}, []
    def merge(key, rows, route):
        if not rows:
            return
        old = source[key]
        if not old or rows[-1][0] >= old[-1][0]:
            mixed = dict(old)
            mixed.update(rows)
            routes[key] = route
        else:
            mixed = dict(rows)
            mixed.update(old)
        source[key] = sorted(mixed.items())
    params = urllib.parse.urlencode({"id": ",".join(OECD_MONTHLY_SERIES.values()),
                                    "cosd": floor.isoformat(), "coed": end.isoformat()})
    try:
        for key, rows in parse_monthly_csv(
                fetch("https://fred.stlouisfed.org/graph/fredgraph.csv?" + params),
                day, MONTHLY_CACHE_MONTHS).items():
            merge(key, rows, "FRED combined CSV")
    except Exception as exc:
        failures.append("FRED combined: " + type(exc).__name__)
    if any(len(source[k]) < MONTHLY_CHART_MONTHS or source[k][-1][0] < end for k in MARKETS):
        try:
            query = urllib.parse.urlencode({"startPeriod": floor.strftime("%Y-%m"),
                                             "endPeriod": end.strftime("%Y-%m"),
                                             "dimensionAtObservation": "AllDimensions",
                                             "format": "csvfilewithlabels"})
            for key, rows in parse_oecd_monthly_csv(fetch(OECD_API + "?" + query), day).items():
                merge(key, rows, "OECD SDMX CSV")
        except Exception as exc:
            failures.append("OECD SDMX: " + type(exc).__name__)
    def recover(item):
        key, series = item
        rows, route, errors = [], "", []
        old = source[key]
        if len(old) >= MONTHLY_CHART_MONTHS and old[-1][0] >= end:
            return key, rows, route, errors
        try:
            query = urllib.parse.urlencode({"id": series, "cosd": floor.isoformat(),
                                            "coed": end.isoformat()})
            rows = parse_monthly_csv(fetch("https://fred.stlouisfed.org/graph/fredgraph.csv?" + query),
                                     day, MONTHLY_CACHE_MONTHS)[key]
            if rows:
                route = "FRED individual CSV"
        except Exception as exc:
            errors.append(key + " CSV: " + type(exc).__name__)
        if len(rows) < MONTHLY_CHART_MONTHS or rows[-1][0] < end:
            try:
                table = parse_monthly_table(fetch("https://fred.stlouisfed.org/data/" + series),
                                            series, day, MONTHLY_CACHE_MONTHS)
                if table and (not rows or table[-1][0] >= rows[-1][0]):
                    merged = dict(rows)
                    merged.update(table)
                    rows, route = sorted(merged.items()), "FRED series table"
            except Exception as exc:
                errors.append(key + " table: " + type(exc).__name__)
        return key, rows, route, errors
    with ThreadPoolExecutor(max_workers=4) as pool:
        for key, rows, route, errors in pool.map(recover, OECD_MONTHLY_SERIES.items()):
            merge(key, rows, route)
            failures.extend(errors)
    if metadata is not None:
        metadata.update(routes=routes, errors=failures, fresh_counts={k:len(v) for k,v in source.items()})
    return source


def saved_monthly_rows(entry, key, day):
    if not isinstance(entry, dict) or entry.get("series_id") != OECD_MONTHLY_SERIES[key]:
        return []
    return clean_monthly_rows(
        [(row.get("date"), row.get("value")) for row in entry.get("observations", [])
         if isinstance(row, dict)], day, MONTHLY_CACHE_MONTHS)


def month_window(data):
    common = set.intersection(*(set(d for d, _ in data.get(k, [])) for k in MARKETS))
    for end in sorted(common, reverse=True):
        n = end.year * 12 + end.month - 1
        dates = {dt.date(i//12, i%12+1, 1) for i in range(n-MONTHLY_CHART_MONTHS+1,n+1)}
        if dates.issubset(common):
            return min(dates), end
    raise ValueError("No complete 24-month common window; no incomplete chart accepted")


def require_monthly_chart(data):
    floor, end = month_window(data)
    for k in MARKETS:
        rows = {d for d,_ in data.get(k,[]) if floor <= d <= end}
        if len(rows) != MONTHLY_CHART_MONTHS:
            raise ValueError("Incomplete 24-month country series")


def refresh_monthly_due(state):
    try:
        now = dt.datetime.fromisoformat(state["last_checked_kst"])
        last = dt.datetime.fromisoformat((state.get("monthly_chart_status") or {})["checked_at_kst"])
        return (now-last).total_seconds() >= 86400 or now.month != last.month
    except (KeyError, TypeError, ValueError):
        return True


def refresh_monthly_only(state):
    if not refresh_monthly_due(state):
        print("europe_monthly_refresh=not_due")
        return 0
    try:
        resolve_monthly_context(state)
        save(base.PENDING, state)
        print("europe_monthly_refresh=completed coverage=" +
              json.dumps(state["monthly_chart_status"]["coverage"], ensure_ascii=False))
        return 0
    except Exception as exc:
        # Record the attempt separately. Never erase an already verified cache
        # or mark a failed source as a new monthly release.
        state["monthly_chart_refresh_error"] = {"checked_at_kst": state["last_checked_kst"],
                                                 "type": type(exc).__name__}
        save(base.PENDING, state)
        print("europe_monthly_refresh=failed type=" + type(exc).__name__)
        return 1



def resolve_monthly_context(state, fetch=None, seed=None):
    """Persist dated observations, fill only from verified same-series history."""
    day = checked_date(state)
    meta = {}
    fresh = fetch_monthly_context(state, fetch=fetch, metadata=meta)
    seed = base.load_json(MONTHLY_SEED, {}) if seed is None else seed
    prior = state.get("monthly_chart_cache") or {}
    entries, full, modes = {}, {}, {}
    for key, series in OECD_MONTHLY_SERIES.items():
        seed_entry = (seed.get("series") or {}).get(key, {})
        old_entry = (prior.get("series") or {}).get(key, {})
        old = dict(saved_monthly_rows(seed_entry, key, day))
        old.update(saved_monthly_rows(old_entry, key, day))
        old_latest = max(old, default=None)
        new = fresh.get(key, [])
        if new and (old_latest is None or new[-1][0] >= old_latest):
            combined = dict(old)
            combined.update(new)
            mode = "fresh" if len(new) >= MONTHLY_CHART_MONTHS else "fresh_plus_saved"
            verified = state["last_checked_kst"]
            route = meta.get("routes", {}).get(key, "OECD/FRED")
        else:
            combined = dict(new)
            combined.update(old)
            mode = "saved" if old else "unavailable"
            chosen = old_entry if saved_monthly_rows(old_entry, key, day) else seed_entry
            verified = chosen.get("verified_on")
            route = chosen.get("source", "OECD/FRED historical")
        full[key] = sorted(combined.items())
        modes[key] = mode
        entries[key] = {"series_id": series, "source": route,
                        "source_url": "https://fred.stlouisfed.org/data/" + series,
                        "verified_on": verified,
                        "observations": [{"date": d.isoformat(), "value": v}
                                         for d,v in full[key]]}
    floor, end = month_window(full)
    shown = {k: [(d,v) for d,v in rows if floor <= d <= end] for k,rows in full.items()}
    require_monthly_chart(shown)
    state["monthly_chart_cache"] = {"schema": 1, "series": entries}
    state.pop("monthly_chart_refresh_error", None)
    state["monthly_chart_status"] = {"checked_at_kst":state["last_checked_kst"],
          "latest_common_month": end.isoformat(),
          "last_completed_month": monthly_bounds(day)[1].isoformat(),
          "modes":modes, "coverage":monthly_summary(shown), **meta,
          "series_latest": {k:rows[-1][0].isoformat() if rows else None for k,rows in full.items()}}
    return shown


def plot_monthly_rows(rows):
    """Break the line at missing months, rather than implying interpolated data."""
    if not rows:
        return [], []
    vals = dict(rows)
    start, end = rows[0][0], rows[-1][0]
    n = start.year * 12 + start.month - 1
    last = end.year * 12 + end.month - 1
    days = [dt.date(i//12, i%12+1, 1) for i in range(n, last+1)]
    return days, [vals.get(d, math.nan) for d in days]


def monthly_summary(data):
    return {key: {"months": len(rows), "first": rows[0][0].isoformat() if rows else None,
                  "last": rows[-1][0].isoformat() if rows else None}
            for key, rows in data.items()}


def render_monthly_context(fig, mx, sx, monthly, state, colors):
    import matplotlib.dates as mdates
    floor, end = month_window(monthly)
    for key in MARKETS:
        rows = monthly.get(key, [])
        if not rows:
            continue
        xs, ys = zip(*rows)
        px, py = plot_monthly_rows(rows)
        mx.plot(px, py, marker="o", markersize=3, linewidth=1.8, color=colors[key])
        mx.annotate(f"{LABELS_KO[key]} {ys[-1]:.2f}%\n{xs[-1]:%y.%m}", (xs[-1], ys[-1]),
                    xytext=(7, 0), textcoords="offset points", va="center",
                    color=colors[key], fontsize=10, annotation_clip=False)
    mx.set_title("장기: 최근 2년 국채금리 (월평균, %)", loc="left", weight="bold", fontsize=15, pad=10)
    for key in ("fr_mkt", "it10"):
        rows = same_date_spread(monthly.get(key, []), monthly.get("de_mkt", []))
        if not rows:
            continue
        xs, ys = zip(*rows)
        px, py = plot_monthly_rows(rows)
        sx.plot(px, py, marker="o", markersize=3, linewidth=1.8, color=colors[key])
        sx.annotate(f"{LABELS_KO[key]}-독일 {ys[-1]:.1f}bp\n{xs[-1]:%y.%m}", (xs[-1], ys[-1]),
                    xytext=(7, 0), textcoords="offset points", va="center",
                    color=colors[key], fontsize=10, annotation_clip=False)
    sx.set_title("장기: 독일 대비 금리차 (동일월 평균, bp)", loc="left", weight="bold", fontsize=15, pad=10)
    if not any(monthly.values()):
        mx.text(.5, .5, "OECD 월별 원천 조회 실패", transform=mx.transAxes, ha="center")
    if not any(same_date_spread(monthly.get(k, []), monthly.get("de_mkt", [])) for k in ("fr_mkt", "it10")):
        sx.text(.5, .5, "동일월 비교 자료 없음", transform=sx.transAxes, ha="center")
    for panel in (mx, sx):
        panel.set_xlim(floor-dt.timedelta(days=10), end+dt.timedelta(days=12))
        panel.xaxis.set_major_locator(mdates.MonthLocator(interval=4))
        panel.xaxis.set_major_formatter(mdates.DateFormatter("%y.%m"))
        panel.grid(axis="y", alpha=.2)
        panel.spines[["top", "right"]].set_visible(False)
        panel.tick_params(length=0, pad=7)
    missing = [LABELS_KO[k] for k in MARKETS if len(monthly.get(k, [])) < MONTHLY_CHART_MONTHS]
    meta = state.get("monthly_chart_status") or {}
    modes = meta.get("modes") or {}
    saved = [LABELS_KO[k] for k in MARKETS if modes.get(k) in ("saved", "fresh_plus_saved")]
    status = f"최신 공통 공개월: {end:%Y.%m} / 최근 완료월: {monthly_bounds(checked_date(state))[1]:%Y.%m}"
    if saved:
        status += "\n저장된 확인 자료 사용: " + ", ".join(saved) + " (신규 공개월 미확인)"
    if missing:
        status += "\n24개월 미충족: " + ", ".join(missing)
    fig.text(.065, .079, "장기 자료: OECD 장기 국채수익률(IRLT), 미국 세인트루이스 연은 FRED.\n"
             "최신 공통 공개월까지 24개월 비교; 월평균과 일별 시장값은 별도 자료.\n" + status,
             fontsize=10.5, va="top", linespacing=1.45)


class KoreanFontUnavailable(RuntimeError):
    pass


def choose_font():
    """Select an actual Hangul-capable normal and bold font; never fall back to English."""
    from matplotlib import font_manager as fm
    from matplotlib.ft2font import FT2Font

    def covers(path):
        return HANGUL_GLYPHS.issubset(FT2Font(str(path)).get_charmap())

    # Ubuntu fonts-nanum ships distinct normal and bold TTFs. Register both
    # explicitly even if Matplotlib's cache was built before package install.
    preferred = [NANUM_DIR / "NanumGothic.ttf", NANUM_DIR / "NanumGothicBold.ttf",
                 NANUM_DIR / "NanumBarunGothic.ttf", NANUM_DIR / "NanumBarunGothicBold.ttf"]
    candidates = list(preferred)
    try:
        result = subprocess.run(["fc-list", ":lang=ko", "-f", "%{file}\n"],
                                capture_output=True, text=True, check=True, timeout=8)
        candidates += [pathlib.Path(p) for p in result.stdout.splitlines() if p]
    except (OSError, subprocess.SubprocessError):
        pass
    families = []
    for path in dict.fromkeys(candidates):
        if not path.is_file():
            continue
        try:
            if not covers(path):
                continue
            fm.fontManager.addfont(str(path))
            family = fm.FontProperties(fname=str(path)).get_name()
            if family not in families:
                families.append(family)
        except (OSError, ValueError, RuntimeError):
            continue

    for family in families:
        try:
            resolved = [fm.findfont(fm.FontProperties(family=[family], weight=w),
                                    fallback_to_default=False)
                        for w in ("normal", "bold")]
            if all(covers(path) for path in resolved):
                return family
        except (OSError, ValueError, RuntimeError):
            continue
    raise KoreanFontUnavailable("No validated Korean normal/bold font")


def ensure_korean_font():
    """Install the free Ubuntu Korean font only when the existing runner needs it."""
    try:
        return choose_font()
    except KoreanFontUnavailable:
        pass
    # This is the existing disposable GitHub-hosted Ubuntu runner; no external
    # credentials or new runner permissions. A failure is handled as photo-only.
    commands = (
        ["sudo", "-n", "apt-get", "-o", "Acquire::Retries=2",
         "-o", "Acquire::http::Timeout=20", "update", "-qq"],
        ["sudo", "-n", "apt-get", "-o", "Acquire::Retries=2",
         "-o", "Acquire::http::Timeout=20", "install", "-y", "--no-install-recommends", "fonts-nanum"],
    )
    try:
        for command in commands:
            subprocess.run(command, timeout=90, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise KoreanFontUnavailable("Korean font installation failed") from exc
    return choose_font()


def render(state, output, *, monthly=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    font = ensure_korean_font()
    plt.rcParams.update({"font.family": font, "axes.unicode_minus": False, "font.size": 12})
    labels = LABELS_KO
    data = {k: market_rows(state, k) for k in MARKETS}
    monthly = resolve_monthly_context(state) if monthly is None else monthly
    require_monthly_chart(monthly)
    if not any(data.values()):
        raise ValueError("No actual market observations for chart")
    end = checked_date(state)
    start = min(day for series in data.values() for day, _ in series)
    if start == end:
        start -= dt.timedelta(days=1)
    fig = plt.figure(figsize=(10, 22), facecolor="white")
    gs = fig.add_gridspec(4, 1, height_ratios=[1.2, 1, 1.05, 1], left=.10, right=.76,
                          top=.815, bottom=.16, hspace=.60)
    ax, bx, mx, sx = [fig.add_subplot(gs[i]) for i in range(4)]
    title = "유럽 국채금리 경보"
    fig.text(.065, .977, title, fontsize=25, weight="bold", va="top")
    stamp = dt.datetime.fromisoformat(state["last_checked_kst"]).strftime("%Y.%m.%d %H:%M")
    fig.text(.065, .951, stamp+" 한국시간", fontsize=13, va="top")
    def official(k, label):
        point = current(state, k)
        if point:
            return f"{label} {point[1]:.3f}% ({point[0]:%m/%d})"
        return label + " 확인 불가/후행"
    f = official("fr10", "프랑스 공식 TEC10")
    g = official("de10", "독일 공식 10년")
    fig.text(.065, .926, f, fontsize=19, weight="bold", va="top")
    fig.text(.065, .902, g, fontsize=13, va="top")
    fd = live_spread(state, "fr_mkt", "de_mkt")
    it = live_spread(state, "it10", "de_mkt")
    missing = "확인 불가"
    fs = f"{fd:.1f}bp" if fd is not None else missing
    ins = f"{it:.1f}bp" if it is not None else missing
    fig.text(.065, .878, f"프랑스-독일 {fs}  |  이탈리아-독일 {ins}", fontsize=14, va="top")
    last_observed = max(d for rows in data.values() for d,_ in rows)
    fig.text(.065, .852, f"일별: 최대 6개월, 실제 관측 {start:%Y.%m.%d}~{last_observed:%Y.%m.%d} (미보간)", fontsize=11, va="top")
    colors = dict(zip(MARKETS, plt.rcParams["axes.prop_cycle"].by_key()["color"]))
    for k, rows in data.items():
        if not rows:
            continue
        xs, ys = zip(*rows)
        ax.plot(xs, ys, marker="o" if len(xs) <= 65 else None, markersize=3, linewidth=1.8, color=colors[k])
        point = current(state, k)
        current_label = (f"{ys[-1]:.3f}%" if point and point[0] == xs[-1] and
                         math.isclose(point[1], ys[-1], abs_tol=1e-8)
                         else "후행/과거")
        ax.annotate(f"{labels[k]} {current_label}\n{xs[-1]:%m/%d}", (xs[-1], ys[-1]),
                    xytext=(8, 0), textcoords="offset points", va="center",
                    fontsize=11, weight="bold", color=colors[k], annotation_clip=False)
    ax.set_title("국가별 10년 시장수익률 (%)",
                 loc="left", weight="bold", fontsize=16, pad=10)
    ax.axhline(5.50, color="0.6", ls=":", lw=1)
    ax.text(start, 5.50, "영국 감시선 5.50%", fontsize=10, color="0.4", va="bottom")
    spread_series = (
        ("프랑스-독일", "fr_mkt", fd),
        ("이탈리아-독일", "it10", it),
    )
    has_spread = False
    for label, k, val in spread_series:
        rows = same_date_spread(data[k], data["de_mkt"])
        if not rows:
            continue
        has_spread = True
        xs, ys = zip(*rows)
        bx.plot(xs, ys, marker="o" if len(xs) <= 65 else None, markersize=3, linewidth=1.8, color=colors[k])
        current_label = f"{val:.1f}bp" if val is not None and math.isclose(val, ys[-1], abs_tol=1e-8) else "과거"
        bx.annotate(f"{label}\n{current_label}", (xs[-1], ys[-1]), xytext=(8, 0),
                    textcoords="offset points", va="center", color=colors[k],
                    fontsize=11, weight="bold", annotation_clip=False)
    if not has_spread:
        bx.text(.5, .3, "동일 기준일 자료 없음", transform=bx.transAxes, ha="center")
    for y in (150, 170):
        bx.axhline(y, color="0.55", ls="--", lw=.8)
        bx.text(start, y, f"감시선 {y}bp",
                fontsize=10, color="0.4", va="bottom")
    bx.set_title("독일 대비 금리차 (bp)",
                 loc="left", weight="bold", fontsize=16, pad=10)
    for panel in (ax, bx):
        panel.set_xlim(start-dt.timedelta(days=.5), end+dt.timedelta(days=.6))
        panel.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=7))
        panel.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d"))
        panel.grid(axis="y", alpha=.2)
        panel.spines[["top", "right"]].set_visible(False)
        panel.tick_params(length=0, pad=7)
    footer = ("자료: 기존 알림과 동일한 Trading Economics 시장 관측값.\n"
              "금리차는 동일 기준일 자료만 계산. 장중 제공값은 확정 종가 아님.\n"
              "공식 중앙은행 수익률과 시장수익률은 별도 지표. 감시선은 내부 기준.")
    fig.text(.065, .125, footer, fontsize=10.5, va="top", linespacing=1.45)
    render_monthly_context(fig, mx, sx, monthly, state, colors)
    # Successful PNG encoding alone does not prove all four graphs contain data.
    if len(ax.lines) < 2 or len(bx.lines) < 4 or len(mx.lines) < 4 or len(sx.lines) < 2:
        plt.close(fig)
        raise ValueError("Incomplete chart panels")
    try:
        # A partially broken Hangul image is not an acceptable fallback.
        with warnings.catch_warnings():
            warnings.filterwarnings("error", message=r"Glyph .* missing from font", category=UserWarning)
            fig.savefig(output, dpi=150, facecolor="white")
    except UserWarning as exc:
        output.unlink(missing_ok=True)
        raise KoreanFontUnavailable("Chart has missing glyphs") from exc
    finally:
        plt.close(fig)
    if not output.is_file() or output.stat().st_size > 10_000_000:
        raise ValueError("PNG missing or too large")
    with output.open("rb") as fobj:
        prefix = fobj.read(24)
    if prefix[:8] != b"\x89PNG\r\n\x1a\n" or len(prefix) != 24:
        raise ValueError("Invalid PNG")
    width, height = struct.unpack(">II", prefix[16:24])
    if not (width > 0 and height > 0 and width+height <= 10000 and max(width/height, height/width) <= 20):
        raise ValueError("PNG dimensions outside Telegram limits")
    return {"width": width, "height": height, "font_language": "ko",
            "daily_window_days": DAILY_CHART_DAYS, "daily_start": start.isoformat(),
            "monthly_source": "OECD/FRED", "monthly_coverage": monthly_summary(monthly),
            "monthly_quality": state.get("monthly_chart_status", {})}


def multipart(fields, png):
    boundary = "europechart-" + uuid.uuid4().hex
    chunks = []
    for k, v in fields.items():
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8"))
    chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="europe_yields.png"\r\nContent-Type: image/png\r\n\r\n'.encode("ascii"))
    chunks.extend([png, b"\r\n", f"--{boundary}--\r\n".encode("ascii")])
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def send_photo(token, chat, expected, mid, png, caption):
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getMe", timeout=20) as r:
        ident = json.loads(r.read().decode("utf-8"))
    if ident.get("ok") is not True or str(ident.get("result", {}).get("username", "")).lower() != expected.lower():
        raise ValueError("Wrong Telegram bot")
    payload, content_type = multipart({
        "chat_id": chat, "caption": caption,
        "reply_parameters": json.dumps({"message_id": mid, "allow_sending_without_reply": False}),
    }, png)
    request = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto",
                                     data=payload, headers={"Content-Type": content_type}, method="POST")
    with urllib.request.urlopen(request, timeout=35) as r:
        reply = json.loads(r.read().decode("utf-8"))
    photo_id = verified_telegram_message_id(reply, chat)
    if not reply.get("result", {}).get("photo"):
        raise ValueError("Telegram reply lacks photo confirmation")
    return photo_id


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    state = load(base.PENDING)
    if "--refresh-monthly" in sys.argv[1:]:
        return refresh_monthly_only(state)
    expected = os.environ.get("EXPECTED_TELEGRAM_BOT_USERNAME", "").strip().lstrip("@")
    status = {"checked_at_kst": state["last_checked_kst"], "status": "render_pending"}
    try:
        mid = text_receipt(base.CONFIRMED, expected)
        try:
            import matplotlib  # noqa: F401
        except ImportError:
            subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                            "matplotlib==3.10.8"], timeout=150, check=True)
        status.update(render(state, PNG))
        # Preserve verified history even on a no-alert preview.
        save(base.PENDING, state)
        if status.get("font_language") != "ko":
            raise KoreanFontUnavailable("Non-Korean chart blocked")
        print("europe_chart_font_language=ko daily_window_days=" + str(DAILY_CHART_DAYS))
        print("europe_chart_monthly_coverage=" + json.dumps(status.get("monthly_coverage", {}), ensure_ascii=False))
        if mid is None:
            status["status"] = "preview_only_no_text_alert"
            save(RECEIPT, status)
            print("europe_photo_status=preview_only_no_text_alert")
            return 0
        token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        if not token or not chat or not expected:
            raise ValueError("Missing existing Telegram configuration")
        quality = state.get("monthly_chart_status") or {}
        common = quality.get("latest_common_month", "미확인")[:7]
        saved = any(v in ("saved", "fresh_plus_saved") for v in (quality.get("modes") or {}).values())
        caption = "유럽 국채금리·금리차 추세 (" + state["last_checked_kst"][:16].replace("T", " ") + " 한국시간)\n일별 최대 6개월 · OECD 월평균 2년(최신 공통월 " + common + ")" + (" · 저장된 검증자료 포함" if saved else "") + " · 시장 제공값은 확정 종가 아님"
        status["status"] = "send_unconfirmed"
        save(RECEIPT, status)
        photo_id = send_photo(token, chat, expected, mid, PNG.read_bytes(), caption)
        status.update(status="confirmed", chat_id_verified=True, message_id=photo_id)
        print("europe_photo_status=confirmed chat_id_verified=true positive_message_id=true")
    except Exception as exc:
        # Avoid logging the URL, token or any potentially private raw reply.
        status["status"] = "send_unconfirmed" if status["status"] == "send_unconfirmed" else "not_sent"
        status["error_type"] = type(exc).__name__
        if state.get("monthly_chart_cache"):
            save(base.PENDING, state)
        print("europe_photo_status=" + status["status"] + " error_type=" + status["error_type"])
    save(RECEIPT, status)
    if base.CONFIRMED.is_file():
        # The text receipt is never removed or invalidated. The public state
        # stores only delivery status, not a private chat/message identifier.
        state["last_photo_delivery"] = {k:v for k,v in status.items() if k != "message_id"}
        save(base.PENDING, state)
    return 0 if status["status"] in ("confirmed", "preview_only_no_text_alert") else 1


if __name__ == "__main__":
    raise SystemExit(main())
