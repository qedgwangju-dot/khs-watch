import unittest
from yen_carry_composite_noncommercial import parse_report,crossing_events,parse_history,ACTIVATION_DATE

# Official 2026-12-16 CFTC Legacy Futures Only CME Japanese yen values.
REPORT="""<pre>
JAPANESE YEN - CHICAGO MERCANTILE EXCHANGE                          Code-097741
FUTURES ONLY POSITIONS AS OF 12/16/26                         |
NON-COMMERCIAL
(CONTRACTS OF JPY 12,500,000)                        OPEN INTEREST:      373,225
COMMITMENTS
157,309 152,485 15,068 168,540 164,173 340,917 331,726 32,308 41,499

CHANGES FROM 12/14/26 (CHANGE IN OPEN INTEREST:    -98,139)
-5,093 4,861 -2,038 -89,725 -99,663 -96,856 -96,840 -1,283 -1,299

PERCENT OF OPEN INTEREST FOR EACH CATEGORY OF TRADERS
42.1 40.9 4.0 45.2 44.0 91.3 88.9 8.7 11.1
</pre>"""
def report(date,net,previous_date,previous_net):
    return dict(date=date,net=net,previous_date=previous_date,previous_net=previous_net)
class LegacyTests(unittest.TestCase):
    def test_official_fixture(self):
        p=parse_report(REPORT)
        self.assertEqual((p["date"],p["net"],p["previous_date"],p["previous_net"]),
                         ("2026-12-16",4824,"2026-12-14",14778))
        ev,state,status=crossing_events(p)
        self.assertEqual(ev,[])
        self.assertEqual(status,"unchanged")
    def test_invalid_or_wrong_market(self):
        for bad in (REPORT.replace("097741","097742"),REPORT.replace("FUTURES ONLY","FUTURES AND OPTIONS"),REPORT.replace("157,309","missing"),REPORT.replace("373,225","373,224")):
            with self.assertRaises(ValueError):
                parse_report(bad)
    def test_positive_zero_negative_repeat_rearm(self):
        saved={}
        sequence=[("2026-12-21",500,"2026-12-16",4824,0),("2026-12-23",0,"2026-12-21",500,0),("2026-12-28",-1000,"2026-12-23",0,1),("2026-12-30",-5000,"2026-12-28",-1000,0),("2027-01-04",20,"2026-12-30",-5000,0),("2027-01-06",-1,"2027-01-04",20,1)]
        for d,n,p,pn,count in sequence:
            r=report(d,n,p,pn)
            e,saved,_=crossing_events(r,saved)
            self.assertEqual(len(e),count)
            self.assertEqual(crossing_events(r,saved)[0],[])
        self.assertEqual(saved["event_dates"],["2026-12-28","2027-01-06"])
    def test_cross_directly_without_zero(self):
        self.assertEqual(len(crossing_events(report("2026-12-21",-1000,"2026-12-16",4824))[0]),1)
    def test_gap_recovery_and_no_duplicate(self):
        r=report("2026-12-28",-2,"2026-12-23",20)
        ev,saved,status=crossing_events(r)
        self.assertEqual([e["date"] for e in ev],["2026-12-28"])
        self.assertEqual(status,"history_gap_unverified")
        self.assertEqual(saved["cursor_date"],ACTIVATION_DATE)
        self.assertEqual(crossing_events(r,saved)[0],[])
        history=[("2026-12-16",4824),("2026-12-21",-50),("2026-12-23",20),("2026-12-28",-2)]
        ev,saved,status=crossing_events(r,saved,history)
        self.assertEqual([e["date"] for e in ev],["2026-12-21"])
        self.assertEqual(saved["cursor_date"],"2026-12-28")
    def test_stale_or_inconsistent_data(self):
        with self.assertRaises(ValueError):
            crossing_events(report("2026-12-14",-1,"2026-12-11",10))
        with self.assertRaises(ValueError):
            crossing_events(report("2026-12-21",-1,"2026-12-16",123))
        with self.assertRaises(ValueError):
            crossing_events(report("2026-12-28",-2,"2026-12-23",20),None,[("2026-12-16",4824),("2026-12-28",-2)])
    def test_history_wrong_market(self):
        with self.assertRaises(ValueError):
            parse_history('[{"cftc_contract_market_code":"123456"}]',"2026-12-16","2026-12-28")
if __name__=="__main__":
    unittest.main()
