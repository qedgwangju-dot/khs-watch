"""Chart integrity and receipt checks use preserved fixtures and no network."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw

import kofia_liquidity_chart as chart
from kofia_liquidity_chart import chart_data, delta, photo_receipt, render, send_photo, verify_send_eligibility, won

FIXTURE = json.loads(Path('tests/fixtures/kofia_source_20261012.json').read_text(encoding='utf-8'))


class ChartTests(unittest.TestCase):
    def setUp(self):
        self.evidence = copy.deepcopy(FIXTURE['evidence'])
        self.pending = copy.deepcopy(FIXTURE['pending'])

    def test_chart_uses_each_official_observation_and_discloses_missing_horizons(self):
        data = chart_data(self.evidence, self.pending)
        self.assertEqual(data['dates'], list(reversed(self.evidence['reference_dates'])))
        for key, metric in data['metrics'].items():
            self.assertEqual(len(metric['points']), 6)
            self.assertEqual(metric['points'][-1], self.pending['values'][key]['value'])
            self.assertEqual(metric['points'][-1]-metric['points'][-2], self.pending['values'][key]['d1'])
            self.assertEqual(metric['points'][-1]-metric['points'][0], self.pending['values'][key]['d5'])
            self.assertIsNone(metric['m1'])
            self.assertIsNone(metric['m3'])

    def test_tampered_source_or_pending_is_rejected(self):
        self.pending['values']['deposit']['d1'] += 100
        with self.assertRaises(RuntimeError):
            chart_data(self.evidence, self.pending)

    def test_rounding_matches_the_javascript_report(self):
        self.assertEqual(won(1125000), '1.13조원')
        self.assertEqual(delta(-1125000), '-1.13조')
        self.assertEqual(delta(0), '0.00조')
        self.assertEqual(delta(2500), '+0.00조')

    def test_actual_png_is_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'chart.png'
            with patch.object(chart, 'draw_metric_explanation', wraps=chart.draw_metric_explanation) as drawn:
                render(chart_data(self.evidence, self.pending), path)
            self.assertEqual([call.args[1] for call in drawn.call_args_list], ['mmf', 'cma'])
            draw = ImageDraw.Draw(Image.new('RGB', (1, 1)))
            for lines in chart.METRIC_EXPLANATIONS.values():
                self.assertTrue(lines[0].startswith('(') and lines[-1].endswith(')'))
                self.assertIn('미확인', lines[-1])
                self.assertTrue(all(draw.textlength(line, font=chart.font(23)) <= 580 for line in lines))
            with Image.open(path) as img:
                self.assertEqual(img.size, (1400, 1770))
                self.assertEqual(img.format, 'PNG')
                img.verify()

    def test_photo_ack_requires_image_sender_recipient_and_caption(self):
        ack = {'ok': True, 'result': {'message_id': 17, 'date': 1790000000,
               'from': {'is_bot': True, 'username': 'fixture_bot'},
               'chat': {'id': -1001}, 'photo': [{'file_id': 'abc'}], 'caption': 'chart'}}
        self.assertEqual(photo_receipt(ack, 'fixture_bot', '-1001', 'chart')['message_id'], 17)
        for field, value in (('photo', []), ('caption', 'other'), ('chat', {'id': 9})):
            bad = copy.deepcopy(ack)
            bad['result'][field] = value
            with self.assertRaises(ValueError):
                photo_receipt(bad, 'fixture_bot', '-1001', 'chart')

    def test_photo_requires_the_same_saved_fingerprint_and_text_receipt(self):
        data = {'fingerprint': 'current'}
        receipt = {'message_id': 5}
        pending = {'delivery_receipt': receipt}
        stored = {'fingerprint': 'current', 'delivery_receipt': receipt}
        verify_send_eligibility(data, pending, receipt, stored)
        stored['fingerprint'] = 'newer'
        with self.assertRaises(RuntimeError):
            verify_send_eligibility(data, pending, receipt, stored)

    def test_uncertain_photo_is_recorded_and_never_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'chart.png'
            path.write_bytes(b'fixture')
            receipt = Path(tmp) / 'receipt.json'
            env = {'TELEGRAM_BOT_TOKEN': 'fixture', 'TELEGRAM_CHAT_ID': '-1001',
                   'EXPECTED_TELEGRAM_BOT_USERNAME': 'fixture_bot'}
            with patch.dict('os.environ', env), patch('urllib.request.urlopen', side_effect=TimeoutError) as request:
                with self.assertRaisesRegex(RuntimeError, 'unconfirmed'):
                    send_photo(path, {'snapshot_date': '20261012', 'fingerprint': 'fixture'}, receipt)
            self.assertEqual(request.call_count, 1)
            self.assertEqual(json.loads(receipt.read_text(encoding='utf-8'))['status'], 'attempted_unconfirmed')


if __name__ == '__main__':
    unittest.main()
