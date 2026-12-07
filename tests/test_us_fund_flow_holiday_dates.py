"""Regression on ICI's holiday-shortened release, without network or delivery."""
import ast
from datetime import date, datetime
import math
from pathlib import Path
import re
import unittest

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


if __name__ == "__main__":
    unittest.main()
