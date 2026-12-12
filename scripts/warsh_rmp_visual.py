"""NY Fed monthly RMP plans; independent of the existing H.4.1 delivery ledger."""
import hashlib
import html
import io
import json
import re
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

URL = 'https://www.newyorkfed.org/markets/domestic-market-operations/monetary-policy-implementation/treasury-securities/treasury-securities-operational-details'
FAQ = 'https://www.newyorkfed.org/markets/reserve-management-reinvestment-purchases-faq'
KIND = 'rmp_monthly'
FIRST = '2026-12-14'  # approved catch-up start; no historical replay
N = r'\$\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(billion|million)'
D = r'(\d{1,2}\s*/\s*\d{1,2}\s*/\s*(?:20\d{2}|\d{2}))(?!\d)'
SOURCE_FORMAT_VERSION = 2


def plain(s):
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', s)).split())


def mn(match):
    v = Decimal(match[1].replace(',', '')) * (1000 if match[2].lower() == 'billion' else 1)
    if v < 0 or v > 1000000 or v != v.to_integral_value():
        raise ValueError('RMP amount or precision unverified')
    return int(v)


def month(d):
    return d.year * 12 + d.month


def period_date(s):
    m, d, y = re.sub(r'\s+', '', s).split('/')
    return date(int(y) + (2000 if len(y) == 2 else 0), int(m), int(d))


def parse(raw):
    rows = {}
    tables = re.findall(r'<table\b[^>]*>.*?</table>', raw, re.I|re.S)
    targets = [t for t in tables if 'planned operation amount' in plain(t).lower() and 'period' in plain(t).lower()]
    if len(targets) != 1:
        raise ValueError('NY Fed monthly plan table not uniquely verified')
    for tr in re.findall(r'<tr\b[^>]*>(.*?)</tr>', targets[0], re.I|re.S):
        cells = [plain(re.sub(r'<sup\b[^>]*>.*?</sup>', '', x, flags=re.I|re.S)) for x in re.findall(r'<t[dh]\b[^>]*>(.*?)</t[dh]>', tr, re.I|re.S)]
        if len(cells) < 2:
            continue
        cell = cells[0]
        first = re.match(D, cell)
        if first and period_date(first[1]) < date(2025,12,12):
            continue
        m = re.fullmatch(D+r'\s*(?:[-‐‑‒–—−]|to|through)\s*'+D+r'\s*[*†‡]*', cell, re.I)
        if not m:
            if re.search(D, cell) or re.search(r'\d{1,2}\s*/\s*\d{1,2}', cell) or 'reserve management purchases' in cells[1].lower():
                raise ValueError('NY Fed period format changed: '+cell[:120])
            continue
        a,b = (period_date(x) for x in m.groups())
        if a < date(2025,12,12):
            continue
        if not 22 <= (b-a).days <= 40 or month(b) != month(a)+1:
            raise ValueError('NY Fed monthly period invalid: '+cell[:120])
        desc = cells[1]
        rein = re.search(N+r'\s+in\s+reinvestment purchases',desc,re.I)
        rein_zero = re.search(r'\bno reinvestment purchases\b',desc,re.I)
        rmp = re.search(N+r'\s+in\s+reserve management purchases',desc,re.I)
        zero = re.search(r'\bno reserve management purchases\b',desc,re.I)
        if bool(rein) == bool(rein_zero) or bool(rmp) == bool(zero):
            raise ValueError('NY Fed RMP/reinvestment split incomplete: '+a.isoformat())
        key = a.isoformat()
        row = {'start':key,'end':b.isoformat(),'rmp':mn(rmp) if rmp else 0,'reinvest':mn(rein) if rein else 0}
        if key in rows and rows[key] != row:
            raise ValueError('conflicting NY Fed monthly rows')
        rows[key] = row
    out = sorted(rows.values(),key=lambda r:r['start'])
    if len(out) < 2:
        raise ValueError('NY Fed comparable periods missing')
    for a,b in zip(out,out[1:]):
        if not 1 <= (date.fromisoformat(b['start'])-date.fromisoformat(a['end'])).days <= 4:
            raise ValueError('NY Fed plan history gap or overlap: '+a['end']+' -> '+b['start'])
    return out

def fetch():
    q=urllib.request.Request(URL,headers={'User-Agent':'Mozilla/5.0 (compatible; KHS RMP watch/1.0)','Cache-Control':'no-cache','Accept':'text/html'})
    with urllib.request.urlopen(q,timeout=18) as r:
        u=urllib.parse.urlsplit(r.geturl())
        if u.scheme!='https' or u.hostname!='www.newyorkfed.org' or u.path.rstrip('/')!=urllib.parse.urlsplit(URL).path:
            raise ValueError('unexpected NY Fed redirect')
        raw=r.read(8_000_001)
    if not raw or len(raw)>8_000_000:
        raise ValueError('NY Fed source length invalid')
    return parse(raw.decode('utf-8','replace'))


def key(row):
    return ':'.join(str(row[k]) for k in ('start','end','rmp','reinvest'))


def decision(rows,journal,today):
    cur=rows[-1]; start=date.fromisoformat(cur['start']); end=date.fromisoformat(cur['end'])
    if cur['start'] < FIRST or start > today+timedelta(days=10) or end < today:
        raise RuntimeError('NY Fed latest plan unverified or stale; not a zero plan')
    sent=journal['sent']; pending=journal['pending']; event=key(cur)
    if pending:
        raise RuntimeError('RMP delivery uncertain; resend held')
    if any(k.split(':')[0]>cur['start'] for k in sent):
        raise RuntimeError('NY Fed source regressed behind confirmed period')
    for k,v in sent.items():
        if v.get('photo_verified') is not True or v.get('recipient_verified') is not True or type(v.get('message_id')) is not int or v['message_id']<=0:
            raise RuntimeError('RMP previous receipt invalid')
    if event in sent:
        return None
    prior_keys=[k for k in sent if k.startswith(cur['start']+':')]
    if prior_keys:
        previous=max(prior_keys,key=lambda k:sent[k].get('confirmed_at',''))
        a,b,r,i=previous.split(':')
        return event,{'start':a,'end':b,'rmp':int(r),'reinvest':int(i)},'같은 기간 정정'
    return event,rows[-2],'신규 월간 계획'


def verdict(old,cur):
    a,b=old['rmp'],cur['rmp']
    return 'RMP 재개' if a==0<b else 'RMP 중단' if a>0==b else 'RMP 확대' if b>a else 'RMP 축소' if b<a else 'RMP 규모 유지'


def amount(n):
    return f'{Decimal(n)/100:,.2f}'.rstrip('0').rstrip('.') if n%100 else f'{n//100:,}'


def render(rows,old,stage,fx=None,fx_note='환율 미확인',preview=False,assets=None):
    if assets is None:
        from warsh_visual_reports import dependencies
        assets=dependencies()
    Image,ImageDraw,ImageFont,(regular,bold)=assets
    W=1200; H=3000
    ink='#142e47'; blue='#246d9e'; teal='#137c72'; grey='#a1aebd'; muted='#526579'; red='#a93d48'
    im=Image.new('RGB',(W,H),'#edf3f7'); d=ImageDraw.Draw(im)
    def text(x,y,s,n=33,c=ink,b=False,anchor=None):
        f=ImageFont.truetype(bold if b else regular,n); s=str(s)
        box=d.textbbox((x,y),s,font=f,anchor=anchor)
        if box[0]<0 or box[2]>W or box[3]>H:raise ValueError('RMP PNG text overflow')
        d.text((x,y),s,font=f,fill=c,anchor=anchor)
    def panel(y,h):d.rounded_rectangle((30,y,1170,y+h),radius=20,fill='white',outline='#dce5ed',width=2)
    def note(y,title,body):
        f=ImageFont.truetype(regular,30); lines=[]; line=''
        for ch in body:
            if line and d.textlength(line+ch,font=f)>1060:lines.append(line.rstrip());line=''
            line+=ch
        if line:lines.append(line.rstrip())
        h=74+len(lines)*43;panel(y,h);text(56,y+12,title,34,blue,True)
        for j,s in enumerate(lines):text(56,y+60+j*43,s,30)
        return y+h+16
    cur=rows[-1]; a,b=old['rmp'],cur['rmp']; delta=b-a; total=b+cur['reinvest']; oldtotal=a+old['reinvest']
    d.rectangle((0,0,W,152),fill=ink);text(38,17,'Warsh | 연준 지급준비금 관리 매입',27,'#b9d7ed',True);text(38,52,'RMP 월간 매입 계획',48,'white',True)
    text(1160,119,f'{cur["start"]} ~ {cur["end"]} (미국 현지일)',26,'white',False,'ra')
    if preview:text(1160,20,'검증용 | 최신 공식표 미확인',27,'#f1cb91',True,'ra')
    y=170;panel(y,240);text(55,y+15,verdict(old,cur)+' | '+stage,36,teal if delta>=0 else red,True)
    text(56,y+67,f'{amount(a)} → {amount(b)}억달러',57,ink,True)
    text(1135,y+81,f'{"+" if delta>0 else "-" if delta<0 else ""}{amount(abs(delta))}억',40,teal if delta>=0 else red,True,'ra')
    paused=0
    for r in reversed(rows[:-1]):
        if r['rmp']!=0:break
        paused+=1
    msg=f'{paused}개 기간 중단 후 재개 | 실제 결제 전 계획' if a==0<b and paused and stage!='같은 기간 정정' else '신규 매입 계획 (실제 체결·결제 금액 아님)'
    text(56,y+146,msg,29,muted)
    if fx:text(56,y+188,f'현재 RMP 약 {b*fx/1_000_000:,.2f}조원',30,teal,True)
    else:text(56,y+188,'원화 환산 미확인',28,muted)
    y+=256
    hist=rows[-13:]; h=91+len(hist)*42+15;panel(y,h);text(56,y+14,'월별 RMP 계획 추이 | 억달러',34,ink,True);text(56,y+56,'매입 기간 시작월 · 0도 명시된 값만 표시',25,muted)
    scale=max([r['rmp'] for r in hist]+[1]); bars=0
    for i,r in enumerate(hist):
        yy=y+94+i*42; col=teal if i==len(hist)-1 else blue; v=r['rmp'];text(56,yy,r['start'][:7],28,ink,i==len(hist)-1)
        d.line((272,yy+7,272,yy+34),fill=grey,width=2)
        if v:d.rounded_rectangle((272,yy+7,272+int(v/scale*750),yy+33),radius=6,fill=col)
        else:d.ellipse((267,yy+17,277,yy+27),fill=grey)
        text(1135,yy,amount(v),30,col,True,'ra');bars+=1
    y+=h+16
    panel(y,365);text(56,y+13,'전체 재정증권 매입 | 신규 vs 재투자',34,ink,True)
    max_total=max(oldtotal,total,1)
    for j,(r,label) in enumerate(((old,'비교 기준'),(cur,'이번 계획'))):
        yy=y+65+j*85; val=r['rmp']+r['reinvest'];text(56,yy,label,27,muted);text(1135,yy,amount(val)+'억달러',34,ink,True,'ra')
        x=56
        for n,col in ((r['rmp'],teal),(r['reinvest'],grey)):
            w=int(n/max_total*1080)
            if w:d.rectangle((x,yy+38,x+w,yy+63),fill=col)
            x+=w
    text(56,y+240,'RMP '+amount(a)+' → '+amount(b)+'억',27,teal,True)
    text(485,y+240,'재투자 '+amount(old['reinvest'])+' → '+amount(cur['reinvest'])+'억',27,muted,True)
    change=total-oldtotal; change_pct=f' ({change/oldtotal*100:+.1f}%)' if oldtotal else ''
    text(56,y+279,f'합계 {"+" if change>0 else "-" if change<0 else ""}{amount(abs(change))}억달러'+change_pct,30,teal if change>=0 else red,True)
    if fx:text(56,y+322,f'전체 약 {oldtotal*fx/1_000_000:,.2f} → {total*fx/1_000_000:,.2f}조원',27,muted)
    y+=381
    fxtext=(f'RMP {amount(b)}억달러(약 {b*fx/1_000_000:,.2f}조원), 재투자 {amount(cur["reinvest"])}억달러(약 {cur["reinvest"]*fx/1_000_000:,.2f}조원), 전체 약 {total*fx/1_000_000:,.2f}조원. ' if fx else '원화 환산 미확인. ')
    y=note(y,'쉽게 보면',fxtext+'RMP는 준비금 보충, 재투자는 상환액 대체입니다. 단기 자금시장 압력 완화에 도움이 될 수 있지만 금리 인하·양적완화와 같지 않습니다.')
    y=note(y,'경제·증시 영향','준비금 부족 위험이 낮아지면 단기 조달비용과 시장 변동성에 완충 효과가 있을 수 있습니다. 다만 은행 준비금·재무부 계정 변화 및 금리·실적에 따라 실제 효과가 달라지며 주가 상승을 보장하지 않습니다.')
    y=note(y,'다음 확인','실제 매입·결제, 연준 H.4.1 준비금, 재무부 일반계정(TGA), 환매조건부채권 금리와 SOFR(담보부 익일물 조달금리), 주식 변동성. 동시 움직임만으로 인과관계를 단정하지 않습니다.')
    y=note(y,'자료 기준',('검증용 미리보기: 과거 공식표·최신 복수 보도, 신규 공식표 미확인. 실제 발송 금지. ' if preview else '뉴욕 연은 공식 월간 계획표. 계획액은 실제 순유동성과 다를 수 있음. ')+fx_note)
    if y>H or bars!=len(hist):raise ValueError('RMP chart quality failed')
    im=im.crop((0,0,W,y)); out=io.BytesIO();im.save(out,'PNG',optimize=True);data=out.getvalue()
    with Image.open(io.BytesIO(data)) as q:
        q.load()
        if q.format!='PNG' or q.width!=W or q.height+W>10000 or len(data)>9_500_000:raise ValueError('RMP PNG invalid')
    return data


def run(base):
    import warsh_visual_reports as visual
    self_test()
    rows=fetch(); today=datetime.now(ZoneInfo('America/New_York')).date()
    print(json.dumps({'rmp_official_table':'parsed','format_version':SOURCE_FORMAT_VERSION,
                      'history_points':len(rows),'latest_period':rows[-1],
                      'prior_period':rows[-2]},ensure_ascii=False),flush=True)
    topics=visual.TOPICS; renderer=visual.render
    try:
        visual.TOPICS=topics|{KIND}
        _,j=visual.remote(KIND); choice=decision(rows,j,today)
        if not choice:
            print(json.dumps({'rmp_monthly':'no_new_verified_plan','period':rows[-1]['start']}),flush=True);return
        event,old,stage=choice; cur=rows[-1]
        fx=None; fx_note='환율 미확인 — 임의 환산 안 함'
        try:
            from fx_api import daily_krw
            q=daily_krw('USD');fx=q.rate;fx_note=q.basis
        except Exception:pass
        png=render(rows,old,stage,fx,fx_note)
        print(json.dumps({'rmp_png_checked':True,'period':cur['start'],'rmp_mn':cur['rmp'],'reinvest_mn':cur['reinvest'],'history_points':len(rows[-13:]),'sha256':hashlib.sha256(png).hexdigest()},ensure_ascii=False),flush=True)
        visual.render=lambda *a,**k:png
        text=f'[Warsh RMP 월간 매입] {verdict(old,cur)} · {stage}\n<a href="{URL}">뉴욕 연은 월간 계획</a> · <a href="{FAQ}">매입 설명</a>'
        r=visual.deliver(KIND,event,text,base.TOKEN,base.CHAT,base.BOT)
        if r.get('photo_verified') is not True or r.get('recipient_verified') is not True:raise RuntimeError('RMP receipt unverified')
    finally:
        visual.TOPICS=topics;visual.render=renderer


def self_test():
    def table(rows):
        return '<table><tr><th>Period</th><th>Planned Operation Amount</th></tr>'+''.join('<tr><td>'+a+'</td><td>The Desk plans to conduct approximately $'+i+' billion in reinvestment purchases and '+r+' over the noted monthly period.</td></tr>' for a,i,r in rows)+'</table>'
    fixture=table([('11/16/2026 - 12/11/2026','14.0','no reserve management purchases'),('12/14/2026 - 1/14/2027','12.4','an additional approximately $10 billion in reserve management purchases')])
    rows=parse(fixture);assert rows[-1]['rmp']==10000 and rows[-1]['reinvest']==12400 and rows[0]['rmp']==0
    assert parse(fixture.replace('12/14/2026 - 1/14/2027','12/14/26 – 1/14/27<sup>1</sup>'))==rows
    assert parse(fixture.replace('12/14/2026 - 1/14/2027','12 / 14 / 2026 through 1/14/27*'))==rows
    assert parse(fixture.replace('11/16/2026 - 12/11/2026','11/16/2026 − 12/11/26'))==rows
    assert parse(fixture.replace('</table>','<tr><td>11/17/2025 - 12/11/25 (older)</td><td>No operations</td></tr></table>'))==rows
    explicit_zero=fixture.replace('$12.4 billion in reinvestment purchases','no reinvestment purchases')
    assert parse(explicit_zero)[-1]['reinvest']==0
    try:parse(fixture.replace('12/14/2026 - 1/14/2027','12/14/2026 ?? 1/14/2027'))
    except ValueError:pass
    else:raise AssertionError('unverified current period accepted')
    day=date(2026,12,12);j={'sent':{},'pending':{}}
    event,old,stage=decision(rows,j,day);assert verdict(old,rows[-1])=='RMP 재개'
    j['sent'][event]={'photo_verified':True,'recipient_verified':True,'message_id':1,'confirmed_at':'2026-12-12'}
    assert decision(rows,j,day) is None
    revised=[rows[0],{**rows[-1],'rmp':11000}];assert decision(revised,j,day)[2]=='같은 기간 정정'
    j['pending'][key(revised[-1])]={}
    for fn in (lambda:decision(rows,j,day),lambda:decision(rows,{'sent':{},'pending':{}},date(2027,1,16)),lambda:parse(fixture.replace('no reserve management purchases','reserve purchases unknown'))):
        try:fn()
        except (ValueError,RuntimeError):pass
        else:raise AssertionError('RMP fail-closed regression')
    print('rmp_regression=passed: split,zero,mixed-year,footnote,separator,old-archive,rollover,restart,dedup,revision,pending,stale,missing',flush=True)
