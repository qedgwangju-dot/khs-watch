import copy, io, pathlib, tempfile, unittest
from datetime import date
from unittest.mock import Mock
from PIL import Image
import pjm_grid_reliability as w

# Short offline fixtures with source-verified numeric values and labels.
RISK_TEXT='There are circumstances under which controlled customer outages could occur, particularly in parts of Maryland, Washington, D.C., and Northern Virginia. That risk could emerge as early as the summer of 2027. Around 400 generation projects, representing nearly 47 gigawatts of potential generating capacity, have signed agreements to connect but have yet to come online. Transmission projects are three or more years later than needed.'
FORE_TEXT='The annualized growth rate for the summer peak is projected to average 3.6% per year over the next 10 years. The 2021 Long-Term Load Forecast was 0.3% per year. The summer peak is forecasted to be approximately 222,000 MW in 2036.'
AUCT_TEXT='PJM announced the results of its 2028/2029 Delivery Year auction. The auction secured resources. The amount is short of the reliability requirement by 6,831 MW. The previous shortfall of approximately 6,500 MW in the previous capacity auction is context.'

def facts():
    return [w.parse_fact({'title':t,'text':s,'date':d,'url':u}) for t,s,d,u in [('We Are at a Reliability Crossroads',RISK_TEXT,'2026-12-16',w.RISK),('Updated 20-Year Load Forecast',FORE_TEXT,'2026-01-14',w.FORECAST),('PJM Capacity Auction Procures Resources',AUCT_TEXT,'2026-07-14',w.AUCTION)]]
class Journal:
    def __init__(self):self.d={'months':{}}
    def read(self):return copy.deepcopy(self.d),'sha'
    def put(self,k,v,old):
        if self.d['months'].get(k)!=old:raise ValueError('conflict')
        self.d['months'][k]=copy.deepcopy(v)
class Reject(Exception):pass
class Tests(unittest.TestCase):
    def test_actual_facts_and_png(self):
        a,b,c=facts();self.assertEqual(a['period'],'2027년 여름');self.assertEqual(a['pending_gw'],47);self.assertEqual(b['cagr'],3.6);self.assertEqual(b['prior_2021_cagr'],.3);self.assertEqual(c['gap_mw'],6831)
        blob=w.render(a,{'forecast':b,'auction':c});im=Image.open(io.BytesIO(blob));self.assertEqual(im.width,1080);im.verify()
    def test_no_duplicate_and_ambiguous(self):
        a,b,c=facts();ctx={'forecast':b,'auction':c};send=Mock(return_value=1)
        with tempfile.TemporaryDirectory() as p:
            j=Journal();args=(j,'t','@test',lambda *_:42,send,Reject,pathlib.Path(p))
            self.assertEqual(w.deliver(a,ctx,*args),'confirmed');self.assertEqual(w.deliver(a,ctx,*args),'no_material_change');self.assertEqual(send.call_count,1)
            a2={**a,'date':'2026-12-20','url':w.RISK+'?follow=1'};self.assertEqual(w.deliver(a2,ctx,*args),'no_material_change')
            send.side_effect=TimeoutError;j=Journal();args=(j,'t','@test',lambda *_:42,send,Reject,pathlib.Path(p))
            with self.assertRaises(TimeoutError):w.deliver(a,ctx,*args)
            self.assertEqual(w.deliver(a,ctx,*args),'unconfirmed');self.assertEqual(send.call_count,2)
    def test_auction_open_not_result(self):
        self.assertIsNone(w.parse_fact({'title':'PJM Capacity Auction Opens','text':'The bidding window opens for the 2029/2030 Delivery Year. Results will be announced.','date':'2026-12-09','url':w.AUCTION}))
    def test_source_failure_not_silence(self):
        a,b,c=w.collect(date(2026,12,22),fetch=Mock(side_effect=TimeoutError));self.assertEqual(a,[]);self.assertEqual(c['status'],'lookup_failed')
    def test_forecast_not_current_risk(self):
        a,b,c=facts();self.assertNotEqual(a['date'],b['date']);self.assertEqual(b['topic'],'forecast')
if __name__=='__main__':unittest.main()
