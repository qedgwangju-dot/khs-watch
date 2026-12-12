import copy
import tempfile
import unittest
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

if __name__=='__main__': unittest.main()
