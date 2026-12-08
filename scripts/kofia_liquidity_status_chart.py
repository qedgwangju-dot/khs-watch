"""Render a KOFIA status image only after this run's status was acknowledged.

For an unchanged status, use freshly validated same-run FreeSIS observations.
For a failed or held source, show an explicit no-data card without reusing old
balances.  Delivery calls the existing sender once and never retries.
"""
import datetime as dt
import json
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw

from kofia_liquidity_chart import chart_data, draw_metric_explanation, font, render, send_photo
from kofia_liquidity_source_guard import validate

OUT = Path('out')
DAILY_STATE = Path('data/kofia_liquidity_daily_status_state.json')
FACTUAL_STATE = Path('data/kofia_liquidity_state.json')


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


def verify_parent(receipt, stored, run_id, expected_bot):
    if not isinstance(receipt, dict) or receipt != stored:
        raise ValueError('저장된 오전 상태 영수증 불일치')
    if receipt.get('topic') != 'kofia' or not run_id or str(receipt.get('run_id')) != str(run_id):
        raise ValueError('이번 실행의 KOFIA 상태 영수증 아님')
    if type(receipt.get('message_id')) is not int or receipt['message_id'] <= 0:
        raise ValueError('오전 상태 메시지 ID 확인 불가')
    if not expected_bot or str(receipt.get('bot_username') or '').lower() != expected_bot.lower().lstrip('@'):
        raise ValueError('오전 상태 발신 봇 불일치')
    if not re.fullmatch(r'[0-9a-f]{64}', str(receipt.get('message_sha256') or '')):
        raise ValueError('오전 상태 본문 지문 확인 불가')
    sent = dt.datetime.fromisoformat(str(receipt.get('at_kst') or ''))
    server = dt.datetime.fromisoformat(str(receipt.get('telegram_date_utc') or '').replace('Z', '+00:00'))
    if (sent.utcoffset() != dt.timedelta(hours=9) or server.utcoffset() is None
            or sent.date().isoformat() != receipt.get('date_kst')
            or server.astimezone(ZoneInfo('Asia/Seoul')).date() != sent.date()):
        raise ValueError('오전 상태 영수증 날짜 불일치')
    status = receipt.get('status')
    if not isinstance(status, str) or not status.startswith('• 판정: '):
        raise ValueError('오전 상태 판정 확인 불가')
    return status.removeprefix('• 판정: '), sent


def classify(status):
    if status.startswith('변경 없음'):
        return 'validated'
    if status.startswith('자료 미갱신'):
        return 'source_unavailable'
    if status.startswith(('원천 재검증 실패', '최종 보고 검증 실패', '기준일 불일치')):
        return 'validation_held'
    # In particular, never add a new photo when a factual send is uncertain.
    return 'withheld'


def verified_chart(evidence, stored, run_id, code_sha):
    if not isinstance(evidence, dict) or not isinstance(stored, dict):
        raise ValueError('이번 실행 원자료 또는 저장 상태 누락')
    if (str(evidence.get('run_id') or '') != str(run_id) or not code_sha
            or evidence.get('code_sha') != code_sha):
        raise ValueError('원자료 실행 또는 실제 checkout 불일치')
    if evidence.get('phase') != 'validated' or evidence.get('changed') is not False or evidence.get('narrative_correction'):
        raise ValueError('이번 실행은 검증된 변경 없음 상태가 아님')
    checked = validate(evidence)
    if checked.get('alignment_pending'):
        raise ValueError('공식 기준일 동기화 대기')
    if (stored.get('fingerprint') != checked['fingerprint']
            or evidence.get('prior_fingerprint') != checked['fingerprint']
            or stored.get('snapshot_date') != checked['snapshot_date']
            or stored.get('values') != checked['values']
            or stored.get('reference_dates') != checked['reference_dates']
            or stored.get('alignment_ready') is not True):
        raise ValueError('이번 원자료와 기존 발송 상태 불일치')
    return chart_data(evidence, None)


def render_no_data(path, kind, sent):
    image = Image.new('RGB', (1400, 850), '#edf2f8')
    d = ImageDraw.Draw(image)
    d.rectangle((0, 0, 1400, 165), fill='#132643')
    d.text((55, 24), '국내 증시 대기자금 · 오전 상태', font=font(47, True), fill='white')
    d.text((58, 100), f'확인 {sent:%Y-%m-%d %H:%M} KST', font=font(25), fill='#cfddf0')
    d.rounded_rectangle((45, 205, 1355, 610), radius=24, fill='white')
    title = '공식 자료 조회 미완료' if kind == 'source_unavailable' else '공식 수치 검증 보류'
    d.text((80, 245), title, font=font(43, True), fill='#9a5914')
    d.text((82, 320), '이번 조회에서 잔액과 방향을 확인하지 못했습니다.', font=font(29), fill='#263c58')
    d.text((82, 375), '검증되지 않은 수치나 이전 값을 오늘 값으로 표시하지 않습니다.', font=font(27), fill='#263c58')
    d.text((82, 440), '조회 실패·검증 보류는 공식 발표가 없다는 뜻이 아닙니다.', font=font(26, True), fill='#263c58')
    for key, x in (('mmf', 70), ('cma', 710)):
        d.rounded_rectangle((x, 490, x+620, 584), radius=12, fill='#eaf1f8')
        draw_metric_explanation(d, key, x+15, 505)
    d.rounded_rectangle((45, 650, 1355, 790), radius=18, fill='#dfe9f3')
    d.text((70, 685), '원천: KOFIA FreeSIS · 세부 사유는 함께 보낸 상태 본문 확인', font=font(25), fill='#253c58')
    d.text((70, 735), '잔액·방향은 확인될 때만 보고 · MMF형 CMA 등은 중복될 수 있어 합산하지 않음', font=font(23), fill='#253c58')
    image.save(path, format='PNG', optimize=True)


def main():
    receipt = read_json(OUT / 'kofia_liquidity_daily_status_receipt.json')
    saved_status = read_json(DAILY_STATE)
    run_id = os.environ.get('GITHUB_RUN_ID', '')
    expected_bot = (os.environ.get('EXPECTED_TELEGRAM_BOT_USERNAME') or '').strip()
    status, sent = verify_parent(receipt, saved_status, run_id, expected_bot)
    kind = classify(status)
    if kind == 'withheld':
        print('kofia_status_image_suppressed=true reason=status_or_delivery_unconfirmed')
        return
    path = OUT / 'kofia_liquidity_status_chart.png'
    if kind == 'validated':
        try:
            evidence = read_json(OUT / 'kofia_liquidity_source_evidence.json')
            stored = read_json(FACTUAL_STATE)
            data = verified_chart(evidence, stored, run_id, os.environ.get('KOFIA_CODE_SHA', ''))
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
            # A status summary can be less strict than the independent chart
            # check. Never reuse its stale values if the stronger check fails.
            print('kofia_status_chart_validation_held=' + type(error).__name__)
            kind = 'validation_held'
        else:
            render(data, path)
            caption = f"KOFIA 대기자금 오전 상태 · 변경 없음 · 공식 기준 {data['snapshot_date']}"
    if kind != 'validated':
        render_no_data(path, kind, sent)
        data = {'snapshot_date': None, 'fingerprint': None}
        caption = ('KOFIA 대기자금 오전 상태 · 공식 조회 미완료' if kind == 'source_unavailable'
                   else 'KOFIA 대기자금 오전 상태 · 공식 수치 검증 보류')
    send_photo(path, data, OUT / 'kofia_liquidity_status_image_receipt.json',
               caption_override=caption, parent_message_id=receipt['message_id'])


if __name__ == '__main__':
    main()
