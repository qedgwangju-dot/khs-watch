"""Offline replay of the retained semantic input from natural run 1007."""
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


class Run1007Uncertainty(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).parent / 'test_fixtures/war_run1007_saved_semantic_47450062821.json'
        saved = json.loads(path.read_text(encoding='utf-8'))
        cls.proof, cls.snapshot = saved['semantic_proof'], saved['semantic_snapshot']
        cls.alert = base64.b64decode(cls.snapshot['alert_utf8_base64'])
        evidence = base64.b64decode(cls.snapshot['evidence_utf8_base64'])
        assert hashlib.sha256(cls.alert).hexdigest() == cls.proof['alert_sha256']
        assert hashlib.sha256(evidence).hexdigest() == cls.proof['evidence_sha256']
        cls.evidence = json.loads(evidence)

    def project(self):
        with patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')):
            return presentation.project(stage, self.alert.decode('utf-8'),
                                        copy.deepcopy(self.evidence), self.proof, self.snapshot)

    def test_unexplained_crash_is_not_classified_as_an_attack(self):
        text, evidence = self.project()
        row = next(r for r in evidence['articles'] if r['id'] == '4251476525cd5d706973')
        self.assertIsNone(row['classification_color'])
        self.assertEqual(row['display_section'], 'context_reference')
        block = next(b for b in text.split('\n\n') if 'F-16' in b)
        self.assertIn('이란·호르무즈', block)
        self.assertIn('원인 조사 중', block)
        self.assertNotIn(' · 확전 · ', block)
        self.assertNotIn('🔴', block)

    def test_pre_talk_coordination_names_actual_participants(self):
        text, evidence = self.project()
        row = next(r for r in evidence['articles'] if r['id'] == '95cb3bfec2c4e4696221')
        self.assertEqual(row['classification_color'], 'green')
        block = next(b for b in text.split('\n\n') if '입장을 조율했습니다' in b)
        self.assertIn('유럽·우크라이나·미국 · 대러 평화회담 사전 조율', block)
        self.assertNotIn('우크라이나·러시아 · 외교 접촉 보도', block)
        self.assertIn('대러 회담 사전 조율', block)
        altered = dict(row, title_original=row['title_original'] + ' · missile attack')
        self.assertFalse(presentation._europe_ukraine_us_coordination_before_russia_talks(stage, altered))
        self.assertFalse(presentation._europe_ukraine_us_coordination_before_russia_talks(
            stage, dict(row, body_verified=False)))

    def test_possible_summit_absence_is_not_reported_as_confirmed(self):
        text, evidence = self.project()
        row = next(r for r in evidence['articles'] if r['id'] == '949f4b27090871bf2a9d')
        self.assertIsNone(row['classification_color'])
        self.assertEqual(row['display_section'], 'context_reference')
        block = next(b for b in text.split('\n\n') if '푸틴 G20' in b)
        self.assertIn('정상회담 전망', block)
        self.assertIn('불참 가능성', block)
        self.assertIn('성사 여부 미확인', block)
        self.assertIn('안 올 듯', block)
        self.assertNotIn('🔴', block)

    def test_crash_control_keeps_confirmed_shootdown_red(self):
        row = copy.deepcopy(next(r for r in self.evidence['articles']
                                 if r['id'] == '4251476525cd5d706973'))
        row['title_original'] += ' · 이란군 미사일 공격으로 격추'
        row['title_ko'] = row['title_original']
        self.assertFalse(presentation._unattributed_aircraft_crash(stage, row))
        self.assertEqual(presentation.direction(stage, row), 'red')

    def test_crash_rule_requires_verified_cause_and_geography(self):
        row = copy.deepcopy(next(r for r in self.evidence['articles']
                                 if r['id'] == '4251476525cd5d706973'))
        self.assertFalse(presentation._unattributed_aircraft_crash(stage, dict(row, body_verified=False)))
        self.assertFalse(presentation._unattributed_aircraft_crash(
            stage, dict(row, description=row['description'].replace('호르무즈', '다른 해협'))))

    def test_summit_control_keeps_confirmed_cancellation_red(self):
        row = copy.deepcopy(next(r for r in self.evidence['articles']
                                 if r['id'] == '949f4b27090871bf2a9d'))
        row['title_original'] = '미중러 정상회담 공식 취소·불발 확정'
        row['title_ko'] = row['title_original']
        self.assertFalse(presentation._conditional_g20_summit_outlook(stage, row))
        self.assertEqual(presentation.direction(stage, row), 'red')

    def test_later_g20_meeting_outlook_is_not_actual_contact(self):
        path = Path(__file__).parent / 'test_fixtures/war_run1008_saved_semantic_47480423612.json'
        saved = json.loads(path.read_text(encoding='utf-8'))
        proof, snapshot = saved['semantic_proof'], saved['semantic_snapshot']
        alert = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence).hexdigest(), proof['evidence_sha256'])
        text, result = presentation.project(stage, alert.decode('utf-8'), json.loads(evidence), proof, snapshot)
        row = next(r for r in result['articles'] if r['id'] == 'd99f3844ac866b7dd1b1')
        self.assertIsNone(row['classification_color'])
        self.assertEqual(row['display_section'], 'context_reference')
        self.assertIn('G20 대표단·미중 정상회담 전망', text)
        self.assertIn('회담 전망·성사 미확인', text)
        self.assertNotIn(' · 외교 접촉 보도 · ', text)
        altered = dict(row, title_original=row['title_original'] + ' · 미사일 공격 감행')
        self.assertFalse(presentation._g20_bilateral_meeting_outlook(stage, altered))
        self.assertEqual(presentation.direction(stage, altered), 'red')
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch.object(stage.watch, 'OUT', folder), \
                    patch.object(stage.watch, 'ALERT', folder / 'alert.txt'), \
                    patch.object(stage.watch, 'AUDIT', folder / 'evidence.json'), \
                    patch.object(stage.watch, 'PENDING', folder / 'pending.json'), \
                    patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')):
                stage.watch.ALERT.write_bytes(alert)
                stage.watch.AUDIT.write_bytes(evidence)
                stage.watch.PENDING.write_text(json.dumps({'ids': [row['id']]}), encoding='utf-8')
                presentation.Presenter(stage).verify_alert()

    def test_same_selected_sources_pass_final_no_send_gate(self):
        expected = [r['id'] for r in self.evidence['articles'] if r.get('rendered')]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch.object(stage.watch, 'OUT', folder), \
                    patch.object(stage.watch, 'ALERT', folder / 'alert.txt'), \
                    patch.object(stage.watch, 'AUDIT', folder / 'evidence.json'), \
                    patch.object(stage.watch, 'PENDING', folder / 'pending.json'), \
                    patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')):
                stage.watch.ALERT.write_bytes(self.alert)
                stage.watch.AUDIT.write_bytes(base64.b64decode(self.snapshot['evidence_utf8_base64']))
                stage.watch.PENDING.write_text(json.dumps({'ids': expected}), encoding='utf-8')
                presentation.Presenter(stage).verify_alert()
                evidence = json.loads(stage.watch.AUDIT.read_text(encoding='utf-8'))
                self.assertEqual([r['id'] for r in evidence['articles'] if r.get('rendered')], expected)


if __name__ == '__main__':
    unittest.main(verbosity=2)
