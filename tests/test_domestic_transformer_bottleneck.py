"""Offline regression: synthetic raw fixture, actual aggregate preview separately."""
import copy, io, json, pathlib, tempfile, unittest
from datetime import date
from unittest import mock
from PIL import Image
import domestic_transformer_bottleneck as w
class Rejected(Exception):pass
class Journal:
    def __init__(self):self.data={'months':{}}
    def read(self):return copy.deepcopy(self.data),'sha'
    def put(self,k,v,prior):
        if self.data['months'].get(k)!=prior:raise ValueError('conflict')
        self.data['months'][k]=copy.deepcopy(v)

def fixture():
    data={}
    for code in w.CODES:
        cap=60 if code=='154' else 166.7
        p=[{'d':'2026-12-11','v':'업체 A','n':'사업 A','q':1,'amt':14.6,'p':14.6,'mva':cap,'due':'2029-01'},
           {'d':'2026-12-14','v':'업체 B','n':'사업 B','q':2,'amt':38,'p':19,'mva':2*cap,'due':'2030-01'},
           {'d':'2026-12-03','v':'유찰','n':'재공고 A'}]
        data['tr.'+code]={'price':[{'note':'60MVA 일반 유입 가스절연 제외' if code=='154' else '166.7MVA 단상','points':p,'notice':[{'d':'2026-12-15','v':'진행 중 공고'}]}], 'share':{'years':['2025','2026'],'companies':['업체 A','업체 B'],'total':[10,52.6],'amt':[[10,0],[14.6,38]],'pct':[[100,0],[14.6/52.6*100,38/52.6*100]]}}
    return {'asof':'2026-12-21','data':data}
class DomesticTests(unittest.TestCase):
    def sample(self):return w.summarize(fixture(),date(2026,12,22))
    def test_extract_and_png(self):
        s=self.sample();z=s['scopes']['154'];self.assertEqual(z['qty'],3);self.assertEqual(z['amount'],52.6);self.assertEqual(z['failed_records'],1);self.assertEqual(z['open_records'],1)
        with Image.open(io.BytesIO(w.render(s))) as im:self.assertEqual(im.width,1080);im.verify()
    def test_wrong_quantity_scope_duplicate_future(self):
        for mutate in (lambda p:p[0].update(q=2),lambda p:p.append(copy.deepcopy(p[0])),lambda p:p[0].update(d='2026-12-22'),lambda p:p[0].update(v='진행 중 공고')):
            x=fixture();mutate(x['data']['tr.154']['price'][0]['points'])
            with self.assertRaises(ValueError):w.summarize(x,date(2026,12,22))
    def test_bad_share(self):
        x=fixture();x['data']['tr.154']['share']['total'][1]=99
        with self.assertRaises(ValueError):w.summarize(x,date(2026,12,22))
    def test_future_and_stale_sources(self):
        with self.assertRaises(ValueError):w.summarize(fixture(),date(2026,12,20))
        with self.assertRaises(ValueError):w.summarize(fixture(),date(2027,1,10))
    def test_year_boundary_retains_labeled_prior_year(self):
        x=fixture();x['asof']='2027-01-02';self.assertEqual(w.summarize(x,date(2027,1,2))['scopes']['345']['year'],2026)
    def test_ack_dedup_and_update_stamp(self):
        j=Journal();send=mock.Mock(return_value=123);s=self.sample()
        with tempfile.TemporaryDirectory() as d,mock.patch.object(w,'OUT',pathlib.Path(d)/'x.png'):
            self.assertEqual(w.deliver(s,j,'t','@test',lambda *_:42,send,Rejected)[0],'confirmed')
            s['asof']='2026-12-22';self.assertEqual(w.deliver(s,j,'t','@test',lambda *_:42,send,Rejected)[0],'no_material_change')
            self.assertEqual(send.call_count,1)
    def test_timeout_and_rejection(self):
        s=self.sample()
        with tempfile.TemporaryDirectory() as d,mock.patch.object(w,'OUT',pathlib.Path(d)/'x.png'):
            j=Journal();send=mock.Mock(side_effect=TimeoutError)
            with self.assertRaises(TimeoutError):w.deliver(s,j,'t','@test',lambda *_:42,send,Rejected)
            with self.assertRaises(ValueError):w.deliver(s,j,'t','@test',lambda *_:42,send,Rejected)
            self.assertEqual(send.call_count,1)
            j=Journal();send=mock.Mock(side_effect=[Rejected(),123])
            with self.assertRaises(Rejected):w.deliver(s,j,'t','@test',lambda *_:42,send,Rejected)
            self.assertEqual(w.deliver(s,j,'t','@test',lambda *_:42,send,Rejected)[0],'confirmed')
    def test_checkpoint_failure_no_send(self):
        j=Journal();send=mock.Mock()
        with tempfile.TemporaryDirectory() as d,mock.patch.object(w,'OUT',pathlib.Path(d)/'x.png'),mock.patch.object(j,'put',side_effect=ValueError):
            with self.assertRaises(ValueError):w.deliver(self.sample(),j,'t','@test',lambda *_:42,send,Rejected)
            send.assert_not_called()
    def test_correction_is_new_event_and_old_receipt_preserved(self):
        s=self.sample();j=Journal();send=mock.Mock(side_effect=[1,2]);s2=copy.deepcopy(s);s2['scopes']['154']['open_records']=2
        with tempfile.TemporaryDirectory() as d,mock.patch.object(w,'OUT',pathlib.Path(d)/'x.png'):
            w.deliver(s,j,'t','@test',lambda *_:42,send,Rejected);w.deliver(s2,j,'t','@test',lambda *_:42,send,Rejected)
        self.assertEqual(len(j.data['months']),2);self.assertTrue(all(v['status']=='confirmed' for v in j.data['months'].values()))
    def test_public_api_fallback_preserves_validation(self):
        with mock.patch.object(w,'read_public_json',side_effect=[ValueError('bad first'),ValueError('bad second'),fixture()]) as read:
            self.assertEqual(w.fetch_snapshot(date(2026,12,22)),self.sample())
            self.assertEqual(read.call_count,3)
        bad=fixture();bad['asof']='2027-01-01'
        with mock.patch.object(w,'read_public_json',return_value=bad):
            with self.assertRaisesRegex(ValueError,'no verified compiled source'):w.fetch_snapshot(date(2026,12,22))
    def test_diagnostic_does_not_expose_response(self):
        self.assertEqual(w.source_error(ValueError('private response contents')),'schema_or_response_value_error')
        self.assertEqual(w.source_error(ValueError('source stale/future')),'source stale/future')
    def test_public_api_blob_wrapper(self):
        import json,base64
        encoded=base64.b64encode(json.dumps(fixture()).encode()).decode()
        wrapped={'encoding':'base64','content':encoded}
        self.assertEqual(w.unwrap_public_file(wrapped),fixture())
        with mock.patch.object(w,'read_public_json',return_value=wrapped) as read:
            self.assertEqual(w.unwrap_public_file({'sha':'a'*40,'encoding':'none'}),fixture())
            self.assertIn('/git/blobs/',read.call_args.args[0])
    def test_integral_json_float_quantities_are_normalized(self):
        x=fixture()
        for code in w.CODES:
            for row in x['data']['tr.'+code]['price'][0]['points']:
                if 'q' in row:row['q']=float(row['q'])
        self.assertEqual(w.summarize(x,date(2026,12,22)),self.sample())
    def test_fractional_and_boolean_quantities_remain_invalid(self):
        for bad in (1.5,True,0.0,-1.0):
            x=fixture()
            row=next(a for a in x['data']['tr.154']['price'][0]['points'] if a['v'] not in ('유찰','진행 중 공고'))
            row['q']=bad
            with self.assertRaises(ValueError):w.summarize(x,date(2026,12,22))
if __name__=='__main__':unittest.main()
