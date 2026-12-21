import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import treasury_credit_flow_image as chart
from treasury_trend_plot import Page, WIDTH, monthly_date_ticks


def aligned_fixture(*, real=-0.05, lqd=-5.0, hyg=-8.0, sofr=-0.03, tgcr=-0.02):
    return {
        "start": "2026-12-01",
        "real_yield": {
            "date": "2026-12-18",
            "real": 2.85,
            "history": [
                {"date": "2026-12-17", "real": 2.85 - real},
                {"date": "2026-12-18", "real": 2.85},
            ],
        },
        "oas": {
            "LQD": [("2026-12-17", 100.0 - lqd), ("2026-12-18", 100.0)],
            "HYG": [("2026-12-17", 320.0 - hyg), ("2026-12-18", 320.0)],
        },
        "repo": {
            "date": "2026-12-18",
            "SOFR": 4.15,
            "TGCR": 4.14,
            "history": [
                {"date": "2026-12-17", "SOFR": 4.15 - sofr, "TGCR": 4.14 - tgcr},
                {"date": "2026-12-18", "SOFR": 4.15, "TGCR": 4.14},
            ],
        },
    }


class EquityAlignmentTest(unittest.TestCase):
    def test_monthly_axis_dates_include_intermediate_calendar_marks(self):
        ticks = monthly_date_ticks(dt.date(2026, 9, 18), dt.date(2026, 12, 18))
        self.assertEqual(ticks, [
            dt.date(2026, 9, 18), dt.date(2026, 10, 18),
            dt.date(2026, 11, 18), dt.date(2026, 12, 18),
        ])

    def test_supportive_combo_requires_all_three_axes(self):
        summary = chart._equity_alignment(aligned_fixture())
        self.assertEqual(summary["status"], "우호 조합 정렬 · 3/3축")
        self.assertEqual(summary["supportive_axes"], 3)
        self.assertEqual(summary["available_axes"], 3)

    def test_burden_combo_requires_all_three_axes(self):
        summary = chart._equity_alignment(
            aligned_fixture(real=0.05, lqd=5.0, hyg=8.0, sofr=0.03, tgcr=0.02)
        )
        self.assertEqual(summary["status"], "부담 조합 정렬 · 3/3축")
        self.assertEqual(summary["burden_axes"], 3)

    def test_flat_funding_rates_count_as_non_tightening(self):
        summary = chart._equity_alignment(
            aligned_fixture(real=-0.05, lqd=0.0, hyg=0.0, sofr=0.0, tgcr=0.0)
        )
        self.assertEqual(summary["axes"]["신용스프레드"], "supportive")
        self.assertEqual(summary["axes"]["단기조달"], "supportive")
        self.assertEqual(summary["status"], "우호 조합 정렬 · 3/3축")

    def test_trend_series_are_relative_bp_and_keep_missing_gaps(self):
        fixture = aligned_fixture()
        fixture["real_yield"]["history"].insert(1, {"date": "2026-12-10", "real": None})
        series = chart._equity_alignment_trend_series(fixture)
        self.assertEqual([date for date, _ in series[0][2]],
                         ["2026-12-10", "2026-12-17", "2026-12-18"])
        self.assertIsNone(series[0][2][0][1])
        self.assertAlmostEqual(series[0][2][1][1], 0.0)
        self.assertAlmostEqual(series[0][2][2][1], -5.0)
        self.assertEqual(series[0][1], "실질금리")
        self.assertEqual(series[1][2][-1][1], -5.0)

    def test_mixed_and_missing_data_are_not_forced_into_a_direction(self):
        mixed = chart._equity_alignment(
            aligned_fixture(real=-0.05, lqd=5.0, hyg=-8.0, sofr=0.03, tgcr=0.02)
        )
        self.assertIn("혼조·확인 대기", mixed["status"])
        self.assertEqual(mixed["axes"]["신용스프레드"], "mixed")

        missing = chart._equity_alignment({"start": "2026-12-01", "oas": {"LQD": [], "HYG": []}})
        self.assertIn("혼조·확인 대기", missing["status"])
        self.assertEqual(missing["available_axes"], 0)
        self.assertTrue(all("확인 대기" in item for item in missing["readings"]))

    def test_stale_credit_observations_do_not_become_current_direction(self):
        stale = aligned_fixture()
        stale["oas"]["LQD"] = [("2026-11-02", 105.0), ("2026-12-18", 100.0)]
        summary = chart._equity_alignment(stale)
        self.assertEqual(summary["axes"]["신용스프레드"], "unknown")
        self.assertIn("LQD OAS 확인 대기", summary["readings"])

    def test_grouped_alignment_section_renders_a_readable_png(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "alignment.png"
            page = Page()
            summary = chart._equity_alignment_section(page, aligned_fixture())
            rendered = page.finish(path)
            self.assertEqual(rendered["width"], WIDTH)
            self.assertGreater(rendered["height"], 300)
            self.assertTrue(path.is_file())
            with Image.open(path) as image:
                self.assertEqual(image.format, "PNG")
                self.assertEqual(image.size, (WIDTH, rendered["height"]))
            self.assertIn("우호 조합", summary["status"])

    def test_every_report_chart_uses_monthly_calendar_ticks(self):
        first = dt.date(2026, 9, 18)
        last = dt.date(2026, 12, 18)
        days = [
            (first + dt.timedelta(days=offset)).isoformat()
            for offset in range((last - first).days + 1)
            if (first + dt.timedelta(days=offset)).weekday() < 5
        ]
        daily = len(days)
        chart_data = {
            "date": days[-1],
            "checked_at_kst": "2026-12-18T08:00:00+09:00",
            "fx": {"rate": "1345.05", "source": "ECB", "date": "2026-12-18"},
            "overview": "날짜 눈금 확인용 미리보기",
            "curve": {"date": days[-1], "2Y": 4.81, "10Y": 4.98, "30Y": 5.37},
            "previous_curve": {"2Y": 4.81, "10Y": 4.99, "30Y": 5.38},
            "rates": {
                key: [(day, value + index * 0.01) for index, day in enumerate(days)]
                for key, value in (("2Y", 4.5), ("10Y", 4.7), ("30Y", 5.1))
            },
            "etf": {
                ticker: [
                    {"date": day, "daily_usd": 10_000_000 + index,
                     "five_usd": 20_000_000 + index * 1_000_000}
                    for index, day in enumerate(days)
                ]
                for ticker in chart.FUND_LABELS
            },
            "oas": {
                "LQD": [(day, 100 + index) for index, day in enumerate(days)],
                "HYG": [(day, 320 + index) for index, day in enumerate(days)],
            },
            "real_yield": {
                "date": days[-1], "real": 2.80 + (daily - 1) * 0.001,
                "bei": 2.10 + (daily - 1) * 0.001,
                "history": [
                    {"date": day, "real": 2.80 + index * 0.001,
                     "bei": 2.10 + index * 0.001}
                    for index, day in enumerate(days)
                ],
            },
            "repo": {
                "date": days[-1], "SOFR": 4.10 + (daily - 1) * 0.001,
                "TGCR": 4.08 + (daily - 1) * 0.001,
                "history": [
                    {"date": day, "SOFR": 4.10 + index * 0.001,
                     "TGCR": 4.08 + index * 0.001}
                    for index, day in enumerate(days)
                ],
            },
            "start": days[0],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "treasury-credit-preview.png"
            with patch.object(chart, "trend_plot", wraps=chart.trend_plot) as plot:
                rendered = chart.render_image(chart_data, path)
            self.assertEqual(plot.call_count, 13)
            self.assertTrue(all(call.kwargs.get("monthly_ticks") is True
                                for call in plot.call_args_list))
            self.assertEqual(rendered["chart_format"], "treasury-credit-trends-v4-monthly-axis")
            self.assertLessEqual(rendered["height"], 5600)
            with Image.open(path) as image:
                self.assertEqual(image.format, "PNG")
                self.assertEqual(image.size, (WIDTH, rendered["height"]))


if __name__ == "__main__":
    unittest.main()

