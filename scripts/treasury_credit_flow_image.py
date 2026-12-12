"""Render the Treasury daily chart from the watcher's validated source data."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import exchange_calendars

from market_time_windows import subtract_calendar_months
from treasury_trend_plot import (
    BLUE, GREEN, INK, MARGIN, MUTED, NAVY, RED, WHITE, WIDTH,
    Page, dated_values, matches_endpoint, trend_plot,
)

PNG_NAME = "treasury_credit_flow_chart.png"
DATA_NAME = "treasury_credit_flow_chart_data.json"
VERSION = "treasury-credit-trends-v1"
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
    scale = float(rate or 1) / 1e12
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
        trend_plot(page, (664, y + 8, WIDTH - MARGIN - 10, y + height - 8), plot_series, zero=True)
        page.y += height + 8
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
        trend_plot(page, (left, y + 35, left + width, y + 233), [(color, points)], precision=0)
    page.y += 250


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
        trend_plot(page, (left, y + 98, left + width, y + 282), points)
    page.y += 293
    page.para("BEI = 10년 명목금리에서 실질금리를 뺀 값 · 조달금리 원천 OFR/NY Fed",
              size=23, color=MUTED, gap=5)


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
               [(color, data["rates"][key]) for color, key in ((GREEN, "2Y"), (BLUE, "10Y"), (RED, "30Y"))])
    page.y += 323
    _etf_section(page, data, rate)
    _credit_section(page, data)
    _funding_and_real(page, data)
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
