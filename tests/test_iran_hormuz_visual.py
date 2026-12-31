import datetime as dt
import tempfile
import unittest
from pathlib import Path
from scripts import iran_hormuz_visual as v

class TestVisual(unittest.TestCase):
    def test_captions(self):
        s='<b>제목</b>\n'+'\n'.join('<a href="https://www.eia.gov/">출처</a> '+('한글'*100) for _ in range(8))
        c=v.captions(s)
        self.assertGreater(len(c),1)
        self.assertEqual('\n'.join(c),s)
        self.assertTrue(all(v.length(x)<=950 for x in c))
    def test_png(self):
        with tempfile.TemporaryDirectory() as t:
            s=v.series("뉴욕항 초저유황경유 현물","달러/갤런",["2026-11-20","2026-11-27","2026-12-04"],[4.059,3.807,3.717],"EIA 역사 자료")
            out=v.make_pages("회귀검사","<b>미전송 검증</b>",[s],["과거 자료"],Path(t))
            self.assertTrue(out[0][0].is_file())
    def test_receipts(self):
        a=[{"chat":{"id":1},"message_id":3,"media_group_id":"x"},{"chat":{"id":1},"message_id":4,"media_group_id":"x"}]
        self.assertEqual(v.receipts(a,2,1),[3,4])
        for bad in [a[:1],a+a,[a[0],dict(a[1],chat={"id":2})]]:
            with self.assertRaises(RuntimeError): v.receipts(bad,2,1)
    def test_stale(self):
        text="11/06/26 11/13/26 11/20/26 11/27/26 12/04/26 12/11/26 WTI"
        with self.assertRaises(ValueError): v.weekly_dates(text,"WTI",dt.datetime(2027,1,1,tzinfo=dt.timezone.utc))
    def test_event_keys(self):
        a={"alerted_events":{"a":"old","b":"same"}}
        b={"alerted_events":{"a":"new","b":"same","c":"new"}}
        self.assertEqual(len(v.event_keys(a,b)),2)
        self.assertEqual(v.event_keys(a,b),v.event_keys(a,b))
        self.assertNotEqual(v.event_keys(a,b),v.event_keys(b,{"alerted_events":{"a":"later","b":"same","c":"new"}}))

    def test_history_weekly(self):
        spec=v.HISTORY_SPECS[2]
        raw="<h1>Weekly New York Harbor Ultra-Low Sulfur No 2 Diesel Spot Price (Dollars per Gallon)</h1><table><tr><td>2026-Nov</td><td>11/20</td><td>4.059</td><td>11/27</td><td>3.807</td></tr><tr><td>2026-Dec</td><td>12/04</td><td>3.717</td></tr></table>Release Date: 12/9/2026"
        x=v.history_weekly(raw,spec,dt.datetime(2026,12,12,tzinfo=dt.timezone.utc))
        self.assertEqual(x["values"],[4.059,3.807,3.717])
        self.assertEqual(x["dates"][-1],"2026-12-04")
    def test_treasury_xml(self):
        raw=b'<feed xmlns:m="x" xmlns:d="y"><entry><m:properties><d:NEW_DATE>2026-12-10T00:00:00</d:NEW_DATE><d:BC_10YEAR>4.25</d:BC_10YEAR></m:properties></entry></feed>'
        self.assertEqual(v.app.parse_treasury_xml_rows(raw),{dt.date(2026,12,10):4.25})

    def test_aligned_korea_daily(self):
        from zoneinfo import ZoneInfo
        k=ZoneInfo("Asia/Seoul")
        d=[dt.datetime(2026,12,10,9,tzinfo=k),dt.datetime(2026,12,11,9,tzinfo=k)]
        payload={"chart":{"result":[{"meta":{"exchangeTimezoneName":"Asia/Seoul"},"timestamp":[x.timestamp() for x in d],"indicators":{"quote":[{"close":[100,102]}]}}]}}
        a=v.korea_daily_rows(payload,dt.datetime(2026,12,13,2,tzinfo=k))
        self.assertEqual(a,(["2026-12-10","2026-12-11"],[100,102]))
    def test_photo_required(self):
        with self.assertRaises(RuntimeError): v.receipts({"chat":{"id":1},"message_id":3},1,1,require_photo=True)
        self.assertEqual(v.receipts({"chat":{"id":1},"message_id":3,"photo":[{"file_id":"mock"}]},1,1,require_photo=True),[3])
    def test_krw_reference(self):
        a=v.series("휘발유","달러/갤런",["a","b"],[2,3],"fixture")
        f=v.series("원·달러","원/달러",["a","b"],[1300,1320],"fixture")
        v.apply_krw_reference([a,f])
        self.assertEqual(a["reference_krw"]["latest"],3960)
    def test_uncertain_delivery_no_resend_or_success_state(self):
        import json
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);pending=p/"pending.json";journal=p/"journal.json";receipt=p/"receipt.json";png=p/"x.png"
            pending.write_text(json.dumps({"last_event_id":"event","alerted_events":{"event":"new"}}));png.write_bytes(b"fixture")
            def durable(j): journal.write_text(json.dumps(j))
            def api(token,method,*args):
                if method=="getMe": return {"username":"mock_bot"}
                if method=="getChat": return {"id":123}
                raise RuntimeError("Telegram response unknown")
            env={"TELEGRAM_BOT_TOKEN":"mock","TELEGRAM_PRIMARY_CHAT_ID":"123","EXPECTED_TELEGRAM_BOT_USERNAME":"mock_bot"}
            with patch.dict(v.os.environ,env),patch.object(v,"JOURNAL",journal),patch.object(v.app,"PENDING_STATE_PATH",pending),patch.object(v.app,"TELEGRAM_CONFIRMED_PATH",receipt),patch.object(v.app,"load_state",return_value={"alerted_events":{}}),patch.object(v,"durable",side_effect=durable),patch.object(v,"api",side_effect=api) as mock:
                with self.assertRaisesRegex(RuntimeError,"response unknown"): v.send({"event_id":"event"},"test",[(png,"caption")])
                self.assertFalse(receipt.exists())
                self.assertEqual(list(json.loads(journal.read_text()).values())[0]["status"],"attempting")
                mock.reset_mock()
                with self.assertRaisesRegex(RuntimeError,"no blind resend"): v.send({"event_id":"event"},"test",[(png,"caption")])
                self.assertEqual([x.args[1] for x in mock.call_args_list],["getMe","getChat"])


    def test_spr_history_full_chart_and_conflicting_table(self):
        # Synthetic fixture tests continuity and exact matching, never live data.
        import calendar
        from PIL import Image
        week=dt.date(2026,12,11)
        days=[week-dt.timedelta(weeks=i) for i in range(104,-1,-1)]
        vals=[393050+200*i if i<64 else 405000-3500*(i-64) for i in range(105)]
        vals[-2:]=[267072,263108]
        rows={}
        for day,value in zip(days,vals):
            rows.setdefault(day.strftime("%Y-%b"),[]).append(day.strftime("%m/%d")+" "+f"{value:,}")
        raw="Weekly U.S. Ending Stocks of Crude Oil in SPR (Thousand Barrels) "
        raw+=" ".join(k+" "+" ".join(x) for k,x in rows.items())
        raw+=" Release Date: 12/16/2026 Next Release Date: 12/23/2026"
        metrics={"week":week.isoformat(),"spr":263108,"spr_delta":-3964,
            "commercial":422481,"c_delta":-2074,"gasoline":226344,"g_delta":3109,
            "distillate":113340,"d_delta":637}
        now=dt.datetime(2026,12,20,13,tzinfo=dt.timezone.utc)
        report=v.spr_history(raw,now,metrics)
        self.assertEqual(len(report["kbar"]),105)
        self.assertEqual(report["kbar"][-2:],[267072,263108])
        with self.assertRaisesRegex(ValueError,"value mismatch"):
            v.spr_history(raw,now,{**metrics,"spr":263109})
        with self.assertRaisesRegex(ValueError,"incomplete"):
            v.spr_history(raw.replace(days[30].strftime("%m/%d")+" "+f"{vals[30]:,}","",1),now,metrics)
        with tempfile.TemporaryDirectory() as t:
            entry=v.make_spr_focus(report,Path(t))
            self.assertEqual(entry["width"],1080)
            self.assertEqual(entry["height"],2100)
            self.assertEqual(len(entry["series"][0]["values"]),105)
            self.assertIn("267.072",entry["caption"])
            with Image.open(Path(t)/entry["file"]) as png:
                self.assertEqual(png.format,"PNG")
                self.assertEqual(png.size,(1080,2100))

    def test_core_caption_overflow_retains_actual_chart(self):
        import json
        with tempfile.TemporaryDirectory() as t:
            folder=Path(t)
            s=v.series("검증 재고","백만 배럴",["2026-12-04","2026-12-11"],[267.072,263.108],"EIA")
            text="\n".join("설명 " + "가"*360 for i in range(6))
            v.make_pages("서식 검증",text,[s],[],folder)
            m=json.loads((folder/(v.PREFIX+"_manifest.json")).read_text())
            self.assertTrue(all(p["series"] for p in m["pages"]))
            self.assertEqual(sum(not x.get("reference_repeat") for p in m["pages"] for x in p["series"]),1)


    def test_lpg_verified_history_and_png(self):
        from PIL import Image
        raw="""<h1>Aramco LPG CP prices</h1> Contract month: January 2027 Updated: 31 December 2026
        FOB Ras Tanura USD/MT
        <table><tr><td>Propane</td><td>700</td><td>-30</td></tr>
        <tr><td>Butane</td><td>750</td><td>-40</td></tr></table>
        <table><tr><td>January 2027</td><td>700</td><td>750</td></tr>
        <tr><td>December 2026</td><td>730</td><td>790</td></tr>
        <tr><td>November 2026</td><td>720</td><td>780</td></tr>
        <tr><td>October 2026</td><td>680</td><td>730</td></tr>
        <tr><td>September 2026</td><td>625</td><td>660</td></tr>
        <tr><td>August 2026</td><td>620</td><td>640</td></tr>
        <tr><td>July 2026</td><td>580</td><td>600</td></tr></table>"""
        now=dt.datetime(2026,12,31,12,tzinfo=dt.timezone.utc)
        report=v.app._lpg_parse_history(raw,now)
        self.assertEqual(report["months"][-1],"2027-01")
        self.assertEqual(report["propane"][-2:],[730,700])
        self.assertEqual(v.app._lpg_direction(report),("동반 인하",5))
        key,rev=v.app._lpg_event_id(report,{})
        self.assertFalse(rev)
        sent={"alerted_events":{key:now.isoformat()}}
        self.assertEqual(v.app._lpg_event_id(report,sent),(None,False))
        corrected={**report,"propane":report["propane"][:-1]+[705]}
        self.assertTrue(v.app._lpg_event_id(corrected,sent)[1])
        with self.assertRaisesRegex(ValueError,"card/history"):
            v.app._lpg_parse_history(raw.replace("<td>700</td>","<td>701</td>",1),now)
        self.assertEqual(v.app._lpg_january_report_pair(
            "Saudi Aramco cuts January LPG prices. Published Dec 31, 2026. "
            "Propane for January shipments was lowered to $700 per metric ton from $730 in December. "
            "Butane was cut to $750 per ton from $790 in December."),((700,750),(730,790)))
        report.update(sources=[{"label":"fixture","url":"https://example.com/"}],fx=None,revision=False)
        with tempfile.TemporaryDirectory() as tmp:
            entry=v.make_lpg_focus(report,Path(tmp))
            self.assertEqual(len(entry["series"]),2)
            self.assertEqual(entry["series"][0]["values"][-1],700)
            with Image.open(Path(tmp)/entry["file"]) as im:self.assertEqual(im.size,(1080,1770))
