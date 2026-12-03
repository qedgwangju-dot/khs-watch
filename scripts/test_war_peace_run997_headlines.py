"""Offline replay of run 997's untranslated negotiator-removal headline."""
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

ORIGINAL = 'Over 30 US congressmen call for Witkoff to be removed from Ukraine peace talks'
KOREAN = '미국 의원 30명 넘게, 위트코프를 우크라이나 평화협상에서 배제할 것 촉구'


class Run997HeadlineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).parent / 'test_fixtures/war_run997_headlines_47112387010.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        snapshot, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        raw_alert = base64.b64decode(snapshot['alert_utf8_base64'])
        raw_evidence = base64.b64decode(snapshot['evidence_utf8_base64'])
        assert hashlib.sha256(raw_alert).hexdigest() == proof['alert_sha256']
        assert hashlib.sha256(raw_evidence).hexdigest() == proof['evidence_sha256']
        assert ORIGINAL in raw_alert.decode('utf-8')
        cls.saved = json.loads(raw_evidence)

    def test_saved_run_renders_korean_without_claiming_talks_resumed(self):
        rows = copy.deepcopy(self.saved['articles'])
        at = dt.datetime.fromisoformat(self.saved['queried_at_kst'])
        statuses = self.saved['market_source_status']
        with patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')), \
                patch.object(stage.body_parallel, '_safe_enrich'), \
                patch.object(stage.watch, 'load_state', return_value={'seen': [], 'source_aliases': {}}), \
                patch.object(stage.watch, 'market_source_status', statuses, create=True):
            semantic = stage.build_alert(rows, self.saved['markets'], at)
        self.assertIn(KOREAN, semantic)
        self.assertNotIn(ORIGINAL, semantic)
        self.assertNotIn('협상 재개', KOREAN)
        first_block = semantic.split('UNRWA 수장', 1)[1].split('\n\n', 1)[0]
        self.assertIn('공격 위험 우려·직원 해고', first_block)
        self.assertNotIn(' · 확전 · ', first_block)
        receipt = evidence.alert_receipt(rows, self.saved['markets'], at, semantic, statuses)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch.object(stage.watch, 'OUT', folder), \
                    patch.object(stage.watch, 'ALERT', folder / 'alert.txt'), \
                    patch.object(stage.watch, 'AUDIT', folder / 'evidence.json'), \
                    patch.object(stage.watch, 'PENDING', folder / 'pending.json'), \
                    patch.object(stage.watch, 'STATE', folder / 'state.json'), \
                    patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')):
                stage.watch.STATE.write_text('{"seen": [], "source_aliases": {}}', encoding='utf-8')
                tampered = semantic.replace(KOREAN, ORIGINAL)
                bad_receipt = evidence.alert_receipt(rows, self.saved['markets'], at, tampered, statuses)
                stage.watch.ALERT.write_text(tampered, encoding='utf-8')
                stage.watch.AUDIT.write_text(json.dumps(bad_receipt, ensure_ascii=False), encoding='utf-8')
                bad_ids = [row['id'] for row in bad_receipt['articles'] if row.get('rendered')]
                stage.watch.PENDING.write_text(json.dumps({'ids': bad_ids}), encoding='utf-8')
                with self.assertRaisesRegex(RuntimeError, 'rendered headline differs'):
                    stage.verify_alert()
                false_escalation = semantic.replace('공격 위험 우려·직원 해고', '확전')
                bad_receipt = evidence.alert_receipt(rows, self.saved['markets'], at, false_escalation, statuses)
                stage.watch.ALERT.write_text(false_escalation, encoding='utf-8')
                stage.watch.AUDIT.write_text(json.dumps(bad_receipt, ensure_ascii=False), encoding='utf-8')
                with self.assertRaisesRegex(RuntimeError, 'staff dismissal risk rendered as attack escalation'):
                    stage.verify_alert()
                stage.watch.ALERT.write_text(semantic, encoding='utf-8')
                stage.watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                ids = [row['id'] for row in receipt['articles'] if row.get('rendered')]
                stage.watch.PENDING.write_text(json.dumps({'ids': ids}), encoding='utf-8')
                presenter = presentation.Presenter(stage)
                presenter.verify_alert()
                final = stage.watch.ALERT.read_text(encoding='utf-8')
                projected = json.loads(stage.watch.AUDIT.read_text(encoding='utf-8'))
        self.assertIn(KOREAN, final)
        self.assertNotIn(ORIGINAL, final)
        self.assertIn('공격 위험 우려·직원 해고', final)
        self.assertEqual([r['id'] for r in projected['articles'] if r.get('rendered')],
                         [r['id'] for r in self.saved['articles'] if r.get('rendered')])

    def test_only_matching_appeal_has_deterministic_translation(self):
        row = next(row for row in self.saved['articles'] if row['title_original'] == ORIGINAL)
        variant = dict(row, title_original=ORIGINAL.replace('30 US', '42 U.S.'))
        self.assertIn('42명 넘게', stage._headline_translation_correction(variant))
        additional = dict(row, title_original=ORIGINAL + ' after a ceasefire was signed')
        self.assertIsNone(stage._headline_translation_correction(additional))
        denied = dict(row, title_original=ORIGINAL.replace('call for', 'do not call for'))
        self.assertIsNone(stage._headline_translation_correction(denied))

    def test_staff_risk_rule_does_not_hide_an_added_attack(self):
        row = next(row for row in self.saved['articles'] if row['source'] == 'Al Jazeera')
        self.assertTrue(stage._unrwa_staff_dismissal_attack_risk(row))
        variant = dict(row, title_original=row['title_original'].replace('70 Gaza', '71 Gaza'))
        self.assertTrue(stage._unrwa_staff_dismissal_attack_risk(variant))
        actual_attack = dict(row, title_original=row['title_original'] + ' after a new strike killed workers')
        self.assertFalse(stage._unrwa_staff_dismissal_attack_risk(actual_attack))


if __name__ == '__main__':
    unittest.main(verbosity=2)
