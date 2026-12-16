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


    def test_recovered_daily_and_three_day_events_use_existing_keys_and_gates(self):
        now = dt.datetime.fromisoformat("2026-12-12T22:40:00+09:00")
        dates = {"2026-12-09", "2026-12-10", "2026-12-11"}
        history = {"KOSPI": [{"date": d, "daily_eok": v} for d, v in
                             zip(sorted(dates), (-9126, -5501, -26599))],
                   "KOSDAQ": [{"date": d, "daily_eok": v} for d, v in
                              zip(sorted(dates), (-962, 418, -2319))]}
        old = {"seen_event_keys": ["foreign1d_neg:2026-12-11:postclose"]}
        pending = {"final_flow_history": history}
        health = {m: {"recovered_dates": sorted(dates)} for m in history}
        with patch.object(market16, "_recent_trade_dates", return_value=dates):
            q = market16._recovery_queue(pending, old, health, now)
        self.assertNotIn("foreign1d_neg:2026-12-11:final", q)
        self.assertEqual(q["foreign3d_neg:2026-12-11:final"]["value_eok"], -41226)
        self.assertEqual(q["kosdaq_foreign1d_neg:2026-12-11:final"]["value_eok"], -2319)
        self.assertTrue(all(v["prior_delivery_checked"] for v in q.values()))
        self.assertNotIn("kosdaq_foreign3d_neg:2026-12-11:final", q)
        self.assertIn("과거 관측일", market16._recovery_body(list(q.values())))

    def test_recovery_gap_is_not_zero_and_legacy_unreviewed_is_held(self):
        now = dt.datetime.fromisoformat("2026-12-12T22:40:00+09:00")
        dates = {"2026-11-25", "2026-11-26", "2026-11-27"}
        pending = {"final_flow_history": {"KOSPI": [{"date": "2026-11-25", "daily_eok": -20000},
                                                    {"date": "2026-11-27", "daily_eok": -20000}]}}
        with patch.object(market16, "_recent_trade_dates", return_value=dates):
            q = market16._recovery_queue(pending, {}, {"KOSPI": {"recovered_dates": ["2026-11-27"]}}, now)
        self.assertEqual(q["foreign1d_neg:2026-11-27:final"]["status"], "prior_delivery_unverified")
        self.assertNotIn("foreign3d_neg:2026-11-27:final", q)

    def test_recovery_queue_survives_restart_without_new_data(self):
        old = {"flow_recovery_queue": {"foreign1d_neg:2026-12-11:final": {"status": "ready", "value_eok": -26599}}}
        p = {}
        market16._recovery_queue(p, old, {}, dt.datetime.now(fx.watch.KST))
        self.assertEqual(p["flow_recovery_queue"], old["flow_recovery_queue"])

    def test_delivery_inflight_is_saved_before_post_and_confirmed_only_with_receipt(self):
        from copy import deepcopy
        d = market16.delivery
        book = d.empty_book()
        saved = []
        key = "foreign3d_neg:2026-12-11:final"
        def save(b):
            saved.append(deepcopy(b))
        def send(dest, body):
            self.assertEqual(saved[-1]["events"][key]["status"], "in_flight")
            return {"status": "confirmed", "chat_match": True, "message_id_valid": True,
                    "text_match": True, "receipt_proof": "a"*64}
        result = d.batch(book, [key], "<b>복구</b>", "recovery", save,
                         verify=lambda: ("fixture", 1), send=send)
        self.assertEqual(result, "confirmed")
        self.assertEqual(d.confirmed_keys({}, book), [key])
        with patch.object(d, "route") as api:
            self.assertEqual(d.batch(book, [key], "<b>복구</b>", "recovery", save), "held_no_resend")
        api.assert_not_called()

    def test_ambiguous_delivery_is_not_success_and_never_retried(self):
        d = market16.delivery
        book = d.empty_book()
        key = "foreign1d_neg:2026-12-11:final"
        r = d.batch(book, [key], "복구", "recovery", lambda b: None,
                    verify=lambda: ("fixture", 1), send=lambda *_: {"status": "uncertain"})
        self.assertEqual(r, "uncertain")
        self.assertEqual(d.confirmed_keys({}, book), [])
        self.assertIn(key, d.effective_keys({}, book))
        self.assertEqual(d.batch(book, [key], "복구", "recovery", lambda b: None), "held_no_resend")

    def test_no_post_before_remote_journal_and_bad_chat_response(self):
        d = market16.delivery
        with patch.object(d, "transmit") as send:
            with self.assertRaises(RuntimeError):
                d.batch(d.empty_book(), ["k"], "복구", "recovery",
                        lambda b: (_ for _ in ()).throw(RuntimeError("push failed")),
                        verify=lambda: ("fixture", 1), send=send)
        send.assert_not_called()
        body = "<b>복구</b>"
        t = int(dt.datetime.now(dt.timezone.utc).timestamp())
        r = {"ok": True, "result": {"chat": {"id": 99}, "message_id": 2,
                                    "date": t, "text": "복구"}}
        self.assertEqual(d.response_result(200, r, "fixture", 1, body, t, t)["status"], "uncertain")
        r["result"]["chat"]["id"] = 1
        self.assertEqual(d.response_result(200, r, "fixture", 1, body, t, t)["status"], "confirmed")

    def test_receipt_persist_failure_never_promotes_seen_key(self):
        d = market16.delivery
        book = d.empty_book()
        key = "foreign1d_neg:2026-12-11:final"
        def save(candidate):
            if candidate["events"][key]["status"] == "confirmed":
                raise RuntimeError("receipt commit failed")
        receipt = {"status": "confirmed", "chat_match": True, "message_id_valid": True,
                   "text_match": True, "receipt_proof": "a"*64}
        with self.assertRaises(RuntimeError):
            d.batch(book, [key], "복구", "recovery", save,
                    verify=lambda: ("fixture", 1), send=lambda *_: receipt)
        self.assertEqual(book["events"][key]["status"], "in_flight")
        self.assertEqual(d.confirmed_keys({}, book), [])
        self.assertEqual(d.batch(book, [key], "복구", "recovery", save), "held_no_resend")

    def test_partial_send_never_retries_delivered_chunk(self):
        d = market16.delivery
        book = d.empty_book()
        key = "foreign1d_neg:2026-12-11:final"
        receipt = {"status": "confirmed", "chat_match": True, "message_id_valid": True,
                   "text_match": True, "receipt_proof": "a"*64}
        outcomes = iter([receipt, {"status": "rejected"}])
        with patch.object(d, "split_body", return_value=["첫 부분", "두번째 부분"]):
            status = d.batch(book, [key], "복구", "recovery", lambda b: None,
                             verify=lambda: ("fixture", 1), send=lambda *_: next(outcomes))
        self.assertEqual(status, "uncertain")
        self.assertEqual(len(book["events"][key]["receipts"]), 1)
        self.assertEqual(d.confirmed_keys({}, book), [])
        self.assertEqual(d.batch(book, [key], "복구", "recovery", lambda b: None), "held_no_resend")

    def test_schedule_gap_observed_without_new_schedule_or_fake_alert(self):
        p = {}
        market16._execution_health(p, {"updated_at_kst": "2026-12-12T20:11:34+09:00"},
                                    dt.datetime.fromisoformat("2026-12-12T22:15:22+09:00"))
        self.assertGreater(p["execution_health"]["gap_minutes"], 120)
        self.assertIn("예약 공백", p["execution_health"]["status"])


    def test_fx_close_recovery_exact_stage2_and_no_duplicate(self):
        from copy import deepcopy
        day = dt.date(2026,12,16)
        now = dt.datetime(2026,12,16,13,19,tzinfo=fx.watch.KST)
        def row(d,value):
            return {"date":d,"value":value,"basis":"서울외환시장 15:30 USD/KRW 종가",
                    "source":"https://ksureapi.einfomax.co.kr/v2/datafeed/ksure/fxview?id="+d.replace("-","")+"153000001"}
        rows=[row("2026-12-11",1327.0),row("2026-12-14",1322.3),row("2026-12-15",1344.4)]
        def fetch(cut):
            return deepcopy(max((r for r in rows if r["date"]<cut.isoformat()),key=lambda r:r["date"]))
        key="fx_daily_up_stage2:2026-12-15"
        old={"seen_event_keys":["fx_daily_up_stage1:2026-12-15"]}
        b=market16.delivery.empty_book()
        p={}
        q=market16._recover_fx_closes(p,old,b,now,fetch)
        self.assertEqual(list(q),[key])
        self.assertAlmostEqual(q[key]["change_krw"],22.1)
        self.assertIn("1.67%",market16._fx_recovery_body([q[key]]))
        self.assertEqual(q[key]["status"],"ready")
        self.assertTrue(market16._fx_stage_covered("fx_daily_up_stage1:2026-12-15",[key]))
        old["seen_event_keys"].append(key)
        self.assertEqual(market16._recover_fx_closes({},old,b,now,fetch),{})

    def test_fx_recovery_refuses_wrong_basis_and_keeps_held(self):
        now=dt.datetime(2026,12,16,13,19,tzinfo=fx.watch.KST)
        key="fx_daily_up_stage2:2026-12-15"
        old={"fx_close_recovery_queue":{key:{"event":key,"date":"2026-12-15","status":"delivery_hold"}}}
        def wrong(cut):
            return {"date":"2026-12-15","value":1321.5,"basis":"ECOS 매매기준율",
                    "source":"https://ecos.bok.or.kr/api/"}
        p={}
        q=market16._recover_fx_closes(p,old,market16.delivery.empty_book(),now,wrong)
        self.assertEqual(q,old["fx_close_recovery_queue"])
        self.assertEqual(p["fx_close_recovery_health"]["status"],"partial_or_unavailable")

    def test_fx_recovery_does_not_add_new_threshold(self):
        prior={"date":"2026-12-15","value":1344.4,"source":"a"}
        latest={"date":"2026-12-16","value":1355.4,"source":"b"}
        self.assertEqual(market16._fx_close_events(prior,latest),[])
        prior["value"]=1355.4
        latest["value"]=1349.0
        self.assertEqual([x["event"] for x in market16._fx_close_events(prior,latest)],["fx_1350_down:2026-12-16"])

    def test_fx_recovery_uses_same_receipt_and_no_blind_retry(self):
        import tempfile
        from pathlib import Path
        key="fx_daily_up_stage2:2026-12-15"
        row={"event":key,"date":"2026-12-15","previous_date":"2026-12-14",
             "previous":1322.3,"value":1344.4,"change_krw":22.1,"change_pct":1.6713,
             "label":"일간 급등","source":"https://example.com/c","previous_source":"https://example.com/p","status":"ready"}
        book=market16.delivery.empty_book()
        p={"fx_close_recovery_queue":{key:row}}
        class Publisher:
            def save(self,b): pass
        def batch(b,keys,body,kind,save):
            self.assertEqual(keys,[key]);self.assertEqual(kind,"fx_close_recovery")
            b["events"][key]={"status":"confirmed"}
            return "confirmed"
        with tempfile.TemporaryDirectory() as d, patch.object(market16.watch,"ALERT_PATH",Path(d)/"alert.html"),patch.object(market16.visual,"batch",side_effect=lambda b,keys,body,kind,save,*args:batch(b,keys,body,kind,save)) as send:
            self.assertEqual(market16._send_fx_recovery({},p,book,Publisher()),"confirmed")
            self.assertEqual(p["fx_close_recovery_queue"],{})
            self.assertEqual(send.call_count,1)
            row["status"]="ready";p["fx_close_recovery_queue"]={key:row}
            self.assertEqual(market16._send_fx_recovery({},p,book,Publisher()),"normal_skip_no_signal")
            self.assertEqual(send.call_count,1)


    def test_fx_recovery_archive_exact_previous_not_older(self):
        history={k:dict(v) for k,v in market16.FX_CLOSE_RECOVERY_BOOTSTRAP.items()}
        r=market16._fx_cached_exact_previous(history,dt.date(2026,12,15))
        self.assertEqual(r["date"],"2026-12-14")
        self.assertEqual(r["value"],1322.3)
        self.assertIsNone(market16._fx_cached_exact_previous(history,dt.date(2026,12,16)))
        self.assertEqual(market16._fx_cached_exact_previous(history,dt.date(2026,12,14))["date"],"2026-12-11")
        snap={"usdkrw":{"comparison_valid":True,"date":"2026-12-16","prev_date":"2026-12-15",
               "prev_value":1344.4,"seoul_close_source":"https://ksureapi.einfomax.co.kr/v2/datafeed/ksure/fxview?id=20261215153043441",
               "comparison_basis":"서울외환시장 15:30 USD/KRW 종가"}}
        self.assertEqual(market16._fx_snapshot_previous(snap,dt.date(2026,12,16))["value"],1344.4)
        snap["usdkrw"]["comparison_valid"]=False
        self.assertIsNone(market16._fx_snapshot_previous(snap,dt.date(2026,12,16)))

    def test_fx_recovery_archived_reference_survives_discovery_failure(self):
        now=dt.datetime(2026,12,16,13,25,tzinfo=fx.watch.KST)
        old={"seen_event_keys":["fx_daily_up_stage1:2026-12-15"],
             "fx_close_recovery_history":dict(market16.FX_CLOSE_RECOVERY_BOOTSTRAP)}
        p={"snapshot":{"usdkrw":{"comparison_valid":True,"date":"2026-12-16","prev_date":"2026-12-15",
             "prev_value":1344.4,"seoul_close_source":"https://ksureapi.einfomax.co.kr/v2/datafeed/ksure/fxview?id=20261215153043441",
             "comparison_basis":"서울외환시장 15:30 USD/KRW 종가"}}}
        def unavailable(cut):
            raise RuntimeError("fixture unavailable")
        q=market16._recover_fx_closes(p,old,market16.delivery.empty_book(),now,unavailable)
        self.assertEqual(list(q),["fx_daily_up_stage2:2026-12-15"])
        self.assertAlmostEqual(q["fx_daily_up_stage2:2026-12-15"]["change_krw"],22.1)
        self.assertTrue(p["fx_close_recovery_health"]["verified_archive_fallback"])


    def test_fx_impact_direction_key_and_distinct_sectors(self):
        self.assertEqual(market16._fx_impact_directions(["foreign1d_neg:2026-12-16","fx_daily_up_stage2:2026-12-15"]),["up"])
        self.assertEqual(market16._fx_impact_directions(["fx_1350_down:2026-12-16","fx_daily_up_stage1:2026-12-16"]),["down","up"])
        groups={r[0]:r[1:3] for r in market16.FX_IMPACT_GROUPS}
        self.assertEqual(groups["수출 식품·담배"],("benefit","burden"))
        self.assertEqual(groups["내수 식품·제분"],("burden","benefit"))
        self.assertEqual(groups["조선·기자재"],("conditional","conditional"))
        self.assertEqual(groups["정유·석유화학·비철"],("conditional","conditional"))
        self.assertGreaterEqual(len(groups),20)

    def test_fx_impact_signed_valuation_and_historical_no_live_quote(self):
        up=market16._fx_impact_render(["up"],{"change_krw":10,"comparison_valid":True})
        down=market16._fx_impact_render(["down"],{"change_krw":-10,"comparison_valid":True})
        self.assertIn("평가손익 -560억원",up)
        self.assertIn("현금지출 +160억원",up)
        self.assertIn("평가손익 +560억원",down)
        self.assertIn("현금지출 -160억원",down)
        self.assertIn("일관제철",down)
        self.assertIn("외화부채",up)
        self.assertIn("오늘 주가를 과거 반응으로 대체하지",market16._fx_impact_render(["down"],historical=True))
        for b in (up,down,market16._fx_impact_render(["up","down"])):
            self.assertTrue(market16.delivery.split_body(b))

    def test_fx_impact_only_same_regular_session_observed_quotes(self):
        now=dt.datetime(2026,12,16,13,20,tzinfo=fx.watch.KST)
        bounds=(now.replace(hour=9,minute=0),now.replace(hour=15,minute=30))
        row={"localTradedAt":"2026-12-16T13:19:00+09:00","closePrice":"100,000","fluctuationsRatio":"0","itemCode":"005930"}
        q=market16._fx_quote_checked(row,"005930","삼성전자",now,bounds)
        self.assertEqual(q["pct"],0.0)
        for raw in ("2026-12-15T13:19:00+09:00","2026-12-16","2026-12-16T12:00:00+09:00","2026-12-16T13:30:00+09:00"):
            self.assertIsNone(market16._fx_quote_checked(dict(row,localTradedAt=raw),"005930","삼성전자",now,bounds))
        self.assertIsNone(market16._fx_quote_checked(dict(row,itemCode="000660"),"005930","삼성전자",now,bounds))
        closed=now.replace(hour=17,minute=0)
        self.assertIsNone(market16._fx_quote_checked(dict(row,localTradedAt="2026-12-16T16:00:00+09:00",marketStatus="CLOSE"),"005930","삼성전자",closed,bounds))

    def test_fx_impact_supplement_never_creates_independent_alert(self):
        now=dt.datetime(2026,12,16,13,20,tzinfo=fx.watch.KST)
        with patch.object(market16,"_fx_impact_collect") as collect:
            self.assertEqual(market16._fx_context_for_alert(["foreign1d_neg:2026-12-16:final"],{},now),"")
            collect.assert_not_called()
        with patch.object(market16,"_fx_impact_collect",side_effect=RuntimeError("fixture unavailable")):
            s=market16._fx_context_for_alert(["fx_daily_down_stage1:2026-12-16"],{},now)
        self.assertIn("하락(원화 강세)",s)
        self.assertIn("표본 없음",s)


    def test_fx_context_observed_flow_is_not_older_or_causal(self):
        sample={"usdkrw":{"date":"2026-12-16","prev_date":"2026-12-15","comparison_valid":True,
            "value":1350.4,"prev_value":1344.4,"change_krw":6.0,"change_pct":.4463},
            "foreign_flow":{"date":"2026-12-16","finality":"잠정","daily_eok":-8730},
            "kosdaq_foreign_flow":{"date":"2026-12-15","finality":"확정","daily_eok":555},
            "ust10":{"date":"2026-12-14","prev_date":"2026-12-11","value":4.86,"prev_value":4.88,"change_bp":-2}}
        s=" ".join(market16._fx_observed_context(sample))
        self.assertIn("-8,730억원",s)
        self.assertIn("잠정",s)
        self.assertNotIn("555억원",s)
        self.assertIn("동시간대 아님",s)
        self.assertNotIn("-8,730", " ".join(market16._fx_observed_context(sample,historical=True)))


    def test_png_real_data_and_no_fabricated_missing(self):
        import tempfile
        from pathlib import Path
        from PIL import Image
        m=market16.visual
        p={"snapshot":{"checked_at_kst":"2026-12-16T13:37:00+09:00",
            "usdkrw":{"date":"2026-12-16","prev_date":"2026-12-15","comparison_valid":True,"prev_value":1344.4,"value":1349.2}},
           "fx_close_recovery_history":{}}
        data=m.specs(["fx_daily_up_stage1:2026-12-16"],p)
        self.assertEqual(data["charts"][0]["values"],[1344.4,1349.2])
        with tempfile.TemporaryDirectory() as tmp:
            pages=m.render("<b>실제 데이터 검증</b>",data,Path(tmp),"fixture")
            self.assertTrue(pages)
            with Image.open(pages[0]["path"]) as im:
                self.assertEqual(im.format,"PNG");self.assertEqual(im.width,1080)
            p["snapshot"]["usdkrw"]["comparison_valid"]=False
            no=m.specs(["fx_daily_up_stage1:2026-12-16"],p)
            self.assertFalse(no["charts"]);self.assertTrue(no["required_missing"])

    def test_png_receipt_must_include_photo_and_exact_chat(self):
        m=market16.visual
        ts=int(dt.datetime.now(dt.timezone.utc).timestamp())
        cap="<b>차트</b>"
        row={"ok":True,"result":{"chat":{"id":10},"message_id":12,"date":ts,"caption":"차트","photo":[{"file_id":"fixture","width":1080,"height":1200}]}}
        self.assertEqual(m.photo_response(200,row,"fixture",10,cap,"a"*64,ts,ts)["status"],"confirmed")
        self.assertEqual(m.photo_response(200,row,"fixture",11,cap,"a"*64,ts,ts)["status"],"uncertain")
        row["result"].pop("photo")
        self.assertEqual(m.photo_response(200,row,"fixture",10,cap,"a"*64,ts,ts)["status"],"uncertain")

    def test_png_partial_delivery_holds_and_never_promotes_success(self):
        import tempfile
        from pathlib import Path
        from copy import deepcopy
        m=market16.visual;d=market16.delivery
        key="fx_daily_up_stage2:2026-12-15";b=d.empty_book();saved=[]
        data={"charts":[m.chart("환율","원/달러",["12-14","12-15"],[1322.3,1344.4],"검증 예시","pair")],"keys":[key],"missing":[]}
        def photo(dest,page):
            self.assertEqual(saved[-1]["events"][key]["status"],"in_flight")
            return {"status":"confirmed","receipt_proof":"a"*64,"chat_match":True,"message_id_valid":True,"text_match":True,"photo_match":True,"png_sha256":page["sha256"]}
        with tempfile.TemporaryDirectory() as tmp:
            result=m.batch(b,[key],"<b>기존 경보</b>","normal",lambda x:saved.append(deepcopy(x)),data,Path(tmp),
                    verify=lambda:("fixture",10),photo=photo,send=lambda *_:{"status":"uncertain"})
            self.assertEqual(result,"uncertain");self.assertEqual(d.confirmed_keys({},b),[])
            self.assertEqual(len(b["events"][key]["receipts"]),1)
            self.assertEqual(m.batch(b,[key],"기존 경보","normal",lambda x:None,data,Path(tmp),verify=lambda:("fixture",10)),"held_no_resend")

    def test_png_quality_failure_never_posts_or_marks_success(self):
        import tempfile
        from pathlib import Path
        m=market16.visual;b=market16.delivery.empty_book()
        with tempfile.TemporaryDirectory() as tmp, patch.object(m,"render",side_effect=ValueError("fixture")),patch.object(m.delivery,"route") as route:
            self.assertEqual(m.batch(b,["fx_daily_up_stage2:2026-12-15"],"경보","normal",lambda x:None,{},Path(tmp)),"visual_failed")
            route.assert_not_called();self.assertEqual(b["events"],{})


    def test_png_numeric_missing_cannot_degrade_to_text_only(self):
        import tempfile
        from pathlib import Path
        m=market16.visual
        data=m.specs(["fx_daily_up_stage2:2026-12-15"],{"snapshot":{}})
        self.assertTrue(data["required_missing"])
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):m.render("확인 실패",data,Path(tmp),"blocked")
    def test_png_dated_recovery_no_current_quote_and_no_false_capex(self):
        m=market16.visual
        e={"event":"fx_daily_up_stage2:2026-12-15","date":"2026-12-15","previous_date":"2026-12-14","previous":1322.3,"value":1344.4}
        d=m.specs([e["event"]],{"snapshot":{"usdkrw":{"date":"2026-12-16","value":1355.4}}},entries=[e])
        self.assertEqual(d["charts"][0]["values"],[1322.3,1344.4])
        self.assertFalse(d["facts"])
        import hashlib
        title="Alphabet Worst Day: 12.6% Drop, $51.4B Capex"
        key="capex:"+hashlib.sha256(title.encode()).hexdigest()[:16]
        self.assertFalse(m.specs([key],{"snapshot":{"hyperscaler_capex_news":[{"title":title}]}})["charts"])
        title="Microsoft capex raised by 20%"
        key="capex:"+hashlib.sha256(title.encode()).hexdigest()[:16]
        self.assertEqual(m.specs([key],{"snapshot":{"hyperscaler_capex_news":[{"title":title}]}})["charts"][0]["values"],[10.,20.])


if __name__ == "__main__":
    unittest.main()
