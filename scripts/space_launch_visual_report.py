#!/usr/bin/env python3
"""Dedicated space-launch report renderer and fail-closed delivery. No common code edits."""
from __future__ import annotations
import hashlib, json, os, pathlib, re, subprocess, sys, urllib.request, uuid
from decimal import Decimal
from PIL import Image, ImageDraw, ImageFont

W=1080; M=58; MAX_H=2900
BG='#F2F5F8'; INK='#142B41'; MUTED='#455B6D'; BLUE='#3269A8'; TEAL='#007D79'; RED='#B6433C'; WHITE='#FFFFFF'
FONT='/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'
BOLD='/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'
ROOT=pathlib.Path(__file__).resolve().parents[1]
JOURNAL=ROOT/'data/space_launch_delivery_inflight.json'
DURABLE=ROOT/'data/space_launch_bottleneck_dedicated_state.json'
PENDING=ROOT/'out/space_launch_bottleneck_dedicated_pending_state.json'
RECEIPT=ROOT/'out/space_launch_delivery_receipt.json'
CHART=re.compile(r'^■ 차트\((추이|비교)\):\s*(.+?)\s*\|\s*([^|]+?)\s*\|\s*(.+)$')
NUMBER=r'[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
UNIT=r'조원|억원|만원|원|억달러|만달러|백만달러|million|billion|GW|MW|kW|kg|km|Mbps|%p|%|회|기|개|대|건|톤|일|개월|년'
ARROW=re.compile(rf'({NUMBER})\s*({UNIT})?\s*(?:→|->)\s*({NUMBER})\s*({UNIT})(?![A-Za-z가-힣])',re.I)
YEAR=re.compile(rf'(20\d{{2}})년\s*(?:예상|전망|실적|목표|약)?\s*({NUMBER})\s*({UNIT})(?![A-Za-z가-힣])',re.I)

def font(n,b=False): return ImageFont.truetype(BOLD if b else FONT,n,index=1)
def fmt(v): return f'{v:,.{max(0,-v.as_tuple().exponent)}f}'
def value(s):
    if not re.fullmatch(NUMBER,s.strip()): raise ValueError('invalid chart number')
    v=Decimal(s.replace(',',''))
    if not v.is_finite():raise ValueError('non-finite chart value')
    return v

def extract(block):
    charts=[]; details=[]
    for line in block.splitlines():
        line=line.strip()
        if not line or line.startswith('• 원문: '):continue
        m=CHART.fullmatch(line)
        if m:
            kind,title,unit,raw=m.groups(); rows=[]
            for pair in raw.split(';'):
                lab,sep,num=pair.strip().rpartition('=')
                if not sep or not lab.strip():raise ValueError('chart label absent')
                rows.append((lab.strip(),value(num)))
            if not 2<=len(rows)<=8 or len({x[0] for x in rows})!=len(rows):raise ValueError('chart series invalid')
            charts.append((kind,title,unit.strip(),rows));continue
        if line.startswith('■ 차트('):raise ValueError('malformed explicit chart')
        details.append(line)
        # A literal same-unit numeric transition, not a guessed trend.
        for m in ARROW.finditer(line):
            a,u,b,v=m.groups()
            if u and u.casefold()!=v.casefold():continue
            if v=='년' and (not u or (2000<=value(a)<=2100 and 2000<=value(b)<=2100)):continue
            if v in ('원','달러') and not u:continue
            title=line[:m.start()].strip('■• :|·') or '자료에 명시된 변화'
            charts.append(('추이',title[:90],v,[('기존',value(a)),('신규',value(b))]))
        ys=list(YEAR.finditer(line))
        if 2<=len(ys)<=8 and len({m[1] for m in ys})==len(ys) and len({m[3].lower() for m in ys})==1 and ys[0][3]!='년':
            # Only contiguous same-metric series with no intervening prose.
            if all(re.fullmatch(r'[\s,;·→~\-부터까지]*',line[a.end():b.start()]) for a,b in zip(ys,ys[1:])):
                charts.append(('추이',line[:ys[0].start()].strip('■• :')[:90] or '연도별 수치',ys[0][3],[(m[1]+'년',value(m[2])) for m in ys]))
    # Deduplicate exactly identical explicit and inferred series.
    seen=set(); unique=[]
    for c in charts:
        ident=(c[2],tuple(c[3]))
        if ident not in seen:seen.add(ident);unique.append(c)
    return unique,details

def wrapped(draw,text,f,width):
    out=[]; line=''
    for word in re.findall(r'\S+|\s+',text):
        candidate=line+word
        if line and draw.textlength(candidate,font=f)>width:
            out.append(line.rstrip());line=''
        if draw.textlength(word,font=f)>width:
            for ch in word:
                if line and draw.textlength(line+ch,font=f)>width:out.append(line);line=''
                line+=ch
        else:line+=word if line else word.lstrip()
    if line:out.append(line.rstrip())
    return out or ['']

def put(draw,x,y,text,size=32,color=INK,b=False,width=W-2*M):
    f=font(size,b)
    for line in wrapped(draw,text,f,width):
        box=draw.textbbox((x,y),line,font=f)
        if box[2]>x+width+2 or box[2]>W-M+3:raise ValueError('text exceeds canvas')
        draw.text((x,y),line,font=f,fill=color);y+=size+15
    return y

def panel(draw,y,chart):
    kind,title,unit,rows=chart
    y=put(draw,M,y,title,38,INK,True)+5
    if kind=='추이':
        a,b=rows[0][1],rows[-1][1];delta=b-a
        sign='+' if delta>0 else ''
        change=f'{fmt(a)} → {fmt(b)} {unit}   ({sign}{fmt(delta)} {"%p" if unit=="%" else unit})'
        if unit!='%' and a>0:change+=f'  {delta/a*100:+.1f}%'
        y=put(draw,M,y,change,39,TEAL if delta>=0 else RED,True)+7
    else:y=put(draw,M,y,'동일 단위 비교 · '+unit,30,MUTED)+5
    lo=min(Decimal(0),min(v for _,v in rows));hi=max(Decimal(0),max(v for _,v in rows))
    span=hi-lo or Decimal(1);left=M;right=W-M;bar_end=right-8
    for i,(lab,v) in enumerate(rows):
        y=put(draw,M,y,lab+'   '+fmt(v)+' '+unit,31,INK,True)+3
        draw.rounded_rectangle((left,y,bar_end,y+28),radius=9,fill='#DDE6ED')
        z=left+int((0-lo)/span*(bar_end-left));x=left+int((v-lo)/span*(bar_end-left))
        if x!=z:draw.rounded_rectangle((min(x,z),y,max(x,z),y+28),radius=8,fill=RED if v<0 else TEAL if i==len(rows)-1 else BLUE)
        draw.line((z,y-3,z,y+31),fill=MUTED,width=2);y+=48
    return y+14

def flow(draw,y,details):
    # No invented quantities: an actual statement and its explicitly reported next check.
    first=next((x for x in details if x.startswith(('■','•')) and not x.startswith('• 원문')),details[0] if details else '원문 확인 필요')
    nxt=next((x for x in details if '확인 지표' in x or '먼저 볼' in x),'후속 공식자료 및 실제 이행 확인')
    y=put(draw,M,y,'사업 단계와 확인 조건',38,INK,True)+8
    for i,t in enumerate((first,nxt)):
        y=put(draw,M,y,('현재 근거: ' if i==0 else '다음 조건: ')+t.lstrip('■• '),32,BLUE if i==0 else TEAL,True)+10
        if i==0:y=put(draw,M,y,'↓',44,TEAL,True)
    return y+8

def render(report,outdir):
    outdir=pathlib.Path(outdir);outdir.mkdir(parents=True,exist_ok=True)
    blocks=[b.strip() for b in report.strip().split('\n\n') if b.strip()]
    if len(blocks)<2:raise ValueError('no event block')
    pages=[]
    for index,block in enumerate(blocks[1:],1):
        charts,details=extract(block)
        title=details.pop(0) if details else '우주산업 신규 변화'
        # Each page carries an actual data chart or evidence-based stage diagram.
        groups=charts or [None]; remaining=details.copy(); ci=0
        while ci<len(groups) or remaining:
            chart=groups[min(ci,len(groups)-1)];ci+=1
            im=Image.new('RGB',(W,MAX_H),BG);d=ImageDraw.Draw(im)
            d.rectangle((0,0,W,105),fill=INK)
            put(d,M,22,'우주 발사 병목 | 데이터 보고',34,WHITE,True)
            basis=next((v for v in blocks[0].splitlines() if v.startswith('기준:')), '')
            y=put(d,M,121,basis,26,MUTED)+12 if basis else 135
            y=put(d,M,y,title,42,INK,True)+12
            if chart:y=panel(d,y,chart)
            else:y=flow(d,y,details)
            d.line((M,y,W-M,y),fill='#CED8E0',width=2);y+=20
            # If many charts, distribute detail across them; all text retained.
            n=0
            while remaining:
                line=remaining[0];f=font(31,line.startswith('['));need=len(wrapped(d,line,f,W-2*M))*46+8
                if y+need+92>MAX_H:break
                y=put(d,M,y,line,31,INK,line.startswith('['))+8;remaining.pop(0);n+=1
            if remaining and not n:raise ValueError('detail too long for mobile page')
            y=put(d,M,y+9,'원문·출처 링크는 동봉 텍스트 참조 | 검증된 값만 사용',25,MUTED)+12
            if y>MAX_H:raise ValueError('image overflow')
            im=im.crop((0,0,W,max(y+20,650)));name=f'event{index:02d}_page{ci:02d}.png';p=outdir/name;im.save(p,optimize=True)
            with Image.open(p) as test:
                test.load();assert test.format=='PNG' and test.width==W and test.height<=MAX_H
            pages.append({'file':name,'event':index,'chart':bool(chart),'series':None if not chart else [chart[0],chart[1],chart[2],[[k,str(v)] for k,v in chart[3]]],'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
        if charts and not all(p['chart'] for p in pages if p['event']==index):raise ValueError('comparison without chart')
    manifest={'report_sha256':hashlib.sha256(report.encode()).hexdigest(),'pages':pages}
    (outdir/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return manifest

def check_manifest(report,outdir):
    outdir=pathlib.Path(outdir);m=json.loads((outdir/'manifest.json').read_text())
    if m['report_sha256']!=hashlib.sha256(report.encode()).hexdigest() or not m['pages']:raise RuntimeError('image report mismatch')
    for p in m['pages']:
        path=outdir/p['file'];assert hashlib.sha256(path.read_bytes()).hexdigest()==p['sha256']
        with Image.open(path) as im:im.load();assert im.format=='PNG' and im.size[0]==W and im.height<=MAX_H
    return m

def git(*args):subprocess.run(['git',*args],cwd=ROOT,check=True,stdout=subprocess.DEVNULL)
def begin_journal(record):
    # Durable unresolved marker BEFORE the first outgoing request; not a sent key.
    git('config','user.name','space-launch-bottleneck-watch[bot]');git('config','user.email','space-launch-bottleneck-watch[bot]@users.noreply.github.com')
    for _ in range(4):
        git('fetch','origin','main');git('reset','--hard','origin/main')
        if JOURNAL.exists():raise RuntimeError('unresolved delivery exists; automatic retry blocked')
        if hashlib.sha256(DURABLE.read_bytes()).hexdigest()!=record['baseline_sha256']:raise RuntimeError('delivered state changed; rescan needed')
        JOURNAL.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');git('add',str(JOURNAL.relative_to(ROOT)));git('commit','-m','chore: reserve dedicated space launch delivery (unconfirmed)')
        try:git('push','origin','HEAD:main');return
        except subprocess.CalledProcessError:continue
    raise RuntimeError('could not persist unresolved delivery marker; no message sent')

def api(token,method,fields,document=None):
    if document is None:body=json.dumps(fields,ensure_ascii=False).encode();content_type='application/json'
    else:
        boundary=uuid.uuid4().hex;chunks=[]
        for k,v in fields.items():chunks.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n').encode())
        chunks.append((f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{document.name}"\r\nContent-Type: image/png\r\n\r\n').encode()+document.read_bytes()+b'\r\n')
        chunks.append(f'--{boundary}--\r\n'.encode());body=b''.join(chunks);content_type='multipart/form-data; boundary='+boundary
    try:
        req=urllib.request.Request('https://api.telegram.org/bot'+token+'/'+method,data=body,headers={'Content-Type':content_type})
        with urllib.request.urlopen(req,timeout=30) as res:r=json.loads(res.read())
    except Exception as exc:raise RuntimeError('Telegram request unconfirmed: '+type(exc).__name__) from None
    if r.get('ok') is not True:raise RuntimeError('Telegram request not confirmed')
    return r['result']

def send(report,outdir):
    from space_launch_telegram_send import readable_messages, receipt_matches_destination
    m=check_manifest(report,outdir);parts=readable_messages(report)
    token=os.environ['SPACE_LAUNCH_TELEGRAM_BOT_TOKEN'].strip();chat=os.environ['SPACE_LAUNCH_TELEGRAM_CHAT_ID'].strip();expected=os.environ['EXPECTED_TELEGRAM_BOT_USERNAME'].strip().lstrip('@')
    if not token or not chat or not expected or api(token,'getMe',{}).get('username','').casefold()!=expected.casefold():raise RuntimeError('dedicated bot identity mismatch')
    baseline=hashlib.sha256(DURABLE.read_bytes()).hexdigest();old=json.loads(DURABLE.read_text());pending=json.loads(PENDING.read_text())
    keys=sorted(set(pending['seen'])-set(old['seen']))
    record={'status':'unconfirmed','batch':m['report_sha256'],'baseline_sha256':baseline,'event_keys':keys,'png_count':len(m['pages']),'text_count':len(parts)}
    begin_journal(record)
    def receipt(r):
        if not receipt_matches_destination(r,chat) or not isinstance(r.get('message_id'),int) or r['message_id']<=0:raise RuntimeError('recipient/message receipt unconfirmed')
    for i,p in enumerate(m['pages'],1):
        path=pathlib.Path(outdir)/p['file'];r=api(token,'sendDocument',{'chat_id':chat,'caption':f'우주 발사 병목 데이터 보고 ({i}/{len(m["pages"])})'},path);receipt(r)
        doc=r.get('document') or {}
        if doc.get('file_name')!=path.name or doc.get('file_size')!=path.stat().st_size:raise RuntimeError('PNG receipt unconfirmed')
        print(f'space_launch_png_receipt={i}/{len(m["pages"])}',flush=True)
    for i,(txt,entities) in enumerate(parts,1):
        r=api(token,'sendMessage',{'chat_id':chat,'text':txt,'entities':entities,'disable_web_page_preview':True});receipt(r)
        if r.get('text')!=txt or [e.get('url') for e in r.get('entities',[]) if e.get('type')=='text_link']!=[e.get('url') for e in entities if e.get('type')=='text_link']:raise RuntimeError('text/link receipt mismatch')
        print(f'space_launch_text_receipt={i}/{len(parts)}',flush=True)
    RECEIPT.write_text(json.dumps(dict(record,status='confirmed'),ensure_ascii=False)+'\n',encoding='utf-8')
    print('space_launch_png_and_text_recipient_verified=true')

def verify_receipt():
    j=json.loads(JOURNAL.read_text());r=json.loads(RECEIPT.read_text())
    if j.get('status')!='unconfirmed' or r!=dict(j,status='confirmed'):raise RuntimeError('receipt journal mismatch')
    if hashlib.sha256(DURABLE.read_bytes()).hexdigest()!=j['baseline_sha256']:raise RuntimeError('baseline changed after send; reconciliation required')
    if sorted(set(json.loads(PENDING.read_text())['seen'])-set(json.loads(DURABLE.read_text())['seen']))!=j['event_keys']:raise RuntimeError('pending keys mismatch')
    print('space_launch_delivery_journal_verified=true')

def verify_filter(before,after):
    before=pathlib.Path(before);after=pathlib.Path(after)
    if not before.exists() or not after.exists():return
    def events(p):
        return {"\n".join(x for x in b.splitlines() if "제목·공개요약에서 핵심 수치 미추출" not in x).strip() for b in p.read_text().strip().split("\n\n")[1:] if b.strip()}
    if events(before)-events(after):raise RuntimeError('filter removed a block from a sendable batch; do not consume its pending key')

def self_test():
    import tempfile
    doc='우주 발사 병목 웹감시\n기준: 검사\n\n[전망] 시험 자료\n■ 차트(추이): 발사 횟수 | 회 | 2026년=134; 2027년=60; 2028년=38\n■ 기존 55백만달러 → 70백만달러\n■ 다음 확인 지표: 실제 발사\n• 원문: https://example.com/source\n\n[실제] 시험\n■ 실제 사업 진행\n■ 다음 확인 지표: 고객 검수\n'
    with tempfile.TemporaryDirectory() as d:
        m=render(doc,d);assert len(m['pages'])==3 and sum(p['chart'] for p in m['pages'])==2;check_manifest(doc,d)
        assert m['pages'][0]['series'][3]==[['2026년','134'],['2027년','60'],['2028년','38']]
    print('space_launch_visual_self_test=ok')

if __name__=='__main__':
    if sys.argv[1:] == ['--self-test']:self_test()
    elif sys.argv[1:] == ['--verify-receipt']:verify_receipt()
    elif len(sys.argv)==4 and sys.argv[1]=='--verify-filter':verify_filter(sys.argv[2],sys.argv[3])
    elif len(sys.argv)==4 and sys.argv[1] in ('render','send'):
        report=pathlib.Path(sys.argv[2]).read_text(encoding='utf-8');outdir=sys.argv[3]
        if sys.argv[1]=='render':render(report,outdir);print('space_launch_visual_quality=passed')
        else:send(report,outdir)
    else:raise SystemExit('invalid command')
