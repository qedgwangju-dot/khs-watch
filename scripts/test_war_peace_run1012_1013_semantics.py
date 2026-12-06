"""Offline replay of retained semantic inputs from natural runs 1012 and 1013."""
import base64
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import war_peace_reconstruction_watch_integrity as stage
import war_peace_reconstruction_watch_two_color as presentation


def saved(number, run_id):
    path = Path(__file__).parent / f'test_fixtures/war_run{number}_saved_semantic_{run_id}.json'
    saved_input = json.loads(path.read_text(encoding='utf-8'))
    proof, snapshot = saved_input['semantic_proof'], saved_input['semantic_snapshot']
    alert = base64.b64decode(snapshot['alert_utf8_base64'], validate=True)
    evidence = base64.b64decode(snapshot['evidence_utf8_base64'], validate=True)
    assert hashlib.sha256(alert).hexdigest() == proof['alert_sha256']
    assert hashlib.sha256(evidence).hexdigest() == proof['evidence_sha256']
    return alert, json.loads(evidence), proof, snapshot


class Run1012And1013Semantics(unittest.TestCase):
    def project(self, number, run_id):
        alert, evidence, proof, snapshot = saved(number, run_id)
        with patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')):
            text, result = presentation.project(stage, alert.decode('utf-8'),
                                                copy.deepcopy(evidence), proof, snapshot)
        return text, result

    def test_negated_sign_does_not_become_diplomatic_contact(self):
        text, result = self.project(1012, 47527193390)
        row = next(r for r in result['articles'] if r['id'] == 'a99f4cfdfd55ae0b62bf')
        self.assertIsNone(row['classification_color'])
        self.assertEqual(row['display_section'], 'context_reference')
        block = next(b for b in text.split('\n\n') if '8066198' in b)
        self.assertIn('영국 대사', block)
        self.assertIn('징후를 아직 보지 못했다', block)
        self.assertNotIn('외교 접촉 보도', block)
        self.assertNotIn('🟢', block)

    def test_reported_attack_keeps_action_but_not_unsupported_escalation(self):
        text, result = self.project(1012, 47527193390)
        row = next(r for r in result['articles'] if r['id'] == 'b26c24fe42a289cfe272')
        self.assertEqual(row['classification_color'], 'red')
        block = next(b for b in text.split('\n\n') if '8066197' in b)
        self.assertIn('러시아', block)
        self.assertIn('에너지 노동자 공격', block)
        self.assertNotIn(' · 확전 · ', block)

    def test_identity_interview_is_neutral_and_does_not_invent_hormuz(self):
        text, result = self.project(1013, 47572139082)
        row = next(r for r in result['articles'] if r['id'] == '23a878001dcdd7f535f5')
        self.assertIsNone(row['classification_color'])
        self.assertEqual(row['display_section'], 'context_reference')
        block = next(b for b in text.split('\n\n') if 'irans-national-identity' in b)
        self.assertIn('국가 정체성', block)
        self.assertNotIn('호르무즈', block)
        self.assertNotIn('🔴', block)

    def test_guard_does_not_suppress_a_separate_attack(self):
        for number, rid, article_id in [(1012, 47527193390, 'a99f4cfdfd55ae0b62bf'),
                                        (1013, 47572139082, '23a878001dcdd7f535f5')]:
            _, evidence, _, _ = saved(number, rid)
            row = copy.deepcopy(next(r for r in evidence['articles'] if r['id'] == article_id))
            row['title_original'] += ' — Russians attacked with missiles'
            self.assertEqual(presentation.direction(stage, row), 'red')

    def test_positive_talk_sign_does_not_match_negated_guard(self):
        _, evidence, _, _ = saved(1012, 47527193390)
        row = copy.deepcopy(next(r for r in evidence['articles'] if r['id'] == 'a99f4cfdfd55ae0b62bf'))
        row['title_original'] = 'UK sees serious signs Russia wants peace talks – UK ambassador to Ukraine'
        self.assertFalse(presentation._negated_russian_talks_sign(stage, row))

    def test_final_gate_rechecks_original_selected_sources(self):
        for number, rid in [(1012, 47527193390), (1013, 47572139082)]:
            alert, evidence, _, snapshot = saved(number, rid)
            expected = [r['id'] for r in evidence['articles'] if r.get('rendered')]
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                with patch.object(stage.watch, 'OUT', folder), \
                     patch.object(stage.watch, 'ALERT', folder / 'alert.txt'), \
                     patch.object(stage.watch, 'AUDIT', folder / 'evidence.json'), \
                     patch.object(stage.watch, 'PENDING', folder / 'pending.json'), \
                     patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')):
                    stage.watch.ALERT.write_bytes(alert)
                    stage.watch.AUDIT.write_bytes(base64.b64decode(snapshot['evidence_utf8_base64']))
                    stage.watch.PENDING.write_text(json.dumps({'ids': expected}), encoding='utf-8')
                    presentation.Presenter(stage).verify_alert()
                    result = json.loads(stage.watch.AUDIT.read_text(encoding='utf-8'))
                    self.assertEqual([r['id'] for r in result['articles'] if r.get('rendered')], expected)


if __name__ == '__main__':
    unittest.main(verbosity=2)
