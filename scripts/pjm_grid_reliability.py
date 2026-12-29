"""PJM official reliability alerts on the existing grid workflow only.
No new schedule, no raw chat IDs, no replay of ambiguous photo requests.
"""
from __future__ import annotations
import base64, hashlib, hmac, html, io, json, math, os, pathlib, re, urllib.request, uuid
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
import pjm_auction_detail as auction_detail

KST=ZoneInfo('Asia/Seoul'); ETZ=ZoneInfo('America/New_York')
ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/'out'; HEALTH=OUT/'pjm_reliability_health.json'
HOST='insidelines.pjm.com'; FEED='https://'+HOST+'/feed/'
RISK='https://'+HOST+'/we-are-at-a-reliability-crossroads/'
FORECAST='https://'+HOST+'/pjms-updated-20-year-forecast-continues-to-see-significant-long-term-load-growth/'
AUCTION='https://'+HOST+'/pjm-capacity-auction-procures-138318-mw-of-generation-resources-as-work-continues-to-address-growing-electricity-demand/'
KNOWN={RISK:('2026-12-16','reliability crossroads'),FORECAST:('2026-01-14','updated 20-year forecast'),AUCTION:('2026-07-14','capacity auction procures'),auction_detail.CURRENT:('2026-12-22','capacity auction underscores')}
FLOOR=date(2026,12,12)
KEYWORDS=re.compile(r'reliability|load forecast|load shed|controlled outage|capacity auction|resource adequacy|power shortage',re.I)
NUM=r'([0-9][0-9,]*(?:\.[0-9]+)?)'


def canon(x): return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def sha(x): return hashlib.sha256(canon(x)).hexdigest()
def stamp(): return datetime.now(KST).isoformat(timespec='seconds')
def official(url):
    p=urlparse(url)
    return p.scheme=='https' and p.netloc==HOST and not p.username and not p.password

def get(url):
    if not official(url): raise ValueError('not official PJM source')
    req=urllib.request.Request(url,headers={'User-Agent':'khs-watch PJM reliability/1.0','Accept':'text/html,application/rss+xml,application/xml;q=0.9'})
    with urllib.request.urlopen(req,timeout=16) as r:
        if not official(r.geturl()): raise ValueError('unexpected source redirect')
        b=r.read(4_000_001)
    if not b or len(b)>4_000_000: raise ValueError('source length invalid')
    return b

class Article(HTMLParser):
    def __init__(self): super().__init__(convert_charrefs=True);self.parts=[];self.meta={};self.hidden=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in ('script','style','noscript'):self.hidden.append(tag)
        if tag=='meta':self.meta[str(a.get('property') or a.get('name') or '')]=str(a.get('content') or '')
    def handle_endtag(self,tag):
        if self.hidden and tag==self.hidden[-1]:self.hidden.pop()
    def handle_data(self,s):
        if not self.hidden:self.parts.append(s)

def plain(raw):
    p=Article();p.feed(raw);return ' '.join(' '.join(p.parts).split())

def iso_day(value):
    if not value:return None
    try:
        d=datetime.fromisoformat(value.replace('Z','+00:00'))
        return (d.astimezone(ETZ).date() if d.tzinfo else d.date()).isoformat()
    except (TypeError,ValueError):return None

def parse_article(url,raw,hint=None):
    if not official(url):raise ValueError('unofficial article')
    raw=raw.decode('utf-8',errors='strict') if isinstance(raw,bytes) else raw
    p=Article();p.feed(raw)
    h=re.search(r'<h1\b[^>]*>(.*?)</h1>',raw,re.I|re.S)
    title=plain(h.group(1)) if h else p.meta.get('og:title','')
    body_match=re.search(r'<article\b[^>]*>(.*?)</article>',raw,re.I|re.S)
    body=plain(body_match.group(1)) if body_match else ' '.join(' '.join(p.parts).split())
    if len(body)<200 or not title:raise ValueError('article body/title missing')
    published=iso_day(p.meta.get('article:published_time'))
    if not published:
        q=re.search(r'"datePublished"\s*:\s*"([^"]+)"',raw)
        published=iso_day(q.group(1)) if q else None
    if url in KNOWN:
        expected,term=KNOWN[url]
        d=date.fromisoformat(expected);long_date=d.strftime('%B ') + str(d.day) + ', '+str(d.year)
        if term not in title.lower() or (published!=expected and long_date not in body):raise ValueError('known publication not verified')
        published=expected
    elif not published:
        published=hint
    if not published:raise ValueError('publication date missing')
    date.fromisoformat(published)
    return {'url':url,'date':published,'title':title,'text':body}

def number(m):return float(m.group(1).replace(',','')) if m else None

def parse_fact(a):
    t=a['title'].lower();s=a['text'];low=s.lower();f={}
    if 'forecast' in t and 'load' in (t+' '+low[:500]):
        m=re.search(r'annualized growth rate for the summer peak.{0,110}?average\s+'+NUM+r'%\s+per year over the next 10 years',s,re.I)
        if not m:m=re.search(r'summer peak.{0,90}?'+NUM+r'%\s+(?:per year|annually).{0,35}?next 10 years',s,re.I)
        v=number(m)
        if v is not None and 0<=v<=30:
            f={'topic':'forecast','period':a['date'][:4]+'년 전망','stage':'10년 여름철 최대수요 성장률 전망','cagr':v}
            old=number(re.search(r'2021 Long-Term Load Forecast was\s+'+NUM+r'%\s+per year',s,re.I))
            if old is not None and 0<=old<=30:f['prior_2021_cagr']=old
            q=re.search(r'summer peak is forecasted to be approximately\s+'+NUM+r'\s*MW in (20\d{2})',s,re.I)
            if q and 0<number(q)<2_000_000:f.update(peak_gw=number(q)/1000,peak_year=int(q.group(2)))
    if not f and 'capacity auction' in t:
        f=auction_detail.parse(a) or {}
    if not f and re.search(r'reliability|outage|load shed',t):
        m=re.search(r'(?:risk could emerge as early as|possible controlled load shed is anticipated beginning in|risk of controlled (?:manual )?load shed.{0,100}?)(?:\s+the)?\s*(summer|winter)(?:\s+of)?\s+(20\d{2})',s,re.I)
        if m and re.search(r'controlled (?:customer )?outages|controlled (?:manual )?load shed',s,re.I):
            season='여름' if m.group(1).lower()=='summer' else '겨울'
            f={'topic':'risk','period':m.group(2)+'년 '+season,'stage':'조건부 통제 정전 위험'}
            areas=[k for k,v in [('메릴랜드','maryland'),('워싱턴 D.C.','washington, d.c.'),('버지니아 북부','northern virginia')] if v in low]
            if areas:f['areas']=areas
            q=re.search(r'around\s+'+NUM+r'\s+generation projects, representing nearly\s+'+NUM+r'\s+gigawatts.{0,220}?yet to come online',s,re.I)
            if q:
                projects=number(q);gw=float(q.group(2).replace(',',''))
                if 0<projects<=100000 and 0<gw<2000:f.update(pending_projects=projects,pending_gw=gw)
            if re.search(r'three or more years later than needed',s,re.I):f['delay_years_min']=3
    return {**f,'date':a['date'],'url':a['url']} if f else None

def feed_urls(raw,today):
    root=ET.fromstring(raw);items=root.findall('./channel/item')
    if not items:raise ValueError('PJM RSS entries missing')
    out=[]
    for i in items:
        title=i.findtext('title') or '';u=(i.findtext('link') or '').strip()
        if not KEYWORDS.search(title) or not official(u):continue
        try:pub=parsedate_to_datetime(i.findtext('pubDate')).astimezone(ETZ).date()
        except Exception:continue
        if today-timedelta(days=14)<=pub<=today:out.append((u,pub.isoformat()))
    return out

def collect(today,fetch=get,fallback=None):
    hints={u:d for u,(d,_) in KNOWN.items()};errors=[];found=[];ok=[];unparsed=[];discovery=False
    try:
        links=feed_urls(fetch(FEED),today);discovery=True
        if len(links)>10:errors.append('feed_candidate_limit')
        hints.update(links[:10])
    except Exception:errors.append('official_feed_failed')
    if not discovery and fallback is not None:
        try:
            links=fallback();discovery=True
            for u,d in links[:8]:
                if official(u) and u not in hints:hints[u]=d
        except Exception:errors.append('official_link_discovery_failed')
    for u,hint in hints.items():
        try:
            a=parse_article(u,fetch(u),hint);pub=date.fromisoformat(a['date'])
            if pub>today:raise ValueError('future publication')
            ok.append(u);f=parse_fact(a)
            if f:
                if f['topic']=='auction' and max(FLOOR,today-timedelta(days=14))<=pub<=today:
                    f,pdf_status=auction_detail.refine(f)
                    if pdf_status not in ('verified_dated_report','pdf_verified'):errors.append(pdf_status+':'+u)
                found.append(f)
            elif KEYWORDS.search(a['title']) and not ('capacity auction' in a['title'].lower() and re.search(r'\bopens?\b|bidding window',a['title'],re.I) and not re.search(r'announced the results|results of its',a['text'],re.I)):
                unparsed.append(u)
        except Exception:errors.append('article_unverified:'+u)
    context={}
    for topic in ('forecast','auction'):
        rows=[f for f in found if f['topic']==topic]
        if rows:context[topic]=max(rows,key=lambda f:f['date'])
    events=[f for f in found if max(FLOOR,today-timedelta(days=14))<=date.fromisoformat(f['date'])<=today]
    # Preserve distinct recent observations in chronological order; older context is not new news.
    latest={}
    for f in sorted(events,key=lambda f:f['date']):latest[(f['topic'],sha(semantic(f)))]=f
    status='checked' if discovery and not errors and not unparsed else 'partial' if ok else 'lookup_failed'
    return sorted(latest.values(),key=lambda f:f['date']),context,{'status':status,'sources_ok':ok,'errors':errors,'unparsed':unparsed,'checked_at_kst':stamp()}

def semantic(f):return {k:v for k,v in f.items() if k not in ('date','url')}
def material_change(new,old):
    if not old:return True
    if new['date']<old['date']:return False
    if any(new.get(k)!=old.get(k) for k in ('topic','period','stage')):return True
    # A repeat using a rounded release must not overwrite a previously confirmed
    # higher-precision result. New policy facts still qualify for a supplement.
    if new.get('topic')=='auction' and str(old.get('precision','')).startswith('official_report') and new.get('precision')=='official_release':
        keys=('gap_mw','cleared_mw','frr_mw','total_mw','offered_mw','peak_mw','new_mw')
        if all(k not in new or (k in old and abs(new[k]-old[k])<=1) for k in keys):
            other=('target_irm','rpm_irm','rto_irm','price','nonfirm_proposal','backstop_march_proposal')
            if all(k not in new or new[k]==old.get(k) for k in other):return False
    return any(old.get(k)!=v for k,v in semantic(new).items() if k not in ('topic','period','stage'))

def render(f,context,old=None):
    if f['topic']=='auction':return auction_detail.render(f,old)
    from PIL import Image,ImageDraw,ImageFont
    W,H=1080,2700;ink='#183147';muted='#546b7d';red='#bc3b45';blue='#1e65a5';gray='#a1b1c0';line='#d8e2eb'
    im=Image.new('RGB',(W,H),'#edf2f7');d=ImageDraw.Draw(im);fonts={};boxes=[];charts=0
    def font(n,b):
        key=n,b
        if key not in fonts:fonts[key]=ImageFont.truetype('/usr/share/fonts/opentype/noto/NotoSansCJK-'+('Bold' if b else 'Regular')+'.ttc',n,index=1)
        return fonts[key]
    def text(x,y,s,n=29,c=ink,b=False,a='lt'):
        s=str(s);ft=font(n,b);bb=d.textbbox((x,y),s,font=ft,anchor=a)
        if bb[0]<0 or bb[2]>W or bb[1]<0 or bb[3]>H or any(bb[0]<z[2] and bb[2]>z[0] and bb[1]<z[3] and bb[3]>z[1] for z in boxes):raise ValueError('chart text bounds')
        boxes.append(bb);d.text((x,y),s,font=ft,fill=c,anchor=a)
    def wrap(y,s,n=30,c=ink,b=False):
        for para in s.splitlines():
            row=''
            for word in para.split():
                trial=(row+' '+word).strip()
                if row and d.textlength(trial,font=font(n,b))>974:
                    text(52,y,row,n,c,b);y+=n+14;row=word
                else:row=trial
                while d.textlength(row,font=font(n,b))>974:
                    k=1
                    while k<len(row) and d.textlength(row[:k+1],font=font(n,b))<=974:k+=1
                    text(52,y,row[:k],n,c,b);y+=n+14;row=row[k:]
            if row:text(52,y,row,n,c,b);y+=n+14
        return y
    def panel(y,h):d.rounded_rectangle((28,y,1052,y+h),radius=18,fill='white',outline=line,width=2)
    def bars(y,title,rows,unit,precision):
        nonlocal charts
        h=100+len(rows)*84;panel(y,h);text(52,y+17,title,32,ink,True)
        mx=max([v for _,v in rows]+[0.001]);
        for i,(lab,v) in enumerate(rows):
            yy=y+72+i*84;text(54,yy,lab,28,muted,True);text(1025,yy,f'{v:,.{precision}f}{unit}',32,red if i==len(rows)-1 else ink,True,'rt')
            d.rounded_rectangle((54,yy+42,1025,yy+64),radius=6,fill='#e7edf2')
            if v>0:d.rounded_rectangle((54,yy+42,54+971*v/mx,yy+64),radius=6,fill=red if i==len(rows)-1 else gray)
        charts+=1;return y+h+15
    d.rectangle((0,0,W,150),fill=ink);text(44,20,'PJM 전력망 공급 부족',47,'white',True);text(44,91,f['date']+' 공식 발표 | '+('최초·보강' if not old else '후속 변화'),29,'white')
    y=174;y=wrap(y,f['period']+' · '+f['stage'],39,red,True)+8
    if f['topic']=='risk':
        y=wrap(y,'실제 정전 발생이나 확정 일정 아님. '+('위험 지역: '+', '.join(f['areas']) if f.get('areas') else '세부 위험 지역 미확인'),30)+8
        if 'pending_gw' in f:y=wrap(y,f'약 {f["pending_projects"]:,.0f}개 발전사업 · 약 {f["pending_gw"]:g}GW 계통 연결 합의 후 미가동. 실제 전력 공급량 아님.',30,ink,True)+5
        if f.get('delay_years_min'):y=wrap(y,f'일부 중요 송전사업 필요 시점 대비 {f["delay_years_min"]}년 이상 지연.',29,muted)+5
        if old and old.get('period')!=f['period']:y=wrap(y,'기존 위험 시점 '+old['period']+' → '+f['period'],29,red,True)+6
        if old and 'pending_gw' in old and 'pending_gw' in f and old['pending_gw']!=f['pending_gw']:
            y=bars(y,'미가동 연결 합의 용량 비교',[(old['date'],old['pending_gw']),(f['date'],f['pending_gw'])],'GW',1)
    fc=f if f['topic']=='forecast' else context.get('forecast')
    if fc:
        vals=[]
        if f['topic']=='forecast' and old and 'cagr' in old:vals.append((old['date'],old['cagr']))
        elif 'prior_2021_cagr' in fc:vals.append(('2021년 전망',fc['prior_2021_cagr']))
        vals.append((fc['date']+' 전망',fc['cagr']))
        y=bars(y,'여름 최대전력 10년 연평균 증가율',vals,'%',1)
        if len(vals)>1:y=wrap(y,f'기존 → 신규 {vals[0][1]:.1f}% → {vals[-1][1]:.1f}% ({vals[-1][1]-vals[0][1]:+.1f}%p). 전망 발표시점 기준.',26,muted)+5
        if 'peak_gw' in fc:y=wrap(y,f'{fc["peak_year"]}년 여름 최대수요 전망 약 {fc["peak_gw"]:g}GW. 실제 수요 아님.',27,muted)+5
    au=f if f['topic']=='auction' else context.get('auction')
    if au:
        rows=[]
        if f['topic']=='auction' and old and 'gap_mw' in old:rows.append((old['period'],old['gap_mw']/1000))
        elif 'prior_gap_mw' in au:rows.append((au['prior_period']+' (약)',au['prior_gap_mw']/1000))
        rows.append((au['period'],au['gap_mw']/1000))
        y=bars(y,'용량시장 신뢰도 기준 대비 확보 부족',rows,'GW',3)
        y=wrap(y,'용량 경매 인도연도 기준. 실제 순환정전량이나 즉시 공급 부족량과 다름.',27,muted)+5
    y=wrap(y,'변화 원인과 영향',34,ink,True)+5
    for label in ('데이터센터 등 대형 수요 증가','발전·송전 건설 지연 / 예비력 압박','수요감축·비상발전 → 필요시 통제 정전'):
        panel(y,72);text(52,y+17,label,29,ink,True);y+=83
    charts+=1
    y=wrap(y,'산업·증시: 변압기·송배전·발전·저장장치 발주 필요성 확대 가능. 반대로 전원 인가 지연은 데이터센터 가동·매출을 늦출 수 있음. 기업 수주로 확정하지 않음.',29)+8
    y=wrap(y,'다음 확인: 용량 경매 결과, DOE 비상전원 승인, 대형부하 수요감축 조건, 송전·발전 준공 및 실제 전원 인가.',29,muted)+8
    y=wrap(y,'출처: PJM 공식 Inside Lines. 전망·경매·연결합의·실제 가동을 분리. 확인되지 않은 수치는 표시하지 않음.',25,muted)
    if charts<1 or y+20>H:raise ValueError('image quality gate')
    im=im.crop((0,0,W,y+18));b=io.BytesIO();im.save(b,'PNG',optimize=True);raw=b.getvalue()
    if len(raw)>9_500_000 or W+im.height>10000:raise ValueError('Telegram photo limit')
    with Image.open(io.BytesIO(raw)) as check:check.verify()
    return raw

def deliver(f,context,journal,token,destination,resolve,send,rejected,output=OUT):
    records=journal.read()[0]['months'];topic=f['topic'];prior=[(k,v) for k,v in records.items() if v.get('fact',{}).get('topic')==topic]
    if any(v.get('status') in ('attempting','unconfirmed') for _,v in prior):return 'unconfirmed'
    confirmed=sorted([(k,v) for k,v in prior if v.get('status')=='confirmed'],key=lambda x:(x[1]['confirmed_at_kst'],x[1]['at_kst']))
    oldkey,oldrec=confirmed[-1] if confirmed else (None,None)
    old=oldrec['fact'] if oldrec else None
    if any(v['fact']['date']>=f['date'] and semantic(v['fact'])==semantic(f) for _,v in confirmed):return 'no_material_change'
    if not material_change(f,old):return 'no_material_change'
    key=topic+':'+sha([oldkey,semantic(f)])
    existing=records.get(key)
    if existing and existing.get('status')!='rejected':return 'unconfirmed'
    cid=resolve(token,destination)
    if type(cid) is not int:raise ValueError('unverified destination')
    route=hmac.new(token.encode(),str(cid).encode(),hashlib.sha256).hexdigest()
    if existing and existing.get('route')!=route:raise ValueError('recipient changed')
    if existing:context=existing['context'];f=existing['fact']
    blob=render(f,context,old);output.mkdir(parents=True,exist_ok=True);(output/f'pjm_reliability_{topic}_{f["date"]}.png').write_bytes(blob)
    rec={'status':'attempting','fact':f,'context':context,'route':route,'at_kst':stamp(),'attempt':uuid.uuid4().hex}
    journal.put(key,rec,existing)
    links=[f['url']]+[r['url'] for r in context.values() if r.get('url')!=f['url']]
    links=list(dict.fromkeys(u for u in links if official(u)))
    if f['topic']=='auction':
        for report_key,period in (('detail_report',f['period']),('prior_report',f.get('prior_period'))):
            if period and f.get(report_key)==auction_detail.report_url(period):links.append(f[report_key])
    label=' | 정정·보충' if old and old.get('period')==f.get('period') and f['topic']=='auction' else ''
    caption=f'<b>PJM 전력망 | {f["date"]} | {f["stage"]}{label}</b>\n'+' · '.join(f'<a href="{html.escape(u,quote=True)}">공식자료 {i+1}</a>' for i,u in enumerate(links))+'\n조건부 전망·공급기준·실제 가동 구분'
    try:
        mid=send(token,cid,blob,caption)
        if type(mid) is not int or mid<=0:raise ValueError('invalid acknowledgement')
    except rejected:journal.put(key,{**rec,'status':'rejected'},rec);raise
    except Exception:
        try:journal.put(key,{**rec,'status':'unconfirmed'},rec)
        except Exception:pass
        raise
    journal.put(key,{**rec,'status':'confirmed','recipient_verified':True,'message_id':mid,'confirmed_at_kst':stamp()},rec)
    return 'confirmed'

def main():
    from us_transformer_import_photo import Journal,resolve_chat,send_photo,ExplicitRejection,request_json
    import us_ai_grid_bottleneck_watch as w
    class PJMJournal(Journal):
        def __init__(self):super().__init__();self.url=self.url.rsplit('/',1)[0]+'/pjm_grid_reliability_delivery.json'
        def put(self,key,record,prior):
            data,blob=self.read()
            if data['months'].get(key)!=prior:raise ValueError('PJM journal conflict')
            data['months'][key]=record
            payload={'message':'chore: checkpoint grid reliability photo','branch':'main','content':base64.b64encode(canon(data)+b'\n').decode()}
            if blob:payload['sha']=blob
            try:request_json(self.url,canon(payload),self.headers,'PUT')
            except Exception:pass
            if self.read()[0]['months'].get(key)!=record:raise ValueError('PJM journal not verified')
    def fallback():
        links=[];ok=False
        for query in ('site:insidelines.pjm.com controlled load shed OR controlled outages','site:insidelines.pjm.com capacity auction results OR load forecast'):
            for reader in (w.read_bing_rss,w.read_rss):
                try:
                    items=reader('google',query);ok=True
                    for item in items[:6]:
                        u=w.direct_url(item)
                        if official(u or ''):links.append((u,iso_day(item.get('published_at_kst'))))
                    break
                except Exception:continue
        if not ok:raise ValueError('fallback unavailable')
        return links
    events,context,health=collect(datetime.now(ETZ).date(),fallback=fallback)
    journal=PJMJournal();health['delivery']=[];failed=False
    for f in events:
        try:
            status=deliver(f,context,journal,os.environ['DATA_CENTER_TELEGRAM_BOT_TOKEN'].strip(),os.environ['DATA_CENTER_TELEGRAM_CHAT_ID'].strip(),resolve_chat,send_photo,ExplicitRejection)
        except Exception as exc:status='unconfirmed:'+type(exc).__name__
        health['delivery'].append({'topic':f['topic'],'date':f['date'],'status':status});failed |= status.startswith('unconfirmed')
    OUT.mkdir(parents=True,exist_ok=True);HEALTH.write_text(json.dumps(health,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('pjm_reliability_status='+health['status']+' events='+str(len(events))+' delivery='+','.join(x['status'] for x in health['delivery']))
    if failed or health['status']=='lookup_failed':raise SystemExit(1)

if __name__=='__main__':main()
