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

W, H = 1200, 1600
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
            lines = lines[:max_lines]
            while self.d.textlength(lines[-1] + '…', font=f) > width and lines[-1]:
                lines[-1] = lines[-1][:-1]
            lines[-1] += '…'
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
        y = top + 112 + idx * 82
        row = by_label.get(label2)
        p.d.rounded_rectangle((62, y, 1138, y+72), radius=10, fill=PANEL if label2 != '현재' else '#e5f0fa')
        p.text(78, y+11, label2, 22, MUTED, True)
        if row is None:
            p.text(270, y+11, '확인 불가', 25, MUTED)
            continue
        d, value, _ = row
        p.text(215, y+13, d.strftime('%m/%d'), 22, MUTED)
        amount = notional(value, fx, multiplier, amount_label) if multiplier is not None else '원화 환산 보류'
        p.text(330, y+10, position_word(value) + f' ({amount})', 25, INK, True)
        if label2 != '현재':
            m = label2[0]
            item = (comparisons or {}).get(m) or {}
            delta = number(item.get('change'))
            if delta is not None:
                converted = notional(delta, fx, multiplier, amount_label) if multiplier is not None else '원화 환산 보류'
                p.text(338, y+41, f'현재와 비교: {delta_text(delta, "contracts")} ({converted}) · {short_direction(current, delta)}', 20, MUTED)
        elif number(weekly_delta) is not None:
            converted = notional(weekly_delta, fx, multiplier, amount_label) if multiplier is not None else '원화 환산 보류'
            p.text(338, y+41, f'전주 대비: {delta_text(weekly_delta, "contracts")} ({converted}) · {short_direction(current, weekly_delta)}', 20, MUTED)
    p.text(64, top+456, '순포지션은 롱 - 숏 · 실제 CTA 매매나 현금흐름은 아닙니다.', 19, MUTED)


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
    one.card((34, 350, 580, 625))
    one.text(62, 374, '미 국채 10년 금리', 28, MUTED, True)
    val = number(yld.get('yield'))
    one.text(62, 418, f'{val:.3f}%' if val is not None else '확인 불가', 51, INK, True)
    one.text(65, 490, f'기준 {yld.get("date") or "확인 불가"}', 23, MUTED)
    y1 = (yld.get('monthly_comparisons') or {}).get('1') or {}
    one.text(65, 534, '1개월 대비 ' + delta_text(y1.get('change')), 24, BLUE, True)
    one.card((600, 350, 1166, 625))
    one.text(630, 374, 'CFTC 10년물 포지션', 28, MUTED, True)
    one.text(630, 420, position_word(ten.get('leveraged_net')), 32, INK, True)
    one.text(630, 475, f'({notional(ten.get("leveraged_net"), fx)})', 24, MUTED)
    td = number(ten.get('leveraged_net_wow'))
    one.wrapped(630, 523, '1주 ' + delta_text(td, 'contracts') + f' ({notional(td, fx)})', 505, 20, BLUE, True, max_lines=2)
    one.text(630, 575, f'{ten_date or "날짜 확인 불가"} · ' + short_direction(ten.get('leveraged_net'), td), 21, MUTED)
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
    one.card((34, 1330, 1166, 1545), '#e3ebf4')
    one.wrapped(62, 1352, '금리 상승은 기존 채권 가격에 부담을 줄 수 있습니다. 현재 관측만으로 주식의 방향이나 숏 청산을 확정하지 않습니다.', 1070, 24, INK, max_lines=3)
    one.wrapped(62, 1465, '자료: 미 재무부 · CFTC TFF · NY Fed. 각 지표의 기준일은 서로 다릅니다.', 1070, 21, MUTED, max_lines=2)

    two = Page('2 / 2 · 포지션 변화', checked)
    series_rows(two, 200, '① 미 국채 10년물', ten_date, ten.get('leveraged_net'), ((monthly.get('cftc') or {}).get('10Y') or {}), fx, 100_000, '액면', ten.get('leveraged_net_wow'))
    nq_date = cftc_day(nq.get('report_date'))
    series_rows(two, 727, '② 나스닥100 선물 · NASDAQ MINI', nq_date.isoformat() if nq_date else None,
                nq.get('leveraged_net') if nq_verified else None,
                nq_history.get('monthly_net') if nq_verified else {}, fx, nq_multiplier, '명목',
                nq.get('leveraged_net_wow') if nq_verified else None)
    two.card((34, 1250, 1166, 1548), '#e3ebf4')
    two.text(62, 1273, '확인할 점', 29, INK, True)
    two.wrapped(62, 1322, '10년물과 NQ 각각 공식 같은 거래일의 가격 상승과 OI 감소, 다음 CFTC의 순숏 변화를 함께 확인합니다.', 1060, 23, INK, max_lines=2)
    two.wrapped(62, 1397, f'국채 액면 환산: 계약 수 × 10만 달러 × 환율. 1달러={fx:,.2f}원 · {basis}' if fx is not None else '국채 액면의 원화 환산에 필요한 확인된 환율이 없습니다.', 1060, 19, MUTED, max_lines=3)
    nq_note = (f'NQ: CME {nq_price_date.isoformat()} 정산 {nq_settlement:,.2f}pt × $20 × 환율. '
               if nq_official else 'NQ 공식 최신 정산가 미확인으로 원화 환산을 보류합니다. ')
    two.wrapped(62, 1481, nq_note + '명목액은 손익·증거금·실제 자금 이동이 아닙니다.', 1060, 19, MUTED, max_lines=2)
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
