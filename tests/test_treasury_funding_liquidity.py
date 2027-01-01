import datetime as dt
import json
import types
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

import requests
import treasury_credit_flow_watch_ishares as watcher
import treasury_funding_liquidity as funding


class FundingTests(unittest.TestCase):
    def test_spread_uses_effective_policy_date(self):
        day = dt.date(2026, 12, 29)
        policy = [(dt.date(2026, 12, 10), 4.15), (dt.date(2027, 1, 2), 4.0)]
        rows = funding.spread_series({day: 4.21, day+dt.timedelta(days=1): 4.20}, policy)
        self.assertEqual([r["bps"] for r in rows], [6.0, 5.0])
        self.assertEqual([r["iorb"] for r in rows], [4.15, 4.15])

    def test_rates_do_not_make_holiday_observations(self):
        raw = json.dumps({"refRates": [
            {"type": "SOFR", "effectiveDate": "2026-12-29", "percentRate": 4.21},
            {"type": "SOFR", "effectiveDate": "2026-12-30", "percentRate": 4.20},
        ]})
        rows = funding.parse_rates(raw, "SOFR", dt.date(2026,12,28), dt.date(2027,1,1))
        self.assertEqual(len(rows), 2)
        with self.assertRaises(ValueError):
            funding.parse_rates(raw, "TGCR", dt.date(2026,12,28), dt.date(2027,1,1))

    def test_rrp_filters_term_operations_and_converts_units(self):
        base = {"operationType": "Reverse Repo", "term": "Overnight", "auctionStatus": "Results",
                "operationMethod": "Fixed Rate", "operationDate": "2026-12-30", "totalAmtAccepted": 600000000}
        raw = json.dumps({"repo": {"operations": [base, {**base, "term": "Term"}]}})
        self.assertEqual(funding.parse_rrp(raw, dt.date(2026,12,1), dt.date(2026,12,31)),
                         {dt.date(2026,12,30): 0.6})
        with self.assertRaises(ValueError):
            funding.parse_rrp(json.dumps({"repo":{"operations":[base,base]}}),
                              dt.date(2026,12,1), dt.date(2026,12,31))

    def test_h41_weekly_averages_and_wednesday_assets(self):
        raw = """<table><tr><th>Averages of daily figures Week ended Dec 30, 2026</th></tr>
        <tr><td>U.S. Treasury, General Account</td><td>899,430</td><td>- 944</td><td>1</td><td>925,189</td></tr>
        <tr><td>Reserve balances with Federal Reserve Banks</td><td>2,962,022</td><td>+ 11,649</td><td>1</td><td>2,954,369</td></tr>
        </table><table><tr><th>Eliminations from consolidation Wednesday Dec 30, 2026</th></tr>
        <tr><td>Total assets</td><td>(0)</td><td>6,750,637</td><td>- 7,426</td><td>1</td></tr></table>"""
        w = funding.parse_h41(raw, dt.date(2027,1,1))
        self.assertEqual(w["tga"], [899.43, 900.374])
        self.assertEqual(w["reserves"], [2962.022, 2950.373])
        self.assertEqual(w["assets"], [6750.637, 6758.063])

    def test_hy_change_order_and_fx_units(self):
        raw = "(BAMLH0A0HYM2) Observations 2026-12-30: 3.56 2026-12-29: 3.51 Units:"
        previous, current = funding.parse_fred_hy(raw, dt.date(2027,1,1))
        self.assertAlmostEqual((current[1]-previous[1])*100, 5)
        self.assertIn("약 1.3조원", funding.amount(1, 1328.35))
        self.assertIn("-$1.000B", funding.signed_amount(-1, 1328.35))

    def test_policy_note_requires_effective_date(self):
        text = "interest rate paid on reserve balances to 4.15 percent, effective December 10, 2026."
        self.assertEqual(funding.parse_policy_note(text, dt.date(2026,12,9)), (dt.date(2026,12,10),4.15))
        with self.assertRaises(ValueError):
            funding.parse_policy_note(text, dt.date(2026,11,1))

    def test_treasury_new_year_404_uses_published_prior_year(self):
        real_datetime = dt.datetime
        class Frozen:
            @staticmethod
            def now(tz):
                return real_datetime(2027,1,1,12,tzinfo=ZoneInfo("America/New_York")).astimezone(tz)
        xml = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices">
        <entry><d:NEW_DATE>2026-12-31T00:00:00</d:NEW_DATE><d:BC_2YEAR>4.8</d:BC_2YEAR>
        <d:BC_10YEAR>5.1</d:BC_10YEAR><d:BC_30YEAR>5.5</d:BC_30YEAR></entry>
        <entry><d:NEW_DATE>2026-12-30T00:00:00</d:NEW_DATE><d:BC_2YEAR>4.9</d:BC_2YEAR>
        <d:BC_10YEAR>5.2</d:BC_10YEAR><d:BC_30YEAR>5.6</d:BC_30YEAR></entry></feed>"""
        def get(url, **kwargs):
            if "value=2027" in url:
                raise requests.HTTPError(response=types.SimpleNamespace(status_code=404))
            return types.SimpleNamespace(content=xml.encode(), raise_for_status=lambda: None)
        with patch.object(watcher, "dt", types.SimpleNamespace(datetime=Frozen)), patch.object(watcher.requests, "get", get):
            current, previous, _, _ = watcher.get_curve_pair()
        self.assertEqual(current["date"], "2026-12-31")
        self.assertEqual(previous["date"], "2026-12-30")

    def test_new_year_exchange_holiday_uses_last_session(self):
        now = dt.datetime(2027,1,1,15,tzinfo=ZoneInfo("Asia/Seoul"))
        self.assertEqual(watcher._us_latest_weekday(now), "2026-12-31")


if __name__ == "__main__":
    unittest.main()
