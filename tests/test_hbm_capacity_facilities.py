"""Facility-specific HBM evidence and duplicate guards; offline fixtures."""
import copy
import sys
import unittest
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import hbm_memory_axes as a

NOW=datetime(2026,12,22,21,0,tzinfo=ZoneInfo('Asia/Seoul'))
SK={'title':'SK하이닉스 청주 P&T6 조기 가동 HBM4',
    'direct_link':a.CAPACITY_RECOVERY[0][3][0],
    'published_at_kst':'2026-12-21T07:00:00+09:00'}
SA={'title':'삼성전자 HBM4E 생산라인 증설',
    'direct_link':a.CAPACITY_RECOVERY[1][3][0],
    'published_at_kst':'2026-12-21T17:51:00+09:00'}
SK_BODY=('SK하이닉스가 청주 P&T6에서 HBM4 패키징을 시작했다. '
         '당초 내년 1분기 가동을 예상했다. '
         'SK하이닉스 관계자는 P&T6 가동 여부에 대해 현재 가동 중인 게 맞다고 답했다. '
         'M15X에서 생산된 D램을 이용한다. P&T7도 구축하고 있다.')
SA_BODY=('삼성전자는 내년 HBM4E용 D램 라인 구축에 20조원 이상을 투자할 전망이다. '
         '평택 P4와 P5에 월 11만~12만 장의 1c D램 라인을 새로 구축할 계획이다. '
         'P3의 범용 D램 라인 중 월 3만~4만 장을 전환한다. '
         '이를 통해 최대 월 16만 장을 확보한다. '
         '전체 D램 생산능력(월 75만 장)의 일부다.')


class FacilityTests(unittest.TestCase):
    def test_hynix_actual_not_future_or_other_facility(self):
        rows=a.parse_capacity_facilities(SK,SK_BODY)
        self.assertEqual(len(rows),1)
        r=rows[0]
        self.assertEqual(r['key'],'hbm_packaging_site|skhynix|PT6')
        self.assertEqual(r['value']['stage'],'in_operation')
        self.assertEqual(r['value']['product'],'HBM4')
        self.assertEqual(r['reference']['prior_expected_quarter'],'2027Q1')
        self.assertTrue(r['reference']['company_quote_in_press'])
        self.assertTrue(r['reference']['pt7_context'])
        self.assertEqual(r['evidence'],'reported')
        planned=a.parse_capacity_facilities(SK,'SK하이닉스 P&T6 HBM4 패키징 가동 예정.')
        self.assertEqual(planned[0]['value']['stage'],'planned')
        self.assertFalse(a.parse_capacity_facilities(SK,'HBM4 P&T6 가동 전망만 논의.'))
        self.assertNotIn('wspm',r['value'])
        self.assertTrue(a.capacity_axis_text('SK하이닉스 P&T6에서 HBM4 조기 가동'))
        self.assertFalse(a.parse_capacity_facilities(SK,'P&T6와 P&T7의 HBM 가동을 시작했다.'))

    def test_samsung_new_vs_conversion(self):
        r=a.parse_capacity_facilities(SA,SA_BODY)[0]
        self.assertEqual(r['key'],'hbm_dram_capacity|samsung|HBM4E|2027')
        self.assertEqual(r['value']['new_wspm'],[110000,120000])
        self.assertEqual(r['value']['converted_wspm'],[30000,40000])
        self.assertEqual(r['value']['total_wspm'],[140000,160000])
        self.assertEqual(r['value']['capex_floor_krw_trillion'],20)
        self.assertEqual(r['value']['stage'],'reported_plan')
        self.assertEqual(r['reference']['company_dram_wspm'],750000)
        self.assertFalse(a.parse_capacity_facilities(SA,SA_BODY.replace('16만','17만')))
        self.assertFalse(a.parse_capacity_facilities(SA,SA_BODY.replace('3만~4만','')))
        self.assertFalse(a.parse_capacity_facilities(SA,'HBM4E 월 16만 장, 20조원 이상 투자'))
        self.assertFalse(a.parse_capacity_facilities(dict(SA,direct_link='https://example.com/x'),SA_BODY))

    def test_no_duplicate_republish_and_delayed_recovery(self):
        r=a.parse_capacity_facilities(SA,SA_BODY)[0]
        first=a.update_state({},[r],NOW)
        self.assertIn(r['key'],first['pending'])
        self.assertNotIn(r['key'],first['last_notified'])
        first['last_notified'][r['key']]=copy.deepcopy(r)
        first['pending'].clear()
        second=a.update_state(first,[dict(r,source_url=a.CAPACITY_RECOVERY[1][3][1])],NOW)
        self.assertNotIn(r['key'],second['pending'])
        overdue=a.update_state({},[r],NOW.replace(year=2027,month=1,day=22))
        self.assertIn(r['key'],overdue['pending'])
        text=a.render({'record':r,'old':None,'reasons':['새 비교 가능한 상태']})
        self.assertIn('140,000~160,000장',text)
        self.assertIn('20조원 이상',text)
        self.assertIn('공식 미확정',text)
        self.assertIn('21.3%',text)

    def test_stale_plan_does_not_downgrade_actual_site(self):
        r=a.parse_capacity_facilities(SK,SK_BODY)[0]
        prior=a.update_state({},[r],NOW)
        prior['last_notified'][r['key']]=copy.deepcopy(r)
        prior['pending'].clear()
        plan=copy.deepcopy(r)
        plan['as_of']='2026-12-22'
        plan['value']['stage']='planned'
        after=a.update_state(prior,[plan],NOW)
        self.assertEqual(after['latest'][r['key']]['value']['stage'],'in_operation')
        self.assertNotIn(r['key'],after['pending'])

    def test_source_failure_does_not_create_facts(self):
        class Failed:
            def fetch(self,*args,**kwargs): raise TimeoutError()
        rows,gaps,verified=a.recover_capacity_sources(Failed(),{})
        self.assertEqual(rows,[])
        self.assertEqual(verified,set())
        self.assertEqual(len(gaps),4)

if __name__=='__main__':
    unittest.main()
