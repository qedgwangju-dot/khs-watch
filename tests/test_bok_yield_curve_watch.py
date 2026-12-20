import datetime as dt
import io
import unittest
from PIL import Image
import bok_yield_curve_watch as w

# KOFIA closing yields as reported by Yonhap, 2026-12-14/15.
A={"date":"2026-12-11","2":3.658,"3":3.555,"10":3.642}
B={"date":"2026-12-14","2":3.662,"3":3.558,"10":3.623}
C={"date":"2026-12-15","2":3.600,"3":3.550,"10":3.630} # hypothetical test only

class CurveTests(unittest.TestCase):
    def test_actual_spreads(self):
        self.assertEqual(w.spread(A,2),-1.6)
        self.assertEqual(w.spread(B,2),-3.9)
        self.assertEqual(w.spread(A,3),8.7)
        self.assertEqual(w.spread(B,3),6.5)
        self.assertEqual(w.change(A,B,2),0.4)
        self.assertEqual(w.change(A,B,10),-1.9)
        self.assertEqual(w.describe_transition(A,B,2),"역전 확대")
        self.assertIsNone(w.describe_transition(A,B,3))

    def test_event_recovery_and_repeat(self):
        self.assertEqual(w.report_events([A,B],A),[(1,[(2,"역전 확대")])])
        self.assertEqual(w.report_events([A,B],B),[])
        self.assertEqual(w.report_events([A,B,C],B),[(2,[(2,"역전 해소")])])
        self.assertEqual(w.report_events([A,B],None),[(1,[(2,"역전 상태 최초 확인")])])

    def test_missing_and_misaligned(self):
        now=dt.datetime(2026,12,15,tzinfo=w.KST)
        values={n:{r["date"]:r[str(n)] for r in (A,B)} for n in w.TENORS}
        self.assertEqual(w.aligned(values,now),[A,B])
        values[2].pop(A["date"])
        with self.assertRaises(ValueError): w.aligned(values,now)
        with self.assertRaises(ValueError): w.report_events([A,B],{**A,"date":"2026-12-10"})

    def test_series_discovery_no_guessing(self):
        rows=[{"STAT_CODE":w.TABLE,"ITEM_NAME1":f"국고채({n}년)","ITEM_CODE1":str(n)} for n in w.TENORS]
        self.assertEqual(w.discover_codes(rows),{2:"2",3:"3",10:"10"})
        with self.assertRaises(ValueError): w.discover_codes(rows[1:])
        with self.assertRaises(RuntimeError): w.ecos_rows({"StatisticSearch":{"list_total_count":2,"row":[{}]}})

    def test_actual_data_png_and_easy_caption(self):
        report={"rows":[A,B],"events":[(2,"역전 확대")],"us":None}
        s=w.caption(report)
        self.assertIn("-1.6 → -3.9bp",s)
        self.assertIn("대출 중단을 뜻하지 않습니다",s)
        self.assertIn("실적·증시 부담 가능",s)
        png=w.render_image(report)
        im=Image.open(io.BytesIO(png))
        self.assertEqual(im.size,(1200,1720)); im.verify()

    def test_normalization_and_correct_tenor_explanation(self):
        report={"rows":[B,C],"events":[(2,"역전 해소")],"us":None}
        self.assertIn("대출 확대를 보장하지",w.caption(report))
        self.assertNotIn("실적·증시 부담 가능",w.caption(report))
        sample={**B,"3":3.580,"10":3.610}
        self.assertIn("3년 금리 상승",w.plain_reason(B,sample,3))

    def test_inline_plain_definitions(self):
        self.assertEqual(w.spread_meaning(38,2),"10년물이 2년물보다 0.380%p 높음")
        self.assertEqual(w.spread_meaning(70,2,30),"30년물이 2년물보다 0.700%p 높음")
        self.assertEqual(w.spread_meaning(-3.9,2),"10년물이 2년물보다 0.039%p 낮음·역전")
        self.assertEqual(w.spread_meaning(0,2),"10년물과 2년물 금리 동일")
        s=w.caption({"rows":[A,B],"events":[(2,"역전 확대")],
                     "us":{"date":"2026-12-11","bp":14}})
        self.assertIn("장단기 금리차(장기−단기)",s)
        self.assertIn("(10년물이 2년물보다 0.039%p 낮음·역전)",s)
        self.assertIn("전 거래일 대비 -2.3bp (역전 폭 확대)",s)
        self.assertEqual(w.spread_change_meaning(29,38),"금리차 확대")
        self.assertEqual(w.spread_change_meaning(-4,-2),"역전 폭 축소")
        self.assertEqual(w.spread_change_meaning(1,-1),"역전 진입")
        self.assertEqual(w.spread_change_meaning(-1,1),"역전 해소")
        self.assertIn("2·3년물(단기)",s)
        self.assertIn("10년물(장기)",s)
        self.assertIn("기간 프리미엄(오래 빌려주는 위험에 대한 추가 보상)",s)
        self.assertIn("미국 10년−2년(2s10s)",s)
        self.assertLessEqual(len(s),1000)

    def test_duplicate_key_independent_of_us_context(self):
        r={"rows":[A,B],"events":[(2,"역전 확대")],"us":None}
        self.assertEqual(w.event_id(r),w.event_id({**r,"us":{"date":"2026-12-11","bp":14}}))

    def test_photo_ack_not_text(self):
        obj={"ok":True,"result":{"chat":{"id":123},"message_id":9}}
        self.assertEqual(w.classify(200,obj,123),("uncertain",None))
        obj["result"]["photo"]=[{"file_id":"mock"}]
        self.assertEqual(w.classify(200,obj,123)[0],"confirmed")
        self.assertEqual(w.classify(200,obj,321),("uncertain",None))
        self.assertEqual(w.classify(429,{"ok":False,"error_code":429},123),("queued",None))
        self.assertEqual(w.classify(502,{},123),("uncertain",None))
        self.assertEqual(w.classify(400,{"ok":False,"error_code":400},123),("blocked",None))

if __name__=="__main__": unittest.main()
