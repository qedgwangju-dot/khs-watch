"""Delivery receipts and recovery for the war watch only.

An intent must reach the repository before Telegram is called. An interrupted
intent is unresolved, never a permission to resend. Confirmed receipts can
repair the existing seen state without sending another message.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
BOT = 'khs887900887900_bot'
LEDGER_NAME = 'war_peace_reconstruction_watch_delivery_state.json'
RECEIPT_NAME = 'war_peace_reconstruction_delivery.json'
STATE_NAME = 'war_peace_reconstruction_watch_state.json'
ALLOWED_PATHS = {
    'data/' + LEDGER_NAME, 'data/' + STATE_NAME,
    'data/war_peace_reconstruction_watch_ops_state.json',
    'data/war_peace_reconstruction_watch_source_backoff.json',
}
UNRESOLVED = {'intent', 'uncertain', 'partial'}


def stamp():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec='seconds')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def validate_confirmation(row):
    """Reject corrupt receipts instead of converting them into seen history."""
    try:
        count = row['chunk_count']
        chunks = row['chunks']
        ids = [chunk['message_id'] for chunk in chunks]
        when = dt.datetime.fromisoformat(row['confirmed_at_kst'])
        if (row['status'] != 'confirmed' or row['bot_username'] != BOT
                or row['target_chat_verified'] is not True
                or type(count) is not int or count < 1 or len(chunks) != count
                or any(type(value) is not int or value <= 0 for value in ids)
                or len(ids) != len(set(ids)) or row['message_ids'] != ids
                or when.tzinfo is None
                or not re.fullmatch('[0-9a-f]{64}', row['alert_sha256'])):
            raise ValueError('invalid confirmed record')
        for index, chunk in enumerate(chunks, 1):
            if chunk['index'] != index or not re.fullmatch('[0-9a-f]{64}', chunk['sha256']):
                raise ValueError('invalid chunk proof')
        if row['kind'] in {'war_situation_alert', 'war_situation_alert_partial'}:
            if (not row['article_ids'] or len(row['article_ids']) != len(set(row['article_ids']))
                    or not re.fullmatch('[0-9a-f]{64}', row['evidence_sha256'])
                    or not re.fullmatch('[0-9a-f]{64}', row['pending_sha256'])):
                raise ValueError('invalid article proof')
        elif row['kind'] == 'operational_source_coverage_warning':
            if (row['article_ids'] or not row.get('incident')
                    or dt.datetime.fromisoformat(row['ops_warning_at']).tzinfo is None):
                raise ValueError('invalid incident proof')
        elif row['kind'] != 'war_telegram_test':
            raise ValueError('unknown receipt kind')
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError('WAR_DELIVERY: incomplete confirmed ledger; recovery refused') from exc


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w', encoding='utf-8') as handle:
        handle.write(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def load_ledger(path):
    if not path.exists():
        return {'version': 1, 'deliveries': {}}
    data = read_json(path)
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('deliveries'), dict):
        raise RuntimeError('WAR_DELIVERY: invalid ledger; existing records preserved')
    for key, row in data['deliveries'].items():
        if (not isinstance(key, str) or not isinstance(row, dict)
                or row.get('status') not in UNRESOLVED | {'confirmed', 'rejected'}
                or not isinstance(row.get('article_ids'), list)
                or any(not isinstance(value, str) or not value for value in row['article_ids'])
                or not isinstance(row.get('source_urls'), list)
                or not isinstance(row.get('chunks'), list)
                or not isinstance(row.get('aliases'), dict)
                or row.get('bot_username') != BOT
                or not isinstance(row.get('alert_sha256'), str)):
            raise RuntimeError('WAR_DELIVERY: invalid ledger entry; existing records preserved')
    return data


def unresolved_articles(items, ledger_path):
    """Return only identities with unresolved sends, without marking them seen."""
    rows = [row for row in load_ledger(ledger_path)['deliveries'].values()
            if row['status'] in UNRESOLVED]
    held_ids = {value for row in rows for value in row['article_ids']}
    held_ids.update(alias for row in rows for alias in row['aliases'])
    held_urls = {value for row in rows for value in row['source_urls']}
    return {item['id'] for item in items
            if item.get('id') in held_ids or any(
                item.get(field) and item[field] in held_urls for field in ('link', 'resolved_url'))}


def split_messages(text, limit=3900):
    def units(value):
        return len(value.encode('utf-16-le')) // 2
    chunks, current = [], ''
    for line in text.splitlines():
        candidate = line if not current else current + '\n' + line
        if units(candidate) <= limit:
            current = candidate
        else:
            if current:
                chunks.append(current)
            if units(line) > limit:
                raise RuntimeError('WAR_DELIVERY: one line exceeds the message limit')
            current = line
    if current:
        chunks.append(current)
    if not chunks:
        raise RuntimeError('WAR_DELIVERY: empty payload')
    return chunks


def persist_watch_paths(root, paths, message):
    """Commit only this watch's data, with bounded Git operations.

    A timed-out push is checked against the remote before another attempt.
    Other alerts' files are never staged, replaced, or reset.
    """
    relative = [str(Path(path).relative_to(root)) for path in paths]
    if not relative or any(path not in ALLOWED_PATHS for path in relative):
        raise RuntimeError('WAR_DELIVERY: persistence path outside this watch')
    deadline = time.monotonic() + 65

    def git(*args, check=True):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError('WAR_DELIVERY: state persistence time budget exhausted')
        try:
            result = subprocess.run(
                ['git', '-c', 'http.lowSpeedLimit=100', '-c', 'http.lowSpeedTime=10',
                 '-c', 'user.name=github-actions[bot]', '-c',
                 'user.email=41898282+github-actions[bot]@users.noreply.github.com', *args],
                cwd=root, capture_output=True, text=True,
                env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'},
                timeout=min(20, remaining), check=False)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('WAR_DELIVERY: Git operation timed out') from exc
        if check and result.returncode:
            # Git output may contain credentials or destination URLs.
            raise RuntimeError('WAR_DELIVERY: Git operation failed; no data reset')
        return result

    # A depth-one checkout must not rebase its initial snapshot as a new
    # commit. The remote-tracking reflog retains the real fork point, including
    # earlier watch commits whose push failed in this same job.
    base = git('merge-base', '--fork-point', 'origin/main', 'HEAD', check=False)
    if base.returncode:
        base = git('merge-base', 'origin/main', 'HEAD', check=False)
    anchor = base.stdout.strip()
    if base.returncode or not re.fullmatch('[0-9a-f]{40}', anchor):
        raise RuntimeError('WAR_DELIVERY: no verified persistence base; refusing history rewrite')
    pending_paths = set(git('diff', '--name-only', anchor, 'HEAD').stdout.splitlines())
    if pending_paths - ALLOWED_PATHS:
        raise RuntimeError('WAR_DELIVERY: unrelated local commits; refusing rebase')
    staged = set(git('diff', '--cached', '--name-only').stdout.splitlines())
    if staged - set(relative):
        raise RuntimeError('WAR_DELIVERY: unrelated staged changes; refusing commit')
    git('add', '--', *relative)
    if git('diff', '--cached', '--quiet', check=False).returncode == 0:
        return
    git('-c', 'user.name=github-actions[bot]', '-c',
        'user.email=41898282+github-actions[bot]@users.noreply.github.com', 'commit', '-m', message)
    for attempt in range(3):
        try:
            if git('push', 'origin', 'HEAD:main', check=False).returncode == 0:
                return
        except RuntimeError:
            if time.monotonic() >= deadline:
                raise
        git('fetch', 'origin', 'main', '--depth=1')
        if git('merge-base', '--is-ancestor', 'HEAD', 'origin/main', check=False).returncode == 0:
            return
        if attempt < 2:
            next_anchor = git('rev-parse', 'origin/main').stdout.strip()
            try:
                git('rebase', '--onto', 'origin/main', anchor)
            except RuntimeError:
                git('rebase', '--abort', check=False)
                raise
            anchor = next_anchor
    raise RuntimeError('WAR_DELIVERY: state push unconfirmed; preserve intent and receipts')


def _payload(root, test_mode=False):
    out = root / 'out'
    alert = out / 'war_peace_reconstruction_alert.txt'
    warning = out / 'war_peace_reconstruction_ops_warning.txt'
    if alert.is_file() == warning.is_file():
        raise RuntimeError('WAR_DELIVERY: exactly one verified payload is required')
    source = alert if alert.is_file() else warning
    text = source.read_text(encoding='utf-8').strip()
    ids, urls, aliases = [], [], {}
    evidence_hash = pending_hash = None
    complete = None
    incident = None
    if source == alert:
        pending_path = out / 'war_peace_reconstruction_pending.json'
        pending = read_json(pending_path)
        ids = pending['ids']
        if not isinstance(ids, list) or len(ids) != len(set(ids)) or any(not isinstance(x, str) or not x for x in ids):
            raise RuntimeError('WAR_DELIVERY: invalid pending source IDs')
        pending_hash = digest(pending_path.read_bytes())
        if test_mode:
            if ids:
                raise RuntimeError('WAR_DELIVERY: test payload includes live articles')
            kind = 'war_telegram_test'
        else:
            audit_path = out / 'war_peace_reconstruction_evidence.json'
            audit = read_json(audit_path)
            rendered = {row['id']: row for row in audit['articles'] if row.get('rendered')}
            if not ids or set(ids) != set(rendered) or audit['alert_sha256'] != digest(text.encode()):
                raise RuntimeError('WAR_DELIVERY: pending, rendered evidence and payload differ')
            evidence_hash = digest(audit_path.read_bytes())
            urls = sorted({row[field] for row in rendered.values() for field in ('link', 'resolved_url')
                           if row.get(field)})
            # Preserve only publisher aliases that the finalizer can prove.
            import war_peace_reconstruction_watch_integrity as integrity
            for row in audit['articles']:
                if row.get('render_withheld') == 'duplicate_source_article' and row.get('duplicate_of') in rendered:
                    target = rendered[row['duplicate_of']]
                    if row.get('rendered') or row['id'] == target['id'] or not integrity._same_source_article(row, target):
                        raise RuntimeError('WAR_DELIVERY: source alias lacks matching publisher evidence')
                    aliases[row['id']] = row['duplicate_of']
            complete = read_json(out / 'war_peace_reconstruction_coverage.json').get('source_coverage_complete')
            kind = 'war_situation_alert_partial' if complete is False else 'war_situation_alert'
    else:
        if test_mode:
            raise RuntimeError('WAR_DELIVERY: test mode cannot send an operational warning')
        kind = 'operational_source_coverage_warning'
        pending_ops = read_json(out / 'war_peace_reconstruction_ops_state_pending.json')
        incident = pending_ops.get('first_seen_at')
        if not incident:
            raise RuntimeError('WAR_DELIVERY: operational warning lacks incident identity')
    return text, {
        'status': 'intent', 'bot_username': BOT, 'article_ids': ids,
        'source_urls': urls, 'aliases': aliases, 'kind': kind,
        'source_coverage_complete': complete, 'incident': incident,
        'ops_warning_at': pending_ops.get('last_warning_sent_at') if source == warning else None,
        'ops_state': ({key: pending_ops.get(key) for key in (
            'active', 'first_seen_at', 'last_seen_at', 'last_warning_sent_at', 'last_failure',
            'source_run_id', 'source_code_sha')} if source == warning else None),
        'alert_sha256': digest(text.encode()), 'pending_sha256': pending_hash,
        'evidence_sha256': evidence_hash, 'chunks': [], 'message_ids': [],
        'target_chat_verified': False, 'created_at_kst': stamp(),
        'run_id': os.environ.get('GITHUB_RUN_ID'),
        'run_attempt': os.environ.get('GITHUB_RUN_ATTEMPT', '1'),
        'code_sha': os.environ.get('WAR_WATCH_CODE_SHA'),
    }


def _conflicts(previous, entry):
    if previous['status'] not in UNRESOLVED | {'confirmed'}:
        return False
    if set(previous['article_ids']) & set(entry['article_ids']):
        return True
    if set(previous['source_urls']) & set(entry['source_urls']):
        return True
    if previous['alert_sha256'] == entry['alert_sha256']:
        return True
    return (previous['status'] in UNRESOLVED and entry['incident'] is not None
            and previous.get('incident') == entry['incident'] and previous['kind'] == entry['kind'])


class Rejected(RuntimeError):
    """Telegram explicitly rejected this call before delivery."""


def _json_request(request, opener, sleeper):
    mutating = isinstance(request, urllib.request.Request) and request.get_method() == 'POST'
    for attempt in range(3):
        try:
            with opener(request, timeout=25) as response:
                result = json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                try:
                    error = json.loads(exc.read().decode())
                except (ValueError, UnicodeError):
                    error = {}
                delay = max(float(exc.headers.get('Retry-After', 0) or 0),
                            float((error.get('parameters') or {}).get('retry_after', 0) or 0))
                if attempt == 2 or delay > 60:
                    raise Rejected('Telegram rate limit; retry deferred') from None
                sleeper(max(delay, 2 * (attempt + 1)))
                continue
            if 400 <= exc.code < 500:
                try:
                    rejection = json.loads(exc.read().decode())
                except (ValueError, UnicodeError):
                    rejection = {}
                if (isinstance(rejection, dict) and rejection.get('ok') is False
                        and rejection.get('error_code') == exc.code):
                    raise Rejected('Telegram explicitly rejected the request') from None
                raise RuntimeError('Telegram response uncertain') from None
            if mutating or attempt == 2:
                raise RuntimeError('Telegram response uncertain') from None
            sleeper(2 * (attempt + 1))
            continue
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, UnicodeError):
            if mutating or attempt == 2:
                raise RuntimeError('Telegram response uncertain') from None
            sleeper(2 * (attempt + 1))
            continue
        if not isinstance(result, dict):
            raise RuntimeError('Telegram response uncertain')
        if result.get('ok') is not True:
            if result.get('error_code') == 429:
                delay = float((result.get('parameters') or {}).get('retry_after', 0) or 0)
                if attempt == 2 or delay > 60:
                    raise Rejected('Telegram rate limit; retry deferred')
                sleeper(max(delay, 2 * (attempt + 1)))
                continue
            if isinstance(result.get('error_code'), int) and 400 <= result['error_code'] < 500:
                raise Rejected('Telegram explicitly rejected the request')
            raise RuntimeError('Telegram response uncertain')
        return result
    raise RuntimeError('Telegram response uncertain')


def deliver(root=ROOT, *, persist=persist_watch_paths, opener=urllib.request.urlopen, sleeper=time.sleep):
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    chat = os.environ.get('TELEGRAM_CHAT_ID', '').strip()
    expected = os.environ.get('EXPECTED_TELEGRAM_BOT_USERNAME', BOT).lstrip('@')
    if not token or not chat or expected != BOT:
        raise RuntimeError('WAR_DELIVERY: missing or mismatched war-watch destination configuration')
    text, entry = _payload(root, os.environ.get('TELEGRAM_TEST') == 'true')
    chunks = split_messages(text)
    entry['chunk_count'] = len(chunks)
    ledger_path = root / 'data' / LEDGER_NAME
    receipt_path = root / 'out' / RECEIPT_NAME
    ledger = load_ledger(ledger_path)
    if any(_conflicts(previous, entry) for previous in ledger['deliveries'].values()):
        raise RuntimeError('WAR_DELIVERY: matching confirmed or unresolved send; automatic resend blocked')
    identity = _json_request(f'https://api.telegram.org/bot{token}/getMe', opener, sleeper)
    if (identity.get('result') or {}).get('username') != BOT:
        raise RuntimeError('WAR_DELIVERY: bot identity mismatch')
    key = f"{entry['run_id']}:{entry['run_attempt']}:{entry['alert_sha256']}"
    ledger['deliveries'][key] = entry
    write_json(ledger_path, ledger)
    write_json(receipt_path, entry)
    # This remote write is the boundary: failure here means zero POSTs.
    persist(root, [ledger_path], 'Record war alert delivery intent')
    try:
        for index, chunk in enumerate(chunks, 1):
            request = urllib.request.Request(
                f'https://api.telegram.org/bot{token}/sendMessage',
                data=urllib.parse.urlencode({'chat_id': chat, 'text': chunk,
                    'parse_mode': 'HTML', 'disable_web_page_preview': 'true'}).encode(), method='POST')
            result = _json_request(request, opener, sleeper)
            sent = result.get('result') or {}
            returned_chat = sent.get('chat') or {}
            matches = (str(returned_chat.get('id')) == chat if chat.lstrip('-').isdigit()
                       else str(returned_chat.get('username') or '').casefold() == chat.lstrip('@').casefold())
            message_id = sent.get('message_id')
            if not matches or type(message_id) is not int or message_id <= 0 or message_id in entry['message_ids']:
                raise RuntimeError('Telegram acknowledgement lacks a valid matching destination and message ID')
            entry['chunks'].append({'index': index, 'sha256': digest(chunk.encode()),
                                    'message_id': message_id, 'confirmed_at_kst': stamp()})
            entry['message_ids'].append(message_id)
            entry['target_chat_verified'] = True
            entry['status'] = 'partial'
            write_json(receipt_path, entry)
            write_json(ledger_path, ledger)
            print(f'telegram_chunk_confirmed={index}/{len(chunks)} message_id={message_id}')
        entry['status'] = 'confirmed'
        entry['confirmed_at_kst'] = stamp()
    except Exception as exc:
        entry['status'] = ('rejected' if isinstance(exc, Rejected) and not entry['chunks'] else 'uncertain')
        entry['failure_kind'] = type(exc).__name__
        entry['last_observed_at_kst'] = stamp()
        write_json(receipt_path, entry)
        write_json(ledger_path, ledger)
        persist(root, [ledger_path], 'Record unresolved war alert delivery')
        raise RuntimeError('WAR_DELIVERY: send not fully confirmed; receipt retained and unsafe resend blocked') from None
    write_json(receipt_path, entry)
    write_json(ledger_path, ledger)
    persist(root, [ledger_path], 'Record confirmed war alert delivery')
    print('telegram_delivery_confirmed=true bot=@' + BOT + ' message_ids=' + ','.join(map(str, entry['message_ids'])))
    return entry


def require_confirmed_delivery(alert, pending, audit, receipt_path):
    """Bind state finalization to the exact fully acknowledged payload."""
    try:
        receipt = read_json(receipt_path)
        validate_confirmation(receipt)
        text = alert.read_text(encoding='utf-8').strip()
        ids = read_json(pending)['ids']
        expected_chunks = split_messages(text)
        if (receipt.get('status') != 'confirmed' or receipt.get('bot_username') != BOT
                or receipt.get('target_chat_verified') is not True
                or receipt.get('kind') not in {'war_situation_alert', 'war_situation_alert_partial', 'war_telegram_test'}
                or receipt.get('alert_sha256') != digest(text.encode())
                or receipt.get('pending_sha256') != digest(pending.read_bytes())
                or receipt.get('article_ids') != ids
                or receipt.get('chunk_count') != len(expected_chunks)
                or len(receipt.get('chunks', [])) != len(expected_chunks)):
            raise ValueError('receipt mismatch')
        if receipt['kind'] != 'war_telegram_test':
            evidence = read_json(audit)
            if (receipt.get('evidence_sha256') != digest(audit.read_bytes())
                    or evidence.get('alert_sha256') != receipt['alert_sha256']
                    or set(ids) != {row['id'] for row in evidence['articles'] if row.get('rendered')}):
                raise ValueError('evidence mismatch')
        for index, (chunk, confirmed) in enumerate(zip(expected_chunks, receipt['chunks']), 1):
            if (confirmed.get('index') != index or confirmed.get('sha256') != digest(chunk.encode())
                    or type(confirmed.get('message_id')) is not int or confirmed['message_id'] <= 0):
                raise ValueError('chunk mismatch')
        ids_sent = [row['message_id'] for row in receipt['chunks']]
        if receipt.get('message_ids') != ids_sent or len(ids_sent) != len(set(ids_sent)):
            raise ValueError('message IDs mismatch')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError('WAR_DELIVERY: matching confirmed receipt required; seen state preserved') from exc
    return receipt


def reconcile(root=ROOT, *, persist=persist_watch_paths):
    """Recover only receipts durably confirmed before a failed state write."""
    ledger_path, state_path = root / 'data' / LEDGER_NAME, root / 'data' / STATE_NAME
    ledger = load_ledger(ledger_path)
    ready = [row for row in ledger['deliveries'].values()
             if row['status'] == 'confirmed' and not row.get('state_applied_at_kst')
             and row['kind'] != 'war_telegram_test']
    if not ready:
        print('war_delivery_recovery=none unresolved=' + str(sum(
            row['status'] in UNRESOLVED for row in ledger['deliveries'].values())))
        return 0
    state = read_json(state_path)
    if not isinstance(state.get('seen'), list) or not isinstance(state.get('source_aliases', {}), dict):
        raise RuntimeError('WAR_DELIVERY: existing seen state invalid; preserved')
    seen = list(state['seen'])
    aliases = dict(state.get('source_aliases', {}))
    recovered = 0
    article_receipts = False
    ops_path = root / 'data' / 'war_peace_reconstruction_watch_ops_state.json'
    ops = (read_json(ops_path) if ops_path.exists() else {}) if any(
        row['kind'] == 'operational_source_coverage_warning' for row in ready) else None
    ops_changed = False
    for row in ready:
        validate_confirmation(row)
        if row['kind'] == 'operational_source_coverage_warning':
            snapshot = row.get('ops_state') or {}
            if (snapshot.get('active') is not True or snapshot.get('first_seen_at') != row['incident']
                    or snapshot.get('last_warning_sent_at') != row['ops_warning_at']):
                raise RuntimeError('WAR_DELIVERY: operational recovery proof missing')
            if ops.get('first_seen_at') == row['incident']:
                prior = ops.get('last_warning_sent_at')
                if prior is None or dt.datetime.fromisoformat(prior) < dt.datetime.fromisoformat(row['ops_warning_at']):
                    ops['last_warning_sent_at'] = row['ops_warning_at']
                    ops_changed = True
            else:
                observed = dt.datetime.fromisoformat(snapshot['last_seen_at'])
                previous = ops.get('last_seen_at')
                if previous is None or dt.datetime.fromisoformat(previous) < observed:
                    ops.update(snapshot)
                    ops_changed = True
            row['state_applied_at_kst'] = stamp()
            continue
        article_receipts = True
        for item_id in row['article_ids']:
            if item_id not in seen:
                seen.append(item_id)
                recovered += 1
        if any(target not in row['article_ids'] for target in row['aliases'].values()):
            raise RuntimeError('WAR_DELIVERY: alias target not in confirmed delivery')
        aliases.update(row['aliases'])
        row['state_applied_at_kst'] = stamp()
    paths = [ledger_path]
    if article_receipts:
        state['seen'] = list(dict.fromkeys(seen))[-1200:]
        if aliases or 'source_aliases' in state:
            state['source_aliases'] = {key: value for key, value in aliases.items() if value in state['seen']}
        state['updated_at'] = stamp()
        write_json(state_path, state)
        paths.append(state_path)
    if ops_changed:
        write_json(ops_path, ops)
        paths.append(ops_path)
    write_json(ledger_path, ledger)
    persist(root, paths, 'Recover confirmed war alert state without resending')
    print(f'war_delivery_recovery=confirmed recovered_ids={recovered}')
    return recovered


def finalize(root=ROOT, *, persist=persist_watch_paths):
    import war_peace_reconstruction_watch_integrity as integrity
    integrity.finalize()
    ledger_path = root / 'data' / LEDGER_NAME
    ledger = load_ledger(ledger_path)
    receipt = read_json(root / 'out' / RECEIPT_NAME)
    for row in ledger['deliveries'].values():
        if (row['status'] == 'confirmed' and row['alert_sha256'] == receipt['alert_sha256']
                and row.get('run_id') == receipt.get('run_id')
                and row.get('message_ids') == receipt.get('message_ids')):
            row['state_applied_at_kst'] = stamp()
    write_json(ledger_path, ledger)
    persist(root, [root / 'data' / STATE_NAME, ledger_path], 'Update confirmed war alert state')


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--deliver', action='store_true')
    group.add_argument('--reconcile', action='store_true')
    group.add_argument('--finalize', action='store_true')
    group.add_argument('--commit-data', choices=('ops', 'backoff'))
    args = parser.parse_args()
    if args.deliver:
        deliver()
    elif args.reconcile:
        reconcile()
    elif args.finalize:
        finalize()
    else:
        name = {'ops': 'war_peace_reconstruction_watch_ops_state.json',
                'backoff': 'war_peace_reconstruction_watch_source_backoff.json'}[args.commit_data]
        paths = [ROOT / 'data' / name]
        receipt_path = ROOT / 'out' / RECEIPT_NAME
        if args.commit_data == 'ops' and receipt_path.is_file():
            receipt = read_json(receipt_path)
            if receipt.get('status') == 'confirmed' and receipt.get('kind') == 'operational_source_coverage_warning':
                validate_confirmation(receipt)
                saved = read_json(paths[0])
                ledger_path = ROOT / 'data' / LEDGER_NAME
                ledger = load_ledger(ledger_path)
                for row in ledger['deliveries'].values():
                    if (row['status'] == 'confirmed' and row.get('run_id') == receipt.get('run_id')
                            and row['alert_sha256'] == receipt['alert_sha256']
                            and row['message_ids'] == receipt['message_ids']
                            and saved.get('first_seen_at') == row['incident']
                            and saved.get('last_warning_sent_at') == row['ops_warning_at']):
                        row['state_applied_at_kst'] = stamp()
                write_json(ledger_path, ledger)
                paths.append(ledger_path)
        persist_watch_paths(ROOT, paths, 'Update war watch ' + args.commit_data + ' state')


if __name__ == '__main__':
    main()
