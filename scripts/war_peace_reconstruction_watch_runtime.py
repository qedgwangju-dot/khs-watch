"""Bounded collection without changing query, parser, or delivery semantics.

Linux/GitHub Actions only. Fetch in isolated processes, then replay identical HTTP
responses through the existing parser chain in its original query order. Network
workers never write state or alert files. The supervisor covers rendering and
verification too, including stalled non-daemon article-enrichment threads.
"""
from __future__ import annotations

import json
import hashlib
import base64
import datetime as dt
from email.utils import parsedate_to_datetime
from pathlib import Path
import multiprocessing as mp
from multiprocessing.connection import wait
import os
import shutil
import signal
import time
import urllib.parse
import xml.etree.ElementTree as ET


class IncompleteCoverage(RuntimeError):
    pass


class RecordedSourceError(OSError):
    pass


# A successful search or alternate feed does not establish that a failed
# explicitly configured source was covered over the same population/window.
_DIRECT_SOURCE_HOSTS = {
    'direct-kremlin-news': 'en.kremlin.ru',
    'direct-kremlin-transcripts': 'en.kremlin.ru',
    'direct-kremlin-telegram': 't.me',
    'direct-interfax-top': 'interfax.com',
    'direct-tass-home': 'tass.com',
    'direct-gdelt-ukraine': 'api.gdeltproject.org',
    'direct-gdelt-iran': 'api.gdeltproject.org',
    'ap-direct-world-rss': 'apnews.com',
    'ap-direct-top-rss': 'apnews.com',
    '__TRUMP_TRUTH_SOCIAL_ENERGY_CEASEFIRE__': 'truthsocial.com',
}


def _unverified_direct_fallback(query, attempts):
    """Return the failed direct host when only another host succeeded."""
    direct = _DIRECT_SOURCE_HOSTS.get(query)
    if not direct:
        return None
    direct_attempts = [a for a in attempts if a.get('host') == direct]
    if not direct_attempts or any(a.get('status') == 'ok' for a in direct_attempts):
        return None
    if any(a.get('host') != direct and a.get('status') == 'ok' for a in attempts):
        return direct
    return None


def _save(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def _clean(watch):
    for path in (watch.ALERT, watch.PENDING, getattr(watch, 'AUDIT', None),
                 watch.OUT / 'war_peace_reconstruction_stage_alert.txt',
                 watch.OUT / 'war_peace_reconstruction_stage_evidence.json'):
        if path is None:
            continue
        path.unlink(missing_ok=True)


def _rejected_paths(watch):
    return (
        ('alert', watch.ALERT, watch.OUT / 'war_peace_reconstruction_rejected_alert.txt'),
        ('pending', watch.PENDING, watch.OUT / 'war_peace_reconstruction_rejected_pending.json'),
        ('evidence', getattr(watch, 'AUDIT', None), watch.OUT / 'war_peace_reconstruction_rejected_evidence.json'),
        ('stage_alert', watch.OUT / 'war_peace_reconstruction_stage_alert.txt',
         watch.OUT / 'war_peace_reconstruction_rejected_stage_alert.txt'),
        ('stage_evidence', watch.OUT / 'war_peace_reconstruction_stage_evidence.json',
         watch.OUT / 'war_peace_reconstruction_rejected_stage_evidence.json'),
    )


def _clean_rejected(watch):
    for _, _, target in _rejected_paths(watch):
        target.unlink(missing_ok=True)


def _preserve_rejected(watch, report):
    """Keep failed render evidence under names excluded from all send/state steps."""
    if report.get('phase') != 'parse_render_verify':
        return
    retained = []
    for role, source, target in _rejected_paths(watch):
        if source is None or not source.is_file():
            continue
        if source.resolve().parent != watch.OUT.resolve():
            raise ValueError('rejected diagnostic source must be within the output directory')
        raw = source.read_bytes()
        shutil.copyfile(source, target)
        retained.append({'role': role, 'path': target.name, 'bytes': len(raw),
                         'sha256': hashlib.sha256(raw).hexdigest(), 'verified': False})
    if retained:
        report['rejected_artifacts'] = retained


# Persist only access restrictions observed by this war watch. Do not cache
# articles, change provider identity, or treat a skipped query as successful.
def _load_backoff(path):
    if path is None or not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('providers'), dict):
        raise ValueError('invalid war source backoff state; preserve existing file')
    providers = data['providers']
    for host, entry in providers.items():
        if (not isinstance(host, str) or not host or not isinstance(entry, dict)
                or not isinstance(entry.get('retry_at_epoch'), (int, float))
                or not isinstance(entry.get('observed_epoch'), (int, float))
                or not isinstance(entry.get('denials'), int)
                or entry['denials'] < 1
                or entry.get('code') not in (None, 401, 403, 429)
                or not entry.get('reason')):
            raise ValueError('invalid war source backoff provider; preserve existing file')
    return providers


def _retry_after_seconds(exc, now):
    headers = getattr(exc, 'headers', None)
    value = headers.get('Retry-After') if headers is not None else None
    if value is None:
        return 0
    try:
        return max(0, int(value))
    except (ValueError, TypeError):
        try:
            stamp = parsedate_to_datetime(value)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=dt.timezone.utc)
            return max(0, stamp.timestamp() - now)
        except (ValueError, TypeError, OverflowError, AttributeError):
            return 0


def _denial_entry(exc, now, previous=None):
    previous = previous or {}
    code = getattr(exc, 'code', None)
    same_recent_denial = (previous.get('code') == code
                          and 0 <= now - previous.get('observed_epoch', -86401) <= 86400)
    denials = min(32, previous.get('denials', 0) + 1) if same_recent_denial else 1
    # Rate limiting is transient: exponential cooldown, at least 15 min,
    # up to 2 h by default. A server's longer Retry-After always wins.
    # Auth/permission/challenge failures need source-side resolution, not
    # rapid probes. Do not change credentials, identity, or access route.
    delay = min(7200, 900 * (2 ** min(denials - 1, 3))) if code == 429 else 21600
    delay = max(delay, _retry_after_seconds(exc, now))
    return {'reason': type(exc).__name__, 'code': code, 'observed_epoch': now,
            'retry_at_epoch': now + delay, 'denials': denials}


def _save_backoff(path, previous, report, *, pending_path=None):
    if path is None or not isinstance(report.get('blocked_providers'), dict):
        return False
    # A cancelled/failed run may end before a previously denied host is
    # actually probed. Never erase or extend its state based on that absence.
    providers = dict(previous)
    providers.update(report['blocked_providers'])
    # Persist a bounded progress cursor only on a newly observed Google 429.
    # Carried-over cooldown skips do not move it or extend provider backoff.
    host = 'news.google.com'
    new = report['blocked_providers'].get(host)
    old = previous.get(host, {})
    if (new and new.get('code') == 429
            and new.get('observed_epoch', 0) > old.get('observed_epoch', 0)):
        rows = {row.get('index'): row for row in report.get('news', [])}
        cursor = None
        for index in report.get('specialized_dispatch_order', []):
            row = rows.get(index, {})
            if row.get('status') == 'ok':
                continue
            if any(item.get('status') == 'error'
                   and (urllib.parse.urlparse(item.get('url', '')).hostname or '').lower() == host
                   for item in row.get('http', [])):
                cursor = row.get('query')
                break
        if isinstance(cursor, str) and cursor:
            providers[host] = {**new, 'resume_query': cursor}
    now = time.time()
    # Keep expired restrictions for up to 24 h to detect repeated denials;
    # they do not prevent the next authorized probe after retry_at_epoch.
    providers = {host: entry for host, entry in providers.items()
                 if entry.get('retry_at_epoch', 0) > now
                 or now - entry.get('observed_epoch', 0) <= 86400}
    # A successful response proves that this particular host has recovered,
    # but do not clear a new restriction observed later in the same run.
    successful = {(urllib.parse.urlparse(item.get('url', '')).hostname or '').lower().removeprefix('www.')
                  for row in report.get('news', []) for item in row.get('http', [])
                  if item.get('status') == 'ok'}
    for host in successful - set(report['blocked_providers']):
        providers.pop(host, None)
    if providers == previous and path.exists():
        return False
    if not providers and not path.exists():
        return False
    _save(pending_path or path, {'version': 1, 'providers': providers})
    return True


class _ProviderBlocks:
    """Small shared-memory registry; callers hold the collection's process lock."""
    def __init__(self, context, seed=None):
        self.buffer = context.RawArray('c', 65536)
        self.buffer.value = json.dumps(seed or {}).encode('utf-8')

    def snapshot(self):
        return json.loads(self.buffer.value)

    def __contains__(self, host):
        return host in self.snapshot()

    def record_denial(self, host, reason):
        current = self.snapshot()
        existing = current.setdefault(host, reason)
        # Concurrent requests already in flight may carry a longer
        # Retry-After. Honor it without counting another execution/denial.
        existing['retry_at_epoch'] = max(existing['retry_at_epoch'], reason['retry_at_epoch'])
        encoded = json.dumps(current).encode('utf-8')
        if len(encoded) >= len(self.buffer):
            raise IncompleteCoverage('provider circuit registry capacity exceeded')
        self.buffer.value = encoded


def _source_worker(connection, watch, blocked, gate_lock, next_google_at, google_interval,
                   next_gdelt_at, gdelt_interval, previous_backoff):
    """A private copy of every parser/global; return only an HTTP transcript."""
    original_req = watch.req
    original_hook = getattr(watch, '_before_source_request', None)

    def provider(url):
        return (urllib.parse.urlparse(url).hostname or '').lower().removeprefix('www.')

    def admit(url):
        with gate_lock:
            host = provider(url)
            entry = blocked.snapshot().get(host)
            if entry is not None:
                raise RecordedSourceError('provider access circuit is open; host=' + host
                                          + '; retry_at_epoch=' + str(entry.get('retry_at_epoch', 'unknown')))

    def mark_block(url, exc):
        if getattr(exc, 'provider_blocked', False) or getattr(exc, 'code', None) in (401, 403, 429):
            with gate_lock:
                host = provider(url)
                blocked.record_denial(host, _denial_entry(exc, time.time(), previous_backoff.get(host)))

    # Limit burst traffic to the shared Google News RSS provider across all
    # collection workers. The original request hook still checks the circuit;
    # pacing is performed once per logical request, including fixture sources.
    def paced_admit(url):
        admit(url)
        host = provider(url)
        if host == 'news.google.com':
            clock, interval = next_google_at, google_interval
        elif host == 'api.gdeltproject.org':
            clock, interval = next_gdelt_at, gdelt_interval
        else:
            return
        if interval <= 0:
            return
        with gate_lock:
            now = time.monotonic()
            ready = max(now, clock.value)
            clock.value = ready + interval
        if ready > now:
            time.sleep(ready - now)
        # Another worker may have observed a rate-limit response while waiting.
        admit(url)

    # Also gate a retry already inside the shared HTTP helper.
    watch._before_source_request = admit
    try:
        while True:
            task = connection.recv()
            if task is None:
                return
            index, query, successful_snapshot = task
            trace = []
            reused = []
            cached = {}
            for url, _, value, error in successful_snapshot:
                if error is None:
                    cached.setdefault(url, []).append(value)

            def record(url, timeout=20):
                available = cached.get(url)
                if available:
                    value = available.pop(0)
                    trace.append((url, timeout, value, None))
                    reused.append(True)
                    return value
                reused.append(False)
                try:
                    paced_admit(url)
                    value = original_req(url, timeout)
                except Exception as exc:
                    mark_block(url, exc)
                    trace.append((url, timeout, getattr(exc, 'response_body', None), type(exc).__name__ + ': ' + str(exc)))
                    raise
                trace.append((url, timeout, value, None))
                return value

            watch.req = record
            start = time.monotonic()
            try:
                rows, error = watch.google_news(query)
                failed = [entry for entry in trace if entry[3]]
                if trace and len(failed) == len(trace):
                    error = error or 'all source HTTP requests failed'
                # Axios direct RSS is required and must be parseable. A retired,
                # undated World HTML scrape is not a live monitoring requirement.
                # The legacy RSS helper swallows transport/XML exceptions.
                if query == '__AXIOS_DIRECT_WAR_PEACE__':
                    if failed:
                        error = error or 'Axios direct RSS source failed'
                    if not any(url == 'https://api.axios.com/feed/' for url, _, _, _ in trace):
                        error = error or 'Axios RSS source was not requested'
                    for url, _, raw, failure in trace:
                        if url == 'https://api.axios.com/feed/' and not failure:
                            try:
                                root = ET.fromstring(raw)
                                if not ((root.tag == 'rss' and root.find('channel') is not None)
                                        or root.tag == '{http://www.w3.org/2005/Atom}feed'):
                                    raise ValueError('not an RSS/Atom feed')
                            except (ET.ParseError, ValueError, TypeError):
                                error = error or 'Axios feed is not valid RSS/Atom'
                result = {'error': str(error) if error else None, 'rows': len(rows), 'trace': trace,
                          'reused': reused}
            except Exception as exc:
                result = {'error': type(exc).__name__ + ': ' + str(exc), 'rows': 0, 'trace': trace,
                          'reused': reused}
            connection.send((index, time.monotonic() - start, result))
    finally:
        watch._before_source_request = original_hook
        connection.close()


def _http_record(url, value, error):
    item = {'url': url, 'status': 'error' if error else 'ok'}
    if error:
        item['error'] = error
        if error.startswith('RecordedSourceError: provider access circuit is open'):
            item['request_disposition'] = 'skipped_provider_cooldown'
    if value is not None:
        item.update(bytes=len(value), sha256=hashlib.sha256(value).hexdigest())
        if error:
            item['response_body_base64'] = base64.b64encode(value[:65536]).decode('ascii')
            item['response_body_truncated'] = len(value) > 65536
    return item


def _payload_retry_eligible(record, blocked):
    http = record.get('http', [])
    failures = [item for item in http if item.get('status') == 'error']
    if record.get('status') != 'error' or not failures:
        return False

    def malformed_rss(item):
        parsed = urllib.parse.urlparse(item['url'])
        host = (parsed.hostname or '').lower().removeprefix('www.')
        query = urllib.parse.parse_qs(parsed.query)
        rss = str((query.get('format') or [''])[0]).lower() == 'rss' or (
            parsed.hostname == 'news.google.com' and '/rss/' in parsed.path)
        return (item.get('error', '').startswith('SourcePayloadError:')
                and rss and host not in blocked)

    # Keep recovery of grouped RSS queries whose later requests succeeded.
    # Those good responses are reused from the initial execution transcript.
    if all(malformed_rss(item) for item in failures):
        return True
    # A denied primary must stay blocked; its already-configured RSS fallback
    # can still recover. The final FAILED source itself must be malformed RSS.
    if not malformed_rss(failures[-1]):
        return False
    for item in failures[:-1]:
        if malformed_rss(item):
            continue
        host = (urllib.parse.urlparse(item['url']).hostname or '').lower().removeprefix('www.')
        denial = blocked.get(host) or {}
        if (denial.get('code') not in (401, 403, 429)
                or not item.get('error', '').startswith(('HTTPError:', 'RecordedSourceError:'))):
            return False
    return True


# These independent feeds/flash searches already run in the production chain.
# Fetch them near the beginning so a Google News circuit or a slow specialist
# search cannot consume the entire collection window before primary headlines.
_EARLY_INDEPENDENT_QUERIES = frozenset((
    '__WALTER_BLOOMBERG_WAR_PEACE_FLASH__',
    '__BING_MIDDLE_EAST_EMERGENCY__',
    '__AXIOS_DIRECT_WAR_PEACE__',
    '__fnnews_international_rss__',
    'direct-kremlin-telegram', 'direct-interfax-top', 'direct-tass-home',
    'direct-bing-ukraine', 'direct-bing-iran',
    'interfax-direct-top-stories',
    'direct-ukraine-president-rss', 'direct-err-news-rss',
    'direct-pravda-english-rss', 'direct-kyiv-independent-rss', 'direct-aljazeera-rss',
    'direct-clash-report-diplomacy',
))


def _initial_collection_order(watch, queries, resume_query=None, *, report=None):
    """Prioritise current broad news, but retain all original query indices."""
    core = getattr(watch, 'CORE_NEWS_QUERIES', ())
    if not core:
        return list(range(len(queries)))

    # A later wrapper can extend the same broad query's freshness window.
    # Match the actual search expression, not a stale time suffix or list index.
    def expression(query):
        return query.rsplit(' when:', 1)[0].strip()

    broad = {expression(query) for query in core}
    priority = set(_EARLY_INDEPENDENT_QUERIES)

    def rank(index):
        query = queries[index]
        if expression(query) in broad:
            return (0, index)
        if query in priority:
            return (1, index)
        return (2, index)

    # Interleave the first broad and independent jobs. With eight workers,
    # important official/independent feeds start before the first Google
    # throttle, without adding requests or changing the replay sequence.
    broad_indices = [i for i in range(len(queries)) if rank(i)[0] == 0]
    independent_indices = [i for i in range(len(queries)) if rank(i)[0] == 1]
    # Put the new direct publisher feeds within the first worker batch.
    # Reorder only acquisition, not parser/replay indices or scope.
    urgent_feeds = {'direct-pravda-english-rss', 'direct-kyiv-independent-rss',
                    'direct-aljazeera-rss', 'direct-clash-report-diplomacy'}
    independent_indices.sort(key=lambda i: (queries[i] not in urgent_feeds, i))
    others = [i for i in range(len(queries)) if rank(i)[0] == 2]
    # Preserve urgent/core ordering. If a previous authorized sweep hit a
    # rate limit, give the first missed specialized query a chance next time.
    # Never remove a query, shorten a cooldown or change the replay order.
    if isinstance(resume_query, str):
        offset = next((n for n, i in enumerate(others) if queries[i] == resume_query), None)
        if offset is not None:
            others = others[offset:] + others[:offset]
    if report is not None:
        report['specialized_dispatch_order'] = list(others)
    early = []
    for offset in range(max(len(broad_indices), len(independent_indices))):
        if offset < len(broad_indices):
            early.append(broad_indices[offset])
        if offset < len(independent_indices):
            early.append(independent_indices[offset])
    return early + others


def _google_interval_for_run(queries, seconds, previous_backoff, now):
    """Slow a broad sweep after recent 429s without shortening its scope."""
    if len(queries) < 100 or seconds < 60:
        return 0.0
    entry = (previous_backoff or {}).get('news.google.com') or {}
    recent = (entry.get('code') == 429 and
              0 <= now - entry.get('observed_epoch', -86401) <= 86400)
    # 200 Google requests at 1.4 s spacing need about 280 s. Keep this
    # escalation within the existing 360 s production collection budget.
    if recent and seconds >= 300:
        return 1.4 if entry.get('denials', 1) >= 2 else 1.2
    return 0.9


def _independent_gdelt_fallback(query, trace):
    """Accept only the existing public Bing RSS discovery response, not GDELT coverage."""
    if query not in ('direct-gdelt-ukraine', 'direct-gdelt-iran'):
        return False
    primary_failed = False
    valid_alternate = False
    for url, _, raw, error in trace:
        parsed = urllib.parse.urlparse(url)
        if parsed.hostname == 'api.gdeltproject.org' and error:
            primary_failed = True
        if error or raw is None:
            continue
        if (parsed.scheme != 'https' or parsed.hostname not in ('www.bing.com', 'bing.com')
                or parsed.path != '/news/search'
                or (urllib.parse.parse_qs(parsed.query).get('format') or [''])[0].lower() != 'rss'):
            continue
        try:
            root = ET.fromstring(raw)
            channel = root.find('channel')
            if root.tag == 'rss' and channel is not None and channel.findall('item'):
                valid_alternate = True
        except (ET.ParseError, ValueError, TypeError):
            continue
    return primary_failed and valid_alternate


def prefetch(watch, report, report_path, *, seconds=360, workers=8, payload_retry_delay=0.5,
             allow_partial=False, google_interval=None, previous_backoff=None,
             gdelt_interval=None, replay_independent_fallback=False):
    """Collect each query; retain failed queries as explicit gaps in partial mode."""
    if seconds <= 0 or workers < 1 or payload_retry_delay < 0:
        raise ValueError('collection budget and workers must be positive')
    queries = list(watch.QUERIES)
    if not queries:
        raise IncompleteCoverage('no source queries configured')
    # Preserve lightweight offline fixtures; pace only broad production sweeps
    # unless a fixture explicitly provides its own interval.
    if google_interval is None:
        google_interval = _google_interval_for_run(queries, seconds, previous_backoff, time.time())
    if gdelt_interval is None:
        gdelt_interval = 5.1 if len(queries) >= 100 and seconds >= 60 else 0.0
    if google_interval < 0 or gdelt_interval < 0:
        raise ValueError('source request interval cannot be negative')
    report['google_news_min_interval_seconds'] = google_interval
    report['gdelt_min_interval_seconds'] = gdelt_interval
    report['news'] = [dict(index=i, query=q, status='not_started') for i, q in enumerate(queries)]
    report['query_count'] = len(queries)
    _save(report_path, report)
    context = mp.get_context('fork')
    deadline = time.monotonic() + seconds
    previous_backoff = previous_backoff or {}
    active_backoff = {host: entry for host, entry in previous_backoff.items()
                      if entry.get('retry_at_epoch', 0) > time.time()}
    blocked, gate_lock = _ProviderBlocks(context, active_backoff), context.RLock()
    report['provider_cooldown_carried_over'] = sorted(active_backoff)
    next_google_at = context.RawValue('d', 0.0)
    next_gdelt_at = context.RawValue('d', 0.0)
    active, processes, traces = {}, [], {}
    failed_transcripts = {}
    resume_query = (previous_backoff.get('news.google.com') or {}).get('resume_query')
    pending_indices = _initial_collection_order(watch, queries, resume_query, report=report)
    report['initial_dispatch_order'] = list(pending_indices)
    next_index = 0
    try:
        for _ in range(min(workers, len(queries))):
            parent, child = context.Pipe()
            process = context.Process(target=_source_worker, args=(child, watch, blocked, gate_lock, next_google_at, google_interval,
                                               next_gdelt_at, gdelt_interval, previous_backoff), daemon=True)
            process.start()
            child.close()
            processes.append((process, parent))

        def submit(connection):
            nonlocal next_index
            if next_index >= len(pending_indices) or time.monotonic() >= deadline:
                return
            index = pending_indices[next_index]
            next_index += 1
            reusable = [entry for entry in failed_transcripts.get(index, []) if entry[3] is None]
            connection.send((index, queries[index], reusable))
            active[connection] = index
            report['news'][index]['status'] = 'running'
            report['news'][index]['started_at_utc'] = dt.datetime.now(dt.timezone.utc).isoformat()
            print(f'war_collection_start index={index}', flush=True)

        def drain():
            while active and time.monotonic() < deadline:
                ready = wait(list(active), timeout=min(0.2, max(0, deadline - time.monotonic())))
                for connection in ready:
                    index = active.pop(connection)
                    record = report['news'][index]
                    try:
                        returned, elapsed, result = connection.recv()
                        if returned != index:
                            raise IncompleteCoverage('source worker returned wrong query index')
                        if time.monotonic() >= deadline:
                            record['status'] = 'deadline'
                            continue
                        record.update(status='error' if result['error'] else 'ok',
                                      elapsed_seconds=round(elapsed, 3), rows=result['rows'],
                                      requests=len(result['trace']),
                                      finished_at_utc=dt.datetime.now(dt.timezone.utc).isoformat())
                        record['http'] = [_http_record(url, value, error)
                                          for url, _, value, error in result['trace']]
                        for item, reused in zip(record['http'], result['reused']):
                            if reused:
                                item['reused_from_initial_attempt'] = True
                                item['initial_collection_started_at_utc'] = record['initial_attempt']['started_at_utc']
                                item['initial_collection_finished_at_utc'] = record['initial_attempt']['finished_at_utc']
                        record['reused_success_requests'] = sum(result['reused'])
                        record['fallback_recovered'] = bool(
                            not result['error'] and any(entry[3] for entry in result['trace']))
                        if result['error']:
                            record['error'] = result['error']
                            if 'initial_attempt' not in record:
                                failed_transcripts[index] = result['trace']
                        else:
                            record.pop('error', None)
                            attempts = [
                                {'host': (urllib.parse.urlparse(item.get('url', '')).hostname or '').lower().removeprefix('www.'),
                                 'status': item.get('status')}
                                for item in record['http']
                            ]
                            direct = _unverified_direct_fallback(record['query'], attempts)
                            if direct:
                                record['status'] = 'partial'
                                record['coverage_issue'] = {
                                    'original_host': direct,
                                    'reason': 'fallback_scope_not_verified',
                                }
                                record['error'] = 'original source unavailable; fallback scope unverified'
                                # Preserve the original query's PARTIAL status. A
                                # successful alternate may contribute candidates only
                                # via the existing semantic/freshness/dedup gates.
                                if (allow_partial and replay_independent_fallback and result['rows'] > 0
                                        and _independent_gdelt_fallback(record['query'], result['trace'])):
                                    traces[index] = result['trace']
                                    record['independent_fallback_replay'] = True
                            else:
                                traces[index] = result['trace']
                        print(f"war_collection_done index={index} status={record['status']} elapsed={elapsed:.3f}s", flush=True)
                    except (EOFError, OSError) as exc:
                        record.update(status='worker_error', error=type(exc).__name__)
                        continue
                    submit(connection)
                _save(report_path, report)

        for _, connection in processes:
            submit(connection)
        _save(report_path, report)
        drain()
        # After the initial batch drains, retry only malformed RSS queries once.
        # Reuse only verified responses from this SAME execution, so formerly
        # healthy endpoints cannot create new failures during a whole-query retry.
        # Keep the same URL/identity, denial circuits and original total deadline.
        # The original failed response remains visible alongside the recovery.
        if not active:
            blocked_now = blocked.snapshot()
            retry = [r['index'] for r in report['news'] if _payload_retry_eligible(r, blocked_now)]
            if retry and deadline - time.monotonic() > payload_retry_delay:
                time.sleep(payload_retry_delay)
                pending_indices, next_index = retry, 0
                report['payload_retry_queries'] = retry
                for index in retry:
                    record = report['news'][index]
                    record['initial_attempt'] = dict(record)
                    record['payload_retry_attempts'] = 1
                    record['status'] = 'retry_waiting'
                for _, connection in processes:
                    submit(connection)
                drain()
            _save(report_path, report)
    finally:
        for process, connection in processes:
            # No atexit wait on hung network calls, and no abandoned workers.
            if process.is_alive():
                process.terminate()
            process.join(timeout=1)
            if process.is_alive():
                process.kill()
                process.join()
            connection.close()
        # Workers are stopped; never wait on a lock held by a terminated worker.
        try:
            report['blocked_providers'] = blocked.snapshot()
        except (ValueError, UnicodeError):
            report['provider_circuit_error'] = 'interrupted registry update'
        report['max_inflight_source_requests'] = min(workers, len(queries))
        for record in report['news']:
            if record['status'] == 'running':
                record['status'] = 'deadline'
            elif record['status'] == 'not_started':
                record['status'] = 'not_started_deadline'
            elif record['status'] == 'retry_waiting':
                record['status'] = 'retry_not_started_deadline'
        _save(report_path, report)
    missing = [record['index'] for record in report['news'] if record['status'] != 'ok']
    report['source_coverage_complete'] = not missing
    report['incomplete_query_indices'] = missing
    report['independent_fallback_replay_indices'] = [
        index for index in missing if report['news'][index].get('independent_fallback_replay') is True
    ]
    _save(report_path, report)
    if missing and (not allow_partial or not traces):
        raise IncompleteCoverage('one or more configured queries did not complete')
    return queries, traces


def install_replay(watch, queries, traces, *, missing_indices=(), independent_fallback_indices=()):
    """Replay in base run's original order; never fetch silently on a cache miss."""
    original_news, original_req = watch.google_news, watch.req
    next_index = 0
    missing_indices = set(missing_indices)
    fallback_indices = set(independent_fallback_indices)
    if (not fallback_indices <= missing_indices
            or missing_indices & set(traces) != fallback_indices
            or missing_indices | set(traces) != set(range(len(queries)))):
        raise IncompleteCoverage('collection replay coverage map is inconsistent')
    for index in fallback_indices:
        if not _independent_gdelt_fallback(queries[index], traces[index]):
            raise IncompleteCoverage('unverified independent fallback transcript')

    def news(query):
        nonlocal next_index
        index = next_index
        next_index += 1
        if index >= len(queries) or queries[index] != query:
            raise IncompleteCoverage('query order changed after collection')
        if index in missing_indices and index not in fallback_indices:
            # A failed source contributes no rows. Only the explicitly
            # validated alternate discovery trace may enter the parser.
            return [], None
        trace = iter(traces[index])
        violations = []

        def cached(url, timeout=20):
            try:
                expected, expected_timeout, value, error = next(trace)
            except StopIteration:
                violations.append('parser requested an uncollected HTTP request')
                raise IncompleteCoverage(violations[-1]) from None
            if (url, timeout) != (expected, expected_timeout):
                violations.append('parser HTTP request changed after collection')
                raise IncompleteCoverage(violations[-1])
            if error:
                raise RecordedSourceError(error)
            return value

        watch.req = cached
        try:
            rows, error = original_news(query)
            if violations:
                raise IncompleteCoverage(violations[0])
            if error:
                raise IncompleteCoverage('parser replay returned incomplete coverage: ' + str(error))
            if next(trace, None) is not None:
                raise IncompleteCoverage('parser skipped a collected HTTP request')
            return rows, None
        finally:
            watch.req = original_req

    def restore():
        watch.google_news = original_news
        watch.req = original_req

    def verify():
        if next_index != len(queries):
            raise IncompleteCoverage('base run skipped a configured query')

    watch.google_news = news
    return restore, verify


def _partial_notice(report):
    total = len(report['news'])
    missing = len(report['incomplete_query_indices'])
    notice = (f'⚠️ <b>부분 확인 전쟁 상황 알림 · 원천 {total - missing}/{total}</b>\n'
              f'미확인 원천 {missing}개 질의의 새 상황은 확인할 수 없습니다. '
              '아래 내용은 수집·검증된 기사에 한합니다.\n')
    if report.get('independent_fallback_replay_indices'):
        notice += 'GDELT 대체 Bing 검색은 기사 후보만 보완하며 원래 원천의 수집 범위는 미확인입니다.\n'
    return notice


def _child_run(watch, run_and_verify, report_path, seconds, workers, allow_partial, previous_backoff):
    os.setsid()
    report = {'complete': False, 'phase': 'collection', 'collection_budget_seconds': seconds}
    try:
        queries, traces = prefetch(watch, report, report_path, seconds=seconds, workers=workers,
                                   allow_partial=allow_partial, previous_backoff=previous_backoff,
                                   replay_independent_fallback=allow_partial)
        report['phase'] = 'parse_render_verify'
        _save(report_path, report)
        missing = report.get('incomplete_query_indices', [])
        restore, verify_replayed = install_replay(
            watch, queries, traces, missing_indices=missing,
            independent_fallback_indices=report.get('independent_fallback_replay_indices', []))
        original_builder = getattr(watch, 'build_alert', None)
        if missing and original_builder is not None:
            def build_partial_alert(*args, **kwargs):
                return _partial_notice(report) + original_builder(*args, **kwargs)
            watch.build_alert = build_partial_alert
        try:
            run_and_verify()
            verify_replayed()
        finally:
            restore()
            if missing and original_builder is not None:
                watch.build_alert = original_builder
        report.update(complete=True, phase='verified',
                      coverage_level='partial' if missing else 'full')
        _save(report_path, report)
    except BaseException as exc:
        failure_phase = report.get('phase')
        try:
            _preserve_rejected(watch, report)
        except (OSError, ValueError) as capture_error:
            report['rejected_capture_error'] = type(capture_error).__name__ + ': ' + str(capture_error)
        _clean(watch)
        report.update(complete=False, failure_phase=failure_phase, phase='failed',
                      error=type(exc).__name__ + ': ' + str(exc))
        _save(report_path, report)
        raise


def run_bounded(watch, run_and_verify, *, total_seconds=540, collection_seconds=360,
                workers=8, allow_partial=False, backoff_path=None):
    """No Telegram calls here; only verified, explicitly labelled runs leave artifacts."""
    if total_seconds <= collection_seconds or collection_seconds <= 0:
        raise ValueError('total budget must exceed positive collection budget')
    watch.OUT.mkdir(parents=True, exist_ok=True)
    _clean(watch)
    _clean_rejected(watch)
    report_path = watch.OUT / 'war_peace_reconstruction_coverage.json'
    path_value = backoff_path or os.environ.get('WAR_SOURCE_BACKOFF_PATH')
    backoff_path = Path(path_value) if path_value else None
    pending_backoff = watch.OUT / 'war_peace_reconstruction_source_backoff_pending.json'
    pending_backoff.unlink(missing_ok=True)
    _save(report_path, {'complete': False, 'phase': 'starting', 'total_budget_seconds': total_seconds})
    try:
        previous_backoff = _load_backoff(backoff_path)
    except (OSError, ValueError, TypeError) as exc:
        # Do not use stale coverage or erase access restrictions on corrupt state.
        _save(report_path, {'complete': False, 'phase': 'failed',
                            'failure_phase': 'collection', 'query_count': len(watch.QUERIES),
                            'error': 'provider cooldown state unavailable: ' + str(exc)})
        print('war_collection_incomplete=provider cooldown state unavailable', flush=True)
        return 1
    process = mp.get_context('fork').Process(
        target=_child_run, args=(watch, run_and_verify, report_path, collection_seconds,
                                 workers, allow_partial, previous_backoff))
    process.start()
    process.join(timeout=total_seconds)
    timed_out = process.is_alive()
    if timed_out:
        # The child owns its own process group, including fetch descendants.
        if os.getpgid(process.pid) == process.pid:
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        process.join()
    try:
        report = json.loads(report_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        report = {}
    report['total_budget_seconds'] = total_seconds
    if backoff_path is not None:
        # Keep tracked files clean during earlier alert/ops git rebase steps.
        # The existing workflow promotes only this pending operational file.
        report['source_backoff_updated'] = _save_backoff(
            backoff_path, previous_backoff, report, pending_path=pending_backoff)
    if timed_out or process.exitcode != 0 or report.get('complete') is not True:
        report.setdefault('failure_phase', report.get('phase'))
        if not report.get('rejected_artifacts'):
            try:
                _preserve_rejected(watch, report)
            except (OSError, ValueError) as capture_error:
                report['rejected_capture_error'] = type(capture_error).__name__ + ': ' + str(capture_error)
        _clean(watch)
        report.update(complete=False, exit_code=process.exitcode)
        if timed_out:
            report['error'] = 'total collection/render/verification deadline exceeded'
            for record in report.get('news', []):
                if record['status'] == 'running':
                    record['status'] = 'deadline'
                elif record['status'] == 'not_started':
                    record['status'] = 'not_started_deadline'
        report['phase'] = 'failed'
        _save(report_path, report)
        watch.SUMMARY.write_text(
            '# War watch incomplete\n\nCollection/render/verification did not complete. '
            'No alert or pending state retained. See war_peace_reconstruction_coverage.json.\n',
            encoding='utf-8')
        print('war_collection_incomplete=' + report.get('error', 'child failed'), flush=True)
        return 1
    _save(report_path, report)
    return 0
