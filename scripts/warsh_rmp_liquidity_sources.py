"""RMP-only source fallbacks and liquidity chart. No delivery state mutations."""
import csv
import html
import io
import json
import math
import re
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

FED = 'https://www.federalreserve.gov/releases/h41/current/'
RDE = 'https://www.newyorkfed.org/research/reserve-demand-elasticity'
NY = 'https://markets.newyorkfed.org/api/rates/'
REPO = ('RPONTTLD', 'RRPONTTLD')
CORE = ('SP500', 'NASDAQ100', 'VIXCLS')
NAMES = {'SP500':'S&P 500','NASDAQ100':'나스닥100','VIXCLS':'VIX'}
SYMBOLS = {'SP500':'^GSPC','NASDAQ100':'^NDX','VIXCLS':'^VIX'}


def read(url, hosts, timeout=9, limit=8_000_000):
    req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0 (compatible; RMP-source-watch/2.0)','Cache-Control':'no-cache','Accept':'*/*'})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        u=urllib.parse.urlsplit(r.geturl())
        if u.scheme!='https' or u.hostname not in hosts:raise ValueError('RMP fallback redirect')
        raw=r.read(limit+1)
    if not raw or len(raw)>limit:raise ValueError('RMP fallback body size')
    return raw.decode('utf-8-sig','replace')


def plain(raw):
    raw=re.sub(r'<(?:script|style)\b[^>]*>.*?</(?:script|style)>',' ',raw,flags=re.I|re.S)
    raw=re.sub(r'<sup\b[^>]*>.*?</sup>','',raw,flags=re.I|re.S)
    return ' '.join(html.unescape(re.sub(r'<[^>]+>',' ',raw)).replace('\u2212','-').split())


def finite(x,name):
    if isinstance(x,bool):raise ValueError('RMP boolean data')
    v=float(str(x).replace(',',''))
    if not math.isfinite(v) or (name in CORE+('WRESBAL','WTREGEN') and v<=0) or (name in REPO and v<0):raise ValueError('RMP invalid value')
    return v


def parse_fred_table(raw,name,start,end):
    # Explicit series identity, then actual date/value rows. Never infer a zero.
    t=plain(raw)
    if not re.search(r'\bSeries ID\s*:?\s*'+re.escape(name)+r'\b',t,re.I):raise ValueError('FRED table identity')
    m=re.search(r'\bDATE\s+VALUE\b',t,re.I)
    if not m:raise ValueError('FRED table header')
    out={}; seen=set()
    for ds,x in re.findall(r'(?<![\d-])(20\d\d-\d\d-\d\d)\s+([+-]?\d[\d,]*(?:\.\d+)?|\.)(?![\d.-])',t[m.end():]):
        d=date.fromisoformat(ds)
        if not start<=d<=end:continue
        if d in seen:raise ValueError('FRED duplicate date')
        seen.add(d)
        if x!='.':out[d]=finite(x,name)
    if not out:raise ValueError('FRED table empty')
    return out


def fred_table(name,start,end):
    raw=read('https://fred.stlouisfed.org/data/'+name,{'fred.stlouisfed.org'},timeout=12)
    return parse_fred_table(raw,name,start,end)


def parse_ny_rates(raw,name,start,end):
    out={}
    for r in json.loads(raw)['refRates']:
        if r.get('type')!=name:raise ValueError('NY Fed rate identity')
        d=date.fromisoformat(r['effectiveDate'])
        if not start<=d<=end:continue
        if d in out:raise ValueError('NY Fed duplicate rate date')
        v=finite(r['percentRate'],name)
        if not -5<=v<=30:raise ValueError('NY Fed rate out of range')
        out[d]=v
    if not out:raise ValueError('NY Fed rates empty')
    return out


def ny_rates(name,start,end):
    path={'SOFR':'secured/sofr','EFFR':'unsecured/effr'}[name]
    return parse_ny_rates(read(NY+path+'/last/30.json',{'markets.newyorkfed.org'}),name,start,end)


def iorb_notes(start,end):
    # Published implementation notes are an independent official history of
    # policy-effective IORB settings. No assumed current rate or target midpoint.
    root='https://www.federalreserve.gov'; calendar=root+'/monetarypolicy/fomccalendars.htm'
    raw=read(calendar,{'www.federalreserve.gov'})
    recent=read(root+'/recentpostings.htm',{'www.federalreserve.gov'})
    raw += ' ' + recent
    statements=[datetime.strptime(x,'%Y%m%d').date() for x in re.findall(r'/newsevents/pressreleases/monetary(20\d{6})a\.htm\b',raw,re.I)]
    statements=[d for d in statements if d<=end]
    links={}
    for href,ds in re.findall(r"href=[\"']([^\"']*/newsevents/pressreleases/monetary(20\d{6})a1\.htm)[\"']",raw,re.I):
        u=urllib.parse.urljoin(calendar,href);p=urllib.parse.urlsplit(u)
        day=datetime.strptime(ds,'%Y%m%d').date()
        if p.scheme=='https' and p.hostname=='www.federalreserve.gov' and p.path==f'/newsevents/pressreleases/monetary{ds}a1.htm' and day<=end:links[day]=u
    dates=sorted(links)
    if statements and (not dates or dates[-1]<max(statements)):raise ValueError('IORB latest decision note missing')
    before=[d for d in dates if d<start]
    if not before or not dates or (end-dates[-1]).days>55:raise ValueError('IORB official note coverage')
    anchors=[before[-1]]+[d for d in dates if start<=d<=end]
    if len(anchors)>5:raise ValueError('IORB fallback horizon too large')
    points={}
    for day in anchors:
        t=plain(read(links[day],{'www.federalreserve.gov'}))
        m=re.search(r'interest rate paid on reserve balances\s+(?:to|at|of)\s+(\d+(?:\.\d+)?)\s+percent,?\s+effective\s+([A-Za-z]+\s+\d{1,2},\s+20\d\d)',t,re.I)
        if not m:raise ValueError('IORB effective rate not verified')
        effective=datetime.strptime(m[2],'%B %d, %Y').date(); rate=finite(m[1],'IORB')
        if not day<=effective<=day+timedelta(days=4) or not -5<=rate<=30 or effective in points:raise ValueError('IORB note inconsistent')
        points[effective]=rate
    out={}
    for i in range((end-start).days+1):
        d=start+timedelta(days=i); valid=[x for x in points if x<=d]
        if valid:out[d]=points[max(valid)]
    if not out:raise ValueError('IORB notes empty')
    return out


def parse_h41(raw,today):
    # Match only H.4.1 Table 1 weekly-average rows, not Wednesday snapshots.
    hits=[]
    for table in re.findall(r'<table\b[^>]*>.*?</table>',raw,re.I|re.S):
        s=plain(table)
        if 'Averages of daily figures' not in s or 'Week ended' not in s:continue
        m=re.search(r'Week ended\s+([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(20\d\d)',s,re.I)
        if not m:continue
        stamp=None
        for fmt in ('%b %d %Y','%B %d %Y'):
            try:stamp=datetime.strptime(' '.join(m.groups()),fmt).date();break
            except ValueError:pass
        if stamp is None or stamp.weekday()!=2 or not 0<=(today-stamp).days<=10:continue
        pairs={}
        for tr in re.findall(r'<tr\b[^>]*>(.*?)</tr>',table,re.I|re.S):
            cells=[plain(x) for x in re.findall(r'<t[dh]\b[^>]*>(.*?)</t[dh]>',tr,re.I|re.S)]
            if not cells:continue
            label=cells[0].strip().lower()
            k={'reserve balances with federal reserve banks':'WRESBAL','u.s. treasury, general account':'WTREGEN'}.get(label)
            if not k:continue
            values=re.findall(r'[+-]?\s*\d[\d,]*(?:\.\d+)?',' '.join(cells[1:]))
            if len(values)!=4:raise ValueError('H.4.1 weekly row width')
            v,wow,*_=map(lambda x:float(x.replace(' ','').replace(',','')),values)
            if v<=0 or v-wow<=0:raise ValueError('H.4.1 weekly balance')
            if k in pairs:raise ValueError('H.4.1 duplicate row')
            pairs[k]={stamp-timedelta(days=7):v-wow,stamp:v}
        if set(pairs)=={'WRESBAL','WTREGEN'}:hits.append(pairs)
    if not hits or any(x!=hits[0] for x in hits):raise ValueError('H.4.1 weekly table unverified')
    return hits[0]


def h41(today):
    return parse_h41(read(FED,{'www.federalreserve.gov'}),today)


def parse_rde(raw,today):
    t=plain(raw)
    matches=[]
    for m in re.finditer(r'\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d\d)\s+Update\b',t,re.I):
        stamp=datetime.strptime(' '.join(m.groups()),'%B %Y').date()
        if stamp>today or (today-stamp).days>65:continue
        section=t[m.end():m.end()+950]
        # Limit the extraction to the dated update, not the generic discussion.
        section=re.split(r'How to Interpret|The Federal Reserve conducts monetary policy|Methodology|Release Schedule',section,maxsplit=1,flags=re.I)[0]
        found=re.search(r'(?:estimate|estimates)\s+(?:suggests?|indicates?)\s+that\s+reserves\s+(?:remain|are|have become)\s+(abundant|ample|scarce)\b',section,re.I)
        if found:matches.append({'month':stamp.strftime('%Y-%m'),'regime':found[1].lower()})
    if not matches:raise ValueError('RDE dated assessment unverified')
    return max(matches,key=lambda x:x['month'])


def rde(today):
    return parse_rde(read(RDE,{'www.newyorkfed.org'}),today)


def parse_yahoo(raw,name,start,end,now):
    chart=json.loads(raw)['chart']
    if chart.get('error'):raise ValueError('price vendor error')
    result=chart['result']
    if len(result)!=1:raise ValueError('price vendor result width')
    q=result[0]; meta=q['meta']
    if meta.get('symbol')!=SYMBOLS[name] or meta.get('instrumentType')!='INDEX' or meta.get('currency')!='USD':raise ValueError('price index identity')
    tz=ZoneInfo(meta['exchangeTimezoneName'])
    if str(tz) not in ('America/New_York','America/Chicago'):raise ValueError('price market time zone')
    times=q['timestamp']; prices=q['indicators']['quote'][0]['close']
    if len(times)!=len(prices):raise ValueError('price data length')
    out={}; today=now.astimezone(tz).date()
    for ts,x in zip(times,prices):
        d=datetime.fromtimestamp(ts,tz).date()
        if not start<=d<=end or d>=today or x is None:continue
        if d in out:raise ValueError('price vendor duplicate day')
        out[d]=finite(x,name)
    if not out:raise ValueError('price vendor empty')
    return out


def yahoo(name,start,end):
    # A clearly labelled secondary price-index source, never ETF or intraday data.
    tz=ZoneInfo('America/New_York');now=datetime.now(tz)
    a=int(datetime.combine(start,datetime.min.time(),tz).timestamp())
    b=int(datetime.combine(end+timedelta(days=1),datetime.min.time(),tz).timestamp())
    url='https://query1.finance.yahoo.com/v8/finance/chart/'+urllib.parse.quote(SYMBOLS[name],safe='')+'?'+urllib.parse.urlencode({'period1':a,'period2':b,'interval':'1d','includePrePost':'false'})
    return parse_yahoo(read(url,{'query1.finance.yahoo.com'},timeout=10),name,start,end,now)


def recent_operations(data,today):
    out={}
    for k in REPO:
        values=data.get(k) or {}; days=sorted(values)[-20:]
        if len(days)<2 or not 0<=(today-days[-1]).days<=5:continue
        vals=[values[d] for d in days]
        out[k]={'date':days[-1].isoformat(),'previous':days[-2].isoformat(),'values':vals,'days':[d.isoformat() for d in days],'latest':vals[-1],'prior':vals[-2],'max':max(vals),'max_date':days[vals.index(max(vals))].isoformat()}
    return out


def liquidity_panel(context,assets,fx=None,preview=False):
    Image,Draw,Font,(regular,bold)=assets
    W,H=1200,2200
    ink='#142e47';blue='#246d9e';teal='#137c72';red='#a93d48';grey='#a1aebd';muted='#526579'
    im=Image.new('RGB',(W,H),'#edf3f7');d=Draw.Draw(im); y=20
    def t(x,y,s,n=30,col=ink,strong=False,anchor=None):
        f=Font.truetype(bold if strong else regular,n);s=str(s)
        b=d.textbbox((x,y),s,font=f,anchor=anchor)
        if b[0]<25 or b[2]>1175 or b[3]>H:raise ValueError('liquidity panel text overflow')
        d.text((x,y),s,font=f,fill=col,anchor=anchor)
    def box(y,h):d.rounded_rectangle((30,y,1170,y+h),radius=20,fill='white',outline='#dce5ed',width=2)
    def note(y,title,body):
        f=Font.truetype(regular,29);lines=[];line=''
        for ch in body:
            if line and d.textlength(line+ch,font=f)>1060:lines.append(line.rstrip());line=''
            line+=ch
        if line:lines.append(line)
        h=80+len(lines)*42;box(y,h);t(56,y+13,title,33,blue,True)
        for i,line in enumerate(lines):t(56,y+61+i*42,line,29)
        return y+h+16
    rr=context.get('rde');w=context.get('weekly');f=context.get('funding');ops=context.get('operations') or {}
    # Dated research assessment, not an official dollar-valued floor.
    if rr:
        label={'abundant':'풍부','ample':'충분','scarce':'부족'}[rr['regime']]
        box(y,135);t(56,y+13,'은행 준비금 상태 | 뉴욕 연은 연구 추정',32,ink,True)
        t(56,y+63,rr['month']+' '+label,42,teal if rr['regime']!='scarce' else red,True)
        t(1135,y+80,'고정 하한선 아님',26,muted,False,'ra');y+=151
    else:y=note(y,'준비금 상태 미확인','뉴욕 연은의 날짜가 확인된 준비금 수요 탄력성(RDE) 평가를 확보하지 못했습니다. 임의 하한선을 적용하지 않습니다.')
    if w:
        box(y,375);t(56,y+13,'실제 준비금과 TGA | 주간 평균',34,ink,True)
        t(56,y+58,w['previous']+' → '+w['date'],26,muted)
        changes=[(w[k][1]-w[k][0])/100 for k in ('res','tga')];scale=max(1,*map(abs,changes))
        for i,(k,label,delta) in enumerate(zip(('res','tga'),('은행 준비금','재무부 일반계정'),changes)):
            yy=y+102+i*105;a,b=w[k]
            col=teal if (delta>=0)==(k=='res') else red
            t(56,yy,label,27,ink,True);t(1135,yy,f'{a/1e6:.3f} → {b/1e6:.3f}조달러',29,ink,True,'ra')
            x=620;end=x+delta/scale*285
            d.line((x,yy+61,x,yy+94),fill=grey,width=2)
            if delta:d.rectangle((min(x,end),yy+66,max(x,end),yy+87),fill=col)
            t(1135,yy+57,f'{delta:+,.1f}억달러',28,col,True,'ra')
            if fx:t(56,yy+33,f'현재 약 {b*fx/1e6:,.0f}조원 / 변화 {(b-a)*fx/1e6:+,.1f}조원',22,muted)
        if context.get('rmp') is not None:t(56,y+333,f"이번 RMP 계획/현재 준비금 {context['rmp']/w['res'][-1]*100:.2f}% | 규모 비교일 뿐 순유동성 아님",24,muted)
        y+=391
    else:y=note(y,'실제 준비금·TGA 미확인','동일 기준 주간 평균이 확인되지 않았습니다. 매입 계획액으로 준비금 변화를 추정하지 않습니다.')
    if f:
        gaps=f['gaps'];dates=f.get('days') or []
        box(y,250);t(56,y+13,'단기 조달 압력 | SOFR - IORB',33,ink,True)
        t(56,y+57,f"{f['date']}  {f['sofr']:.2f}% - {f['iorb']:.2f}%",28,muted)
        t(1135,y+54,f'{gaps[-1]:+.1f}bp',39,teal if gaps[-1]<=0 else red,True,'ra')
        zero=y+169;scale=max(1,*map(abs,gaps));d.line((88,zero,1110,zero),fill=grey,width=2)
        for i,v in enumerate(gaps):
            x=150+900*i/max(1,len(gaps)-1);yy=zero-v/scale*45
            d.rectangle((x-23,min(yy,zero),x+23,max(yy,zero)+1),fill=red if v>0 else teal)
            t(x,y+99 if v>=0 else y+183,f'{v:+.1f}',22,ink,True,'ma')
            if len(dates)==len(gaps):t(x,y+219,dates[i][5:],20,muted,False,'ma')
        y+=266
    else:y=note(y,'단기 조달 압력 미확인','SOFR과 준비금 이자(IORB)의 같은 날짜 자료가 부족합니다.')
    if ops:
        box(y,235);t(56,y+13,'연준 익일물 RP·역RP | 실제 거래액',33,ink,True)
        t(56,y+55,'최근 최대 20개 관측일 중 최고 → 최신 · 억달러',24,muted)
        for i,(k,label) in enumerate(zip(REPO,('RP 자금 공급','역RP 자금 흡수'))):
            v=ops.get(k);yy=y+94+i*65
            t(56,yy,label,26,ink,True)
            if v:
                t(1135,yy,f"{v['max']*10:,.2f} → {v['latest']*10:,.2f}  ({v['date'][5:]})",27,ink,True,'ra')
                d.rectangle((56,yy+35,650,yy+50),fill='#e3e9ef')
                if v['max']>0:d.rectangle((56,yy+35,56+594*v['latest']/v['max'],yy+50),fill=blue)
            else:t(1135,yy,'최신 자료 미확인',25,muted,False,'ra')
        y+=251
    else:y=note(y,'RP·역RP 거래 미확인','최근 익일물 실제 거래액을 확인하지 못했습니다. 미확인 거래액을 0으로 처리하지 않습니다.')
    y=note(y,'증시에 미치는 의미','RMP는 신규 준비금 보충, 재투자는 원금 대체입니다. TGA가 줄어도 준비금이 늘 수 있습니다. 준비금 개선과 조달금리 압력 하락이 함께 나타나면 증시 하방 완충 요인. 금리 인상·물가·실적 악화가 상쇄할 수 있습니다. 2027년 금리 인하·RMP 확대는 아직 확정되지 않았습니다.')
    basis='H.4.1 주간 평균, 뉴욕 연은 RDE 연구, SOFR-IORB, FRED RP·역RP 실제 거래. '
    if preview:basis+='검증용: 웹 확인 수치 수동 입력, 자동 조회·발송 미검증. '
    basis+='RP는 총 익일물 거래액이며 특정 시설의 사용액으로 단정하지 않습니다. '
    if fx:basis+='원화: '+context.get('fx_basis','보고서 적용 환율')
    else:basis+='원화 환산 미확인.'
    y=note(y,'출처와 기준',basis)
    if y>H:raise ValueError('liquidity panel exceeds canvas')
    return im.crop((0,0,W,y))


def self_test():
    d=date(2026,12,13);a=date(2026,12,1);b=date(2026,12,12)
    t='<table><tr><td>Series ID</td><td>SP500</td></tr><tr><td>DATE</td><td>VALUE</td></tr><tr><td>2026-12-10</td><td>7,046.57</td></tr><tr><td>2026-12-11</td><td>7066.17</td></tr></table>'
    assert parse_fred_table(t,'SP500',a,b)=={date(2026,12,10):7046.57,date(2026,12,11):7066.17}
    try:parse_fred_table(t,'NASDAQ100',a,b)
    except ValueError:pass
    else:raise AssertionError('wrong FRED series accepted')
    # Transcribed official H.4.1 cells: weekly averages and Wednesday levels differ.
    h='<table><tr><th>Averages of daily figures</th><th>Week ended Dec 9, 2026</th></tr><tr><td>U.S. Treasury, General Account</td><td>867,519</td><td>-</td><td>95,181</td><td>+8,573</td><td>823,025</td></tr><tr><td>Reserve balances with Federal Reserve Banks</td><td>2,992,295</td><td>+86,873</td><td>+60,183</td><td>3,042,910</td></tr></table>'
    vals=parse_h41(h,d);assert vals['WRESBAL'][date(2026,12,2)]==2905422 and vals['WTREGEN'][date(2026,12,2)]==962700
    assert vals['WRESBAL'][date(2026,12,9)]==2992295
    try:parse_h41(h,date(2026,12,25))
    except ValueError:pass
    else:raise AssertionError('stale H.4.1 accepted')
    assert parse_rde('November 2026 Update The estimate suggests that reserves remain abundant. The Federal Reserve conducts monetary policy',d)['regime']=='abundant'
    try:parse_rde('Reserve estimates suggest that reserves are scarce.',d)
    except ValueError:pass
    else:raise AssertionError('undated RDE accepted')
    j=json.dumps({'refRates':[{'type':'SOFR','effectiveDate':'2026-12-10','percentRate':4.15}]})
    assert parse_ny_rates(j,'SOFR',a,b)[date(2026,12,10)]==4.15
    tz=ZoneInfo('America/New_York'); now=datetime(2026,12,13,10,tzinfo=tz)
    def ts(day):return int(datetime.combine(day,datetime.min.time(),tz).timestamp())
    obj={'chart':{'error':None,'result':[{'meta':{'symbol':'^GSPC','instrumentType':'INDEX','currency':'USD','exchangeTimezoneName':'America/New_York'},'timestamp':[ts(date(2026,12,11)),ts(date(2026,12,13))],'indicators':{'quote':[{'close':[7066.17,9999]}]}}]}}
    assert parse_yahoo(json.dumps(obj),'SP500',a,d,now)=={date(2026,12,11):7066.17}
    obj['chart']['result'][0]['meta']['symbol']='SPY'
    try:parse_yahoo(json.dumps(obj),'SP500',a,d,now)
    except ValueError:pass
    else:raise AssertionError('ETF accepted as price index')
    assert not recent_operations({'RPONTTLD':{date(2026,12,1):34.01,date(2026,12,2):2.604}},d)
    assert recent_operations({'RPONTTLD':{date(2026,12,10):1.,date(2026,12,11):0.}},d)['RPONTTLD']['latest']==0
    from unittest.mock import patch
    import sys
    fake_cal='<a href="/newsevents/pressreleases/monetary20261028a1.htm">Implementation Note</a><a href="/newsevents/pressreleases/monetary20261209a1.htm">Implementation Note</a>'
    def fixture_read(u,*args,**kwargs):
        if u.endswith('fomccalendars.htm'):return fake_cal
        if u.endswith('recentpostings.htm'):return '<a href="/newsevents/pressreleases/monetary20261209a.htm">Decision</a>'
        if '20261028a1' in u:return 'interest rate paid on reserve balances at 3.90 percent, effective October 29, 2026.'
        if '20261209a1' in u:return 'interest rate paid on reserve balances to 4.15 percent, effective December 10, 2026.'
        raise AssertionError('unexpected source')
    with patch.object(sys.modules[__name__],'read',side_effect=fixture_read):
        rr=iorb_notes(date(2026,12,1),d)
        assert rr[date(2026,12,9)]==3.9 and rr[date(2026,12,10)]==4.15
    print('rmp_liquidity_source_tests=passed',flush=True)

if __name__=='__main__':self_test()
