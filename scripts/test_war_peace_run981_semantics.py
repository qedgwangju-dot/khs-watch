"""Offline regressions from the exact saved run 981 semantic input."""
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


class Run981ProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = Path(__file__).parent / 'test_fixtures/war_run981_negotiation_media_debate_46303580504.json'
        cls.fixture = json.loads(fixture.read_text(encoding='utf-8'))

    def semantic_input(self):
        snapshot = self.fixture['semantic_snapshot']
        proof = self.fixture['semantic_proof']
        alert = base64.b64decode(snapshot['alert_utf8_base64'])
        raw = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(raw).hexdigest(), proof['evidence_sha256'])
        return json.loads(raw)

    def test_saved_input_rebuilds_without_invented_navigation_or_attack(self):
        saved = self.semantic_input()
        rows = copy.deepcopy(saved['articles'])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['title_original'],
                         'Saudi-led coalition urges Houthis to return to negotiations')
        self.assertEqual(rows[1]['title_original'],
                         'War of words: Israel’s ‘Jewish terrorism’ debate')
        at = dt.datetime.fromisoformat(saved['queried_at_kst'])
        statuses = saved['market_source_status']
        with patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')), \
                patch.object(stage.body_parallel, '_safe_enrich'), \
                patch.object(stage.watch, 'market_source_status', statuses, create=True):
            semantic = stage.build_alert(rows, saved['markets'], at)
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
                stage.watch.ALERT.write_text(semantic, encoding='utf-8')
                stage.watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                ids = [row['id'] for row in receipt['articles'] if row.get('rendered')]
                stage.watch.PENDING.write_text(json.dumps({'ids': ids}), encoding='utf-8')
                presenter = presentation.Presenter(stage)
                presenter.verify_alert()
                presenter.verify_alert()
                final = stage.watch.ALERT.read_text(encoding='utf-8')
                projected = json.loads(stage.watch.AUDIT.read_text(encoding='utf-8'))
        self.assertIn('사우디 주도 연합군, 후티 측에 협상 복귀 촉구', final)
        self.assertIn('사우디·후티 · 협상 복귀 촉구', final)
        self.assertNotIn('항행·협상', final)
        self.assertNotIn('Saudi-led coalition urges', final)
        self.assertIn('이스라엘 · 테러리즘 관련 언론 논쟁', final)
        self.assertEqual(projected['articles'][0]['classification_color'], 'green')
        self.assertIsNone(projected['articles'][1]['classification_color'])
        self.assertEqual(projected['articles'][1]['display_section'], 'context_reference')
        self.assertNotIn('🔴', final)

    def test_scope_and_actual_attack_boundaries(self):
        no_navigation = 'the coalition urges the Houthis to return to negotiations'
        self.assertEqual(stage._diplomatic_appeal_label(no_navigation), '협상 복귀 촉구')
        maritime = '푸틴, 흑해 항행 재개·우크라이나 협상 재개 요구'
        self.assertEqual(stage._diplomatic_appeal_label(maritime), '항행·협상 재개 요구')
        self.assertEqual(stage._diplomatic_appeal_label(
            'coalition calls for shipping talks'), '항행·협상 관련 촉구')
        extended = ('War of words: Israel’s ‘Jewish terrorism’ debate; '
                    'Israeli forces attacked the city today')
        self.assertEqual(presentation.direction(stage, {'title_original': extended}), 'red')
        modified = {'title_original': 'Saudi-led coalition urges Houthis to return to negotiations; '
                                      'it rejects a ceasefire'}
        self.assertEqual(stage._display_headline(modified), modified['title_original'])


if __name__ == '__main__':
    unittest.main()
