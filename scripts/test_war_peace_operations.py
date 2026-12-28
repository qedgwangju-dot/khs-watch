#!/usr/bin/env python3
"""No-network tests for the source-coverage operational warning."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import war_peace_reconstruction_watch_operations as operations


UTC = dt.timezone.utc


def actual_run_727_coverage():
    """Shape from the observed 11/227 fail-closed production run #727."""
    news = [{'index': n, 'query': f'fixture-{n}', 'status': 'ok'} for n in range(216)]
    news.extend({'index': n, 'query': f'fixture-{n}', 'status': 'partial',
                 'coverage_issue': {'reason': 'fallback_scope_not_verified'},
                 'error': 'original source unavailable; fallback scope unverified'}
                for n in range(216, 223))
    news.extend([
        {'index': 223, 'query': 'fixture-223', 'status': 'error',
         'http': [{'status': 'error', 'error': 'HTTPError: HTTP Error 403: Forbidden'}]},
        {'index': 224, 'query': 'fixture-224', 'status': 'error',
         'http': [{'status': 'error', 'error': 'HTTPError: HTTP Error 401: Unauthorized'}]},
        {'index': 225, 'query': 'fixture-225', 'status': 'error',
         'http': [{'status': 'error', 'error': 'TimeoutError: timed out'}]},
        {'index': 226, 'query': 'fixture-226', 'status': 'error',
         'http': [{'status': 'error', 'error': 'SourcePayloadError: invalid RSS'}]},
    ])
    return {
        'complete': False,
        'phase': 'failed',
        'failure_phase': 'collection',
        'query_count': 227,
        'error': 'IncompleteCoverage: 11/227 queries incomplete',
        'news': news,
    }


class OperationsWarningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.coverage = self.root / 'coverage.json'
        self.state = self.root / 'ops_state.json'
        self.warning = self.root / 'ops_warning.txt'
        self.alert = self.root / 'alert.txt'
        self.pending = self.root / 'ops_state_pending.json'
        self.delivery = self.root / 'delivery.json'
        self.now = dt.datetime(2026, 11, 1, 8, 0, tzinfo=UTC)

    def tearDown(self):
        self.temp.cleanup()

    def write_coverage(self, value):
        self.coverage.write_text(json.dumps(value), encoding='utf-8')

    def prepare(self, when=None):
        return operations.prepare(now=when or self.now, coverage_path=self.coverage,
                                  state_path=self.state, warning_path=self.warning,
                                  pending_path=self.pending, alert_path=self.alert)

    def finalize(self):
        return operations.finalize(state_path=self.state, warning_path=self.warning,
                                   pending_path=self.pending, delivery_path=self.delivery)

    def write_matching_delivery(self):
        self.delivery.write_text(json.dumps({
            'status': 'confirmed',
            'kind': 'operational_source_coverage_warning',
            'alert_sha256': hashlib.sha256(self.warning.read_text(encoding='utf-8').strip().encode('utf-8')).hexdigest(),
        }), encoding='utf-8')

    def test_run_727_shape_creates_separate_warning_and_waits_for_receipt(self):
        self.write_coverage(actual_run_727_coverage())
        self.assertEqual(self.prepare(), 'send')
        text = self.warning.read_text(encoding='utf-8')
        self.assertIn('전쟁 알림 수집 지연·범위 미확인', text)
        self.assertIn('완전 확인: 216/227개 질의', text)
        self.assertIn('미완료: 11개', text)
        self.assertIn('HTTP 403 접근 거부: 1건', text)
        self.assertIn('HTTP 401 인증 거부: 1건', text)
        self.assertIn('수집 시간 초과: 1건', text)
        self.assertIn('대체 원천의 범위 미확인: 7건', text)
        self.assertFalse((self.root / 'alert.txt').exists())
        self.assertFalse(self.finalize())
        self.assertFalse(self.state.exists())
        self.write_matching_delivery()
        self.assertTrue(self.finalize())
        saved = json.loads(self.state.read_text(encoding='utf-8'))
        self.assertTrue(saved['active'])
        self.assertEqual(saved['last_warning_sent_at'], self.now.isoformat(timespec='seconds'))

    def test_circuit_skips_are_not_reported_as_new_http_errors(self):
        report = {
            'complete': True, 'phase': 'verified',
            'source_coverage_complete': False,
            'news': [
                {'status': 'error', 'http': [{'error': 'HTTPError: HTTP Error 429: Too Many Requests'}]},
                {'status': 'error', 'http': [{'error': 'RecordedSourceError: provider access circuit is open; host=news.google.com; retry_at_epoch=2000000000.0', 'request_disposition': 'skipped_provider_cooldown'}]},
                {'status': 'error', 'http': [{'error': 'RecordedSourceError: provider access circuit is open'}]},
                {'status': 'ok', 'rows': 0},
            ],
        }
        self.write_coverage(report)
        self.assertEqual(self.prepare(), 'send')
        text = self.warning.read_text(encoding='utf-8')
        self.assertIn('완전 확인: 1/4개 질의', text)
        self.assertIn('HTTP 429 요청 제한: 1건', text)
        self.assertIn('원천 접근 제한으로 조회 중단: 2건', text)
        self.assertNotIn('원천 응답 오류:', text)
        self.assertFalse(self.finalize())
        self.write_matching_delivery()
        self.assertTrue(self.finalize())

    def test_run_1043_overlap_warning_states_cause_counts_can_overlap(self):
        """Reproduce production warning where cause buckets exceed incomplete queries."""
        news = [{'index': n, 'query': f'fixture-{n}', 'status': 'ok'} for n in range(26)]
        for n in range(26, 230):
            http = [{'error': 'RecordedSourceError: provider access circuit is open'}]
            if n in (26, 27):
                http.append({'error': 'TimeoutError: timed out'})
            news.append({'index': n, 'query': f'fixture-{n}', 'status': 'error', 'http': http})
        for n in range(230, 234):
            row = {'index': n, 'query': f'fixture-{n}', 'status': 'partial',
                   'coverage_issue': {'reason': 'fallback_scope_not_verified'}, 'http': []}
            if n in (230, 231):
                row['http'].append({'error': 'RecordedSourceError: provider access circuit is open'})
            news.append(row)

        self.write_coverage({'complete': True, 'phase': 'verified',
                             'source_coverage_complete': False,
                             'query_count': 234, 'news': news})
        details = operations._failure_details(json.loads(self.coverage.read_text(encoding='utf-8')))
        self.assertEqual(details['query_complete'], 26)
        self.assertEqual(details['query_incomplete'], 208)
        self.assertEqual(details['causes'], {
            '대체 원천의 범위 미확인': 4,
            '수집 시간 초과': 2,
            '원천 접근 제한으로 조회 중단': 206,
        })

        self.assertEqual(self.prepare(), 'send')
        text = self.warning.read_text(encoding='utf-8')
        self.assertIn('완전 확인: 26/234개 질의', text)
        self.assertIn('미완료: 208개', text)
        self.assertIn('대체 원천의 범위 미확인: 4건', text)
        self.assertIn('수집 시간 초과: 2건', text)
        self.assertIn('원천 접근 제한으로 조회 중단: 206건', text)
        self.assertIn('원인별 건수는 중복될 수 있어 미완료 건수와 합계가 다를 수 있습니다.', text)

    def test_failure_repeats_are_throttled_for_six_hours_even_after_recovery(self):
        self.write_coverage(actual_run_727_coverage())
        self.assertEqual(self.prepare(), 'send')
        self.write_matching_delivery()
        self.assertTrue(self.finalize())

        self.write_coverage({'complete': True, 'phase': 'verified', 'news': [{'status': 'ok'}]})
        recovered = self.now + dt.timedelta(hours=1)
        self.assertEqual(self.prepare(recovered), 'recovered')
        self.assertTrue(self.finalize())
        state = json.loads(self.state.read_text(encoding='utf-8'))
        self.assertFalse(state['active'])
        self.assertEqual(state['last_warning_sent_at'], self.now.isoformat(timespec='seconds'))

        self.write_coverage(actual_run_727_coverage())
        self.assertEqual(self.prepare(self.now + dt.timedelta(hours=2)), 'throttled')
        self.assertFalse(self.warning.exists())
        self.assertTrue(self.finalize())
        self.assertTrue(json.loads(self.state.read_text(encoding='utf-8'))['active'])

        self.assertEqual(self.prepare(self.now + dt.timedelta(hours=6)), 'send')

    def test_material_coverage_halving_bypasses_six_hour_throttle(self):
        last_warning = self.now - dt.timedelta(minutes=5)
        self.state.write_text(json.dumps({
            'active': True,
            'first_seen_at': (self.now - dt.timedelta(days=1)).isoformat(timespec='seconds'),
            'last_seen_at': last_warning.isoformat(timespec='seconds'),
            'last_warning_sent_at': last_warning.isoformat(timespec='seconds'),
            'last_failure': {
                'query_total': 228,
                'query_complete': 43,
                'query_incomplete': 185,
                'statuses': {'error': 181, 'ok': 43, 'partial': 4},
                'causes': {'원천 접근 제한으로 조회 중단': 182},
            },
        }), encoding='utf-8')
        report = {
            'complete': True,
            'phase': 'verified',
            'source_coverage_complete': False,
            'coverage_level': 'partial',
            'news': ([{'status': 'ok'} for _ in range(21)]
                     + [{'status': 'error', 'http': [{'status': 'error',
                         'error': 'RecordedSourceError: provider access circuit is open'}]}
                        for _ in range(205)]
                     + [{'status': 'partial', 'coverage_issue': {
                         'reason': 'fallback_scope_not_verified'}} for _ in range(4)]),
        }
        self.write_coverage(report)

        # Observed production transition: 43/228 -> 21/230 fully checked.
        self.assertEqual(self.prepare(), 'send')
        text = self.warning.read_text(encoding='utf-8')
        self.assertIn('완전 확인: 21/230개 질의', text)
        self.assertIn('미완료: 209개', text)
        pending = json.loads(self.pending.read_text(encoding='utf-8'))
        self.assertEqual(pending['last_warning_sent_at'], self.now.isoformat(timespec='seconds'))
        self.assertEqual(pending['last_failure']['query_incomplete'], 209)

        self.write_matching_delivery()
        self.assertTrue(self.finalize())
        self.assertEqual(self.prepare(self.now + dt.timedelta(minutes=5)), 'throttled')

    def test_observed_coverage_drop_warning_discloses_early_exception(self):
        """The observed 213/230 -> 56/230 drop may warn before six hours."""
        last_check = self.now - dt.timedelta(hours=4, minutes=37, seconds=39)
        previous = {
            'query_total': 230, 'query_complete': 213, 'query_incomplete': 17,
        }
        self.state.write_text(json.dumps({
            'active': True,
            'first_seen_at': (self.now - dt.timedelta(days=1)).isoformat(timespec='seconds'),
            'last_seen_at': last_check.isoformat(timespec='seconds'),
            'last_warning_sent_at': last_check.isoformat(timespec='seconds'),
            'last_failure': previous,
        }), encoding='utf-8')
        report = {
            'complete': True, 'phase': 'verified',
            'source_coverage_complete': False, 'coverage_level': 'partial',
            'news': ([{'status': 'ok'} for _ in range(56)]
                     + [{'status': 'partial', 'coverage_issue': {
                         'reason': 'fallback_scope_not_verified'}} for _ in range(4)]
                     + [{'status': 'error', 'http': [{'status': 'error',
                         'error': 'RecordedSourceError: provider access circuit is open'}]}
                        for _ in range(170)]),
        }
        self.write_coverage(report)
        details = operations._failure_details(report)
        self.assertEqual(details['query_total'], 230)
        self.assertEqual(details['query_complete'], 56)
        elapsed = self.now - last_check
        self.assertEqual(elapsed, dt.timedelta(hours=4, minutes=37, seconds=39))
        self.assertLess(elapsed, operations.WARNING_INTERVAL)
        self.assertTrue(operations._materially_worsened(previous, details))
        self.assertEqual(self.prepare(), 'send')
        text = self.warning.read_text(encoding='utf-8')
        self.assertIn('같은 수준의 반복 경고는 6시간 간격으로 보냅니다.', text)
        self.assertIn('질의 총수 차이 10% 이내', text)
        self.assertIn('직전 확인 시점의 절반 이하', text)
        self.assertIn('6시간이 지나기 전에도 추가 운영 경고를 보낼 수 있습니다.', text)
        self.assertNotIn('최소 6시간 간격', text)

    def test_coverage_halving_is_not_compared_across_different_query_scopes(self):
        previous = {'query_total': 228, 'query_complete': 43}
        materially_different_scope = {'query_total': 180, 'query_complete': 21}
        self.assertFalse(operations._materially_worsened(previous, materially_different_scope))

    def test_semantic_verification_failure_does_not_create_source_warning(self):
        self.write_coverage({
            'complete': False,
            'phase': 'failed',
            'failure_phase': 'parse_render_verify',
            'news': [{'status': 'ok'}, {'status': 'ok'}],
            'error': 'RuntimeError: semantic validation failed',
        })
        self.assertEqual(self.prepare(), 'not_source_failure')
        self.assertFalse(self.warning.exists())
        self.assertFalse(self.pending.exists())

    def test_verified_partial_alert_retains_incident_without_duplicate_warning(self):
        report = actual_run_727_coverage()
        report.update(complete=True, phase='verified', source_coverage_complete=False,
                      coverage_level='partial')
        self.write_coverage(report)
        self.alert.write_text('verified partial situation alert', encoding='utf-8')
        self.assertEqual(self.prepare(), 'partial_alert')
        self.assertFalse(self.warning.exists())
        self.assertTrue(self.finalize())
        state = json.loads(self.state.read_text(encoding='utf-8'))
        self.assertTrue(state['active'])
        self.assertEqual(state['last_failure']['query_incomplete'], 11)
        self.assertIsNone(state['last_warning_sent_at'])
        self.alert.unlink()
        self.assertEqual(self.prepare(self.now + dt.timedelta(minutes=5)), 'send')
        self.assertTrue(self.warning.exists())
        self.assertIn('이번 실행에서는 새로 발송할 검증된 상황이 없으며',
                      self.warning.read_text(encoding='utf-8'))

    def test_collection_failure_without_query_statuses_is_labeled_unverified(self):
        self.write_coverage({
            'complete': False,
            'phase': 'failed',
            'failure_phase': 'collection',
            'error': 'IncompleteCoverage: no source queries configured',
        })
        self.assertEqual(self.prepare(), 'send')
        text = self.warning.read_text(encoding='utf-8')
        self.assertIn('질의별 상태 증거 없음', text)
        self.assertIn('미완료 질의 수: 확인 불가', text)

    def test_absent_coverage_and_corrupt_state_fail_closed(self):
        self.assertEqual(self.prepare(), 'none')
        self.write_coverage(actual_run_727_coverage())
        self.state.write_text('not-json', encoding='utf-8')
        with self.assertRaises(json.JSONDecodeError):
            self.prepare()
        self.assertFalse(self.warning.exists())

    def test_workflow_reuses_existing_sender_and_keeps_five_minute_schedule(self):
        workflow = (operations.ROOT / '.github/workflows/war-peace-reconstruction-telegram-watch.yml').read_text(encoding='utf-8')
        sender = workflow.split('- name: Send Telegram alert', 1)[1].split('- name: Finalize state after confirmed delivery', 1)[0]
        self.assertIn('out/war_peace_reconstruction_alert.txt', sender)
        self.assertIn('out/war_peace_reconstruction_ops_warning.txt', sender)
        self.assertIn('secrets.WAR_PEACE_TELEGRAM_BOT_TOKEN', sender)
        delivery = (operations.ROOT / 'scripts/war_peace_reconstruction_watch_delivery.py').read_text(encoding='utf-8')
        self.assertEqual(workflow.count('war_peace_reconstruction_watch_delivery.py --deliver'), 1)
        self.assertEqual(delivery.count('bot{token}/sendMessage'), 1)
        # Same five-minute cadence, offset to avoid the top-of-hour scheduler peak.
        self.assertIn('cron: "2-57/5 * * * *"', workflow)
        # A no-send push is exclusively an offline regression. It must not
        # add another 227-query live source burst and trigger rate limiting.
        collection = workflow.split('- name: Check war peace reconstruction conditions', 1)[1].split('- name: Prepare source coverage operational warning', 1)[0]
        warnings = workflow.split('- name: Prepare source coverage operational warning', 1)[1].split('- name: Publish status summary', 1)[0]
        self.assertIn("if: env.DRY_RUN != 'true'", collection)
        self.assertIn("if: always() && env.DRY_RUN != 'true'", warnings)
        self.assertIn('WAR_SOURCE_BACKOFF_PATH: data/war_peace_reconstruction_watch_source_backoff.json', collection)
        cooldown = workflow.split('- name: Commit source access cooldown state', 1)[1].split('- name: Upload verification artifacts', 1)[0]
        self.assertIn("hashFiles('out/war_peace_reconstruction_source_backoff_pending.json') != ''", cooldown)
        self.assertIn("env.TELEGRAM_TEST != 'true'", cooldown)
        self.assertIn('war_peace_reconstruction_watch_delivery.py --commit-data backoff', cooldown)
        self.assertNotIn('sendMessage', cooldown)
        self.assertGreater(workflow.index('- name: Commit source access cooldown state'),
                           workflow.index('- name: Finalize state after confirmed delivery'))
        self.assertLess(workflow.index('- name: Preserve delivery proof before state writes'),
                        workflow.index('- name: Finalize state after confirmed delivery'))
        self.assertIn("steps.recover_delivery.outcome == 'success'", sender)

    def test_operational_state_links_to_actual_run_without_claiming_delivery(self):
        from unittest.mock import patch
        self.write_coverage(actual_run_727_coverage())
        with patch.dict('os.environ', {'GITHUB_RUN_ID': '12345', 'WAR_WATCH_CODE_SHA': 'a' * 40}):
            self.assertEqual(self.prepare(), 'send')
        pending = json.loads(self.pending.read_text(encoding='utf-8'))
        self.assertEqual(pending['source_run_id'], '12345')
        self.assertEqual(pending['source_code_sha'], 'a' * 40)
        self.assertFalse(self.finalize())
        self.assertFalse(self.state.exists())
        self.write_matching_delivery()
        self.assertTrue(self.finalize())


if __name__ == '__main__':
    unittest.main()
