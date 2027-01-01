"""Deterministic, Korean-language Treasury positioning photo report.

All displayed financial observations are the same verified data used by the
existing text report. No raster-model inference or OCR is used for numbers.
"""
from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal, ROUND_HALF_UP

from market_time_windows import subtract_calendar_months
from treasury_trend_plot import (
    BLUE, BOLD, GREEN, INK, MARGIN, MUTED, NAVY, RED, REGULAR, WHITE, WIDTH,
    Page, dated_values, matches_endpoint, trend_plot,
)
from us_positioning_fx import checked_fx


def _integer(n):
    if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) or n != int(n):
        raise ValueError("contract count must be a finite integer")
    return int(n)

def _fmt(n, signed=False):
    return f"{_integer(n):+,}" if signed else f"{_integer(n):,}"

def _delta(n, precision=1):
    value = round(float(n), precision)
    return f"{value if value else 0:+.{precision}f}"

def repo_krw(repo, fx):
    snap = checked_fx(fx, repo["dvp_date"])
    if snap is None:
        return None
    rate = Decimal(snap["krw_per_usd"])
    eok = (Decimal(str(repo["dvp_value"])) * rate / Decimal(100_000_000)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP)
    jo, rest = divmod(abs(int(eok)), 10000)
    sign = "-" if eok < 0 else ""
    if not jo:
        return f"약 {sign}{rest:,}억원"
    return f"약 {sign}{jo:,}조 {rest:,}억원" if rest else f"약 {sign}{jo:,}조원"

def _validate_positions(rows):
    required = ("2년", "5년", "10년", "30년", "초장기(UB)")
    for name in required:
        x = rows[name]
        lng, short, net, oi, prior, delta, ld, sd = (
            _integer(x[k]) for k in ("long", "short", "net", "oi", "previous_net",
                                    "net_change", "long_change", "short_change"))
        if (min(lng, short) < 0 or oi <= 0 or net != lng-short or
                net-prior != delta or ld-sd != delta or
                abs(net/oi*100 - float(x["net_oi_pct"])) > 1e-6):
            raise ValueError("Treasury image position arithmetic mismatch: "+name)

def _anchor(mapping, month):
    # JSON serialization may turn integer month keys into string keys.
    return mapping.get(month) or mapping.get(str(month))

def rate_cells(anchors, value_key, current, precision):
    result = []
    for n in (1, 2, 3):
        a = _anchor(anchors, n)
        if current is None or not a or not a.get("row") or a["row"].get(value_key) is None:
            result.append(["확인 불가", "목표 "+str(a.get("target_date", "미확인") if a else "미확인")])
            continue
        value = float(a["row"][value_key])
        change = (float(current)-value)*100
        result.append([f"{value:.{precision}f}%", _delta(change)+"bp",
                       "목표 "+a["target_date"], "관측 "+a["observation_date"]])
    return result

def _position_notional(contracts, label, fx):
    """Nominal face value, not a cash movement or a marked-to-market value."""
    try:
        rate = Decimal(str(fx["krw_per_usd"]))
        dt.date.fromisoformat(fx["date"])
        if not rate.is_finite() or rate <= 0:
            raise ValueError("invalid H.10 rate")
        face = Decimal(200000 if label == "2년" else 100000)
        trillion = (Decimal(_integer(contracts)) * face * rate / Decimal(10**12)).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP)
        return f"{trillion:+,.1f}조원" if trillion else "0.0조원"
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return "원화 환산 확인 불가"


def _repo_usd_line(amount, fx, date):
    krw = repo_krw({"dvp_value": amount, "dvp_date": date}, fx)
    return f"{amount / 1e12:,.2f}조달러 ({krw or '원화 환산 확인 불가'})"


def _position_panels(page, cftc, fx):
    names = {"2년": "2년 ZT", "5년": "5년 ZF", "10년": "10년 ZN",
             "30년": "30년 ZB", "초장기(UB)": "초장기 UB"}
    page.para("레버리지 펀드 순포지션", size=36, bold=True, color=NAVY, gap=1)
    page.para("CFTC 주간 관측 · 순포지션 = 롱 빼기 숏 · 차트마다 별도 축(천 계약)",
              size=25, color=MUTED, gap=4)
    for name, label in names.items():
        row = cftc["rows"][name]
        separate_report = (row.get("previous_report_date") and
                           row.get("previous_report_date") != row.get("weekly_comparison_date"))
        height = 198 if separate_report else 168
        y = page.y
        page.draw.rounded_rectangle((MARGIN, y, WIDTH - MARGIN, y + height), radius=17, fill=WHITE)
        left = MARGIN + 20
        page.text(left, y + 11, f"{label}  ·  OI {row['net_oi_pct']:+.1f}%", 27, NAVY, True)
        current_krw = _position_notional(row["net"], name, fx)
        direction = "순숏" if row["net"] < 0 else "순롱" if row["net"] > 0 else "중립"
        page.text(left, y + 47, f"{direction} {abs(row['net']):,}계약 ({current_krw})", 27, INK, True)
        change_krw = _position_notional(row["net_change"], name, fx)
        change_color = RED if row["net_change"] < 0 else BLUE if row["net_change"] > 0 else MUTED
        page.text(left, y + 85, f"주간 {_fmt(row['net_change'], True)}계약 ({change_krw})",
                  24, change_color, True)
        page.text(left, y + 117, f"롱 {_fmt(row['long_change'], True)}  ·  숏 {_fmt(row['short_change'], True)}",
                  23, MUTED)
        comparison = row.get("weekly_comparison") or {}
        metrics = comparison.get("metrics") or {}
        if metrics:
            ranks = "  ·  ".join(
                f"{label} P{metrics[key]['percentile']:.1f}" for label, key in
                (("순변화", "net_change"), ("롱", "long_change"), ("숏", "short_change"))
            )
            page.text(left, y + 143, ranks, 21, MUTED)
        elif comparison:
            page.text(left, y + 143, f"과거 변동 비교 대기 · {comparison['sample_n']}주 확인", 21, MUTED)
        if separate_report:
            delta = row["published_previous_report_changes"]["net_change"]
            page.text(left, y + 168, f"직전 보고 순변화 {_fmt(delta, True)}계약", 21, MUTED)
        history = dated_values(row.get("trend_history"), "net", end=cftc["latest"])
        plotted = [(day, None if value is None else value / 1000) for day, value in history]
        if not matches_endpoint(history, cftc["latest"], row["net"]):
            plotted = []
        trend_plot(page, (670, y + 8, WIDTH - MARGIN - 10, y + height - 8), [(BLUE, plotted)],
                   gap_days=9, precision=0)
        page.y += height + 10
    if fx:
        rate = float(fx["krw_per_usd"])
        different = " · CFTC와 기준일 다름" if fx["date"] != cftc["latest"] else ""
        page.para(f"액면 환산 · 연준 H.10 {fx['date']} · 1달러={rate:,.2f}원{different}",
                  size=23, color=MUTED, gap=0)
        page.para(f"계약당 액면 · ZT 20만달러 (약 {200000 * rate / 1e8:.2f}억원) · "
                  f"나머지 10만달러 (약 {100000 * rate / 1e8:.2f}억원)",
                  size=23, color=MUTED, gap=0)
    else:
        page.para("연준 H.10 환율 확인 대기", size=24, color=MUTED, gap=0)
    page.para("주간 변화는 순포지션 증감의 액면 환산입니다. 상품별 규모는 별도로 읽습니다.",
              size=23, color=MUTED, gap=4)
    page.para("P는 직전 최대 156주 변동 규모의 백분위 · P90 이상 상위 10%, P97.5 이상 상위 2.5%",
              size=23, color=MUTED, gap=3)


def _rate_comparisons(page, verification):
    curve = verification["treasury_curve_monthly_comparisons"]
    repo = verification["repo"]
    specifications = [
        ("2년", verification.get("treasury_2y"), curve.get("2Y"), "2Y", 2),
        ("10년", verification["treasury_10y"], curve.get("10Y"), "10Y", 2),
        ("30년", verification["treasury_30y"], curve.get("30Y"), "30Y", 2),
        ("SOFR", {"yield": repo["sofr"]}, repo["monthly_comparisons"]["sofr"], "SOFR", 2),
        ("TGCR", {"yield": repo["tgcr"]}, repo["monthly_comparisons"]["tgcr"], "TGCR", 2),
    ]
    rows = []
    for name, current, anchors, key, precision in specifications:
        cells = [[(name, NAVY, True)]]
        for values in rate_cells(anchors or {}, key, (current or {}).get("yield"), precision):
            if len(values) == 4:
                value, delta, target, actual = values
                cells.append([(f"{value}  ({delta})", INK, True),
                              (f"{target} / {actual}", MUTED, False)])
            else:
                cells.append([(value, MUTED, False) for value in values])
        rows.append(cells)
    page.para("달력월 비교 · 괄호는 현재에서 과거를 뺀 값", size=29, bold=True, color=NAVY, gap=2)
    page.table(["지표", "1개월 전", "2개월 전", "3개월 전"], [135, 403, 403, 403], rows, size=22)
    page.para("목표일이 휴일이면 최대 7일 전의 공식 관측일 사용 · 빈 날짜는 보간하지 않음",
              size=23, color=MUTED, gap=4)


def render_image(verification, text, path):
    """Show the verified series used by the same alert on a single PNG."""
    cftc, repo, cls = (verification[key] for key in ("cftc", "repo", "classification"))
    _validate_positions(cftc["rows"])
    rate_date = verification["treasury_30y"]["date"]
    page = Page()
    page.para("미 국채 포지셔닝 Watch", size=54, bold=True, color=NAVY, gap=2)
    page.para(f"CFTC {cftc['latest']} (주간 비교 {cftc['previous']}) · 국채 {rate_date} · 레포 {repo['date']}",
              size=27, color=MUTED, gap=7)
    previous_report = next(iter(cftc["rows"].values())).get("previous_report_date")
    if previous_report and previous_report != cftc["previous"]:
        page.para(f"직전 보고 {previous_report} · 주간 변화는 위 주간 비교일 기준", size=23, color=MUTED, gap=3)
    page.card("이번 주 · 핵심 2·5·10·30년", cls["overall"],
              f"{cls['technical']}  ·  {cls['technical_reason']}")
    _position_panels(page, cftc, verification.get("h10_fx"))

    page.para("미 재무부 국채금리 (%)", size=36, bold=True, color=NAVY, gap=2)
    rate_history = verification.get("treasury_curve_history")
    rate_series = []
    for i, (key, suffix, color) in enumerate((("2Y", "2y", GREEN), ("10Y", "10y", BLUE), ("30Y", "30y", RED))):
        current = verification.get(f"treasury_{suffix}")
        label = f"{key}  {current['yield']:.2f}%" if current else f"{key} 확인 대기"
        page.text(MARGIN + 15 + i * 264, page.y, label, 26, color, True)
        points = dated_values(rate_history, key, start=subtract_calendar_months(rate_date, 3).isoformat(),
                             end=rate_date)
        if current and matches_endpoint(points, current["date"], current["yield"]):
            rate_series.append((color, points))
    page.y += 39
    trend_plot(page, (MARGIN, page.y, WIDTH - MARGIN, page.y + 228), rate_series)
    page.y += 247

    page.para("레포 조달금리 (%)", size=36, bold=True, color=NAVY, gap=1)
    page.text(MARGIN + 15, page.y, f"SOFR {repo['sofr']:.2f}%", 26, BLUE, True)
    page.text(MARGIN + 310, page.y, f"TGCR {repo['tgcr']:.2f}%", 26, GREEN, True)
    page.text(MARGIN + 600, page.y, f"{repo['state']} · SOFR 전일 {_delta(repo['move_bp'], 0)}bp",
              26, NAVY, True)
    page.y += 39
    start = subtract_calendar_months(repo["date"], 3).isoformat()
    pair = [(color, dated_values(repo.get("trend_history"), key, start=start, end=repo["date"]))
            for key, color in (("SOFR", BLUE), ("TGCR", GREEN))]
    trend_plot(page, (MARGIN, page.y, WIDTH - MARGIN, page.y + 205), pair)
    page.y += 222

    fx = verification.get("dvp_fx")
    dvp_date = repo["dvp_date"]
    page.para(f"DVP 레포 총거래액 · {dvp_date}", size=33, color=NAVY, bold=True, gap=1)
    page.para(_repo_usd_line(repo["dvp_value"], fx, dvp_date), size=29, color=NAVY, bold=True, gap=0)
    if comparison := repo.get("dvp_prior20"):
        page.para(f"직전 20회 중앙값 {_repo_usd_line(comparison['median_usd'], fx, dvp_date)}"
                  f" · 차이 {comparison['difference_pct']:+.1f}% · P{comparison['percentile']:.0f}",
                  size=23, color=MUTED, gap=0)
        page.para(f"거래액 비교 기간 {comparison['from']}~{comparison['through']}",
                  size=23, color=MUTED, gap=0)
    else:
        page.para("직전 20회 비교 확인 불가", size=23, color=MUTED, gap=0)
    verified_fx = checked_fx(fx, dvp_date)
    if verified_fx:
        rate = float(verified_fx["krw_per_usd"])
        page.para(f"차트 조원 · ECOS {dvp_date} · 1달러={rate:,.2f}원 · 일간 총거래 규모",
                  size=23, color=MUTED, gap=2)
    else:
        rate = 1.0
        page.para("차트 조달러 · 원화 환산 확인 불가 · 일간 총거래 규모",
                  size=23, color=MUTED, gap=2)
    dvp = dated_values(repo.get("dvp_trend_history"), "usd", end=dvp_date)
    dvp = [(day, None if value is None else value * rate / 1e12) for day, value in dvp]
    trend_plot(page, (MARGIN, page.y, WIDTH - MARGIN, page.y + 173), [(BLUE, dvp)],
               precision=0 if verified_fx else 2)
    page.y += 191
    _rate_comparisons(page, verification)

    page.para("30년 관찰선(사용자 제공) · 상단 5.59% / 5.78% / 6.00% · 하단 5.25% / 5.15%",
              size=24, color=NAVY, bold=True, gap=0)
    page.para("계약 액면, 레포 거래액, 국채금리는 서로 다른 지표입니다. 베이시스·CTD·DV01은 별도 확인이 필요합니다.",
              size=23, color=MUTED, gap=0)
    page.para(f"CFTC TFF · 미 재무부 · NY Fed/OFR · 연준 H.10 · ECOS   |   조회 {verification['checked_at_kst'][:16].replace('T', ' ')} KST",
              size=22, color=MUTED, gap=0)
    return {**page.finish(path), "chart_format": "cftc-rate-repo-trends-v1"}
