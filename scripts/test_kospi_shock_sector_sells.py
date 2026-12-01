"""Offline tests for sector ranks in variable-length shock episodes."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import kospi_shock_episode_watch as watch
from kospi_shock_sector_sells import KST, shock_sector_context, shock_sector_lines

OPEN = dt.datetime(2026, 10, 14, 9, tzinfo=KST).timestamp()
START = OPEN + 73 * 60 + 20
END = OPEN + 84 * 60 + 25
CODES = {"indcode": "0008", "forcode": "0017", "syscode": "0018", "invcode": "0003", "stocode": "0001"}
FIELDS = ("indmsamt", "formsamt", "sysmsamt", "invmsamt", "stomsamt")


def coverage(market, items):
    return {"record_type": "subscription_coverage", "source_tr": "UBM", "market": market,
            "ts": OPEN - 100, "expected": [{"code": c, "name": n} for c, n in items]}


def history(market, code, name, changes, start=START - 20, end=END - 25):
    rows = []
    for ts, values in ((start, [100] * 5), (end, [100 + x for x in changes])):
        stamp = dt.datetime.fromtimestamp(ts, KST).strftime("%Y%m%d%H%M%S")
        rows.append({"datetime": stamp, "date": stamp[:8], "time": stamp[8:], **dict(zip(FIELDS, values))})
    return {"record_type": "industry_history_snapshot", "source_tr": "t1621", "market": market,
            "upcode": code, "industry": name, "received_ts": END - 1, "status": "success",
            "source_unit": "UNVERIFIED",
            "request": {"t1621InBlock": {"upcode": code, "bgubun": "0", "exchgubun": "U"}},
            "response": {"t1621OutBlock": {**CODES, "ex_upcode": "U" + code}, "t1621OutBlock1": rows}}


def ubm(code, name, ts, value, actor="외국인", investor_code="0017"):
    return {"source_tr": "UBM", "upcode": code, "industry": name, "investor": actor,
            "investor_code": investor_code, "ex_upcode": "U" + code, "source_unit": "UNVERIFIED",
            "received_ts": ts, "source_ts": ts,
            "source_time": dt.datetime.fromtimestamp(ts, KST).strftime("%H%M%S") + "00", "msval": value}


class ShockSectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "flows.jsonl"

    def load(self, records, market="KOSDAQ", start=START, end=END):
        self.path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
        return shock_sector_context(start, end, market=market, session_open_ts=OPEN, path=self.path)

    def test_variable_incident_and_each_investor_rank_negative_deltas(self):
        records = [coverage("KOSDAQ", [("319", "화학"), ("320", "제약"), ("322", "금속")]),
                   history("KOSDAQ", "319", "화학", [-2, -50, 4, 0, -10]),
                   history("KOSDAQ", "320", "제약", [-1, -100, -4, 9, -20]),
                   history("KOSDAQ", "322", "금속", [0, 4, -9, -8, 5])]
        result = self.load(records)
        self.assertEqual([r["name"] for r in result["actors"]["외국인"]["top"]], ["제약", "화학"])
        self.assertEqual([r["name"] for r in result["actors"]["기관"]["top"]], ["금속", "제약"])
        self.assertEqual([r["name"] for r in result["actors"]["금융투자"]["top"]], ["제약", "화학"])
        text = "\n".join(shock_sector_lines(result, "KOSDAQ", START, END))
        self.assertIn("외국인 (3/3개 · t1621): 확인 업종 중 제약 · 화학", text)
        self.assertIn("금액 단위 미확인", text)
        self.assertNotIn("억원", text)

    def test_markets_and_partial_coverage_are_not_mixed(self):
        records = [coverage("KOSPI", [("013", "전기전자"), ("010", "음식료품")]),
                   history("KOSPI", "013", "전기전자", [0, -5, 0, 0, 0]),
                   history("KOSDAQ", "319", "화학", [0, -999, 0, 0, 0])]
        result = self.load(records, market="KOSPI")
        actor = result["actors"]["외국인"]
        self.assertEqual((actor["covered_industries"], actor["expected_industries"]), (1, 2))
        self.assertEqual([r["name"] for r in actor["top"]], ["전기전자"])
        self.assertIn("전체 업종 순위는 미확인 자료가 있으면 확정하지 않음", "\n".join(shock_sector_lines(result, "KOSPI", START, END)))

    def test_unaligned_wrong_actor_and_missing_data_are_held(self):
        wrong = history("KOSDAQ", "320", "제약", [0, -200, 0, 0, 0])
        wrong["response"]["t1621OutBlock"]["forcode"] = "0008"
        result = self.load([history("KOSDAQ", "319", "화학", [0, -99, 0, 0, 0], end=END-31), wrong])
        self.assertEqual(result["actors"]["외국인"]["covered_industries"], 0)
        self.assertIn("확인 보류", "\n".join(shock_sector_lines(result, "KOSDAQ", START, END)))
        self.assertTrue(self.load([], start=OPEN-1)["reason"])
        self.assertTrue(self.load([], end=END+86400)["reason"])

    def test_ubm_fallback_respects_source_and_receipt_times(self):
        records = [coverage("KOSDAQ", [("319", "화학"), ("320", "제약")]),
                   ubm("319", "화학", START-1, 0), ubm("319", "화학", END-1, -5),
                   ubm("320", "제약", START-1, 0), ubm("320", "제약", END-1, -20)]
        result = self.load(records)
        foreign = result["actors"]["외국인"]
        self.assertEqual(foreign["source_tr"], "UBM")
        self.assertEqual([r["name"] for r in foreign["top"]], ["제약", "화학"])
        records.append(ubm("320", "제약", END, -30, investor_code="0008"))
        result = self.load(records)
        self.assertEqual([r["name"] for r in result["actors"]["외국인"]["top"]], ["화학"])

    def test_conflicting_native_response_is_not_used(self):
        first = history("KOSDAQ", "319", "화학", [0, -5, 0, 0, 0])
        conflict = history("KOSDAQ", "319", "화학", [0, -500, 0, 0, 0])
        result = self.load([first, conflict])
        self.assertEqual(result["actors"]["외국인"]["covered_industries"], 0)

    def test_collector_key_order_and_nonstandard_numeric_time_are_validated(self):
        canonical = history("KOSDAQ", "319", "화학", [0, -5, 0, 0, 0])
        received = canonical.pop("received_ts")
        canonical["received_ts"] = received  # Production appends this after response.
        alternate = history("KOSDAQ", "320", "제약", [0, -10, 0, 0, 0])
        alternate["received_ts"] = str(received)  # Full-parser fallback.
        result = self.load([canonical, alternate])
        self.assertEqual([r["name"] for r in result["actors"]["외국인"]["top"]], ["제약", "화학"])

    def test_ambiguous_nested_receipt_never_creates_sector_evidence(self):
        row = history("KOSDAQ", "319", "화학", [0, -5, 0, 0, 0])
        row["response"]["received_ts"] = END + 99
        result = self.load([row])
        self.assertEqual(result["actors"]["외국인"]["covered_industries"], 0)

    def test_later_rolling_history_cannot_erase_event_time_snapshot(self):
        at_event = history("KOSDAQ", "319", "화학", [0, -5, 0, 0, 0])
        later = history("KOSDAQ", "319", "화학", [0, -500, 0, 0, 0])
        later["received_ts"] = END + 3600
        result = self.load([at_event, later])
        self.assertEqual(result["actors"]["외국인"]["top"][0]["delta_raw"], -5)

    def test_history_source_point_cannot_postdate_its_receipt(self):
        row = history("KOSDAQ", "319", "화학", [0, -5, 0, 0, 0], end=END - 2)
        row["received_ts"] = END - 3
        result = self.load([row])
        self.assertEqual(result["actors"]["외국인"]["covered_industries"], 0)

    def test_no_selling_is_distinct_from_no_data(self):
        result = self.load([history("KOSDAQ", "319", "화학", [1, 5, 0, 0, 0])])
        text = "\n".join(shock_sector_lines(result, "KOSDAQ", START, END))
        self.assertIn("외국인 (확인 1개 · 대상 미확인 · t1621): 확인 업종에 순매도 없음", text)

    def test_render_uses_current_end_or_actual_low_without_changing_other_alerts(self):
        result = self.load([history("KOSDAQ", "319", "화학", [0, -5, 0, 0, 0])])
        w = watch.Watch.__new__(watch.Watch)
        w._kosdaq_attribution = lambda *_: {}
        w.attribution = lambda *_: {}
        w.option_move = lambda *_: None
        ep = {"start_ts": START, "start_price": 1000., "low_ts": END, "low_price": 990.}
        with patch.object(watch, "market_attribution_lines", return_value=[]), patch.object(watch, "market_attribution_footer", return_value=""):
            message = w.build_kosdaq_drop_alert("end", ep, END+120, 995., industries=result)
            self.assertIn("화학", message)
            self.assertNotIn("같은 시장·사건 구간의 원자료 부족", message)
            wrong_market = w.build_alert("start", ep, END, 990., result)
            self.assertIn("업종별 수급 확인 보류", wrong_market)
            self.assertNotIn("화학", wrong_market)

    def test_long_sector_section_never_blocks_otherwise_valid_message(self):
        lines = ["기존 급락 알림 " + "가" * 3990, "", "업종 " + "나" * 300, "기존 끝"]
        text = watch.shock_message_with_budget(lines, 1, 3)
        self.assertIn("기존 급락 알림", text)
        self.assertIn("업종 세부 확인 보류", text)
        self.assertIn("기존 끝", text)
        self.assertLessEqual(len(watch.rendered_text(text)), 4096)


if __name__ == "__main__":
    unittest.main()
