import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from us_positioning_calendar import (
    completed_us_session_candidates,
    latest_completed_us_session,
    scheduled_recovery_due,
)

NY = ZoneInfo("America/New_York")


class CompletedUSSessionTests(unittest.TestCase):
    def test_thanksgiving_is_not_misclassified_as_a_weekday_session(self):
        now = datetime(2026, 11, 26, 21, 0, tzinfo=NY)
        self.assertEqual(latest_completed_us_session(now), date(2026, 11, 25))

    def test_regular_close_requires_post_close_grace(self):
        before = datetime(2026, 11, 25, 16, 29, tzinfo=NY)
        after = datetime(2026, 11, 25, 16, 30, tzinfo=NY)
        self.assertEqual(latest_completed_us_session(before), date(2026, 11, 24))
        self.assertEqual(latest_completed_us_session(after), date(2026, 11, 25))

    def test_early_close_uses_actual_exchange_close(self):
        before = datetime(2026, 11, 27, 13, 29, tzinfo=NY)
        after = datetime(2026, 11, 27, 13, 30, tzinfo=NY)
        self.assertEqual(latest_completed_us_session(before), date(2026, 11, 25))
        self.assertEqual(latest_completed_us_session(after), date(2026, 11, 27))

    def test_candidates_skip_weekends_and_holidays(self):
        self.assertEqual(
            completed_us_session_candidates(date(2026, 11, 25), limit=5),
            [
                date(2026, 11, 25),
                date(2026, 11, 24),
                date(2026, 11, 23),
                date(2026, 11, 20),
                date(2026, 11, 19),
            ],
        )

    def test_naive_clock_is_rejected(self):
        with self.assertRaises(ValueError):
            latest_completed_us_session(datetime(2026, 11, 26, 21, 0))


class ScheduledDigestRecoveryTests(unittest.TestCase):
    # Run #2961 was created at 23:50:32 UTC on December 1 with a Dec 1 digest on main.
    now = datetime.fromisoformat("2026-12-01T23:50:32+00:00")
    deadline = datetime.fromisoformat("2026-12-02T11:45:00+09:00")
    prior = {"daily_digest_sent_date_kst": "2026-12-01", "seen": {}}

    def test_delayed_schedule_recovers_the_missing_korea_day(self):
        self.assertTrue(scheduled_recovery_due(self.prior, self.now, self.deadline))
        self.assertTrue(scheduled_recovery_due({"seen": {}}, self.now, self.deadline))

    def test_new_checkout_already_confirmed_or_ahead(self):
        for last in ("2026-12-02", "2026-12-03"):
            with self.subTest(last=last):
                state = dict(self.prior, daily_digest_sent_date_kst=last)
                self.assertFalse(scheduled_recovery_due(state, self.now, self.deadline))

    def test_queued_recovery_expires_and_cannot_cross_korea_dates(self):
        self.assertTrue(scheduled_recovery_due(self.prior, self.deadline, self.deadline))
        for clock in ("2026-12-02T11:45:01+09:00", "2026-12-03T08:50:32+09:00"):
            with self.subTest(clock=clock):
                self.assertFalse(scheduled_recovery_due(
                    self.prior, datetime.fromisoformat(clock), self.deadline
                ))

    def test_corrupt_state_cannot_authorize_a_recovery(self):
        for state in ({}, [], {"seen": {}, "daily_digest_sent_date_kst": "invalid"}):
            with self.subTest(state=state), self.assertRaises(ValueError):
                scheduled_recovery_due(state, self.now, self.deadline)


if __name__ == "__main__":
    unittest.main()
