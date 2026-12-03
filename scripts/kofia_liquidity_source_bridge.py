"""Bind source-only runner output to the same run, code and saved baseline.

This helper never sends a message and does not weaken the independent source or
semantic guards, which must still run on the existing hosted sender.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re

FILES = ('kofia_liquidity_source_evidence.json', 'kofia_liquidity_status.md',
         'kofia_liquidity_alert.html', 'kofia_liquidity_pending_state.json')
MANIFEST = 'kofia_liquidity_source_bridge.json'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def create(out, state, run_id, code_sha, query_outcome):
    if not re.fullmatch(r'[0-9]+', run_id) or not re.fullmatch(r'[0-9a-f]{40}', code_sha):
        raise ValueError('invalid workflow run ID or checked-out source SHA')
    if query_outcome not in ('success', 'failure') or not state.is_file():
        raise ValueError('missing query outcome or source baseline state')
    data = {'version': 1, 'run_id': run_id, 'code_sha': code_sha,
            'query_outcome': query_outcome, 'state_sha256': digest(state),
            'files': {name: digest(out / name) for name in FILES}}
    out.mkdir(parents=True, exist_ok=True)
    (out / MANIFEST).write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    return data


def read(out, run_id):
    data = json.loads((out / MANIFEST).read_text(encoding='utf-8'))
    if data.get('version') != 1 or data.get('run_id') != run_id:
        raise ValueError('source bundle is not from this workflow run')
    if not re.fullmatch(r'[0-9a-f]{40}', str(data.get('code_sha') or '')):
        raise ValueError('source bundle checkout SHA invalid')
    if set(data.get('files') or {}) != set(FILES):
        raise ValueError('source bundle file inventory invalid')
    for name in FILES:
        if digest(out / name) != data['files'][name]:
            raise ValueError('source bundle file digest mismatch: '+name)
    return data


def verify(out, state, run_id, code_sha):
    data = read(out, run_id)
    if data['code_sha'] != code_sha or data['state_sha256'] != digest(state):
        raise ValueError('source bundle code or saved baseline changed')
    if data['query_outcome'] != 'success':
        raise ValueError('official source query did not succeed')
    source_path = out / 'kofia_liquidity_source_evidence.json'
    if not source_path.is_file():
        raise ValueError('official source evidence missing')
    source = json.loads(source_path.read_text(encoding='utf-8'))
    if (source.get('phase') not in ('validated', 'alignment_pending') or
            source.get('code_sha') != code_sha or str(source.get('run_id') or '') != run_id):
        raise ValueError('official source phase, run ID or code SHA invalid')
    saved = json.loads(state.read_text(encoding='utf-8'))
    if source.get('phase') == 'validated' and source.get('prior_fingerprint') != saved.get('fingerprint'):
        raise ValueError('official source refers to a different saved baseline')
    pending_path = out / 'kofia_liquidity_pending_state.json'
    alert_path = out / 'kofia_liquidity_alert.html'
    if pending_path.is_file() != alert_path.is_file():
        raise ValueError('partial KOFIA pending message')
    if pending_path.is_file():
        pending = json.loads(pending_path.read_text(encoding='utf-8'))
        if pending.get('prior_fingerprint') != saved.get('fingerprint'):
            raise ValueError('source bundle refers to a different saved baseline')
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('action', choices=('create', 'read-sha', 'verify'))
    ap.add_argument('--out', type=Path, default=Path('out'))
    ap.add_argument('--state', type=Path, default=Path('data/kofia_liquidity_state.json'))
    args = ap.parse_args()
    run_id = os.environ.get('GITHUB_RUN_ID', '')
    if args.action == 'create':
        create(args.out, args.state, run_id, os.environ.get('KOFIA_CODE_SHA', ''),
               os.environ.get('KOFIA_QUERY_OUTCOME', ''))
        print('source_only_bundle_created=true')
    elif args.action == 'read-sha':
        print(read(args.out, run_id)['code_sha'])
    else:
        verify(args.out, args.state, run_id, os.environ.get('KOFIA_CODE_SHA', ''))
        print('source_only_bundle_verified=true')


if __name__ == '__main__':
    main()
