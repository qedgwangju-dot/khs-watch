"""Exercise war-watch persistence against isolated local Git repositories.

All remotes are file:// URLs in temporary directories. Telegram is mocked;
timeouts are injected immediately, without waiting or changing real history.
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import urllib.request

import war_peace_reconstruction_watch_delivery as delivery


REAL_RUN = subprocess.run
IDENTITY = ['-c', 'user.name=War delivery regression', '-c',
            'user.email=war-regression@example.invalid']


class GitDeliveryTests(unittest.TestCase):
    def setUp(self):
        # Keep mocked Telegram responses out of the production validation log.
        self.output = io.StringIO()
        self.stdout_patch = patch('sys.stdout', self.output)
        self.stdout_patch.start()
        self.addCleanup(self.stdout_patch.stop)
        self.temporary = tempfile.TemporaryDirectory(prefix='war_delivery_git_')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        env = {
            'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_TERMINAL_PROMPT': '0',
            'GIT_EDITOR': 'true',
            'TELEGRAM_BOT_TOKEN': 'offline-war-git-test',
            'TELEGRAM_CHAT_ID': '-12345',
            'EXPECTED_TELEGRAM_BOT_USERNAME': delivery.BOT,
            'TELEGRAM_TEST': 'false',
            'GITHUB_RUN_ID': '123456',
            'GITHUB_RUN_ATTEMPT': '1',
            'WAR_WATCH_CODE_SHA': 'a' * 40,
        }
        self.environment = patch.dict(os.environ, env)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.remote = self.root / 'remote.git'
        self.seed = self.root / 'seed'
        self.runner = self.root / 'runner'
        self.other = self.root / 'other'
        self.git(self.root, 'init', '--bare', str(self.remote))
        self.git(self.root, 'init', '-b', 'main', str(self.seed))
        self.ledger_relative = 'data/' + delivery.LEDGER_NAME
        self.state_relative = 'data/' + delivery.STATE_NAME
        self.ops_relative = 'data/war_peace_reconstruction_watch_ops_state.json'
        self.write(self.seed, self.ledger_relative, {'version': 1, 'deliveries': {}})
        self.write(self.seed, self.state_relative, {'seen': ['old-confirmed'], 'keep': 'existing'})
        self.write(self.seed, self.ops_relative, {'active': False})
        self.write(self.seed, 'another-alert.txt', 'original other-alert state\n')
        self.git(self.seed, 'add', '.')
        self.git(self.seed, 'commit', '-m', 'Initial repository snapshot')
        self.git(self.seed, 'remote', 'add', 'origin', self.remote.as_uri())
        self.git(self.seed, 'push', '-u', 'origin', 'main')
        self.git(self.root, 'clone', '--depth=1', '--branch=main',
                 self.remote.as_uri(), str(self.runner))
        self.git(self.root, 'clone', '--branch=main', self.remote.as_uri(), str(self.other))
        self.assertEqual(self.git(self.runner, 'rev-parse', '--is-shallow-repository').stdout.strip(), 'true')

    @staticmethod
    def git(cwd, *args):
        return REAL_RUN(['git', *IDENTITY, *args], cwd=cwd, capture_output=True,
                        text=True, check=True, timeout=10)

    @staticmethod
    def write(root, relative, value):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value) + '\n',
                        encoding='utf-8')
        return path

    def remote_bytes(self, relative):
        return self.git(self.root, '--git-dir=' + str(self.remote),
                        'show', 'main:' + relative).stdout

    def remote_head(self):
        return self.git(self.root, '--git-dir=' + str(self.remote), 'rev-parse', 'main').stdout.strip()

    def other_update(self):
        self.write(self.other, 'another-alert.txt', 'new state from the other alert\n')
        self.git(self.other, 'add', 'another-alert.txt')
        self.git(self.other, 'commit', '-m', 'Concurrent other-alert state')
        self.git(self.other, 'push', 'origin', 'HEAD:main')
        return self.remote_head()

    def assert_remote_preserved(self, expected_other='new state from the other alert\n'):
        self.assertEqual(self.remote_bytes('another-alert.txt'), expected_other)
        self.assertEqual(json.loads(self.remote_bytes(self.state_relative)),
                         {'seen': ['old-confirmed'], 'keep': 'existing'})

    def make_payload(self):
        text = '검증된 새 전쟁·평화 기사'
        self.write(self.runner, 'out/war_peace_reconstruction_alert.txt', text)
        self.write(self.runner, 'out/war_peace_reconstruction_pending.json', {'ids': ['new-id']})
        self.write(self.runner, 'out/war_peace_reconstruction_evidence.json', {
            'alert_sha256': delivery.digest(text.encode()),
            'articles': [{'id': 'new-id', 'rendered': True,
                          'link': 'https://publisher.example/war/article'}],
        })
        self.write(self.runner, 'out/war_peace_reconstruction_coverage.json',
                   {'source_coverage_complete': False})

    @staticmethod
    def opener(counter):
        def open_mock(request, timeout):
            if isinstance(request, str):
                result = {'ok': True, 'result': {'username': delivery.BOT}}
            else:
                if request.get_method() != 'POST':
                    raise AssertionError('Unexpected Telegram method')
                counter.append(request.get_method())
                result = {'ok': True, 'result': {'message_id': 321,
                                               'chat': {'id': -12345}}}
            return io.BytesIO(json.dumps(result).encode())
        return open_mock

    def test_shallow_concurrent_main_update_preserves_other_alert(self):
        concurrent_head = self.other_update()
        expected = {'version': 1, 'deliveries': {'intent': {'status': 'intent'}}}
        path = self.write(self.runner, self.ledger_relative, expected)
        delivery.persist_watch_paths(self.runner, [path], 'Record only war intent')
        self.assertEqual(json.loads(self.remote_bytes(self.ledger_relative)), expected)
        self.assert_remote_preserved()
        changed = self.git(self.root, '--git-dir=' + str(self.remote), 'diff', '--name-only',
                           concurrent_head, 'main').stdout.splitlines()
        self.assertEqual(changed, [self.ledger_relative])
        self.assertEqual(self.git(self.runner, 'status', '--porcelain').stdout, '')

    def test_failed_earlier_push_is_preserved_by_later_ops_persistence(self):
        expected = {'version': 1, 'deliveries': {'confirmed': {'status': 'confirmed'}}}
        ledger_path = self.write(self.runner, self.ledger_relative, expected)
        pushes = []

        def unavailable_push(args, **kwargs):
            if 'push' in args:
                pushes.append(args)
                return subprocess.CompletedProcess(args, 1, '', 'mock unavailable push')
            return REAL_RUN(args, **kwargs)

        with patch.object(delivery.subprocess, 'run', side_effect=unavailable_push):
            with self.assertRaisesRegex(RuntimeError, 'state push unconfirmed'):
                delivery.persist_watch_paths(self.runner, [ledger_path], 'Earlier confirmed receipt')
        self.assertEqual(len(pushes), 3)
        self.assertEqual(json.loads(self.remote_bytes(self.ledger_relative)),
                         {'version': 1, 'deliveries': {}})
        concurrent_head = self.other_update()
        ops = {'active': True, 'last_warning_sent_at': '2026-12-28T17:00:00+09:00'}
        ops_path = self.write(self.runner, self.ops_relative, ops)
        delivery.persist_watch_paths(self.runner, [ops_path], 'Later war operations state')
        self.assertEqual(json.loads(self.remote_bytes(self.ledger_relative)), expected)
        self.assertEqual(json.loads(self.remote_bytes(self.ops_relative)), ops)
        self.assert_remote_preserved()
        changed = set(self.git(self.root, '--git-dir=' + str(self.remote), 'diff', '--name-only',
                               concurrent_head, 'main').stdout.splitlines())
        self.assertEqual(changed, {self.ledger_relative, self.ops_relative})

    def test_unchanged_ops_flushes_an_earlier_unpublished_delivery_commit(self):
        expected = {'version': 1, 'deliveries': {'confirmed': {'status': 'confirmed'}}}
        ledger_path = self.write(self.runner, self.ledger_relative, expected)

        def unavailable_push(args, **kwargs):
            if 'push' in args:
                return subprocess.CompletedProcess(args, 1, '', 'mock unavailable push')
            return REAL_RUN(args, **kwargs)

        with patch.object(delivery.subprocess, 'run', side_effect=unavailable_push):
            with self.assertRaisesRegex(RuntimeError, 'state push unconfirmed'):
                delivery.persist_watch_paths(self.runner, [ledger_path], 'Queued confirmed receipt')
        self.assertEqual(json.loads(self.remote_bytes(self.ledger_relative)),
                         {'version': 1, 'deliveries': {}})
        queued_head = self.git(self.runner, 'rev-parse', 'HEAD').stdout.strip()
        ops_path = self.runner / self.ops_relative
        before_ops = ops_path.read_bytes()
        # There is no new ops diff, but the acknowledged delivery commit from
        # the previous failed push still needs to reach the remote repository.
        delivery.persist_watch_paths(self.runner, [ops_path], 'Unchanged operations state')
        self.assertEqual(json.loads(self.remote_bytes(self.ledger_relative)), expected)
        self.assertEqual(self.remote_head(), queued_head)
        self.assertEqual(ops_path.read_bytes(), before_ops)
        self.assertEqual(json.loads(self.remote_bytes(self.ops_relative)), {'active': False})
        self.assert_remote_preserved('original other-alert state\n')

    def test_accepted_intent_push_timeout_is_verified_before_one_telegram_post(self):
        self.make_payload()
        posts, pushes, rebases = [], [], []

        def ambiguous_push(args, **kwargs):
            if 'rebase' in args:
                rebases.append(args)
            if 'push' in args:
                pushes.append(args)
                result = REAL_RUN(args, **kwargs)
                if len(pushes) == 1:
                    self.assertEqual(result.returncode, 0)
                    raise subprocess.TimeoutExpired(args, kwargs['timeout'])
                return result
            return REAL_RUN(args, **kwargs)

        with patch.object(delivery.subprocess, 'run', side_effect=ambiguous_push):
            receipt = delivery.deliver(self.runner, opener=self.opener(posts))
        self.assertEqual(receipt['status'], 'confirmed')
        self.assertEqual(posts, ['POST'])
        # One accepted intent push and one confirmed-receipt push; no duplicate
        # push or rebase is required after the first acknowledgement is lost.
        self.assertEqual(len(pushes), 2)
        self.assertEqual(rebases, [])
        remote = json.loads(self.remote_bytes(self.ledger_relative))
        row = next(iter(remote['deliveries'].values()))
        self.assertEqual(row['status'], 'confirmed')
        self.assertEqual(row['message_ids'], [321])
        self.assert_remote_preserved('original other-alert state\n')

    def test_unaccepted_intent_push_timeouts_never_allow_a_telegram_post(self):
        self.make_payload()
        posts, pushes = [], []
        original_head = self.remote_head()

        def lost_push(args, **kwargs):
            if 'push' in args:
                pushes.append(args)
                self.assertLessEqual(kwargs['timeout'], 20)
                raise subprocess.TimeoutExpired(args, kwargs['timeout'])
            return REAL_RUN(args, **kwargs)

        with patch.object(delivery.subprocess, 'run', side_effect=lost_push):
            with self.assertRaisesRegex(RuntimeError, 'state push unconfirmed'):
                delivery.deliver(self.runner, opener=self.opener(posts))
        self.assertEqual(posts, [])
        self.assertEqual(len(pushes), 3)
        self.assertEqual(self.remote_head(), original_head)
        self.assertEqual(delivery.read_json(self.runner / 'out' / delivery.RECEIPT_NAME)['status'], 'intent')

    def test_unrelated_local_commit_is_refused_without_rewriting_history(self):
        self.write(self.runner, 'another-alert.txt', 'local unapproved edit\n')
        self.git(self.runner, 'add', 'another-alert.txt')
        self.git(self.runner, 'commit', '-m', 'Unrelated local work')
        local_head = self.git(self.runner, 'rev-parse', 'HEAD').stdout.strip()
        remote_head = self.remote_head()
        ledger_path = self.write(self.runner, self.ledger_relative, {'version': 1, 'deliveries': {'intent': {}}})
        with self.assertRaisesRegex(RuntimeError, 'unrelated local commits'):
            delivery.persist_watch_paths(self.runner, [ledger_path], 'Must not be published')
        self.assertEqual(self.remote_head(), remote_head)
        self.assertEqual(self.git(self.runner, 'rev-parse', 'HEAD').stdout.strip(), local_head)
        self.assertEqual((self.runner / 'another-alert.txt').read_text(), 'local unapproved edit\n')

    def test_unrelated_staged_change_is_refused_and_preserved(self):
        self.write(self.runner, 'another-alert.txt', 'unrelated staged work\n')
        self.git(self.runner, 'add', 'another-alert.txt')
        remote_head = self.remote_head()
        ledger_path = self.write(self.runner, self.ledger_relative, {'version': 1, 'deliveries': {'intent': {}}})
        with self.assertRaisesRegex(RuntimeError, 'unrelated staged changes'):
            delivery.persist_watch_paths(self.runner, [ledger_path], 'Must not be published')
        self.assertEqual(self.remote_head(), remote_head)
        self.assertEqual(self.git(self.runner, 'diff', '--cached', '--name-only').stdout.splitlines(),
                         ['another-alert.txt'])
        self.assertEqual((self.runner / 'another-alert.txt').read_text(), 'unrelated staged work\n')


if __name__ == '__main__':
    unittest.main()
