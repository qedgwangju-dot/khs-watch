"""Offline monthly photo tests: no real Telegram calls or state writes."""
import copy
import io
import pathlib
import sys
import unittest
from unittest import mock
import zipfile
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"scripts"))
import us_transformer_import_photo as p
import us_ai_grid_bottleneck_watch as w


def scope(total,korea,china):
    return {"world_usd":total,"korea_usd":korea,"china_usd":china,
            "korea_share_pct":korea/total*100,"china_share_pct":china/total*100,
            "top_origins":sorted([{"cty_code":"5800","name":"한국","usd":korea,"share_pct":korea/total*100},
                                  {"cty_code":"5700","name":"중국","usd":china,"share_pct":china/total*100}],key=lambda r:r["usd"],reverse=True)}


def sample():
    history={}
    for month,total,kr,ch,total2,kr2,ch2 in (
        ("2026-09",399794237,87514362,34179095,697181926,154015087,45915544),
        ("2026-10",484362878,85188199,26180231,817137356,166226824,66835212)):
        history[month]={"month":month,"source_url":"https://www.census.gov/trade/downloads/2026/Port/im_hs6_m/PORTHS6MM2610.ZIP",
                        "primary_850423":scope(total,kr,ch),"liquid_850421_23":scope(total2,kr2,ch2)}
    state={**copy.deepcopy(w.TRANSFORMER_IMPORT_BASELINE),"latest_month":"2026-10","history":history}
    return {"month":"2026-10","trade_state":state,"rate":1318.96,"rate_date":"2026-12-08","notice":"MONTHLY NOTICE"}


class FakeJournal:
    def __init__(self):
        self.data={"version":1,"months":{}}
    def read(self):
        return copy.deepcopy(self.data),"sha"
    def put(self,month,record,prior):
        if self.data["months"].get(month)!=prior:
            raise ValueError("conflict")
        self.data["months"][month]=copy.deepcopy(record)


class TransformerMonthlyPhotoTests(unittest.TestCase):
    def test_real_image_with_known_october_values(self):
        from PIL import Image
        spec=sample()
        self.assertEqual(p.snapshot(spec)["primary_850423"]["korea_usd"],85188199)
        blob=p.render(spec)
        with Image.open(io.BytesIO(blob)) as im:
            self.assertEqual(im.size,(1200,2460))
            im.verify()
        self.assertIn("Census 원자료",p.caption(spec))
        self.assertIn("EO 14421",p.caption(spec))
    def test_bad_scope_fails_closed(self):
        s=sample()
        s["trade_state"]["history"]["2026-10"]["liquid_850421_23"]["korea_share_pct"]=99
        with self.assertRaises(ValueError):
            p.snapshot(s)
    def test_exact_partition_keeps_other_text(self):
        self.assertEqual(p.strip_monthly("grid\n\nMONTHLY NOTICE\n\nexports","MONTHLY NOTICE"),"grid\n\n\n\nexports")
        with self.assertRaises(ValueError):
            p.strip_monthly("MONTHLY NOTICE\nMONTHLY NOTICE","MONTHLY NOTICE")
    def test_confirmed_photo_not_sent_twice(self):
        j=FakeJournal()
        sender=mock.Mock(return_value=123)
        for _ in range(2):
            self.assertEqual(p.deliver(sample(),b"image","token","@test",j,resolve=lambda *_:42,send=sender)["message_id"],123)
        self.assertEqual(sender.call_count,1)
        self.assertTrue(j.data["months"]["2026-10"]["recipient_verified"])
    def test_unknown_timeout_holds_month(self):
        j=FakeJournal()
        sender=mock.Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            p.deliver(sample(),b"image","token","@test",j,resolve=lambda *_:42,send=sender)
        with self.assertRaises(ValueError):
            p.deliver(sample(),b"image","token","@test",j,resolve=lambda *_:42,send=sender)
        self.assertEqual(sender.call_count,1)
        self.assertEqual(j.data["months"]["2026-10"]["status"],"unconfirmed")
    def test_explicit_rejection_can_retry(self):
        j=FakeJournal()
        sender=mock.Mock(side_effect=[p.ExplicitRejection(),123])
        with self.assertRaises(p.ExplicitRejection):
            p.deliver(sample(),b"image","token","@test",j,resolve=lambda *_:42,send=sender)
        self.assertEqual(j.data["months"]["2026-10"]["status"],"rejected")
        self.assertEqual(p.deliver(sample(),b"image","token","@test",j,resolve=lambda *_:42,send=sender)["message_id"],123)
    def test_failed_journal_prevents_send(self):
        j=FakeJournal()
        sender=mock.Mock()
        with mock.patch.object(j,"put",side_effect=ValueError):
            with self.assertRaises(ValueError):
                p.deliver(sample(),b"image","token","@test",j,resolve=lambda *_:42,send=sender)
        sender.assert_not_called()
    def test_wrong_chat_or_no_photo_is_not_acknowledged(self):
        for response in ({"ok":True,"result":{"chat":{"id":43},"message_id":123,"photo":[{}]}},
                         {"ok":True,"result":{"chat":{"id":42},"message_id":123}}):
            with mock.patch.object(p,"request_json",return_value=response):
                with self.assertRaises(ValueError):
                    p.send_photo("token",42,b"image","caption")
    def test_policy_requires_adjacent_months(self):
        history={m:{"liquid_850421_23":{"china_share_pct":c,"korea_share_pct":k}}
                 for m,c,k in (("2026-08",9,18),("2026-09",7,20),("2026-11",5,22))}
        self.assertNotIn("2개월 연속 관찰됨",w.transformer_policy_effect_status("2026-11",history))
    def test_missing_hs_code_rejected(self):
        line="850423"+"5800"+"2704"+"2026"+"10"+str(1000).rjust(15)+" "*195
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w") as z:
            z.writestr("PORTHS6MM2610.TXT",line+"\n")
        with self.assertRaisesRegex(ValueError,"incomplete Census"):
            w.parse_census_port_hs6_zip(buf.getvalue(),2026,10)
    def test_404_release_status(self):
        page=b"<table><tr><th>Statistical Month</th><th>Data Release</th></tr><tr><td>November 2026</td><td>January 7, 2027</td></tr></table>"
        tz=ZoneInfo("Asia/Seoul")
        with mock.patch.object(w,"fetch",return_value=page):
            self.assertEqual(w.census_zip_404_status(datetime(2027,1,7,21,tzinfo=tz),2026,11),"scheduled_pending")
            self.assertEqual(w.census_zip_404_status(datetime(2027,1,7,23,tzinfo=tz),2026,11),"release_due_zip_404")
        with mock.patch.object(w,"fetch",side_effect=TimeoutError):
            self.assertEqual(w.census_zip_404_status(datetime(2027,1,7,23,tzinfo=tz),2026,11),"zip_404_release_unconfirmed")

if __name__=="__main__":
    unittest.main()
