import json
from pathlib import Path
import tempfile
import unittest

from treasury_cta_chart import fx_from_alert, notional, point_list, render, short_direction
from treasury_cta_chart_delivery import deliver


class ChartTests(unittest.TestCase):
    def test_verified_rate_and_notional(self):
        rate, basis = fx_from_alert('환율 기준: 2026-12-04 ECB/Frankfurter · 조회 2026-12-07 07:45 KST, 1달러=1,319.85원')
        self.assertEqual(rate, 1319.85)
        self.assertIn('2026-12-04', basis)
        self.assertEqual(notional(-2468464, rate), '액면 약 325.8조원')
        self.assertEqual(notional(98452, rate), '액면 약 13.0조원')
        self.assertEqual(fx_from_alert('환율 기준: 확인 불가'), (None, None))
        self.assertEqual(notional(123, None), '원화 환산 확인 불가')

    def test_comparisons_reject_bad_date_or_bad_arithmetic(self):
        comparisons = {
            '1': {'date': '2026-11-03', 'value': 4.95, 'change': .13},
            '2': {'date': '2026-10-04', 'value': 5.28, 'change': -.20},
            '3': {'date': '2026-09-03', 'value': 4.77, 'change': .30},
        }
        points = point_list('2026-12-03', 5.08, comparisons)
        self.assertEqual([p[0].isoformat() for p in points], ['2026-11-03', '2026-12-03'])
        self.assertEqual(short_direction(-2468464, 98452), '순숏 축소')
        self.assertEqual(short_direction(-18061, -9124), '순숏 확대')
        self.assertEqual(short_direction(-18061, -20362), '순롱에서 순숏으로 전환')
        self.assertEqual(short_direction(0, 100), '순숏 해소 · 중립')
        self.assertEqual(short_direction(-100, -100), '중립에서 순숏으로 전환')

    def test_missing_sources_render_as_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            render({'checked_kst': '2026-12-07T07:45:00+09:00'}, '환율 기준: 확인 불가', tmp)
            for name in ('treasury_cta_chart_1.png', 'treasury_cta_chart_2.png'):
                self.assertGreater((Path(tmp) / name).stat().st_size, 10000)


class DeliveryTests(unittest.TestCase):
    def test_parent_required_and_timeout_never_retries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent, receipt = root / 'parent.json', root / 'receipt.json'
            images = [root / '1.png', root / '2.png']
            for image in images:
                image.write_bytes(b'not-a-real-image')
            calls = []
            def post(_token, _chat, image, _caption):
                calls.append(image.name)
                if len(calls) == 1:
                    return {'ok': True, 'result': {'message_id': 10, 'chat': {'id': 123}}}
                raise TimeoutError('ambiguous')
            result = deliver(parent, images, receipt, 'token', '123', post=post)
            self.assertEqual(result['status'], 'not_attempted')
            self.assertEqual(calls, [])
            parent.write_text(json.dumps({'message_id': 5, 'chat_id_match': True}), encoding='utf-8')
            result = deliver(parent, images, receipt, 'token', '123', post=post)
            self.assertEqual(calls, ['1.png', '2.png'])
            self.assertEqual(result['status'], 'unconfirmed')
            self.assertEqual(result['images'][0]['status'], 'confirmed')
            self.assertEqual(result['images'][1]['reason'], 'TimeoutError')
            self.assertEqual(json.loads(receipt.read_text(encoding='utf-8')), result)

    def test_both_messages_require_matching_telegram_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent, receipt = root / 'parent.json', root / 'receipt.json'
            parent.write_text(json.dumps({'message_id': 5, 'chat_id_match': True}), encoding='utf-8')
            images = [root / '1.png', root / '2.png']
            for image in images:
                image.write_bytes(b'not-a-real-image')
            count = []
            def post(_token, _chat, _image, _caption):
                count.append(1)
                return {'ok': True, 'result': {'message_id': len(count) + 10, 'chat': {'id': 123}}}
            result = deliver(parent, images, receipt, 'token', '123', post=post)
            self.assertEqual(result['status'], 'confirmed')
            self.assertEqual([item['message_id'] for item in result['images']], [11, 12])


if __name__ == '__main__':
    unittest.main()
