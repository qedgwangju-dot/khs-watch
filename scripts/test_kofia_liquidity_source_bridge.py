"""Exercise the handoff boundary offline; no Telegram or source requests."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from kofia_liquidity_source_bridge import MANIFEST, create, read, verify


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.out = self.root / 'out'
        self.out.mkdir()
        self.state = self.root / 'state.json'
        self.state.write_text(json.dumps({'fingerprint':'prior'}), encoding='utf-8')
        self.sha = 'a' * 40
        (self.out/'kofia_liquidity_source_evidence.json').write_text(
            json.dumps({'phase':'validated','code_sha':self.sha,'run_id':'123','prior_fingerprint':'prior'}), encoding='utf-8')
        (self.out/'kofia_liquidity_alert.html').write_text('report', encoding='utf-8')
        (self.out/'kofia_liquidity_pending_state.json').write_text(
            json.dumps({'prior_fingerprint':'prior'}), encoding='utf-8')
        create(self.out, self.state, '123', self.sha, 'success')

    def test_correct_same_run_and_baseline(self):
        self.assertEqual(verify(self.out, self.state, '123', self.sha)['code_sha'], self.sha)

    def test_different_run_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'not from this workflow run'):
            read(self.out, '124')

    def test_file_tampering_is_rejected(self):
        (self.out/'kofia_liquidity_alert.html').write_text('changed', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            verify(self.out, self.state, '123', self.sha)

    def test_changed_saved_state_is_rejected(self):
        self.state.write_text(json.dumps({'fingerprint':'newer'}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'baseline changed'):
            verify(self.out, self.state, '123', self.sha)

    def test_failed_source_is_never_a_success(self):
        create(self.out, self.state, '123', self.sha, 'failure')
        with self.assertRaisesRegex(ValueError, 'did not succeed'):
            verify(self.out, self.state, '123', self.sha)

    def test_missing_message_half_is_rejected(self):
        (self.out/'kofia_liquidity_alert.html').unlink()
        create(self.out, self.state, '123', self.sha, 'success')
        with self.assertRaisesRegex(ValueError, 'partial'):
            verify(self.out, self.state, '123', self.sha)

    def test_different_prior_fingerprint_is_rejected(self):
        (self.out/'kofia_liquidity_pending_state.json').write_text(
            json.dumps({'prior_fingerprint':'other'}), encoding='utf-8')
        create(self.out, self.state, '123', self.sha, 'success')
        with self.assertRaisesRegex(ValueError, 'different saved baseline'):
            verify(self.out, self.state, '123', self.sha)


if __name__ == '__main__':
    unittest.main()
