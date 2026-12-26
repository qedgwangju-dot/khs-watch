"""ROBOTIS PNG delivery adapter, using existing receipt-bound text sender.
Only events with chartable data receive PNG documents. Each text chunk is
confirmed only after all required PNG documents
are acknowledged by Telegram, recipient-verified and downloaded byte-for-byte.
Lost replies remain ambiguous under existing recovery; no automatic replay.
"""
from __future__ import annotations
import hashlib, html, json, os, re, sys, urllib.request, uuid
from pathlib import Path
import robot_watch_delivery as d
import robot_watch_visual as v
import robot_watch_ms_almanac_dec26 as ms
OUT=Path('out/robotis_visual')
MANIFEST='manifest.json'; JOURNAL='visual_receipts.json'
def read_json(p):return json.loads(p.read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def article_blocks(chunk,pending):
    """Map only complete, existing article blocks to their selected keys."""
    events={x['key']:x for x in pending.get('last_selected_events',[])}
    links={x['link']:x['key'] for x in events.values()}
    ms=list(d._ARTICLE.finditer(chunk['text']));blocks={}
    for j,m in enumerate(ms):
        block=chunk['text'][m.start():ms[j+1].start() if j+1<len(ms) else len(chunk['text'])]
        found={links[u] for u in d._html_links(block) if u in links}
        if len(found)!=1:raise d.DeliveryError('Visual article mapping incomplete')
        k=next(iter(found))
        if k in blocks:raise d.DeliveryError('Duplicate visual article mapping')
        blocks[k]=(events[k],block)
    if set(blocks)!=set(chunk['event_keys']):raise d.DeliveryError('Visual article coverage mismatch')
    return blocks

def image_count(key,block):
    """Use real quantitative charts only; never render a generic flow-only page.

    Reviewed quantitative report keeps its two existing data charts. Otherwise
    the existing parser must actually identify a comparable pair or meaningful
    ratio in the complete final article. Dates, model numbers, certificate
    numbers and isolated narrative milestones do not themselves justify PNG.
    A missing eligible chart is an error, not permission to omit its data.
    """
    if key==v.GARTNER_KEY:return 2
    if key==ms.KEY:return 2
    pairs,ratios=v.numbers(block)
    return 1 if pairs or ratios else 0

def prepare(text,pending,root=OUT):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    chunks=d.build_chunks(text,pending)
    plan={'schema':2,'text_sha256':d._digest(text.strip()),'pending_sha256':d._pending_digest(pending),'chunks':[]}
    for i,c in enumerate(chunks):
        blocks=article_blocks(c,pending);pages=[];text_only=[]
        for k in c['event_keys']:
            event,block=blocks[k]
            count=image_count(k,block)
            if not count:
                text_only.append(k)
                print('ROBOTIS text-only event '+k[:12]+': no chartable comparison or ratio; complete text retained',flush=True)
                continue
            funcs=[v.gartner,v.hands] if k==v.GARTNER_KEY else [ms.market_png,ms.component_png] if k==ms.KEY else [None]
            if len(funcs)!=count:raise d.DeliveryError('Visual chart policy mismatch')
            for fn in funcs:
                name=f'robot_report_{i+1}_{len(pages)+1}.png';path=root/name
                meta=fn(path) if fn else v.generic(path,event,block)
                if not any(x.get('type') in ('bar','ratio','line') for x in meta.get('charts',[])) or not 0<path.stat().st_size<=8*1024*1024:
                    raise d.DeliveryError('Quantitative visual quality gate failed')
                pages.append(dict(event_key=k,name=name,**meta))
                print('ROBOTIS PNG prepared '+name+' '+str(meta['width'])+'x'+str(meta['height'])+' chart_types='+','.join(x['type'] for x in meta['charts'])+' sha256='+meta['sha256']+' pixels='+meta['pixel_sha256'],flush=True)
        plan['chunks'].append({'index':i,'sha256':c['sha256'],'event_keys':c['event_keys'],'text_only_event_keys':text_only,'pages':pages})
    # Recompute policy/coverage from final text before persisting manifest.
    validate(plan,text,pending,root)
    d._atomic_json(root/MANIFEST,plan)
    return plan

def validate(plan,text,pending,root):
    root=Path(root)
    if plan.get('schema')!=2 or plan.get('text_sha256')!=d._digest(text.strip()) or plan.get('pending_sha256')!=d._pending_digest(pending):raise d.DeliveryError('Visual plan content mismatch')
    chunks=d.build_chunks(text,pending); rows=plan.get('chunks',[])
    if len(rows)!=len(chunks):raise d.DeliveryError('Visual plan chunk count mismatch')
    names=set()
    for i,(c,row) in enumerate(zip(chunks,rows)):
        if row['index']!=i or row['sha256']!=c['sha256'] or row['event_keys']!=c['event_keys']:raise d.DeliveryError('Visual plan chunk mismatch')
        blocks=article_blocks(c,pending)
        required={k:image_count(k,blocks[k][1]) for k in c['event_keys']}
        expected_text_only=[k for k in c['event_keys'] if required[k]==0]
        if row.get('text_only_event_keys')!=expected_text_only:raise d.DeliveryError('Text-only classification mismatch')
        actual={k:0 for k in c['event_keys']}
        for x in row['pages']:
            k=x['event_key']
            if k not in actual:raise d.DeliveryError('Unexpected PNG event')
            actual[k]+=1
            name=x['name']
            if not re.fullmatch(r'robot_report_\d+_\d+\.png',name) or name in names:raise d.DeliveryError('Invalid visual path')
            names.add(name);path=root/name
            if sha(path)!=x['sha256'] or not any(y.get('type') in ('bar','ratio','line') for y in x.get('charts',[])):raise d.DeliveryError('PNG changed or quantitative chart absent')
            from PIL import Image
            with Image.open(path) as im:
                if im.format!='PNG' or im.size!=(x['width'],x['height']) or im.mode!='RGB' or hashlib.sha256(im.tobytes()).hexdigest()!=x['pixel_sha256']:raise d.DeliveryError('PNG pixel mismatch')
        if actual!=required:raise d.DeliveryError('Quantitative PNG coverage mismatch')
    return chunks
def document(token,chat,path,caption):
    boundary='----RobotVisual'+uuid.uuid4().hex
    data=[]
    for name,value in (('chat_id',chat),('caption',caption),('disable_content_type_detection','true')):
        data.append(('--'+boundary+'\r\nContent-Disposition: form-data; name="'+name+'"\r\n\r\n'+value+'\r\n').encode('utf-8'))
    data.append(('--'+boundary+'\r\nContent-Disposition: form-data; name="document"; filename="'+path.name+'"\r\nContent-Type: image/png\r\n\r\n').encode())
    data.extend([path.read_bytes(),('\r\n--'+boundary+'--\r\n').encode()])
    req=urllib.request.Request('https://api.telegram.org/bot'+token+'/sendDocument',data=b''.join(data),headers={'Content-Type':'multipart/form-data; boundary='+boundary})
    try:
        with urllib.request.build_opener(d._NoRedirect()).open(req,timeout=40) as resp:return json.loads(d._read_bounded(resp,d.MAX_API_BODY))
    except Exception:raise d.DeliveryError('PNG document upload response unresolved') from None
def read_remote(token,file_id):
    try:
        result=d._telegram(token,'getFile',{'file_id':file_id})
        path=(result.get('result') or {}).get('file_path','')
        if not result.get('ok') or not re.fullmatch(r'[A-Za-z0-9_./-]+',path) or path.startswith('/') or '..' in path.split('/'):raise ValueError
        req=urllib.request.Request('https://api.telegram.org/file/bot'+token+'/'+path)
        with urllib.request.build_opener(d._NoRedirect()).open(req,timeout=35) as resp:return d._read_bounded(resp,8*1024*1024)
    except Exception:raise d.DeliveryError('PNG Telegram byte verification unresolved') from None
class Transport:
    def __init__(self,text,pending,root,token,chat,api=None,upload=None,download=None):
        self.text=text;self.pending=pending;self.root=Path(root);self.token=token;self.chat=chat
        self.api=api or (lambda method,payload=None:d._telegram(token,method,payload))
        self.upload=upload or (lambda path,caption:document(token,chat,path,caption))
        self.download=download or (lambda f:read_remote(token,f))
        self.i=0;self.rows=[];self.plan=None
    def save(self):d._atomic_json(self.root/JOURNAL,self.rows)
    def __call__(self,method,payload=None):
        if method=='getMe':
            self.plan=read_json(self.root/MANIFEST)
            self.chunks=validate(self.plan,self.text,self.pending,self.root)
            if (self.root/JOURNAL).exists() and read_json(self.root/JOURNAL):raise d.DeliveryError('Existing PNG evidence cannot be replayed')
            self.save()
            return self.api(method,payload)
        if method!='sendMessage' or self.plan is None or self.i>=len(self.chunks):raise d.DeliveryError('Unexpected visual delivery call')
        if payload.get('text')!=self.chunks[self.i]['text'] or payload.get('chat_id')!=self.chat:raise d.DeliveryError('Visual/text route mismatch')
        row={'chunk_index':self.i,'event_keys':self.chunks[self.i]['event_keys'],'text_only_event_keys':self.plan['chunks'][self.i]['text_only_event_keys'],'status':'in_flight','pages':[]}
        self.rows.append(row);self.save()
        for x in self.plan['chunks'][self.i]['pages']:
            p=self.root/x['name'];pr={'name':p.name,'event_key':x['event_key'],'sha256':x['sha256'],'status':'in_flight'}
            row['pages'].append(pr);self.save()
            reply=self.upload(p,'로봇 시장·공급망 차트 보고서 | 상세 본문 별도')
            if reply.get('ok') is not True:raise d.DeliveryError('PNG upload unconfirmed; no automatic replay')
            msg=reply.get('result') or {};route=d._recipient(msg,self.chat)
            mid=msg.get('message_id');doc=msg.get('document') or {};fid=doc.get('file_id')
            if type(mid) is not int or mid<=0 or not isinstance(fid,str) or not fid:raise d.DeliveryError('PNG receipt incomplete')
            pr.update(message_id=mid,recipient_verified=route,status='uploaded');self.save()
            if hashlib.sha256(self.download(fid)).hexdigest()!=x['sha256']:raise d.DeliveryError('Telegram document bytes mismatch')
            pr.update(status='verified',download_sha256=x['sha256']);self.save()
            print('ROBOTIS PNG verified '+p.name+' message_id='+str(mid)+' sha256='+x['sha256'],flush=True)
        result=self.api(method,payload)
        if result.get('ok') is not True:raise d.DeliveryError('Detailed text unconfirmed; no automatic replay')
        msg=result.get('result') or {};d._recipient(msg,self.chat)
        if type(msg.get('message_id')) is not int or msg['message_id']<=0:raise d.DeliveryError('Text receipt incomplete')
        if v.plain(payload['text']).strip()!=str(msg.get('text','')).strip():raise d.DeliveryError('Text response differs from final HTML content')
        row.update(status='verified',text_message_id=msg['message_id']);self.save();self.i+=1
        return result
def main():
    try:
        text=d.ALERT_PATH.read_text(encoding='utf-8') if d.ALERT_PATH.exists() else ''
        pending=read_json(d.PENDING_PATH)
        if sys.argv[1]=='prepare':
            prepare(text,pending);return 0
        if sys.argv[1]!='send':raise ValueError
        if not text.strip():d.build_chunks(text,pending);print('No meaningful change; Telegram silent.');return 0
        token=os.environ.get('TELEGRAM_BOT_TOKEN','').strip();chat=os.environ.get('TELEGRAM_CHAT_ID','').strip()
        t=Transport(text,pending,OUT,token,chat)
        keys=d.send_alert(text,pending,token,chat,run_id=int(os.environ['GITHUB_RUN_ID']),transport=t)
        if any(x['status']!='verified' for x in t.rows) or len(t.rows)!=len(t.chunks):raise d.DeliveryError('Incomplete PNG/text verification')
        print('ROBOTIS confirmed complete events: '+str(len(keys))+'; text-only events='+str(sum(len(x['text_only_event_keys']) for x in t.rows))+'; verified PNGs='+str(sum(len(x['pages']) for x in t.rows)))
        return 0
    except Exception as exc:
        print('ROBOTIS visual stopped: '+(str(exc) if isinstance(exc,d.DeliveryError) else type(exc).__name__),file=sys.stderr);return 1
if __name__=='__main__':raise SystemExit(main())
