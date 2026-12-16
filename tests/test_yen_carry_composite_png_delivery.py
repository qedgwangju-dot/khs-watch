import json
import subprocess
from unittest import mock
import pathlib
import tempfile
import unittest

from yen_carry_composite_png import build_model, render, krw_label, yen_label, short_notional_trillion
from yen_carry_composite_delivery import prepare, complete, verify_message, resolve_chat, GitJournal, JOURNAL, BASELINE


class CompositePngTests(unittest.TestCase):
    def fixture(self):
        p={"cftc":{"net_short":644,"previous_net_short":25512,"net_short_pct_oi":.1401465,
                  "previous_report_date":"2026-12-01","report_date":"2026-12-08"},
           "fx":{"reference_60m":161.893,"reference_60m_epoch":1797241500,
                 "reference_30m":161.934,"reference_30m_epoch":1797243300,
                 "reference_15m":161.905,"reference_15m_epoch":1797244200,
                 "latest_price":161.923,"latest_epoch":1797245156},
           "reasons":["레버리지 엔화 숏 축소에도 USD/JPY 상승이라는 괴리 새로 확인"],
           "verdict":{"unwind_level":0,"rebuild_label":"구조적 재구축 압력 강화"},
           "refined_risk":{"level":0}}
        pending={"updated_at_kst":"2026-12-14T19:45:56+09:00","fx_signal_eligible":True,
                 "source_dates":{"jgb2":"2026/12/11"},
                 "values":{"usdjpy":161.923,"jgb2":1.796,"ust2":4.74,"us_jp_2y_spread":2.944,
                           "usdjpy_15m_pct":.0111,"usdjpy_30m_pct":-.0068,"usdjpy_60m_pct":.0185,
                           "cftc_net_short":644}}
        previous={"updated_at_kst":"2026-12-14T08:10:00+09:00","fx_signal_eligible":True,
                  "values":{"usdjpy":161.9,"jgb2":1.823,"ust2":4.78,"us_jp_2y_spread":2.957}}
        structural={"mof_split":{"prior_2w_equity_trillion_yen":-.0033,"prior_2w_lt_debt_trillion_yen":.0182,
                                 "latest_2w_equity_trillion_yen":.9231,"latest_2w_lt_debt_trillion_yen":-.8264,
                                 "latest_week":"2026-11-29~12-05"},
                    "auction30":{"bid_to_cover":4.432368,"tail_bp":1.3,"auction_date":"12/8/2026"},
                    "auction30_previous":{"bid_to_cover":3.35611,"tail_bp":2.4,"auction_date":"11/10/2026"}}
        targets={"available_count":2,"moves":[{"code":"MXN","change_60m_pct":.03},{"code":"ZAR","change_60m_pct":.05}],
                 "errors":["BRL/JPY stale 1m fallback"]}
        return p,pending,previous,structural,targets,{},"🟢 엔캐리 현재방향 | ↔ 중립","▶ 방향 │ 중립\n▶ 청산 위험 │ 미확인\n▶ 위험자산 │ 중립"

    def test_current_alert_values_and_missing_currency(self):
        m=build_model(*self.fixture())
        self.assertEqual(m["prior_short"],25512)
        self.assertEqual(m["net_short"],644)
        self.assertAlmostEqual(m["flow"][1][2],.0967)
        self.assertEqual(len(m["fx_observations"]),4)
        self.assertEqual(m["coverage"],2)
        self.assertNotIn("BRL",m["target_codes"])

    def test_stale_and_failed_optional_sources_never_become_current(self):
        args=list(self.fixture())
        args[0]={}
        args[1]["fx_signal_eligible"]=False
        args[3]={}
        m=build_model(*args)
        self.assertIsNone(m["net_short"])
        self.assertIsNone(m["fx_price"])
        self.assertEqual(m["fx_observations"],[])
        self.assertIsNone(m["flow"][1][2])
        self.assertEqual(m["fx_returns"],[None,None,None])

    def test_actual_png_with_data_charts(self):
        from PIL import Image
        m=build_model(*self.fixture())
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/"report.png"
            render(m,p)
            with Image.open(p) as im:
                self.assertEqual(im.format,"PNG")
                self.assertGreater(im.width,1400)
                self.assertGreater(im.height,1600)
            self.assertGreater(p.stat().st_size,30000)


    def test_20261217_all_flow_amounts_have_krw_and_contract_notional(self):
        args=list(self.fixture())
        args[0]["krw_conversion"]={"krw_per_yen":8.214715180065703,"date":"2026-12-11"}
        m=build_model(*args)
        self.assertEqual(yen_label(.0967,m["krw_per_yen"]),"+0.0967조엔 (약 +7,944억원)")
        self.assertEqual(yen_label(-.8264,m["krw_per_yen"]),"-0.8264조엔 (약 -6.789조원)")
        self.assertEqual(yen_label(.9231,m["krw_per_yen"]),"+0.9231조엔 (약 +7.583조원)")
        self.assertAlmostEqual(m["flow_krw_trillion"][1][2],.7943629579123535)
        self.assertEqual(krw_label(short_notional_trillion(20884),m["krw_per_yen"]),"(약 +2.144조원)")
        self.assertEqual(krw_label(.0967,None),"(원화 미확인)")
        self.assertIsNone(short_notional_trillion(None))


class DeliveryTests(unittest.TestCase):
    def test_exact_recipient_and_png_confirmation(self):
        self.assertEqual(resolve_chat("@name",{"id":-123,"username":"Name"}),-123)
        self.assertEqual(resolve_chat("-123",{"id":-123}),-123)
        result={"chat":{"id":-123},"message_id":1,"document":{"file_id":"x","file_name":"yen_carry_composite_report.png","file_size":100}}
        self.assertEqual(verify_message(result,-123,True,100),1)
        with self.assertRaises(RuntimeError): verify_message(result,-124,True,100)
        with self.assertRaises(RuntimeError): verify_message(result,-123,True,101)
        with self.assertRaises(RuntimeError): verify_message({"chat":{"id":-123},"message_id":0},-123)
        with self.assertRaises(RuntimeError): resolve_chat("@wrong",{"id":-123,"username":"Name"})

    def test_inflight_blocks_repeat(self):
        j=prepare({},"baseline","event",["text","png"])
        j["parts"][0]["status"]="inflight"
        with self.assertRaises(RuntimeError): prepare(j,"baseline","event",["text","png"])

    def test_partial_receipt_only_exact_payload_can_resume(self):
        j=prepare({},"baseline","event",["text","png"])
        j["parts"][0]["status"]="confirmed"
        self.assertEqual(prepare(j,"baseline","event",["text","png"]),j)
        with self.assertRaises(RuntimeError): prepare(j,"baseline","event",["changed","png"])

    def test_rejected_retry_and_completed_dedup(self):
        j=prepare({},"baseline","event",["text","png"])
        j["parts"][0]["status"]="rejected"
        self.assertEqual(prepare(j,"baseline","event",["new","png"])["parts"][0]["status"],"ready")
        for p in j["parts"]: p["status"]="confirmed"
        self.assertTrue(complete(j))
        self.assertEqual(prepare(j,"baseline","event",["new","png"]),j)
        self.assertFalse(complete(prepare(j,"new-baseline","new-event",["new","png"])))


    def test_remote_checkpoint_isolated_git_index_and_no_overwrite(self):
        # Exercise actual Git fast-forward persistence in an isolated local bare repository.
        import os
        here=pathlib.Path.cwd()
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp)
            remote=root/"remote.git"
            work=root/"work"
            subprocess.run(["git","init","--bare",str(remote)],check=True,capture_output=True)
            subprocess.run(["git","init","-b","main",str(work)],check=True,capture_output=True)
            try:
                os.chdir(work)
                subprocess.run(["git","config","user.name","test"],check=True)
                subprocess.run(["git","config","user.email","test@example.com"],check=True)
                pathlib.Path("data").mkdir()
                pathlib.Path(BASELINE).write_text('{"updated_at_kst":"test"}',encoding="utf-8")
                pathlib.Path("untouched.txt").write_text("original",encoding="utf-8")
                subprocess.run(["git","add","."],check=True)
                subprocess.run(["git","commit","-m","base"],check=True,capture_output=True)
                subprocess.run(["git","remote","add","origin",str(remote)],check=True)
                subprocess.run(["git","push","origin","main"],check=True,capture_output=True)
                pathlib.Path("untouched.txt").write_text("local-only",encoding="utf-8")
                j=GitJournal("test")
                _,before=j.read()
                ready=prepare(before,"test","event",["text","png"])
                saved=j.save(before,ready)
                _,readback=j.read()
                self.assertEqual(readback,saved)
                self.assertEqual(pathlib.Path("untouched.txt").read_text(),"local-only")
                self.assertFalse(pathlib.Path(JOURNAL).exists())
                with self.assertRaises(RuntimeError): j.save(before,ready)
                with self.assertRaises(RuntimeError): GitJournal("old").read()
            finally:
                os.chdir(here)


if __name__=="__main__":
    unittest.main()
