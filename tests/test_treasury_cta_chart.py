import json
from pathlib import Path
import tempfile
import unittest

from treasury_cta_chart import (
    Page,
    bond_rate_position_summary,
    fx_from_alert,
    notional,
    nq_position_equity_effect,
    point_list,
    rate_equity_effect,
    render,
    repo_equity_effect,
    short_direction,
    weekly_position_components,
)
from treasury_cta_chart_delivery import deliver


class ChartTests(unittest.TestCase):
    def test_chart_text_is_not_silently_truncated(self):
        page = Page('1 / 2 · 현재 상태', '2026-12-14 08:19 KST')
        with self.assertRaisesRegex(RuntimeError, 'image withheld'):
            page.wrapped(10, 10, '이 내용은 중요한 설명이므로 여러 줄로 나뉘어야 하며 잘려서는 안 됩니다', 80, 18, max_lines=1)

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

    def test_plain_language_rate_and_funding_impacts_are_two_sided_and_qualified(self):
        self.assertIn('성장주에 부담', rate_equity_effect(.1))
        self.assertIn('경기·신용 악화', rate_equity_effect(-.1))
        self.assertIn('레버리지·위험선호에 부담', repo_equity_effect(.26))
        self.assertIn('상승을 보장하지', repo_equity_effect(-.26))
        self.assertIn('확인 불가', rate_equity_effect(None))
        self.assertIn('확인 불가', repo_equity_effect(None))

    def test_cftc_gross_position_changes_are_derived_from_net_and_short(self):
        self.assertEqual(
            weekly_position_components({'leveraged_net_wow': -148921, 'leveraged_short_wow': 138504}),
            {'net': -148921, 'long': -10417, 'short': 138504},
        )
        self.assertIsNone(weekly_position_components({'leveraged_net_wow': 5}))
        self.assertIn('금리 상방 압력 잠재', bond_rate_position_summary(-.1, -2617385, -148921))
        self.assertIn('엇갈립니다', bond_rate_position_summary(-.1, -2617385, -148921))
        self.assertIn('같은 방향', bond_rate_position_summary(.1, -2617385, -148921))
        self.assertIn('완화 가능성', bond_rate_position_summary(-.1, -2617385, 148921))

    def test_nq_short_cover_context_requires_official_price_up_and_oi_down(self):
        text = nq_position_equity_effect(-830, 17231, 1.18, 8419, True)
        self.assertIn('순숏 축소', text)
        self.assertIn('OI +8,419계약', text)
        self.assertIn('조건 미충족', text)
        candidate = nq_position_equity_effect(-5000, 2000, 1.2, -10000, True)
        self.assertIn('가능성과 부합', candidate)
        pending = nq_position_equity_effect(-830, 17231, None, None, False)
        self.assertIn('공식 가격·OI', pending)

    def test_missing_sources_render_as_unavailable(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            render({'checked_kst': '2026-12-07T07:45:00+09:00'}, '환율 기준: 확인 불가', tmp)
            for name in ('treasury_cta_chart_1.png', 'treasury_cta_chart_2.png'):
                image = Path(tmp) / name
                self.assertGreater(image.stat().st_size, 10000)
                with Image.open(image) as photo:
                    self.assertEqual(photo.size, (1200, 1690))


class DeliveryTests(unittest.TestCase):
    def test_operational_images_are_prepared_and_acknowledged_before_state_commit(self):
        workflow = (Path(__file__).parents[1] / '.github/workflows/treasury-cta-squeeze-telegram-alert.yml').read_text(encoding='utf-8')
        steps = (
            'Prepare and verify CTA charts before Telegram delivery',
            'Send interpreted Telegram alert',
            'Send CTA chart to the same Telegram recipient',
            'Finalize CTA state',
            'Commit CTA state',
        )
        positions = [workflow.index(f'- name: {step}') for step in steps]
        self.assertEqual(positions, sorted(positions))
        prep_start = positions[0]
        prep_end = workflow.find('\n      - name:', prep_start + 1)
        self.assertNotIn('continue-on-error: true', workflow[prep_start:prep_end])
        image_start = positions[2]
        image_end = workflow.find('\n      - name:', image_start + 1)
        self.assertNotIn('continue-on-error: true', workflow[image_start:image_end])
        finalize_start = positions[3]
        finalize_end = workflow.find('\n      - name:', finalize_start + 1)
        finalize = workflow[finalize_start:finalize_end]
        self.assertIn('treasury_cta_chart_receipt.json', finalize)
        self.assertIn('receipt.get("status") != "confirmed"', finalize)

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
