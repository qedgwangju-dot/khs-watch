#!/usr/bin/env python3
"""Offline collection/replay/deadline tests. No network or Telegram allowed."""
from __future__ import annotations

import datetime as dt
import base64
import hashlib
import json
import multiprocessing as mp
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
import urllib.request
from unittest.mock import patch
from email.utils import format_datetime

import war_peace_reconstruction_watch as source_watch
import war_peace_reconstruction_watch_runtime as runtime


def forbidden(*args, **kwargs):
    raise AssertionError('live network/send prohibited in offline tests')


class SourcePayloadError(ValueError):
    def __init__(self, body):
        super().__init__('expected RSS/Atom')
        self.response_body = body


def fake_watch(root, queries, *, req=None, news=None):
    root = Path(root)
    out = root / 'out'
    out.mkdir()
    state = root / 'state.json'
    state.write_text('{"seen":["confirmed-old"]}')
    watch = SimpleNamespace(OUT=out, ALERT=out/'alert.txt', PENDING=out/'pending.json',
                            SUMMARY=out/'summary.md', STATE=state, QUERIES=queries)
    watch.req = req or (lambda url, timeout=20: url.encode())
    watch.google_news = news or (lambda query: ([{'raw': watch.req(query)}], None))
    return watch


class _Response:
    def __init__(self, body):
        self.body = body
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        return False
    def read(self):
        return self.body


class _SlowHostOpener:
    def __init__(self, body):
        self.body = body
        self.calls = []
    def open(self, request, timeout):
        self.calls.append((request.full_url, timeout))
        if timeout < 20:
            raise TimeoutError('TLS handshake timed out at configured source timeout')
        return _Response(self.body)


class _OneTimeoutOpener:
    def __init__(self, body):
        self.body = body
        self.calls = []
    def open(self, request, timeout):
        self.calls.append((request.full_url, timeout))
        if len(self.calls) == 1:
            raise TimeoutError('TLS handshake timed out on first attempt')
        return _Response(self.body)


class RequestTimeoutBudgetTests(unittest.TestCase):
    def test_recorded_slow_direct_hosts_get_20_second_budget_without_changing_source(self):
        cases = (
            ('https://api.gdeltproject.org/api/v2/doc/doc?query=Ukraine&format=json',
             b'{"articles":[]}'),
            ('https://en.kremlin.ru/events/president/news',
             b'<html><body>fixture</body></html>'),
        )
        for url, body in cases:
            with self.subTest(url=url):
                opener = _SlowHostOpener(body)
                with patch.object(source_watch.urllib.request, 'build_opener', return_value=opener):
                    self.assertEqual(source_watch.req(url, timeout=20), body)
                self.assertEqual(opener.calls, [(url, 20)])

    def test_retry_stays_on_same_url_and_uses_ten_seconds_for_recorded_slow_hosts(self):
        for url, body in (
            ('https://api.gdeltproject.org/api/v2/doc/doc?query=Ukraine&format=json',
             b'{"articles":[]}'),
            ('https://en.kremlin.ru/events/president/news',
             b'<html><body>fixture</body></html>'),
        ):
            with self.subTest(url=url):
                opener = _OneTimeoutOpener(body)
                with patch.object(source_watch.urllib.request, 'build_opener', return_value=opener):
                    self.assertEqual(source_watch.req(url, timeout=20), body)
                self.assertEqual(opener.calls, [(url, 20), (url, 10)])

    def test_unaffected_hosts_keep_the_existing_ten_second_first_attempt(self):
        url = 'https://apnews.com/hub/world-news'
        body = b'<html><body>fixture</body></html>'
        opener = _OneTimeoutOpener(body)
        with patch.object(source_watch.urllib.request, 'build_opener', return_value=opener):
            self.assertEqual(source_watch.req(url, timeout=20), body)
        self.assertEqual(opener.calls, [(url, 10), (url, 5)])


class DirectCoverageTests(unittest.TestCase):
    def test_actual_timeout_patterns_do_not_count_cross_source_fallback_as_full(self):
        for query, direct, alternate in (
            ('direct-kremlin-news', 'en.kremlin.ru', 't.me'),
            ('direct-kremlin-transcripts', 'en.kremlin.ru', 't.me'),
            ('direct-gdelt-ukraine', 'api.gdeltproject.org', 'bing.com'),
            ('direct-gdelt-iran', 'api.gdeltproject.org', 'bing.com'),
            ('ap-direct-world-rss', 'apnews.com', 'news.google.com'),
            ('__TRUMP_TRUTH_SOCIAL_ENERGY_CEASEFIRE__', 'truthsocial.com', 'news.google.com'),
        ):
            with self.subTest(query=query):
                attempts = [{'host': direct, 'status': 'error'},
                            {'host': alternate, 'status': 'ok'}]
                self.assertEqual(runtime._unverified_direct_fallback(query, attempts), direct)

    def test_original_host_recovery_and_unrelated_fallback_keep_existing_behavior(self):
        attempts = [{'host': 'en.kremlin.ru', 'status': 'error'},
                    {'host': 'en.kremlin.ru', 'status': 'ok'}]
        self.assertIsNone(runtime._unverified_direct_fallback('direct-kremlin-news', attempts))
        attempts = [{'host': 'primary.example', 'status': 'error'},
                    {'host': 'fallback.example', 'status': 'ok'}]
        self.assertIsNone(runtime._unverified_direct_fallback('ordinary-query', attempts))
        self.assertIsNone(runtime._unverified_direct_fallback('direct-kremlin-news', []))


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.network = patch.object(urllib.request, 'urlopen', forbidden)
        self.network.start()

    def tearDown(self):
        self.network.stop()
        self.temporary.cleanup()

    def collect(self, watch, seconds=2, workers=3):
        report = {'complete': False}
        path = watch.OUT/'coverage.json'
        queries, traces = runtime.prefetch(watch, report, path, seconds=seconds, workers=workers,
                                          payload_retry_delay=0)
        return queries, traces, report

    def test_google_news_requests_are_paced_across_workers(self):
        # A 429 from one shared provider must not be encouraged by parallel bursts.
        def timed_request(url, timeout=20):
            return f'{time.monotonic():.6f}'.encode()
        watch = fake_watch(self.root, ['one', 'two', 'three'], req=timed_request)
        def news(query):
            url = 'https://news.google.com/rss/search?q=' + query
            return [{'raw': watch.req(url)}], None
        watch.google_news = news
        report = {'complete': False}
        _, traces = runtime.prefetch(
            watch, report, watch.OUT/'coverage.json',
            seconds=3, workers=3, payload_retry_delay=0, google_interval=0.08,
        )
        stamps = sorted(float(item[2]) for group in traces.values() for item in group
                        if item[3] is None)
        self.assertEqual(len(stamps), 3)
        self.assertGreaterEqual(min(b - a for a, b in zip(stamps, stamps[1:])), 0.055)
        self.assertEqual(report['google_news_min_interval_seconds'], 0.08)

    def test_recent_google_429_adapts_spacing_without_reducing_queries(self):
        queries = list(range(230))
        now = 1795940000.0
        self.assertEqual(runtime._google_interval_for_run(queries, 360, {}, now), 0.9)
        recent = {'news.google.com': {'code': 429, 'observed_epoch': now - 60, 'denials': 1}}
        self.assertEqual(runtime._google_interval_for_run(queries, 360, recent, now), 1.2)
        recent['news.google.com']['denials'] = 3
        self.assertEqual(runtime._google_interval_for_run(queries, 360, recent, now), 1.4)
        self.assertEqual(runtime._google_interval_for_run(queries, 5, recent, now), 0.0)
        self.assertEqual(runtime._google_interval_for_run(queries, 360, recent, now + 86401), 0.9)

    def test_gdelt_requests_have_independent_shared_spacing(self):
        watch = fake_watch(self.root, ['one', 'two', 'three'],
                           req=lambda url, timeout=20: str(time.monotonic()).encode())
        def news(query):
            return [{'raw': watch.req('https://api.gdeltproject.org/api/v2/doc/doc?query=' + query)}], None
        watch.google_news = news
        report = {}
        _, traces = runtime.prefetch(
            watch, report, watch.OUT/'coverage.json', seconds=3, workers=3,
            google_interval=0, gdelt_interval=0.08)
        stamps = sorted(float(t[2]) for group in traces.values() for t in group if t[3] is None)
        self.assertEqual(len(stamps), 3)
        self.assertGreaterEqual(min(b - a for a, b in zip(stamps, stamps[1:])), 0.055)
        self.assertEqual(report['gdelt_min_interval_seconds'], 0.08)

    def test_gdelt_bing_candidates_replay_without_claiming_missing_source_coverage(self):
        from urllib.error import HTTPError
        queries = ['direct-gdelt-ukraine', 'direct-gdelt-iran', 'good']
        watch = fake_watch(self.root, queries)
        primary = 'https://api.gdeltproject.org/api/v2/doc/doc?query=fixture&format=json'
        alternate = 'https://www.bing.com/news/search?q=fixture&format=RSS'
        valid = b'<rss><channel><title>Bing</title><item><title>Fixture peace talks</title><link>https://example.com/news</link><pubDate>Sun, 29 Nov 2026 08:00:00 GMT</pubDate></item></channel></rss>'
        calls = mp.get_context('fork').Value('i', 0)
        def req(url, timeout=20):
            if url == primary:
                with calls.get_lock():
                    calls.value += 1
                raise HTTPError(url, 429, 'fixture denial', {}, None)
            if url == alternate:
                return valid
            return b'other independent source'
        def news(query):
            if query == 'good':
                return [{'raw': watch.req('https://other.example/feed')}], None
            try:
                watch.req(primary)
            except Exception:
                return [{'raw': watch.req(alternate), 'source': 'Bing News'}], None
            return [], 'unexpected primary'
        watch.req, watch.google_news = req, news
        report = {}
        order, traces = runtime.prefetch(
            watch, report, watch.OUT/'coverage.json', seconds=3, workers=1,
            allow_partial=True, replay_independent_fallback=True)
        self.assertEqual(calls.value, 1)
        self.assertEqual([x['status'] for x in report['news']], ['partial', 'partial', 'ok'])
        self.assertEqual(report['incomplete_query_indices'], [0, 1])
        self.assertEqual(report['independent_fallback_replay_indices'], [0, 1])
        self.assertFalse(report['source_coverage_complete'])
        self.assertEqual(set(traces), {0, 1, 2})
        self.assertIn('원천 1/3', runtime._partial_notice(report))
        self.assertIn('원래 원천의 수집 범위는 미확인', runtime._partial_notice(report))
        with self.assertRaises(runtime.IncompleteCoverage):
            runtime.install_replay(watch, order, traces, missing_indices=[0, 1])
        watch.req = forbidden
        restore, verify = runtime.install_replay(
            watch, order, traces, missing_indices=[0, 1], independent_fallback_indices=[0, 1])
        try:
            rows = [watch.google_news(q)[0] for q in order]
            verify()
        finally:
            restore()
        self.assertEqual(rows[0][0]['raw'], valid)
        self.assertEqual(rows[1][0]['source'], 'Bing News')
        self.assertEqual(watch.STATE.read_text(), '{"seen":["confirmed-old"]}')
        self.assertFalse(runtime._independent_gdelt_fallback('direct-kremlin-news', traces[0]))
        self.assertFalse(runtime._independent_gdelt_fallback(
            queries[0], [(primary, 20, None, 'denied'), (alternate, 20, b'<html>error</html>', None)]))
        with self.assertRaises(runtime.IncompleteCoverage):
            runtime.install_replay(watch, order,
                                   dict(traces), missing_indices=[0, 1],
                                   independent_fallback_indices=[0])

    def test_broad_and_independent_queries_precede_historical_queries_without_reordering_replay(self):
        from urllib.error import HTTPError
        broad_original = 'site:ft.com (Iran OR Ukraine) (peace OR ceasefire) when:6h'
        broad_current = broad_original.replace('when:6h', 'when:1d')
        independent = 'direct-ukraine-president-rss'
        queries = ['old-specialized-1', 'old-specialized-2', independent, broad_current]
        watch = fake_watch(self.root, queries)
        watch.CORE_NEWS_QUERIES = (broad_original,)
        calls = mp.get_context('fork').Array('i', [0, 0, 0, 0])
        def req(url, timeout=20):
            if url.startswith('https://official.example/'):
                with calls.get_lock():
                    calls[3] += 1
                return b'official'
            with calls.get_lock():
                calls[0] += 1
                number = calls[0]
            if number > 1:
                raise HTTPError(url, 429, 'fixture rate limited', {}, None)
            return b'first broad result'
        def news(query):
            if query == independent:
                return [{'query': query, 'raw': watch.req('https://official.example/rss')}], None
            try:
                raw = watch.req('https://news.google.com/rss/search?q=' + str(queries.index(query)))
            except Exception as exc:
                return [], str(exc)
            return [{'query': query, 'raw': raw}], None
        watch.req, watch.google_news = req, news
        report = {}
        order, traces = runtime.prefetch(watch, report, watch.OUT/'coverage.json',
                                         workers=1, seconds=3, google_interval=0,
                                         allow_partial=True)
        self.assertEqual(order, queries)
        self.assertEqual(report['initial_dispatch_order'], [3, 2, 0, 1])
        self.assertEqual(set(traces), {2, 3})
        self.assertEqual(report['incomplete_query_indices'], [0, 1])
        self.assertEqual(list(calls), [2, 0, 0, 1])
        watch.req = forbidden
        restore, verify = runtime.install_replay(watch, order, traces, missing_indices=[0, 1])
        try:
            rows = [watch.google_news(query)[0] for query in queries]
            verify()
        finally:
            restore()
        self.assertEqual(rows[:2], [[], []])
        self.assertEqual(rows[2][0]['raw'], b'official')
        self.assertEqual(rows[3][0]['raw'], b'first broad result')
        self.assertEqual(watch.STATE.read_text(), '{"seen":["confirmed-old"]}')

    def test_all_queries_parallel_and_ordered_replay_preserves_parent_signals(self):
        watch = fake_watch(self.root, ['slow-deep', 'fast-normal', 'late-material'])
        bucket = []
        def req(url, timeout=20):
            time.sleep(0.04 if url == 'slow-deep' else 0.002)
            return url.encode()
        def news(query):
            raw = watch.req(query)
            bucket.append(query)
            return [{'raw': raw, 'signals': list(bucket)}], None
        watch.req, watch.google_news = req, news
        queries, traces, report = self.collect(watch)
        self.assertEqual(bucket, [])  # workers never mutate parent parser globals
        self.assertEqual(len(report['news']), 3)
        self.assertTrue(all(x['status'] == 'ok' for x in report['news']))
        watch.req = forbidden  # replay must make zero HTTP requests
        restore, verify = runtime.install_replay(watch, queries, traces)
        try:
            rows = [watch.google_news(q)[0][0] for q in queries]
            verify()
        finally:
            restore()
        self.assertEqual(bucket, queries)
        self.assertEqual(rows[-1]['signals'], queries)
        self.assertEqual(rows[-1]['raw'], b'late-material')

    def test_existing_failed_primary_and_successful_fallback_replayed(self):
        watch = fake_watch(self.root, ['fallback'])
        def req(url, timeout=20):
            if url == 'primary':
                raise OSError('primary unavailable')
            return b'fallback material'
        def news(query):
            try:
                result = watch.req('primary')
            except Exception:
                result = watch.req('fallback')
            return [{'raw': result}], None
        watch.req, watch.google_news = req, news
        queries, traces, report = self.collect(watch)
        self.assertEqual(report['news'][0]['requests'], 2)
        self.assertTrue(report['news'][0]['fallback_recovered'])
        self.assertEqual([h['status'] for h in report['news'][0]['http']], ['error', 'ok'])
        watch.req = forbidden
        restore, verify = runtime.install_replay(watch, queries, traces)
        try:
            self.assertEqual(watch.google_news('fallback')[0][0]['raw'], b'fallback material')
            verify()
        finally:
            restore()

    def test_direct_origin_timeout_with_different_fallback_holds_collection(self):
        watch = fake_watch(self.root, ['direct-kremlin-news'])
        def req(url, timeout=20):
            if 'en.kremlin.ru' in url:
                raise TimeoutError('actual direct-source timeout pattern')
            return b'fallback material'
        def news(query):
            try:
                result = watch.req('https://en.kremlin.ru/events/president/news/page/1')
            except Exception:
                result = watch.req('https://t.me/s/news_kremlin')
            return [{'raw': result}], None
        watch.req, watch.google_news = req, news
        with self.assertRaises(runtime.IncompleteCoverage):
            self.collect(watch, workers=1)
        record = json.loads((watch.OUT/'coverage.json').read_text())['news'][0]
        self.assertEqual(record['status'], 'partial')
        self.assertEqual(record['coverage_issue']['original_host'], 'en.kremlin.ru')
        self.assertTrue(record['fallback_recovered'])

    def test_denied_primary_malformed_fallback_recovers_without_retrying_denial(self):
        from urllib.error import HTTPError
        watch = fake_watch(self.root, ['fallback'])
        calls = mp.get_context('fork').Array('i', [0, 0])
        valid = b'<rss><channel/></rss>'
        def req(url, timeout=20):
            index = 0 if 'api.gdeltproject.org' in url else 1
            with calls.get_lock():
                calls[index] += 1
                attempt = calls[index]
            if index == 0:
                raise HTTPError(url, 429, 'rate limited', {}, None)
            if attempt == 1:
                raise SourcePayloadError(b'<html><body/></html>')
            return valid
        def news(query):
            try:
                raw = watch.req('https://api.gdeltproject.org/api/v2/doc/doc?format=json')
            except Exception:
                try:
                    raw = watch.req('https://www.bing.com/news/search?q=fixture&format=RSS')
                except Exception:
                    return [], 'GDELT: HTTPError'
            return [{'raw': raw}], None
        watch.req, watch.google_news = req, news
        queries, traces, report = self.collect(watch, workers=1)
        self.assertEqual(list(calls), [1, 2])
        record = report['news'][0]
        self.assertEqual(record['status'], 'ok')
        self.assertTrue(record['fallback_recovered'])
        self.assertEqual(record['payload_retry_attempts'], 1)
        self.assertEqual(record['initial_attempt']['status'], 'error')
        self.assertEqual(report['blocked_providers']['api.gdeltproject.org']['code'], 429)
        self.assertEqual(record['http'][-1]['status'], 'ok')
        watch.req = forbidden
        restore, verify = runtime.install_replay(watch, queries, traces)
        try:
            self.assertEqual(watch.google_news('fallback')[0][0]['raw'], valid)
            verify()
        finally:
            restore()

    def test_empty_success_and_expired_no_request_sentinel_retained(self):
        watch = fake_watch(self.root, ['empty', 'expired'])
        watch.google_news = lambda q: ((watch.req(q) and []) if q == 'empty' else [], None)
        queries, traces, report = self.collect(watch)
        self.assertEqual(queries, ['empty', 'expired'])
        self.assertEqual(traces[1], [])
        self.assertTrue(all(x['status'] == 'ok' for x in report['news']))

    def test_one_failed_source_is_not_partial_success(self):
        watch = fake_watch(self.root, ['good', 'bad'])
        watch.google_news = lambda q: ([], 'source error' if q == 'bad' else None)
        with self.assertRaises(runtime.IncompleteCoverage):
            self.collect(watch)
        report = json.loads((watch.OUT/'coverage.json').read_text())
        self.assertEqual([x['status'] for x in report['news']], ['ok', 'error'])
        self.assertFalse(report['complete'])

    def test_partial_opt_in_excludes_denied_and_scope_unverified_queries(self):
        from urllib.error import HTTPError
        queries = ['good', 'reuters-sitemap:0', 'ap-direct-world-rss', 'direct-kremlin-news']
        watch = fake_watch(self.root, queries)

        def req(url, timeout=20):
            if 'reuters.com' in url:
                raise HTTPError(url, 401, 'unauthorized', {}, None)
            if 'apnews.com' in url:
                raise HTTPError(url, 403, 'forbidden', {}, None)
            if 'en.kremlin.ru' in url:
                raise TimeoutError('direct source timed out')
            return b'valid source bytes'

        def news(query):
            url = {'good': 'https://news.google.com/rss/search?q=good',
                   'reuters-sitemap:0': 'https://www.reuters.com/arc/outboundfeeds/news-sitemap/',
                   'ap-direct-world-rss': 'https://apnews.com/hub/world-news?format=rss',
                   'direct-kremlin-news': 'https://en.kremlin.ru/events/president/news/page/1'}[query]
            try:
                value = watch.req(url)
            except Exception as exc:
                if query == 'direct-kremlin-news':
                    return [{'raw': watch.req('https://t.me/s/news_kremlin')}], None
                return [], type(exc).__name__
            return [{'raw': value}], None

        watch.req, watch.google_news = req, news
        report = {'complete': False}
        q, traces = runtime.prefetch(watch, report, watch.OUT/'coverage.json',
                                     seconds=3, workers=2, payload_retry_delay=0,
                                     allow_partial=True)
        self.assertEqual(q, queries)
        self.assertEqual([x['status'] for x in report['news']],
                         ['ok', 'error', 'error', 'partial'])
        self.assertEqual(report['incomplete_query_indices'], [1, 2, 3])
        self.assertFalse(report['source_coverage_complete'])
        self.assertEqual(set(traces), {0})
        self.assertIn('원천 1/4', runtime._partial_notice(report))
        watch.req = forbidden
        restore, verify = runtime.install_replay(watch, q, traces, missing_indices=[1, 2, 3])
        try:
            rows = [watch.google_news(query)[0] for query in q]
            verify()
        finally:
            restore()
        self.assertEqual(len(rows[0]), 1)
        self.assertEqual(rows[1:], [[], [], []])

    def test_run_739_failure_map_keeps_all_14_queries_out_of_partial_replay(self):
        fixture = Path(__file__).resolve().parents[1]/'tests/fixtures/war_run_739_incomplete.json'
        incident = json.loads(fixture.read_text(encoding='utf-8'))
        self.assertEqual(incident['query_total'], 227)
        missing = {item['index'] for item in incident['incomplete']}
        self.assertEqual(len(missing), 14)
        queries = [f'run-739-query-{index}' for index in range(227)]
        watch = fake_watch(self.root, queries)
        watch.google_news = lambda query: ([{'query': query}], None)
        watch.req = forbidden
        traces = {index: [] for index in range(227) if index not in missing}
        restore, verify = runtime.install_replay(watch, queries, traces, missing_indices=missing)
        try:
            returned = [watch.google_news(query)[0] for query in queries]
            verify()
        finally:
            restore()
        self.assertEqual(sum(bool(rows) for rows in returned), 213)
        self.assertTrue(all(not returned[index] for index in missing))

    def test_malformed_rss_recovers_once_after_initial_batch_and_replays_only_verified_bytes(self):
        watch = fake_watch(self.root, ['https://source.example/?format=rss', 'https://healthy.example/'])
        calls = mp.get_context('fork').Value('i', 0)
        original = b'<html>temporarily unavailable</html>'
        valid = b'<rss><channel/></rss>'
        def req(url, timeout=20):
            if 'source.example' in url:
                with calls.get_lock():
                    calls.value += 1
                    attempt = calls.value
                if attempt == 1:
                    raise SourcePayloadError(original)
            return valid
        watch.req = req
        queries, traces, report = self.collect(watch, workers=1)
        self.assertEqual(calls.value, 2)
        record = report['news'][0]
        self.assertEqual(record['status'], 'ok')
        self.assertNotIn('error', record)
        self.assertEqual(report['payload_retry_queries'], [0])
        failure = record['initial_attempt']['http'][0]
        self.assertEqual(base64.b64decode(failure['response_body_base64']), original)
        self.assertEqual(failure['sha256'], hashlib.sha256(original).hexdigest())
        watch.req = forbidden
        restore, verify = runtime.install_replay(watch, queries, traces)
        try:
            self.assertEqual([watch.google_news(q)[0][0]['raw'] for q in queries], [valid, valid])
            verify()
        finally:
            restore()
        self.assertEqual(json.loads(watch.STATE.read_text())['seen'], ['confirmed-old'])

    def test_persistently_malformed_rss_still_fails_after_only_one_recovery_attempt(self):
        watch = fake_watch(self.root, ['https://source.example/?format=rss'])
        calls = mp.get_context('fork').Value('i', 0)
        def req(url, timeout=20):
            with calls.get_lock(): calls.value += 1
            raise SourcePayloadError(b'<html>unavailable</html>')
        watch.req = req
        with self.assertRaises(runtime.IncompleteCoverage): self.collect(watch)
        self.assertEqual(calls.value, 2)
        report = json.loads((watch.OUT/'coverage.json').read_text())
        self.assertEqual(report['news'][0]['status'], 'error')
        self.assertEqual(report['news'][0]['payload_retry_attempts'], 1)
        self.assertFalse(report['complete'])

    def test_successful_response_in_same_execution_is_not_refetched_or_replaced(self):
        watch = fake_watch(self.root, ['group'])
        calls = mp.get_context('fork').Array('i', [0, 0])
        valid = b'<rss><channel/></rss>'
        def req(url, timeout=20):
            index = 0 if 'healthy' in url else 1
            with calls.get_lock():
                calls[index] += 1
                attempt = calls[index]
            if index == 0 and attempt > 1:
                raise AssertionError('successful current response must not be refetched')
            if index == 1 and attempt == 1:
                raise SourcePayloadError(b'<html>unavailable</html>')
            return valid
        watch.req = req
        watch.google_news = lambda q: ([{'first':watch.req('https://healthy.example/?format=rss'),
                                        'second':watch.req('https://recover.example/?format=rss')}], None)
        queries, traces, report = self.collect(watch, workers=1)
        self.assertEqual(list(calls), [1, 2])
        record = report['news'][0]
        self.assertEqual(record['status'], 'ok')
        self.assertEqual(record['reused_success_requests'], 1)
        self.assertTrue(record['http'][0]['reused_from_initial_attempt'])
        self.assertEqual(record['http'][0]['sha256'], record['initial_attempt']['http'][0]['sha256'])
        self.assertNotIn('reused_from_initial_attempt', record['http'][1])
        watch.req = forbidden
        restore, verify = runtime.install_replay(watch, queries, traces)
        try:
            self.assertEqual(watch.google_news('group')[0][0], {'first':valid, 'second':valid})
            verify()
        finally:
            restore()

    def test_duplicate_url_occurrences_do_not_reuse_a_failed_body(self):
        watch = fake_watch(self.root, ['group'])
        calls = mp.get_context('fork').Value('i', 0)
        first, recovered = b'<rss><channel><title>first</title></channel></rss>', b'<rss><channel><title>recovered</title></channel></rss>'
        def req(url, timeout=20):
            with calls.get_lock():
                calls.value += 1
                attempt = calls.value
            if attempt == 2: raise SourcePayloadError(b'<html>unavailable</html>')
            return first if attempt == 1 else recovered
        watch.req = req
        url = 'https://source.example/?format=rss'
        watch.google_news = lambda q: ([{'first':watch.req(url), 'second':watch.req(url)}], None)
        queries, traces, report = self.collect(watch, workers=1)
        self.assertEqual(calls.value, 3)
        self.assertEqual(report['news'][0]['reused_success_requests'], 1)
        watch.req = forbidden
        restore, verify = runtime.install_replay(watch, queries, traces)
        try:
            self.assertEqual(watch.google_news('group')[0][0], {'first':first, 'second':recovered})
            verify()
        finally:
            restore()

    def test_recovery_retry_cannot_extend_total_deadline_or_leave_a_worker(self):
        watch = fake_watch(self.root, ['https://source.example/?format=rss'])
        calls = mp.get_context('fork').Value('i', 0)
        before = {p.pid for p in mp.active_children()}
        def req(url, timeout=20):
            with calls.get_lock():
                calls.value += 1
                attempt = calls.value
            if attempt == 1: raise SourcePayloadError(b'<html>unavailable</html>')
            time.sleep(60)
        watch.req = req
        started = time.monotonic()
        with self.assertRaises(runtime.IncompleteCoverage): self.collect(watch, seconds=0.6, workers=1)
        self.assertLess(time.monotonic()-started, 2)
        self.assertEqual(calls.value, 2)
        self.assertEqual({p.pid for p in mp.active_children()}, before)
        report = json.loads((watch.OUT/'coverage.json').read_text())
        self.assertEqual(report['news'][0]['status'], 'deadline')
        self.assertEqual(report['news'][0]['initial_attempt']['status'], 'error')

    def test_stalled_source_bounded_and_no_orphan(self):
        watch = fake_watch(self.root, ['stalled', 'not-started'])
        watch.google_news = lambda q: (time.sleep(60), None)
        before = {p.pid for p in mp.active_children()}
        started = time.monotonic()
        with self.assertRaises(runtime.IncompleteCoverage):
            self.collect(watch, seconds=0.1, workers=1)
        self.assertLess(time.monotonic()-started, 2)
        self.assertEqual({p.pid for p in mp.active_children()}, before)
        report = json.loads((watch.OUT/'coverage.json').read_text())
        self.assertEqual([x['status'] for x in report['news']], ['deadline', 'not_started_deadline'])

    def test_replay_error_swallowed_by_legacy_parser_still_fails(self):
        watch = fake_watch(self.root, ['q'])
        def news(q):
            try:
                watch.req('uncollected')
            except Exception:
                pass
            return [], None
        watch.google_news = news
        restore, _ = runtime.install_replay(watch, ['q'], {0: []})
        try:
            with self.assertRaises(runtime.IncompleteCoverage):
                watch.google_news('q')
        finally:
            restore()

    def test_changed_query_order_and_skipped_query_fail(self):
        watch = fake_watch(self.root, ['q'])
        restore, verify = runtime.install_replay(watch, ['q'], {0: []})
        try:
            with self.assertRaises(runtime.IncompleteCoverage):
                verify()
            with self.assertRaises(runtime.IncompleteCoverage):
                watch.google_news('different')
        finally:
            restore()

    def test_supervisor_success_requires_all_replayed_and_verified(self):
        watch = fake_watch(self.root, ['one', 'two'])
        def run():
            for query in watch.QUERIES:
                watch.google_news(query)
            watch.ALERT.write_text('verified alert')
            watch.PENDING.write_text('{"ids":["new"]}')
            watch.SUMMARY.write_text('complete')
        self.assertEqual(runtime.run_bounded(watch, run, total_seconds=3, collection_seconds=1), 0)
        report = json.loads((watch.OUT/'war_peace_reconstruction_coverage.json').read_text())
        self.assertTrue(report['complete'])
        self.assertTrue(watch.ALERT.exists())
        self.assertEqual(json.loads(watch.STATE.read_text())['seen'], ['confirmed-old'])

    def test_partial_supervisor_labels_verified_rows_and_retains_missing_coverage(self):
        watch = fake_watch(self.root, ['good', 'bad'])
        watch.google_news = lambda query: ([{'query': query}], None) if query == 'good' else ([], 'source denied')
        watch.build_alert = lambda: '🚨 <b>전쟁 상황</b>\n검증된 새 기사\n'

        def run():
            rows = [watch.google_news(query)[0] for query in watch.QUERIES]
            self.assertEqual([len(group) for group in rows], [1, 0])
            watch.ALERT.write_text(watch.build_alert(), encoding='utf-8')
            watch.PENDING.write_text('{"ids":["verified-new"]}', encoding='utf-8')

        self.assertEqual(runtime.run_bounded(watch, run, total_seconds=3,
                                             collection_seconds=1, allow_partial=True), 0)
        report = json.loads((watch.OUT/'war_peace_reconstruction_coverage.json').read_text())
        self.assertTrue(report['complete'])
        self.assertFalse(report['source_coverage_complete'])
        self.assertEqual(report['coverage_level'], 'partial')
        self.assertEqual(report['incomplete_query_indices'], [1])
        text = watch.ALERT.read_text(encoding='utf-8')
        self.assertIn('부분 확인 전쟁 상황 알림 · 원천 1/2', text)
        self.assertIn('검증된 새 기사', text)
        self.assertNotIn('source denied', text)
        self.assertEqual(json.loads(watch.STATE.read_text())['seen'], ['confirmed-old'])

    def test_supervisor_uses_gdelt_alternate_only_as_partial_discovery(self):
        from urllib.error import HTTPError
        primary = 'https://api.gdeltproject.org/api/v2/doc/doc?query=fixture&format=json'
        alternate = 'https://www.bing.com/news/search?q=fixture&format=RSS'
        valid = b'<rss><channel><title>Bing</title><item><title>Fixture peace talks</title><link>https://example.com/news</link></item></channel></rss>'
        watch = fake_watch(self.root, ['direct-gdelt-ukraine', 'good'])
        calls = mp.get_context('fork').Value('i', 0)

        def req(url, timeout=20):
            if url == primary:
                with calls.get_lock():
                    calls.value += 1
                raise HTTPError(url, 429, 'fixture denial', {}, None)
            if url == alternate:
                return valid
            return b'other source'

        def news(query):
            if query == 'good':
                return [{'raw': watch.req('https://other.example/feed')}], None
            try:
                watch.req(primary)
            except Exception:
                return [{'raw': watch.req(alternate), 'source': 'Bing News'}], None
            return [], 'unexpected primary'

        watch.req, watch.google_news = req, news
        watch.build_alert = lambda: '검증 절차 회귀검사 자료\n'

        def run():
            rows = [watch.google_news(q)[0] for q in watch.QUERIES]
            self.assertEqual(rows[0][0]['raw'], valid)
            self.assertEqual(rows[0][0]['source'], 'Bing News')
            self.assertEqual(len(rows[1]), 1)
            watch.ALERT.write_text(watch.build_alert(), encoding='utf-8')
            watch.PENDING.write_text('{"ids":["fixture"]}', encoding='utf-8')

        self.assertEqual(runtime.run_bounded(watch, run, total_seconds=3,
                                             collection_seconds=1, allow_partial=True), 0)
        report = json.loads((watch.OUT/'war_peace_reconstruction_coverage.json').read_text())
        self.assertTrue(report['complete'])
        self.assertFalse(report['source_coverage_complete'])
        self.assertEqual(report['incomplete_query_indices'], [0])
        self.assertEqual(report['independent_fallback_replay_indices'], [0])
        self.assertEqual(report['news'][0]['status'], 'partial')
        self.assertEqual(calls.value, 1)
        self.assertIn('원천 1/2', watch.ALERT.read_text())
        self.assertIn('원래 원천의 수집 범위는 미확인', watch.ALERT.read_text())
        self.assertEqual(json.loads(watch.STATE.read_text())['seen'], ['confirmed-old'])

    def test_quality_failure_removes_partial_output_preserves_state(self):
        watch = fake_watch(self.root, ['one'])
        watch.AUDIT = watch.OUT/'evidence.json'
        watch.ALERT.write_text('stale')
        watch.PENDING.write_text('stale')
        def run():
            watch.google_news('one')
            watch.ALERT.write_text('unverified')
            watch.PENDING.write_text('{"ids":["new"]}')
            watch.AUDIT.write_text('{"fixture":"rejected evidence"}')
            raise ValueError('semantic quality gate')
        self.assertEqual(runtime.run_bounded(watch, run, total_seconds=3, collection_seconds=1), 1)
        self.assertFalse(watch.ALERT.exists())
        self.assertFalse(watch.PENDING.exists())
        self.assertFalse(watch.AUDIT.exists())
        self.assertEqual(json.loads(watch.STATE.read_text())['seen'], ['confirmed-old'])
        report = json.loads((watch.OUT/'war_peace_reconstruction_coverage.json').read_text())
        self.assertFalse(report['complete'])
        retained = report['rejected_artifacts']
        self.assertEqual({item['role'] for item in retained}, {'alert', 'pending', 'evidence'})
        for item in retained:
            raw = (watch.OUT/item['path']).read_bytes()
            self.assertFalse(item['verified'])
            self.assertEqual(item['bytes'], len(raw))
            self.assertEqual(item['sha256'], hashlib.sha256(raw).hexdigest())
        # A later execution must not attach rejected evidence from this failure.
        def complete():
            watch.google_news('one')
        self.assertEqual(runtime.run_bounded(watch, complete, total_seconds=3, collection_seconds=1), 0)
        self.assertFalse(any((watch.OUT/item['path']).exists() for item in retained))
        later = json.loads((watch.OUT/'war_peace_reconstruction_coverage.json').read_text())
        self.assertTrue(later['complete'])
        self.assertNotIn('rejected_artifacts', later)
        self.assertEqual(json.loads(watch.STATE.read_text())['seen'], ['confirmed-old'])

    def test_full_run_timeout_removes_output_including_stalled_enrichment_threads(self):
        watch = fake_watch(self.root, ['one'])
        def run():
            from concurrent.futures import ThreadPoolExecutor
            watch.google_news('one')
            (watch.OUT / 'render_started').write_text('started')
            watch.ALERT.write_text('partial')
            watch.PENDING.write_text('partial')
            with ThreadPoolExecutor(max_workers=1) as executor:
                executor.submit(time.sleep, 60).result()
        started = time.monotonic()
        # This tests the full-run supervisor during stalled rendering. A 100ms
        # collection budget can expire on a busy CI host before rendering ever
        # starts, which exercises a different already-covered failure branch.
        transcript = {0: [('one', 20, b'one', None)]}
        with patch.object(runtime, 'prefetch', return_value=(['one'], transcript)):
            self.assertEqual(runtime.run_bounded(watch, run, total_seconds=0.4, collection_seconds=0.1), 1)
        self.assertLess(time.monotonic()-started, 2)
        self.assertTrue((watch.OUT / 'render_started').exists())
        self.assertFalse(watch.ALERT.exists())
        self.assertFalse(watch.PENDING.exists())
        report = json.loads((watch.OUT/'war_peace_reconstruction_coverage.json').read_text())
        self.assertFalse(report['complete'])
        self.assertIn('deadline', report['error'])
        self.assertEqual({item['role'] for item in report['rejected_artifacts']}, {'alert', 'pending'})
        self.assertTrue(all(not item['verified'] for item in report['rejected_artifacts']))

    def test_http_denials_and_challenge_never_retry_or_change_identity(self):
        import war_peace_reconstruction_watch_oct04_guard as guard
        from urllib.error import HTTPError
        from unittest.mock import MagicMock
        watch = guard.watch
        for code in (401, 403, 429):
            with self.subTest(code=code):
                opener = MagicMock()
                opener.open.side_effect = HTTPError('https://blocked.example/', code, 'blocked', {}, None)
                with patch.object(watch.urllib.request, 'build_opener', return_value=opener):
                    with self.assertRaises(HTTPError):
                        watch.req('https://blocked.example/')
                self.assertEqual(opener.open.call_count, 1)
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = b'<html>Verify you are human</html>'
        with patch.object(watch.urllib.request, 'build_opener', return_value=opener):
            with self.assertRaises(watch.SourceAccessBlocked):
                watch.req('https://blocked.example/')
        self.assertEqual(opener.open.call_count, 1)

    def test_challenge_and_cross_provider_redirect_rejected_before_follow(self):
        import war_peace_reconstruction_watch_oct04_guard as guard
        watch = guard.watch
        request = watch.urllib.request.Request('https://news.example/rss')
        for target in ('https://news.example/captcha', 'https://consent.example/',
                       'https://alternate.example/rss'):
            with self.subTest(target=target), self.assertRaises(watch.SourceAccessBlocked):
                watch._SourceRedirects().redirect_request(request, None, 302, '', {}, target)

    def test_same_host_redirect_checks_circuit_and_news_headline_is_not_challenge(self):
        import war_peace_reconstruction_watch_oct04_guard as guard
        from unittest.mock import MagicMock
        watch = guard.watch
        original_hook = watch._before_source_request
        def block(url):
            raise runtime.RecordedSourceError('circuit open')
        watch._before_source_request = block
        try:
            request = watch.urllib.request.Request('https://news.example/rss')
            with self.assertRaises(runtime.RecordedSourceError):
                watch._SourceRedirects().redirect_request(request, None, 302, '', {}, 'https://news.example/latest')
        finally:
            watch._before_source_request = original_hook
        raw = b'<rss><channel><item><title>Access denied: aid workers blocked</title></item></channel></rss>'
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = raw
        with patch.object(watch.urllib.request, 'build_opener', return_value=opener):
            self.assertEqual(watch.req('https://news.example/rss'), raw)

    def test_shared_provider_circuit_stops_new_host_requests_after_denial(self):
        from urllib.error import HTTPError
        watch = fake_watch(self.root, [f'https://blocked.example/{n}' for n in range(12)]
                           + ['https://other.example/'])
        calls = mp.get_context('fork').Value('i', 0)
        def req(url, timeout=20):
            if 'blocked.example' in url:
                with calls.get_lock():
                    calls.value += 1
                raise HTTPError(url, 403, 'blocked', {}, None)
            return b'other provider'
        watch.req = req
        with self.assertRaises(runtime.IncompleteCoverage):
            self.collect(watch, workers=1)
        self.assertEqual(calls.value, 1)
        report = json.loads((watch.OUT/'coverage.json').read_text())
        self.assertEqual(report['blocked_providers']['blocked.example']['code'], 403)
        self.assertEqual(report['news'][-1]['status'], 'ok')
        self.assertEqual(report['max_inflight_source_requests'], 1)
        self.assertTrue(all(x['status'] == 'error' for x in report['news'][:-1]))
        self.assertNotIn('payload_retry_queries', report)

    def test_provider_cooldown_is_persisted_across_runs_without_extending_it(self):
        from urllib.error import HTTPError
        blocked_url = 'https://news.google.com/rss/search?q=fixture'
        other_url = 'https://independent.example/feed'
        watch = fake_watch(self.root, [blocked_url, other_url])
        calls = mp.get_context('fork').Array('i', [0, 0])
        def req(url, timeout=20):
            if url == blocked_url:
                with calls.get_lock():
                    calls[0] += 1
                raise HTTPError(url, 429, 'rate limited', {'Retry-After': '3600'}, None)
            with calls.get_lock():
                calls[1] += 1
            return b'independent material'
        watch.req = req
        state_path = self.root / 'provider-backoff.json'
        def collect(previous):
            report = {}
            runtime.prefetch(watch, report, watch.OUT/'coverage.json',
                             seconds=3, workers=1, allow_partial=True,
                             google_interval=0, previous_backoff=previous)
            return report
        first = collect({})
        entry = first['blocked_providers']['news.google.com']
        self.assertEqual(entry['code'], 429)
        self.assertGreaterEqual(entry['retry_at_epoch'] - entry['observed_epoch'], 3600)
        self.assertEqual(first['incomplete_query_indices'], [0])
        self.assertTrue(runtime._save_backoff(state_path, {}, first))
        saved = runtime._load_backoff(state_path)
        self.assertEqual(saved['news.google.com'], entry)
        again = collect(saved)
        self.assertEqual(list(calls), [1, 2])
        self.assertEqual(again['provider_cooldown_carried_over'], ['news.google.com'])
        self.assertEqual(again['news'][0]['http'][0]['request_disposition'], 'skipped_provider_cooldown')
        self.assertEqual(again['incomplete_query_indices'], [0])
        self.assertEqual(again['blocked_providers']['news.google.com'], entry)
        self.assertFalse(runtime._save_backoff(state_path, saved, again))
        self.assertEqual(runtime._load_backoff(state_path), saved)
        self.assertEqual(watch.STATE.read_text(), '{"seen":["confirmed-old"]}')

    def test_rate_limit_cursor_resumes_missed_specialized_queries_without_bypassing_cooldown(self):
        host = 'news.google.com'
        url = 'https://news.google.com/rss/search?q=fixture'
        queries = ['broad when:1h', 'special-a', 'direct-aljazeera-rss', 'special-b', 'special-c']
        watch = SimpleNamespace(CORE_NEWS_QUERIES=('broad when:1h',))
        report = {}
        order = runtime._initial_collection_order(watch, queries, report=report)
        self.assertEqual(order, [0, 2, 1, 3, 4])
        self.assertEqual(report['specialized_dispatch_order'], [1, 3, 4])
        now = time.time()
        old = {'reason': 'HTTPError', 'code': 429, 'observed_epoch': now - 8000,
               'retry_at_epoch': now - 800, 'denials': 3}
        new = {'reason': 'HTTPError', 'code': 429, 'observed_epoch': now,
               'retry_at_epoch': now + 7200, 'denials': 4}
        report.update(blocked_providers={host: new}, news=[
            {'index': i, 'query': q, 'status': 'ok' if i < 3 else 'error',
             'http': [{'url': url, 'status': 'error'}] if i >= 3 else []}
            for i, q in enumerate(queries)])
        path = self.root / 'resume-backoff.json'
        self.assertTrue(runtime._save_backoff(path, {host: old}, report))
        stored = runtime._load_backoff(path)
        self.assertEqual(stored[host]['resume_query'], 'special-b')
        self.assertEqual(stored[host]['retry_at_epoch'], new['retry_at_epoch'])
        next_order = runtime._initial_collection_order(watch, queries, stored[host]['resume_query'])
        self.assertEqual(next_order, [0, 2, 3, 4, 1])
        self.assertEqual(sorted(next_order), list(range(len(queries))))
        # Repeated skipped requests during an existing cooldown must not
        # advance the cursor, clear the restriction or extend the deadline.
        report['blocked_providers'] = stored
        report['specialized_dispatch_order'] = [4, 1, 3]
        self.assertFalse(runtime._save_backoff(path, stored, report))
        self.assertEqual(runtime._load_backoff(path), stored)

    def test_longer_inflight_retry_after_and_pending_state_do_not_overwrite_delivery(self):
        from urllib.error import HTTPError
        host = 'news.google.com'
        url = 'https://news.google.com/rss/search?q=fixture'
        now = time.time()
        first = runtime._denial_entry(HTTPError(url, 429, 'rate limited', {}, None), now)
        later = runtime._denial_entry(
            HTTPError(url, 429, 'rate limited', {'Retry-After': '4000'}, None), now)
        registry = runtime._ProviderBlocks(mp.get_context('fork'))
        registry.record_denial(host, first)
        registry.record_denial(host, later)
        snapshot = registry.snapshot()
        self.assertEqual(snapshot[host]['retry_at_epoch'], later['retry_at_epoch'])
        self.assertEqual(snapshot[host]['denials'], 1)
        saved = self.root / 'provider-state.json'
        pending = self.root / 'provider-pending.json'
        runtime._save(saved, {'version': 1, 'providers': {}})
        before = saved.read_bytes()
        self.assertTrue(runtime._save_backoff(
            saved, {}, {'blocked_providers': snapshot, 'news': []}, pending_path=pending))
        self.assertEqual(saved.read_bytes(), before)
        self.assertEqual(runtime._load_backoff(pending), snapshot)

    def test_provider_cooldown_expiry_permits_same_source_recovery(self):
        from urllib.error import HTTPError
        from email.utils import format_datetime
        now = time.time()
        url = 'https://news.google.com/rss/search?q=fixture'
        previous = {'news.google.com': runtime._denial_entry(
            HTTPError(url, 429, 'rate limited', {}, None), now - 1000)}
        header = format_datetime(dt.datetime.fromtimestamp(now + 4000, dt.timezone.utc))
        next_entry = runtime._denial_entry(
            HTTPError(url, 429, 'rate limited', {'Retry-After': header}, None),
            now, previous['news.google.com'])
        self.assertEqual(next_entry['denials'], 2)
        self.assertGreaterEqual(next_entry['retry_at_epoch'] - now, 3999)
        watch = fake_watch(self.root, [url])
        watch.req = lambda url, timeout=20: b'fresh material'
        path = self.root/'backoff.json'
        runtime._save(path, {'version': 1, 'providers': previous})
        report = {}
        runtime.prefetch(watch, report, watch.OUT/'coverage.json',
                         seconds=3, workers=1, google_interval=0, previous_backoff=previous)
        self.assertTrue(report['source_coverage_complete'])
        self.assertEqual(report['provider_cooldown_carried_over'], [])
        self.assertTrue(runtime._save_backoff(path, previous, report))
        self.assertEqual(runtime._load_backoff(path), {})

    def test_mixed_malformed_payload_and_access_denial_never_retries_query(self):
        from urllib.error import HTTPError
        watch = fake_watch(self.root, ['mixed'])
        calls = mp.get_context('fork').Value('i', 0)
        def req(url, timeout=20):
            with calls.get_lock(): calls.value += 1
            if 'malformed' in url: raise SourcePayloadError(b'<html>unavailable</html>')
            raise HTTPError(url, 429, 'blocked', {}, None)
        def news(query):
            for url in ('https://malformed.example/?format=rss', 'https://denied.example/?format=rss'):
                try: watch.req(url)
                except Exception: pass
            return [], 'mixed source failure'
        watch.req, watch.google_news = req, news
        with self.assertRaises(runtime.IncompleteCoverage): self.collect(watch)
        self.assertEqual(calls.value, 2)
        report = json.loads((watch.OUT/'coverage.json').read_text())
        self.assertNotIn('payload_retry_queries', report)
        self.assertEqual(report['blocked_providers']['denied.example']['code'], 429)

    def test_real_google_html_response_cannot_be_complete_empty_feed(self):
        import war_peace_reconstruction_watch_oct04_guard as guard
        watch = guard.watch
        saved = watch.OUT, watch.req, watch.QUERIES
        watch.OUT = self.root/'invalid-google'
        watch.QUERIES = ['site:reuters.com Iran ceasefire when:1h']
        watch.req = lambda url, timeout=20: b'<html><body>temporarily unavailable</body></html>'
        try:
            with self.assertRaises(runtime.IncompleteCoverage):
                self.collect(watch)
            report = json.loads((watch.OUT/'coverage.json').read_text())
            self.assertEqual(report['news'][0]['status'], 'error')
        finally:
            watch.OUT, watch.req, watch.QUERIES = saved

    def test_production_payload_error_carries_actual_failed_response(self):
        import war_peace_reconstruction_watch_oct04_guard as guard
        body = b'<html>temporarily unavailable</html>'
        with self.assertRaises(guard.watch.SourcePayloadError) as caught:
            guard.watch._validate_source_payload('https://www.bing.com/news/search?format=rss&q=example', body)
        self.assertEqual(caught.exception.response_body, body)

    def test_real_bing_emergency_failure_recovers_same_five_requests_and_replays(self):
        import war_peace_reconstruction_watch_oct04_guard as guard
        watch = guard.watch
        saved = watch.OUT, watch.req, watch.QUERIES
        watch.OUT = self.root/'bing-emergency'
        watch.QUERIES = ['__BING_MIDDLE_EAST_EMERGENCY__']
        calls = mp.get_context('fork').Value('i', 0)
        valid = b'<rss><channel/></rss>'
        def req(url, timeout=20):
            if 'The%20Hormuz%20Letter' in url:
                with calls.get_lock():
                    calls.value += 1
                    attempt = calls.value
                if attempt == 1:
                    watch._validate_source_payload(url, b'<html>temporarily unavailable</html>')
            return valid
        watch.req = req
        try:
            queries, traces, report = self.collect(watch, workers=1)
            self.assertEqual(calls.value, 2)
            self.assertEqual(report['news'][0]['status'], 'ok')
            self.assertEqual(report['news'][0]['requests'], 5)
            self.assertEqual(report['news'][0]['reused_success_requests'], 4)
            self.assertEqual([h['url'] for h in report['news'][0]['http']],
                             [h['url'] for h in report['news'][0]['initial_attempt']['http']])
            watch.req = forbidden
            restore, verify = runtime.install_replay(watch, queries, traces)
            try:
                rows, error = watch.google_news(queries[0])
                self.assertEqual(rows, [])
                self.assertIsNone(error)
                verify()
            finally:
                restore()
        finally:
            watch.OUT, watch.req, watch.QUERIES = saved

    def test_real_axios_feed_failure_or_malformed_xml_blocks_alert(self):
        import war_peace_reconstruction_watch_oct04_guard as guard
        watch = guard.watch
        saved = watch.OUT, watch.req, watch.QUERIES
        watch.QUERIES = ['__AXIOS_DIRECT_WAR_PEACE__']
        try:
            for mode in ('feed-failed', 'malformed-feed'):
                with self.subTest(mode=mode):
                    watch.OUT = self.root/mode
                    def req(url, timeout=20):
                        if url != 'https://api.axios.com/feed/':
                            raise AssertionError('obsolete Axios World page must not be requested')
                        if mode == 'feed-failed':
                            raise TimeoutError('offline source unavailable')
                        return b'<html>bot challenge</html>'
                    watch.req = req
                    with self.assertRaises(runtime.IncompleteCoverage):
                        self.collect(watch)
                    report = json.loads((watch.OUT/'coverage.json').read_text())
                    self.assertEqual(report['news'][0]['status'], 'error')
                    self.assertEqual(len(report['news'][0]['http']), 1)
                    self.assertEqual(report['news'][0]['http'][0]['url'], 'https://api.axios.com/feed/')
        finally:
            watch.OUT, watch.req, watch.QUERIES = saved

    def test_axios_valid_rss_without_legacy_world_page_replays_all_rows(self):
        import war_peace_reconstruction_watch_oct04_guard as guard
        watch = guard.watch
        saved = watch.OUT, watch.req, watch.QUERIES
        watch.OUT = self.root/'axios-rss-only'
        watch.QUERIES = ['__AXIOS_DIRECT_WAR_PEACE__']
        feed = (
            b'<rss><channel><item><title>Ukraine peace talks continue</title>'
            b'<link>https://www.axios.com/news/peace</link>'
            b'<pubDate>Mon, 12 Oct 2026 06:00:00 GMT</pubDate>'
            b'<description>Russia and Ukraine</description>'
            b'</item></channel></rss>'
        )
        def req(url, timeout=20):
            if url != 'https://api.axios.com/feed/':
                raise AssertionError('obsolete Axios World page must not be requested')
            return feed
        watch.req = req
        try:
            queries, traces, report = self.collect(watch)
            record = report['news'][0]
            self.assertEqual(record['status'], 'ok')
            self.assertEqual(record['rows'], 1)
            self.assertEqual(record['requests'], 1)
            self.assertEqual(record['http'][0]['url'], 'https://api.axios.com/feed/')
            self.assertEqual(record['http'][0]['status'], 'ok')
            watch.req = forbidden
            restore, verify = runtime.install_replay(watch, queries, traces)
            try:
                rows, error = watch.google_news('__AXIOS_DIRECT_WAR_PEACE__')
                self.assertIsNone(error)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]['title'], 'Ukraine peace talks continue')
                verify()
            finally:
                restore()
        finally:
            watch.OUT, watch.req, watch.QUERIES = saved

    def test_workflow_pr_is_readonly_offline_and_isolated_from_production(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root/'.github/workflows/war-peace-reconstruction-telegram-watch.yml').read_text()
        self.assertIn('  push:\n    branches: [main]', workflow)
        self.assertIn("github.event_name != 'pull_request' && github.ref == 'refs/heads/main'", workflow)
        self.assertIn("format('war-peace-reconstruction-pr-{0}'", workflow)
        pr_job = workflow.split('  offline-regressions:', 1)[1].split('  monitor:', 1)[0]
        self.assertIn('contents: read', pr_job)
        self.assertIn('persist-credentials: false', pr_job)
        self.assertIn('python scripts/test_war_peace_offline.py', pr_job)
        self.assertNotIn('secrets.', pr_job)
        self.assertNotIn('ref: main', pr_job)
        self.assertIn('out/war_peace_reconstruction_coverage.json', workflow)
        # A generic commit body containing 'test' must never send fake headlines
        # or synthetic market prices to the production Telegram recipient.
        self.assertNotIn("contains(github.event.head_commit.message, 'Test')", workflow)
        self.assertIn("github.event_name == 'workflow_dispatch' && github.event.inputs.telegram_test == 'true'", workflow)


    def test_real_chain_all_227_queries_keep_fallbacks_and_no_network_on_replay(self):
        import war_peace_reconstruction_watch_oct04_guard as guard
        watch = guard.watch
        saved = watch.OUT, watch.req, guard.runner._signal_rows
        watch.OUT = self.root/'real-out'
        # Valid empty RSS for search/RSS; non-RSS direct parsers either accept an
        # empty page or take their existing fallbacks. Every URL is synthetic.
        watch.req = lambda url, timeout=20: b'<rss><channel/></rss>'
        guard.runner._signal_rows = {}
        try:
            queries, traces, report = self.collect(watch, seconds=5, workers=4)
            self.assertEqual(len(queries), 227)
            self.assertEqual(queries, list(watch.QUERIES))
            self.assertTrue(all(x['status'] == 'ok' for x in report['news']))
            watch.req = forbidden
            restore, verify = runtime.install_replay(watch, queries, traces)
            try:
                for query in queries:
                    rows, error = watch.google_news(query)
                    self.assertIsNone(error)
                verify()
            finally:
                restore()
        finally:
            watch.OUT, watch.req, guard.runner._signal_rows = saved


class RetryEligibilityTests(unittest.TestCase):
    def test_production_gdelt_denial_and_bing_payload_failure_is_eligible(self):
        fixture = Path(__file__).resolve().parents[1]/'tests/fixtures/war_fallback_20261014.json'
        data = json.loads(fixture.read_text(encoding='utf-8'))
        self.assertTrue(runtime._payload_retry_eligible(data['record'], data['blocked_providers']))
        malformed = data['record']['http'][-1]
        raw = base64.b64decode(malformed['response_body_base64'], validate=True)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), malformed['sha256'])

    def test_unknown_primary_error_remains_ineligible(self):
        fixture = Path(__file__).resolve().parents[1]/'tests/fixtures/war_fallback_20261014.json'
        data = json.loads(fixture.read_text(encoding='utf-8'))
        data['record']['http'][0]['error'] = 'OSError: unspecified failure'
        self.assertFalse(runtime._payload_retry_eligible(data['record'], data['blocked_providers']))

    def test_denied_final_fallback_is_not_retried(self):
        fixture = Path(__file__).resolve().parents[1]/'tests/fixtures/war_fallback_20261014.json'
        data = json.loads(fixture.read_text(encoding='utf-8'))
        data['record']['http'].reverse()
        self.assertFalse(runtime._payload_retry_eligible(data['record'], data['blocked_providers']))


if __name__ == '__main__':
    unittest.main()
