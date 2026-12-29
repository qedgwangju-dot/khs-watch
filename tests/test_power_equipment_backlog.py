import copy,io,pathlib,tempfile,unittest
from unittest.mock import Mock
from PIL import Image
import power_equipment_backlog as w

def table(rows,unit,period):
    import html
    return '<P>(기준일 : '+period+'.30) (단위 : '+unit+')</P><TABLE>'+''.join('<TR>'+''.join('<TD>'+html.escape(str(c))+'</TD>' for c in r)+'</TR>' for r in rows)+'</TABLE>'
def meta(period='2026.09',n='20261113001360'):return {'period':period,'receipt':n,'filing_date':n[:8],'source':w.src(n)}
HY=[['사업부문','지배회사 및 주요종속회사','품목','전기말 수주잔 (2025.12.31)','당기 수주액','당기 매출액','당기말 수주잔 (2026.9.30)','비고'],['중공업','효성중공업','변압기, 차단기, 전동기 등','14,885,311','14,936,901','4,170,631','25,415,999','환율 적용'],['건설','효성중공업','아파트','5,518,255','471,929','976,642','5,013,542','-']]
HD=[['구 분','품 목','수주일자','수주총액','기납품액','수주잔고'],['전기전자부문','변압기, 고압차단기, 회전기','2026.09.30 까지','15,030,936','3,358,176','11,672,760']]
LS=[['사업부문','품목','수주일자','납기','이월 수주잔액','당기 수주금액','기납품액','수주잔고'],['전력','T&D','~26.12','26.01~','-','48,902','-','44,431','-','23,926','-','69,407'],['철도','~26.12','26.01~','-','1,153','-','204','-','488','-','869'],['자동화','~26.12','26.01~','-','99','-','242','-','187','-','154'],['합 계','-','50,154','-','44,877','-','24,601','-','70,430']]
def sample():
    comps={}
    for stock,rows,unit in [('298040',HY,'백만원'),('267260',HD,'백만원'),('010120',LS,'억원')]:
        f=w.parse_document(stock,meta(),table(rows,unit,'2026.09'));comps[stock]={'current':f,'previous':None}
    comps['298040']['current']['net_reference']=copy.deepcopy(w.Q3_NET)
    comps['010120']['current']['products']=copy.deepcopy(w.Q3_IR)
    comps['010120']['previous']={'period':'2026.06','stock':'010120','backlog':69998,'scope':w.SCOPE['010120'],'receipt':'20260814000000','source':'https://www.ls-electric.com/ko/company/invest/ir/','filing_date':'20260814'}
    return {'companies':comps}
class Journal:
    def __init__(self):self.data={'months':{}}
    def read(self):return copy.deepcopy(self.data),'sha'
    def put(self,k,r,prior):
        if self.data['months'].get(k)!=prior:raise ValueError('conflict')
        self.data['months'][k]=copy.deepcopy(r)
class Rejected(Exception):pass
class Tests(unittest.TestCase):
    def test_actual_table_shapes(self):
        s=sample()['companies'];self.assertAlmostEqual(s['298040']['current']['backlog'],254159.99);self.assertAlmostEqual(s['267260']['current']['backlog'],116727.60);self.assertEqual(s['010120']['current']['backlog'],70430);self.assertEqual(s['010120']['current']['td_backlog'],69407)
    def test_period_scope_and_total_guards(self):
        with self.assertRaises(ValueError):w.parse_document('298040',meta('2026.06'),table(HY,'백만원','2026.09'))
        bad=copy.deepcopy(LS);bad[-1][-1]='70,431';bad[-1][3]='44,900'
        with self.assertRaises(ValueError):w.parse_document('010120',meta(),table(bad,'억원','2026.09'))
        with self.assertRaises(ValueError):w.parse_document('267260',meta(),table(HD,'억원','2026.09'))
    def test_render_png(self):
        with Image.open(io.BytesIO(w.render(sample()))) as im:self.assertEqual(im.width,1080);im.verify()
    def test_dedup_and_correction(self):
        s=sample();j=Journal();send=Mock(side_effect=[12,13])
        with tempfile.TemporaryDirectory() as p:
            args=(j,'token','@test',lambda *_:42,send,Rejected,pathlib.Path(p));self.assertEqual(w.deliver(s,*args),'confirmed');self.assertEqual(w.deliver(s,*args),'no_material_change');c=copy.deepcopy(s);c['companies']['010120']['current']['backlog']+=1;self.assertEqual(w.deliver(c,*args),'confirmed');self.assertEqual(send.call_count,2)
    def test_ambiguous_blocks_retry(self):
        s=sample();j=Journal();send=Mock(side_effect=TimeoutError())
        with tempfile.TemporaryDirectory() as p:
            args=(j,'token','@test',lambda *_:42,send,Rejected,pathlib.Path(p))
            with self.assertRaises(TimeoutError):w.deliver(s,*args)
            with self.assertRaises(ValueError):w.deliver(s,*args)
            self.assertEqual(send.call_count,1)
    def test_explicit_rejection_retry(self):
        j=Journal();send=Mock(side_effect=[Rejected(),15]);s=sample()
        with tempfile.TemporaryDirectory() as p:
            args=(j,'token','@test',lambda *_:42,send,Rejected,pathlib.Path(p))
            with self.assertRaises(Rejected):w.deliver(s,*args)
            self.assertEqual(w.deliver(s,*args),'confirmed');self.assertEqual(send.call_count,2)
if __name__=='__main__':unittest.main()
