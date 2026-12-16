import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import treasury_foreign_demand_watch as w
from scripts import treasury_foreign_demand_report as r

def fixture():
    months=["2026-10","2026-09","2026-08"]
    rows={"Japan":[1094.,1063.1,1068.3],"United Kingdom":[944.9,985.8,994.5],
          "China, Mainland":[558.7,563.9,590.7],"Belgium":[503.4,507.9,490.5],
          "Luxembourg":[460.7,445.,440.],"Cayman Islands":[490.4,486.8,480.],
          "Korea, South":[143.1,139.9,140.],"Grand Total":[9326.,9241.2,9300.]}
    # Synthetic fixture amounts for the parser/graphics tests, not live data.
    net=[11400,-15700,-12300,-10200,7600,5900,200,10000]
    val=[17700,16400,7600,6800,6600,5000,2600,80000]
    t3={n:{"holding_mn":rows[n][0]*1000,"net_mn":a,"lt_val_mn":b,
           "lt_net_mn":a-100,"st_net_mn":100} for n,a,b in zip(rows,net,val)}
    w.validate_tic(months,rows,t3)
    title,body,d=w.build_tic_alert(months,rows,t3)
    d["event_id"]="tic:2026-10"
    return d,months,rows,t3

class Tests(unittest.TestCase):
    def test_tic_png_and_caption(self):
        d,*_=fixture()
        self.assertAlmostEqual(d["core3_change_bn"],-15.2)
        self.assertAlmostEqual(d["core3_net_bn"],-16.6)
        self.assertAlmostEqual(d["core3_other_bn"],-40.3)
        with tempfile.TemporaryDirectory() as td:
            from PIL import Image
            p=r.render(d,Path(td)/"report.png")
            with Image.open(p) as im:self.assertEqual(im.size,(1500,1940))
        self.assertIn("공식 보유액",r.caption(d))
        self.assertIn("미설명 차액",r.caption(d))
    def test_mixed_publication_rejected(self):
        d,m,t5,t3=fixture()
        t3["Japan"]["holding_mn"]-=1000
        with self.assertRaises(ValueError):w.validate_tic(m,t5,t3)
        t3.pop("Japan")
        with self.assertRaises(ValueError):w.validate_tic(m,t5,t3)
    def test_h41_date_and_four_week(self):
        sample="Wednesday Dec 9, 2026 Marketable U.S. Treasury securities 1 2,516,290 − 13,861 − 255,222 2,522,420"
        self.assertAlmostEqual(w.parse_h41(sample)["weekly_bn"],-13.861)
        self.assertIsNone(w.parse_h41(sample.replace("Wednesday Dec 9, 2026","")))
        self.assertIsNotNone(w.parse_h41(sample.replace("2026","2025")))
        row={"date":"Dec 9, 2026","value_bn":2516.29,"weekly_bn":-21.,"yoy_bn":-255.222}
        h=[{"date":"Nov 11, 2026","value_bn":2570.},row]
        _,_,d=w.h41_report(row,h)
        self.assertAlmostEqual(d["four_week_bn"],-53.71)
        with tempfile.TemporaryDirectory() as td:r.render(d,Path(td)/"h41.png")
    def test_queue_independent_and_no_replay(self):
        d,*_=fixture()
        s={"last_tic_month":"2026-09"}
        self.assertTrue(w.enqueue(s,"t","b",d))
        self.assertFalse(w.enqueue(s,"t","b",d))
        row={"date":"Dec 9, 2026","value_bn":2500.,"weekly_bn":-25.,"yoy_bn":-200.}
        self.assertTrue(w.enqueue(s,*w.h41_report(row,[row])))
        self.assertEqual(len(s["pending_reports"]),2)
        r.arm(s,"tic:2026-10","test:1")
        self.assertEqual(w.choose_queued(s)["id"],"h41:2026-12-09")
        self.assertFalse(w.enqueue({"last_tic_month":"2026-10"},"t","b",d))
    def test_ack_failure_and_no_resend(self):
        d,*_=fixture()
        s={"last_tic_month":"2026-09"}
        w.enqueue(s,"title","body",d)
        r.arm(s,d["event_id"],"test:1")
        a={"id":d["event_id"],"attempt":"test:1","bot":"test"}
        calls=[]
        def ambiguous(*args):
            calls.append(1);raise TimeoutError()
        result=r.apply_delivery(s,a,"test","123","caption","png",post=ambiguous)
        self.assertEqual(result["status"],"uncertain")
        self.assertEqual(s["last_tic_month"],"2026-09")
        self.assertIsNone(w.choose_queued(s))
        with self.assertRaises(RuntimeError):r.apply_delivery(s,a,"test","123","caption","png",post=ambiguous)
        self.assertEqual(len(calls),1)
    def test_success_and_recipient(self):
        d,*_=fixture()
        for match in (True,False):
            s={"last_tic_month":"2026-09"}
            w.enqueue(s,"t","b",d);r.arm(s,d["event_id"],"test:1")
            a={"id":d["event_id"],"attempt":"test:1","bot":"test"}
            response={"ok":True,"result":{"message_id":12,"chat":{"id":123 if match else 456},"photo":[{"file_id":"fixture"}]}}
            receipt=r.apply_delivery(s,a,"test","123","caption","png",post=lambda *args:response)
            self.assertEqual(receipt["status"],"confirmed" if match else "uncertain")
            self.assertEqual(s["last_tic_month"],"2026-10" if match else "2026-09")
    def test_definite_rate_limit_not_sent(self):
        d,*_=fixture();s={"last_tic_month":"2026-09"}
        w.enqueue(s,"t","b",d);r.arm(s,d["event_id"],"test:1")
        a={"id":d["event_id"],"attempt":"test:1","bot":"test"}
        rec=r.apply_delivery(s,a,"test","123","c","p",post=lambda *args:{"ok":False,"error_code":429,"parameters":{"retry_after":120}})
        self.assertEqual(rec["status"],"rejected")
        self.assertEqual(s["last_tic_month"],"2026-09")
        self.assertIsNone(w.choose_queued(s))

if __name__=="__main__":unittest.main()
