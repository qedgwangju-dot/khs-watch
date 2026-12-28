"""Offline test of the exact run 984 pre-projection evidence."""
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
from test_war_peace_delivery import acknowledge_offline_delivery


class Run984SemanticsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).parent / 'test_fixtures/war_run984_semantic_46336860615.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        snap, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        alert = base64.b64decode(snap['alert_utf8_base64'])
        raw = base64.b64decode(snap['evidence_utf8_base64'])
        assert hashlib.sha256(alert).hexdigest() == proof['alert_sha256']
        assert hashlib.sha256(raw).hexdigest() == proof['evidence_sha256']
        cls.saved = json.loads(raw)

    def test_saved_final_presentation_and_pending_ids(self):
        rows = copy.deepcopy(self.saved['articles'])
        at = dt.datetime.fromisoformat(self.saved['queried_at_kst'])
        statuses = self.saved['market_source_status']
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            with patch.object(stage.watch, 'OUT', folder), \
                    patch.object(stage.watch, 'ALERT', folder / 'alert.txt'), \
                    patch.object(stage.watch, 'AUDIT', folder / 'evidence.json'), \
                    patch.object(stage.watch, 'PENDING', folder / 'pending.json'), \
                    patch.object(stage.watch, 'STATE', folder / 'state.json'), \
                    patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')), \
                    patch.object(stage.body_parallel, '_safe_enrich'), \
                    patch.object(stage.watch, 'market_source_status', statuses, create=True):
                stage.watch.STATE.write_text('{"seen": [], "source_aliases": {}}', encoding='utf-8')
                semantic = stage.build_alert(rows, self.saved['markets'], at)
                receipt = evidence.alert_receipt(rows, self.saved['markets'], at, semantic, statuses)
                ids = [row['id'] for row in receipt['articles'] if row.get('rendered')]
                stage.watch.ALERT.write_text(semantic, encoding='utf-8')
                stage.watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                stage.watch.PENDING.write_text(json.dumps({'ids': ids}), encoding='utf-8')
                presenter = presentation.Presenter(stage)
                presenter.verify_alert()
                presenter.verify_alert()
                final = stage.watch.ALERT.read_text(encoding='utf-8')
                projected = json.loads(stage.watch.AUDIT.read_text(encoding='utf-8'))
                acknowledge_offline_delivery(stage.watch)
                stage.finalize()
                seen = json.loads(stage.watch.STATE.read_text(encoding='utf-8'))['seen']

        self.assertIn('사우디 · 정유시설 피격 보도', final)
        self.assertNotIn('사우디·후티', final)
        self.assertIn('러시아·나토 · 군사 충돌 위험 경고', final)
        self.assertNotIn('우크라이나·러시아', final)
        self.assertNotIn('종전협상 지지부진', final)
        self.assertIn('국제안정화군', final)
        self.assertIn('WTI  <b>83.25</b> (원화 환산 확인 불가)', final)
        self.assertIn('Brent  <b>90.81</b> (원화 환산 확인 불가)', final)
        held = [row for row in projected['articles']
                if row.get('render_withheld') == 'title_only_stalled_negotiations']
        self.assertEqual(len(held), 2)
        self.assertTrue(all(not row['rendered'] and row['id'] not in ids and row['id'] not in seen for row in held))
        self.assertEqual(set(ids), set(seen))

    def test_narrow_boundaries(self):
        row = {'title_original': '미 중재 종전협상 지지부진', 'body_verified': False}
        self.assertTrue(stage._unverified_stalled_talks_without_action(row))
        self.assertFalse(stage._unverified_stalled_talks_without_action({**row, 'body_verified': True}))
        self.assertFalse(stage._unverified_stalled_talks_without_action(
            {'title_original': row['title_original'] + '…양측 휴전 합의', 'body_verified': False}))
        self.assertFalse(stage._unverified_stalled_talks_without_action(
            {'title_original': row['title_original'] + '…별도 공습으로 사망', 'body_verified': False}))
        self.assertFalse(stage._unverified_stalled_talks_without_action(
            {'title_original': '양측 종전협상 재개', 'body_verified': False}))
        with_houthi = {'title_original': '사우디 정유시설 피격…후티 공격 주장', 'body_verified': False}
        self.assertNotEqual(stage._primary_topic(with_houthi), '사우디 · 정유시설 피격 보도')
        denied = {'title_original': '사우디 정유시설 피격 보도 부인', 'body_verified': False}
        self.assertNotEqual(stage._primary_topic(denied), '사우디 · 정유시설 피격 보도')
        with_ukraine = {'title_original': '러시아는 나토와 충돌 위험 경고, 우크라이나 언급', 'body_verified': False}
        self.assertNotEqual(stage._primary_topic(with_ukraine), '러시아·나토 · 군사 충돌 위험 경고')


if __name__ == '__main__':
    unittest.main()

