"""Do not let a late schedule masquerade as a morning status."""
import datetime as dt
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


if __name__ == '__main__':
    unittest.main()
