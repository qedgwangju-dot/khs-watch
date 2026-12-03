"""Do not let a late schedule masquerade as a morning status."""
import datetime as dt
import os
import sys
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import kofia_preopen_window as window

KST = ZoneInfo('Asia/Seoul')


class MorningWindowTests(unittest.TestCase):
    def test_actual_previously_sent_early_status_is_blocked(self):
        actual = dt.datetime(2026, 12, 3, 2, 21, 32, tzinfo=KST)
        self.assertFalse(window.eligible(actual, 'schedule'))
        self.assertFalse(window.eligible(actual, 'workflow_run'))

    def test_expected_morning_and_boundary(self):
        for event in ('schedule', 'workflow_run'):
            self.assertTrue(window.eligible(dt.datetime(2026, 12, 3, 7, 5, tzinfo=KST), event))
            self.assertTrue(window.eligible(dt.datetime(2026, 12, 3, 7, 59, 59, tzinfo=KST), event))
            self.assertFalse(window.eligible(dt.datetime(2026, 12, 3, 8, 0, tzinfo=KST), event))
        self.assertFalse(window.eligible(dt.datetime(2026, 12, 5, 7, 5, tzinfo=KST), 'schedule'))
        self.assertFalse(window.eligible(dt.datetime(2026, 12, 3, 7, 5, tzinfo=KST), 'push'))

    def test_naive_time_fails_closed(self):
        with self.assertRaises(ValueError):
            window.eligible(dt.datetime(2026, 12, 3, 7, 5), 'schedule')

    def test_failed_query_is_not_called_completed(self):
        original = ('• 판정: 자료 미갱신 · 공식 조회 실패\n'
                    '• 원자료 조회 완료: 2026-12-03T02:21:11+09:00\n'
                    '• 오류: fetch failed')
        clarified = window.clarify_query_label(original)
        self.assertIn('• 원자료 조회 시각: 2026-12-03T02:21:11+09:00', clarified)
        self.assertNotIn('원자료 조회 완료', clarified)
        self.assertIn('• 오류: fetch failed', clarified)

    def test_kofia_wrapper_keeps_the_shared_sender_and_corrects_its_message(self):
        observed = {}
        def pretend_shared_main():
            observed['args'] = list(sys.argv)
            observed['message'] = window.preopen.build_kofia_message(None, 'source_collection_failed')
        with patch.object(window, 'eligible', return_value=True), \
             patch.object(window.preopen, 'build_kofia_message', return_value='• 원자료 조회 완료: now'), \
             patch.object(window.preopen, 'main', side_effect=pretend_shared_main), \
             patch.dict(os.environ, {'GITHUB_EVENT_NAME':'schedule'}), patch.object(sys, 'argv', ['test']):
            window.main()
        self.assertEqual(observed['args'], ['preopen_daily_status.py', '--family', 'kofia'])
        self.assertEqual(observed['message'], '• 원자료 조회 시각: now')


if __name__ == '__main__':
    unittest.main()
