"""Offline replay of the new run 995 headline-translation failure."""
import base64
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import war_peace_reconstruction_watch_integrity as stage
import war_peace_reconstruction_watch_two_color as presentation
import war_peace_reconstruction_watch_evidence as evidence


class Run995HeadlineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).parent / 'test_fixtures/war_run995_headlines_46644098793.json'
        cls.fixture = json.loads(path.read_text(encoding='utf-8'))
        snapshot, proof = cls.fixture['semantic_snapshot'], cls.fixture['semantic_proof']
        raw_alert = base64.b64decode(snapshot['alert_utf8_base64'])
        raw_evidence = base64.b64decode(snapshot['evidence_utf8_base64'])
        assert hashlib.sha256(raw_alert).hexdigest() == proof['alert_sha256']
        assert hashlib.sha256(raw_evidence).hexdigest() == proof['evidence_sha256']
        cls.saved = json.loads(raw_evidence)

    def test_original_run_failing_headlines_and_delivery_gate(self):
        saved = self.saved
        rows = copy.deepcopy(saved['articles'])
        at = dt.datetime.fromisoformat(saved['queried_at_kst'])
        statuses = saved['market_source_status']
        with patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')), \
                patch.object(stage.body_parallel, '_safe_enrich'), \
                patch.object(stage.watch, 'load_state', return_value={'seen': [], 'source_aliases': {}}), \
                patch.object(stage.watch, 'market_source_status', statuses, create=True):
            semantic = stage.build_alert(rows, saved['markets'], at)
        self.assertIn('러시아의 낮 시간대 공격으로 우크라이나 수도 키예프에서 4명이 사망했다.', semantic)
        self.assertIn('이스라엘 정착민, 팔레스타인 마을 공격 과정에서 교회를 표적으로 삼아', semantic)
        self.assertNotIn('러시아의 주간 공격', semantic)
        self.assertNotIn('마을 공격 위해 교회', semantic)
        self.assertIn('팔레스타인 주간:', semantic)
        receipt = evidence.alert_receipt(rows, saved['markets'], at, semantic, statuses)
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            with patch.object(stage.watch, 'OUT', folder), \
                    patch.object(stage.watch, 'ALERT', folder / 'alert.txt'), \
                    patch.object(stage.watch, 'AUDIT', folder / 'evidence.json'), \
                    patch.object(stage.watch, 'PENDING', folder / 'pending.json'), \
                    patch.object(stage.watch, 'STATE', folder / 'state.json'), \
                    patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')):
                stage.watch.STATE.write_text('{"seen": [], "source_aliases": {}}', encoding='utf-8')
                for corrected, wrong in (
                        ('낮 시간대 공격', '주간 공격'),
                        ('마을 공격 과정에서 교회를', '마을 공격 위해 교회를')):
                    tampered = semantic.replace(corrected, wrong)
                    bad_receipt = evidence.alert_receipt(rows, saved['markets'], at, tampered, statuses)
                    stage.watch.ALERT.write_text(tampered, encoding='utf-8')
                    stage.watch.AUDIT.write_text(json.dumps(bad_receipt, ensure_ascii=False), encoding='utf-8')
                    ids = [row['id'] for row in bad_receipt['articles'] if row.get('rendered')]
                    stage.watch.PENDING.write_text(json.dumps({'ids': ids}), encoding='utf-8')
                    with self.assertRaisesRegex(RuntimeError, 'rendered headline differs'):
                        stage.verify_alert()
                stage.watch.ALERT.write_text(semantic, encoding='utf-8')
                stage.watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                ids = [row['id'] for row in receipt['articles'] if row.get('rendered')]
                stage.watch.PENDING.write_text(json.dumps({'ids': ids}), encoding='utf-8')
                presenter = presentation.Presenter(stage)
                presenter.verify_alert()
                presenter.verify_alert()
                final = stage.watch.ALERT.read_text(encoding='utf-8')
                projected = json.loads(stage.watch.AUDIT.read_text(encoding='utf-8'))
        self.assertIn('낮 시간대 공격', final)
        self.assertIn('마을 공격 과정에서 교회', final)
        self.assertEqual([r['id'] for r in projected['articles'] if r.get('rendered')],
                         [r['id'] for r in saved['articles'] if r.get('rendered')])

    def test_modified_source_is_not_overtranslated(self):
        rows = self.saved['articles']
        modified = dict(rows[1], title_original=rows[1]['title_original'] + ' to attack residents')
        self.assertIsNone(stage._headline_translation_correction(modified))
        self.assertIsNone(stage._headline_translation_correction(rows[2]))
        weekly = dict(rows[0], title_original='Weekly attack report about daytime strikes')
        self.assertIsNone(stage._headline_translation_correction(weekly))
        variant = dict(rows[0], title_original=rows[0]['title_original'] + ' on Tuesday')
        self.assertIn('낮 시간대 공격', stage._headline_translation_correction(variant))
        churches = dict(rows[1], title_original='Settlers target churches in attacks on villages')
        self.assertIn('공격 과정에서 교회', stage._headline_translation_correction(churches))
        goal = dict(churches, title_original=churches['title_original'] + ' to attack residents')
        self.assertIsNone(stage._headline_translation_correction(goal))


if __name__ == '__main__':
    unittest.main(verbosity=2)
