#!/usr/bin/env python3
"""Render the current CTA alert's own validated observations as two readable images."""
import argparse
import calendar
from datetime import date, datetime
import html
import json
import math
from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageFont

W, H = 1200, 1690
BG, WHITE, NAVY, INK = '#eef3f9', '#ffffff', '#102440', '#172b48'
MUTED, BLUE, ORANGE, RED, GREEN = '#526980', '#2568aa', '#c17524', '#be4b55', '#197e69'
GRID, PANEL = '#d8e1ec', '#edf3f8'


def font(size, bold=False):
    options = ([r'C:\Windows\Fonts\malgunbd.ttf', '/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf']
               if bold else [r'C:\Windows\Fonts\malgun.ttf', '/usr/share/fonts/truetype/nanum/NanumGothic.ttf'])
    for name in options:
        if Path(name).is_file():
            return ImageFont.truetype(name, size)
    raise RuntimeError('Korean font unavailable; chart withheld')


def number(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def iso_day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return None


def cftc_day(value):
    try:
        return datetime.strptime(str(value), '%B %d, %Y').date()
    except ValueError:
        return iso_day(value)


def plain(value):
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', str(value or ''))).split())


def fx_from_alert(body):
    """Use only the rate and source basis already in this exact alert."""
    body = html.unescape(re.sub(r'<[^>]+>', ' ', body))
    m = re.search(r'환율 기준:\s*([^\n]*?),\s*1달러\s*=\s*([\d,]+(?:\.\d+)?)원', body)
    if not m:
        return None, None
    value = float(m.group(2).replace(',', ''))
    basis = ' '.join(m.group(1).split())
    if not (500 <= value <= 3000) or not re.search(r'20\d{2}[-./]\d{2}[-./]\d{2}', basis):
        return None, None
    return value, basis


def notional(contracts, fx, dollar_multiplier=100_000, label='액면'):
    value = number(contracts)
    multiplier = number(dollar_multiplier)
    if value is None or fx is None or multiplier is None or multiplier <= 0:
        return '원화 환산 확인 불가'
    return f'{label} 약 {abs(value) * multiplier * fx / 1e12:,.1f}조원'


def point_list(current_date, current_value, comparisons):
    """Reject inconsistent comparison entries; never bridge missing observations."""
    latest = iso_day(current_date)
    current = number(current_value)
    if latest is None or current is None:
        return []
    points = []
    for months in (3, 2, 1):
        item = (comparisons or {}).get(str(months))
        if not isinstance(item, dict):
            continue
        day, value, delta = iso_day(item.get('date')), number(item.get('value')), number(item.get('change'))
        if day is None or value is None or delta is None or day >= latest:
            continue
        year, zero_month = divmod(latest.year * 12 + latest.month - 1 - months, 12)
        month = zero_month + 1
        target = date(year, month, min(latest.day, calendar.monthrange(year, month)[1]))
        if day > target or (target - day).days > 7:
            continue
        if not math.isclose(value + delta, current, rel_tol=1e-10, abs_tol=1e-6):
            continue
        points.append((day, value, f'{months}개월 전'))
    points.append((latest, current, '현재'))
    points.sort(key=lambda p: p[0])
    return points if len({p[0] for p in points}) == len(points) else []


def delta_text(value, unit='bp'):
    value = number(value)
    if value is None:
        return '확인 불가'
    if unit == 'bp':
        n = value * 100
        return f'{n:+.1f}bp' + (' 상승' if n > 0 else ' 하락' if n < 0 else ' 보합')
    n = int(value)
    return f'{n:+,}계약'


def position_word(value):
    value = number(value)
    if value is None:
        return '확인 불가'
    return ('순숏 ' if value < 0 else '순롱 ' if value > 0 else '중립 ') + f'{abs(int(value)):,}계약'


def short_direction(current, delta):
    current, delta = number(current), number(delta)
    if current is None or delta is None:
        return '방향 확인 불가'
    previous = current - delta
    if previous < 0 and current == 0:
        return '순숏 해소 · 중립'
    if previous > 0 and current == 0:
        return '순롱 해소 · 중립'
    if previous == 0 and current < 0:
        return '중립에서 순숏으로 전환'
    if previous == 0 and current > 0:
        return '중립에서 순롱으로 전환'
    if previous > 0 > current:
        return '순롱에서 순숏으로 전환'
    if previous < 0 < current:
        return '순숏에서 순롱으로 전환'
    if current < 0:
        return '순숏 확대' if delta < 0 else '순숏 축소' if delta > 0 else '순숏 변화 없음'
    return '순롱 확대' if delta > 0 else '순롱 축소' if delta < 0 else '변화 없음'


def monthly_change_label(change):
    """Render a verified percentage-point change as basis points and direction."""
    change = number(change)
    if change is None:
        return '1개월 변화 확인 불가'
    bp = change * 100
    arrow = '↑' if bp > 0 else '↓' if bp < 0 else '↔'
    return f'{bp:+.1f}bp{arrow}'


def rate_equity_effect(change):
    """Plain-language, conditional stock-market context for Treasury yields."""
    change = number(change)
    if change is None:
        return '미 국채 10년 금리 변화 확인 불가 · 주식 영향 판정 보류.'
    if change > 0:
        return '10년 금리↑: 할인율·기업 조달비용 부담이 커져 주식, 특히 성장주에 부담이 될 수 있습니다.'
    if change < 0:
        return '10년 금리↓: 할인율 부담 완화로 주식에 우호적일 수 있음. 다만 경기·신용 악화발 하락은 예외입니다.'
    return '10년 금리 보합: 금리 변화만으로 주식시장 영향 방향을 가리기 어렵습니다.'


def repo_equity_effect(change):
    """Plain-language, conditional stock-market context for overnight repo rates."""
    change = number(change)
    if change is None:
        return 'SOFR 익일물 조달금리 변화 확인 불가 · 영향 판정 보류.'
    if change > 0:
        return 'SOFR↑: 담보 익일물 조달비용이 올라 레버리지·위험선호에 부담이 될 수 있습니다.'
    if change < 0:
        return 'SOFR↓: 단기 조달 부담이 완화될 수 있지만 주식 상승을 보장하지는 않습니다.'
    return 'SOFR 보합: 조달금리 변화만으로 주식시장 영향 방향을 가리기 어렵습니다.'


def weekly_position_components(row):
    """Return CFTC weekly long/short changes only when both source fields exist."""
    row = row or {}
    net = number(row.get('leveraged_net_wow'))
    short = number(row.get('leveraged_short_wow'))
    if net is None or short is None or not net.is_integer() or not short.is_integer():
        return None
    # Δ(long-short) = Δlong - Δshort, so Δlong = Δnet + Δshort.
    return {'net': int(net), 'long': int(net + short), 'short': int(short)}


def bond_rate_position_summary(yield_change, current, delta):
    """Compare the observed monthly yield move with the weekly CFTC position move."""
    yield_change, current, delta = number(yield_change), number(current), number(delta)
    if yield_change is None or current is None or delta is None:
        return '10Y 금리·CFTC 주간 변화의 비교 자료가 부족해 현재 방향 판정은 보류합니다.'
    position_direction = short_direction(current, delta)
    position_pressure = 1 if position_direction in ('순숏 확대', '중립에서 순숏으로 전환') else \
        -1 if position_direction in ('순숏 축소', '순숏에서 순롱으로 전환') else 0
    if yield_change > 0:
        rate_impact = '금리 상승은 주식, 특히 성장주에 부담이 될 수 있음'
        yield_direction = 1
    elif yield_change < 0:
        rate_impact = '금리 하락은 할인율 부담을 덜어 주식에 우호적일 수 있으나 경기 악화발은 예외'
        yield_direction = -1
    else:
        rate_impact = '금리 보합만으로 주식 영향 방향을 가리기 어려움'
        yield_direction = 0
    if position_pressure > 0:
        position_impact = 'CFTC 주간 순숏 확대(금리 상방 압력 잠재)'
    elif position_pressure < 0:
        position_impact = 'CFTC 주간 순숏 축소(금리 부담 완화 가능성)'
    else:
        position_impact = f'CFTC 주간 {position_direction}'
    if position_pressure == 0 or yield_change == 0:
        return (f'10Y 금리 1개월 {delta_text(yield_change)} · {position_impact} · '
                f'{rate_impact}; 종합 방향 판정 보류.')
    if (yield_change > 0) != (position_pressure > 0):
        return (f'10Y 금리 1개월 {delta_text(yield_change)}({rate_impact}) · {position_impact} → '
                '기간이 달라 신호가 엇갈립니다. 주식 방향 판정 보류.')
    return (f'10Y 금리 1개월 {delta_text(yield_change)}({rate_impact}) · {position_impact} → '
            '같은 방향의 관찰입니다. CFTC만으로 금리·주가 추세를 확정할 수 없습니다.')


def nq_position_equity_effect(current, delta, price, oi_change, official):
    current, delta = number(current), number(delta)
    price, oi_change = number(price), number(oi_change)
    if current is None or delta is None:
        return 'NQ CFTC 포지션 변화 확인 불가 · 숏커버 판정 보류.'
    direction = short_direction(current, delta)
    if not official or price is None or oi_change is None:
        return f'NQ {direction} · 같은 거래일 공식 가격·OI가 확인되기 전 숏커버와 주식 방향은 판정 보류.'
    oi_label = f'{int(oi_change):+,}' if oi_change.is_integer() else f'{oi_change:+,.1f}'
    price_up, oi_down = price > 0, oi_change < 0
    if price_up and oi_down and direction in ('순숏 축소', '순숏에서 순롱으로 전환'):
        return f'NQ 가격 {price:+.2f}%·OI {oi_label}계약 · 가격↑·OI↓·순숏 축소가 함께 보여 숏커버 가능성과 부합하지만 확정은 아닙니다.'
    condition = '가격↑·OI↓ 조건 미충족' if price_up and not oi_down else '가격↑·OI↓ 조건 확인 대기'
    return f'NQ {direction} · 가격 {price:+.2f}%·OI {oi_label}계약, {condition} · 주식 방향/숏커버 미확인.'


class Page:
    def __init__(self, number_label, checked):
        self.im = Image.new('RGB', (W, H), BG)
        self.d = ImageDraw.Draw(self.im)
        self.d.rectangle((0, 0, W, 180), fill=NAVY)
        self.text(52, 28, '미 국채 CTA · 시장 방향', 43, WHITE, True)
        self.text(55, 100, f'{number_label}  |  조회 {checked or "확인 불가"}', 24, '#c0d1e6')

    def text(self, x, y, text, size, fill=INK, bold=False):
        self.d.text((x, y), str(text), font=font(size, bold), fill=fill, stroke_width=0)

    def card(self, box, fill=WHITE):
        self.d.rounded_rectangle(box, radius=20, fill=fill)

    def wrapped(self, x, y, text, width, size=25, fill=MUTED, bold=False, gap=7, max_lines=3):
        f = font(size, bold)
        words = str(text).split()
        lines, line = [], ''
        for word in words:
            candidate = (line + ' ' + word).strip()
            if self.d.textlength(candidate, font=f) > width and line:
                lines.append(line)
                line = word
            else:
                line = candidate
        if line:
            lines.append(line)
        if len(lines) > max_lines:
            raise RuntimeError(f'Chart text exceeds {max_lines} lines; image withheld')
        for line in lines:
            self.d.text((x, y), line, font=f, fill=fill)
            y += size + gap
        return y


def draw_yield_plot(page, yld):
    p = page
    p.card((34, 645, 1166, 1082))
    p.text(62, 665, '10년물 금리 · 공식 관측점 비교', 31, INK, True)
    values = point_list(yld.get('date'), yld.get('yield'), yld.get('monthly_comparisons'))
    if len(values) < 2:
        p.text(65, 815, '기간별 공식 비교값 확인 불가', 30, MUTED, True)
        return
    xs = [120 + i * 300 for i in range(len(values))]
    vals = [x[1] for x in values]
    low, high = min(vals), max(vals)
    pad = max((high-low)*.3, .08)
    low, high = low-pad, high+pad
    ys = [int(968 - (v-low)/(high-low)*200) for v in vals]
    for yy in (750, 850, 950):
        p.d.line((100, yy, 1090, yy), fill=GRID, width=2)
    # A line is drawn only when all three comparison anchors are present.
    if len(values) == 4:
        p.d.line(list(zip(xs, ys)), fill=BLUE, width=6)
    for x, yy, (day, value, label) in zip(xs, ys, values):
        p.d.ellipse((x-9, yy-9, x+9, yy+9), fill=WHITE, outline=BLUE, width=5)
        p.text(x-54, yy-49, f'{value:.3f}%', 24, BLUE, True)
        p.text(x-48, 982, day.strftime('%m/%d'), 23, MUTED)
        p.text(x-45, 1016, label, 22, MUTED)
    p.text(63, 1045, '표시된 네 관측점만 연결하며, 구간 내 변동은 생략합니다.', 20, MUTED)


def draw_position_plot(page, top, points):
    """Plot only verified monthly CFTC anchors; never bridge a missing month."""
    if not points:
        page.text(80, top + 28, '검증된 포지션 관측값이 없어 추세선을 표시하지 않습니다.', 18, MUTED)
        return
    x0, x1 = 105, 1090
    y0, y1 = top + 4, top + 74
    values = [value for _, value, _ in points]
    observed_low, observed_high = min(values), max(values)
    low, high = observed_low, observed_high
    if low == high:
        padding = max(abs(low) * 0.08, 1)
    else:
        padding = max((high - low) * 0.15, 1)
    low, high = low - padding, high + padding
    ys = [int(y1 - (value - low) / (high - low) * (y1 - y0)) for value in values]
    for fraction in (0, 0.5, 1):
        yy = int(y0 + fraction * (y1 - y0))
        page.d.line((x0, yy, x1, yy), fill=GRID, width=2)
    if observed_low < 0 < observed_high:
        zero_y = int(y1 - (0 - low) / (high - low) * (y1 - y0))
        page.d.line((x0, zero_y, x1, zero_y), fill='#8799ad', width=3)
        page.text(66, zero_y - 19, '0', 16, INK, True)
    span = (points[-1][0] - points[0][0]).days
    xs = [int(x0 + ((day - points[0][0]).days / span if span else i / max(len(points)-1, 1)) * (x1 - x0))
          for i, (day, _, _) in enumerate(points)]
    month_by_label = {label: int(label[0]) if label[:1].isdigit() else 0 for _, _, label in points}
    for index in range(1, len(points)):
        before, after = points[index-1][2], points[index][2]
        if month_by_label[before] - month_by_label[after] == 1:
            page.d.line((xs[index-1], ys[index-1], xs[index], ys[index]), fill=BLUE, width=4)
    for x, yy, (day, _, label) in zip(xs, ys, points):
        page.d.ellipse((x-6, yy-6, x+6, yy+6), fill=WHITE, outline=BLUE, width=4)
        page.text(x-31, top+79, day.strftime('%m/%d'), 16, MUTED)
    page.text(64, top+97, '월별 공식 비교점 · 순롱(+) / 순숏(−) · 빠진 달은 연결하지 않음', 15, MUTED)


def series_rows(page, top, label, current_date, current, comparisons, fx, multiplier, amount_label, weekly_delta):
    p = page
    p.card((34, top, 1166, top + 502))
    p.text(62, top+19, label, 30, INK, True)
    p.text(63, top+66, f'기준일 {current_date or "확인 불가"} · CFTC 레버리지펀드 순포지션', 22, MUTED)
    points = point_list(current_date, current, comparisons)
    if not points:
        p.text(65, top+172, '비교자료 확인 불가', 29, MUTED, True)
        return
    by_label = {z[2]: z for z in points}
    for idx, label2 in enumerate(('3개월 전', '2개월 전', '1개월 전', '현재')):
        y = top + 105 + idx * 61
        row = by_label.get(label2)
        p.d.rounded_rectangle((62, y, 1138, y+55), radius=9, fill=PANEL if label2 != '현재' else '#e5f0fa')
        p.text(78, y+7, label2, 20, MUTED, True)
        if row is None:
            p.text(270, y+7, '확인 불가', 22, MUTED)
            continue
        d, value, _ = row
        p.text(215, y+7, d.strftime('%m/%d'), 20, MUTED)
        amount = notional(value, fx, multiplier, amount_label) if multiplier is not None else '원화 환산 보류'
        p.text(330, y+6, position_word(value) + f' ({amount})', 22, INK, True)
        if label2 != '현재':
            m = label2[0]
            item = (comparisons or {}).get(m) or {}
            delta = number(item.get('change'))
            if delta is not None:
                converted = notional(delta, fx, multiplier, amount_label) if multiplier is not None else '원화 환산 보류'
                p.text(338, y+31, f'현재와 비교: {delta_text(delta, "contracts")} ({converted}) · {short_direction(current, delta)}', 17, MUTED)
        elif number(weekly_delta) is not None:
            converted = notional(weekly_delta, fx, multiplier, amount_label) if multiplier is not None else '원화 환산 보류'
            p.text(338, y+31, f'전주 대비: {delta_text(weekly_delta, "contracts")} ({converted}) · {short_direction(current, weekly_delta)}', 17, MUTED)
    draw_position_plot(p, top+354, points)


def render(snapshot, body, output_dir):
    if not isinstance(snapshot, dict):
        raise ValueError('snapshot missing')
    fx, basis = fx_from_alert(body)
    yld = snapshot.get('yield10') or {}
    cftc = snapshot.get('cftc') or {}
    cdate = cftc_day(cftc.get('report_date'))
    ten_date = cdate.isoformat() if cdate else None
    markets = cftc.get('markets') or {}
    ten = markets.get('10Y') or {}
    cross = snapshot.get('nasdaq_cross_asset') or {}
    nq = cross.get('nq_cftc') or {}
    nq_history = cross.get('history_3y') or {}
    nq_verified = bool(nq_history.get('verified_current') and cross.get('nq_history_fresh') and cross.get('nq_crosscheck_match'))
    nq_price = cross.get('nq_price') or {}
    nq_settlement = number(nq_price.get('price'))
    nq_price_date = iso_day(nq_price.get('trade_date'))
    nq_official = bool(cross.get('nq_price_fresh') and cross.get('nq_price_official') and
                       nq_price.get('official') and nq_price_date and nq_settlement and nq_settlement > 0)
    nq_multiplier = nq_settlement * 20 if nq_official else None
    monthly = snapshot.get('monthly_trends') or {}
    checked = str(snapshot.get('checked_kst') or '').replace('T', ' ')[:16]
    if checked:
        checked += ' KST'
    label = plain(cross.get('label')).replace('⚪', '').replace('🟡', '').replace('🔥', '').strip() or '채권→나스닥 이중 숏 스퀴즈 확인 불가'
    one = Page('1 / 2 · 현재 상태', checked)
    one.card((34, 200, 1166, 330), '#e4edf7')
    one.wrapped(65, 218, label, 1060, 31, INK, True, max_lines=2)
    fresh = '자료 신선도 통과' if cross.get('data_fresh') is True else '자료 신선도 확인 필요'
    one.text(65, 278, fresh + ' · 공식 가격과 같은 거래일 미결제약정(OI)을 함께 확인합니다.', 21, MUTED)
    one.text(65, 305, 'CFTC Leveraged Funds는 CTA만 따로 집계한 수치가 아닙니다.', 18, MUTED)
    one.card((34, 350, 580, 625))
    one.text(62, 374, '미 국채 10년 금리', 28, MUTED, True)
    val = number(yld.get('yield'))
    one.text(62, 418, f'{val:.3f}%' if val is not None else '확인 불가', 51, INK, True)
    one.text(65, 490, f'기준 {yld.get("date") or "확인 불가"}', 23, MUTED)
    y1 = (yld.get('monthly_comparisons') or {}).get('1') or {}
    y1_bp = number(y1.get('change'))
    yield_color = RED if y1_bp is not None and y1_bp > 0 else GREEN if y1_bp is not None and y1_bp < 0 else BLUE
    one.text(65, 534, '1개월 대비 ' + monthly_change_label(y1.get('change')), 24, yield_color, True)
    one.card((600, 350, 1166, 625))
    one.text(630, 374, 'CFTC 10년물 포지션', 28, MUTED, True)
    one.text(630, 420, position_word(ten.get('leveraged_net')), 32, INK, True)
    one.text(630, 475, f'({notional(ten.get("leveraged_net"), fx)})', 24, MUTED)
    td = number(ten.get('leveraged_net_wow'))
    one.wrapped(630, 523, '1주 ' + delta_text(td, 'contracts') + f' ({notional(td, fx)})', 505, 20, BLUE, True, max_lines=2)
    one.text(630, 575, f'{ten_date or "날짜 확인 불가"} · ' + short_direction(ten.get('leveraged_net'), td), 21, MUTED)
    one.text(630, 600, 'CFTC Leveraged Funds · CTA 단독 자료 아님', 17, MUTED)
    draw_yield_plot(one, yld)
    one.card((34, 1103, 1166, 1310))
    one.text(63, 1126, '단기자금 시장 · NY Fed', 29, INK, True)
    repo = snapshot.get('repo') or {}
    for x, key in zip((66, 405, 750), ('SOFR', 'BGCR', 'TGCR')):
        item = repo.get(key) or {}
        rate = number(item.get('rate'))
        one.text(x, 1175, key, 24, MUTED, True)
        one.text(x, 1210, f'{rate:.2f}%' if rate is not None else '확인 불가', 30, INK, True)
        one.text(x, 1256, str(item.get('date') or '기준일 불명'), 20, MUTED)
    one.text(65, 1282, 'SOFR·BGCR·TGCR: 담보 익일물 조달금리', 18, MUTED)
    one.card((34, 1330, 1166, 1660), '#e3ebf4')
    one.text(62, 1351, '쉽게 읽기 · 주식시장 영향', 28, INK, True)
    y1_change = (yld.get('monthly_comparisons') or {}).get('1') or {}
    sofr_change = (((monthly.get('repo') or {}).get('SOFR') or {}).get('1') or {}).get('change')
    current_context = (
        f"현재 1개월 변화: 미 국채 10Y {monthly_change_label(y1_change.get('change'))} · "
        f"SOFR {monthly_change_label(sofr_change)}"
    )
    if number(y1_change.get('change')) is not None and number(sofr_change) is not None:
        opposed = (float(y1_change['change']) > 0) != (float(sofr_change) > 0)
        current_context += ' → 두 금리 신호가 엇갈려 주식 영향은 혼조·방향 판정 보류.' if opposed else ' → 같은 방향 변화지만 주가 방향을 확정하지는 않습니다.'
    else:
        current_context += ' · 일부 변화 확인 불가, 종합 방향 판정 보류.'
    y = one.wrapped(62, 1390, current_context, 1070, 21, NAVY, True, gap=3, max_lines=2)
    y = one.wrapped(62, y + 2, rate_equity_effect(y1_change.get('change')), 1070, 20, INK, gap=3, max_lines=2)
    y = one.wrapped(62, y + 2, repo_equity_effect(sofr_change), 1070, 20, INK, gap=3, max_lines=2)
    y = one.wrapped(62, y + 2, '어느 한 지표만으로 주가 방향을 단정하지 않습니다.', 1070, 18, MUTED, gap=2, max_lines=1)
    y = one.wrapped(62, y + 2, '자료: 미 재무부 · CFTC TFF · NY Fed · 비교 기준일은 지표별로 다릅니다.', 1070, 17, MUTED, gap=0, max_lines=1)
    if y > 1640:
        raise RuntimeError('Equity-impact explanation exceeds first CTA image bounds')

    two = Page('2 / 2 · 포지션 변화', checked)
    series_rows(two, 200, '① 미 국채 10년물', ten_date, ten.get('leveraged_net'), ((monthly.get('cftc') or {}).get('10Y') or {}), fx, 100_000, '액면', ten.get('leveraged_net_wow'))
    nq_date = cftc_day(nq.get('report_date'))
    series_rows(two, 727, '② 나스닥100 선물 · NASDAQ MINI', nq_date.isoformat() if nq_date else None,
                nq.get('leveraged_net') if nq_verified else None,
                nq_history.get('monthly_net') if nq_verified else {}, fx, nq_multiplier, '명목',
                nq.get('leveraged_net_wow') if nq_verified else None)
    two.card((34, 1250, 1166, 1660), '#e3ebf4')
    two.text(62, 1273, '쉽게 읽기 · 포지션 변화와 주식 영향', 27, INK, True)
    ten_components = weekly_position_components(ten)
    nq_components = weekly_position_components(nq) if nq_verified else None
    def component_text(label, row, components):
        if components is None:
            return f'{label} CFTC 주간 롱·숏 변화 확인 불가 · 순포지션 해석 보류.'
        movement = short_direction(row.get('leveraged_net'), components['net'])
        return (f"{label} CFTC 주간: 롱 {components['long']:+,} · 숏 {components['short']:+,} · "
                f"순변화 {components['net']:+,}계약 ({movement}).")
    y = two.wrapped(62, 1315, component_text('10Y', ten, ten_components), 1070, 20, INK, gap=2, max_lines=2)
    y = two.wrapped(62, y + 2, component_text('NQ', nq, nq_components), 1070, 20, INK, gap=2, max_lines=2)
    yld_month_change = ((yld.get('monthly_comparisons') or {}).get('1') or {}).get('change')
    y = two.wrapped(62, y + 2, bond_rate_position_summary(yld_month_change, ten.get('leveraged_net'), ten.get('leveraged_net_wow')), 1070, 19, INK, gap=2, max_lines=2)
    nq_effect = nq_position_equity_effect(
        nq.get('leveraged_net') if nq_verified else None,
        nq.get('leveraged_net_wow') if nq_verified else None,
        nq_price.get('pct_change') if nq_official else None,
        nq_price.get('oi_change') if nq_official else None,
        nq_official,
    )
    y = two.wrapped(62, y + 2, nq_effect, 1070, 19, MUTED, gap=2, max_lines=2)
    y = two.wrapped(62, y + 2, '확인 원칙: 같은 공식 거래일에 가격↑·OI↓·CFTC 순숏 축소를 함께 봅니다.', 1070, 19, INK, gap=2, max_lines=1)
    y = two.wrapped(62, y + 2, 'CFTC Leveraged Funds는 CTA만 분리한 수치가 아니며, 보유 변화는 실제 주문·현금흐름이 아닙니다.', 1070, 18, MUTED, gap=2, max_lines=2)
    fx_note = (f'국채 액면 환산: 계약 수 × 10만달러 × 환율 · 1달러={fx:,.2f}원 · {basis}'
               if fx is not None else '국채 액면 환산: 확인된 환율이 없어 원화 환산 보류.')
    y = two.wrapped(62, y + 2, fx_note, 1070, 17, MUTED, gap=1, max_lines=2)
    nq_note = (f'NQ: CME {nq_price_date.isoformat()} 정산 {nq_settlement:,.2f}pt × $20 × 환율. '
               if nq_official else 'NQ 공식 최신 정산가 미확인으로 원화 환산을 보류합니다. ')
    y = two.wrapped(62, y + 1, nq_note + '명목액은 손익·증거금·실제 자금 이동이 아닙니다.', 1070, 17, MUTED, gap=0, max_lines=2)
    if y > 1640:
        raise RuntimeError('Position/equity-impact explanation exceeds second CTA image bounds')
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    for idx, page in enumerate((one, two), 1):
        page.im.save(output / f'treasury_cta_chart_{idx}.png', optimize=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--alert', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    state = json.loads(args.state.read_text(encoding='utf-8'))
    render(state.get('snapshot') or {}, args.alert.read_text(encoding='utf-8'), args.output_dir)


if __name__ == '__main__':
    main()
