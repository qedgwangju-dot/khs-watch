"""Replay the retained event-stage inputs from natural run 1002, offline."""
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
import war_peace_reconstruction_watch_evidence as evidence_module
import war_peace_reconstruction_watch_two_color as presentation


class Run1002Semantics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = Path(__file__).parent / 'test_fixtures/war_run1002_saved_semantic_47383572738.json'
        data = json.loads(fixture.read_text(encoding='utf-8'))
        cls.proof, cls.snapshot = data['semantic_proof'], data['semantic_snapshot']
        cls.alert = base64.b64decode(cls.snapshot['alert_utf8_base64'])
        evidence = base64.b64decode(cls.snapshot['evidence_utf8_base64'])
        assert hashlib.sha256(cls.alert).hexdigest() == cls.proof['alert_sha256']
        assert hashlib.sha256(evidence).hexdigest() == cls.proof['evidence_sha256']
        cls.saved = json.loads(evidence)

    def project(self):
        with patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')):
            return presentation.project(stage, self.alert.decode('utf-8'),
                                        copy.deepcopy(self.saved), self.proof, self.snapshot)

    def test_stalling_accusation_is_not_green_contact(self):
        text, evidence = self.project()
        row = next(r for r in evidence['articles'] if r['id'] == 'c73ad2ca895b57ce1d38')
        self.assertEqual(row['classification_color'], 'red')
        block = next(b for b in text.split('\n\n') if '뻔뻔한 지연 전술' in b)
        self.assertIn('프랑스·영국·러시아 · 협상 지연 주장·비판', block)
        self.assertNotIn('외교 접촉 보도', block)
        self.assertEqual(stage.non_military_kind(row), 'diplomatic_position')

    def test_estonian_conditional_is_not_an_iran_ukraine_event(self):
        text, evidence = self.project()
        row = next(r for r in evidence['articles'] if r['id'] == '6e85e67addfda830d9f2')
        self.assertEqual(row['classification_color'], 'red')
        block = next(b for b in text.split('\n\n') if '에스토니아' in b)
        self.assertIn('에스토니아·러시아 · 조건부 봉쇄 발언', block)
        self.assertIn('전쟁 나면', block)
        self.assertIn('본문 미확인', block)
        self.assertNotIn('이란·호르무즈 · 우크라이나·러시아', block)
        self.assertNotIn(' · 확전 · ', block)

    def test_economic_summit_is_not_a_new_escalation(self):
        text, evidence = self.project()
        row = next(r for r in evidence['articles'] if r['id'] == '84373f10fe659bb98ee1')
        self.assertIsNone(row['classification_color'])
        self.assertEqual(row['display_section'], 'context_reference')
        block = next(b for b in text.split('\n\n') if 'ECO 정상회의' in b)
        self.assertIn('ECO 정상회의·육로 대안', block)
        self.assertIn('본문 미확인', block)
        self.assertNotIn(' · 확전 · ', block)

    def test_named_peace_proposal_and_selected_ids_preserved(self):
        text, evidence = self.project()
        row = next(r for r in evidence['articles'] if r['id'] == '8689c81e653f4373945f')
        self.assertEqual(row['classification_color'], 'green')
        block = next(b for b in text.split('\n\n') if '이슬라마바드 회담' in b)
        self.assertIn('미국·이란·파키스탄 · 회담 제안', block)
        self.assertNotIn(' · 외교 접촉 보도 · ', block)
        self.assertEqual(stage.non_military_kind(row), 'diplomatic_plan')
        self.assertEqual([r['id'] for r in evidence['articles'] if r.get('rendered')],
                         [r['id'] for r in self.saved['articles'] if r.get('rendered')])

    def test_narrow_rules_do_not_hide_separate_actions_or_denials(self):
        title = next(r['title_original'] for r in self.saved['articles']
                     if r['id'] == 'c73ad2ca895b57ce1d38').lower()
        self.assertTrue(stage._negotiation_stalling_allegation(title))
        self.assertFalse(stage._negotiation_stalling_allegation(
            title.replace('lambasts', 'does not lambast')))
        self.assertFalse(stage._negotiation_stalling_allegation(
            title + '; ceasefire deal signed'))
        self.assertFalse(stage._negotiation_stalling_allegation(
            title + '; Russia launched a missile strike'))
        proposal = next(r for r in self.saved['articles'] if r['id'] == '8689c81e653f4373945f')
        self.assertTrue(stage._pakistan_islamabad_talks_proposal(stage._headline(proposal)))
        self.assertFalse(stage._pakistan_islamabad_talks_proposal(
            stage._headline(proposal).replace('제안', '제안 부인')))
        self.assertFalse(stage._pakistan_islamabad_talks_proposal(
            stage._headline(proposal) + ' · 미사일 공격 감행'))
        estonia = next(r for r in self.saved['articles'] if r['id'] == '6e85e67addfda830d9f2')
        self.assertTrue(presentation._conditional_estonian_blockade_reference(stage, estonia))
        self.assertFalse(presentation._conditional_estonian_blockade_reference(
            stage, dict(estonia, title_original=estonia['title_original'] + ' · 미사일 공격 감행')))
        eco = next(r for r in self.saved['articles'] if r['id'] == '84373f10fe659bb98ee1')
        self.assertTrue(presentation._economic_route_reference(stage, eco))
        self.assertFalse(presentation._economic_route_reference(
            stage, dict(eco, title_original=eco['title_original'] + ' · 미사일 공격 감행')))
        self.assertFalse(presentation._economic_route_reference(stage, dict(eco, body_verified=True)))

    def test_real_rows_pass_the_production_stage_and_final_gate(self):
        rows = copy.deepcopy(self.saved['articles'])
        at = dt.datetime.fromisoformat(self.saved['queried_at_kst'])
        statuses = self.saved['market_source_status']
        with patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')), \
                patch.object(stage.body_parallel, '_safe_enrich'), \
                patch.object(stage.watch, 'load_state', return_value={'seen': [], 'source_aliases': {}}), \
                patch.object(stage.watch, 'market_source_status', statuses, create=True):
            semantic = stage.build_alert(rows, self.saved['markets'], at)
        receipt = evidence_module.alert_receipt(rows, self.saved['markets'], at, semantic, statuses)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch.object(stage.watch, 'OUT', folder), \
                    patch.object(stage.watch, 'ALERT', folder / 'alert.txt'), \
                    patch.object(stage.watch, 'AUDIT', folder / 'evidence.json'), \
                    patch.object(stage.watch, 'PENDING', folder / 'pending.json'), \
                    patch.object(stage.watch, 'STATE', folder / 'state.json'), \
                    patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')):
                stage.watch.STATE.write_text('{"seen": [], "source_aliases": {}}', encoding='utf-8')
                stage.watch.ALERT.write_text(semantic, encoding='utf-8')
                stage.watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                stage.watch.PENDING.write_text(json.dumps({'ids': [r['id'] for r in receipt['articles']
                                                                  if r.get('rendered')]}), encoding='utf-8')
                presentation.Presenter(stage).verify_alert()
                result = stage.watch.ALERT.read_text(encoding='utf-8')
                projected = json.loads(stage.watch.AUDIT.read_text(encoding='utf-8'))
                presentation.Presenter(stage).verify_alert()
        self.assertIn('프랑스·영국·러시아 · 협상 지연 주장·비판', result)
        self.assertIn('에스토니아·러시아 · 조건부 봉쇄 발언', result)
        self.assertIn('ECO 정상회의·육로 대안', result)
        self.assertIn('미국·이란·파키스탄 · 회담 제안', result)
        self.assertEqual([r['id'] for r in projected['articles'] if r.get('rendered')],
                         [r['id'] for r in self.saved['articles'] if r.get('rendered')])


if __name__ == '__main__':
    unittest.main(verbosity=2)
