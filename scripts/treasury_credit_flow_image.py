"""Render the Treasury daily chart from the watcher's validated source data."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import exchange_calendars

from market_time_windows import subtract_calendar_months
from treasury_trend_plot import (
    BLUE, GREEN, INK, MARGIN, MUTED, NAVY, RED, WHITE, WIDTH,
    Page, dated_values, matches_endpoint, trend_plot,
)

PNG_NAME = "treasury_credit_flow_chart.png"
DATA_NAME = "treasury_credit_flow_chart_data.json"
VERSION = "treasury-credit-trends-v4-monthly-axis"
FUND_LABELS = {
    "SHY": "단기 국채", "IEF": "중기 국채", "TLT": "장기 국채",
    "LQD": "투자등급 회사채", "HYG": "고수익 회사채",
}
ETF_COLORS = (BLUE, "#7256A0", GREEN, "#9A592B", RED)


def _positive_decimal(raw):
    try:
        value = Decimal(str(raw))
        return value if value.is_finite() and value > 0 else None
    except (InvalidOperation, ValueError):
        return None


def etf_flows(ticker, source, history, sessions):
    """Recompute estimates from matching official rows on consecutive sessions."""
    observations = {}
    conflicts = set()
    valid_dates = set(sessions)
    for row in history:
        day = row.get("date")
        if day not in valid_dates or row.get("ticker") != ticker or row.get("source") != source:
            continue
        if row.get("nav_date") != day or row.get("shares_date") != day:
            continue
        shares = _positive_decimal(row.get("shares"))
        nav = _positive_decimal(row.get("nav"))
        if shares is None or nav is None:
            continue
        value = (shares, nav)
        if day in observations and observations[day] != value:
            conflicts.add(day)
        observations[day] = value
    for day in conflicts:
        observations.pop(day, None)

    daily = []
    for previous, day in zip(sessions, sessions[1:]):
        value = None
        if day in observations and previous in observations:
            shares, nav = observations[day]
            value = ((shares - observations[previous][0]) * nav).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP,
            )
        daily.append((day, value))

    result = []
    for index, (day, value) in enumerate(daily):
        window = daily[max(0, index - 4):index + 1]
        complete = len(window) == 5 and all(amount is not None for _, amount in window)
        rolling = sum(amount for _, amount in window) if complete else None
        result.append({"date": day, "daily_usd": None if value is None else float(value),
                       "five_usd": None if rolling is None else float(rolling)})
    return result


def build_data(*, curve, previous, curve_history, funds, history, fx, checked_at_kst, extras):
    date = curve["date"]
    start = subtract_calendar_months(date, 3)
    calendar = exchange_calendars.get_calendar("XNYS")
    sessions = [day.date().isoformat() for day in
                calendar.sessions_in_range(start - dt.timedelta(days=15), date)]
    series = {}
    current = {}
    for ticker in FUND_LABELS:
        fund = funds[ticker]
        if not sessions or sessions[-1] != date or fund.get("date") != date:
            raise ValueError(f"ETF chart date is not aligned with the Treasury report: {ticker}")
        series[ticker] = [row for row in etf_flows(ticker, fund["source"], history[ticker], sessions)
                          if row["date"] >= start.isoformat()]
        current[ticker] = {key: fund.get(key) for key in ("date", "source", "oas_date", "oas_bps")}

    oas = {}
    for ticker in ("LQD", "HYG"):
        asof = current[ticker]["oas_date"]
        rows = [{"date": row.get("oas_date"), "bps": row.get("oas_bps")}
                for row in history[ticker] if row.get("source") == current[ticker]["source"]]
        oas[ticker] = dated_values(rows, "bps", start=start.isoformat(), end=asof) if asof else []
        if not matches_endpoint(oas[ticker], asof, current[ticker]["oas_bps"]):
            oas[ticker] = []

    rates = {}
    for tenor in ("2Y", "10Y", "30Y"):
        points = dated_values(curve_history, tenor, start=start.isoformat(), end=date)
        rates[tenor] = points if matches_endpoint(points, date, curve.get(tenor)) else []

    return {
        "version": VERSION, "date": date, "start": start.isoformat(), "checked_at_kst": checked_at_kst,
        "curve": curve, "previous_curve": previous, "rates": rates,
        "funds": current, "etf": series, "oas": oas, "fx": fx,
        "overview": extras.get("overview"),
        "repo": extras.get("repo"), "real_yield": extras.get("real_yield"),
    }


def _legend(page, values, *, spacing):
    for index, (label, color) in enumerate(values):
        x = MARGIN + 16 + index * spacing
        page.draw.line((x, page.y + 14, x + 31, page.y + 14), fill=color, width=6)
        page.text(x + 40, page.y, label, 25, color, True)
    page.y += 36


def _amount(value, rate):
    if value is None:
        return "자료 확인 대기"
    usd = f"{value / 1e6:+,.1f}백만달러" if value else "0.0백만달러"
    if not rate:
        return f"{usd} (원화 환산 확인 불가)"
    eok = Decimal(str(value)) * rate / Decimal(10**8)
    eok = int(eok.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return f"{usd} (약 {eok:+,}억원)" if eok else f"{usd} (약 0억원)"


def _direction(value):
    if value is None:
        return "확인 대기", MUTED
    return ("설정", RED) if value > 0 else ("환매", BLUE) if value < 0 else ("중립", MUTED)


def _etf_section(page, data, rate):
    date = data["date"]
    page.para(f"국채·회사채 ETF 설정·환매 추정 · {date}", size=36, color=NAVY, bold=True, gap=1)
    unit = "조원" if rate else "조달러 · 원화 환산 확인 불가"
    page.para(f"최근 5거래일 이동 합계 ({unit}) · 이력 공백은 빈칸 · 세로축은 ETF별",
              size=24, color=MUTED, gap=4)
    page.para("주식시장 해석은 참고이며, ETF 설정·환매 추정액은 주식 순매매가 아닙니다.",
              size=22, color=MUTED, gap=3)
    scale = float(rate or 1) / 1e12
    stock_notes = {
        "SHY": "(설정 추정액이 늘면: 단기 국채 선호·방어 수요가 커졌을 수 있어 주식엔 중립 또는 부담; 환매 추정액이 늘면: 반대일 수 있으나 위험선호 확정은 아님)",
        "IEF": "(설정 추정액이 늘면: 중기 국채 선호가 커졌을 수 있음; 주식 영향은 금리·경기 전망에 따라 달라짐. 환매 추정액이 늘면: 반대 가능)",
        "TLT": "(설정 추정액이 늘면: 장기채 수요 강화 가능; 금리 하락도 동반되면 성장주 할인율 부담 완화에 도움. 환매 추정액이 늘면: 반대 가능)",
        "LQD": "(설정 추정액이 늘면: 우량 회사채 수요 강화 가능; 신용스프레드 축소도 동반되면 주식에 우호적일 수 있음. 환매 추정액·스프레드 확대는 부담 가능)",
        "HYG": "(설정 추정액이 늘면: 고수익채 수요·위험선호 강화 가능, 주식에 우호적일 수 있음. 환매 추정액·스프레드 확대는 신용 우려와 주식 부담 가능)",
    }
    for index, (ticker, label) in enumerate(FUND_LABELS.items()):
        points = data["etf"][ticker]
        latest = points[-1] if points and points[-1]["date"] == date else {}
        daily, five = latest.get("daily_usd"), latest.get("five_usd")
        daily_word, daily_color = _direction(daily)
        five_word, five_color = _direction(five)
        fund_color = ETF_COLORS[index]
        plot_series = [(fund_color, [
            (row["date"], None if row["five_usd"] is None else row["five_usd"] * scale) for row in points
        ])]
        y = page.y
        height = 132
        page.draw.rounded_rectangle((MARGIN, y, WIDTH - MARGIN, y + height), radius=13, fill=WHITE)
        page.text(MARGIN + 20, y + 10, f"{ticker}   {label}", 28, fund_color, True)
        page.text(MARGIN + 20, y + 51, f"일간 {daily_word}  {_amount(daily, rate)}", 24, daily_color, True)
        page.text(MARGIN + 20, y + 86, f"5일 {five_word}  {_amount(five, rate)}", 24, five_color, True)
        trend_plot(page, (664, y + 8, WIDTH - MARGIN - 10, y + height - 8),
                   plot_series, zero=True, monthly_ticks=True)
        page.y += height + 8
        page.para(f"{ticker} 주식 영향 {stock_notes[ticker]}", size=21, color=MUTED, indent=8, gap=1)
    page.para("iShares 발행좌수 증감 × 해당일 기준가(NAV) · 추정치 · 거래일 양쪽 원자료가 맞을 때 계산",
              size=23, color=MUTED, gap=3)


def _credit_section(page, data):
    page.para("신용스프레드 OAS · bp", size=35, color=NAVY, bold=True, gap=1)
    page.para("옵션 효과를 조정한 국채 대비 금리차 · iShares ETF 보유채권 기준 · 세로축은 별도",
              size=24, color=MUTED, gap=4)
    y = page.y
    width = (WIDTH - 2 * MARGIN - 16) // 2
    for index, (ticker, color) in enumerate((("LQD", BLUE), ("HYG", RED))):
        left = MARGIN + index * (width + 16)
        points = data["oas"][ticker]
        desc = "확인 대기"
        if points and points[-1][1] is not None:
            day, value = points[-1]
            desc = f"{value:.1f}bp · {day}"
            earlier = [v for _, v in points[:-1] if v is not None]
            if earlier:
                desc += f" ({value - earlier[-1]:+.1f}bp)"
        page.text(left + 9, y, f"{ticker} {desc}", 27, color, True)
        trend_plot(page, (left, y + 35, left + width, y + 233), [(color, points)],
                   precision=0, monthly_ticks=True)
    page.y += 250
    page.para("LQD OAS (상승·확대: 우량 회사채의 추가 위험 보상이 커져 조달 여건과 주식에 부담일 수 있음; 하락·축소: 부담 완화 가능)",
              size=22, color=MUTED, gap=2)
    page.para("HYG OAS (상승·확대: 고수익 기업의 신용 우려가 커져 주식에 부담일 수 있음; 하락·축소: 위험 우려 완화 가능)",
              size=22, color=MUTED, gap=5)


def _funding_and_real(page, data):
    panes = [
        ("실질금리와 내재 물가", data.get("real_yield"), (("real", "10년 실질", BLUE), ("bei", "BEI", GREEN))),
        ("레포 조달금리", data.get("repo"), (("SOFR", "SOFR", BLUE), ("TGCR", "TGCR", GREEN))),
    ]
    y = page.y
    width = (WIDTH - 2 * MARGIN - 16) // 2
    for i, (title, source, keys) in enumerate(panes):
        left = MARGIN + i * (width + 16)
        page.text(left + 9, y, f"{title} (%)", 28, NAVY, True)
        if source:
            page.text(left + 9, y + 36, source["date"], 23, MUTED)
            for j, (key, name, color) in enumerate(keys):
                page.text(left + 9 + 229 * j, y + 66, f"{name} {source[key]:.2f}%", 23, color, True)
        points = [] if not source else [
            (color, dated_values(source["history"], key, start=data["start"], end=source["date"]))
            for key, _, color in keys
        ]
        trend_plot(page, (left, y + 98, left + width, y + 282), points, monthly_ticks=True)
    page.y += 293
    page.para("BEI = 10년 명목금리에서 실질금리를 뺀 값 · 조달금리 원천 OFR/NY Fed",
              size=23, color=MUTED, gap=5)
    page.para("실질금리 (상승: 미래 이익의 현재가치를 낮추는 할인율 부담이 커져 성장주에 불리할 수 있음; 하락: 부담 완화 가능)",
              size=22, color=MUTED, gap=2)
    page.para("BEI (상승: 시장의 물가 보상률 상승으로 금리 부담이 커질 수 있음; 하락: 물가 부담 완화 가능. 경기 우려도 반영될 수 있어 방향 단정은 금물)",
              size=22, color=MUTED, gap=2)
    page.para("SOFR (상승: 담보부 단기 조달비용 상승으로 레버리지·주식에 부담일 수 있음; 하락: 조달 부담 완화 가능)",
              size=22, color=MUTED, gap=2)
    page.para("TGCR (상승: 국채 담보 초단기 조달금리 상승으로 자금 부담 가능; 하락: 완화 가능. 정책·담보 공급 영향도 받음)",
              size=22, color=MUTED, gap=5)


def _change_from_points(points, *, scale=1.0):
    """Return the latest adjacent-observation change, preserving missing gaps."""
    if not points or len(points) < 2:
        return None, None
    previous, latest = points[-2], points[-1]
    try:
        previous_day = dt.date.fromisoformat(previous[0])
        latest_day = dt.date.fromisoformat(latest[0])
        if not 0 < (latest_day - previous_day).days <= 4:
            return None, latest[0]
        previous_value, latest_value = previous[1], latest[1]
        if previous_value is None or latest_value is None:
            return None, latest[0]
        previous_value = float(previous_value)
        latest_value = float(latest_value)
        if not math.isfinite(previous_value) or not math.isfinite(latest_value):
            return None, latest[0]
    except (TypeError, ValueError, IndexError):
        return None, None
    return (latest_value - previous_value) * scale, latest[0]


def _validated_history(source, key, value_key, *, start):
    if not isinstance(source, dict):
        return []
    date = source.get("date")
    points = dated_values(source.get("history"), key, start=start, end=date)
    return points if matches_endpoint(points, date, source.get(value_key)) else []


def _history_change(source, key, value_key, *, start):
    points = _validated_history(source, key, value_key, start=start)
    return _change_from_points(points, scale=100.0)


def _sign_bp(value):
    if value is None:
        return None
    if value > 0.5:
        return 1
    if value < -0.5:
        return -1
    return 0


def _alignment_axis(signs, *, stable_is_supportive=False):
    if not signs or any(value is None for value in signs):
        return "unknown"
    if all(value <= 0 for value in signs) and (stable_is_supportive or any(value < 0 for value in signs)):
        return "supportive"
    if all(value >= 0 for value in signs) and any(value > 0 for value in signs):
        return "burden"
    if all(value == 0 for value in signs):
        return "neutral"
    return "mixed"


def _format_alignment_reading(label, change):
    delta_bp, date = change
    if delta_bp is None:
        return f"{label} 확인 대기"
    if delta_bp > 0.5:
        direction, amount = "↑", delta_bp
    elif delta_bp < -0.5:
        direction, amount = "↓", abs(delta_bp)
    else:
        direction, amount = "↔", 0.0
    suffix = f" · {str(date)[5:]}" if date else ""
    return f"{label} {direction} {amount:.0f}bp{suffix}"


def _equity_alignment(data):
    """Summarize three jointly interpreted axes without using nominal Treasury yields."""
    real_change = _history_change(
        data.get("real_yield"), "real", "real", start=data.get("start"),
    )
    oas_source = data.get("oas") or {}
    oas_changes = {
        ticker: _change_from_points(oas_source.get(ticker), scale=1.0)
        for ticker in ("LQD", "HYG")
    }
    repo_changes = {
        key: _history_change(data.get("repo"), key, key, start=data.get("start"))
        for key in ("SOFR", "TGCR")
    }
    real_sign = _sign_bp(real_change[0])
    credit_signs = [_sign_bp(oas_changes[ticker][0]) for ticker in ("LQD", "HYG")]
    funding_signs = [_sign_bp(repo_changes[key][0]) for key in ("SOFR", "TGCR")]
    axes = {
        "실질금리": "unknown" if real_sign is None else "supportive" if real_sign < 0 else "burden" if real_sign > 0 else "neutral",
        "신용스프레드": _alignment_axis(credit_signs, stable_is_supportive=True),
        "단기조달": _alignment_axis(funding_signs, stable_is_supportive=True),
    }
    supportive = sum(value == "supportive" for value in axes.values())
    burden = sum(value == "burden" for value in axes.values())
    available = sum(value != "unknown" for value in axes.values())
    if available == 3 and supportive == 3:
        status, status_color = "우호 조합 정렬 · 3/3축", GREEN
    elif available == 3 and burden == 3:
        status, status_color = "부담 조합 정렬 · 3/3축", RED
    elif available == 3 and supportive == 0 and burden == 0:
        status, status_color = "보합·혼조 · 한쪽으로 모이지 않음", MUTED
    else:
        status = f"혼조·확인 대기 · 우호 {supportive}/3축 · 부담 {burden}/3축 · 확인 가능 {available}/3축"
        status_color = MUTED
    readings = [
        _format_alignment_reading("실질금리", real_change),
        _format_alignment_reading("LQD OAS", oas_changes["LQD"]),
        _format_alignment_reading("HYG OAS", oas_changes["HYG"]),
        _format_alignment_reading("SOFR", repo_changes["SOFR"]),
        _format_alignment_reading("TGCR", repo_changes["TGCR"]),
    ]
    return {"status": status, "status_color": status_color, "axes": axes,
            "supportive_axes": supportive, "burden_axes": burden,
            "available_axes": available, "readings": readings}


def _relative_bp_series(points, *, scale=1.0):
    """Express each series as bp change from its first valid observation."""
    baseline = next((value for _, value in points if value is not None), None)
    if baseline is None:
        return [(date, None) for date, _ in points]
    return [(date, None if value is None else (value - baseline) * scale)
            for date, value in points]


def _equity_alignment_trend_series(data):
    start = data.get("start")
    series = []
    real_points = _validated_history(data.get("real_yield"), "real", "real", start=start)
    series.append((BLUE, "실질금리", _relative_bp_series(real_points, scale=100.0)))

    oas = data.get("oas") or {}
    for ticker, color in (("LQD", "#7256A0"), ("HYG", RED)):
        series.append((color, f"{ticker} OAS", _relative_bp_series(oas.get(ticker, []))))

    repo = data.get("repo")
    for key, color in (("SOFR", "#9A592B"), ("TGCR", GREEN)):
        points = _validated_history(repo, key, key, start=start)
        series.append((color, key, _relative_bp_series(points, scale=100.0)))
    return series


def _equity_alignment_trend(page, data):
    trend_series = _equity_alignment_trend_series(data)
    dates = [date for _, _, points in trend_series for date, _ in points]
    window = f"{min(dates)}~{max(dates)}" if dates else "기간 확인 대기"
    page.para(f"지표별 추세선 · {window}", size=29, color=NAVY, bold=True, gap=1)
    page.para("위 조합은 각 지표의 최근 관측 간 변화, 아래 선은 기간 첫 관측값 대비 변화입니다. 두 방향은 다를 수 있습니다.",
              size=19, color=MUTED, gap=1)
    series_by_name = {name: (color, points) for color, name, points in trend_series}

    def last_delta(name):
        points = series_by_name[name][1]
        return next((value for _, value in reversed(points) if value is not None), None)

    def category(values):
        if not values or any(value is None for value in values):
            return "확인 대기", MUTED
        if all(value <= 0.5 for value in values) and any(value < -0.5 for value in values):
            return "하락·부담 완화 가능", GREEN
        if all(value >= -0.5 for value in values) and any(value > 0.5 for value in values):
            return "상승·부담 가능", RED
        if all(abs(value) <= 0.5 for value in values):
            return "보합", MUTED
        return "혼조", MUTED

    def plot_group(title, names):
        values = [last_delta(name) for name in names]
        direction, color = category(values)
        details = " · ".join(
            f"{name} {value:+.0f}bp" if value is not None else f"{name} 확인 대기"
            for name, value in zip(names, values)
        )
        page.para(f"{title} · {details} · {direction}", size=23, color=color, bold=True, gap=0)
        if len(names) > 1:
            _legend(page, [(name, series_by_name[name][0]) for name in names], spacing=300)
        plot_height = 202
        trend_plot(page, (MARGIN, page.y, WIDTH - MARGIN, page.y + plot_height),
                   [(series_by_name[name][0], series_by_name[name][1]) for name in names],
                   zero=True, precision=0, monthly_ticks=True)
        page.y += plot_height + 14

    plot_group("10년 실질금리 · 첫 관측 대비", ["실질금리"])
    plot_group("회사채 신용스프레드 OAS · 첫 관측 대비", ["LQD OAS", "HYG OAS"])
    plot_group("단기 조달금리 · 첫 관측 대비", ["SOFR", "TGCR"])
    page.para("세로축은 각 그래프의 첫 관측값 대비 bp 변화입니다. 위쪽은 해당 지표 상승, 아래쪽은 하락입니다. 중간 날짜는 달력축 눈금이며 그 날짜의 관측값 표시는 아닙니다. 관측 공백은 선으로 잇지 않습니다. 실질금리·신용스프레드·조달금리 하락은 부담 완화에 보탬이 될 수 있지만 경기·정책 맥락과 함께 봐야 하며 단독 매매 신호는 아닙니다.",
              size=20, color=MUTED, gap=1)


def _alignment_card(page, x, y, width, *, title, condition, explanation, accent, background):
    condition_lines = page.wrap(condition, width - 58, 28, True)
    explanation_lines = page.wrap(explanation, width - 58, 21)
    height = 26 + 38 + len(condition_lines) * 36 + len(explanation_lines) * 29 + 20
    page.draw.rounded_rectangle((x, y, x + width, y + height), radius=18, fill=background)
    page.draw.rounded_rectangle((x, y, x + 9, y + height), radius=4, fill=accent)
    yy = y + 16
    page.text(x + 24, yy, title, 24, accent, True)
    yy += 36
    for line in condition_lines:
        page.text(x + 24, yy, line, 28, NAVY, True)
        yy += 36
    for line in explanation_lines:
        page.text(x + 24, yy, line, 21, MUTED)
        yy += 29
    return height


def _equity_alignment_section(page, data):
    summary = _equity_alignment(data)
    page.para("함께 보면 · 주식시장 방향 조합", size=35, color=NAVY, bold=True, gap=1)
    page.para("명목 국채금리 하나로 방향을 정하지 않고, 실질금리·신용스프레드·단기조달 여건을 함께 봅니다.",
              size=23, color=MUTED, gap=5)
    page.para(f"최근 관측 조합: {summary['status']}", size=27,
              color=summary["status_color"], bold=True, gap=4)
    page.para("  |  ".join(summary["readings"]), size=21, color=MUTED, gap=7)
    width = (WIDTH - 2 * MARGIN - 16) // 2
    x_left, x_right = MARGIN, MARGIN + width + 16
    y = page.y
    left_height = _alignment_card(
        page, x_left, y, width,
        title="주식에 우호적일 수 있는 조합",
        condition="실질금리 ↓ + LQD·HYG OAS ↔/↓\nSOFR·TGCR ↔/↓",
        explanation="할인율 부담, 신용 위험 보상, 단기 조달 부담이 함께 낮아지는지 확인합니다.",
        accent=GREEN, background="#E5F3ED",
    )
    right_height = _alignment_card(
        page, x_right, y, width,
        title="주식에 부담이 커질 수 있는 조합",
        condition="실질금리 ↑ + LQD·HYG OAS ↔/↑\nSOFR·TGCR ↔/↑",
        explanation="할인율·신용 우려·자금 조달 비용이 동시에 커지는지 확인합니다.",
        accent=RED, background="#F8E9E7",
    )
    page.y = y + max(left_height, right_height) + 8
    page.para("혼재·미확인 항목이 있으면 방향 판정은 보류합니다. 국채금리 하락은 경기 우려를 반영할 수도 있고, ETF 설정·환매 추정은 주식 순매수가 아닙니다.",
              size=21, color=MUTED, gap=4)
    _equity_alignment_trend(page, data)
    return summary


def render_image(data, path):
    page = Page()
    rate = _positive_decimal(data["fx"].get("rate"))
    page.para("미 국채·회사채 방향성 일일 보고", size=51, color=NAVY, bold=True, gap=2)
    page.para(f"국채·ETF {data['date']}  ·  실제 관측 이력 기준  ·  지표별 최신 날짜 별도",
              size=26, color=MUTED, gap=7)
    if data.get("overview"):
        page.para(data["overview"], size=33, color=NAVY, bold=True, gap=6)
    current, prior = data["curve"], data["previous_curve"] or {}
    page.para("미 재무부 국채금리 (%)", size=35, color=NAVY, bold=True, gap=1)
    legends = []
    for key, label, color in (("2Y", "2년", GREEN), ("10Y", "10년", BLUE), ("30Y", "30년", RED)):
        value, old = current.get(key), prior.get(key)
        legend = f"{label} {value:.2f}%" if value is not None else f"{label} 확인 대기"
        if value is not None and old is not None:
            legend += f" ({(value - old) * 100:+.0f}bp)"
        legends.append((legend, color))
    _legend(page, legends, spacing=402)
    trend_plot(page, (MARGIN, page.y, WIDTH - MARGIN, page.y + 306),
               [(color, data["rates"][key]) for color, key in ((GREEN, "2Y"), (BLUE, "10Y"), (RED, "30Y"))],
               monthly_ticks=True)
    page.y += 323
    _etf_section(page, data, rate)
    _credit_section(page, data)
    _funding_and_real(page, data)
    _equity_alignment_section(page, data)
    if rate:
        fx = data["fx"]
        basis_date = str(fx["date"]).split()[0]
        page.para(f"환율 1달러={rate:,.2f}원 · {fx['source']} · {basis_date} · 모든 관측점에 같은 환율 적용",
                  size=23, color=MUTED, gap=0)
    page.para(f"원천 확인 {data['checked_at_kst'][:16].replace('T', ' ')} KST · 세부 기간 비교와 해석은 본문 참조",
              size=22, color=MUTED, gap=0)
    return {**page.finish(path), "chart_format": VERSION}


def write_chart(out_dir, **inputs):
    data = build_data(**inputs)
    render = render_image(data, out_dir / PNG_NAME)
    raw = (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    (out_dir / DATA_NAME).write_bytes(raw)
    return {"png_sha256": render["sha256"], "data_sha256": hashlib.sha256(raw).hexdigest(),
            "format": VERSION, "width": render["width"], "height": render["height"]}

