from __future__ import annotations

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import yen_carry_composite_runner as runner  # noqa: E402
from krw_fx import JpyKrwQuote  # noqa: E402


class YenCarryCompositeSourceTests(unittest.TestCase):
    def test_cftc_tff_jpy_leveraged_fields_and_previous_are_exact(self):
        text = """
        Traders in Financial Futures - Futures Only Positions as of August 4, 2026
        JAPANESE YEN - CHICAGO MERCANTILE EXCHANGE (CONTRACTS OF JPY 12,500,000)
        CFTC Code #097741 Open Interest is 419,393
        Positions
        112,779 81,356 16,752 72,815 115,237 19,194 75,758 136,583 7,533 78,282 1,363 1,770 34,510 39,605
        Changes from: July 28, 2026 Total Change is: -12,973
        -42,460 65,454 6,715 2,172 -38,463 -1,918 -994 -42,159 59 36,262 -334 0 -12,809 -2,327
        Percent of Open Interest Represented by Each Category of Trader
        """
        result = runner.parse_cftc_tff_html(text)
        self.assertEqual(result.report_date, "2026-08-04")
        self.assertEqual(result.previous_report_date, "2026-07-28")
        self.assertEqual(result.open_interest, 419393)
        self.assertEqual(result.leveraged_long, 75758)
        self.assertEqual(result.leveraged_short, 136583)
        self.assertEqual(result.net_short, 60825)
        self.assertEqual(result.previous_net_short, 101990)
        self.assertTrue(result.short_covering)

    def test_mof_mojibake_week_label_is_normalized_without_touching_values(self):
        rows = [
            "2026�D7�D19�`7�D25,1,1,0,1,1,0,-2000,0,0,0,-2000",
            "2026�D7�D26�`8�D1,1,1,0,1,1,0,-1195,0,0,0,-1195",
            "2026�D8�D2�`8�D8,1,1,0,1,1,0,24000,0,0,0,24000",
            "2026�D8�D9�`8�D15,1,1,0,1,1,0,26905,0,0,0,26905",
        ]
        result = runner.parse_mof_week_csv("\n".join(rows))
        self.assertEqual(result.latest_week, "2026-08-09~08-15")
        self.assertEqual(result.previous_week, "2026-08-02~08-08")
        self.assertAlmostEqual(result.latest_two_week_trillion_yen, 5.0905)
        self.assertAlmostEqual(result.previous_two_week_trillion_yen, -0.3195)

    def test_cftc_source_is_official_current_tff_page(self):
        self.assertEqual(runner.base.CFTC_TFF_API, "https://www.cftc.gov/dea/futures/financial_lf.htm")

    def test_mof_yen_money_is_always_paired_with_krw(self):
        mof = runner.base.MofOutwardFlow(
            latest_week="2026-08-09~08-15",
            previous_week="2026-08-02~08-08",
            latest_two_week_trillion_yen=5.0905,
            previous_two_week_trillion_yen=-0.3195,
            outward_buying=True,
            outward_accelerating=True,
        )
        quote = JpyKrwQuote("2026-08-21", 1385.01, 158.91, 1385.01 / 158.91)
        body = "\n".join([
            "포지션·자금",
            "- 일본 거주자 해외주식+장기채: 최근 2주 +5.09조엔 / 직전 2주 -0.32조엔 (순매수 +)",
            "",
            "출처",
            "- Japan MOF 해외증권투자: https://www.mof.go.jp/example.csv",
        ])
        enriched = runner.enrich_krw_lines(body, mof, quote)
        self.assertIn("+5.09조엔 (약", enriched)
        self.assertIn("-0.32조엔 (약 -", enriched)
        self.assertIn("원화 환산 기준", enriched)
        self.assertIn("FRED USD/KRW", enriched)
        self.assertIn("FRED USD/JPY", enriched)


    def test_semiweekly_cftc_20261214_observation_and_no_invented_date(self):
        raw = """
        Traders in Financial Futures - Futures Only Positions as of December 14, 2026
        JAPANESE YEN - CHICAGO MERCANTILE EXCHANGE (CONTRACTS OF JPY 12,500,000)
        CFTC Code #097741 Open Interest is 471,364
        Positions
        123,886 108,697 77,212 69,858 106,484 18,619 85,390 106,274 9,806 52,636 1,108 366 33,591 42,798
        Changes from: December 8, 2026 Total Change is: 11,845
        11,013 -22,780 25,541 673 8,442 466 -8,033 12,207 -13,887 -2,982 -74 4,343 -1,289 1,587
        Percent of Open Interest Represented by Each Category of Trader
        """
        result = runner.parse_cftc_tff_html(raw)
        self.assertEqual(result.report_date, "2026-12-14")
        self.assertEqual(result.previous_report_date, "2026-12-08")
        self.assertEqual(result.net_short, 20884)
        self.assertEqual(result.previous_net_short, 644)
        self.assertAlmostEqual(result.net_short_pct_oi, 4.430546244515916)
        with self.assertRaisesRegex(RuntimeError,"current observation date missing"):
            runner.parse_cftc_tff_html(raw.replace("Traders in Financial Futures - Futures Only Positions as of December 14, 2026",""))
        with self.assertRaisesRegex(RuntimeError,"not after previous"):
            runner.parse_cftc_tff_html(raw.replace("December 14, 2026","December 8, 2026"))
        self.assertEqual(runner.parse_cftc_tff_html(raw.replace("December 14, 2026","December 16, 2026")).report_date,"2026-12-16")

    def test_corrected_delivered_snapshot_is_not_a_second_release(self):
        values={"cftc_net_short":20884,"cftc_net_short_pct_oi":20884/471364*100}
        old={"source_dates":{"cftc":"2026-12-15"},"values":values}
        current={"source_dates":{"cftc":"2026-12-14"},"values":values}
        self.assertEqual(runner.base.cftc_observation_date(old),"2026-12-14")
        self.assertFalse(runner.base.source_changed(old,current,"cftc"))
        self.assertTrue(runner.base.source_changed(old,{"source_dates":{"cftc":"2026-12-16"},"values":values},"cftc"))
        self.assertFalse(runner.base.source_changed(old,{"source_dates":{"cftc":"2026-12-08"}},"cftc"))
        self.assertEqual(old["source_dates"]["cftc"],"2026-12-15")


if __name__ == "__main__":
    unittest.main()
