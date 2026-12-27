"""Regression on ICI's holiday-shortened release, without network or delivery."""
import ast
from datetime import date, datetime
import math
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from market_time_windows import subtract_calendar_months


def load_functions(*names):
    tree = ast.parse(Path("scripts/us_fund_flow_watch.py").read_text(encoding="utf-8"))
    nodes = [x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name in names]
    assert len(nodes) == len(names)
    scope = {
        "date": date, "datetime": datetime, "math": math, "re": re,
        "BeautifulSoup": BeautifulSoup,
        "clean_text": lambda x: " ".join(BeautifulSoup(x, "html.parser").get_text(" ", strip=True).split()),
        "parse_num": lambda x: float(str(x).replace(",", "")),
        "subtract_calendar_months": subtract_calendar_months,
        "first_date": lambda x: None,
        "semantic_fingerprint": lambda x: "0" * 64,
        "CHART_OBSERVATIONS": {},
    }
    exec(compile(ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[])),
                 "scripts/us_fund_flow_watch.py", "exec"), scope)
    return scope


class HolidayReleaseRegression(unittest.TestCase):
    def test_standard_holiday_year_rollover_and_fail_closed(self):
        scope = load_functions("_ici_period_from_prose", "_ici_published_date")
        parse = scope["_ici_period_from_prose"]
        self.assertEqual(parse("November 25, 2026 | Print six-day period ended Tuesday, November 24"), date(2026, 11, 24))
        self.assertEqual(parse("December 3, 2026 | Print eight-day period ended Wednesday, December 2"), date(2026, 12, 2))
        self.assertEqual(parse("December 2, 2026 | Print six-day period ended November 24, 2026"), date(2026, 11, 24))
        self.assertEqual(parse("October 29, 2026 | Print week ended Wednesday, October 28"), date(2026, 10, 28))
        self.assertEqual(parse("January 2, 2027 | Print week ended Thursday, December 31"), date(2026, 12, 31))
        for invalid in (
            "November 25, 2026 | Print five-day period ended November 24",
            "six-day period ended November 24",
            "six-day period ended November 24, 2026",
            "November 25, 2026 | Print six-day period ended Wednesday, November 24",
            "November 25, 2026 | Print six-day period ended November 26, 2026",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                parse(invalid)

    def test_both_actual_release_shapes_and_table_prose_gate(self):
        names = ("_ici_period_from_prose", "_ici_published_date", "_ici_table_rows",
                 "_ici_weekly_history", "_ici_weekly_flow_horizon", "_ici_collective_trust_note",
                 "_ici_balance_change_horizon", "parse_ici_combined", "parse_ici_mmf")
        scope = load_functions(*names)
        # Minimal fixtures transcribed from the 2026-12-02 and 2026-11-25 ICI
        # release tables, preserving only data needed for this regression.
        combined = """December 2, 2026 | Print
        Total estimated outflows were $20.65 billion for the six-day period ended November 24, 2026.
        <table><tr><th></th><th>11/24/2026</th><th>11/18/2026</th><th>11/11/2026</th>
        <th>11/4/2026</th><th>10/28/2026</th></tr>
        <tr><td>Equity</td><td>-8,633</td></tr>
        <tr><td>Domestic</td><td>-775</td><td>38,241</td><td>31,506</td><td>11,914</td><td>7,097</td></tr>
        <tr><td>World</td><td>-7,858</td></tr><tr><td>Hybrid</td><td>-4,714</td></tr>
        <tr><td>Bond</td><td>-4,219</td></tr><tr><td>Commodity</td><td>-3,080</td></tr>
        <tr><td>Total</td><td>-20,647</td></tr></table>"""
        mmf = """November 25, 2026 | Print
        Total money market fund assets increased by $2.49 billion to $7.98 trillion for the
        six-day period ended Tuesday, November 24.
        <table><tr><th></th><th>11/24/2026</th><th>11/18/2026</th><th>$ Change*</th><th>11/11/2026</th></tr>
        <tr><td>Total</td><td>7,978.93</td><td>7,976.44</td><td>2.49</td><td>7,980.02</td></tr></table>"""
        scope.update({"ICI_COMBINED": "official-combined", "ICI_MMF": "official-mmf",
                      "browser_html": lambda url: combined if url == "official-combined" else mmf,
                      "browser_ici_mmf_workbook": lambda year: (_ for _ in ()).throw(RuntimeError("test unavailable"))})
        flow = scope["parse_ici_combined"]()
        cash = scope["parse_ici_mmf"]()
        self.assertEqual(flow["period"], "November 24, 2026")
        self.assertEqual(flow["metrics"]["domestic"], -0.775)
        self.assertEqual(cash["metrics"]["assets_bn"], 7978.93)
        self.assertEqual(cash["metrics"]["weekly_change_bn"], 2.49)
        self.assertEqual(scope["CHART_OBSERVATIONS"]["combined"][-1]["value_bn"], -0.775)
        self.assertEqual(scope["CHART_OBSERVATIONS"]["mmf"][-1]["value_bn"], 7978.93)
        scope["browser_html"] = lambda url: combined.replace("11/24/2026", "11/23/2026")
        with self.assertRaisesRegex(RuntimeError, "header/prose date mismatch"):
            scope["parse_ici_combined"]()

    def test_ici_december_eight_day_mmf_release_and_fail_closed(self):
        names = ("_ici_period_from_prose", "_ici_published_date", "_ici_table_rows",
                 "_ici_weekly_history", "_ici_balance_change_horizon", "parse_ici_mmf")
        scope = load_functions(*names)
        # Values and wording from ICI's December 3 release. Its November 24
        # comparison was revised to 7,978.88; the table's 0.01 rounding is real.
        mmf = """December 3, 2026 | Print
        Total money market fund assets increased by $96.74 billion to $8.08 trillion
        for the eight-day period ended Wednesday, December 2.
        <table><tr><th></th><th>12/2/2026</th><th>11/24/2026</th><th>$ Change*</th><th>11/18/2026</th></tr>
        <tr><td>Total</td><td>8,075.61</td><td>7,978.88</td><td>96.74</td><td>7,976.44</td></tr></table>"""
        scope.update({"ICI_MMF": "official-mmf", "browser_html": lambda url: mmf,
                      "browser_ici_mmf_workbook": lambda year: (_ for _ in ()).throw(RuntimeError("test unavailable"))})
        result = scope["parse_ici_mmf"]()
        self.assertEqual(result["period"], "December 02, 2026")
        self.assertEqual(result["metrics"]["assets_bn"], 8075.61)
        self.assertEqual(result["metrics"]["weekly_change_bn"], 96.74)
        self.assertEqual(scope["CHART_OBSERVATIONS"]["mmf"][-1]["value_bn"], 8075.61)
        scope["browser_html"] = lambda url: mmf.replace("12/2/2026", "12/1/2026")
        with self.assertRaisesRegex(RuntimeError, "header/prose date mismatch"):
            scope["parse_ici_mmf"]()
        scope["browser_html"] = lambda url: mmf.replace("96.74</td>", "86.74</td>")
        with self.assertRaisesRegex(RuntimeError, "reported change differs"):
            scope["parse_ici_mmf"]()
        scope["browser_html"] = lambda url: mmf.replace("Wednesday, December 2", "Tuesday, December 2")
        with self.assertRaisesRegex(RuntimeError, "conflicts with the stated weekday"):
            scope["parse_ici_mmf"]()


class TreasuryHistoryRegression(unittest.TestCase):
    DEC = ("2026-12-23", "2026-12-24", "2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31")

    @staticmethod
    def xml(days):
        entries = "".join(
            f"<entry><content><m:properties><d:NEW_DATE>{day}T00:00:00</d:NEW_DATE>"
            f"<d:BC_2YEAR>4.85</d:BC_2YEAR><d:BC_10YEAR>5.{day[-2:]}</d:BC_10YEAR>"
            "</m:properties></content></entry>" for day in days)
        return ('<feed xmlns="http://www.w3.org/2005/Atom" '
                'xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata" '
                'xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices">'
                '<title>DailyTreasuryYieldCurveRateData</title>'
                '<id>https://home.treasury.gov/resource-center/data-chart-center/interest-rates/'
                'pages/xml-item?data=daily_treasury_yield_curve</id>' + entries + '</feed>')

    def history(self, today, periods):
        scope = load_functions("_treasury_official_history")
        def get(url, timeout):
            key = url.rsplit("=", 1)[-1]
            self.assertIn("field_tdr_date_value_month=" if len(key) == 6 else "field_tdr_date_value=", url)
            return SimpleNamespace(url=url, content=periods[key].encode())
        scope.update(ET=ET, get=get)
        return scope["_treasury_official_history"](today=today)

    def test_year_rollover_including_before_first_publication(self):
        dec = self.xml(self.DEC)
        blank = self.xml([])
        periods = {"2026": dec, "202612": dec, "2027": blank, "202701": blank}
        result = self.history(date(2027, 1, 1), periods)
        self.assertEqual(result["date"], date(2026, 12, 31))
        self.assertTrue(result["source_url"].endswith("=2026"))
        self.assertEqual(result["five_day_bp"], 8.0)
        self.assertEqual(len(result["source_urls"]), 4)
        jan = self.xml(["2027-01-04"])
        periods.update({"2027": jan, "202701": jan})
        result = self.history(date(2027, 1, 4), periods)
        self.assertEqual(result["observation_dates"], [*self.DEC[1:], "2027-01-04"])
        self.assertEqual((result["y2"], result["y10"], result["five_day_bp"]), (4.85, 5.04, -20.0))
        self.assertTrue(result["source_url"].endswith("=2027"))
        periods["2027"] = blank
        with self.assertRaisesRegex(RuntimeError, "annual/monthly mismatch"):
            self.history(date(2027, 1, 4), periods)

    def test_reject_mismatches_incomplete_and_invalid_feeds(self):
        good = self.xml(self.DEC)
        for xml in (self.xml(self.DEC[:-1]), good.replace("5.31", "5.30"), good.replace("4.85", "4.80")):
            with self.subTest(xml=xml[-150:]), self.assertRaisesRegex(RuntimeError, "annual/monthly mismatch"):
                self.history(date(2026, 12, 31), {"2026": good, "202612": xml})
        for xml in (self.xml(self.DEC[:5]), self.xml((*self.DEC, self.DEC[-1])),
                    self.xml(("2026-12-01", *self.DEC[1:])), self.xml((*self.DEC, "2027-01-04")),
                    good.replace("5.31", "NaN"), good.replace("5.31", "20.00"),
                    good.replace("<d:BC_2YEAR>", '<d:BC_2YEAR m:null="true">', 1),
                    good.replace("<d:BC_10YEAR>5.31</d:BC_10YEAR>", ""),
                    good.replace("</feed>", '<link rel="next"/></feed>'),
                    good.replace("DailyTreasuryYieldCurveRateData", "OtherSeries")):
            with self.subTest(xml=xml[-150:]), self.assertRaises(RuntimeError):
                self.history(date(2026, 12, 31), {"2026": xml, "202612": xml})

    def test_fed_gate_remains_independent(self):
        scope = load_functions("fetch_hartnett_macro_context", "_fed_target_from_official", "bond_yield_band")
        scope.update(ZoneInfo=ZoneInfo, _treasury_official_history=lambda: {"date": date(2026, 12, 31)},
                     rss_items=lambda url: [], FED_MONETARY_RSS="rss",
                     FED_CURRENT_VERIFIED_FALLBACK="unavailable", get=lambda *a, **kw: SimpleNamespace(text=""))
        with self.assertRaisesRegex(RuntimeError, "No verified current FOMC statement"):
            scope["fetch_hartnett_macro_context"]()


if __name__ == "__main__":
    unittest.main()
