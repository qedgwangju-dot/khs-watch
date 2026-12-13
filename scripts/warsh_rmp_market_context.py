"""RMP-only market context. Observed market co-movement, never a causal estimate."""
import csv
import io
import math
import re
import statistics as st
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

FRED = 'https://fred.stlouisfed.org/graph/fredgraph.csv'
RDE = 'https://www.newyorkfed.org/research/reserve-demand-elasticity'
SERIES = ('SP500','NASDAQ100','VIXCLS','WRESBAL','WTREGEN','SOFR','IORB','DGS10','EFFR','RPONTTLD','RRPONTTLD')
CORE = SERIES[:3]


def get_series(name, start, end):
    url=FRED+'?'+urllib.parse.urlencode({'id':name,'cosd':start,'coed':end})
    req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0 (compatible; RMP-market-watch/1.0)','Cache-Control':'no-cache'})
    with urllib.request.urlopen(req,timeout=9) as response:
        u=urllib.parse.urlsplit(response.geturl())
        if u.scheme!='https' or u.hostname!='fred.stlouisfed.org' or u.path!='/graph/fredgraph.csv':raise ValueError('FRED redirect')
        raw=response.read(2_000_001)
    if len(raw)>2_000_000:raise ValueError('FRED body too large')
    reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    if not reader.fieldnames or name not in reader.fieldnames or not ({'DATE','observation_date'} & set(reader.fieldnames)):raise ValueError('FRED header')
    out={}
    for row in reader:
        d=date.fromisoformat(row.get('observation_date') or row.get('DATE'));v=row.get(name)
        if not start<=d<=end or d in out:raise ValueError('FRED date conflict')
        if v in ('','.','NaN',None):continue
        x=float(v)
        if not math.isfinite(x) or (name in CORE+('WRESBAL','WTREGEN') and x<=0):raise ValueError('FRED value')
        out[d]=x
    if not out:raise ValueError('FRED empty')
    return out


def calc(rows, data, today):
    """Compare last completed contiguous positive/zero plan regimes; no future returns."""
    result={'comparison':None,'funding':None,'weekly':None,'yield10':None,'asof':None,'errors':[],
            'period':rows[-1]['start'],'rmp':rows[-1]['rmp']}
    try:
        dates=sorted(set(data['WRESBAL']) & set(data['WTREGEN']))
        a,b=dates[-2:]
        if (b-a).days!=7 or not 0<=(today-b).days<=10:raise ValueError('weekly stale')
        result['weekly']={'date':b.isoformat(),'previous':a.isoformat(),'res':[data['WRESBAL'][a],data['WRESBAL'][b]],'tga':[data['WTREGEN'][a],data['WTREGEN'][b]]}
    except Exception:result['errors'].append('weekly')
    try:
        dates=sorted(set(data['SOFR']) & set(data['IORB']))[-5:]
        if len(dates)!=5 or not 0<=(today-dates[-1]).days<=5:raise ValueError('funding stale')
        gaps=[(data['SOFR'][d]-data['IORB'][d])*100 for d in dates]
        result['funding']={'date':dates[-1].isoformat(),'sofr':data['SOFR'][dates[-1]],'iorb':data['IORB'][dates[-1]],'gaps':gaps,'days':[d.isoformat() for d in dates],'mean':st.mean(gaps),'max':max(gaps)}
    except Exception:result['errors'].append('funding')
    try:
        d=max(data['DGS10'])
        if not 0<=(today-d).days<=5:raise ValueError('yield stale')
        result['yield10']={'date':d.isoformat(),'value':data['DGS10'][d]}
    except Exception:result['errors'].append('yield10')
    try:
        common=sorted(set(data['SP500']) & set(data['NASDAQ100']))
        end=common[-1]
        if not 0<=(today-end).days<=4:raise ValueError('market stale')
        closed=[r for r in rows if date.fromisoformat(r['end'])<=today and (date.fromisoformat(r['end'])-end).days<=4]
        groups=[]
        for r in closed:
            on=r['rmp']>0
            if groups and groups[-1]['on']==on:groups[-1]['end']=r['end']
            else:groups.append({'on':on,'start':r['start'],'end':r['end']})
        if len(groups)<2:raise ValueError('comparable regime absent')
        samples=[]
        for g in groups[-2:]:
            first,last=date.fromisoformat(g['start']),date.fromisoformat(g['end'])
            before=max(d for d in common if d<first); after=max(d for d in common if d<=last)
            dd=[d for d in common if before<=d<=after]
            if (first-before).days>5 or (last-after).days>4 or len(dd)<11 or (last.weekday()<5 and after!=last):raise ValueError('market anchor/sample')
            if set(dd)!={d for d in data['SP500'] if before<=d<=after} or set(dd)!={d for d in data['NASDAQ100'] if before<=d<=after}:raise ValueError('equity date mismatch')
            if any((b-a).days>5 for a,b in zip(dd,dd[1:])) or any(d not in data['VIXCLS'] for d in dd[1:]):raise ValueError('market history gap')
            s={**g,'base':before.isoformat(),'close':after.isoformat(),'n':len(dd)-1,'vix':st.mean(data['VIXCLS'][d] for d in dd[1:]),'vix_last':data['VIXCLS'][after]}
            for name in CORE[:2]:
                values=[data[name][d] for d in dd]; returns=[b/a-1 for a,b in zip(values,values[1:])]
                peak=values[0];mdd=0
                for x in values:peak=max(peak,x);mdd=min(mdd,x/peak-1)
                s[name]={'ret':(values[-1]/values[0]-1)*100,'vol':st.stdev(returns)*math.sqrt(252)*100,'mdd':mdd*100,'values':values}
            samples.append(s)
        n=min(63,*(s['n'] for s in samples))
        for s in samples:
            for name in CORE[:2]:
                v=s[name].pop('values');s[name]['matched']=(v[-1]/v[-n-1]-1)*100
        result['comparison']=samples;result['matched_days']=n;result['asof']=end.isoformat()
    except Exception:result['errors'].append('market comparison')
    return result


def collect(rows,today):
    from warsh_rmp_liquidity_sources import fred_table,fred_recent,ny_rates,h41,rde,yahoo,iorb_notes,recent_operations,treasury_10y,cboe_vix
    start=max(date.fromisoformat(rows[0]['start'])-timedelta(days=7),today-timedelta(days=730))
    short=today-timedelta(days=35)
    data={}; sources={}; errors=[]
    # Fetch direct official sources in parallel; a FRED outage cannot block
    # H.4.1, RDE or the NY Fed reference-rate APIs.
    direct={}
    with ThreadPoolExecutor(max_workers=5) as pool:
        calls={'h41':pool.submit(h41,today),'rde':pool.submit(rde,today),
               'SOFR':pool.submit(ny_rates,'SOFR',short,today),
               'EFFR':pool.submit(ny_rates,'EFFR',short,today),'DGS10':pool.submit(treasury_10y,short,today)}
        for k,f in calls.items():
            try:direct[k]=f.result()
            except Exception as e:errors.append(k+' direct:'+type(e).__name__+(':'+str(e)[:120] if isinstance(e,ValueError) else ''))
    for k,v in (direct.get('h41') or {}).items():
        data[k]=v;sources[k]='연준 H.4.1 직접 원문'
    for k in ('SOFR','EFFR','DGS10'):
        v=direct.get(k)
        if v and 0<=(today-max(v)).days<=5:
            data[k]=v;sources[k]='미 재무부 공식 XML' if k=='DGS10' else '뉴욕 연은 직접 API'
    def get(name):
        first=start if name in CORE else short
        attempts=[]; anchors={}; conflict=False
        age=4 if name in CORE else 10 if name in ('WRESBAL','WTREGEN') else 5
        def ready(v):
            return bool(v and 0<=(today-max(v)).days<=age and (name not in CORE or min(v)<=first+timedelta(days=7)))
        routes=[('FRED CSV',get_series),('FRED 원표',fred_table)]
        if name=='VIXCLS':
            routes.insert(0,('Cboe 공식 VIX 일별 종가',lambda _name,a,b:cboe_vix(a,b)))
        def merge_anchors(v):
            nonlocal conflict
            for d,x in v.items():
                if d in anchors and abs(x/anchors[d]-1)>.0005:
                    conflict=True
                else:anchors[d]=x
        for label,fn in routes:
            try:
                v=fn(name,first,today)
                if ready(v):return name,v,label,attempts
                if name in CORE:merge_anchors(v)
                attempts.append(label+':stale_or_short')
            except Exception as e:attempts.append(label+':'+type(e).__name__+(':'+str(e)[:90] if isinstance(e,ValueError) else ''))
        if name=='IORB':
            try:
                v=iorb_notes(short,today)
                if ready(v):return name,v,'연준 공식 시행지침 유효일',attempts
            except Exception as e:attempts.append('연준 시행지침:'+type(e).__name__)
        if name in CORE:
            # Compact official observations can validate a vendor history
            # even when the much larger FRED table/CSV is unavailable.
            try:merge_anchors(fred_recent(name,first,today))
            except Exception as e:attempts.append('FRED 최신 관측:'+type(e).__name__+(':'+str(e)[:90] if isinstance(e,ValueError) else ''))
            if conflict:return name,{},'미확인',attempts+['official anchor conflict']
            try:
                v=yahoo(name,first,today)
                overlap=sorted(set(v)&set(anchors))
                # Retain official overlap validation. A vendor-only series is
                # not silently promoted to a verified market comparison.
                if not ready(v) or len(overlap)<5 or (today-overlap[-1]).days>5 or any(abs(v[d]/anchors[d]-1)>.0005 for d in overlap):
                    raise ValueError('vendor official overlap unverified')
                return name,v,'Yahoo 보조 종가·공식 중복일 검증',attempts
            except Exception as e:attempts.append('Yahoo:'+type(e).__name__+(':'+str(e)[:90] if isinstance(e,ValueError) else ''))
        return name,{},'미확인',attempts
    with ThreadPoolExecutor(max_workers=6) as pool:
        for name,v,src,attempts in pool.map(get,[k for k in SERIES if k not in data]):
            data[name]=v;sources[name]=src
            if not v:errors.append(name+':'+','.join(attempts))
    out=calc(rows,data,today)
    out['rde']=direct.get('rde');out['operations']=recent_operations(data,today)
    out['sources']=sources;out['errors']+=errors
    try:
        common=sorted(set(data['EFFR'])&set(data['IORB']))
        day=common[-1]
        if 0<=(today-day).days<=5:
            out['effr']={'date':day.isoformat(),'rate':data['EFFR'][day],'gap':(data['EFFR'][day]-data['IORB'][day])*100}
    except (KeyError,IndexError):pass
    return out

def panel(context, assets=None, fx=None, preview=False):
    if assets is None:
        from warsh_visual_reports import dependencies
        assets=dependencies()
    Image,Draw,Font,(regular,bold)=assets
    W=1200;H=5100;im=Image.new('RGB',(W,H),'#edf3f7');d=Draw.Draw(im)
    ink='#142e47';blue='#246d9e';red='#a93d48';teal='#137c72';muted='#526579';gray='#a1aebd'
    def txt(x,y,s,n=30,c=ink,b=False,anchor=None):
        f=Font.truetype(bold if b else regular,n);box=d.textbbox((x,y),str(s),font=f,anchor=anchor)
        if box[0]<0 or box[2]>W or box[3]>H:raise ValueError('RMP context text overflow')
        d.text((x,y),str(s),font=f,fill=c,anchor=anchor)
    def box(y,h):d.rounded_rectangle((30,y,1170,y+h),radius=20,fill='white',outline='#dce5ed',width=2)
    def note(y,title,s):
        f=Font.truetype(regular,30);lines=[];line=''
        for ch in s:
            if line and d.textlength(line+ch,font=f)>1060:lines.append(line.rstrip());line=''
            line+=ch
        if line:lines.append(line.rstrip())
        h=78+43*len(lines);box(y,h);txt(56,y+13,title,34,blue,True)
        for i,line in enumerate(lines):txt(56,y+63+i*43,line)
        return y+h+16
    d.rectangle((0,0,W,108),fill=ink);txt(38,14,'Warsh | RMP와 증시·자금시장',42,'white',True);txt(38,68,'실제 관측값 비교 · 인과효과 추정 아님'+(' · 검증용' if preview else ''),25,'#dce8f2')
    y=124
    from warsh_rmp_topline import panel as headline_panel
    top=headline_panel(context,assets,fx)
    im.paste(top,(0,y));y+=top.height+12
    comp=context.get('comparison')
    if comp:
        a,b=comp; box(y,382);txt(56,y+13,'RMP 매입 계획 vs 중단 | 종가 수익률',33,ink,True)
        for i,s in enumerate(comp):txt(56,y+57+i*34,('매입' if s['on'] else '중단')+' 기간 '+s['start']+' ~ '+s['end']+(' ('+str(s['n'])+' 거래일)' if s.get('n') else ''),25,teal if s['on'] else muted,True)
        scale=max(1,max(abs(s[k]['ret']) for s in comp for k in CORE[:2]));zero=660
        for i,k in enumerate(CORE[:2]):
            yy=y+137+i*111;txt(56,yy,'S&P 500' if i==0 else '나스닥100',30,ink,True)
            d.line((zero,yy+36,zero,yy+102),fill=gray,width=2)
            for j,s in enumerate(comp):
                v=s[k]['ret'];end=zero+v/scale*320;cc=teal if v>=0 else red;by=yy+40+j*32
                d.rectangle((min(zero,end),by,max(zero,end),by+22),fill=cc)
                txt(56,by-4,'매입' if s['on'] else '중단',25,muted,False);txt(1135,by-4,f'{v:+.2f}%',28,cc,True,'ra')
        y+=398
        rows=[('VIX 기말',a.get('vix_last'),b.get('vix_last'),''),('VIX 평균',a.get('vix'),b.get('vix'),''),('S&P 연율 변동성',a['SP500'].get('vol'),b['SP500'].get('vol'),'%'),('나스닥 연율 변동성',a['NASDAQ100'].get('vol'),b['NASDAQ100'].get('vol'),'%'),('S&P 최대 낙폭',a['SP500'].get('mdd'),b['SP500'].get('mdd'),'%'),('나스닥 최대 낙폭',a['NASDAQ100'].get('mdd'),b['NASDAQ100'].get('mdd'),'%')]
        n=context.get('matched_days')
        if n:rows.extend([(f'S&P 동일 {n}일 수익률',a['SP500'].get('matched'),b['SP500'].get('matched'),'%'),(f'나스닥 동일 {n}일 수익률',a['NASDAQ100'].get('matched'),b['NASDAQ100'].get('matched'),'%')])
        h=110+len(rows)*42;box(y,h);txt(56,y+13,'변동성·낙폭 비교',33,ink,True)
        txt(810,y+62,'매입' if a['on'] else '중단',27,muted,True,'ra');txt(1135,y+62,'매입' if b['on'] else '중단',27,muted,True,'ra')
        for i,(label,v,w,unit) in enumerate(rows):
            yy=y+104+i*42;txt(56,yy,label,28);txt(810,yy,'미확인' if v is None else f'{v:.2f}'+unit,28,muted,True,'ra');txt(1135,yy,'미확인' if w is None else f'{w:.2f}'+unit,28,ink,True,'ra')
        y+=h+16
        on,off=(a,b) if a['on'] else (b,a)
        if all(on[k]['ret']>0>off[k]['ret'] for k in CORE[:2]): direction='이번 비교에서는 매입 기간 두 지수 상승, 중단 기간 두 지수 하락. '
        elif all(on[k]['ret']<0<off[k]['ret'] for k in CORE[:2]): direction='이번 비교에서는 매입 기간 두 지수 하락, 중단 기간 두 지수 상승. '
        else: direction='이번 비교에서는 지수별 수익률 방향이 엇갈리거나 동일합니다. '
        direction+=f" VIX 평균 {on['vix']:.2f} → {off['vix']:.2f} (매입→중단, {off['vix']-on['vix']:+.2f}p). "
        y=note(y,'증시는 실제로 어떻게 움직였나',direction+'매입 계획 기준 비교이며 실제 결제액은 별도입니다. 기간 길이·금리·기업 실적 등도 다르므로 RMP만의 효과로 볼 수 없습니다. 재개 이후 성과는 기간 경과 후 확인합니다.')
    else:y=note(y,'증시 비교 미확인','공식 지수의 날짜 또는 자료가 불충분합니다. 수익률을 추정하거나 0으로 대체하지 않습니다.')
    from warsh_rmp_liquidity_sources import liquidity_panel
    liq=liquidity_panel(context,assets,fx,preview)
    if y+liq.height>H:raise ValueError('RMP liquidity image too tall')
    im.paste(liq,(0,y));y+=liq.height+12
    parts=[]
    e=context.get('effr');z=context.get('yield10')
    if e:parts.append(f"{e['date']} 실효 연방기금금리 {e['rate']:.2f}% / IORB 차이 {e['gap']:+.1f}bp")
    if z:parts.append(f"{z['date']} 미 10년물 {z['value']:.2f}%")
    if parts:y=note(y,'정책금리와 시장금리',' · '.join(parts))
    src=context.get('sources') or {}
    if src:
        y=note(y,'실제 수집 경로',' · '.join(k+': '+v for k,v in src.items()))
    y=note(y,'향후 방향 확인','2027년 금리 인하와 RMP 확대는 각각 별도 결정입니다. 준비금 감소와 조달금리 상승이 지속되면 매입 확대 가능성이 커질 수 있고, TGA 감소로 준비금이 충분하면 매입 축소·중단도 가능합니다. 정책금리 인상이나 장기금리 상승은 유동성 완충 효과를 상쇄할 수 있습니다. 선거·기관 포지션만으로 증시 부양 또는 금리 인하를 확정하지 않습니다.')
    y=note(y,'자료·비교 기준','뉴욕 연은 RMP 기간표, 확인된 지수 종가·H.4.1 주간 평균·SOFR·IORB. 수익률 기준은 각 기간 직전 거래일 종가와 마지막 거래일 종가입니다. '+('일별 전체 원표 미확보 항목은 미확인 처리. 발송용 아님.' if preview else '기간 길이가 다르며 동일 거래일 수 비교는 기간 말 기준입니다.'))
    if y>H:raise ValueError('RMP context image too tall')
    return im.crop((0,0,W,y))
