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
SERIES = ('SP500','NASDAQ100','VIXCLS','WRESBAL','WTREGEN','SOFR','IORB','DGS10')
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
        result['funding']={'date':dates[-1].isoformat(),'sofr':data['SOFR'][dates[-1]],'iorb':data['IORB'][dates[-1]],'gaps':gaps,'mean':st.mean(gaps),'max':max(gaps)}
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
            if (first-before).days>5 or (last-after).days>4 or len(dd)<11:raise ValueError('market anchor/sample')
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
    start=max(date.fromisoformat(rows[0]['start'])-timedelta(days=7),today-timedelta(days=730))
    def get(name):
        try:return name,get_series(name,start,today)
        except Exception as e:return name,{},type(e).__name__
    data={}; errors=[]
    with ThreadPoolExecutor(max_workers=8) as pool:
        for item in pool.map(get,SERIES):
            name,values=item[:2];data[name]=values
            if len(item)>2:errors.append(name+':'+item[2])
    out=calc(rows,data,today);out['errors']+=errors
    return out


def panel(context, assets=None, fx=None, preview=False):
    if assets is None:
        from warsh_visual_reports import dependencies
        assets=dependencies()
    Image,Draw,Font,(regular,bold)=assets
    W=1200;H=2400;im=Image.new('RGB',(W,H),'#edf3f7');d=Draw.Draw(im)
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
    y=124;comp=context.get('comparison')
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
        y=note(y,'증시는 실제로 어떻게 움직였나',direction+'기간 길이·금리·기업 실적 등도 다르므로 RMP만의 효과로 볼 수 없습니다. 동일 거래일 수 비교도 인과효과는 아닙니다.')
    else:y=note(y,'증시 비교 미확인','공식 지수의 날짜 또는 자료가 불충분합니다. 수익률을 추정하거나 0으로 대체하지 않습니다.')
    w=context.get('weekly');f=context.get('funding');z=context.get('yield10');parts=[]
    if w:
        def line(label,vals):
            a,b=vals;delta=b-a;krw=f' (현재 약 {b*fx/1e6:,.1f}조원)' if fx else ' (원화 미확인)'
            return f'{label} {a/1e6:,.3f} → {b/1e6:,.3f}조달러 ({delta/100:+,.0f}억달러)'+krw
        parts+=['주간 평균 '+w['date'],line('은행 준비금',w['res']),line('재무부 일반계정(TGA)',w['tga'])]
        if context.get('rmp') is not None:parts+=[f"이번 RMP 계획액/준비금 잔액 {context['rmp']/w['res'][-1]*100:.2f}% (단순 규모 비교)"]
    else:parts+=['준비금·TGA 최신 동일 주간 자료 미확인']
    if f:parts+=[f"{f['date']} SOFR {f['sofr']:.2f}% / IORB {f['iorb']:.2f}%: 차이 {f['gaps'][-1]:+.1f}bp (최근 5일 평균 {f['mean']:+.1f}bp, 최고 {f['max']:+.1f}bp)"]
    else:parts+=['SOFR-IORB 최근 5일 미확인']
    if z:parts+=[f"{z['date']} 미 10년물 {z['value']:.2f}%"]
    y=note(y,'유동성 실제 확인',' · '.join(parts))
    y=note(y,'정책과 앞으로의 방향','RMP 확대와 금리 인하가 함께 나타나고 단기 자금 압력이 줄면 증시 부담 완화 요인입니다. 준비금 감소·TGA 증가·조달금리 상승은 반대 조건입니다. RMP 중단은 기존 자금 회수가 아니며 2027년 정책 경로는 미확정입니다.')
    y=note(y,'자료·비교 기준','뉴욕 연은 RMP 기간표, FRED 지수 종가·H.4.1 주간 평균·SOFR·IORB. 수익률 기준은 각 기간 직전 거래일 종가와 마지막 거래일 종가입니다. '+('일별 전체 원표 미확보 항목은 미확인 처리. 발송용 아님.' if preview else '기간 길이가 다르며 동일 거래일 수 비교는 기간 말 기준입니다.'))
    if y>H:raise ValueError('RMP context image too tall')
    return im.crop((0,0,W,y))
