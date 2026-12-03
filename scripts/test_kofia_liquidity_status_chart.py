"""Status image guards: no network and no Telegram test messages."""
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image

import kofia_liquidity_status_chart as status
from kofia_liquidity_chart import send_photo


def parent_receipt():
    return {'topic': 'kofia', 'run_id': '123', 'bot_username': 'fixture_bot',
            'message_id': 4177, 'date_kst': '2026-12-03',
            'at_kst': '2026-12-03T07:10:00+09:00',
            'telegram_date_utc': '2026-12-02T22:10:00+00:00',
            'message_sha256': 'a' * 64,
            'status': '• 판정: 변경 없음 · 공식 수치가 같습니다.'}


class StatusChartTests(unittest.TestCase):
    def test_parent_must_be_current_saved_and_from_expected_bot(self):
        receipt = parent_receipt()
        label, sent = status.verify_parent(receipt, receipt.copy(), '123', 'fixture_bot')
        self.assertTrue(label.startswith('변경 없음'))
        self.assertEqual(sent.date().isoformat(), '2026-12-03')
        for field, value in [('run_id', '122'), ('bot_username', 'other'),
                             ('message_id', 0), ('message_sha256', ''),
                             ('telegram_date_utc', '2026-12-01T22:10:00+00:00')]:
            bad = {**receipt, field: value}
            with self.subTest(field=field), self.assertRaises(ValueError):
                status.verify_parent(bad, bad.copy(), '123', 'fixture_bot')
        with self.assertRaises(ValueError):
            status.verify_parent(receipt, {**receipt, 'message_id': 2}, '123', 'fixture_bot')

    def test_failed_source_is_not_treated_as_no_new_official_release(self):
        self.assertEqual(status.classify('변경 없음 · 같음'), 'validated')
        self.assertEqual(status.classify('자료 미갱신 · 조회 실패'), 'source_unavailable')
        self.assertEqual(status.classify('기준일 불일치 · 보류'), 'validation_held')
        for line in ('전송 확인 실패 · 미확인', '수치 보고 전송 미확인', '변화 감지'):
            self.assertEqual(status.classify(line), 'withheld')

    def test_fresh_data_must_match_saved_fingerprint_and_values(self):
        evidence = {'run_id': '123', 'code_sha': 'sha', 'phase': 'validated',
                    'changed': False, 'narrative_correction': False,
                    'prior_fingerprint': 'abc'}
        checked = {'fingerprint': 'abc', 'snapshot_date': '20261202',
                   'reference_dates': ['20261201', '20261202'], 'alignment_pending': False,
                   'values': {'deposit': 10}}
        saved = {**checked, 'alignment_ready': True}
        with patch.object(status, 'validate', return_value=checked), \
             patch.object(status, 'chart_data', return_value={'snapshot_date': '20261202'}) as chart:
            self.assertEqual(status.verified_chart(evidence, saved, '123', 'sha')['snapshot_date'], '20261202')
            chart.assert_called_once_with(evidence, None)
            for bad in ({**evidence, 'run_id': '124'}, {**evidence, 'changed': True},
                        {**evidence, 'prior_fingerprint': 'older'}):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    status.verified_chart(bad, saved, '123', 'sha')
            with self.assertRaises(ValueError):
                status.verified_chart(evidence, {**saved, 'values': {'deposit': 11}}, '123', 'sha')

    def test_failure_card_is_readable_png_without_old_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'no-data.png'
            _, sent = status.verify_parent(parent_receipt(), parent_receipt(), '123', 'fixture_bot')
            for kind in ('source_unavailable', 'validation_held'):
                with self.subTest(kind=kind), patch.object(
                    status, 'draw_metric_explanation', wraps=status.draw_metric_explanation
                ) as drawn:
                    status.render_no_data(path, kind, sent)
                self.assertEqual([call.args[1] for call in drawn.call_args_list], ['mmf', 'cma'])
                with Image.open(path) as image:
                    self.assertEqual(image.size, (1400, 850))
                    self.assertEqual(image.format, 'PNG')
                    image.verify()

    def test_unconfirmed_image_attempt_is_recorded_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            image, receipt = Path(tmp) / 'chart.png', Path(tmp) / 'receipt.json'
            image.write_bytes(b'fixture')
            env = {'TELEGRAM_BOT_TOKEN': 'fixture', 'TELEGRAM_CHAT_ID': '-1001',
                   'EXPECTED_TELEGRAM_BOT_USERNAME': 'fixture_bot', 'GITHUB_RUN_ID': '123'}
            with patch.dict(os.environ, env), patch('urllib.request.urlopen', side_effect=TimeoutError) as request:
                with self.assertRaisesRegex(RuntimeError, 'unconfirmed'):
                    send_photo(image, {'snapshot_date': None, 'fingerprint': None}, receipt,
                               caption_override='조회 실패', parent_message_id=4177)
            self.assertEqual(request.call_count, 1)
            saved = json.loads(receipt.read_text(encoding='utf-8'))
            self.assertEqual(saved['status'], 'attempted_unconfirmed')
            self.assertEqual(saved['parent_message_id'], 4177)

    def test_confirmed_status_photo_records_the_parent_and_real_ack(self):
        with tempfile.TemporaryDirectory() as tmp:
            image, receipt = Path(tmp) / 'chart.png', Path(tmp) / 'receipt.json'
            image.write_bytes(b'fixture')
            env = {'TELEGRAM_BOT_TOKEN': 'fixture', 'TELEGRAM_CHAT_ID': '-1001',
                   'EXPECTED_TELEGRAM_BOT_USERNAME': 'fixture_bot', 'GITHUB_RUN_ID': '123'}
            ack = {'ok': True, 'result': {'message_id': 18, 'date': 1790000000,
                   'from': {'is_bot': True, 'username': 'fixture_bot'},
                   'chat': {'id': -1001}, 'photo': [{'file_id': 'abc'}], 'caption': '조회 실패'}}
            response = io.BytesIO(json.dumps(ack, ensure_ascii=False).encode('utf-8'))
            with patch.dict(os.environ, env), patch('urllib.request.urlopen', return_value=response) as request:
                send_photo(image, {'snapshot_date': None, 'fingerprint': None}, receipt,
                           caption_override='조회 실패', parent_message_id=4177)
            self.assertEqual(request.call_count, 1)
            saved = json.loads(receipt.read_text(encoding='utf-8'))
            self.assertEqual(saved['status'], 'confirmed')
            self.assertEqual(saved['message_id'], 18)
            self.assertEqual(saved['parent_message_id'], 4177)

    def test_main_uses_no_data_card_when_extra_validation_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / 'out'
            out.mkdir()
            receipt = parent_receipt()
            def write(path, obj):
                path.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')
            write(out / 'kofia_liquidity_daily_status_receipt.json', receipt)
            daily = root / 'daily.json'
            write(daily, receipt)
            env = {'GITHUB_RUN_ID': '123', 'EXPECTED_TELEGRAM_BOT_USERNAME': 'fixture_bot'}
            with patch.object(status, 'OUT', out), patch.object(status, 'DAILY_STATE', daily), \
                 patch.object(status, 'FACTUAL_STATE', root / 'missing.json'), patch.dict(os.environ, env), \
                 patch.object(status, 'send_photo') as send:
                status.main()
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.kwargs['parent_message_id'], 4177)
            self.assertIn('검증 보류', send.call_args.kwargs['caption_override'])
            self.assertIsNone(send.call_args.args[1]['snapshot_date'])


if __name__ == '__main__':
    unittest.main()
