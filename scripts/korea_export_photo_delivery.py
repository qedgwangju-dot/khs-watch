"""Route only Korean transformer exports to chart PNGs; never blind-retry an ambiguous send."""
from __future__ import annotations
import base64, copy, hmac, hashlib, html, json, os, pathlib, sys, uuid
from korea_export_charts import render, check, shift, OFFICIAL
from us_transformer_import_photo import (
    Journal, ExplicitRejection, canonical, digest, now_kst, request_json,
    resolve_chat, send_photo,
)
import us_ai_grid_bottleneck_watch as watcher

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/'out'
SPEC=OUT/'korea_export_photo_specs.json'
RECEIPT=OUT/'korea_export_photo_receipt.json'
PROBLEM=OUT/'korea_export_photo_problem.json'
ALERT=OUT/'us_ai_grid_bottleneck_alert.txt'
STATE=ROOT/'data/us_ai_grid_bottleneck_state.json'
PENDING=OUT/'us_ai_grid_bottleneck_pending_state.json'
VERSION=1
SOURCE='https://www.data.go.kr/data/15100475/openapi.do'


class ExportJournal(Journal):
    def __init__(self):
        super().__init__()
        self.url=self.url.rsplit('/',1)[0]+'/korea_transformer_export_delivery.json'
    def put(self,key,record,prior):
        data,sha=self.read()
        if data['months'].get(key)!=prior: raise ValueError('export journal changed')
        data['months'][key]=record
        args={'message':'chore: checkpoint Korea transformer export photo delivery','branch':'main','content':base64.b64encode(canonical(data)+b'\n').decode()}
        if sha: args['sha']=sha
        try: request_json(self.url,canonical(args),self.headers,'PUT')
        except Exception: pass
        actual,_=self.read()
        if actual['months'].get(key)!=record: raise ValueError('export journal checkpoint not confirmed')


def event_key(spec):
    kind,month=spec['kind'],spec['month']
    key=kind+':'+month
    if kind=='official_us_revision':
        key+=':'+digest(spec.get('before'))[:24]
    elif kind not in OFFICIAL and kind!='article_reference':
        key+=':'+digest(spec.get('prior_episode',{}))[:24]
    return key


def fact_digest(spec):
    history=spec['history'];month=spec['month'];kind=spec['kind']
    if kind in OFFICIAL: keys={shift(month,i) for i in (-12,-3,-2,-1,0)}
    elif kind=='article_reference': keys=set()
    else: keys={shift(max(history),i) for i in range(-3,1)} if history else set()
    return digest({'key':event_key(spec),'history':{m:history[m] for m in sorted(keys) if m in history},
                   'before':spec.get('before'),'reference':spec.get('reference') if kind=='article_reference' else None,
                   'import_month':spec.get('import_month'),'status':spec.get('status')})


def caption(spec,i,total):
    labels={'official_us_month':'신규 월간','official_us_revision':'공식 정정','official_us_format_upgrade':'보충·재확인',
            'article_reference':'보도 기준선','kcs_connection_restored':'API 연결 회복','kcs_access_blocker':'API 접근 장애'}
    s=f'<b>한국→미국 변압기 수출 | {html.escape(spec["month"])} | {labels.get(spec["kind"],"후속 확인")} {i}/{total}</b>\n'
    s+=f'<a href="{SOURCE}">관세청 API</a>'
    u=str((spec.get('reference') or {}).get('source_url') or '')
    if u.startswith(('https://v.daum.net/','https://www.inews24.com/')):s+=f' · <a href="{html.escape(u,quote=True)}">보도 원문(집계범위 별도)</a>'
    return s+'\n순중량·FOB 기준. 기업별 매출 및 개별 계약단가와 구분.'


def deliver(spec,token,destination,journal,resolve=resolve_chat,send=send_photo,renderer=render,output=None):
    key=event_key(spec);h=fact_digest(spec);cid=resolve(token,destination)
    if type(cid) is not int: raise ValueError('unverified destination')
    route=hmac.new(token.encode(),str(cid).encode(),hashlib.sha256).hexdigest()
    plan_key=key+':plan'
    data,_=journal.read();plan=data['months'].get(plan_key)
    shown=copy.deepcopy(spec)
    if plan:
        if plan.get('facts')!=h or plan.get('route')!=route or plan.get('version')!=VERSION:
            raise ValueError('export event changed; reconcile previous delivery first')
        for field in ('rate','rate_date','notice'): shown[field]=plan.get(field)
    pages=renderer(shown)
    if not pages: raise ValueError('no chart pages')
    if plan:
        if plan.get('page_count')!=len(pages): raise ValueError('export page count changed')
    else:
        plan={'status':'planned','version':VERSION,'facts':h,'route':route,'page_count':len(pages),
              'rate':shown.get('rate'),'rate_date':shown.get('rate_date'),'notice':shown.get('notice')}
        journal.put(plan_key,plan,None)
    if output is not None:
        output.mkdir(parents=True,exist_ok=True)
        for i,blob in enumerate(pages,1):
            (output/f'korea_export_report_{shown["month"]}_{digest(key)[:12]}_{i}.png').write_bytes(blob)
    receipts=[]
    for i,blob in enumerate(pages,1):
        page_key=key+':page:'+str(i)
        data,_=journal.read();old=data['months'].get(page_key)
        page_hash=digest({'facts':h,'version':VERSION,'page':i,'pages':len(pages)})
        if old:
            if old.get('snapshot_sha256')!=page_hash or old.get('route')!=route:
                raise ValueError('export page differs from journal')
            if old.get('status')=='confirmed' and old.get('recipient_verified') is True and type(old.get('message_id')) is int and old['message_id']>0:
                receipts.append(old);continue
            if old.get('status')!='rejected': raise ValueError('prior export photo unresolved; no automatic resend')
        record={'status':'attempting','snapshot_sha256':page_hash,'route':route,'attempt':uuid.uuid4().hex,'at_kst':now_kst()}
        journal.put(page_key,record,old)
        try:
            mid=send(token,cid,blob,caption(shown,i,len(pages)))
            if type(mid) is not int or mid<=0: raise ValueError('invalid acknowledgement')
        except ExplicitRejection:
            journal.put(page_key,{**record,'status':'rejected'},record)
            raise
        except Exception:
            try: journal.put(page_key,{**record,'status':'unconfirmed'},record)
            except Exception: pass
            raise
        confirmed={**record,'status':'confirmed','recipient_verified':True,'message_id':mid,'confirmed_at_kst':now_kst()}
        journal.put(page_key,confirmed,record);receipts.append(confirmed)
    return {'message_ids':[r['message_id'] for r in receipts],'recipient_verified':True,'confirmed_at_kst':max(r['confirmed_at_kst'] for r in receipts)}


def partition(text,specs):
    rest=text
    for spec in specs:
        notice=spec['notice']
        if not notice or rest.count(notice)!=1: raise ValueError('export alert partition mismatch')
        rest=rest.replace(notice,'',1)
    return rest.strip()


def write_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def restore_export():
    before=json.loads(STATE.read_text(encoding='utf-8'))
    pending=json.loads(PENDING.read_text(encoding='utf-8'))
    if 'korea_transformer_exports' in before:pending['korea_transformer_exports']=before['korea_transformer_exports']
    else:pending.pop('korea_transformer_exports',None)
    write_json(PENDING,pending)


def preview():
    state=json.loads(STATE.read_text(encoding='utf-8'))
    data=state.get('korea_transformer_exports') or {}
    history=data.get('official_us_by_month') or {}
    month=data.get('latest_official_us_month')
    if not month or month not in history:
        print('korea_export_preview=no_verified_data');return
    check(history[month],month)
    rate,day=watcher.usdkrw_rate()
    spec={'kind':'official_us_month','month':month,'history':history,'rate':rate,'rate_date':day,
          'import_month':(state.get('transformer_imports') or {}).get('latest_month'),'notice':''}
    OUT.mkdir(parents=True,exist_ok=True)
    for i,blob in enumerate(render(spec),1):
        (OUT/f'korea_export_preview_{month}_{i}.png').write_bytes(blob)
    print('korea_export_preview=verified_png month='+month+' no_telegram_send=true')


def main():
    if '--preview' in sys.argv:preview();return
    if not SPEC.exists():return
    specs=json.loads(SPEC.read_text(encoding='utf-8'))
    if not isinstance(specs,list) or not specs:raise ValueError('invalid export specs')
    if os.environ.get('GRID_MANUAL_TEST')=='true':
        restore_export();return
    original=ALERT.read_text(encoding='utf-8').strip()
    rest=partition(original,specs)
    ALERT.write_text(rest+'\n' if rest else '',encoding='utf-8')
    records=[];problems=[]
    for spec in specs:
        try:
            rec=deliver(spec,os.environ['DATA_CENTER_TELEGRAM_BOT_TOKEN'].strip(),
                        os.environ['DATA_CENTER_TELEGRAM_CHAT_ID'].strip(),ExportJournal(),output=OUT)
            records.append(rec)
            print('korea_export_photo_confirmed=true month='+spec['month']+' kind='+spec['kind']+' pages='+str(len(rec['message_ids'])))
        except Exception as exc:
            problems.append({'month':spec['month'],'kind':spec['kind'],'category':type(exc).__name__})
            print('korea_export_photo_confirmed=false month='+spec['month']+' category='+type(exc).__name__)
    if records:
        write_json(RECEIPT,{'message_ids':[i for r in records for i in r['message_ids']],
                           'recipient_verified':True,'confirmed_at_kst':max(r['confirmed_at_kst'] for r in records)})
    if problems:
        restore_export()
        write_json(PROBLEM,{'status':'unconfirmed','events':problems})


if __name__=='__main__':main()
