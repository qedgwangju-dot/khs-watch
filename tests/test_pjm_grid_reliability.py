import copy, io, pathlib, tempfile, unittest
from datetime import date
from unittest.mock import Mock
from PIL import Image
import pjm_grid_reliability as w
import pjm_auction_detail as a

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
    def test_headline_rounding_and_dated_report_crosscheck(self):
        # Minimal source-shaped fixture: fields independently checked against Dec 22 report.
        body=("Auction Falls 16,000 MW Short of Reliability Requirement. "
              "PJM announced the results of its 2029/2030 Base Residual Auction, which secured 131,466 MW of unforced capacity. "
              "The capacity procured in the auction is 16,313 MW short of PJM's Reliability Requirement. "
              "The forecasted peak load for the 2029/2030 Delivery Year is 171,916 MW, approximately 6,000 MW higher than the forecast used. "
              "Capacity prices cleared at the federally approved price cap of $337.83/MW-day. "
              "The target Installed Reserve Margin was 20.4%, compared with the actual margin of 7.1% for RPM or 8.0% for the total RTO. "
              "Shortfalls for the previous two auctions were approximately 6,800 MW (2028/2029 Delivery Year) and 6,500 MW (2027/2028 Delivery Year). "
              "The Fixed Resource Requirement (FRR) committed 10,933 MW UCAP. The total procured capacity in the RTO, which includes FRR, is 142,399 MW UCAP. "
              "Supply offered decreased by 6,061 MW UCAP from 139,595 MW in the 2028/2029 BRA to 133,534 MW in the 2029/2030 BRA. "
              "The auction cleared 1,344 MW UCAP of new generation. Developing an Interim Resource Adequacy Framework that offers non-firm transmission service. "
              "New Loads would disconnect from the grid before PJM would need to shed load for residential customers.")
        article={'title':'PJM Capacity Auction Underscores Urgent Need for New Electricity Supply','date':'2026-12-22','url':a.CURRENT,'text':body}
        f=w.parse_fact(article)
        self.assertEqual(f['gap_mw'],16313.3)
        self.assertEqual(f['prior_gap_mw'],6831.3)
        self.assertEqual(f['older_gap_mw'],6516)
        self.assertEqual(f['offered_mw'],133533.5)
        self.assertEqual(f['rpm_irm'],7.1)
        self.assertTrue(f['nonfirm_proposal'])
        self.assertEqual(f['detail_report'],a.REPORT)
        changed=w.parse_fact({**article,'text':body.replace('16,313 MW','16,314 MW')})
        self.assertEqual(changed['gap_mw'],16314)
        self.assertEqual(changed['precision'],'official_release')
        with Image.open(io.BytesIO(w.render(f,{}, {'period':'2029/2030','gap_mw':16000}))) as im:
            self.assertEqual(im.width,1080)
            im.verify()
    def test_headline_only_never_published_as_result(self):
        x={'title':'PJM Capacity Auction Results','date':'2026-12-22','url':a.CURRENT,
           'text':'Auction Falls 16,000 MW Short of Reliability Requirement. PJM announced the results of its 2029/2030 Base Residual Auction.'}
        self.assertIsNone(w.parse_fact(x))
    def test_pdf_precision_and_conflicting_source(self):
        x={'period':'2029/2030','gap_mw':16313,'total_mw':142399,'cleared_mw':131466,'frr_mw':10933}
        s=('2029/2030 Base Residual Auction Report. cleared 131,466.2 MW of Unforced Capacity. '
           'Fixed Resource Requirement (FRR) committed 10,932.9 MW UCAP. '
           'Total capacity is 142,399.1 MW UCAP or 16,313.3 MW UCAP below the RTO Reliability Requirement. '
           'prior BRA (6,831.3 MW UCAP) to this BRA (16,313.3 MW UCAP).')
        f=a.refine_from_pdf(x,s)
        self.assertEqual(f['gap_mw'],16313.3)
        self.assertEqual(f['prior_gap_mw'],6831.3)
        with self.assertRaises(ValueError):a.refine_from_pdf({**x,'gap_mw':16000},s)
    def test_existing_wrong_receipt_corrected_once_no_precision_downgrade(self):
        old={'topic':'auction','period':'2029/2030','date':'2026-12-22','stage':'용량시장 신뢰도 기준 미달','url':a.CURRENT,'gap_mw':16000}
        new={**old,**a.VERIFIED,'prior_period':'2028/2029','older_period':'2027/2028'}
        j=Journal();j.d['months']['old']={'status':'confirmed','fact':old,'at_kst':'2026-12-23T06:44:33+09:00','confirmed_at_kst':'2026-12-23T06:44:37+09:00','message_id':1,'recipient_verified':True}
        send=Mock(return_value=2)
        with tempfile.TemporaryDirectory() as p:
            args=(j,'t','@test',lambda *_:42,send,Reject,pathlib.Path(p))
            self.assertEqual(w.deliver(new,{},*args),'confirmed')
            self.assertEqual(w.deliver(new,{},*args),'no_material_change')
            rounded={**old,'gap_mw':16313,'precision':'official_release'}
            self.assertEqual(w.deliver(rounded,{},*args),'no_material_change')
            self.assertEqual(send.call_count,1)
            self.assertIn('정정·보충',send.call_args.args[3])
            self.assertIn(a.REPORT,send.call_args.args[3])
            self.assertEqual(j.d['months']['old']['fact']['gap_mw'],16000)
if __name__=='__main__':unittest.main()
