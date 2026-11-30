"""Replay the saved run #987 presentation without network, sends, or state writes."""
import base64
import copy
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import war_peace_reconstruction_watch_integrity as stage
import war_peace_reconstruction_watch_two_color as presentation


class Run987CeasefireAssessmentTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parent / 'test_fixtures/war_run987_ceasefire_46402140988.json'
        self.fixture = json.loads(path.read_text(encoding='utf-8'))
        self.snapshot = self.fixture['semantic_snapshot']
        self.proof = self.fixture['semantic_proof']
        self.alert = base64.b64decode(self.snapshot['alert_utf8_base64'])
        raw = base64.b64decode(self.snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(self.alert).hexdigest(), self.proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(raw).hexdigest(), self.proof['evidence_sha256'])
        self.evidence = json.loads(raw)
        self.target = next(r for r in self.evidence['articles']
                           if r['id'] == self.fixture['target_id'])

    def test_saved_sent_payload_keeps_assessment_and_separate_threat(self):
        before = copy.deepcopy(self.evidence)
        self.assertEqual(self.target['title_original'],
                         "Trump sees Zelensky's ceasefire stance as 'progress'")
        self.assertTrue(self.target['body_verified'])
        self.assertEqual(self.target['classification_color'], 'yellow')
        with patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')):
            text, projected = presentation.project(stage, self.alert.decode('utf-8'),
                                                   self.evidence, self.proof, self.snapshot)
        self.assertEqual(self.evidence, before)
        shown = [r for r in projected['articles'] if r.get('rendered')]
        self.assertEqual([r['id'] for r in shown],
                         ['77f820925930a05d3cf4', 'bef9a8dd6f0c7dbe555b'])
        self.assertEqual([r['classification_color'] for r in shown], ['green', 'red'])
        self.assertIn('🟢 [속보] <b>1. 미국·우크라이나 · 휴전 입장 평가</b>', text)
        self.assertIn("트럼프 대통령, 젤렌스키 대통령의 휴전 입장을 &#x27;진전&#x27;으로 평가", text)
        self.assertNotIn('에너지 휴전 발표', text)
        self.assertIn('🔴 [신규] <b>2. 이란·호르무즈</b>', text)
        self.assertIn('데이터센터 타격', text)
        self.assertIn('🟢 <b>대화·협상·완화 관련:</b> 1건', text)
        self.assertIn('🔴 <b>공격·타격·확전·압박 관련:</b> 1건', text)
        self.assertNotEqual(projected['alert_sha256'],
                            self.fixture['provenance']['observed_delivered_alert_sha256'])

    def test_denial_or_separate_attack_never_becomes_progress(self):
        base = "Trump sees Zelensky's ceasefire stance as 'progress'"
        for title in (base + '; Russian forces launched attacks',
                      base + '; Trump rejects ceasefire',
                      "Trump sees Zelensky's ceasefire stance as 'no progress'"):
            with self.subTest(title=title):
                row = dict(self.target, title_original=title)
                self.assertNotEqual(presentation.direction(stage, row), 'green')


if __name__ == '__main__':
    unittest.main(verbosity=2)
