import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from treasury_credit_flow_delivery import EXPECTED_BOT_USERNAME
from treasury_credit_flow_image import etf_flows
from treasury_credit_flow_photo import DATA_NAME, PNG_NAME, RECEIPT_NAME, deliver
from treasury_positioning_watch import _weekly_comparison, parse_h10_usdkrw
from treasury_trend_plot import dated_values


class TrendInputsTest(unittest.TestCase):
    def test_etf_flow_does_not_cross_missing_session(self):
        source = "https://www.ishares.com/example"
        sessions = ["2026-11-25", "2026-11-27", "2026-11-30", "2026-12-01",
                    "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07", "2026-12-08"]
        history = [
            dict(ticker="TLT", source=source, date=day, nav_date=day, shares_date=day,
                 shares=1000 + 2 * i, nav=10 + i)
            for i, day in enumerate(sessions) if i != 2
        ]
        results = {row["date"]: row for row in etf_flows("TLT", source, history, sessions)}
        self.assertEqual(results["2026-11-27"]["daily_usd"], 22.0)
        self.assertIsNone(results["2026-12-01"]["daily_usd"])
        self.assertIsNone(results["2026-12-07"]["five_usd"])
        self.assertEqual(results["2026-12-08"]["five_usd"], 160.0)

    def test_conflicting_date_is_a_gap(self):
        rows = [{"date": "2026-12-09", "yield": 4.95}, {"date": "2026-12-09", "yield": 4.91},
                {"date": "2026-12-10", "yield": 4.93}]
        self.assertEqual(dated_values(rows, "yield"), [("2026-12-09", None), ("2026-12-10", 4.93)])

    def test_h10_uses_last_available_won_rate_across_year_end(self):
        data = """
        <p>Release Date: January 4, 2027</p>
        <table><tr><th>COUNTRY</th><th>CURRENCY</th><th>Dec. 30</th><th>Dec. 31</th><th>Jan. 1</th></tr>
        <tr><th>SOUTH KOREA</th><td>WON</td><td>1318.10</td><td>1317.46</td><td>ND</td></tr></table>
        """
        info = parse_h10_usdkrw(data)
        self.assertEqual((info["date"], info["krw_per_usd"]), ("2026-12-31", 1317.46))

    def test_weekly_change_percentile_uses_only_past_156(self):
        import datetime as dt
        day = dt.date(2026, 12, 28)
        current = {"date": day.isoformat(), "long": 1000, "short": 2100, "net": -1100}
        population = []
        for i in range(1, 160):
            lng, short = 1000 - 10 * (i - 1), 2000 - 30 * (i - 1)
            date = day - dt.timedelta(days=7 * i)
            population.append({"date": date.isoformat(), "long": lng, "short": short, "net": lng - short})
            # A second publication in the same week must not double the sample.
            population.append({"date": (date + dt.timedelta(days=2)).isoformat(),
                               "long": lng + 1, "short": short + 1, "net": lng - short})
        comp = _weekly_comparison(current, population)
        self.assertEqual(comp["sample_n"], 156)
        self.assertEqual(comp["metrics"]["net_change"], {"median_contracts": 20, "percentile": 100.0})
        self.assertEqual(_weekly_comparison(current, population[:102])["metrics"], {})


class PhotoGateTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        (self.out / PNG_NAME).write_bytes(b"fixture chart")
        (self.out / DATA_NAME).write_bytes(b"fixture data")
        self.state = {"last_delivery": {
            "treasury_date": "2026-12-11", "bot_username": EXPECTED_BOT_USERNAME,
            "message_ids": [750], "chart": {
                "prepared_in_run": "41", "png_sha256": hashlib.sha256(b"fixture chart").hexdigest(),
                "data_sha256": hashlib.sha256(b"fixture data").hexdigest(),
            },
        }}

    def attempt(self, post, run_id="41"):
        return deliver(self.state, self.out, run_id=run_id, token="test-token", chat_id="-10042", post=post)

    def test_photo_requires_same_run_and_matching_photo_receipt(self):
        payload = {"ok": True, "result": {"chat": {"id": -10042}, "message_id": 752,
                                           "photo": [{"file_id": "fixture"}]}}
        post = Mock(return_value=Mock(status_code=200, json=Mock(return_value=payload)))
        self.assertEqual(self.attempt(post, run_id="42")["status"], "no_chart_bound_to_this_run")
        post.assert_not_called()
        self.assertEqual(self.attempt(post)["message_id"], 752)
        self.assertEqual(self.attempt(post)["status"], "existing_attempt_preserved")
        post.assert_called_once()

    def test_photo_timeout_leaves_an_unconfirmed_attempt(self):
        post = Mock(side_effect=requests.Timeout("fixture"))
        self.assertEqual(self.attempt(post)["status"], "unconfirmed")
        self.assertTrue((self.out / RECEIPT_NAME).is_file())
        self.assertEqual(self.attempt(post)["status"], "existing_attempt_preserved")
        post.assert_called_once()
