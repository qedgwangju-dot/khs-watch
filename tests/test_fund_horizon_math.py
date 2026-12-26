"""Offline checks for official-period arithmetic and unavailable-history gates."""

import ast
import datetime as dt
from datetime import date, datetime
import html
import json
import math
from pathlib import Path
import re
import unittest

from bs4 import BeautifulSoup
from market_time_windows import select_monthly_anchors, subtract_calendar_months
from kofia_liquidity_source_guard import month_horizons, SIDS


def us_functions(*names):
    tree = ast.parse(Path("scripts/us_fund_flow_watch.py").read_text(encoding="utf-8"))
    selected = [node for node in tree.body
                if isinstance(node, ast.FunctionDef) and node.name in names]
    assert len(selected) == len(names)
    module = ast.fix_missing_locations(ast.Module(body=selected, type_ignores=[]))
    scope = {
        "date": date, "datetime": datetime, "math": math, "re": re,
        "BeautifulSoup": BeautifulSoup,
        "clean_text": lambda html: " ".join(
            BeautifulSoup(html, "html.parser").get_text(" ", strip=True).split()
        ),
        "parse_num": lambda value: float(str(value).replace(",", "")),
        "subtract_calendar_months": subtract_calendar_months,
    }
    exec(compile(module, "scripts/us_fund_flow_watch.py", "exec"), scope)
    return scope


def etf_monthly_function():
    tree = ast.parse(Path("scripts/treasury_etf_flow_watch.py").read_text(encoding="utf-8"))
    selected = [node for node in tree.body
                if isinstance(node, ast.FunctionDef)
                and node.name == "cumulative_monthly_flows"]
    assert len(selected) == 1
    module = ast.fix_missing_locations(ast.Module(body=selected, type_ignores=[]))
    scope = {"dt": dt, "math": math, "select_monthly_anchors": select_monthly_anchors}
    exec(compile(module, "scripts/treasury_etf_flow_watch.py", "exec"), scope)
    return scope["cumulative_monthly_flows"]


class FundHorizonMath(unittest.TestCase):
    def test_kofia_calendar_month_balance_deltas_use_common_official_anchor(self):
        series = {
            SIDS["deposit"]: [
                {"TMPV1": "20261102", "TMPV2": "90460000"},
                {"TMPV1": "20261002", "TMPV2": "88000000"},
                {"TMPV1": "20260731", "TMPV2": "86000000"},
            ],
            SIDS["credit"]: [
                {"TMPV1": "20261102", "TMPV2": "29220000"},
                {"TMPV1": "20261002", "TMPV2": "30000000"},
                {"TMPV1": "20260731", "TMPV2": "31000000"},
            ],
        }
        point = {}
        for anchor, mmf, cma in (
            ("20261002", "260000000", "100000000"),
            ("20260731", "250000000", "99000000"),
        ):
            point[SIDS["mmf"], anchor] = [{"TMPV1": "합계", "TMPV2": mmf}]
            point[SIDS["cma"], anchor] = [{"TMPV1": "합계", "TMPV8": cma}]
        current = {key: {"value": value} for key, value in {
            "deposit": 90460000, "mmf": 272710000,
            "cma": 102130000, "credit": 29220000,
        }.items()}
        windows = month_horizons("20261102", series, point, current, set(), [])
        self.assertEqual(windows["m1"]["anchor_date"], "20261002")
        self.assertEqual(windows["m1"]["changes"]["mmf"]["delta"], 12710000)
        self.assertEqual(windows["m3"]["target_date"], "20260802")
        self.assertEqual(windows["m3"]["anchor_date"], "20260731")
        self.assertEqual(windows["m3"]["changes"]["credit"]["delta"], -1780000)

    def test_ici_domestic_one_month_uses_each_official_week_once(self):
        scope = us_functions("_ici_weekly_history", "_ici_weekly_flow_horizon")
        # Values and dates are from ICI's October 28, 2026 combined release,
        # whose October 14 value includes unusual collective-trust activity.
        page = """<table><tr><th></th><th>10/21/2026</th><th>10/14/2026</th>
          <th>10/7/2026</th><th>9/30/2026</th><th>9/23/2026</th></tr>
          <tr><td>Domestic</td><td>7,090</td><td>-479,390</td>
          <td>-18,073</td><td>-7,282</td><td>5,696</td></tr></table>"""
        rows = scope["_ici_weekly_history"](page, ("domestic",))["domestic"]
        weekly = [{"date": row["date"], "value": row["value"] / 1000} for row in rows]
        one = scope["_ici_weekly_flow_horizon"](weekly, date(2026, 10, 21), 1)
        three = scope["_ici_weekly_flow_horizon"](weekly, date(2026, 10, 21), 3)
        self.assertEqual(one["observation_count"], 5)
        self.assertAlmostEqual(one["value_bn"], -491.959)
        self.assertIsNone(three["value_bn"])
        self.assertEqual(three["reason"], "weekly_history_does_not_cover_target_window")

    def test_ici_collective_trust_caveat_stays_with_affected_month(self):
        scope = us_functions("_ici_collective_trust_note", "_monthly_horizon_snapshot")
        weekly = [{"date": date(2026, 10, 14), "value": -479.390}]
        official_text = (
            "The outflows from domestic equity mutual funds for the week ending "
            "October 14 were primarily driven by activity in collective investment trusts, "
            "rather than by redemptions from individual investors."
        )
        note_week = scope["_ici_collective_trust_note"](official_text, weekly)
        self.assertEqual(note_week, "2026-10-14")
        self.assertIsNone(scope["_ici_collective_trust_note"]("", weekly))
        scope["_horizon_window_text"] = lambda *args, **kwargs: "comparison"
        ici = {"metrics": {
            "domestic_collective_trust_note_week": note_week,
            "domestic_flow_horizons": {
                "m1": {"value_bn": -491.959, "start_week_ended": "2026-09-23",
                       "end_week_ended": "2026-10-21"},
                "m3": {"value_bn": None},
            },
        }}
        lines = scope["_monthly_horizon_snapshot"](
            ici, None, None, None, None, None, None, None, 1341.0
        )
        self.assertTrue(any("집합투자신탁 활동" in line for line in lines))
        ici["metrics"]["domestic_flow_horizons"]["m1"]["start_week_ended"] = "2026-10-21"
        lines = scope["_monthly_horizon_snapshot"](
            ici, None, None, None, None, None, None, None, 1341.0
        )
        self.assertFalse(any("집합투자신탁 활동" in line for line in lines))

    def test_ici_mmf_balance_keeps_billion_dollar_units(self):
        scope = us_functions("_ici_weekly_history", "_ici_balance_change_horizon",
                             "parse_ici_mmf")
        page = """<p>Total money market fund assets decreased by $43.29 billion
          to $7.90 trillion for the week ended Wednesday, October 28</p>
          <table><tr><th></th><th>10/28/2026</th><th>10/21/2026</th>
          <th>10/14/2026</th><th>10/7/2026</th><th>9/30/2026</th>
          <th>9/23/2026</th></tr><tr><td>Total</td><td>7,901.28</td>
          <td>7,944.57</td><td>7,923.08</td><td>7,850.00</td>
          <td>7,825.00</td><td>7,800.00</td></tr></table>"""
        scope.update({
            "browser_html": lambda url: page,
            "browser_ici_mmf_workbook": lambda year: (_ for _ in ()).throw(
                RuntimeError("official XLS temporarily unavailable")
            ),
            "ICI_MMF": "https://www.ici.org/research/stats/mmf",
            "_ici_table_rows": lambda html, labels: (
                date(2026, 10, 28),
                {"total": {"cells": ["Total", "7901.28", "7944.57", "-43.29", "7923.08"]}},
            ),
            "_ici_period_from_prose": lambda text: date(2026, 10, 28),
            "_ici_published_date": lambda text: "October 29, 2026",
            "semantic_fingerprint": lambda value: "offline",
        })
        parsed = scope["parse_ici_mmf"]()
        self.assertEqual(parsed["metrics"]["assets_bn"], 7901.28)
        one = parsed["metrics"]["asset_balance_horizons"]["m1"]
        self.assertEqual(one["anchor_date"], "2026-09-23")
        self.assertAlmostEqual(one["change_bn"], 101.28)
        self.assertIsNone(parsed["metrics"]["asset_balance_horizons"]["m3"]["change_bn"])
        self.assertIn("official XLS temporarily unavailable", parsed["horizon_error"])

    def test_ici_mmf_extracts_holiday_extended_period_from_official_release(self):
        scope = us_functions(
            "_ici_table_rows", "_ici_weekly_history", "_ici_balance_change_horizon",
            "_ici_period_from_prose", "_ici_published_date", "parse_ici_mmf",
        )
        page = """<p>December 3, 2026 | Print</p>
          <p>Total money market fund assets increased by $96.74 billion to $8.08 trillion
          for the eight-day period ended Wednesday, December 2, the Investment Company
          Institute reported today.</p>
          <table><tr><th></th><th>12/2/2026</th><th>11/24/2026</th>
          <th>$ Change*</th><th>11/18/2026</th></tr>
          <tr><td>Total</td><td>8,075.61</td><td>7,978.88</td>
          <td>96.74</td><td>7,976.44</td></tr></table>"""
        scope.update({
            "browser_html": lambda url: page,
            "browser_ici_mmf_workbook": lambda year: (_ for _ in ()).throw(
                RuntimeError("official XLS unavailable in offline regression")
            ),
            "ICI_MMF": "https://www.ici.org/research/stats/mmf",
            "CHART_OBSERVATIONS": {},
            "semantic_fingerprint": lambda value: "offline",
        })

        parsed = scope["parse_ici_mmf"]()

        self.assertEqual(parsed["period"], "December 02, 2026")
        self.assertEqual(parsed["published"], "December 3, 2026")
        self.assertEqual(parsed["metrics"]["assets_bn"], 8075.61)
        self.assertEqual(parsed["metrics"]["assets_trillion"], 8.07561)
        self.assertEqual(parsed["metrics"]["weekly_change_bn"], 96.74)
        self.assertEqual(parsed["horizon_error"], "RuntimeError: official XLS unavailable in offline regression")
        self.assertEqual(scope["CHART_OBSERVATIONS"]["mmf"][-1], {
            "date": "2026-12-02", "value_bn": 8075.61,
        })

        numeric_wording = "December 3, 2026 | Print; for the 8-day period ended Wednesday, December 2"
        self.assertEqual(scope["_ici_period_from_prose"](numeric_wording), date(2026, 12, 2))

    def test_horizon_directions_are_visible_before_weekly_context(self):
        scope = us_functions("_horizon_change", "_brief_horizon", "_horizon_headlines")
        scope.update({"html": html, "fmt_usd_bn_kr": lambda value, fx: f"{value:+.3f}bn"})
        ici = {"period": "October 21, 2026", "metrics": {
            "domestic_collective_trust_note_week": "2026-10-14",
            "domestic_flow_horizons": {
                "m1": {"value_bn": -491.959, "start_week_ended": "2026-09-23",
                       "end_week_ended": "2026-10-21"},
                "m3": {"value_bn": None, "reason": "weekly_history_does_not_cover_target_window"},
            },
        }}
        mmf = {"period": "October 28, 2026", "metrics": {"asset_balance_horizons": {
            "m1": {"change_bn": -35.437}, "m3": {"change_bn": 40.535},
        }}}
        finra = {"period": "September 2026", "metrics": {"margin_debt_horizons": {
            "m1": {"change_bn": 26.222}, "m3": {"change_bn": -22.018},
        }}}
        lines = scope["_horizon_headlines"](ici, mmf, finra, 1341.0)
        self.assertIn("1M 순유출 -491.959bn", lines[1])
        self.assertIn("3M 확인불가", lines[1])
        self.assertIn("1M 감소 -35.437bn", lines[2])
        self.assertIn("3M 증가 +40.535bn", lines[2])
        self.assertIn("3M 감소 -22.018bn", lines[3])
        self.assertTrue(any("집합투자신탁 활동" in line for line in lines[:5]))

    def test_run1632_margin_explanation_preserves_saved_horizons(self):
        fixture = json.loads(Path("tests/fixtures/us_preopen_run1632_horizons.json").read_text(encoding="utf-8"))
        self.assertEqual(fixture["source_run"], 44624484208)
        scope = us_functions("krw_trillion", "fmt_krw_trillion", "fmt_usd_bn_kr",
                             "_horizon_change", "_brief_horizon", "_horizon_headlines")
        scope["html"] = html
        values = fixture["values"]
        lines = scope["_horizon_headlines"](values["ICI|combined"], values["ICI|mmf"],
                                           values["FINRA|margin"], {"usdkrw": 1331.1})
        self.assertEqual(lines[:5], fixture["observed_horizon_first_five_lines"])
        self.assertNotIn("양방향", fixture["observed_old_margin_line"])
        margin = next(line for line in lines if "마진부채 증가" in line)
        for expected in ("레버리지 확대", "상승 신호가 아니", "상승·하락 양방향", "하락 시 손실"):
            self.assertIn(expected, margin)
        self.assertTrue(any("채권가격 상승·수익률 하락" in line for line in lines))
        self.assertTrue(any("순유입·순유출 또는 주식으로의 직접 이동을 뜻하지" in line for line in lines))

    def test_derived_horizon_addition_is_not_an_ici_source_correction(self):
        scope = us_functions("period_date", "_same_period_core_change", "_horizon_only_update")
        old = {"kind": "mmf", "period": "October 28, 2026", "metrics": {
            "assets_trillion": 7.90128, "weekly_change_bn": -43.29, "assets_bn": 7901.28,
            "asset_balance_horizons": {"m1": {"change_bn": None}},
        }}
        new = json.loads(json.dumps(old))
        new["metrics"]["asset_balance_horizons"]["m1"]["change_bn"] = -35.437
        self.assertFalse(scope["_same_period_core_change"](old, new))
        self.assertTrue(scope["_horizon_only_update"](old, new))
        new["metrics"]["assets_bn"] = 7901.30
        self.assertTrue(scope["_same_period_core_change"](old, new))
        self.assertFalse(scope["_horizon_only_update"](old, new))

    def test_etf_one_month_estimate_requires_daily_history(self):
        cumulative_monthly_flows = etf_monthly_function()
        source = "https://www.ishares.com/us/products/example"
        history = []
        for observed, flow in (
            ("2026-10-02", None), ("2026-10-09", 10_000_000),
            ("2026-10-16", 20_000_000), ("2026-10-23", -5_000_000),
            ("2026-10-30", 5_000_000), ("2026-11-02", 0),
        ):
            history.append({
                "ticker": "SHY", "source": source,
                "date": observed, "nav_date": observed, "shares_date": observed,
                "nav": 80.0, "shares": 300_000_000, "flow_usd": flow,
            })
        windows = cumulative_monthly_flows(history, "2026-11-02")
        self.assertEqual(windows[1]["value_usd"], 30_000_000)
        self.assertIsNone(windows[3]["value_usd"])
        broken = [dict(row) for row in history]
        broken[3]["flow_usd"] = None
        self.assertIsNone(cumulative_monthly_flows(broken, "2026-11-02")[1]["value_usd"])


if __name__ == "__main__":
    unittest.main()
