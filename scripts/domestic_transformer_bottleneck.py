"""Domestic transformer procurement indicator inside existing US AI Grid watch.
Source: public analyst compilation of KEPCO procurement, not original award registry.
Only new/changed factual aggregates alert; no change to other delivery routes.
"""
from __future__ import annotations
import base64, hashlib, hmac, io, json, math, os, pathlib, re, sys, urllib.error, urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

URLS = ('https://taehyoung0429.github.io/power/assets/kr_tr.json',
        'https://raw.githubusercontent.com/taehyoung0429/power/main/assets/kr_tr.json')
API_URL = 'https://api.github.com/repos/taehyoung0429/power/contents/assets/kr_tr.json?ref=main'
SOURCE = 'https://taehyoung0429.github.io/power/indicators.html'
ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT/'out'/'domestic_transformer_report.png'
KST=ZoneInfo('Asia/Seoul')
CODES=('154','345')
NAMES={'154':'154kV 일반 유입 60MVA급','345':'345kV 단상 166.7MVA급'}
UNITS={'154':'뱅크 상당','345':'단상 대'}
FONT='/usr/share/fonts/opentype/noto/NotoSansCJK-{}.ttc'

def canon(v): return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(v): return hashlib.sha256(canon(v)).hexdigest()
def number(v):
    if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v):raise ValueError('invalid numeric field')
    return float(v)
def r2(v):return round(v,2)
def day(v):
    if not isinstance(v,str):raise ValueError('invalid date')
    return date.fromisoformat(v)

def summarize(raw,today):
    cutoff=day(raw['asof'])
    if cutoff>today or (today-cutoff).days>14:raise ValueError('source stale/future')
    result={'asof':cutoff.isoformat(),'scopes':{}}
    for code in CODES:
        obj=raw['data']['tr.'+code];price=obj['price'][0];note=str(price['note'])
        if (code=='154' and not all(x in note for x in ('60MVA','일반 유입','가스절연'))) or (code=='345' and not all(x in note for x in ('166.7MVA','단상'))):raise ValueError('product scope changed')
        dates_available=[day(a["d"]) for a in price["points"] if a.get("v") not in ("유찰","진행 중 공고")]
        if not dates_available or max(dates_available)>cutoff:raise ValueError("no valid award date or future award")
        year=max(dates_available).year
        if year<cutoff.year-1:raise ValueError("award year stale")
        selected=[];failed=[];seen=set()
        for row in price['points']:
            d=day(row['d'])
            if d>cutoff:raise ValueError('future contract')
            if d.year!=year:continue
            if row['v']=='유찰':failed.append(row);continue
            if row['v']=='진행 중 공고':raise ValueError('notice in contracts')
            q=number(row['q']);amt=number(row['amt']);mva=number(row['mva']);p=number(row['p'])
            if not q.is_integer() or q<=0 or amt<=0 or p<=0 or abs(amt/q-p)>.03 or abs(mva/q-(60 if code=='154' else 166.7))>.2:raise ValueError('inconsistent quantity/price/spec')
            q=int(q);row={**row,'q':q}
            if not row.get('n') or not row.get('v'):raise ValueError('missing identity')
            ident=digest([row['d'],row['n'],row['v'],q,amt,row.get('due')])
            if ident in seen:raise ValueError('duplicate award row')
            seen.add(ident);selected.append(row)
        if not selected:raise ValueError('no current-year verified price rows')
        def aggregate(rows):
            vendors={}
            for a in rows:vendors[a['v']]=vendors.get(a['v'],0)+number(a['amt'])
            return {'n':len(rows),'q':sum(a['q'] for a in rows),'amt':r2(sum(a['amt'] for a in rows)), 'min':min(a['p'] for a in rows),'max':max(a['p'] for a in rows),'vendors':{k:r2(v) for k,v in sorted(vendors.items())}}
        dates=sorted({a['d'] for a in selected});days=[[d,aggregate([a for a in selected if a['d']==d])] for d in dates[-2:]]
        months=[]
        for m in sorted({a['d'][:7] for a in selected}):
            z=aggregate([a for a in selected if a['d'].startswith(m)]);months.append([m,z['q'],z['amt']])
        s=obj['share'];i=s['years'].index(str(year));n=s['companies'];tot=number(s['total'][i]);old=number(s['total'][i-1]) if i>0 and s['years'][i-1]==str(year-1) else None
        if len(set(n))!=len(n) or tot<=0 or old is None or old<=0:raise ValueError('share table invalid')
        vendors=[]
        for k,name in enumerate(n):
            a,b,c,e=(number(s['amt'][i-1][k]),number(s['amt'][i][k]),number(s['pct'][i-1][k]),number(s['pct'][i][k]))
            if min(a,b,c,e)<0 or abs(a/old*100-c)>.18 or abs(b/tot*100-e)>.18:raise ValueError('share/amount mismatch')
            vendors.append([name,a,b,c,e])
        if abs(sum(x[2] for x in vendors)-tot)>.5 or abs(sum(x[1] for x in vendors)-old)>.5:raise ValueError('share totals mismatch')
        notices=price['notice']
        if any(day(x['d'])>cutoff or x['v']!='진행 중 공고' for x in notices):raise ValueError('notice status invalid')
        allrow=aggregate(selected)
        result['scopes'][code]={'year':year,'days':days,'months':months,'qty':allrow['q'],'amount':allrow['amt'],'share':{'total':tot,'prev_total':old,'vendors':sorted(vendors,key=lambda a:a[0])},'failed_records':len(failed),'open_records':len(notices),'award_digest':digest(sorted(seen))}
    return result

SOURCE_VALIDATION_ERRORS = frozenset(["invalid numeric field","invalid date","source stale/future","product scope changed","no valid award date or future award","award year stale","inconsistent quantity/price/spec","duplicate award row","no current-year verified price rows","share table invalid","share/amount mismatch","share totals mismatch","source exceeds limit","no verified compiled source","older source snapshot","unexpected prior event record"])

def source_error(exc):
    if isinstance(exc, urllib.error.HTTPError): return 'http_'+str(exc.code)
    if isinstance(exc, json.JSONDecodeError): return 'invalid_json'
    if isinstance(exc, UnicodeError): return 'invalid_encoding'
    if isinstance(exc, (KeyError, IndexError, TypeError)): return 'schema_'+type(exc).__name__
    if isinstance(exc, ValueError):
        reason=str(exc)
        return reason if reason in SOURCE_VALIDATION_ERRORS else 'schema_or_response_value_error'
    return type(exc).__name__

def read_public_json(url, accept='application/json'):
    req=urllib.request.Request(url,headers={'User-Agent':'khs-watch domestic transformer data/1.1','Accept':accept})
    with urllib.request.urlopen(req,timeout=20) as response:
        data=response.read(20_000_001)
    if not data or len(data)>20_000_000: raise ValueError('source exceeds limit')
    return json.loads(data.decode('utf-8-sig'))

def unwrap_public_file(obj):
    if isinstance(obj,dict) and 'asof' in obj: return obj
    if not isinstance(obj,dict): raise ValueError('invalid GitHub response')
    if obj.get('encoding')!='base64' or not obj.get('content'):
        sha=obj.get('sha','')
        if not isinstance(sha,str) or not re.fullmatch(r'[0-9a-f]{40}',sha): raise ValueError('invalid GitHub blob reference')
        obj=read_public_json('https://api.github.com/repos/taehyoung0429/power/git/blobs/'+sha)
    if obj.get('encoding')!='base64' or not isinstance(obj.get('content'),str): raise ValueError('invalid GitHub encoding')
    raw=base64.b64decode(''.join(obj['content'].split()),validate=True)
    if not raw or len(raw)>20_000_000: raise ValueError('source exceeds limit')
    return json.loads(raw.decode('utf-8-sig'))

def fetch_snapshot(today):
    for index,url in enumerate(URLS+(API_URL,),1):
        try:
            data=read_public_json(url,'application/vnd.github.raw+json' if url==API_URL else 'application/json')
            if url==API_URL: data=unwrap_public_file(data)
            snapshot=summarize(data,today)
            print('domestic_transformer_source_verified='+str(index)+' asof='+snapshot['asof'])
            return snapshot
        except Exception as exc:
            print('domestic_transformer_source_failed='+str(index)+' category='+source_error(exc))
    raise ValueError('no verified compiled source')

def fact(s):return digest(s['scopes'])
def average(z):return z['amt']/z['q']

def render(snapshot,previous=None):
    from PIL import Image,ImageDraw,ImageFont
    im=Image.new('RGB',(1080,2790),'#edf2f7');d=ImageDraw.Draw(im);fonts={};boxes=[];charts=0
    INK='#163249';BLUE='#1767a5';RED='#b73a42';MUTED='#546b7d';GRAY='#a0b0bf'
    def tx(x,y,v,n=30,c=INK,b=False,anchor='lt'):
        v=str(v);k=(n,b)
        if k not in fonts:fonts[k]=ImageFont.truetype(FONT.format('Bold' if b else 'Regular'),n,index=1)
        f=fonts[k];bb=d.textbbox((x,y),v,font=f,anchor=anchor)
        if bb[0]<0 or bb[2]>1080 or bb[1]<0 or bb[3]>2790 or any(bb[0]<a[2] and bb[2]>a[0] and bb[1]<a[3] and bb[3]>a[1] for a in boxes):raise ValueError('clipped or overlapping chart text: '+v[:45])
        boxes.append(bb);d.text((x,y),v,font=f,fill=c,anchor=anchor)
    def panel(y,h):d.rounded_rectangle((28,y,1052,y+h),radius=18,fill='white',outline='#d4dfe8',width=2)
    def bar(x,y,v,maximum,w,col):
        d.rounded_rectangle((x,y,x+w,y+25),radius=7,fill='#e8edf2')
        if v>0:d.rounded_rectangle((x,y,x+w*v/maximum,y+25),radius=7,fill=col)
    def wrap(y,s,n=26):
        # Wrap on measured width, including long Korean words.
        key=(n,False)
        if key not in fonts:fonts[key]=ImageFont.truetype(FONT.format('Regular'),n,index=1)
        line=''
        for ch in s:
            if line and d.textlength(line+ch,font=fonts[key])>976:
                tx(52,y,line,n,MUTED);y+=n+12;line=''
            line+=ch
        if line:tx(52,y,line,n,MUTED);y+=n+12
        return y
    d.rectangle((0,0,1080,148),fill=INK);tx(44,24,'국내 변압기 조달 · 가격 추적',43,'white',True);tx(44,92,snapshot['asof']+' 집계 | 한전 조달 기반 2차 자료',29,'white')
    for y,code in ((168,'154'),(635,'345')):
        z=snapshot['scopes'][code];last_date,last=z['days'][-1];pday,prior=z['days'][-2] if len(z['days'])>1 else (None,None);cur=average(last);pre=average(prior) if prior else None
        panel(y,448);tx(52,y+20,NAMES[code],33,INK,True);tx(1025,y+25,last_date,26,MUTED,anchor='rt')
        tx(52,y+76,f'{cur:.2f}억원',47,INK,True)
        if pre is not None:
            change=(cur/pre-1)*100;tx(1024,y+85,f'{pre:.2f} → {cur:.2f} ({change:+.1f}%)',30,BLUE if change>=0 else RED,True,anchor='rt')
            tx(54,y+142,'직전 계약일 '+pday,25,MUTED)
        else:tx(54,y+142,'직전 비교 계약일 미확인',25,MUTED)
        tx(1025,y+142,f'최고 {last["max"]:.2f}억원',27,INK,True,anchor='rt')
        tx(54,y+188,f'최근 계약 {last["n"]}건 · {last["q"]:,}{UNITS[code]} · {last["amt"]:,.1f}억원',28,INK,True)
        tx(54,y+233,str(z['year'])+'년 월별 계약금액÷수량 (억원/단위)',26,MUTED)
        months=z['months'][-5:];mx=max(v/q for m,q,v in months)*1.18;step=940/len(months);base=y+388
        for i,(m,q,v) in enumerate(months):
            x=70+i*step;h=101*(v/q)/mx;bw=min(105,step*.65)
            d.rounded_rectangle((x+(step-bw)/2,base-h,x+(step+bw)/2,base),radius=5,fill=BLUE)
            tx(x+step/2,base-h-9,f'{v/q:.2f}',24,BLUE,True,anchor='mb');tx(x+step/2,base+9,m[5:]+'월',25,MUTED,anchor='mt')
        tx(54,y+425,'계약 기록 있는 달만 표시 · 누락 달 0으로 보간하지 않음',23,MUTED);charts+=1
    y=1103;z=snapshot['scopes']['154'];s=z['share'];panel(y,515);tx(52,y+20,'154kV 계약금액 점유율',34,INK,True);tx(52,y+65,f'{z["year"]-1}년 전체(회색) → {z["year"]}년(파랑) · 대시보드 집계',25,MUTED)
    ranked=[v for v in sorted(s['vendors'],key=lambda a:a[2],reverse=True) if v[1] or v[2]]
    if len(ranked)>5:ranked=ranked[:4]+[['기타 합산']+[sum(v[k] for v in ranked[4:]) for k in range(1,5)]]
    for i,(name,old,new,oldp,newp) in enumerate(ranked):
        yy=y+112+i*73;tx(52,yy,name,28,INK,True);bar(300,yy+2,oldp,100,475,GRAY);bar(300,yy+30,newp,100,475,BLUE);tx(1025,yy,f'{oldp:.1f}% → {newp:.1f}%',29,INK,True,anchor='rt');tx(1025,yy+36,f'{newp-oldp:+.1f}%p',25,BLUE if newp>=oldp else RED,anchor='rt');charts+=2
    tx(52,y+489,f'점유율 표 전체 {s["total"]:,.1f}억원 · 가격 표본 {z["amount"]:,.1f}억원',25,MUTED)
    y=1637;panel(y,433);tx(52,y+18,'공급 병목 · 수주 단계 분리',32,INK,True)
    for i,code in enumerate(CODES):
        a=snapshot['scopes'][code];yy=y+80+i*72;tx(52,yy,code+'kV',29,INK,True);tx(1025,yy,f'{a["year"]}년 유찰 기록 {a["failed_records"]}건 / 진행 공고 {a["open_records"]}건',28,MUTED,anchor='rt')
    tx(52,y+220,'유찰은 재공고 포함 기록 수, 고유 사업 수/낙찰률 아님.',26,MUTED)
    s345=snapshot['scopes']['345']['share'];top345=max(s345['vendors'],key=lambda a:a[2]);tx(52,y+265,f'345kV {top345[0]} 계약금액 비중 {top345[4]:.1f}% · {top345[2]:,.1f}억원',28,INK,True)
    zday=z['days'][-1][1];tx(52,y+310,'154kV 최근 계약일 공급사별 금액 (억원)',28,INK,True)
    for i,(name,v) in enumerate(sorted(zday['vendors'].items(),key=lambda a:-a[1])[:4]):
        xx=52+(i%2)*490;yy=y+355+(i//2)*34;tx(xx,yy,f'{name} {v:,.1f}',26,BLUE)
    y=2085
    if previous:
        a=previous['scopes']['154'];b=z;delta=b['amount']-a['amount'];y=wrap(y,f'직전 저장 대비 154kV 가격 표본 금액 {a["amount"]:,.1f} → {b["amount"]:,.1f}억원 ({delta:+,.1f}). 신규 계약/정정은 원표 재확인 필요.',25)
        if a['year']==b['year']:
            oldshare={v[0]:v[4] for v in a['share']['vendors']};diffs=[(v[0],oldshare[v[0]],v[4]) for v in b['share']['vendors'] if v[0] in oldshare]
            if diffs:
                name,p0,p1=max(diffs,key=lambda t:abs(t[2]-t[1]));y=wrap(y,f'직전 집계 대비 최대 점유율 변화: {name} {p0:.1f}% → {p1:.1f}% ({p1-p0:+.1f}%p).',25)
    else:y=wrap(y,'최초 집계: 계약일 기준이며 최근 계약을 오늘의 신규 체결로 표시하지 않음.',25)
    y=wrap(y,'해석: 수출 우선 배정과 긴 납기가 내수 판가를 밀어올릴 수 있음. 가격 상승만으로 특정 기업 수주·이익 증가를 단정하지 않음.',25)
    y=wrap(y,'다음 확인: 한전 낙찰 원표·재입찰·기업별 납기/검수. 미국 생산자물가지수와 국내 개별 낙찰가는 직접 비교 금지.',25)
    y=wrap(y,'출처: 미래에셋 Power 공개 조달 집계(한전 개별 원표 미대조). 점유율 표와 가격 표본 분모 차이 유지. VAT 제외.',24)
    if charts<4 or y>2778:raise ValueError('chart quality/overflow')
    im=im.crop((0,0,1080,max(y+12,2420)));buf=io.BytesIO();im.save(buf,'PNG',optimize=True);raw=buf.getvalue()
    if len(raw)>9_500_000:raise ValueError('Telegram photo limit')
    with Image.open(io.BytesIO(raw)) as check:check.verify()
    return raw

def deliver(snapshot,journal,token,destination,resolve,send,rejected):
    data,_=journal.read();records=data['months'];h=fact(snapshot)
    history=sorted([(k,v) for k,v in records.items() if k.startswith('domestic:')],key=lambda x:x[1]['created'])
    last=history[-1] if history else (None,None)
    oldkey,old=last
    if old and old['status'] in ('attempting','unconfirmed'):raise ValueError('prior delivery unconfirmed; no resend')
    if old and day(snapshot['asof'])<day(old['snapshot']['asof']):raise ValueError('older source snapshot')
    if old and old['status']=='confirmed' and old['facts']==h:return 'no_material_change',None
    # No automatic replay of earlier source observations on rollout.
    if not old and max(snapshot['scopes']['154']['days'][-1][0],snapshot['scopes']['345']['days'][-1][0])<='2026-12-11':return 'historical_baseline_only',None
    key='domestic:'+digest([oldkey if not old or old['status']=='confirmed' else old.get('previous_key'),h])
    if old and old['status']=='rejected' and old['facts']==h:key=oldkey
    existing=records.get(key)
    if existing and existing['status']!='rejected':raise ValueError('unexpected prior event record')
    prev=next((v['snapshot'] for _,v in reversed(history) if v['status']=='confirmed'),None)
    cid=resolve(token,destination);route=hmac.new(token.encode(),str(cid).encode(),hashlib.sha256).hexdigest()
    if type(cid) is not int or (existing and existing.get('route')!=route):raise ValueError('route mismatch')
    blob=render(snapshot,prev);OUT.parent.mkdir(parents=True,exist_ok=True);OUT.write_bytes(blob)
    now=datetime.now(KST).isoformat(timespec='microseconds')
    rec={'status':'attempting','snapshot':snapshot,'facts':h,'route':route,'created':existing['created'] if existing else now,'previous_key':oldkey,'at_kst':now}
    journal.put(key,rec,existing)
    try:
        mid=send(token,cid,blob,f'<b>국내 변압기 조달·가격 추적 | {snapshot["asof"]}</b>\n<a href="{SOURCE}">조달 집계 원자료</a> · 한전 원표 미대조 · 계약/유찰/공고 분리')
        if type(mid) is not int or mid<=0:raise ValueError('invalid photo acknowledgement')
    except rejected:
        journal.put(key,{**rec,'status':'rejected'},rec);raise
    except Exception:
        try:journal.put(key,{**rec,'status':'unconfirmed'},rec)
        except Exception:pass
        raise
    journal.put(key,{**rec,'status':'confirmed','recipient_verified':True,'message_id':mid,'confirmed_at_kst':datetime.now(KST).isoformat(timespec='seconds')},rec)
    return 'confirmed',mid

def main():
    from us_transformer_import_photo import Journal,resolve_chat,send_photo,ExplicitRejection
    class DomesticJournal(Journal):
        def __init__(self):
            super().__init__();self.url=self.url.rsplit('/',1)[0]+'/domestic_transformer_bottleneck_delivery.json'
        def put(self,key,record,prior):
            from us_transformer_import_photo import request_json
            data,sha=self.read()
            if data['months'].get(key)!=prior:raise ValueError('domestic journal changed')
            data['months'][key]=record
            payload={'message':'chore: checkpoint domestic transformer photo delivery','branch':'main','content':base64.b64encode(canon(data)+b'\n').decode()}
            if sha:payload['sha']=sha
            try:request_json(self.url,canon(payload),self.headers,'PUT')
            except Exception:pass
            actual,_=self.read()
            if actual['months'].get(key)!=record:raise ValueError('domestic journal checkpoint not confirmed')
    try:
        snapshot=fetch_snapshot(datetime.now(KST).date())
        if '--preview' in sys.argv:
            OUT.parent.mkdir(parents=True,exist_ok=True);OUT.write_bytes(render(snapshot));print('domestic_transformer_status=preview_only');return
        status,_=deliver(snapshot,DomesticJournal(),os.environ['DATA_CENTER_TELEGRAM_BOT_TOKEN'].strip(),os.environ['DATA_CENTER_TELEGRAM_CHAT_ID'].strip(),resolve_chat,send_photo,ExplicitRejection)
        print('domestic_transformer_status='+status+' asof='+snapshot['asof'])
    except Exception as exc:
        print('domestic_transformer_status=unconfirmed category='+type(exc).__name__);raise SystemExit(1) from None

if __name__=='__main__':main()
