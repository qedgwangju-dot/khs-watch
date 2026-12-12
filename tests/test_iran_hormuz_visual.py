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
