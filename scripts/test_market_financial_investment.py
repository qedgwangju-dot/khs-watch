"""Institutional subgroups from preserved/provider-defined fields; no network."""
import asyncio
from collections import deque
import copy
import html
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

import requests
import kospi_shock_episode_watch as watch
import market_flow_channels as channels
import market_namuh_flow as namuh
import market_kiwoom_flow as kiwoom
from market_investors import ALERT_ACTORS, DISPLAY_ACTORS, SUBGROUP_NOTE, subgroup_value
from test_market_investment_trust import NOW, START, future_body, snap
from test_market_kiwoom_flow import cash, NOW as KIWOOM_NOW


def future(market="KOSDAQ", value=-55, volume=-11, code="0001"):
    body = future_body(market)
    body["t8463OutBlock"]["stocode"] = code
    body["t8463OutBlock1"][0].update(stomsamt=value, stomsvol=volume)
    return body


def snapshot(ts, market, financial=0, selling=False):
    row = snap(ts, market, -3 if selling else 0, selling)
    for channel in ("현물", "선물", "지수선물"):
        row[channel]["금융투자"] = financial
    row["지수선물"]["summary"]["stocode"] = "0001"
    row["지수선물"]["source_row"].update(stomsamt=financial, stomsvol=financial)
    return row


class FinancialInvestment(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {"MARKET_SOURCE_OFFLINE": "1", "MARKET_SOURCE_EVIDENCE_DIR": self.temp.name}).start()
        patch.object(requests.sessions.Session, "request", side_effect=AssertionError("network forbidden")).start()
        patch("urllib.request.urlopen", side_effect=AssertionError("network forbidden")).start()

    def test_official_contract_uses_securities_fields_and_code(self):
        contract = json.loads((Path(__file__).resolve().parents[1] / "tests/fixtures/market_financial_source_contract_20261026.json").read_text(encoding="utf-8"))
        self.assertEqual(contract["t1602"]["sv_01"], "증권순매수")
        self.assertEqual(contract["t8463"]["stomsamt"], "증권순매수거래대금")
        self.assertEqual(contract["t8463"]["stocode_example"], "0001")

    def test_both_spot_markets_keep_exact_field_with_one_existing_query(self):
        for market, code in [("1", "001"), ("3", "301")]:
            body = {"t1602OutBlock": {"ex_upcode": "U"+code}, "t1602OutBlock1": [
                {"time": "141000", "sv_17": 10, "sv_18": 40, "sv_08": -50, "sv_03": -3, "sv_01": -12}]}
            with patch.object(watch, "ls_post", return_value=body) as post, patch.object(watch.time, "time", return_value=NOW):
                row = watch.investor_current("unused", market, code, "U")
            self.assertEqual(row["금융투자"], -12)
            self.assertEqual(row["기관"], 40)
            post.assert_called_once()

    def test_missing_spot_financial_does_not_become_parent_or_zero(self):
        for value in (None, "", "NaN", "inf"):
            block = {"source_tr": "t1602", "기관": 100, "금융투자": value, "source_row": {"sv_01": value}}
            self.assertIsNone(subgroup_value(block, "금융투자"))

    def pension_point(self, ts, value, *, code="", financial=0, foreign=0,
                      request=("1", "001", "U")):
        provider = {"time": watch.fmt_clock(ts).replace(":", "") + "00",
                    "sv_17": foreign, "sv_18": 0, "sv_08": -foreign, "sv_03": 0,
                    "sv_01": financial, "sv_06": value, "sv_11": 2900, "sv_00": 2400}
        body = {"t1602OutBlock": {"ex_upcode": request[2]+request[1], "jjcode_06": code},
                "t1602OutBlock1": [provider]}
        with patch.object(watch, "ls_post", return_value=body) as post, \
                patch.object(watch.time, "time", return_value=ts+1):
            spot = watch.investor_current("unused", *request)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[3]["t1602InBlock"]["gubun1"], "2")
        self.assertEqual(spot["sample_ts"], ts)
        return {"ts": ts+1, "현물": spot}

    def test_pension_only_uses_integrated_kospi_spot_net_amount(self):
        for request in [("3", "301", "U"), ("4", "900", "K"), ("1", "001", "K")]:
            self.assertNotIn("연기금", self.pension_point(NOW, 5000, request=request)["현물"])
        self.assertNotIn("연기금", watch.KOSDAQ_SURGE_ACTORS)
        self.assertNotIn("연기금", DISPLAY_ACTORS)
        zero = self.pension_point(START, 0)["현물"]
        self.assertEqual(subgroup_value(zero, "연기금"), 0)
        for value, code in [(None, ""), ("", ""), ("NaN", ""), ("inf", ""), (True, ""), (1200, "0001")]:
            block = self.pension_point(NOW, value, code=code)["현물"]
            self.assertIsNone(block["연기금"])
            self.assertFalse(block["actor_quality"]["연기금"]["verified"])
        valid = self.pension_point(NOW, 1000, code="0006")["현물"]
        self.assertEqual(subgroup_value(valid, "연기금"), 1000)
        for bad in [{"연기금": 2000}, {"source_row": {}}, {"source_tr": "t8463"},
                    {"returned_ex_upcode": "K001"}, {"unit": "주"}, {"gubun1": "1"}]:
            self.assertIsNone(subgroup_value({**valid, **bad}, "연기금"))

    def test_pension_400_boundary_uses_delta_even_if_cumulative_is_negative(self):
        start = self.pension_point(START, -1200)
        for amount, expected in [(0, False), (300, False), (399, False), (400, True), (401, True)]:
            end = self.pension_point(NOW, -1200+amount)
            for point, future in [(start, 0), (end, 5000)]:
                point["선물"] = {**point["현물"], "연기금": future, "source_row": {"sv_06": future}}
            signals = watch.flow_surge_candidates([start, end], NOW+1, START-60)
            self.assertEqual([s["actor"] for s in signals], ["연기금"] if expected else [])
            if expected:
                signal = signals[0]
                self.assertEqual((signal["spot"], signal["mode"]), (amount, "현물 중심"))
                self.assertIsNone(signal["futures"])
                self.assertIsNone(signal["futures_window"])
        self.assertFalse(watch.flow_surge_candidates([start, end], NOW+31, START-60))
        rows = [self.pension_point(START, 2500), self.pension_point(NOW, 2501)]
        self.assertFalse(watch.flow_surge_candidates(rows, NOW+1, START-60))

    def test_other_kospi_alerts_show_same_pension_delta_without_adding_to_parent(self):
        w = watch.Watch("unused", [], "", False)
        for value, display in [(25, "-25억원"), (50, "+0억원"), (None, "확인 불가")]:
            rows = [self.pension_point(START, 50),
                    self.pension_point(NOW, value, financial=930, foreign=960)]
            signals = watch.flow_surge_candidates(rows, NOW+1, START-60)
            self.assertEqual({s["actor"] for s in signals}, {"외국인", "금융투자"})
            for signal in signals:
                text = w.build_flow_surge_alert(signal, NOW+1)
                self.assertIn(f"• 연기금(기관계 내): <b>{display}</b>", text)
                self.assertIn("• 기관계: <b>" + watch.fmt_eok(0) + "</b>", text)

    def test_pension_confirmation_handoff_delivery_and_actor_cooldown(self):
        def worker():
            w = watch.Watch("unused", [], "", False)
            w.session_open_ts, w.session_close_ts = START-60, NOW+3600
            w.session_continuous_end_ts = NOW+3000
            w._try_send_event = AsyncMock(return_value=81006)
            w._surge_industry_context = AsyncMock(return_value=None)
            w._record_delivery = Mock()
            w._checkpoint_handoff = Mock()
            return w

        w = worker()
        w.surge_sent_at["금융투자"] = NOW
        w.flows.extend([self.pension_point(START, -500), self.pension_point(NOW, -100)])
        asyncio.run(w.maybe_alert_flow_surge(NOW+1))
        w._try_send_event.assert_not_awaited()
        path = Path(self.temp.name) / "handoff.json"
        with patch.object(watch.time, "time", return_value=NOW+2):
            w.save_handoff(path)
            w = worker()
            w.load_handoff(path)
        self.assertIn("연기금", w.surge_pending)
        for delay, value in [(5, -100), (10, -100), (15, -99)]:
            w.flows.append(self.pension_point(NOW+delay, value))
            asyncio.run(w.maybe_alert_flow_surge(NOW+delay+1))
            if delay < 15:
                w._try_send_event.assert_not_awaited()
        w._try_send_event.assert_awaited_once()
        stage, context, _, text = w._try_send_event.await_args.args
        self.assertEqual((stage, context["market"], context["actor"]), ("flow_surge", "KOSPI", "연기금"))
        self.assertIn("연기금(기관 내)", text)
        self.assertIn("• 연기금(기관계 내): <b>+401억원</b>", text)
        self.assertIn("현물 400억원 이상", text)
        self.assertNotIn("현물 900억원", text)
        self.assertNotIn("현물 300억원", text)
        self.assertLessEqual(len(text), 4096)
        evidence = w._record_delivery.call_args.kwargs["evidence"]
        self.assertEqual(evidence["spot_5m_by_investor_eok"]["연기금"], 401)
        self.assertEqual(evidence["threshold_eok"], 400)
        self.assertEqual(evidence["confirmation_first"]["end_values"], {"spot": -100})
        self.assertEqual(evidence["confirmation_second"]["end_values"], {"spot": -99})
        with patch.object(watch.time, "time", return_value=NOW+17):
            w.save_handoff(path)
            w = worker()
            w.load_handoff(path)
        self.assertEqual(w.surge_sent_at["연기금"], NOW+16)
        for delay in (20, 30):
            w.flows.append(self.pension_point(NOW+delay, -100+delay))
            asyncio.run(w.maybe_alert_flow_surge(NOW+delay+1))
        w._try_send_event.assert_not_awaited()

    def test_pension_and_financial_signals_are_independent_on_the_same_pair(self):
        start = self.pension_point(START, 0)
        below = self.pension_point(NOW, 400, financial=899, foreign=899)
        signals = watch.flow_surge_candidates([start, below], NOW+1, START-60)
        self.assertEqual([s["actor"] for s in signals], ["연기금"])
        end = self.pension_point(NOW, 400, financial=900)
        signals = watch.flow_surge_candidates([start, end], NOW+1, START-60)
        self.assertEqual({s["actor"] for s in signals}, {"금융투자", "연기금"})
        w = watch.Watch("unused", [], "", False)
        for signal in signals:
            text = w.build_flow_surge_alert(signal, NOW+1)
            expected = 400 if signal["actor"] == "연기금" else 900
            self.assertIn(f"감지 기준: 현물 {expected}억원 이상", text)
            self.assertIn("• 연기금(기관계 내): <b>+400억원</b>", text)
        del start["현물"]["source_row"]["sv_06"]
        signals = watch.flow_surge_candidates([start, end], NOW+1, START-60)
        self.assertEqual([s["actor"] for s in signals], ["금융투자"])
        self.assertIsNone(signals[0]["spot_deltas"]["연기금"])

    def test_exact_future_code_amount_and_integer_volume_in_both_markets(self):
        for market in ("KOSPI", "KOSDAQ"):
            row = channels.parse_futures(future(market), market, NOW+1)
            self.assertEqual(subgroup_value(row, "금융투자"), -55)
            self.assertFalse(row["unit_verified"])
            self.assertNotIn("금융투자", channels.futures_investor_quality(row["summary"], row["source_row"])["amounts"])

    def test_bad_optional_financial_only_holds_subgroup(self):
        for changes in ({"code": "0003"}, {"value": None}, {"volume": None}, {"volume": 1.5}):
            row = channels.parse_futures(future(**changes), "KOSDAQ", NOW+1)
            self.assertIsNone(row["금융투자"])
            self.assertEqual(row["기관"], -10)
            self.assertTrue(row["investor_quality"]["verified"])

    def test_explicit_zero_and_tampered_cached_values(self):
        row = channels.parse_futures(future(value=0, volume=0), "KOSDAQ", NOW+1)
        self.assertEqual(subgroup_value(row, "금융투자"), 0)
        row["금융투자"] = 100
        self.assertIsNone(subgroup_value(row, "금융투자"))

    def test_old_endpoint_missing_financial_keeps_delta_missing(self):
        self.assertIsNone(watch._actor_delta({"기관": 20}, {"기관": 30, "금융투자": -50})["금융투자"])
        self.assertEqual(watch._actor_delta({"금융투자": 0}, {"금융투자": 0})["금융투자"], 0)

    def test_every_crash_stage_in_both_markets_shows_parent_and_two_subgroups(self):
        w = watch.Watch("unused", [], "", False)
        w.flows = deque([snapshot(START, "KOSPI"), snapshot(NOW, "KOSPI", -75, True)])
        w.kosdaq_flows = deque([snapshot(START, "KOSDAQ"), snapshot(NOW, "KOSDAQ", -75, True)])
        for market in ("KOSPI", "KOSDAQ"):
            ep = {"start_ts": START, "start_price": 100, "low_ts": NOW, "low_price": 99, "market": market}
            for stage in ("start", "expand", "end", "close"):
                with self.subTest(market=market, stage=stage):
                    if market == "KOSDAQ":
                        text = w.build_kosdaq_drop_alert(stage, ep, NOW+20, 99.5)
                    elif stage in ("end", "close"):
                        text = w.build_end(ep, NOW+20, 99.5, session_close=stage=="close")
                    else:
                        text = w.build_alert(stage, ep, NOW+20, 99.5)
                    for name in ("기관", "투신(기관 내)", "금융투자(기관 내)"):
                        self.assertIn(name, text)
                    self.assertIn("금융투자(기관 내) <b>-75억원</b>", text)
                    self.assertIn("금융투자(기관 내) <b>-75</b>", text)
                    self.assertIn(SUBGROUP_NOTE, text)
                    self.assertLessEqual(len(html.unescape(re.sub("<[^>]+>", "", text))), 4096)
            att = w._market_attribution(START, NOW, market)
            self.assertEqual(att["spot_leader"], "외국인")
            self.assertNotIn("금융투자", att["cross_sellers"])
            self.assertNotIn("금융투자", att["verdict"])

    def test_display_addition_does_not_enable_new_surge_actor(self):
        self.assertIn("금융투자", DISPLAY_ACTORS)
        self.assertNotIn("금융투자", ALERT_ACTORS)

    def test_both_market_surge_bodies_show_aligned_cash_investors(self):
        def cash_row(ts, market, personal, foreign, institution, financial, trust):
            fields = {"sv_08": personal, "sv_17": foreign, "sv_18": institution,
                      "sv_01": financial, "sv_03": trust}
            return {"현물": {"sample_ts": ts, "market": market,
                            "source_tr": "t1602", "unit": "억원", "source_row": fields,
                            "개인": personal, "외국인": foreign, "기관": institution,
                            "금융투자": financial, "투신": trust}}

        expected = ["• 개인: <b>-600억원</b>", "• 외국인: <b>+1,000억원</b>",
                    "• 기관계: <b>-400억원</b>",
                    "• 금융투자(기관계 내): <b>-250억원</b>",
                    "• 투신(기관계 내): <b>+20억원</b>"]
        w = watch.Watch("unused", [], "", False)
        for market in ("KOSPI", "KOSDAQ"):
            rows = [cash_row(START, market, 0, 0, 0, 0, 0),
                    cash_row(NOW, market, -600, 1000, -400, -250, 20)]
            if market == "KOSPI":
                candidate = next(c for c in watch.flow_surge_candidates(rows, NOW+1, START-60)
                                 if c["actor"] == "외국인")
                text = w.build_flow_surge_alert(candidate, NOW+1)
            else:
                pair = watch._flow_surge_channel_pair(rows, "현물", NOW+1, START-60)
                text = w.build_kosdaq_flow_surge_alert("외국인", 1000, pair, NOW+1)
            positions = [text.index(item) for item in expected]
            self.assertEqual(positions, sorted(positions), market)
            if market == "KOSPI":
                self.assertIn("금융투자·투신·연기금은 기관계 안의 하위 항목", text)
                self.assertIn("• 연기금(기관계 내): <b>확인 불가</b>", text)
            else:
                self.assertIn("금융투자·투신은 기관계 안의 하위 항목", text)
                self.assertNotIn("연기금", text)
            self.assertLessEqual(len(html.unescape(re.sub("<[^>]+>", "", text))), 4096)

            rows[-1]["현물"]["source_row"]["sv_01"] = None
            rows[-1]["현물"]["금융투자"] = None
            pair = watch._flow_surge_channel_pair(rows, "현물", NOW+1, START-60)
            partial = (w.build_kosdaq_flow_surge_alert("외국인", 1000, pair, NOW+1)
                       if market == "KOSDAQ" else
                       w.build_flow_surge_alert(
                           next(c for c in watch.flow_surge_candidates(rows, NOW+1, START-60)
                                if c["actor"] == "외국인"), NOW+1))
            self.assertIn("• 금융투자(기관계 내): <b>확인 불가</b>", partial)
            self.assertIn("0으로 간주하지 않습니다", partial)

    def test_futures_only_surge_shows_cash_investors_as_unavailable(self):
        text = watch.Watch("unused", [], "", False).build_flow_surge_alert(
            {"actor": "외국인", "mode": "선물 중심", "futures": 1400,
             "futures_window": (START, NOW), "spot": None, "spot_window": None}, NOW+1)
        for label in ("개인", "외국인", "기관계", "금융투자(기관계 내)", "투신(기관계 내)", "연기금(기관계 내)"):
            self.assertIn(f"• {label}: <b>확인 불가</b>", text)
        self.assertIn("현물 5분 기준점이 없어", text)

    def test_preserved_namuh_values_render_financial_without_changing_units(self):
        captures = json.loads((Path(__file__).parent / "test_fixtures/namuh_market_readback_20261020.json").read_text(encoding="utf-8"))["captures"]
        for market, capture in captures.items():
            result = namuh.derive_capture(capture)
            result["evidence"] = namuh.retain_capture(capture)
            cash_raw = capture["sources"]["cash"]["response"]["Output_0"][0]["scrt_val"]
            future_raw = capture["sources"]["futures"]["response"]["Output_0"][0]["scrt_val"]
            self.assertEqual(result["components"]["cash"]["values"]["금융투자"], int(cash_raw)/100)
            self.assertEqual(result["components"]["futures"]["values"]["금융투자"], int(future_raw))
            text = "\n".join(namuh.lines(result, market, result["received_ts"]+1))
            self.assertIn("금융투자", text)
            self.assertIn("투신·금융투자⊂기관", text)
            self.assertLessEqual(len(html.unescape(re.sub("<[^>]+>", "", text))), 290)

    def test_kiwoom_verified_zero_financial_value_is_visible(self):
        for market in ("KOSPI", "KOSDAQ"):
            entry = cash(market)
            entry["retained_evidence"] = kiwoom._retain(entry)
            result = kiwoom.parse_cash(entry, market)
            text = "\n".join(kiwoom.cash_lines(result, market, KIWOOM_NOW))
            self.assertIn("금융투자(기관 내)", text)
            self.assertEqual(result["values"]["금융투자"], 0)
            self.assertLessEqual(len(html.unescape(re.sub("<[^>]+>", "", text))), 280)


if __name__ == "__main__":
    unittest.main()
