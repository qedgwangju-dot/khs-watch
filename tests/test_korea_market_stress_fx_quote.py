"""환율 15:30 종가 식별·오류정보 비노출 회귀 시험."""
import pathlib
import unittest
from unittest.mock import patch
import datetime as dt
import json
import requests

import korea_market_stress_watch_v14 as fx
import korea_market_stress_watch_v11 as ecos
import korea_market_stress_watch_v16 as market16


class SeoulFXQuoteTests(unittest.TestCase):
    def test_seoul_close_headline(self):
        text = "[외환] 원/달러 환율 6.3원 오른 1,344.6원(15:30 기준가)"
        self.assertEqual(fx._extract_krw_rate(text), 1344.6)

    def test_currency_table_usd_first_not_last_won_amount(self):
        text = (
            "외국환시세(10월15일·15:30 기준가) (15:30) 통 화 매매기준율 "
            "미국 달러* 일본 엔(100) 유럽통화단위 유로 "
            "1,344.60 851.34 1,507.16 1350원 호가 참고, "
            "다른 기사에서는 1,350원대라고 표현"
        )
        self.assertEqual(fx._extract_krw_rate(text), 1344.6)

    def test_fx_list_uses_explicit_usd_close_before_unavailable_table(self):
        article_list = (
            '<a href="fxview?id=20261015153544777">'
            '외국환시세(10월15일·15:30 기준가)</a>'
            '<a href="fxview?id=20261015153115942">'
            '[외환] 원/달러 환율 6.3원 오른 1,344.6원(15:30 기준가)</a>'
        )

        class Response:
            text = article_list
            def raise_for_status(self):
                return None

        def mock_get(url, **kwargs):
            if "fxlist?page=1" in url:
                return Response()
            raise AssertionError("Correct headline should avoid fetching generic FX table")

        with patch.object(fx.requests, "get", side_effect=mock_get):
            result = fx.fetch_seoul_prev_close(dt.datetime(2026, 10, 16, 19, 35, tzinfo=fx.watch.KST))
        self.assertEqual(result["date"], "2026-10-15")
        self.assertEqual(result["value"], 1344.6)
        self.assertTrue(result["source"].endswith("20261015153115942"))

    def test_ksure_continues_after_unreadable_first_page(self):
        # Regression: page 1 includes a qualifying 15:30 table but its detail
        # times out. A valid explicit USD/KRW 15:30 headline on page 2
        # must still be considered before failing closed.
        article_lists = {
            "fxlist?page=1": (
                '<a href="fxview?id=20261102153900001">'
                '외국환시세(11월2일·15:30 기준가)</a>'
            ),
            "fxlist?page=2": (
                '<a href="fxview?id=20261102153400002">'
                '[외환] 원/달러 환율 2.4원 오른 1,344.6원(15:30 기준가)</a>'
            ),
        }

        class Response:
            def __init__(self, text):
                self.text = text
            def raise_for_status(self):
                return None

        def mock_get(url, **kwargs):
            for path, content in article_lists.items():
                if path in url:
                    return Response(content)
            if "fxview?id=20261102153900001" in url:
                raise requests.Timeout("unavailable FX table")
            raise AssertionError("Unexpected KSURE request: " + url)

        with patch.object(fx.requests, "get", side_effect=mock_get):
            result = fx.fetch_seoul_prev_close(
                dt.datetime(2026, 11, 3, 20, 0, tzinfo=fx.watch.KST)
            )
        self.assertEqual(result["date"], "2026-11-02")
        self.assertEqual(result["value"], 1344.6)
        self.assertTrue(result["source"].endswith("20261102153400002"))

    def test_ambiguous_intraday_quotation_is_not_a_close(self):
        self.assertIsNone(fx._extract_krw_rate("환율 장중 1,350원대에서 1,344원대로 하락"))
        self.assertIsNone(fx._extract_krw_rate("외국환시세 15:30 뉴스 다른 환율 1,350원"))
        self.assertIsNone(fx._extract_krw_rate("15:30 서울시세 1,350원 다른 가격"))

    def test_ambiguous_data_fails_closed_instead_of_crossing_alert(self):
        self.assertIsNone(fx._extract_krw_rate("외국환시세(10월15일·15:30 기준가) 달러 1,350원"))
        self.assertEqual(fx._extract_krw_rate("외국환시세(15:30 기준가) 미국 달러* | 1,344.60"), 1344.6)

    def test_market_flow_shows_buy_sell_and_missing_3day_is_unavailable(self):
        flow = {"daily_krw": -1510000000000, "three_day_krw": 0,
                "daily_eok": -15100, "three_day_available": False, "finality": "확정",
                "ls_validation": {"status": "ls_fallback", "foreign_buy_eok": 54362,
                                  "foreign_sell_eok": 69463, "ls_daily_eok": -15100}}
        with patch.object(market16, "_candidate_for", return_value={"stable": True, "date": "2026-11-03"}), \
             patch.object(market16, "_ORIGINAL_MARKET_FLOW_LINES", return_value=[
                 "• 외국인 1일 -1조5,100억원", "  ↳ 판정",
                 "• 외국인 3거래일 누적 0억원", "  ↳ 누적 판정",
             ]):
            message = "\n".join(market16.market_flow_lines_strict("KOSPI", None, flow, 10000, 30000))
        self.assertIn("매수 <b>54,362억원</b>", message)
        self.assertIn("매도 <b>69,463억원</b>", message)
        self.assertIn("확정 일별 수급 부족 · 확인 불가", message)
        self.assertNotIn("3거래일 누적 0억원", message)

    def test_market_flow_rejects_inconsistent_buy_sell(self):
        flow = {"finality": "확정", "daily_eok": 1000,
                "ls_validation": {"foreign_buy_eok": 4000, "foreign_sell_eok": 300,
                                  "ls_daily_eok": 1000}}
        txt = market16._confirmed_foreign_trading_detail("KOSDAQ", flow, {"stable": True})
        self.assertIn("검산 불일치", txt)
        self.assertNotIn("매수 <b>", txt)

    def test_ecos_exception_logging_cannot_embed_request_url(self):
        source = pathlib.Path(ecos.__file__).read_text(encoding="utf-8")
        self.assertIn("인증정보 비노출", source)
        self.assertNotIn('fx["ecos_error"] = f"{type(exc).__name__}: {exc}"', source)


class LSForeignHistoryRegressionTests(unittest.TestCase):
    def test_confirmed_quote_does_not_revert_on_quick_restart(self):
        old = {
            "date": "2026-11-03",
            "checked_at": "2026-11-03T23:25:20+09:00",
            "value_eok": -15100.0,
            "observations": 2,
            "stable": True,
        }
        now = dt.datetime.fromisoformat("2026-11-03T23:30:49+09:00")
        self.assertEqual(market16._ls_fallback_confirmation_count(old, -15100.0, "2026-11-03", now), 2)
        self.assertEqual(market16._ls_fallback_confirmation_count(old, -15095.0, "2026-11-03", now), 1)
        self.assertEqual(market16._ls_fallback_confirmation_count(old, -15100.0, "2026-11-04", now), 1)

    def test_second_sample_requires_ten_minutes_unless_already_confirmed(self):
        old = {
            "date": "2026-11-03",
            "checked_at": "2026-11-03T22:01:27+09:00",
            "value_eok": -15100.0,
            "observations": 1,
            "stable": False,
        }
        early = dt.datetime.fromisoformat("2026-11-03T22:06:27+09:00")
        later = dt.datetime.fromisoformat("2026-11-03T22:12:27+09:00")
        self.assertEqual(market16._ls_fallback_confirmation_count(old, -15100.0, "2026-11-03", early), 1)
        self.assertEqual(market16._ls_fallback_confirmation_count(old, -15100.0, "2026-11-03", later), 2)


    def test_undated_preopen_ls_never_relabels_zero_as_yesterday(self):
        now = dt.datetime.fromisoformat("2026-11-24T08:52:05+09:00")
        with patch.object(market16, "_canonical_trade_date", return_value="2026-11-23"):
            def no_undated_query(_):
                self.fail("undated t1601 must not be queried for yesterday")
            row = market16._canonicalize_flow(no_undated_query, "KOSPI", now)
        self.assertTrue(row["unavailable"])
        self.assertFalse(row["three_day_available"])

    def test_capex_percentage_must_be_capex_not_eps_or_stock(self):
        self.assertFalse(market16._direct_capex_percentage("Meta EPS Missed 14%, FCF Hit $784M, Capex Raised Again"))
        self.assertFalse(market16._direct_capex_percentage("Alphabet share price falls 12%, capex forecast changed"))
        self.assertTrue(market16._direct_capex_percentage("Meta capex guidance raised by 15%"))
        self.assertTrue(market16._direct_capex_percentage("Microsoft raises capex by 20%"))
        self.assertFalse(market16._direct_capex_percentage("Amazon capex raised by 9%"))

    def test_date_specific_history_requires_market_and_calibration(self):
        dates = {"2026-11-03", "2026-11-06", "2026-11-23"}
        old = {"2026-11-03": -15100, "2026-11-06": -26892}
        r = {"t1665OutBlock": {"mname": "KOSPI", "ex_upcode": "K001"},
             "t1665OutBlock1": [{"date": "20261103", "sa_17": -1510000, "sv_17": 7},
                                {"date": "20261106", "sa_17": -2689200, "sv_17": 7},
                                {"date": "20261123", "sa_17": -256500, "sv_17": 7}]}
        data, proof = market16._validate_historical_ls("KOSPI", r, dates, old)
        self.assertEqual(data["2026-11-23"], -2565)
        self.assertEqual(proof["scale_to_eok"], 0.01)
        with self.assertRaises(ValueError):
            market16._validate_historical_ls("KOSDAQ", r, dates, old)
        with self.assertRaises(ValueError):
            market16._validate_historical_ls("KOSPI", r, dates, {"2026-11-03": -15100})
        r["t1665OutBlock"]["ex_upcode"] = "U001"
        with self.assertRaises(ValueError):
            market16._validate_historical_ls("KOSPI", r, dates, old)

    def test_live_ls_market_identity_variants_keep_anchor_gate(self):
        import copy
        dates = {"2026-11-03", "2026-11-06", "2026-11-27"}
        for market, name, code, mcode in (
            ("KOSPI", "종       합", "001", "001KGG01"),
            ("KOSDAQ", "코스닥 종합", "301", "301QGG01"),
        ):
            with self.subTest(market=market):
                response = {
                    "t1665OutBlock": {"mname": name, "ex_upcode": code, "mcode": mcode},
                    "t1665OutBlock1": [
                        {"date": "20261103", "sa_17": -1510000, "sv_17": 7},
                        {"date": "20261106", "sa_17": -2689200, "sv_17": 7},
                        {"date": "20261127", "sa_17": 1162500, "sv_17": 7},
                    ],
                }
                anchors = {"2026-11-03": -15100, "2026-11-06": -26892}
                data, proof = market16._validate_historical_ls(market, response, dates, anchors)
                self.assertEqual(data["2026-11-27"], 11625)
                self.assertEqual(proof["scale_to_eok"], 0.01)
                for bad in ({"mcode": ""}, {"mcode": "UNKNOWN"}, {"ex_upcode": "U"+code},
                            {"ex_upcode": "N"+code}, {"mname": "통합 종합"}):
                    invalid = copy.deepcopy(response)
                    invalid["t1665OutBlock"].update(bad)
                    with self.assertRaises(ValueError):
                        market16._validate_historical_ls(market, invalid, dates, anchors)
                with self.assertRaises(ValueError):
                    market16._validate_historical_ls(market, response, dates, {"2026-11-03": -15100})
                with self.assertRaises(ValueError):
                    market16._validate_historical_ls(market, response, dates, {"2026-11-03": -15000, "2026-11-06": -26892})

    def test_weekend_fx_reference_uses_quote_observation_date(self):
        live = {"date": "2026-12-11", "value": 1327.5, "prev_date": "2026-12-10", "prev_value": 1332.5}
        ref = {"date": "2026-12-10", "value": 1321.2, "source": "test", "title": "test", "basis": "서울 15:30"}
        with patch.object(fx, "_original_fetch_usdkrw", return_value=dict(live)), \
             patch.object(fx, "fetch_seoul_prev_close", return_value=ref) as fetch, \
             patch.object(fx, "_sync_fx_crossing_state"):
            result = fx.fetch_usdkrw_seoul_basis()
        self.assertEqual(fetch.call_args.args[0].date().isoformat(), "2026-12-11")
        self.assertEqual(result["prev_date"], "2026-12-10")
        self.assertEqual(result["change_krw"], 6.3)
        self.assertTrue(result["comparison_valid"])

    def test_same_date_fx_reference_is_rejected(self):
        live = {"date": "2026-12-11", "value": 1327.5, "prev_date": "2026-12-10", "prev_value": 1332.5}
        ref = {"date": "2026-12-11", "value": 1327.7, "source": "test", "title": "test", "basis": "서울 15:30"}
        with patch.object(fx, "_original_fetch_usdkrw", return_value=dict(live)), \
             patch.object(fx, "fetch_seoul_prev_close", return_value=ref), \
             patch.object(fx, "_sync_fx_crossing_state"):
            result = fx.fetch_usdkrw_seoul_basis()
        self.assertFalse(result["comparison_valid"])
        self.assertEqual(result["change_krw"], 0.0)
        self.assertEqual(result["prev_value"], result["value"])

    def test_prior_close_date_beats_older_convenient_headline(self):
        article_list = (
            '<a href="fxview?id=20261210153900001">외국환시세(12월10일·15:30 기준가)</a>'
            '<a href="fxview?id=20261209153400002">[외환] 원/달러 환율 2.4원 오른 1,344.6원(15:30 기준가)</a>'
        )

        class Response:
            def __init__(self, text):
                self.text = text
            def raise_for_status(self):
                return None

        def mock_get(url, **kwargs):
            if "fxlist?page=1" in url:
                return Response(article_list)
            if "fxview?id=20261210153900001" in url:
                return Response("외국환시세(15:30 기준가) 미국 달러* | 1,321.20")
            raise AssertionError("An older explicit headline must not win")

        with patch.object(fx.requests, "get", side_effect=mock_get):
            result = fx.fetch_seoul_prev_close(dt.datetime(2026, 12, 11, 12, tzinfo=fx.watch.KST))
        self.assertEqual(result["date"], "2026-12-10")
        self.assertEqual(result["value"], 1321.2)

    def test_recovery_requires_two_observations_and_keeps_original_history(self):
        now = dt.datetime.fromisoformat("2026-12-12T22:15:00+09:00")
        dates = {"2026-11-03", "2026-11-06", "2026-12-09", "2026-12-10", "2026-12-11"}
        prior = [{"date": "2026-11-03", "daily_eok": -15100},
                 {"date": "2026-11-06", "daily_eok": -26892}]
        pending = {"final_flow_history": {m: list(prior) for m in ("KOSPI", "KOSDAQ")}}

        def response(token, route, tr, request):
            inp = request["t1665InBlock"]
            self.assertEqual(inp["exchgubun"], "K")
            code = inp["upcode"]
            return {
                "t1665OutBlock": {"mname": "종 합" if code == "001" else "코스닥 종합",
                                 "mcode": "001KGG01" if code == "001" else "301QGG01",
                                 "ex_upcode": code},
                "t1665OutBlock1": [{"date": d.replace("-", ""), "sa_17": v*100}
                                   for d, v in zip(sorted(dates), (-15100, -26892, -10000, -11000, -12000))],
            }

        with patch.object(market16, "_recent_trade_dates", return_value=dates), \
             patch.object(market16.core, "_get_token", return_value="fixture"), \
             patch.object(market16.core.ls, "ls_rest", side_effect=response), \
             patch.object(market16.time, "sleep"):
            market16._recover_historical_ls(pending, {}, now)
            self.assertEqual(pending["final_flow_history"]["KOSPI"], prior)
            old = json.loads(json.dumps(pending))
            market16._recover_historical_ls(pending, old, now + dt.timedelta(minutes=5))
            self.assertEqual(pending["final_flow_history"]["KOSPI"], prior)
            old = json.loads(json.dumps(pending))
            market16._recover_historical_ls(pending, old, now + dt.timedelta(minutes=11))
            for m in ("KOSPI", "KOSDAQ"):
                history = {r["date"]: r["daily_eok"] for r in pending["final_flow_history"][m]}
                self.assertEqual(history["2026-11-03"], -15100)
                self.assertEqual(market16._three_day_from_confirmed_dates(m, "2026-12-11", history), -33000)

    def test_history_source_failure_cooldown_does_not_repeat_or_erase_history(self):
        now = dt.datetime.fromisoformat("2026-11-24T09:05:00+09:00")
        history = [{"date": "2026-11-19", "daily_eok": -4086},
                   {"date": "2026-11-20", "daily_eok": -10956}]
        pending = {"final_flow_history": {"KOSPI": list(history), "KOSDAQ": list(history)}}
        old = {"ls_date_backfill_health": {m: {"last_attempt_at": "2026-11-24T09:00:00+09:00",
                         "retry_after_failure": True, "reason": "KRX 식별 실패",
                         "status": "과거 수급 조회·검증 실패"} for m in ("KOSPI", "KOSDAQ")}}
        with patch.object(market16, "_recent_trade_dates", return_value={"2026-11-19", "2026-11-20", "2026-11-23"}), \
             patch.object(market16.core.ls, "ls_rest") as api:
            h = market16._recover_historical_ls(pending, old, now)
        api.assert_not_called()
        self.assertIn("재조회 간격 대기", h["KOSPI"]["status"])
        self.assertEqual(pending["final_flow_history"]["KOSPI"], history)

    def test_missing_three_day_status_is_not_reported_as_zero(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            status = pathlib.Path(folder) / "status.md"
            pending = pathlib.Path(folder) / "pending.json"
            status.write_text("- KOSPI 외국인: 1일 -1조5,100억원, 3거래일 0억원, 기준일 2026-11-03\n", encoding="utf-8")
            pending.write_text(json.dumps({"snapshot": {"foreign_flow": {"three_day_available": False}}}), encoding="utf-8")
            with patch.object(market16.watch, "STATUS_PATH", status), patch.object(market16.watch, "PENDING_PATH", pending):
                market16._postprocess_missing_three_day_status()
            self.assertIn("3거래일 확인 불가", status.read_text(encoding="utf-8"))
            self.assertNotIn("3거래일 0억원", status.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
