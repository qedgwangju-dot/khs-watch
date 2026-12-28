"""Failure-boundary tests. No real network calls or repository writes."""
import copy
import datetime as dt
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import urllib.error

import war_peace_reconstruction_watch_delivery as delivery


def response(value):
    return io.BytesIO(json.dumps(value).encode())


def acknowledge_offline_delivery(watch):
    """Model the acknowledged boundary for existing state/alias regressions."""
    if not watch.ALERT.exists():
        watch.ALERT.write_text('Offline acknowledged fixture', encoding='utf-8')
    text = watch.ALERT.read_text(encoding='utf-8').strip()
    audit = delivery.read_json(watch.AUDIT)
    audit['alert_sha256'] = delivery.digest(text.encode())
    delivery.write_json(watch.AUDIT, audit)
    chunks = delivery.split_messages(text)
    receipt = {
        'status': 'confirmed', 'bot_username': delivery.BOT, 'target_chat_verified': True,
        'kind': 'war_situation_alert', 'confirmed_at_kst': delivery.stamp(),
        'article_ids': delivery.read_json(watch.PENDING)['ids'],
        'alert_sha256': delivery.digest(text.encode()),
        'pending_sha256': delivery.digest(watch.PENDING.read_bytes()),
        'evidence_sha256': delivery.digest(watch.AUDIT.read_bytes()),
        'chunk_count': len(chunks), 'message_ids': list(range(9001, 9001 + len(chunks))),
        'chunks': [{'index': i, 'message_id': 9000 + i, 'sha256': delivery.digest(chunk.encode())}
                   for i, chunk in enumerate(chunks, 1)],
    }
    delivery.write_json(watch.ALERT.parent / delivery.RECEIPT_NAME, receipt)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        # Synthetic acknowledgements must not resemble live receipts in CI logs.
        self.output = io.StringIO()
        self.stdout_patch = patch('sys.stdout', self.output)
        self.stdout_patch.start()
        self.addCleanup(self.stdout_patch.stop)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.out = self.root / 'out'
        self.data = self.root / 'data'
        self.env = patch.dict('os.environ', {
            'TELEGRAM_BOT_TOKEN': 'offline-test-token', 'TELEGRAM_CHAT_ID': '-12345',
            'EXPECTED_TELEGRAM_BOT_USERNAME': delivery.BOT, 'TELEGRAM_TEST': 'false',
            'GITHUB_RUN_ID': '123456', 'GITHUB_RUN_ATTEMPT': '1', 'WAR_WATCH_CODE_SHA': 'a' * 40,
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        delivery.write_json(self.data / delivery.STATE_NAME,
                            {'seen': ['previous-confirmed'], 'updated_at': 'old', 'custom_field': 'preserve'})
        self.payload()

    def payload(self, text='확인된 새 기사', item_id='new-article'):
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / 'war_peace_reconstruction_alert.txt').write_text(text, encoding='utf-8')
        delivery.write_json(self.out / 'war_peace_reconstruction_pending.json', {'ids': [item_id]})
        delivery.write_json(self.out / 'war_peace_reconstruction_evidence.json', {
            'alert_sha256': delivery.digest(text.encode()),
            'articles': [{'id': item_id, 'rendered': True, 'link': 'https://publisher.example/article'}]})
        delivery.write_json(self.out / 'war_peace_reconstruction_coverage.json', {'source_coverage_complete': False})

    def opener(self, *post_results):
        outcomes = [response({'ok': True, 'result': {'username': delivery.BOT}})]
        outcomes.extend(post_results or [self.success(77)])
        return Mock(side_effect=outcomes)

    @staticmethod
    def success(message_id):
        return response({'ok': True, 'result': {'message_id': message_id, 'chat': {'id': -12345}}})

    def receipt(self):
        return delivery.read_json(self.out / delivery.RECEIPT_NAME)

    def state(self):
        return delivery.read_json(self.data / delivery.STATE_NAME)

    def ledger(self):
        return delivery.load_ledger(self.data / delivery.LEDGER_NAME)

    def test_remote_intent_is_required_before_the_first_post(self):
        remote = []
        def persist(root, paths, message):
            remote.append(copy.deepcopy(self.ledger()))
        opener = self.opener()
        def call(request, timeout):
            if not isinstance(request, str):
                self.assertEqual(next(iter(remote[0]['deliveries'].values()))['status'], 'intent')
                self.assertEqual(self.state()['seen'], ['previous-confirmed'])
            return opener(request, timeout=timeout)
        receipt = delivery.deliver(self.root, persist=persist, opener=call)
        self.assertEqual(receipt['status'], 'confirmed')
        self.assertEqual(receipt['message_ids'], [77])
        self.assertEqual(len(remote), 2)
        raw = json.dumps(remote)
        self.assertNotIn('offline-test-token', raw)
        self.assertNotIn('-12345', raw)
        self.assertEqual(self.state()['seen'], ['previous-confirmed'])

    def test_intent_push_failure_prevents_every_post(self):
        opener = self.opener()
        with self.assertRaisesRegex(RuntimeError, 'storage failed'):
            delivery.deliver(self.root, persist=Mock(side_effect=RuntimeError('storage failed')), opener=opener)
        self.assertEqual(opener.call_count, 1)
        self.assertEqual(self.receipt()['status'], 'intent')
        self.assertEqual(self.state()['seen'], ['previous-confirmed'])

    def test_timeout_is_unresolved_and_changed_timestamp_cannot_resend_article(self):
        opener = self.opener(urllib.error.URLError('timeout'))
        with self.assertRaisesRegex(RuntimeError, 'not fully confirmed'):
            delivery.deliver(self.root, persist=Mock(), opener=opener)
        self.assertEqual(opener.call_count, 2)
        self.assertEqual(self.receipt()['status'], 'uncertain')
        self.payload('다른 조회시각으로 작성한 동일 기사')
        later = Mock()
        with self.assertRaisesRegex(RuntimeError, 'automatic resend blocked'):
            delivery.deliver(self.root, persist=Mock(), opener=later)
        later.assert_not_called()
        self.assertEqual(self.state()['seen'], ['previous-confirmed'])

    def test_first_chunk_receipt_survives_uncertain_second_chunk(self):
        self.payload('가' * 3000 + '\n' + '나' * 2000)
        opener = self.opener(self.success(41), urllib.error.URLError('timeout'))
        with self.assertRaisesRegex(RuntimeError, 'not fully confirmed'):
            delivery.deliver(self.root, persist=Mock(), opener=opener)
        receipt = self.receipt()
        self.assertEqual(receipt['status'], 'uncertain')
        self.assertEqual(receipt['message_ids'], [41])
        self.assertEqual(receipt['chunk_count'], 2)
        self.assertEqual(len(receipt['chunks']), 1)
        self.assertEqual(opener.call_count, 3)

    def test_confirmed_delivery_recovers_failed_seen_write_without_sending(self):
        receipt = delivery.deliver(self.root, persist=Mock(), opener=self.opener())
        self.assertEqual(receipt['status'], 'confirmed')
        persisted = Mock()
        self.assertEqual(delivery.reconcile(self.root, persist=persisted), 1)
        self.assertEqual(self.state()['seen'], ['previous-confirmed', 'new-article'])
        self.assertEqual(self.state()['custom_field'], 'preserve')
        self.assertEqual(delivery.reconcile(self.root, persist=persisted), 0)
        self.assertEqual(persisted.call_count, 1)

    def test_success_with_wrong_destination_or_missing_message_id_stays_unknown(self):
        for result in ({'message_id': 3, 'chat': {'id': -999}}, {'chat': {'id': -12345}}):
            with self.subTest(result=result):
                (self.data / delivery.LEDGER_NAME).unlink(missing_ok=True)
                with self.assertRaisesRegex(RuntimeError, 'not fully confirmed'):
                    delivery.deliver(self.root, persist=Mock(), opener=self.opener(response({'ok': True, 'result': result})))
                self.assertEqual(self.receipt()['status'], 'uncertain')

    def test_http_429_obeys_telegram_json_retry_after(self):
        rate_limit = urllib.error.HTTPError('https://example.invalid', 429, 'rate limit', {},
                         io.BytesIO(b'{"ok":false,"error_code":429,"parameters":{"retry_after":17}}'))
        sleeper = Mock()
        opener = self.opener(rate_limit, self.success(88))
        receipt = delivery.deliver(self.root, persist=Mock(), opener=opener, sleeper=sleeper)
        self.assertEqual(receipt['message_ids'], [88])
        sleeper.assert_called_once_with(17)
        self.assertEqual(opener.call_count, 3)

    def test_post_503_is_not_retried(self):
        failure = urllib.error.HTTPError('https://example.invalid', 503, 'unavailable', {}, io.BytesIO())
        opener = self.opener(failure)
        with self.assertRaisesRegex(RuntimeError, 'not fully confirmed'):
            delivery.deliver(self.root, persist=Mock(), opener=opener, sleeper=Mock())
        self.assertEqual(opener.call_count, 2)
        self.assertEqual(self.receipt()['status'], 'uncertain')

    def test_explicit_rejection_is_distinct_from_uncertain_delivery(self):
        failure = response({'ok': False, 'error_code': 400, 'description': 'offline test rejection'})
        with self.assertRaisesRegex(RuntimeError, 'not fully confirmed'):
            delivery.deliver(self.root, persist=Mock(), opener=self.opener(failure))
        self.assertEqual(self.receipt()['status'], 'rejected')
        self.assertEqual(delivery.unresolved_articles([{'id': 'new-article'}], self.data / delivery.LEDGER_NAME), set())

    def test_unresolved_identity_does_not_hold_an_unrelated_new_article(self):
        with self.assertRaises(RuntimeError):
            delivery.deliver(self.root, persist=Mock(), opener=self.opener(TimeoutError()))
        rows = [{'id': 'new-article'}, {'id': 'renamed', 'resolved_url': 'https://publisher.example/article'},
                {'id': 'independent', 'link': 'https://publisher.example/new'}]
        self.assertEqual(delivery.unresolved_articles(rows, self.data / delivery.LEDGER_NAME), {'new-article', 'renamed'})
        self.assertEqual(self.state()['seen'], ['previous-confirmed'])

    def test_finalizer_refuses_missing_uncertain_or_mismatched_receipts(self):
        import war_peace_reconstruction_watch_integrity as integrity
        watch = integrity.watch
        with patch.object(watch, 'ALERT', self.out / 'war_peace_reconstruction_alert.txt'), \
             patch.object(watch, 'PENDING', self.out / 'war_peace_reconstruction_pending.json'), \
             patch.object(watch, 'AUDIT', self.out / 'war_peace_reconstruction_evidence.json'), \
             patch.object(watch, 'STATE', self.data / delivery.STATE_NAME):
            before = (self.data / delivery.STATE_NAME).read_bytes()
            with self.assertRaisesRegex(RuntimeError, 'confirmed receipt required'):
                integrity.finalize()
            valid = delivery.deliver(self.root, persist=Mock(), opener=self.opener())
            for change in ({'status': 'uncertain'}, {'alert_sha256': '0' * 64}, {'message_ids': []}):
                broken = {**valid, **change}
                delivery.write_json(self.out / delivery.RECEIPT_NAME, broken)
                with self.assertRaises(RuntimeError):
                    integrity.finalize()
                self.assertEqual((self.data / delivery.STATE_NAME).read_bytes(), before)
            delivery.write_json(self.out / delivery.RECEIPT_NAME, valid)
            integrity.finalize()
            self.assertEqual(self.state()['seen'], ['previous-confirmed', 'new-article'])

    def test_corrupt_confirmed_ledger_cannot_create_seen_entries(self):
        receipt = delivery.deliver(self.root, persist=Mock(), opener=self.opener())
        original = self.ledger()
        key = next(iter(original['deliveries']))
        corruptions = [
            {'chunks': [], 'chunk_count': 0, 'message_ids': []},
            {'target_chat_verified': 'yes'}, {'confirmed_at_kst': 'x'},
            {'message_ids': [-1]}, {'article_ids': []},
        ]
        for changes in corruptions:
            with self.subTest(changes=changes):
                ledger = copy.deepcopy(original)
                ledger['deliveries'][key].update(changes)
                delivery.write_json(self.data / delivery.LEDGER_NAME, ledger)
                with self.assertRaises(RuntimeError):
                    delivery.reconcile(self.root, persist=Mock())
                self.assertEqual(self.state()['seen'], ['previous-confirmed'])

    def test_operational_receipt_recovers_warning_time_without_a_new_message(self):
        (self.out / 'war_peace_reconstruction_alert.txt').unlink()
        (self.out / 'war_peace_reconstruction_ops_warning.txt').write_text('원천 조회 실패', encoding='utf-8')
        incident = '2026-11-01T10:44:00+00:00'
        before = {'active': True, 'first_seen_at': incident, 'last_warning_sent_at': '2026-12-27T00:00:00+00:00',
                  'last_failure': {'query_incomplete': 17}}
        pending = {**before, 'last_warning_sent_at': '2026-12-28T07:00:00+00:00'}
        ops_path = self.data / 'war_peace_reconstruction_watch_ops_state.json'
        delivery.write_json(ops_path, before)
        delivery.write_json(self.out / 'war_peace_reconstruction_ops_state_pending.json', pending)
        receipt = delivery.deliver(self.root, persist=Mock(), opener=self.opener())
        self.assertEqual(receipt['incident'], incident)
        self.assertEqual(delivery.reconcile(self.root, persist=Mock()), 0)
        after = delivery.read_json(ops_path)
        self.assertEqual(after['last_warning_sent_at'], pending['last_warning_sent_at'])
        self.assertEqual(after['last_failure'], before['last_failure'])
        self.assertEqual(self.state()['updated_at'], 'old')

    def test_message_limit_counts_utf16_without_cutting_a_line(self):
        text = '🔴' * 1000 + '\n' + '나' * 2000
        chunks = delivery.split_messages(text)
        self.assertEqual(len(chunks), 2)
        self.assertEqual('\n'.join(chunks), text)

    def test_first_operational_warning_recovers_a_new_incident(self):
        (self.out / 'war_peace_reconstruction_alert.txt').unlink()
        (self.out / 'war_peace_reconstruction_ops_warning.txt').write_text('새 원천 장애', encoding='utf-8')
        old = {'active': False, 'first_seen_at': None, 'last_seen_at': None,
               'last_warning_sent_at': None, 'last_failure': None, 'custom_field': 'keep'}
        pending = {'active': True, 'first_seen_at': '2026-12-28T07:00:00+00:00',
                   'last_seen_at': '2026-12-28T07:00:00+00:00',
                   'last_warning_sent_at': '2026-12-28T07:00:00+00:00',
                   'last_failure': {'query_incomplete': 12}, 'source_run_id': '123456'}
        ops_path = self.data / 'war_peace_reconstruction_watch_ops_state.json'
        delivery.write_json(ops_path, old)
        delivery.write_json(self.out / 'war_peace_reconstruction_ops_state_pending.json', pending)
        delivery.deliver(self.root, persist=Mock(), opener=self.opener())
        delivery.reconcile(self.root, persist=Mock())
        actual = delivery.read_json(ops_path)
        self.assertEqual(actual['first_seen_at'], pending['first_seen_at'])
        self.assertEqual(actual['last_warning_sent_at'], pending['last_warning_sent_at'])
        self.assertEqual(actual['last_failure'], pending['last_failure'])
        self.assertEqual(actual['custom_field'], 'keep')


if __name__ == '__main__':
    unittest.main()
