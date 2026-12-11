import json
import unittest
from unittest.mock import patch

from scripts import crypto_alert_format as fmt
from scripts import crypto_liquidity_watch as watch


ROWS_2026 = [
    ("11/23/2026", "4.92", "5.29"),
    ("11/24/2026", "4.91", "5.30"),
    ("11/25/2026", "4.85", "5.24"),
    ("11/27/2026", "4.94", "5.33"),
    ("11/30/2026", "4.93", "5.31"),
    ("12/01/2026", "5.06", "5.41"),
]


def csv_bytes(rows):
    return ("Date,10 Yr,30 Yr\n" + "".join(
        f"{date},{y10},{y30}\n" for date, y10, y30 in rows
    )).encode("utf-8")


def current_bytes(effective="2026-12-01", current_date="12/01/2026", y10="5.06", y30="5.41", complete=True):
    return json.dumps({
        "schema_version": 1,
        "complete": complete,
        "legacy_type": "daily_treasury_yield_curve",
        "rate_type": "par_yield_curve",
        "effective_date": effective,
        "current": {"Date": current_date, "10 Yr": y10, "30 Yr": y30},
    }).encode("utf-8")


class TreasuryFeedMixin:
    def fetcher(self, current=None, annual=None, prior=None):
        def fetch(url, timeout=35):
            if url.endswith("/api/rates/daily_treasury_yield_curve/current.json"):
                return current or current_bytes()
            if url.endswith("/par-yield-curve-rates-2026.csv"):
                return annual or csv_bytes(reversed(ROWS_2026))
            if url.endswith("/par-yield-curve-rates-2025.csv") and prior is not None:
                return prior
            # The official TextView HTML is now a JS-rendered table shell.
            if "TextView?" in url:
                return b"<html><table><thead></thead><tbody></tbody></table></html>"
            raise AssertionError(url)
        return fetch

    def test_official_current_and_archive_are_reconciled(self):
        with patch.object(watch, "fetch", side_effect=self.fetcher()):
            got = watch.treasury_rates()
        self.assertEqual(got["date"], "2026-12-01")
        self.assertEqual((got["10y"], got["30y"]), (5.06, 5.41))
        self.assertEqual(got["prev_date"], "2026-11-30")
        self.assertEqual((got["daily_10y_bp"], got["daily_30y_bp"]), (13.0, 10.0))
        self.assertEqual(got["prev5_date"], "2026-11-23")

    def test_incomplete_or_mismatched_official_data_fails_closed(self):
        for current, expected in ((current_bytes(complete=False), "metadata"), (current_bytes(y10="5.07"), "mismatch")):
            with self.subTest(current=current), patch.object(watch, "fetch", side_effect=self.fetcher(current=current)):
                with self.assertRaisesRegex(RuntimeError, expected):
                    watch.treasury_rates()

    def test_duplicate_dates_and_missing_six_day_history_fail_closed(self):
        duplicate = csv_bytes(ROWS_2026 + [ROWS_2026[-1]])
        with patch.object(watch, "fetch", side_effect=self.fetcher(annual=duplicate)):
            with self.assertRaisesRegex(RuntimeError, "duplicate"):
                watch.treasury_rates()
        short = csv_bytes(ROWS_2026[-2:])
        with patch.object(watch, "fetch", side_effect=self.fetcher(annual=short, prior=csv_bytes([]))):
            with self.assertRaisesRegex(RuntimeError, "fewer than six"):
                watch.treasury_rates()

    def test_missing_recent_rate_is_not_skipped(self):
        rows = list(ROWS_2026)
        rows[-3] = (rows[-3][0], "N/A", rows[-3][2])
        with patch.object(watch, "fetch", side_effect=self.fetcher(annual=csv_bytes(rows))):
            with self.assertRaisesRegex(RuntimeError, "missing"):
                watch.treasury_rates()

    def test_future_effective_date_is_rejected(self):
        import datetime as dt
        future = dt.datetime.now(watch.KST).date() + dt.timedelta(days=1)
        current = current_bytes(effective=future.isoformat(), current_date=future.strftime("%m/%d/%Y"))
        with patch.object(watch, "fetch", side_effect=self.fetcher(current=current)):
            with self.assertRaisesRegex(RuntimeError, "future"):
                watch.treasury_rates()

    def test_previous_year_is_used_for_first_six_official_observations(self):
        current = current_bytes(effective="2026-01-05", current_date="01/05/2026", y10="4.17", y30="4.85")
        annual = csv_bytes([("01/05/2026", "4.17", "4.85"), ("01/02/2026", "4.19", "4.86")])
        prior = csv_bytes([("12/31/2025", "4.18", "4.84"), ("12/30/2025", "4.17", "4.83"), ("12/29/2025", "4.16", "4.82"), ("12/26/2025", "4.15", "4.81")])
        with patch.object(watch, "fetch", side_effect=self.fetcher(current=current, annual=annual, prior=prior)):
            got = watch.treasury_rates()
        self.assertEqual(got["prev_date"], "2026-01-02")
        self.assertEqual(got["prev5_date"], "2025-12-26")

    def test_failed_rate_lookup_never_displays_retained_rates_as_current(self):
        state = {
            "rates": {"date": "2026-11-30", "10y": 4.93, "30y": 5.31, "daily_10y_bp": -1.0, "daily_30y_bp": -2.0},
            "btc_etf": {},
            "errors": ["rates: Treasury 10Y/30Y rows could not be parsed"],
        }
        with patch.object(fmt, "load_pending_state", return_value=state):
            rendered = fmt.format_alert("조회시각(KST): 2026-12-02T18:34:48+09:00")
        self.assertIn("금리 · 이번 조회 확인 불가", rendered)
        self.assertNotIn("4.93%", rendered)
        self.assertNotIn("5.31%", rendered)

    def test_successful_rate_line_has_the_official_date(self):
        state = {"rates": {"date": "2026-12-01", "10y": 5.06, "30y": 5.41, "daily_10y_bp": 13.0, "daily_30y_bp": 10.0}, "btc_etf": {}, "errors": []}
        with patch.object(fmt, "load_pending_state", return_value=state):
            rendered = fmt.format_alert("조회시각(KST): 2026-12-02T18:34:48+09:00")
        self.assertIn("2026-12-01", rendered)
        self.assertIn("5.06%", rendered)
        self.assertIn("5.41%", rendered)


class TreasuryFeedTest(TreasuryFeedMixin, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
