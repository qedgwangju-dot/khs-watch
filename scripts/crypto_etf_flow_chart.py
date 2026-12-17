from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager, patches


def number(v):
    return Decimal(str(v))


def to_eok(usd_m, rate):
    return (number(usd_m) * number(rate) / Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def krw_text(usd_m, rate):
    eok = int(to_eok(usd_m, rate))
    sign = "-" if eok < 0 else "+" if eok > 0 else ""
    jo, remain = divmod(abs(eok), 10000)
    if jo:
        return f"{sign}{jo:,}조 {remain:,}억원" if remain else f"{sign}{jo:,}조원"
    return f"{sign}{remain:,}억원"


def usd_text(value):
    return f"{number(value):+,.1f}백만달러"


def amount_label(value, rate):
    base = usd_text(value)
    if rate is None:
        return f"{base} (원화 환산 확인 불가)"
    return f"{base} (약 {krw_text(value, rate)})"


def krw_note(value, rate):
    return f"(약 {krw_text(value, rate)})" if rate is not None else "원화 환산 확인 불가"


def validate_fx(fx, etf_date):
    rate = number(fx["rate_krw_per_usd"])
    age = (date.fromisoformat(etf_date) - date.fromisoformat(fx["date"])).days
    if not Decimal(800) <= rate <= Decimal(2500) or not 0 <= age <= 7:
        raise ValueError("verified FX on or before ETF date within seven days is required")
    if not fx["source"].startswith("한국은행 ECOS"):
        raise ValueError("ECOS FX provenance is required")
    return rate


def sign_label(value):
    v = number(value)
    return "순유입" if v > 0 else "순유출" if v < 0 else "중립"


def direction(current, previous):
    current, previous = number(current), number(previous)
    if current < 0 and previous < 0:
        return "순유출 규모 " + ("확대" if current < previous else "축소" if current > previous else "동일")
    if current > 0 and previous > 0:
        return "순유입 규모 " + ("확대" if current > previous else "축소" if current < previous else "동일")
    return f"{sign_label(previous)} → {sign_label(current)}"


def source_number(value):
    value = str(value).strip().replace(",", "")
    if value.startswith("(") and value.endswith(")"):
        return -Decimal(value[1:-1])
    return Decimal(value)


def source_row_coverage(item, ticker_count):
    cells = item.get("source_cells", [])
    if len(cells) != ticker_count + 1:
        raise ValueError(f"source cell count mismatch: {item['date']}")
    missing = {"", "-", "none"}
    fund_cells = cells[:-1]
    reported = [None if str(value).strip().lower() in missing else source_number(value)
                for value in fund_cells]
    if not any(value is not None for value in reported):
        raise ValueError(f"no ETF fund values were reported: {item['date']}")
    total_cell = cells[-1]
    if str(total_cell).strip().lower() in missing:
        raise ValueError(f"daily source total is missing: {item['date']}")
    source_total = source_number(total_cell)
    subtotal = sum((value for value in reported if value is not None), Decimal(0))
    if source_total != number(item["total_usd_m"]) or abs(subtotal - source_total) > Decimal(".6"):
        raise ValueError(f"daily fund sum mismatch: {item['date']}")
    return sum(value is not None for value in reported)


def missing_source_tickers_by_date(rows, ticker_order):
    missing_by_date = {}
    missing_cells = {"", "-", "none"}
    for item in rows:
        labels = item.get("ticker_labels") or ticker_order
        if len(labels) != len(ticker_order):
            raise ValueError(f"ticker label count mismatch: {item['date']}")
        missing_by_date[item["date"]] = [
            ticker for ticker, value in zip(labels, item["source_cells"][:-1])
            if str(value).strip().lower() in missing_cells
        ]
    return missing_by_date


def panel(fig, x, y, w, h, color="white", radius=0.012):
    fig.add_artist(patches.FancyBboxPatch(
        (x, y), w, h, boxstyle=f"round,pad=0.003,rounding_size={radius}",
        linewidth=0, facecolor=color, edgecolor="none", transform=fig.transFigure, zorder=-1))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--series", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--font")
    parser.add_argument("--fx-log", type=Path)
    parser.add_argument("--run-id")
    args = parser.parse_args()
    state = json.loads(args.state.read_text(encoding="utf-8"))
    evidence = json.loads(args.series.read_text(encoding="utf-8"))
    etf, rows = state["btc_etf"], evidence["rows"]
    if os.getenv("GITHUB_ACTIONS") and not args.run_id:
        raise ValueError("current workflow run ID is required")
    if args.run_id and (not evidence.get("run_id") or evidence["run_id"] != args.run_id):
        raise ValueError("chart rows do not belong to the current workflow run")
    if any(str(error).startswith("btc_etf:") for error in state.get("errors", [])):
        raise ValueError("fresh BTC ETF source collection did not succeed")
    fx = None
    if args.fx_log:
        observations = []
        deferred = []
        for line in args.fx_log.read_text(encoding="utf-8").splitlines():
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(value, dict):
                continue
            if {"rate", "date", "source"} <= value.keys():
                observations.append(value)
            elif value.get("krw_conversion") == "deferred":
                deferred.append(value)
        if len(observations) == 1 and not deferred:
            raw_fx = observations[0]
            if raw_fx.get("requested_date") != etf["date"]:
                raise ValueError("FX request date differs from ETF source date")
            fx = {"rate_krw_per_usd": raw_fx["rate"], "date": raw_fx["date"], "source": raw_fx["source"]}
        elif not observations and len(deferred) == 1:
            if deferred[0].get("requested_date") != etf["date"] or not str(deferred[0].get("reason") or "").strip():
                raise ValueError("FX deferral does not match the ETF source date")
        else:
            raise ValueError("date-matched FX observation or explicit matching deferral is required")
    else:
        fx = evidence.get("fx")
        if not isinstance(fx, dict):
            raise ValueError("date-matched FX observation is unavailable")
    rate = validate_fx(fx, etf["date"]) if fx is not None else None
    if len(rows) < 10 or len({x["date"] for x in rows}) != len(rows):
        raise ValueError("missing or duplicate source dates")
    rows = sorted(rows, key=lambda x: x["date"])
    if rows[-1]["date"] != etf["date"]:
        raise ValueError("latest source date differs from alert")
    ticker_count = len(evidence.get("ticker_order", []))
    if ticker_count < 1:
        raise ValueError("ETF ticker order is missing")
    coverage_by_date = {item["date"]: source_row_coverage(item, ticker_count) for item in rows}
    partial_dates = {day for day, reported in coverage_by_date.items() if reported < ticker_count}
    for name in ("1m", "2m", "3m"):
        w = etf["windows"][name]
        if not w.get("valid"):
            # Daily verified rows can still be charted if month history is not verified.
            continue
        if w.get("value_usd_m") is None:
            raise ValueError(f"{name} window is marked valid without a value")
        selected = [x for x in rows if w["start"] <= x["date"] <= w["end"]]
        if len(selected) != int(w["trading_days"]):
            raise ValueError(f"{name} interval is incomplete")
        observed_partial = sorted(x["date"] for x in selected if x["date"] in partial_dates)
        declared_partial = sorted(w.get("partial_dates", []))
        if observed_partial != declared_partial or len(declared_partial) != int(w.get("partial_days", 0)):
            raise ValueError(f"{name} partial-source coverage differs from alert state")
        if sum(number(x["total_usd_m"]) for x in selected) != number(w["value_usd_m"]):
            raise ValueError(f"{name} total does not match alert state")
    for name, data in (("prev5", rows[-10:-5]), ("last5", rows[-5:])):
        if [x["date"] for x in data] != etf[name + "_dates"]:
            raise ValueError(f"{name} dates differ from alert state")
        if [number(x["total_usd_m"]) for x in data] != [number(x) for x in etf[name + "_values_usd_m"]]:
            raise ValueError(f"{name} values differ from alert state")
    if sum(number(x["total_usd_m"]) for x in rows[-5:]) != number(etf["last5_usd_m"]):
        raise ValueError("recent five-day total mismatch")
    if sum(number(x["total_usd_m"]) for x in rows[-10:-5]) != number(etf["prev5_usd_m"]):
        raise ValueError("previous five-day total mismatch")

    candidates = [args.font, os.getenv("CRYPTO_CHART_FONT"),
                  "/usr/share/fonts/truetype/nanum/NanumGothic.ttf", r"C:\Windows\Fonts\malgun.ttf"]
    font_path = next((Path(x) for x in candidates if x and Path(x).is_file()), None)
    if font_path is None:
        raise ValueError("a Korean-capable font is unavailable")
    font_manager.fontManager.addfont(str(font_path))
    font_name = font_manager.FontProperties(fname=str(font_path)).get_name()
    plt.rcParams.update({"font.family": font_name, "axes.unicode_minus": False, "font.size": 11})
    navy, ink, muted = "#122542", "#182942", "#60738b"
    red, red_light, green = "#b44e55", "#f8e6e7", "#21836e"
    fig = plt.figure(figsize=(10, 13.4), dpi=160, facecolor="#f1f4f9")
    fig.patches.append(patches.Rectangle((0, .895), 1, .105, transform=fig.transFigure,
                                        facecolor=navy, edgecolor="none", zorder=-1))
    fig.text(.045, .987, "미국 비트코인 현물 ETF · 자금흐름", fontsize=23, weight="bold", color="white", va="top")
    fig.text(.046, .943, f"{rows[0]['date']} ~ {rows[-1]['date']}  ·  최근 {len(rows)}거래일  ·  Farside 집계",
             fontsize=12.5, color="#c8d6e8")
    valid_window_values = [
        etf["windows"][key]["value_usd_m"] for key in ("1m", "2m", "3m")
        if etf["windows"][key].get("valid") and etf["windows"][key].get("value_usd_m") is not None
    ]
    window_directions = [sign_label(value) for value in valid_window_values]
    if len(window_directions) == 3:
        period_text = ("1·2·3개월 모두 " + window_directions[0] if len(set(window_directions)) == 1
                       else "1·2·3개월 방향 혼재")
    elif not window_directions:
        period_text = "기간 비교 확인 불가"
    elif len(set(window_directions)) == 1:
        period_text = "확인된 기간 " + window_directions[0] + " · 일부 확인 불가"
    else:
        period_text = "확인된 기간 방향 혼재 · 일부 확인 불가"
    five_direction = direction(etf["last5_usd_m"], etf["prev5_usd_m"])
    banner_color = "#ffc4c4" if number(etf["last5_usd_m"]) < 0 else "#a9e6d4"
    recent_partial_days = sum(day in partial_dates for day in etf["last5_dates"])
    coverage_banner = f" · 잠정, {recent_partial_days}일 일부 종목 미보고" if recent_partial_days else " · 보고 확인"
    fig.text(.046, .906, f"최근 5거래일 {five_direction}{coverage_banner}  |  {period_text}",
             fontsize=14.5, weight="bold", color=banner_color)

    names = [("1m", "최근 1개월"), ("2m", "최근 2개월"), ("3m", "최근 3개월")]
    for idx, (key, label) in enumerate(names):
        x = .04 + idx * .312
        w = etf["windows"][key]
        panel(fig, x, .782, .296, .102)
        if not w.get("valid") or w.get("value_usd_m") is None:
            fig.text(x + .017, .862, label + " · 확인 불가", fontsize=13, weight="bold", color=muted)
            fig.text(x + .017, .836, "기간 원자료 검증 미완료", fontsize=11.2, color=muted)
            fig.text(x + .017, .812, "추정값 미표시", fontsize=9.8, color=muted)
            continue
        fig.text(x + .017, .862, label + " · " + sign_label(w["value_usd_m"]), fontsize=13, weight="bold", color=ink)
        value_color = red if number(w["value_usd_m"]) < 0 else green if number(w["value_usd_m"]) > 0 else ink
        fig.text(x + .017, .836, usd_text(w["value_usd_m"]), fontsize=15, weight="bold", color=value_color)
        fig.text(x + .017, .812, krw_note(w["value_usd_m"], rate), fontsize=11.2, color=ink)
        current_partial_days = int(w.get("partial_days", 0))
        prev_partial_days = int(w.get("prev_partial_days", 0))
        if current_partial_days and prev_partial_days:
            status_text = f"잠정 · 일부 미보고 현재 {current_partial_days}일 / 직전 {prev_partial_days}일"
        elif current_partial_days:
            status_text = f"잠정 · 일부 종목 미보고 {current_partial_days}일"
        elif prev_partial_days:
            status_text = f"현재 종목별 보고 확인 · 직전 미보고 {prev_partial_days}일"
        else:
            status_text = "현재·직전 종목별 보고 확인"
        fig.text(x + .017, .792, status_text, fontsize=8.2, color=muted)

    panel(fig, .04, .480, .92, .294)
    three_month_valid = bool(etf["windows"]["3m"].get("valid") and etf["windows"]["3m"].get("value_usd_m") is not None)
    cumulative_title = "① 3개월 누적 자금흐름" if three_month_valid else "① 검증된 관측기간 누적 자금흐름"
    fig.text(.060, .751, cumulative_title, fontsize=17, weight="bold", color=ink)
    cumulative_axis_unit = "조원(참고환산)" if rate is not None else "십억달러"
    cumulative_caption = (
        "시작 직전 누적을 0으로 놓고 공표된 일별 보고분 소계를 합산"
        if three_month_valid else
        "월별 기간 비교는 확인 불가 · 이 실행에서 검증된 일별 보고분만 연결"
    )
    fig.text(.060, .729, f"{cumulative_caption} · 단위 {cumulative_axis_unit}", fontsize=11, color=muted)
    ax = fig.add_axes([.095, .526, .83, .177])
    values = [number(x["total_usd_m"]) for x in rows]
    cumulative = []
    total = Decimal(0)
    for v in values:
        total += v
        cumulative.append(float(total * rate / Decimal(1000000)) if rate is not None else float(total / Decimal(1000)))
    xx = list(range(len(rows)))
    plot_x, plot_y = [-1] + xx, [0.0] + cumulative
    plot_partial = [False] + [day in partial_dates for day in [x["date"] for x in rows]]
    ax.fill_between(plot_x, plot_y, 0, where=[v >= 0 for v in plot_y], color="#dcefe8", alpha=.8)
    ax.fill_between(plot_x, plot_y, 0, where=[v <= 0 for v in plot_y], color="#f6e4e4", alpha=.8)
    for i in range(len(plot_x) - 1):
        partial_segment = plot_partial[i] or plot_partial[i + 1]
        ax.plot(plot_x[i:i + 2], plot_y[i:i + 2], color="#315e9d", linewidth=2.7,
                linestyle=(0, (4, 3)) if partial_segment else "-")
    partial_indices = [i for i, item in enumerate(rows) if item["date"] in partial_dates]
    if partial_indices:
        ax.scatter(partial_indices, [cumulative[i] for i in partial_indices], marker="^", s=52,
                   facecolor="#fff2d6", edgecolor="#b17b26", linewidth=1.4, zorder=3,
                   label="_nolegend_")
    ax.axhline(0, color="#9baabb", linewidth=1.1)
    latest_partial = rows[-1]["date"] in partial_dates
    if latest_partial:
        ax.scatter([xx[-1]], [cumulative[-1]], marker="^", s=82, facecolor="#fff2d6",
                   edgecolor="#b17b26", linewidth=1.7, zorder=4)
    else:
        ax.scatter([xx[-1]], [cumulative[-1]], s=80, facecolor="white", edgecolor="#315e9d", linewidth=2.5, zorder=3)
    cumulative_unit = "조원" if rate is not None else "십억달러"
    ax.annotate(f"현재 보고분 누계 {cumulative[-1]:+.2f}{cumulative_unit}", (xx[-1], cumulative[-1]), xytext=(-8, 12),
                textcoords="offset points", ha="right", fontsize=10, weight="bold", color="#315e9d",
                bbox={"boxstyle": "round,pad=0.18", "fc": "white", "ec": "none", "alpha": .94})
    boundaries = [etf["windows"][k]["start"] for k in ("2m", "1m")]
    indices = [0] + [next(i for i, r in enumerate(rows) if r["date"] >= boundary) for boundary in boundaries] + [len(rows)-1]
    indices = sorted(set(i for i in indices if 0 <= i < len(rows)))
    ax.set_xticks(indices, [rows[i]["date"][5:].replace("-", "/") for i in indices])
    ax.grid(axis="y", color="#dbe2eb", linewidth=.8)
    ax.tick_params(colors=muted, labelsize=9, length=0, pad=6)
    for sp in ax.spines.values(): sp.set_visible(False)
    fig.text(.060, .495, "▲·점선 = 일부 종목 미보고일. 누적선은 공표된 보고분 소계이며 미보고 종목 값을 0으로 채우지 않았습니다.", fontsize=9.4, color=muted)

    panel(fig, .04, .236, .92, .226)
    fig.text(.060, .438, f"② 최근 {len(rows[-10:])}개 관측일 · 일별 보고분 유입과 유출", fontsize=17, weight="bold", color=ink)
    bar_unit = "억원" if rate is not None else "백만달러"
    fig.text(.060, .417, f"초록 = 보고분 순유입   빨강 = 보고분 순유출   /// = 일부 종목 미보고  |  {bar_unit}", fontsize=9.8, color=muted)
    fig.text(.924, .417, f"최신 {amount_label(etf['total_usd_m'], rate)}",
             fontsize=10.2, color=red if number(etf['total_usd_m']) < 0 else green, ha="right")
    ax2 = fig.add_axes([.097, .276, .827, .119])
    recent = rows[-10:]
    bar = [float(to_eok(x["total_usd_m"], rate)) if rate is not None else float(number(x["total_usd_m"])) for x in recent]
    positions = list(range(len(recent)))
    bars = ax2.bar(positions, bar, color=[green if x > 0 else red for x in bar], width=.63)
    for patch, item in zip(bars, recent):
        if coverage_by_date[item["date"]] < ticker_count:
            patch.set_hatch("///")
            patch.set_edgecolor("#b17b26")
            patch.set_linewidth(1.0)
    ax2.axhline(0, color="#9baabb", linewidth=1)
    if len(recent) == 10:
        ax2.axvline(4.5, color="#b7c1cd", linestyle=(0, (3, 3)), linewidth=1)
    ax2.set_xticks(positions, [x["date"][5:].replace("-", "/") for x in recent], rotation=0)
    ax2.grid(axis="y", color="#dbe2eb", linewidth=.8)
    ax2.set_axisbelow(True)
    ax2.tick_params(colors=muted, labelsize=8.5, length=0, pad=5)
    ax2.yaxis.set_major_formatter(matplotlib.ticker.StrMethodFormatter("{x:,.0f}"))
    for sp in ax2.spines.values(): sp.set_visible(False)
    ymin = min(bar) * 1.29 if min(bar) < 0 else -1
    ymax = max(max(bar), abs(ymin) * .10) * 1.8
    ax2.set_ylim(ymin, ymax)
    for i, value in enumerate(bar):
        if i in (1, 5, 9):
            ax2.annotate(f"{value:+,.0f}", (i, value), xytext=(0, 7 if value >= 0 else -12),
                         textcoords="offset points", ha="center", fontsize=8.8,
                         color=green if value > 0 else red, weight="bold")
    bar_note = (
        "왼쪽 5일: 직전 구간   ·   오른쪽 5일: 최근 구간   ·   불완전일은 공표분 소계"
        if len(recent) == 10 else "표시된 관측일만 사용 · 불완전일은 공표분 소계"
    )
    fig.text(.060, .250, bar_note, fontsize=9.6, color=muted)

    panel(fig, .04, .112, .92, .106, "#e5ecf5")
    has_last5 = len(etf.get("last5_dates", [])) == 5
    has_prev5 = len(etf.get("prev5_dates", [])) == 5 and etf.get("prev5_usd_m") is not None
    fig.text(.060, .195, "최근 5일과 직전 5일 비교", fontsize=14, weight="bold", color=ink)
    if has_prev5 and has_last5:
        fig.text(.060, .171, f"직전  {amount_label(etf['prev5_usd_m'], rate)}",
                 fontsize=11.5, color=ink)
        five_color = red if number(etf["last5_usd_m"]) < 0 else green if number(etf["last5_usd_m"]) > 0 else ink
        fig.text(.060, .148, f"최근  {amount_label(etf['last5_usd_m'], rate)}  →  {five_direction}",
                 fontsize=11.5, weight="bold", color=five_color)
    else:
        fig.text(.060, .171, "최근 또는 직전 5거래일 원자료 비교 확인 불가",
                 fontsize=11.2, color=muted)
        if has_last5:
            last5_count = len(etf.get("last5_dates", []))
            fig.text(.060, .148, f"최근 {last5_count}개 검증 공표일 합계 {amount_label(etf['last5_usd_m'], rate)}",
                     fontsize=11.2, weight="bold", color=ink)
        else:
            fig.text(.060, .148, "5거래일 합계 표시 안 함", fontsize=11.2, color=muted)
    daily_direction = direction(etf["total_usd_m"], etf["prev_total_usd_m"])
    five_note = f"5일 합계: 직전 5일보다 {five_direction}" if has_prev5 and has_last5 else "5일 비교 확인 불가"
    fig.text(.060, .125, f"당일: 직전 거래일보다 {daily_direction}  ·  {five_note}", fontsize=10.4, color=muted)

    rates = state.get("rates", {})
    rates_failed = any(str(error).startswith("rates:") for error in state.get("errors", []))
    if rates_failed:
        fig.text(.045, .100, "미 국채 금리: 이번 실행에서 원천 검증되지 않아 이미지에 표시하지 않음", fontsize=10.2, color=muted)
    elif all(k in rates for k in ("date", "10y", "30y", "daily_10y_bp", "daily_30y_bp")):
        fig.text(.045, .100, f"미 국채 {rates['date']} · 10년 {rates['10y']:.2f}% ({rates['daily_10y_bp']:+.1f}bp)  |  30년 {rates['30y']:.2f}% ({rates['daily_30y_bp']:+.1f}bp)", fontsize=10.2, color=ink)
    if fx is not None:
        fx_note = " · ETF 기준일 직전 공식값" if fx["date"] != etf["date"] else ""
        fx_line = f"환율: 1달러 = {rate:,.2f}원 · 한국은행 ECOS · {fx['date']} 기준{fx_note}"
    else:
        fx_line = f"환율: 한국은행 ECOS 기준값 미확인 · {etf['date']} 기준 원화 환산 미표시"
    fig.text(.045, .085, fx_line, fontsize=10.2, color=ink)
    current_partial_labels = [label.removeprefix("최근 ") for key, label in names if etf["windows"][key].get("partial_days", 0)]
    prior_partial_labels = [label.removeprefix("최근 ") for key, label in names if etf["windows"][key].get("prev_partial_days", 0)]
    partial_notes = []
    if current_partial_labels:
        partial_notes.append("현재 " + "·".join(current_partial_labels) + " 구간은 일부 종목 미보고로 잠정")
    if prior_partial_labels:
        partial_notes.append("직전 " + "·".join(prior_partial_labels) + " 비교도 일부 종목 미보고로 잠정")
    if not partial_notes:
        partial_notes.append("기간별 흐름은 서로 겹치는 구간으로 계산")
    conversion_note = "같은 환율의 참고 환산" if rate is not None else "원화 환산은 확인되지 않아 달러 단위로만 표시"
    fig.text(.045, .071, f"{conversion_note}. {'; '.join(partial_notes)}", fontsize=9.2, color=muted)
    fig.text(.045, .057, f"출처: Farside 미국 현물 BTC ETF {len(evidence['ticker_order'])}개 합계 · 알림 조회 {state['updated_at_kst'][:16].replace('T', ' ')} KST", fontsize=9.2, color=muted)
    missing_by_date = missing_source_tickers_by_date(rows, evidence["ticker_order"])
    missing_detail = [f"{day[5:]} " + "·".join(tickers) for day, tickers in missing_by_date.items() if tickers]
    fig.text(.045, .043, f"미보고 종목: {'; '.join(missing_detail) if missing_detail else '없음'}", fontsize=8.0, color=muted)
    fig.text(.045, .029, f"Farside {ticker_count}개 ETF 보고분 합계 · ARKB는 2026-12-15부터 TBIT(동일 ETF) · ETF 흐름만으로 전체시장 자금이동·가격방향을 확정하지 않습니다. 1·2·3개월은 겹치는 구간이며 합산하지 않습니다.", fontsize=8.2, color=muted)
    if os.getenv("CRYPTO_CHART_CI_ARTIFACT") == "1":
        fig.text(.5, .009, "테스트 · 가상 수치 · 실제 발송 금지", ha="center", fontsize=10, weight="bold", color=red)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output, dpi=160, facecolor=fig.get_facecolor())
    plt.close(fig)
    print(json.dumps({"output": str(args.output), "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
                       "rows": len(rows), "partial_dates": sorted(partial_dates),
                       "coverage_latest": f"{coverage_by_date[rows[-1]['date']]}/{ticker_count}",
                       "fx_verified": rate is not None, "fx_date": fx["date"] if fx else None,
                       "currency_unit": "KRW" if rate is not None else "USD",
                       "missing_tickers_by_date": {day: tickers for day, tickers in missing_by_date.items() if tickers},
                       "periods": {k: (str(etf["windows"][k]["value_usd_m"]) if etf["windows"][k].get("valid") and etf["windows"][k].get("value_usd_m") is not None else "확인 불가") for k, _ in names},
                      "last5": str(etf['last5_usd_m']), "prev5": str(etf['prev5_usd_m'])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
