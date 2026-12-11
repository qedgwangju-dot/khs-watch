"""Offline regression tests; Telegram calls and repository checkpoints are mocked."""
import copy, io, pathlib, sys, unittest
from unittest import mock
from PIL import Image
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'scripts'))
import korea_export_charts as c
import korea_export_photo_delivery as d

class MemoryJournal:
    def __init__(self):self.data={'version':1,'months':{}}
    def read(self):return copy.deepcopy(self.data),'sha'
    def put(self,k,r,prior):
        if self.data['months'].get(k)!=prior:raise ValueError('conflict')
        self.data['months'][k]=copy.deepcopy(r)

def sample():
    history={}
    for m,rows in {
        '2025-11':[(38959000,5966229),(60548025,2810396),(4593318,352912)],
        '2026-08':[(47103683,5063630),(98333682,3894535),(6943335,603644)],
        '2026-09':[(74964144,8932859),(115443701,5113123),(9448703,782261)],
        '2026-10':[(70924078,7597071),(147233652,6501480),(11174868,819226)],
        '2026-11':[(76792356,8048988),(140132891,5041397),(11787951,1072566)],
    }.items():
        usd=sum(a for a,b in rows);kg=sum(b for a,b in rows)
        history[m]={'month':m,'destination':'US','hs_codes':list(c.CODES),'export_usd':usd,'net_weight_kg':kg,
                    'average_usd_per_kg':usd/kg,'by_hs':{h:{'usd':a,'kg':b} for h,(a,b) in zip(c.CODES,rows)}}
    return {'kind':'official_us_month','month':'2026-11','history':history,'rate':1322.24,'rate_date':'2026-12-10',
            'notice':'MONTHLY NOTICE','import_month':'2026-10','reference':{'yoy_pct':54.8,'mom_pct':12.7,'unit_price_yoy_pct':0.8,'unit_price_mom_pct':-15.8}}

class ExportPhotoTests(unittest.TestCase):
    def test_november_exact_values_and_real_pngs(self):
        s=sample();row=c.check(s['history']['2026-11'],'2026-11');self.assertEqual(row['net_weight_kg'],14162951);self.assertEqual(row['export_usd'],228713198)
        self.assertEqual(row['by_hs']['850423']['kg']-s['history']['2026-10']['by_hs']['850423']['kg'],-1460083)
        pages=c.render(s);self.assertEqual(len(pages),2)
        for page in pages:
            with Image.open(io.BytesIO(page)) as im:self.assertEqual(im.width,1080);self.assertLess(im.height,3000);im.verify()
    def test_all_existing_event_types_and_missing_data(self):
        for kind in ('official_us_revision','official_us_format_upgrade','article_reference','kcs_access_blocker','kcs_connection_restored','followup'):
            s=sample();s['kind']=kind;s['before']=s['history']['2026-11']
            self.assertGreater(len(c.render(s)),0)
        s=sample();s['history']={'2026-11':s['history']['2026-11']};s['rate']=None
        self.assertEqual(len(c.render(s)),2)
        s['kind']='kcs_access_blocker';s['history']={};self.assertEqual(len(c.render(s)),1)
    def test_quality_gate_and_wrong_totals(self):
        with self.assertRaises(ValueError):c.Page('제목','부제').finish(1)
        s=sample();s['history']['2026-11']['export_usd']+=1
        with self.assertRaises(ValueError):c.render(s)
    def test_partition_preserves_other_alerts(self):
        self.assertEqual(d.partition('US GRID\n\nMONTHLY NOTICE\n\nOTHER',[sample()]),'US GRID\n\n\n\nOTHER')
        with self.assertRaises(ValueError):d.partition('OTHER',[sample()])
    def test_no_replay_after_ack_and_state_failure(self):
        j=MemoryJournal();send=mock.Mock(side_effect=[11,12])
        kw=dict(resolve=lambda *_:42,send=send,renderer=lambda _: [b'1',b'2'])
        for _ in range(2):self.assertEqual(d.deliver(sample(),'token','@test',j,**kw)['message_ids'],[11,12])
        self.assertEqual(send.call_count,2)
    def test_ambiguous_second_page_never_repeats(self):
        j=MemoryJournal();send=mock.Mock(side_effect=[11,TimeoutError()])
        kw=dict(resolve=lambda *_:42,send=send,renderer=lambda _: [b'1',b'2'])
        with self.assertRaises(TimeoutError):d.deliver(sample(),'token','@test',j,**kw)
        with self.assertRaises(ValueError):d.deliver(sample(),'token','@test',j,**kw)
        self.assertEqual(send.call_count,2)
    def test_explicit_rejection_retries_only_unsent_page(self):
        j=MemoryJournal();send=mock.Mock(side_effect=[11,d.ExplicitRejection(),12])
        kw=dict(resolve=lambda *_:42,send=send,renderer=lambda _: [b'1',b'2'])
        with self.assertRaises(d.ExplicitRejection):d.deliver(sample(),'token','@test',j,**kw)
        s=sample();s['rate']=1500
        self.assertEqual(d.deliver(s,'token','@test',j,**kw)['message_ids'],[11,12])
        self.assertEqual(send.call_count,3)
    def test_checkpoint_failure_no_send(self):
        j=MemoryJournal();send=mock.Mock()
        with mock.patch.object(j,'put',side_effect=ValueError):
            with self.assertRaises(ValueError):d.deliver(sample(),'token','@test',j,resolve=lambda *_:42,send=send,renderer=lambda _:[b'1'])
        send.assert_not_called()
    def test_revision_has_separate_identity(self):
        a=sample();b=copy.deepcopy(a);b['kind']='official_us_revision';b['before']=a['history']['2026-11']
        self.assertNotEqual(d.event_key(a),d.event_key(b))
    def test_wrong_recipient_in_api_response_is_not_acknowledged(self):
        with mock.patch('us_transformer_import_photo.request_json',return_value={'ok':True,'result':{'chat':{'id':43},'message_id':1,'photo':[{}]}}):
            with self.assertRaises(ValueError):d.send_photo('token',42,b'image','caption')

if __name__=='__main__':unittest.main()
