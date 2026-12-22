import copy
import os
import tempfile
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from samsung_hbm_share_photo import parse_table, differences, preview, render, URLS, VENDORS

PERIODS = ['2025Q3','2025Q4','2026Q1','2026Q2','2026Q3']
SERIES = {q:dict(zip(VENDORS,row)) for q,row in zip(PERIODS,[(56,23,21),(57,22,21),(58,21,21),(52,31,17),(44,35,21)])}
OLD = {'hbm_share_actuals':{'counterpoint|sales|2026Q2':{'values':dict(zip(VENDORS,(50,33,18)))}}}
# Test fixture transcribed from the Dec 11 provider-indexed table. Not a saved live HTTP response.
HTML = '<h2>HBM 시장 점유율 (매출 기준)</h2><table><tr><th>HBM (전체)</th>'+''.join('<th>'+q[:4]+'년 '+q[-1]+'분기</th>' for q in PERIODS)+'</tr>'+''.join('<tr><td>'+name+'</td>'+''.join('<td>'+str(SERIES[q][v])+'%</td>' for q in PERIODS)+'</tr>' for v,name in zip(VENDORS,('SK하이닉스','삼성전자','마이크론')))+'</table>'

class CounterpointPhotoTests(unittest.TestCase):
    def test_exact_table_and_revisions(self):
        self.assertEqual(parse_table(HTML), SERIES)
        self.assertEqual(parse_table(HTML.replace('HBM 시장 점유율 (매출 기준)','HBM Market Share (Revenue)').replace('HBM (전체)','HBM (Total)').replace('SK하이닉스','SK Hynix').replace('삼성전자','Samsung').replace('마이크론','Micron')), SERIES)
        result=differences(SERIES,OLD['hbm_share_actuals'])
        self.assertEqual(result['latest'],'2026Q3')
        self.assertTrue(result['new_latest'])
        self.assertEqual(result['revisions']['2026Q2']['after'],SERIES['2026Q2'])
        self.assertEqual([SERIES['2026Q3'][v]-SERIES['2026Q2'][v] for v in VENDORS],[-8,4,4])
        self.assertEqual([SERIES['2026Q3'][v]-SERIES['2025Q3'][v] for v in VENDORS],[-12,12,0])

    def test_wrong_scope_missing_and_stale_are_held(self):
        for body in (HTML.replace('매출 기준','비트 기준'),HTML.replace('HBM (전체)','DRAM (전체)'),HTML.replace('44%','4%'),HTML.replace('<td>44%</td>','<td>미공개</td>'),HTML.replace('2026년 2분기','2026년 1분기')):
            with self.assertRaises(ValueError): parse_table(body)
        with self.assertRaises(ValueError): differences(dict(list(SERIES.items())[:-1]),OLD['hbm_share_actuals'])

    def test_preview_never_acknowledges_and_fallback(self):
        before=copy.deepcopy(OLD)
        def fetch(url):
            if url==URLS[0]: raise TimeoutError('mock')
            return HTML
        with tempfile.TemporaryDirectory() as td:
            import os
            from samsung_hbm_share_photo import FONT,FONT_BOLD
            if not all(Path(p).exists() for p in (FONT,FONT_BOLD)):
                if os.getenv('GITHUB_WORKFLOW')=='Rubin HBM Telegram Watch': self.fail('font missing')
                self.skipTest('fonts missing')
            try:
                from PIL import Image
            except ImportError:
                if os.getenv('GITHUB_WORKFLOW')=='Rubin HBM Telegram Watch': raise
                self.skipTest('Pillow missing')
            report=preview(OLD,td,fetch)
            self.assertEqual(report['status'],'verified_preview_not_delivered')
            self.assertEqual(report['source'],URLS[1])
            self.assertEqual(OLD,before)
            path=Path(td)/'leadtime_report_samsung_hbm_share_preview.png'
            im=Image.open(path); self.assertEqual(im.width,1080); self.assertGreater(im.height,1400); im.verify()
            # Once all data are acknowledged by a real future sender, no preview is due.
            done={'hbm_share_actuals':{'counterpoint|sales|'+q:{'values':row} for q,row in SERIES.items()}}
            self.assertEqual(preview(done,td,lambda _:HTML)['status'],'verified_no_new_change')
            self.assertFalse(path.exists())
            self.assertEqual(preview(OLD,td,lambda _:'<html>Login</html>')['status'],'source_or_render_held')
            self.assertFalse(path.exists())

    def test_latest_panel_not_archived_panel(self):
        # Build a real archived table instead of relying on replacement of duplicate 21%.
        old_rows=[(56,23,21),(57,22,21),(58,21,21),(50,33,18)]
        archived='<h2>HBM 시장 점유율 (매출 기준)</h2><table><tr><th>시장 점유율</th>'+''.join('<th>'+q[:4]+'년 '+q[-1]+'분기</th>' for q in PERIODS[:-1])+'</tr>'
        archived+=''.join('<tr><td>'+name+'</td>'+''.join('<td>'+str(row[i])+'%</td>' for row in old_rows)+'</tr>' for i,name in enumerate(('SK하이닉스','삼성전자','마이크론')))+'</table>'
        self.assertEqual(parse_table(HTML+archived),SERIES)

    def test_revised_latest_not_new_and_language_conflict_held(self):
        old=copy.deepcopy(SERIES)
        old['2026Q3']={'skhynix':45,'samsung':34,'micron':21}
        state={'hbm_share_actuals':{'counterpoint|sales|'+q:{'values':v} for q,v in old.items()}}
        delta=differences(SERIES,state['hbm_share_actuals'])
        self.assertFalse(delta['new_latest'])
        self.assertIn('2026Q3',delta['revisions'])
        with tempfile.TemporaryDirectory() as td:
            other=HTML.replace('44%','45%').replace('35%','34%')
            report=preview(OLD,td,lambda url:HTML if url==URLS[0] else other)
            self.assertEqual(report['status'],'source_or_render_held')

    def test_verified_photo_candidate_only_promoted_after_ack(self):
        import hbm_delivery as d
        from samsung_hbm_share_photo import prepare_delivery, FONT, FONT_BOLD, PAGE_KIND
        if not all(Path(p).exists() for p in (FONT,FONT_BOLD)):
            if os.getenv('GITHUB_WORKFLOW')=='Rubin HBM Telegram Watch': self.fail('fonts missing')
            self.skipTest('fonts missing')
        try:
            from PIL import Image
        except ImportError:
            if os.getenv('GITHUB_WORKFLOW')=='Rubin HBM Telegram Watch': raise
            self.skipTest('Pillow missing')
        class Repo:
            def __init__(self,state): self.state=copy.deepcopy(state)
            def checkpoint(self,path,expected,desired):
                if self.state!=expected: raise RuntimeError('stale')
                self.state=copy.deepcopy(desired)
        before=copy.deepcopy(OLD)
        with tempfile.TemporaryDirectory() as td:
            report=preview(before,td,lambda _:HTML)
            candidate=copy.deepcopy(before)
            pages=prepare_delivery(report,before,candidate,td)
            self.assertEqual(pages[0]['kind'],PAGE_KIND)
            self.assertEqual(before,OLD)
            self.assertEqual(candidate['hbm_share_actuals']['counterpoint|sales|2026Q2']['revision_history'][0]['values'],OLD['hbm_share_actuals']['counterpoint|sales|2026Q2']['values'])
            path=d.ROUTES['samsung'][0]
            repo=Repo(before)
            send=Mock(return_value={'message_id':123,'chat':{'id':1234},'photo':[{'file_id':'test'}]})
            with patch.dict(os.environ,{'TELEGRAM_CHAT_ID':'1234'}),patch.object(d,'read_only_telegram',return_value={'id':1234}):
                receipt=d.transact(repo,path,before,candidate,'',send,photo_pages=pages)
            self.assertEqual(receipt['samsung_share_photo_message_ids'],[123])
            self.assertEqual(send.call_args.args[0],'sendPhoto')
            self.assertEqual(repo.state['hbm_share_actuals']['counterpoint|sales|2026Q3']['values'],SERIES['2026Q3'])
            self.assertNotIn('_delivery',repo.state)
            self.assertEqual(preview(repo.state,td,lambda _:HTML)['status'],'verified_no_new_change')
            # Missing photo ACK: retain old state; no automatic retry.
            repo=Repo(before)
            send=Mock(return_value={'message_id':124,'chat':{'id':1234}})
            with patch.dict(os.environ,{'TELEGRAM_CHAT_ID':'1234'}),patch.object(d,'read_only_telegram',return_value={'id':1234}):
                with self.assertRaisesRegex(RuntimeError,'delivery not acknowledged'):
                    d.transact(repo,path,before,candidate,'',send,photo_pages=pages)
                self.assertEqual(repo.state['hbm_share_actuals'],before['hbm_share_actuals'])
                self.assertEqual(repo.state['_delivery']['status'],'uncertain')
                with self.assertRaisesRegex(RuntimeError,'duplicate prevention'):
                    d.resume_one(repo,path,repo.state,send)
            self.assertEqual(send.call_count,1)
            # Username matches but numeric destination differs: hold.
            repo=Repo(before)
            send=Mock(return_value={'message_id':125,'chat':{'id':9999,'username':'example'},'photo':[{'file_id':'test'}]})
            with patch.dict(os.environ,{'TELEGRAM_CHAT_ID':'@example'}),patch.object(d,'read_only_telegram',return_value={'id':1234,'username':'example'}):
                with self.assertRaisesRegex(RuntimeError,'delivery not acknowledged'):
                    d.transact(repo,path,before,candidate,'',send,photo_pages=pages)
            self.assertEqual(repo.state['hbm_share_actuals'],before['hbm_share_actuals'])

    def test_failed_source_cannot_promote_rss_actual(self):
        from samsung_hbm_share_photo import prepare_delivery
        before=copy.deepcopy(OLD)
        candidate=copy.deepcopy(before)
        candidate['hbm_share_actuals']['counterpoint|sales|2026Q3']={'values':SERIES['2026Q3']}
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(prepare_delivery({'status':'source_or_render_held'},before,candidate,td),[])
        self.assertEqual(candidate['hbm_share_actuals'],before['hbm_share_actuals'])

if __name__=='__main__': unittest.main()
