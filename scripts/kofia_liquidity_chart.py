"""Render and deliver a KOFIA balance chart after the factual message is saved.

The chart uses six independently verified, dated official observations. The
delivery function is never called in tests and has no retry loop.
"""
import argparse
import datetime as dt
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import math
import os
from pathlib import Path
import re
import urllib.error
import urllib.request
import uuid

from PIL import Image, ImageDraw, ImageFont

from kofia_liquidity_source_guard import SIDS, decode, number, total_row, validate

METRICS = (
    ('deposit', '투자자예탁금', '#2864a6'),
    ('mmf', 'MMF 설정원본', '#b46e17'),
    ('cma', 'CMA 잔고', '#15816b'),
    ('credit', '신용융자', '#a14d74'),
)

# Fixed explanations appear on both the trend chart and no-data status card.
# These are balance indicators, not evidence of direct stock flows.
METRIC_EXPLANATIONS = {
    'mmf': ('(MMF: 단기금융상품 펀드의 투자원금 기준 규모.',
            '증감은 단기 운용 규모 변화 · 주식자금 이동은 미확인)'),
    'cma': ('(CMA: 증권사 현금관리계좌의 단기자금 잔고.',
            '증감은 대기자금 규모 참고 · 실제 주식매수 미확인)'),
}


def chart_data(evidence, pending):
    checked = validate(evidence, pending)
    if checked['alignment_pending']:
        raise ValueError('공식 기준일 동기화 대기')
    dates = checked['reference_dates']
    series, points = {}, {}
    for record in evidence['requests']:
        if record.get('status') != 200 or record.get('error') or record.get('endpoint') != '/meta/getMetaDataList.do':
            continue
        query = record['payload']['dmSearch']
        sid = query['OBJ_NM'].removesuffix('BO')
        if sid not in SIDS.values():
            continue
        rows = decode(record)['ds1']
        if sid in (SIDS['deposit'], SIDS['credit']):
            series[sid] = {row['TMPV1']: number(row['TMPV2']) for row in rows}
        else:
            date = query['tmpV34'] if sid == SIDS['mmf'] else query['tmpV45']
            key = 'mmf' if sid == SIDS['mmf'] else 'cma'
            points[sid, date] = number(total_row(rows, key)['TMPV2' if key == 'mmf' else 'TMPV8'])
    metrics = {}
    for key, _, _ in METRICS:
        sid = SIDS[key]
        values = [series[sid][date] if key in ('deposit', 'credit') else points[sid, date] for date in dates]
        summary = checked['values'][key]
        if values[0] != summary['value'] or values[0] - values[1] != summary['d1'] or values[0] - values[5] != summary['d5']:
            raise ValueError('차트와 검증된 잔액 차이 불일치: ' + key)
        horizons = checked['values'].get('balance_horizons') or {}
        metrics[key] = {'points': list(reversed(values)), 'value': summary['value'],
                        'd1': summary['d1'], 'd5': summary['d5'],
                        'm1': ((horizons.get('m1') or {}).get('changes') or {}).get(key, {}).get('delta'),
                        'm3': ((horizons.get('m3') or {}).get('changes') or {}).get(key, {}).get('delta')}
    return {'dates': list(reversed(dates)), 'snapshot_date': checked['snapshot_date'],
            'queried_at_kst': evidence['finished_at_kst'], 'fingerprint': checked['fingerprint'],
            'metrics': metrics,
            'windows': {k: (checked['values'].get('balance_horizons') or {}).get(k, {}) for k in ('m1', 'm3')}}


def font(size, bold=False):
    env_font = os.environ.get('KOFIA_FONT_BOLD' if bold else 'KOFIA_FONT')
    names = ([env_font] if env_font else []) + (
        ['/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf', r'C:\Windows\Fonts\malgunbd.ttf'] if bold else
        ['/usr/share/fonts/truetype/nanum/NanumGothic.ttf', r'C:\Windows\Fonts\malgun.ttf'])
    for name in names:
        if name and Path(name).is_file():
            return ImageFont.truetype(name, size)
    raise RuntimeError('한글 글꼴을 찾을 수 없어 이미지 생성 보류')


def draw_metric_explanation(draw, key, x, y):
    explanation_font = font(23)
    for index, line in enumerate(METRIC_EXPLANATIONS[key]):
        draw.text((x, y + index * 29), line, font=explanation_font, fill='#253c58')


def rounded_trillion(value):
    # Match the collector's JavaScript Number(...).toFixed(2), including exact
    # halfway cases, rather than Python's banker rounding.
    return Decimal.from_float(float(value) / 1_000_000).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def won(value):
    return f'{rounded_trillion(value):,.2f}조원'


def delta(value):
    if value is None:
        return '확인 불가'
    sign = '+' if value > 0 else ''
    return f'{sign}{rounded_trillion(value):,.2f}조'


def short_day(value):
    return value[4:6] + '/' + value[6:8]


def render(data, path):
    image = Image.new('RGB', (1400, 1770), '#edf2f8')
    d = ImageDraw.Draw(image)
    f_title, f_sub, f_head, f_big = font(49, True), font(23), font(30, True), font(43, True)
    f_mid, f_small, f_sm_b = font(24), font(19), font(20, True)
    d.rectangle((0, 0, 1400, 165), fill='#132643')
    d.text((55, 24), '국내 증시 대기자금 · 최근 추세', font=f_title, fill='white')
    d.text((58, 96), f"KOFIA 공식 기준 {data['snapshot_date'][:4]}-{short_day(data['snapshot_date']).replace('/', '-')}  |  조회 {data['queried_at_kst'][:19].replace('T', ' ')} KST", font=f_sub, fill='#cfddf0')
    for index, (key, label, colour) in enumerate(METRICS):
        x = 45 + (index % 2) * 665
        y = 190 + (index // 2) * 675
        w, h = 645, 650
        d.rounded_rectangle((x, y, x+w, y+h), 21, fill='white')
        m = data['metrics'][key]
        d.text((x+26, y+20), label, font=f_head, fill='#182c48')
        d.text((x+26, y+62), won(m['value']), font=f_big, fill='#142843')
        d.text((x+26, y+122), f"1일 {delta(m['d1'])}   |   5구간 {delta(m['d5'])}", font=f_mid, fill='#31465f')
        d.text((x+26, y+160), '최근 6개 공표 잔액 · 단위 조원', font=f_small, fill='#61758b')
        left, right, top, bottom = x+82, x+w-35, y+205, y+390
        values = [v/1_000_000 for v in m['points']]
        low, high = min(values), max(values)
        padding = max((high-low)*0.22, max(abs(high)*0.003, 0.01))
        low, high = low-padding, high+padding
        for j in range(3):
            yy = top + (bottom-top)*j/2
            val = high - (high-low)*j/2
            d.line((left, yy, right, yy), fill='#dce5ed', width=2)
            d.text((x+5, yy-10), f'{val:.1f}', font=f_small, fill='#60738a')
        xy = [(left + (right-left)*j/5, bottom - (val-low)/(high-low)*(bottom-top)) for j,val in enumerate(values)]
        d.line(xy, fill=colour, width=5, joint='curve')
        for px, py in xy:
            d.ellipse((px-5, py-5, px+5, py+5), fill=colour)
        px, py = xy[-1]
        d.ellipse((px-9, py-9, px+9, py+9), fill='white', outline=colour, width=4)
        for j, date in enumerate(data['dates']):
            d.text((xy[j][0], bottom+12), short_day(date), font=f_small, fill='#566b83', anchor='ma')
        d.rounded_rectangle((x+24, y+458, x+w-24, y+553), 12, fill='#f0f5fa')
        d.text((x+38, y+470), f"1개월 {delta(m['m1'])}    3개월 {delta(m['m3'])}", font=f_sm_b, fill='#233b59')
        d.text((x+38, y+504), '달력월 목표일 직전 공표 잔액과 비교', font=f_small, fill='#586f88')
        if key in METRIC_EXPLANATIONS:
            d.rounded_rectangle((x+24, y+562, x+w-24, y+633), 12, fill='#eaf1f8')
            draw_metric_explanation(d, key, x+38, y+567)
    d.rounded_rectangle((45, 1555, 1355, 1750), 15, fill='#dfe9f3')
    d.text((65, 1571), '선은 공표순 관측치이며 각 지표의 세로축 범위는 서로 다릅니다.', font=f_small, fill='#253c58')
    def window_label(key):
        window = data['windows'][key]
        target, anchor = window.get('target_date'), window.get('anchor_date')
        return f"목표 {short_day(target) if target else '미확인'} / 기준 {short_day(anchor) if anchor else '미확인'}"
    d.text((65, 1603), f"1개월 {window_label('m1')}    |    3개월 {window_label('m3')}", font=f_small, fill='#253c58')
    d.text((65, 1635), 'MMF·CMA 과거 관측 날짜는 공식 조회 요청일 기준입니다.', font=f_small, fill='#253c58')
    d.text((65, 1667), '잔액 차이는 실제 순매수·신규 유입·상품 간 이동을 뜻하지 않습니다.', font=f_small, fill='#253c58')
    d.text((65, 1699), 'MMF형 CMA 등 포함 관계가 있어 MMF와 CMA를 합산하지 않습니다.', font=f_small, fill='#253c58')
    image.save(path, format='PNG', optimize=True)


def photo_receipt(result, expected_bot, expected_chat, expected_caption):
    msg = result.get('result') or {}
    sender, chat = msg.get('from') or {}, msg.get('chat') or {}
    mid, date = msg.get('message_id'), msg.get('date')
    if result.get('ok') is not True or type(mid) is not int or mid <= 0 or type(date) is not int or date <= 0:
        raise ValueError('Telegram 이미지 영수증 불완전')
    if sender.get('is_bot') is not True or str(sender.get('username') or '').lower() != expected_bot.lower().lstrip('@'):
        raise ValueError('Telegram 이미지 발신 봇 불일치')
    expected_chat = str(expected_chat).strip()
    if re.fullmatch(r'-?\d+', expected_chat):
        if type(chat.get('id')) is not int or chat['id'] != int(expected_chat):
            raise ValueError('Telegram 이미지 수신처 불일치')
    elif expected_chat.startswith('@'):
        if str(chat.get('username') or '').lower() != expected_chat[1:].lower():
            raise ValueError('Telegram 이미지 수신처 불일치')
    else:
        raise ValueError('Telegram 이미지 수신처 확인 불가')
    if not isinstance(msg.get('photo'), list) or not msg['photo']:
        raise ValueError('Telegram 응답에 이미지 첨부 확인 불가')
    if msg.get('caption') != expected_caption:
        raise ValueError('Telegram 이미지 설명 불일치')
    return {'message_id': mid, 'telegram_date_utc': dt.datetime.fromtimestamp(date, dt.timezone.utc).isoformat(),
            'telegram_chat_id_sha256': hashlib.sha256(str(chat['id']).encode()).hexdigest()}


def send_photo(path, data, receipt_path, *, caption_override=None, parent_message_id=None):
    token = os.environ['TELEGRAM_BOT_TOKEN'].strip()
    chat = os.environ['TELEGRAM_CHAT_ID'].strip()
    expected = os.environ['EXPECTED_TELEGRAM_BOT_USERNAME'].strip().lstrip('@')
    image_bytes = path.read_bytes()
    receipt = {'status': 'attempted_unconfirmed', 'snapshot_date': data['snapshot_date'],
               'fingerprint': data['fingerprint'], 'image_sha256': hashlib.sha256(image_bytes).hexdigest(),
               'run_id': os.environ.get('GITHUB_RUN_ID'), 'code_sha': os.environ.get('KOFIA_CODE_SHA')}
    if parent_message_id is not None:
        receipt['parent_message_id'] = parent_message_id
    def save():
        receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    save()  # If the request is interrupted, never claim confirmed delivery.
    boundary = 'kofia' + uuid.uuid4().hex
    caption = (caption_override if caption_override is not None else
               f"KOFIA 대기자금 · 공식 기준 {data['snapshot_date']} | 최근 5개 공표구간")
    def field(name, value):
        return f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode('utf-8')
    payload = (field('chat_id', chat) + field('caption', caption) +
               f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="kofia.png"\r\nContent-Type: image/png\r\n\r\n'.encode() + image_bytes +
               f'\r\n--{boundary}--\r\n'.encode())
    req = urllib.request.Request(f'https://api.telegram.org/bot{token}/sendPhoto', data=payload,
                                 headers={'Content-Type': 'multipart/form-data; boundary='+boundary}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            ack = json.loads(response.read().decode('utf-8'))
        receipt.update(photo_receipt(ack, expected, chat, caption))
        receipt['status'] = 'confirmed'
        save()
        print('kofia_image_delivery_confirmed=true message_id=' + str(receipt['message_id']))
    except Exception as error:
        # Timeout or malformed acknowledgement is ambiguous. The factual state
        # is already committed, so unchanged data never causes a photo retry.
        receipt['error_type'] = type(error).__name__
        save()
        raise RuntimeError('KOFIA image delivery unconfirmed; no automatic retry') from None


def verify_send_eligibility(data, pending, text_receipt, stored):
    mid = text_receipt.get('message_id')
    if type(mid) is not int or mid <= 0 or pending.get('delivery_receipt') != text_receipt:
        raise RuntimeError('텍스트 발송 영수증 불일치로 이미지 발송 보류')
    if stored.get('fingerprint') != data['fingerprint'] or stored.get('delivery_receipt') != text_receipt:
        raise RuntimeError('저장된 최신 발송 상태와 불일치하여 이미지 발송 보류')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--evidence', default='out/kofia_liquidity_source_evidence.json')
    ap.add_argument('--pending', default='out/kofia_liquidity_pending_state.json')
    ap.add_argument('--image', default='out/kofia_liquidity_chart.png')
    ap.add_argument('--receipt', default='out/kofia_liquidity_image_receipt.json')
    ap.add_argument('--send', action='store_true')
    args = ap.parse_args()
    evidence = json.loads(Path(args.evidence).read_text(encoding='utf-8'))
    pending = json.loads(Path(args.pending).read_text(encoding='utf-8'))
    data = chart_data(evidence, pending)
    path = Path(args.image)
    path.parent.mkdir(parents=True, exist_ok=True)
    render(data, path)
    if args.send:
        # The workflow only calls --send after the factual Telegram receipt and
        # confirmed fingerprint have been committed successfully.
        text_receipt = json.loads(Path('out/kofia_liquidity_delivery.json').read_text(encoding='utf-8'))
        stored = json.loads(Path('data/kofia_liquidity_state.json').read_text(encoding='utf-8'))
        verify_send_eligibility(data, pending, text_receipt, stored)
        send_photo(path, data, Path(args.receipt))


if __name__ == '__main__':
    main()
