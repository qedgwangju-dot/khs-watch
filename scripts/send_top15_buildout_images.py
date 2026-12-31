#!/usr/bin/env python3
"""Target-only image delivery; durable receipt journal prevents ambiguous retries."""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

import requests

STATE = Path('data/us_ai_data_center_buildout_state.json')
PENDING = Path('out/us_ai_data_center_buildout_pending_state.json')
STATUS = Path('out/us_ai_data_center_buildout_status.md')
JOURNAL_PATH = Path('data/us_ai_data_center_buildout_image_delivery.json')
SOURCE = 'https://epoch.ai/data/ai-data-centers'
METHOD = 'https://epoch.ai/data/data-centers-documentation/methodology'


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, obj):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)


def ref_projects(state):
    return state.get('alert_reference_projects') or state.get('projects') or []


def stable_id(base, candidate):
    # Include both comparison anchor and the new snapshot: a later return to a
    # previously reported capacity can be a genuine new change.
    return hashlib.sha256(json.dumps([ref_projects(base), ref_projects(candidate)],
                                     sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


class Journal:
    def __init__(self):
        repo = os.environ['GITHUB_REPOSITORY']
        token = os.environ['EPOCH_JOURNAL_TOKEN']
        if repo != 'qedgwangju-dot/khs-watch' or not token:
            raise RuntimeError('journal repository/credential invalid')
        self.url = f'https://api.github.com/repos/{repo}/contents/{JOURNAL_PATH.as_posix()}'
        self.headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json',
                        'X-GitHub-Api-Version': '2022-11-28'}

    def read(self):
        r = requests.get(self.url, headers=self.headers, params={'ref':'main'}, timeout=15)
        if r.status_code == 404:
            return None, None
        r.raise_for_status()
        result = r.json()
        return json.loads(base64.b64decode(result['content'])), result['sha']

    def write(self, value, expected_sha):
        body = {'message': f"Record Epoch top15 image delivery {value['status']} [skip ci]", 'branch':'main',
                'content':base64.b64encode((json.dumps(value, ensure_ascii=False, indent=2)+'\n').encode()).decode()}
        if expected_sha:
            body['sha'] = expected_sha
        r = requests.put(self.url, headers=self.headers, json=body, timeout=20)
        if r.status_code not in (200,201):
            raise RuntimeError(f'journal write HTTP {r.status_code}')
        value_saved, sha_saved = self.read()
        if value_saved != value or sha_saved != r.json()['content']['sha']:
            raise RuntimeError('journal readback mismatch')
        return sha_saved


def restore_confirmed(base, journal):
    if not journal:
        return base
    if journal.get('status') != 'confirmed':
        journal = journal.get('last_confirmed')
        if not journal or journal.get('status') != 'confirmed':
            return base
    candidate = journal.get('candidate') or {}
    receipt = candidate.get('image_delivery_receipt') or {}
    projects = candidate.get('alert_reference_projects') or []
    ids = receipt.get('message_ids') or []
    if (receipt.get('event_id') != journal.get('event_id') or not receipt.get('destination_verified')
            or not receipt.get('all_pages_accepted') or not 2 <= len(ids) <= 10
            or len(set(ids)) != len(ids) or not all(type(x) is int and x > 0 for x in ids)
            or receipt.get('page_count') != len(ids) or len(projects) != 15
            or len({p['name'] for p in projects}) != 15 or not receipt.get('confirmed_at_utc')):
        raise RuntimeError('confirmed journal malformed')
    current = base.get('image_delivery_receipt') or {}
    if current.get('confirmed_at_utc','') > receipt['confirmed_at_utc'] or (current.get('event_id') == receipt['event_id'] and current.get('confirmed_at_utc') == receipt['confirmed_at_utc']):
        return base
    # Preserve the latest observed snapshot. Recover only the delivered anchor.
    restored = copy.deepcopy(base)
    restored['alert_reference_projects'] = copy.deepcopy(projects)
    restored['last_reported_changes'] = copy.deepcopy(candidate.get('last_reported_changes', []))
    restored['image_delivery_receipt'] = copy.deepcopy(receipt)
    restored.pop('image_delivery_error', None)
    return restored


def restore_local_reference(base):
    # The existing workflow synchronizes main before running the watcher.
    # Recover even on a silent scan after a previous bulk-state push failed.
    if not JOURNAL_PATH.exists():
        return base
    journal = read_json(JOURNAL_PATH)
    if journal.get('status') not in ('confirmed','rejected','sending','unknown'):
        raise RuntimeError('image journal status invalid')
    return restore_confirmed(base, journal)


def hold(base, reason):
    held = copy.deepcopy(base)
    held['last_check_status'] = 'image_delivery_unconfirmed'
    held['image_delivery_error'] = reason
    write_json(PENDING, held)
    with STATUS.open('a', encoding='utf-8') as f:
        f.write('\n- 15개 프로젝트 PNG 송출 보류: ' + reason + '\n')
    print('::warning::Epoch top15 image delivery held: ' + reason)
    return 0


def verify_response(data, count, chat_id):
    messages = data.get('result') if isinstance(data,dict) and data.get('ok') is True else None
    if not isinstance(messages,list) or len(messages) != count:
        raise ValueError('album count or success missing')
    ids = []
    groups = set()
    for msg in messages:
        if not isinstance(msg,dict):
            raise ValueError('invalid album receipt')
        mid = msg.get('message_id')
        if type(mid) is not int or mid <= 0 or str((msg.get('chat') or {}).get('id')) != str(chat_id) or not msg.get('photo'):
            raise ValueError('photo/chat/message mismatch')
        ids.append(mid)
        groups.add(msg.get('media_group_id'))
    if len(set(ids)) != count or len(groups) != 1 or not next(iter(groups)):
        raise ValueError('duplicate IDs or album group mismatch')
    return ids


def telegram_upload(token, chat_id, pages, eid):
    if not 2 <= len(pages) <= 10:
        raise ValueError('album page limit')
    caption = f'미국 주요 AI 데이터센터 건설 현황 | {len(pages)}장 | ID {eid[:12]}\nEpoch 추정 IT전력(실제 전원 인가·가동률 아님)\n원문: {SOURCE}\n방법론: {METHOD}'
    data = {'chat_id':str(chat_id)}
    with ExitStack() as stack:
        files = {}; media = []
        for i,page in enumerate(pages):
            name = f'page{i}'
            files[name] = (page.name, stack.enter_context(page.open('rb')), 'image/png')
            item = {'type':'photo', 'media':f'attach://{name}'}
            if i == 0:
                item['caption'] = caption
            media.append(item)
        data['media'] = json.dumps(media, ensure_ascii=False)
        try:
            r = requests.post(f'https://api.telegram.org/bot{token}/sendMediaGroup', data=data,
                              files=files, timeout=(10,60), allow_redirects=False)
            body = r.json()
        except Exception:
            return 'unknown', [], 'Telegram 응답 미확인'
        if r.ok and isinstance(body,dict) and body.get('ok') is True:
            try:
                return 'confirmed', verify_response(body,len(pages),chat_id), ''
            except ValueError:
                return 'unknown', [], 'Telegram 성공 응답 검증 불충분'
        if (r.status_code in (400,401,403,404,413,429) and isinstance(body,dict)
                and body.get('ok') is False and body.get('error_code') == r.status_code):
            return 'rejected', [], f'Telegram 명시적 거절 HTTP {r.status_code}'
        return 'unknown', [], f'Telegram 결과 불명확 HTTP {r.status_code}'


def send_buildout(report_path, token, chat):
    base = read_json(STATE)
    candidate = read_json(PENDING)
    try:
        journal = Journal()
        last, sha = journal.read()
        base = restore_confirmed(base, last)
        if last and last.get('status') in ('sending','unknown'):
            return hold(base, '이전 송출 결과 미확인·중복 방지를 위해 자동 재전송 금지')
        if last and last.get('status') not in ('confirmed','rejected'):
            return hold(base, '전송 기록 상태 미확인')
        from us_ai_data_center_buildout_watch import changes, report_reference, enrich_reference_confidence
        projects = candidate.get('projects') or []
        reference = report_reference(base)
        chg = changes(reference, projects)
        if not chg:
            # A confirmed journal may have recovered the anchor before a stale
            # report reached this function. No format-only or duplicate sends.
            candidate['alert_reference_projects'] = enrich_reference_confidence(reference['projects'],projects)
            candidate['last_reported_changes'] = base.get('last_reported_changes',[])
            candidate['last_changes'] = []
            candidate['last_check_status'] = 'no_meaningful_change'
            if base.get('image_delivery_receipt'):
                candidate['image_delivery_receipt'] = base['image_delivery_receipt']
            candidate.pop('image_delivery_error',None)
            write_json(PENDING,candidate)
            print('epoch_top15_image_duplicate_suppressed=true')
            return 0
        candidate['alert_reference_projects'] = projects
        candidate['last_reported_changes'] = chg
        candidate['last_changes'] = chg
        eid = stable_id(base,candidate)
        if last and last.get('status') == 'confirmed' and last.get('event_id') == eid:
            return hold(base,'이미 확인된 보고 ID·자동 중복 전송 방지')
        # Resolve destination before any POST; do not persist the chat ID.
        r = requests.get(f'https://api.telegram.org/bot{token}/getChat',params={'chat_id':chat},timeout=15)
        info = r.json(); dest = info.get('result') or {}; chat_id = dest.get('id')
        if not r.ok or info.get('ok') is not True or type(chat_id) is not int:
            return hold(base,'Telegram 수신처 사전 검증 실패')
        configured = str(chat).strip()
        if configured.lstrip('-').isdigit():
            matches = str(chat_id) == configured
        elif configured.startswith('@'):
            names = [dest.get('username',''),*(dest.get('active_usernames') or [])]
            matches = configured[1:].lower() in [str(v).lower() for v in names]
        else:
            matches = False
        if not matches:
            return hold(base,'Telegram 수신처 불일치')
        from render_top15_buildout_image import render
        pages = render(projects,reference['projects'],candidate.get('dataset_dates') or {},chg,Path('out/epoch_top15_images'))
        if not 2 <= len(pages) <= 10 or any(not p.is_file() or not 0 < p.stat().st_size <= 9_500_000 for p in pages):
            return hold(base,'PNG 파일 또는 페이지 사전 검증 실패')
        attempt = {'version':1,'event_id':eid,'status':'sending','started_at_utc':now(),
                   'run_id':os.getenv('GITHUB_RUN_ID',''),'page_count':len(pages),
                   'report_sha256':hashlib.sha256(report_path.read_bytes()).hexdigest(),
                   'image_sha256':[hashlib.sha256(p.read_bytes()).hexdigest() for p in pages]}
        if last:
            checkpoint = last if last.get('status') == 'confirmed' else last.get('last_confirmed')
            if checkpoint:
                # Preserve the most recent confirmed anchor if a later POST is rejected/unknown.
                attempt['last_confirmed'] = {k:checkpoint[k] for k in ('status','event_id','candidate') if k in checkpoint}
        sha = journal.write(attempt,sha)
        status,ids,reason = telegram_upload(token,chat_id,pages,eid)
        terminal = dict(attempt,status=status,finished_at_utc=now(),reason=reason)
        if status == 'confirmed':
            receipt = {'event_id':eid,'status':'confirmed','method':'sendMediaGroup','message_ids':ids,
                       'page_count':len(pages),'destination_verified':True,'all_pages_accepted':True,
                       'confirmed_at_utc':now(),'run_id':os.getenv('GITHUB_RUN_ID','')}
            candidate['image_delivery_receipt'] = receipt
            candidate.pop('image_delivery_error',None)
            terminal['candidate'] = candidate
            terminal.pop('last_confirmed',None)
        journal.write(terminal,sha)
        if status != 'confirmed':
            return hold(base,reason)
        write_json(PENDING,candidate)
        print(f'epoch_top15_image_telegram_confirmed=true pages={len(pages)} receipt_ids_verified=true chat_id_matches_config=true')
        return len(pages)
    except Exception as exc:
        # Never expose HTTP exception text, token or private destination.
        return hold(base,f'PNG 준비·송출 기록 확인 실패 ({type(exc).__name__})')


def regression_checks():
    import tempfile
    from unittest.mock import patch
    from PIL import Image
    from render_top15_buildout_image import render, validated
    from us_ai_data_center_buildout_watch import changes
    projects = [{'name':str(i),'display':f'Project {i}','planned_mw':1000,'current_mw':100,
                 'progress':10.,'completion':'2028.4Q','completion_date':'2028-12-31',
                 'stage':'부분 가동·가동 확대','mw_quality':'현재 추정 IT전력·부분 가동/건설 병행',
                 'owner':'MS','users':'MS','investors':'미기재','energy_site':'계통전력',
                 'energy_future':'기업 장기전원 미확인','energy_quality':'공식','risk':False} for i in range(15)]
    prior = copy.deepcopy(projects); prior[0]['current_mw']=0; prior[0]['progress']=0.
    base={'initialized':True,'projects':prior,'alert_reference_projects':prior}
    target={'initialized':True,'projects':projects,'alert_reference_projects':projects,
            'dataset_dates':{'metadata':'Dec 30, 2026','timeline':'Dec 30, 2026'}}
    assert sum(r[4] for r in validated(projects,prior)) == 100
    assert stable_id(base,target) != stable_id(target,base)
    assert changes({'projects':prior},projects)
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); pages=render(projects,prior,target['dataset_dates'],['fixture +100 MW'],root)
        assert 2 <= len(pages) <= 10
        for p in pages:
            with Image.open(p) as img:
                assert img.format=='PNG' and img.width+img.height<=10000
                img.verify()
        messages=[{'message_id':100+i,'chat':{'id':123},'photo':[{'file_id':'fixture'}],'media_group_id':'group'} for i in range(len(pages))]
        assert verify_response({'ok':True,'result':messages},len(pages),123)==[x['message_id'] for x in messages]
        for body in ({'ok':False},{'ok':True,'result':messages[:-1]}, {'ok':True,'result':[dict(x,chat={'id':456}) for x in messages]}):
            try:verify_response(body,len(pages),123)
            except ValueError:pass
            else:raise AssertionError('invalid album accepted')
        with patch('requests.post',side_effect=requests.Timeout) as post:
            assert telegram_upload('fixture',123,pages,'fixture')[0]=='unknown' and post.call_count==1
        class Response:
            ok=True;status_code=200
            def json(self):return {'ok':True,'result':messages}
        with patch('requests.post',return_value=Response()) as post:
            assert telegram_upload('fixture',123,pages,'fixture')[0]=='confirmed' and post.call_count==1
        state,pending,status=(root/x for x in ('state.json','pending.json','status.md'))
        report=root/'report.txt';report.write_text('fixture',encoding='utf-8');status.write_text('',encoding='utf-8')
        class MockJournal:
            def __init__(self):self.value=None;self.sha=None;self.count=0
            def read(self):return copy.deepcopy(self.value),self.sha
            def write(self,value,expected):
                assert expected==self.sha
                self.count+=1;self.sha=str(self.count);self.value=copy.deepcopy(value);return self.sha
        class Chat:
            ok=True
            def json(self):return {'ok':True,'result':{'id':123}}
        j=MockJournal()
        def reset():write_json(state,base);write_json(pending,target)
        reset()
        with patch.dict(globals(),{'STATE':state,'PENDING':pending,'STATUS':status,'Journal':lambda:j}), \
             patch('requests.get',return_value=Chat()),patch('render_top15_buildout_image.render',return_value=pages):
            with patch.dict(globals(),{'telegram_upload':lambda *args:('confirmed',[x['message_id'] for x in messages],'')}):
                assert send_buildout(report,'fixture','123')==len(pages)
            assert j.value['status']=='confirmed' and j.count==2
            assert restore_confirmed(base,j.value)['alert_reference_projects']==projects
            assert restore_confirmed(base,{'status':'unknown','last_confirmed':j.value})['alert_reference_projects']==projects
            reset()
            with patch.dict(globals(),{'telegram_upload':lambda *args:(_ for _ in ()).throw(AssertionError('duplicate POST'))}):
                assert send_buildout(report,'fixture','123')==0 and j.count==2
            assert read_json(pending)['alert_reference_projects']==projects
            j=MockJournal();reset()
            with patch.dict(globals(),{'telegram_upload':lambda *args:('unknown',[],'fixture timeout')}):
                assert send_buildout(report,'fixture','123')==0
            assert j.value['status']=='unknown' and read_json(pending)['alert_reference_projects']==prior
            reset()
            with patch.dict(globals(),{'telegram_upload':lambda *args:(_ for _ in ()).throw(AssertionError('unknown POST'))}):
                assert send_buildout(report,'fixture','123')==0 and j.count==2
    print('epoch_top15_image_render_receipt_recovery_regression=passed telegram_send=false')


if __name__ == '__main__':
    regression_checks()
