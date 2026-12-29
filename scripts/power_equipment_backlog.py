"""Isolated quarterly power-equipment order backlog monitor for the existing grid workflow."""
from __future__ import annotations
import base64, copy, hashlib, hmac, html, io, json, math, os, pathlib, re, subprocess, urllib.parse, urllib.request, uuid, zipfile
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont
ROOT=pathlib.Path(__file__).resolve().parents[1]; OUT=ROOT/'out'; KST=ZoneInfo('Asia/Seoul')
BASE='https://opendart.fss.or.kr/api/'
NAMES={'298040':'효성중공업','267260':'HD현대일렉트릭','010120':'LS ELECTRIC'}
SCOPE={'298040':'중공업 단순 합산 · 내부거래 제거 전','267260':'전기전자 연결 · 회사 예상환율','010120':'LS ELECTRIC 본체 · 공시 수주표'}
Q3_NET_URL='https://kisrating.com/fileDown.do?fileName=rs20261211-7.pdf&gubun=2&menuCd=R8'
# Source-checked historical supplement, not a live observation or future estimate.
Q3_NET={'period':'2026.09','amount':188988,'prior_year_end':119425,'source':Q3_NET_URL}
Q3_IR={'period':'2026.09','ls':{'배전반':[20009,22472],'중저압변압기':[3279,2934],'초고압변압기':[33453,31670],'초고압 GIS':[3729,4544]},'source':'https://www.ls-electric.com/ko/company/data/2026_3%EB%B6%84%EA%B8%B0_%EC%8B%A4%EC%A0%81%EC%9E%90%EB%A3%8C.pdf'}

def compact(s):return re.sub(r'\s+','',html.unescape(str(s)))
def canonical(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def digest(x):return hashlib.sha256(canonical(x)).hexdigest()
def now():return datetime.now(KST).isoformat(timespec='seconds')
def src(receipt):return 'https://dart.fss.or.kr/dsaf001/main.do?rcpNo='+receipt

def fetch(url,limit=65_000_000,timeout=30):
    req=urllib.request.Request(url,headers={'User-Agent':'khs-watch power backlog/1.0','Accept':'*/*'})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        if urllib.parse.urlparse(r.geturl()).hostname not in ('opendart.fss.or.kr','www.ls-electric.com','homepage.ls-electric.com'):raise ValueError('unexpected redirect')
        b=r.read(limit+1)
    if not b or len(b)>limit:raise ValueError('invalid response size')
    return b

def api(endpoint,**params):
    key=os.environ.get('OPENDART_API_KEY','').strip()
    if not key:raise ValueError('DART credential missing')
    if endpoint not in ('corpCode.xml','list.json','document.xml','fnlttSinglAcntAll.json'):raise ValueError('unexpected endpoint')
    return fetch(BASE+endpoint+'?'+urllib.parse.urlencode({'crtfc_key':key,**params}))

def data_json(endpoint,**params):
    v=json.loads(api(endpoint,**params))
    if v.get('status')=='013':return []
    if v.get('status')!='000' or not isinstance(v.get('list'),list):raise ValueError('DART API status not successful')
    if endpoint=='list.json' and int(v.get('total_page',1))>1:raise ValueError('incomplete DART list pagination')
    return v['list']

def xml_member(raw,receipt=None):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        a=[x for x in z.infolist() if x.filename.lower().endswith('.xml') and not x.is_dir()]
        if receipt:
            exact=[x for x in a if pathlib.PurePosixPath(x.filename).stem==receipt]
            if exact:a=exact
        if len(a)!=1 or a[0].file_size>80_000_000:raise ValueError('ambiguous XML document')
        return z.read(a[0])

def corp_codes():
    import xml.etree.ElementTree as ET
    root=ET.fromstring(xml_member(api('corpCode.xml')))
    found={}
    for node in root.findall('list'):
        stock=(node.findtext('stock_code') or '').strip();c=(node.findtext('corp_code') or '').strip()
        if stock in NAMES:
            if stock in found or not re.fullmatch(r'\d{8}',c):raise ValueError('company identity ambiguity')
            found[stock]=c
    if set(found)!=set(NAMES):raise ValueError('company mapping incomplete')
    return found

def filings(stock,corp,today):
    rows=data_json('list.json',corp_code=corp,bgn_de=(today-timedelta(days=550)).strftime('%Y%m%d'),end_de=today.strftime('%Y%m%d'),pblntf_ty='A',page_count=100,sort='date',sort_mth='desc')
    result={}
    for r in rows:
        name=r.get('report_nm','');m=re.search(r'(사업보고서|반기보고서|분기보고서)\s*\((20\d{2})[.](03|06|09|12)\)',name)
        if not m or r.get('corp_code')!=corp or r.get('stock_code')!=stock:continue
        k=m.group(2)+'.'+m.group(3);receipt=r.get('rcept_no','');d=r.get('rcept_dt','')
        if not re.fullmatch(r'\d{14}',receipt) or not re.fullmatch(r'\d{8}',d) or d>today.strftime('%Y%m%d'):raise ValueError('invalid filing metadata')
        if (m.group(1),m.group(3)) not in (('사업보고서','12'),('반기보고서','06'),('분기보고서','03'),('분기보고서','09')):continue
        if k not in result or receipt>result[k]['receipt']:result[k]={'period':k,'receipt':receipt,'filing_date':d,'source':src(receipt)}
    if not result:raise ValueError('no periodic filing')
    return result

class Tables(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.recent='';self.level=0;self.rows=[];self.row=None;self.cell=None;self.tables=[];self.context=''
    def handle_starttag(self,tag,attrs):
        if tag=='table':
            if self.level==0:self.rows=[];self.context=self.recent[-2200:]
            self.level+=1
        elif self.level==1 and tag=='tr':self.row=[]
        elif self.level==1 and tag in ('td','th','te','tu') and self.row is not None:self.cell=[]
    def handle_data(self,s):
        if self.level==0:self.recent=(self.recent+' '+s)[-3000:]
        elif self.level==1 and self.cell is not None:self.cell.append(s)
    def handle_endtag(self,tag):
        if self.level==1 and tag in ('td','th','te','tu') and self.cell is not None and self.row is not None:
            self.row.append(' '.join(' '.join(self.cell).split()));self.cell=None
        elif self.level==1 and tag=='tr' and self.row is not None:
            self.rows.append(self.row);self.row=None;self.cell=None
        elif tag=='table' and self.level:
            self.level-=1
            if self.level==0:
                self.tables.append((self.context,self.rows));self.recent=(self.recent+' '+' '.join(c for r in self.rows for c in r))[-3000:]

def amounts(row):
    a=[]
    for c in row:
        c=compact(c)
        if re.fullmatch(r'\d{1,3}(?:,\d{3})+|\d+',c):a.append(int(c.replace(',','')))
    return a

def period_date(period):
    y,m=map(int,period.split('.'));return f'{y}.{m}.{31 if m in (3,12) else 30}'
def has_period(text,period):
    y,m=map(int,period.split('.'));d=31 if m in (3,12) else 30
    return bool(re.search(rf'{y}[.\-/년]0?{m}[.\-/월]0?{d}(?:일)?',compact(text)))
def parse_document(stock,meta,raw):
    if isinstance(raw,bytes):
        try:raw=raw.decode('utf-8-sig')
        except UnicodeDecodeError:raw=raw.decode('cp949')
    p=Tables();p.feed(raw);candidates=[];period=meta['period']
    for ctx,rows in p.tables:
        head=compact(' '.join(c for r in rows[:4] for c in r));alltext=compact(' '.join(c for r in rows for c in r));ctxc=compact(ctx)
        units=re.findall(r'단위[:：]?(백만원|억원)',ctxc+head)
        if not units or not has_period(ctx+' '+' '.join(c for r in rows for c in r),period):continue
        unit=units[-1];factor=.01 if unit=='백만원' else 1
        if stock=='298040' and unit=='백만원' and all(k in head for k in ('전기말수주잔','당기수주액','당기매출액','당기말수주잔')):
            for r in rows:
                z=compact(' '.join(r));a=amounts(r)
                if '중공업' in [compact(x) for x in r] and '변압기' in z and '차단기' in z and len(a)==4:
                    candidates.append({'opening':a[0]*factor,'orders_ytd':a[1]*factor,'delivered_ytd':a[2]*factor,'backlog':a[3]*factor})
        elif stock=='267260' and unit=='백만원' and all(k in head for k in ('수주총액','기납품액','수주잔고')):
            for r in rows:
                z=compact(' '.join(r));a=amounts(r)
                if '전기전자부문' in z and '변압기' in z and '차단기' in z and len(a)==3 and has_period(z,period) and abs(a[0]-a[1]-a[2])<=1:
                    candidates.append({'total_orders':a[0]*factor,'delivered_ytd':a[1]*factor,'backlog':a[2]*factor})
        elif stock=='010120' and unit=='억원' and all(k in head for k in ('이월수주잔액','기납품액','수주잔고')) and all(k in alltext for k in ('T&D','철도','자동화')):
            groups={}
            for r in rows:
                z=compact(' '.join(r));a=amounts(r)
                if len(a)!=4:continue
                for label,match in (('td','T&D'),('rail','철도'),('auto','자동화'),('total','합계')):
                    if match in [compact(x) for x in r]:
                        if label in groups:raise ValueError('duplicate LS scope row')
                        groups[label]=a
            if set(groups)=={'td','rail','auto','total'} and all(abs(sum(groups[k][i] for k in ('td','rail','auto'))-groups['total'][i])<=2 for i in range(4)):
                a=groups['total'];
                if abs(a[0]+a[1]-a[2]-a[3])<=2:candidates.append({'opening':a[0],'orders_ytd':a[1],'delivered_ytd':a[2],'backlog':a[3],'td_backlog':groups['td'][3]})
    unique={canonical(x) for x in candidates}
    if len(unique)!=1:raise ValueError('period/scope/table not uniquely verified')
    f=json.loads(next(iter(unique)))
    if not 0<f['backlog']<5_000_000 or any(v<0 for v in f.values()):raise ValueError('invalid amounts')
    return {**meta,**f,'stock':stock,'scope':SCOPE[stock]}

def previous_period(period):
    y,m=map(int,period.split('.'));m-=3
    return f'{y-1}.12' if m==0 else f'{y}.{m:02d}'
def load_filing(stock,meta,cache):
    saved=cache.get(meta['receipt'])
    if saved and saved.get('stock')==stock and saved.get('period')==meta['period'] and saved.get('scope')==SCOPE[stock]:return copy.deepcopy(saved)
    return parse_document(stock,meta,xml_member(api('document.xml',rcept_no=meta['receipt']),meta['receipt']))

def financials(corp,period):
    y,m=period.split('.');code={'03':'11013','06':'11012','09':'11014','12':'11011'}[m]
    rows=data_json('fnlttSinglAcntAll.json',corp_code=corp,bsns_year=y,reprt_code=code,fs_div='CFS')
    targets={'sales':(('IS','CIS'),('ifrs-full_Revenue',),('매출액','수익(매출액)')),'op':(('IS','CIS'),('dart_OperatingIncomeLoss',),('영업이익','영업이익(손실)')),'inventory':(('BS',),('ifrs-full_Inventories',),('재고자산',)),'ocf_ytd':(('CF',),('ifrs-full_CashFlowsFromUsedInOperatingActivities',),('영업활동현금흐름',))}
    out={}
    for k,(div,ids,names) in targets.items():
        values=set()
        for r in rows:
            if r.get('sj_div') not in div or (r.get('account_id') not in ids and compact(r.get('account_nm','')) not in names):continue
            if r.get('currency') not in ('KRW',None,''):continue
            s=str(r.get('thstrm_amount','')).replace(',','').strip()
            if re.fullmatch(r'-?\d+',s):values.add(int(s)/1e8)
        if len(values)==1:out[k]=round(values.pop(),2)
    if out.get('sales',0)>0 and 'op' in out:out['margin']=round(out['op']/out['sales']*100,4)
    if out:out['scope']='연결 전사';out['flow_period']='연간' if m=='12' else '당분기'
    return out

def ls_products(cur):
    # PDF text must contain the requested period, table heading, all four rows, and a matching total.
    y,m=map(int,cur['period'].split('.'));q=m//3
    u='https://www.ls-electric.com/ko/company/data/'+urllib.parse.quote(f'{y}_{q}분기_실적자료.pdf')
    raw=fetch(u,20_000_000,15)
    if not raw.startswith(b'%PDF'):raise ValueError('not PDF')
    s=subprocess.run(['pdftotext','-layout','-','-'],input=raw,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=12,check=True).stdout.decode('utf-8')
    p=None
    for page in s.split('\f'):
        if '수주잔고 현황' in page and '초고압변압기' in compact(page) and re.search(rf'{q}Q\s*[\x27’]?{str(y)[2:]}|{str(y)[2:]}\s*{q}Q',page,re.I):p=page;break
    if not p:raise ValueError('IR page not verified')
    p=p.split('수주잔고 현황',1)[1];data={}
    for name in ('배전반','중저압변압기','초고압변압기','초고압 GIS','Total'):
        vals=[]
        for line in p.splitlines():
            z=compact(line)
            if not z.startswith(compact(name)):continue
            rest=z[len(compact(name)):]
            # Keep whitespace boundaries rather than concatenating amount cells.
            line=re.sub(r'^\s*'+r'\s*'.join(map(re.escape,name.split())), '',line,flags=re.I)
            n=re.findall(r'(?<![\d,])\d{1,3}(?:,\d{3})+|(?<![\d,])\d+(?![\d,])',line)
            if len(n)>=3:vals.append([int(n[1].replace(',','')),int(n[2].replace(',',''))])
        if len(vals)!=1:raise ValueError('IR row not uniquely parsed')
        data[name]=vals[0]
    if data.pop('Total')[1]!=round(cur['backlog']):raise ValueError('IR/filing total conflict')
    return {'period':cur['period'],'ls':data,'source':u}

def collect(today,prior=None):
    prior=prior or {};cache={f['receipt']:f for c in prior.get('companies',{}).values() for f in (c.get('current'),c.get('previous')) if f};out={};health={}
    mapping=corp_codes()
    for stock,corp in mapping.items():
        try:
            fs=filings(stock,corp,today);p=max(fs);cur=load_filing(stock,fs[p],cache);pp=previous_period(p);prev=None
            if pp in fs:
                try:prev=load_filing(stock,fs[pp],cache)
                except Exception:health[stock+'_previous']='lookup_failed'
            for k,f in (('current',cur),('previous',prev)):
                if not f:continue
                if 'financials' not in f:
                    try:
                        z=financials(corp,f['period'])
                        if z:f['financials']=z
                        else:health[stock+'_'+k+'_financial']='no_verified_rows'
                    except Exception:health[stock+'_'+k+'_financial']='lookup_failed'
            if stock=='010120':
                try:cur['products']=ls_products(cur)
                except Exception:
                    if p=='2026.09' and cur['backlog']==70430:cur['products']=copy.deepcopy(Q3_IR)
                    else:health[stock+'_products']='lookup_failed'
            if stock=='298040' and p=='2026.09' and abs(cur['backlog']-254159.99)<.01:cur['net_reference']=copy.deepcopy(Q3_NET)
            old=prior.get('companies',{}).get(stock,{}).get('current',{})
            if old and (p<old['period'] or (p==old['period'] and cur['receipt']<old['receipt'])):raise ValueError('source regression')
            # Keep confirmed optional evidence when same-period refresh temporarily fails.
            if old.get('receipt')==cur['receipt']:
                for k in ('financials','products','net_reference'):
                    if k not in cur and k in old:cur[k]=copy.deepcopy(old[k])
            out[stock]={'current':cur,'previous':prev};health[stock]='verified'
        except Exception as exc:health[stock]='lookup_failed:'+type(exc).__name__
    return {'companies':out},health

def facts(s):
    def trim(f):
        if not f:return None
        return {k:v for k,v in f.items() if k not in ('receipt','filing_date','source')}
    return {stock:{'current':trim(v['current']),'previous':trim(v.get('previous'))} for stock,v in s['companies'].items()}

def render(s,old=None):
    companies=s['companies']
    if set(companies)!=set(NAMES):raise ValueError('incomplete source set')
    W,H=1080,3900;ink='#173249';blue='#226ba5';red='#b13e48';muted='#52697d';gray='#a7b6c4';line='#d8e3ec';im=Image.new('RGB',(W,H),'#eff4f8');d=ImageDraw.Draw(im);fonts={};bounds=[];charts=0
    def font(n,b=False):
        k=(n,b)
        if k not in fonts:fonts[k]=ImageFont.truetype('/usr/share/fonts/opentype/noto/NotoSansCJK-'+('Bold' if b else 'Regular')+'.ttc',n,index=1)
        return fonts[k]
    def tx(x,y,s,n=29,c=ink,b=False,a='lt'):
        s=str(s);f=font(n,b);bb=d.textbbox((x,y),s,font=f,anchor=a)
        if bb[0]<0 or bb[2]>W or bb[1]<0 or bb[3]>H or any(bb[0]<z[2] and bb[2]>z[0] and bb[1]<z[3] and bb[3]>z[1] for z in bounds):raise ValueError('text clipping/overlap')
        bounds.append(bb);d.text((x,y),s,font=f,fill=c,anchor=a)
    def wrap(y,s,n=28,c=muted,b=False):
        row=''
        for word in s.split():
            trial=(row+' '+word).strip()
            if row and d.textlength(trial,font=font(n,b))>970:tx(54,y,row,n,c,b);y+=n+12;row=word
            else:row=trial
            while d.textlength(row,font=font(n,b))>970:
                k=1
                while k<len(row) and d.textlength(row[:k+1],font=font(n,b))<=970:k+=1
                tx(54,y,row[:k],n,c,b);y+=n+12;row=row[k:]
        if row:tx(54,y,row,n,c,b);y+=n+12
        return y
    def panel(y,h):d.rounded_rectangle((28,y,1052,y+h),radius=18,fill='white',outline=line,width=2)
    def bar(y,label,v,m,col):
        nonlocal charts
        tx(54,y,label,27,muted);tx(1024,y,f'{v/10000:,.2f}조원',31,ink,True,'rt');d.rounded_rectangle((54,y+42,1024,y+60),radius=5,fill='#e7edf2')
        if v>0:d.rounded_rectangle((54,y+42,54+970*v/m,y+60),radius=5,fill=col)
        charts+=1
    def fmt(a):return f'{a:,.0f}억원'
    periods={v['current']['period'] for v in companies.values()};pmax=max(periods);same=len(periods)==1
    d.rectangle((0,0,W,150),fill=ink);tx(44,22,'전력기기 3사 | 수주잔고',45,'white',True);tx(44,92,pmax+' 기준 · '+('최초 기준선' if not old else '신규·정정·보충'),28,'white')
    y=178
    if same:
        total=sum(v['current']['backlog'] for v in companies.values());tx(52,y,'공시 수주잔고 단순합계 · 집계범위 혼합',31,muted,True);y+=52;tx(52,y,f'{total/10000:.2f}조원',67,ink,True);y+=91
        pp={v['previous']['period'] for v in companies.values() if v.get('previous')}
        if len(pp)==1 and all(v.get('previous') for v in companies.values()):
            a=sum(v['previous']['backlog'] for v in companies.values());delta=total-a;y=wrap(y,f'직전 {a/10000:.2f} → {total/10000:.2f}조원 | {delta/10000:+.2f}조원 ({(total/a-1)*100:+.1f}%)',31,blue if delta>=0 else red,True)+5
        net=companies['298040']['current'].get('net_reference')
        if net and net['period']==pmax:y=wrap(y,f'효성 연결 중공업 대체 합계 {(total-companies["298040"]["current"]["backlog"]+net["amount"])/10000:.2f}조원 · 통일 연결합계 아님.',28,blue,True)+6
    else:y=wrap(y,'기업별 공개 기준월 상이 · 합산 보류',36,red,True)+8
    y=wrap(y,'효성 중공업 단순합산(건설 제외)·HD 연결 예상환율·LS 본체 공시 수주표를 구분.',27)+10
    for stock in NAMES:
        z=companies[stock];f=z['current'];prev=z.get('previous');prior=prev['backlog'] if prev else f.get('opening');prior_label=prev['period'] if prev else '전기말';b=f['backlog'];mx=max(b,prior or 0,1)*1.02
        panel(y,310 if prior is not None else 232);tx(52,y+16,NAMES[stock],35,ink,True);tx(1026,y+20,f['period'],28,muted,False,'rt');tx(54,y+68,SCOPE[stock],25,muted)
        yy=y+115
        if prior is not None:
            bar(yy,prior_label,prior,mx,gray);yy+=76
        bar(yy,f['period'],b,mx,blue);yy+=72
        if prior is not None:tx(54,yy,f'{fmt(b-prior)} ({(b/prior-1)*100:+.1f}%)' if prior else f'{fmt(b)} 신규',29,blue if b>=prior else red,True);y+=324
        else:
            tx(54,yy,'직전 잔고 미확인',25,muted);y+=246
        if f.get('net_reference'):n=f['net_reference'];y=wrap(y,f'효성 연결 중공업 (한국신용평가 12/10 평가): {fmt(n["prior_year_end"])} → {fmt(n["amount"])}. 내부거래 제거 전 잔고와 중복 합산 금지.',26,muted)+5
        elif stock=='298040':y=wrap(y,'동일 기간 연결 중공업 잔고 미확인 · 단순합산으로 대체하지 않음.',26,muted)+5
        if 'orders_ytd' in f and 'delivered_ytd' in f:
            a,b2=f['orders_ytd'],f['delivered_ytd'];y=wrap(y,f'연초~기준월 수주 {fmt(a)} / 공시 기납품·매출 {fmt(b2)}'+(f' · 수주/기납품 {a/b2:.2f}배' if b2 else ''),27,ink)+5
        fi=f.get('financials',{});pi=(prev or {}).get('financials',{})
        if 'sales' in fi and 'margin' in fi:
            y=wrap(y,f'연결 전사 {fi["flow_period"]} 매출 {fmt(fi["sales"])} · 영업이익률 {fi["margin"]:.1f}%'+(f' (직전 {pi["margin"]:.1f}% → {fi["margin"]:.1f}%)' if 'margin' in pi and pi.get('flow_period')==fi.get('flow_period') else ''),27)+5
        if 'inventory' in fi and 'inventory' in pi:y=wrap(y,f'재고 {fmt(pi["inventory"])} → {fmt(fi["inventory"])} ({fi["inventory"]-pi["inventory"]:+,.0f}억원)',27)+5
        if 'ocf_ytd' in fi:y=wrap(y,f'연초~기준월 연결 영업현금흐름 {fmt(fi["ocf_ytd"])}',27)+5
    prod=companies['010120']['current'].get('products')
    if prod and prod['period']==companies['010120']['current']['period']:
        y+=7;tx(54,y,'LS ELECTRIC 제품별 변화 (억원)',33,ink,True);y+=52;rows=list(prod['ls'].items());mx=max(abs(v[1]-v[0]) for _,v in rows) or 1
        for name,(a,b) in rows:
            v=b-a;tx(54,y,name,27,ink);tx(1024,y,f'{a:,} → {b:,} ({v:+,})',26,blue if v>=0 else red,True,'rt');x0=525;x=x0+180*v/mx;d.line((x0,y+36,x0,y+58),fill=gray,width=2)
            if v:d.rounded_rectangle((min(x,x0),y+38,max(x,x0),y+54),radius=4,fill=blue if v>0 else red)
            charts+=1;y+=72
    y+=9;y=wrap(y,'해석: 잔고는 확정 매출이나 현금이 아님. 신규수주 둔화·고단가 계약 전환·증설·시험·검수·납기·환율·재고·현금흐름을 함께 확인해야 함.',30,ink,True)+5
    y=wrap(y,'다음 확인: 새 정기공시 및 정정본, 제품별 계약·납품, 매출·이익률·현금 회수. 분기별 집계범위·환율 변동으로 단순 가감 불일치 가능. 미확인 수치는 생략.',26)+6
    y=wrap(y,'자료: 금융감독원 OpenDART 정기보고서. 보충: 회사 IR 및 2026년 12월 한국신용평가 자료(해당 기간만). 원문 링크는 메시지 설명 참조.',24)
    if charts<3 or y+20>H:raise ValueError('chart quality gate')
    im=im.crop((0,0,W,y+20));buf=io.BytesIO();im.save(buf,'PNG',optimize=True);raw=buf.getvalue()
    with Image.open(io.BytesIO(raw)) as check:check.verify()
    if len(raw)>9_500_000 or W+im.height>10000:raise ValueError('photo size limit')
    return raw

def deliver(s,journal,token,destination,resolve,send,rejected,output=OUT):
    records=journal.read()[0]['months'];prior=list(records.values());confirmed=sorted([v for v in prior if v.get('status')=='confirmed'],key=lambda v:v['confirmed_at_kst']);old=confirmed[-1] if confirmed else None
    if any(v.get('status') in ('attempting','unconfirmed') for v in prior):raise ValueError('prior delivery unresolved')
    h=digest(facts(s))
    if old and (old.get('recipient_verified') is not True or type(old.get('message_id')) is not int or old['message_id']<=0):raise ValueError('invalid previous receipt')
    if old and old['facts']==h:return 'no_material_change'
    key='backlog:'+digest([old['facts'] if old else None,h]);existing=records.get(key)
    if existing and existing['status']!='rejected':raise ValueError('event already attempted')
    cid=resolve(token,destination)
    if type(cid) is not int:raise ValueError('unverified recipient')
    route=hmac.new(token.encode(),str(cid).encode(),hashlib.sha256).hexdigest()
    if existing and existing['route']!=route:raise ValueError('route mismatch')
    blob=render(s,old);output.mkdir(parents=True,exist_ok=True);(output/'power_backlog_report.png').write_bytes(blob)
    record={'status':'attempting','facts':h,'snapshot':s,'route':route,'at_kst':now(),'attempt':uuid.uuid4().hex}
    links=[]
    for stock,z in s['companies'].items():
        f=z['current'];links.append((NAMES[stock],f['source']));
        for k in ('products','net_reference'):
            if f.get(k):links.append((NAMES[stock]+' 보충',f[k]['source']))
    caption='<b>전력기기 3사 수주잔고 | '+('신규·정정·보충' if old else '최초 기준선(기존 분기)')+'</b>\n'+' · '.join(f'<a href="{html.escape(u,quote=True)}">{html.escape(n)}</a>' for n,u in links)+'\n집계범위 구분 · 새 계약 체결액 아님.'
    journal.put(key,record,existing)
    try:
        mid=send(token,cid,blob,caption)
        if type(mid) is not int or mid<=0:raise ValueError('unverified acknowledgement')
    except rejected:journal.put(key,{**record,'status':'rejected'},record);raise
    except Exception:
        try:journal.put(key,{**record,'status':'unconfirmed'},record)
        except Exception:pass
        raise
    journal.put(key,{**record,'status':'confirmed','recipient_verified':True,'message_id':mid,'confirmed_at_kst':now()},record)
    return 'confirmed'

def main():
    from us_transformer_import_photo import Journal,resolve_chat,send_photo,ExplicitRejection,request_json
    class BacklogJournal(Journal):
        def __init__(self):super().__init__();self.url=self.url.rsplit('/',1)[0]+'/korea_power_backlog_delivery.json'
        def put(self,key,record,prior):
            data,blob=self.read()
            if data['months'].get(key)!=prior:raise ValueError('journal conflict')
            data['months'][key]=record;args={'message':'chore: checkpoint power backlog photo','branch':'main','content':base64.b64encode(canonical(data)+b'\n').decode()}
            if blob:args['sha']=blob
            try:request_json(self.url,canonical(args),self.headers,'PUT')
            except Exception:pass
            if self.read()[0]['months'].get(key)!=record:raise ValueError('checkpoint unverified')
    health={};status='lookup_failed';OUT.mkdir(parents=True,exist_ok=True)
    try:
        j=BacklogJournal();rows=[x for x in j.read()[0]['months'].values() if x.get('status')=='confirmed'];prior=max(rows,key=lambda x:x['confirmed_at_kst'])['snapshot'] if rows else None
        s,health=collect(datetime.now(KST).date(),prior)
        if set(s['companies'])!=set(NAMES):raise ValueError('partial sources; no new combined report')
        status=deliver(s,j,os.environ['DATA_CENTER_TELEGRAM_BOT_TOKEN'].strip(),os.environ['DATA_CENTER_TELEGRAM_CHAT_ID'].strip(),resolve_chat,send_photo,ExplicitRejection)
    except Exception as exc:
        status='unconfirmed:'+type(exc).__name__ if all(health.get(k)=='verified' for k in NAMES) else 'lookup_failed:'+type(exc).__name__
    (OUT/'power_backlog_health.json').write_text(json.dumps({'status':status,'sources':health,'checked_at_kst':now()},ensure_ascii=False,indent=2),encoding='utf-8')
    print('power_backlog_status='+status+' sources='+json.dumps(health,ensure_ascii=False))
    if status not in ('confirmed','no_material_change'):raise SystemExit(1)
if __name__=='__main__':main()
