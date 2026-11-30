#!/usr/bin/env python3
import hashlib
import html
import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

STATE_PATH = Path('data/warsh_curve_ownership_watch_state.json')
TOKEN = (os.getenv('TELEGRAM_BOT_TOKEN') or '').strip()
CHAT_ID = (os.getenv('TELEGRAM_CHAT_ID') or '').strip()
EXPECTED_BOT = (os.getenv('EXPECTED_BOT_USERNAME') or 'khs8879887988798879_bot').strip().lstrip('@')
CURVE_ALERT_BP = float(os.getenv('TREASURY_CURVE_ALERT_BP') or '5')
BUYBACK_LONG_END_BP = float(os.getenv('TREASURY_BUYBACK_LONG_END_BP') or '5')
BUYBACK_CURVE_BP = float(os.getenv('TREASURY_BUYBACK_CURVE_BP') or '3')
FORCE_NOTIFY = os.getenv('FORCE_NOTIFY', '0') == '1'
UA = 'Mozilla/5.0 (compatible; khs-watch/1.0; +https://github.com/qedgwangju-dot/khs-watch)'

BUYBACK_START = '2026-09-09'
BUYBACK_END = '2026-11-04'
BUYBACK_RELEASE_URL = 'https://home.treasury.gov/news/press-releases/sb0607'
BUYBACK_SCHEDULE_URL = 'https://home.treasury.gov/system/files/221/Tentative-Buyback-Schedule.xml'
TREASURY_TEXT_URL = 'https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve'


def treasury_xml_url(year: int) -> str:
    return ('https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml'
            f'?data=daily_treasury_yield_curve&field_tdr_date_value={year}')


def fetch_bytes(url: str, accept: str = '*/*') -> bytes:
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': accept, 'Accept-Language': 'en-US,en;q=0.9'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def yield_rows():
    year = datetime.now(timezone.utc).year
    raw = fetch_bytes(treasury_xml_url(year), 'application/xml,text/xml,*/*')
    root = ET.fromstring(raw)
    rows = []
    for props in root.findall('.//{*}properties'):
        row = {'date': None, '2y': None, '10y': None, '30y': None}
        for child in list(props):
            name = child.tag.split('}')[-1]
            text = (child.text or '').strip()
            if name == 'NEW_DATE':
                row['date'] = text[:10]
            elif name == 'BC_2YEAR' and text:
                row['2y'] = float(text)
            elif name == 'BC_10YEAR' and text:
                row['10y'] = float(text)
            elif name == 'BC_30YEAR' and text:
                row['30y'] = float(text)
        if row['date'] and all(row[k] is not None for k in ('2y', '10y', '30y')):
            rows.append(row)
    if len(rows) < 2:
        raise RuntimeError('Treasury curve XML: not enough 2Y/10Y/30Y rows')
    rows.sort(key=lambda x: x['date'])
    return rows


def fp(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def get_bot_username() -> str:
    if not TOKEN:
        raise RuntimeError('Telegram token missing')
    with urllib.request.urlopen(f'https://api.telegram.org/bot{TOKEN}/getMe', timeout=20) as r:
        data = json.loads(r.read().decode('utf-8'))
    if not data.get('ok'):
        raise RuntimeError('Telegram getMe failed')
    return str((data.get('result') or {}).get('username') or '')


def send_html(text: str):
    if not TOKEN or not CHAT_ID:
        raise RuntimeError('Telegram token/chat id missing')
    username = get_bot_username()
    if username.lower() != EXPECTED_BOT.lower():
        raise RuntimeError(f'Wrong Telegram bot: expected @{EXPECTED_BOT}, got @{username}')
    payload = urllib.parse.urlencode({
        'chat_id': CHAT_ID,
        'text': text[:4090],
        'parse_mode': 'HTML',
        'disable_web_page_preview': 'true',
    }).encode('utf-8')
    req = urllib.request.Request(f'https://api.telegram.org/bot{TOKEN}/sendMessage', data=payload, method='POST')
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode('utf-8'))
    if not data.get('ok'):
        raise RuntimeError(f'Telegram send failed: {data}')


def load_state():
    if not STATE_PATH.exists():
        return {}
    try:
        return json.loads(STATE_PATH.read_text(encoding='utf-8'))
    except Exception:
        return {}


def save_state(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    state['updated_at_utc'] = datetime.now(timezone.utc).isoformat()
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def spread(row, long_key):
    return (row[long_key] - row['2y']) * 100.0


def curve_label(d210, d230, current, prev):
    avg_spread = (d210 + d230) / 2.0
    d2 = (current['2y'] - prev['2y']) * 100.0
    dlong = (((current['10y'] - prev['10y']) + (current['30y'] - prev['30y'])) / 2.0) * 100.0
    if avg_spread < 0:
        if d2 > 0:
            return '단기금리가 더 많이 올라 장단기 금리차 축소'
        if dlong < 0:
            return '장기금리가 더 많이 내려 장단기 금리차 축소'
        return '장단기 금리차 축소'
    if avg_spread > 0:
        if dlong > 0:
            return '장기금리가 더 많이 올라 장단기 금리차 확대'
        if d2 < 0:
            return '단기금리가 더 많이 내려 장단기 금리차 확대'
        return '장단기 금리차 확대'
    return '장단기 금리차 변화 제한적'


def daily_changes(current, prev):
    # Round the displayed official CMT yield differences before sign tests.
    return tuple(round((current[k] - prev[k]) * 100.0, 1) for k in ('2y', '10y', '30y'))


def curve_direction(current, prev):
    """Interpret the observed move, not an inferred Fed decision or causal proof."""
    d2, d10, d30 = daily_changes(current, prev)
    c10, c30 = round(d10 - d2, 1), round(d30 - d2, 1)
    if c10 <= 0 and c30 <= 0 and min(c10, c30) < 0:
        shape = '장단기 금리차 축소'
    elif c10 >= 0 and c30 >= 0 and max(c10, c30) > 0:
        shape = '장단기 금리차 확대'
    elif c10 * c30 < 0:
        shape = '10년·30년 구간의 금리차 방향 엇갈림'
    else:
        shape = '장단기 금리차 변화 없음'

    if d2 > 0:
        short = '단기 긴축 기대 강화 신호'
        policy = '시장이 추가 금리 인상 또는 고금리 장기화 가능성을 더 반영하는 방향입니다.'
    elif d2 < 0:
        short = '단기 완화 기대 강화 신호'
        policy = '시장이 추가 긴축 부담 감소 또는 향후 금리 인하 가능성을 더 반영하는 방향입니다.'
    else:
        short = '단기 정책 기대 변화 제한'
        policy = '2년물이 보합이라 이번 수치만으로 단기 정책 기대의 뚜렷한 변화는 읽기 어렵습니다.'

    if d10 >= 0 and d30 >= 0 and max(d10, d30) > 0:
        long = '장기금리 부담 확대'
        long_detail = '장기금리도 상승 방향으로, 물가·성장 전망이나 국채 공급 및 기간 프리미엄의 영향을 추가 확인해야 합니다.'
        impact = '장기 할인율 상승은 성장주·반도체 등 미래 이익 비중이 큰 주식에 부담입니다.'
    elif d10 <= 0 and d30 <= 0 and min(d10, d30) < 0:
        long = '장기금리 부담 완화'
        long_detail = '장기금리는 하락 방향으로, 장기 물가·재정 위험까지 동시에 악화됐다는 신호는 아닙니다.'
        impact = '장기 할인율 부담은 줄어드는 방향이지만 경기 둔화로 인한 하락이라면 증시 호재로 단정할 수 없습니다.'
    elif d10 == d30 == 0:
        long = '장기금리 보합'
        long_detail = '장기금리가 그대로여서 장기 조달비용 부담의 추가 확대·완화는 확인되지 않습니다.'
        impact = '장기 할인율 측면의 추가 변화는 제한적입니다.'
    else:
        long = '장기금리 방향 혼재'
        long_detail = '10년물과 30년물이 서로 반대로 움직여 장기 물가·재정 위험의 방향을 일률적으로 판단하기 어렵습니다.'
        impact = '증시 할인율과 장기 조달비용의 방향을 따로 확인해야 합니다.'

    if d2 > 0 and d10 <= 0 and d30 <= 0 and min(d10, d30) < 0:
        impact = '단기 긴축 기대는 증시 부담이지만 장기금리도 급등하는 상황은 아닙니다. 10년 실질금리가 함께 내려가는지 확인해야 합니다.'
        follow = '2년물이 계속 오르면 긴축 기대가 강화되는 흐름이며, 10·30년물까지 돌아서 상승하면 증시 부담이 커질 수 있습니다.'
    elif d2 < 0 and d10 >= 0 and d30 >= 0 and max(d10, d30) > 0:
        impact = '단기 완화 기대에도 장기 할인율이 오르면 성장주와 장기 자금조달에는 여전히 부담이 될 수 있습니다.'
        follow = '2년물 하락이 이어져도 장기금리·실질금리 상승이 멈추는지 확인해야 완화의 증시 효과를 판단할 수 있습니다.'
    elif d2 > 0:
        impact = '단기 금리 상승은 자금조달과 투자심리에 부담입니다. ' + impact
        follow = '2년물 상승이 이어지는지, 10년 실질금리·회사채 신용스프레드도 상승하는지 확인합니다.'
    elif d2 < 0:
        impact = '단기 금리 하락은 조달 부담 완화 방향입니다. ' + impact
        follow = '2년물 하락이 이어지면서 물가가 안정되고 신용스프레드가 확대되지 않는지 확인합니다.'
    else:
        follow = '다음 공식 거래일의 2년물·10년 실질금리와 신용스프레드에서 같은 방향이 지속되는지 확인합니다.'

    return short + ' · ' + long, shape, policy + ' ' + long_detail, impact, follow


def curve_message(current, prev):
    s210 = spread(current, '10y')
    s230 = spread(current, '30y')
    p210 = spread(prev, '10y')
    p230 = spread(prev, '30y')
    d210 = s210 - p210
    d230 = s230 - p230
    d2, d10, d30 = daily_changes(current, prev)
    verdict, shape, detail, impact, follow = curve_direction(current, prev)
    return '\n'.join([
        '<b>[Warsh·미 재무부 금리곡선 변화]</b>',
        f"기준일 {html.escape(current['date'])} | 직전 공식 거래일 {html.escape(prev['date'])}",
        f"방향: <b>{html.escape(verdict)}</b>",
        f"금리차 판정: {html.escape(shape)}",
        '',
        f"• 2년물: {prev['2y']:.2f}% → {current['2y']:.2f}% ({d2:+.0f}bp)",
        f"• 10년물: {prev['10y']:.2f}% → {current['10y']:.2f}% ({d10:+.0f}bp)",
        f"• 30년물: {prev['30y']:.2f}% → {current['30y']:.2f}% ({d30:+.0f}bp)",
        f"• 2년-10년 금리차(2s10s): {p210:+.0f}bp → {s210:+.0f}bp ({d210:+.1f}bp)",
        f"• 2년-30년 금리차(2s30s): {p230:+.0f}bp → {s230:+.0f}bp ({d230:+.1f}bp)",
        '',
        f"<b>쉽게 보면</b>: {html.escape(detail)}",
        f"<b>증시 영향</b>: {html.escape(impact)}",
        f"<b>다음 방향 확인</b>: {html.escape(follow)}",
        '※ 금리 움직임에 근거한 해석이며 실제 연준 결정·원인 또는 향후 방향 확정은 아닙니다.',
        '※ 1bp = 0.01%포인트',
        '',
        f'<a href="{html.escape(TREASURY_TEXT_URL, quote=True)}">미 재무부 공식 금리 원천</a>',
    ])


def curve_message_self_test():
    # Pure rendering regression. No network, Telegram or state writes.
    prev = {'date': '2026-11-27', '2y': 4.69, '10y': 4.94, '30y': 5.33}
    def sample(a, b, c):
        return {'date': '2026-11-30', '2y': a, '10y': b, '30y': c}
    observed = sample(4.74, 4.93, 5.31)
    assert daily_changes(observed, prev) == (5.0, -1.0, -2.0)
    m = curve_message(observed, prev)
    for expected in ('단기 긴축 기대 강화 신호 · 장기금리 부담 완화',
                     '장단기 금리차 축소', '4.69% → 4.74% (+5bp)',
                     '4.94% → 4.93% (-1bp)', '4.94', '+25bp → +19bp (-6.0bp)',
                     '+64bp → +57bp (-7.0bp)', '증시 영향', '다음 방향 확인'):
        assert expected in m, expected
    cases = (
        ((4.64, 4.97, 5.38), '단기 완화 기대 강화 신호 · 장기금리 부담 확대', '장단기 금리차 확대'),
        ((4.79, 4.98, 5.36), '단기 긴축 기대 강화 신호 · 장기금리 부담 확대', '장단기 금리차 축소'),
        ((4.72, 5.02, 5.44), '단기 긴축 기대 강화 신호 · 장기금리 부담 확대', '장단기 금리차 확대'),
        ((4.59, 4.90, 5.30), '단기 완화 기대 강화 신호 · 장기금리 부담 완화', '장단기 금리차 확대'),
        ((4.66, 4.85, 5.23), '단기 완화 기대 강화 신호 · 장기금리 부담 완화', '장단기 금리차 축소'),
        ((4.69, 4.98, 5.30), '단기 정책 기대 변화 제한 · 장기금리 방향 혼재', '10년·30년 구간의 금리차 방향 엇갈림'),
        ((4.69, 4.94, 5.33), '단기 정책 기대 변화 제한 · 장기금리 보합', '장단기 금리차 변화 없음'),
    )
    for vals, expected_direction, expected_shape in cases:
        actual = curve_direction(sample(*vals), prev)
        assert actual[:2] == (expected_direction, expected_shape), actual[:2]
    print(json.dumps({'curve_message_regression': 'passed', 'scenarios': 8}, ensure_ascii=False))


def buyback_market_message(current, prev, d210, d230):
    d2 = (current['2y'] - prev['2y']) * 100.0
    d10 = (current['10y'] - prev['10y']) * 100.0
    d30 = (current['30y'] - prev['30y']) * 100.0
    avg_long = (d10 + d30) / 2.0
    avg_curve = (d210 + d230) / 2.0

    if avg_long <= -BUYBACK_LONG_END_BP and avg_curve <= -BUYBACK_CURVE_BP:
        verdict = '미 재무부의 장기국채 재매입 효과와 같은 방향'
        detail = '10년·30년 금리가 함께 내리고 장단기 금리차도 축소 → 장기국채 유동성 지원 정책이 시장 방향과 맞아떨어진 패턴'
    elif avg_long >= BUYBACK_LONG_END_BP and avg_curve >= BUYBACK_CURVE_BP:
        verdict = '시장 장기금리 상승 압력이 재매입 효과보다 우세'
        detail = '10년·30년 금리가 함께 오르고 장단기 금리차도 확대 → 재무부가 국채를 재매입해도 시장이 장기채에 더 높은 금리를 요구하는 패턴'
    else:
        return None

    return '\n'.join([
        '<b>[미 재무부 장기국채 재매입 효과 감지]</b>',
        f"기준일 {html.escape(current['date'])} | 확대 적용기간 {BUYBACK_START}~{BUYBACK_END}",
        f"2년 금리 {d2:+.1f}bp | 10년 {d10:+.1f}bp | 30년 {d30:+.1f}bp",
        f"2년-10년 금리차 변화 {d210:+.1f}bp | 2년-30년 금리차 변화 {d230:+.1f}bp",
        '',
        f"판정: <b>{html.escape(verdict)}</b>",
        f"• {html.escape(detail)}",
        '• 주의: 이 알림은 수익률곡선의 시장 반응을 보는 것이며, 특정 날짜의 국채 재매입(Buyback) 한 번만으로 금리가 움직였다고 단정하지 않습니다.',
        '※ 1bp = 0.01%포인트',
        '',
        f'<a href="{html.escape(BUYBACK_RELEASE_URL, quote=True)}">미 재무부 공식 발표</a>',
    ])


def schedule_message():
    return '\n'.join([
        '<b>[미 재무부 장기국채 재매입 일정 변경]</b>',
        '미 재무부의 공식 국채 재매입 예정 일정이 변경됐습니다.',
        '10~20년물·20~30년물의 재매입 날짜와 최대 매입 한도가 달라졌는지 확인하세요.',
        '',
        f'<a href="{html.escape(BUYBACK_SCHEDULE_URL, quote=True)}">미 재무부 공식 재매입 일정</a>',
    ])


def main():
    curve_message_self_test()
    state = load_state()
    first_run = not bool(state)
    rows = yield_rows()
    current, prev = rows[-1], rows[-2]
    is_new_date = state.get('curve_date') not in (None, current['date'])

    s210 = spread(current, '10y')
    s230 = spread(current, '30y')
    p210 = spread(prev, '10y')
    p230 = spread(prev, '30y')
    d210 = s210 - p210
    d230 = s230 - p230

    # Significant curve move: both spreads move at least threshold in same direction,
    # or either spread moves by 1.5x threshold.
    same_dir = (d210 > 0 and d230 > 0) or (d210 < 0 and d230 < 0)
    significant_curve = (same_dir and abs(d210) >= CURVE_ALERT_BP and abs(d230) >= CURVE_ALERT_BP) or max(abs(d210), abs(d230)) >= CURVE_ALERT_BP * 1.5

    if FORCE_NOTIFY or (is_new_date and significant_curve):
        send_html(curve_message(current, prev))

    # During the announced expanded long-end buyback regime, alert only on a material
    # market pattern consistent with Treasury flattening or a term-premium steepening override.
    buyback_active = BUYBACK_START <= current['date'] <= BUYBACK_END
    if is_new_date and buyback_active:
        msg = buyback_market_message(current, prev, d210, d230)
        if msg:
            send_html(msg)

    # Monitor the official tentative buyback schedule itself. First run establishes baseline.
    schedule_error = None
    schedule_hash = state.get('buyback_schedule_hash')
    try:
        schedule_raw = fetch_bytes(BUYBACK_SCHEDULE_URL, 'application/xml,text/xml,*/*')
        new_schedule_hash = fp(schedule_raw)
        if not first_run and schedule_hash and new_schedule_hash != schedule_hash:
            send_html(schedule_message())
        schedule_hash = new_schedule_hash
    except Exception as e:
        schedule_error = str(e)

    new_state = {
        'curve_date': current['date'],
        '2y': current['2y'],
        '10y': current['10y'],
        '30y': current['30y'],
        '2s10s_bp': s210,
        '2s30s_bp': s230,
        'last_curve_move_2s10s_bp': d210,
        'last_curve_move_2s30s_bp': d230,
        'buyback_active': buyback_active,
        'buyback_schedule_hash': schedule_hash,
        'last_error': schedule_error,
    }
    save_state(new_state)
    print(json.dumps({
        'first_run': first_run,
        'date': current['date'],
        '2s10s_bp': s210,
        '2s30s_bp': s230,
        'd2s10s_bp': d210,
        'd2s30s_bp': d230,
        'significant_curve': significant_curve,
        'buyback_active': buyback_active,
        'schedule_error': schedule_error,
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
