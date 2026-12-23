"""PJM auction results: body-first extraction and scoped, source-backed PNGs."""
from __future__ import annotations
import io, math, re, shutil, subprocess, urllib.request
from urllib.parse import urlparse
from PIL import Image, ImageDraw, ImageFont

CURRENT = 'https://insidelines.pjm.com/pjm-capacity-auction-underscores-urgent-need-for-new-electricity-supply/'
REPORT_BASE = 'https://www.pjm.com/-/media/DotCom/markets-ops/rpm/rpm-auction-info/'
REPORT = REPORT_BASE+'2029-2030/2029-2030-bra-results-report.pdf'
PREV_REPORT = REPORT_BASE+'2028-2029/2028-2029-bra-results-report.pdf'
N = r'([0-9][0-9,]*(?:\.[0-9]+)?)'

# Source-verified historical comparison (Dec 22 report pp. 3–5, July 14 report p. 3).
# Apply only to this dated release and only if ALL overlapping live body facts agree.
VERIFIED = dict(gap_mw=16313.3, prior_gap_mw=6831.3, older_gap_mw=6516,
    offered_mw=133533.5, prior_offered_mw=139594.6, cleared_mw=131466.2,
    prior_cleared_mw=138317.8, frr_mw=10932.9, total_mw=142399.1,
    prior_total_mw=149181.6, new_mw=1343.7, prior_new_mw=524.7,
    target_irm=20.4, rpm_irm=7.1, rto_irm=8.0, prior_target_irm=20.0,
    prior_rpm_irm=14.4, price=337.83, prior_price=325.0,
    auction_value_bn=16.2, prior_auction_value_bn=16.4,
    peak_mw=171916, peak_change_mw=5963, peak_change_approx=False,
    detail_report=REPORT, prior_report=PREV_REPORT, precision='official_reports_2026_12_22')


def num(m, i=1):
    return float(m.group(i).replace(',','')) if m else None


def parse(a):
    title=a['title'].lower(); s=' '.join(a['text'].replace('’',"'").replace('–','-').split())
    if 'capacity auction' not in title or not re.search(r'announced the results|auction (?:cleared|secured|procured)|results of its',s,re.I): return None
    p=re.search(r'\b(20\d\d)/(20\d\d|\d\d)\s+(?:Base Residual Auction|Delivery Year)',s,re.I)
    # Never read the headline/subheadline rounded gap. Require a body assertion.
    matches=[num(m) for m in re.finditer(r'\b(?:is|was|fell)\s+'+N+r'\s*MW(?:\s+UCAP)?\s+short of\s+(?:the\s+|PJM.s\s+)?Reliability Requirement',s,re.I)]
    matches += [num(m) for m in re.finditer(r'\bshort of\s+(?:PJM.s\s+|the\s+)?reliability requirement by\s+'+N+r'\s*MW',s,re.I)]
    if not p or not matches or max(matches)-min(matches)>1 or not 0<=max(matches)<100000: return None
    y=int(p.group(1)); yy=p.group(2); period=p.group(1)+'/'+(yy if len(yy)==4 else p.group(1)[:2]+yy)
    if period!=f'{y}/{y+1}': return None
    f=dict(topic='auction',period=period,stage='용량시장 신뢰도 기준 미달',gap_mw=max(matches),precision='official_release')
    def one(key,pattern):
        v=num(re.search(pattern,s,re.I))
        if v is not None and math.isfinite(v) and v>=0:f[key]=v
    one('prior_gap_mw',r'shortfall of approximately\s+'+N+r'\s*MW in the previous capacity auction')
    m=re.search(r'shortfalls for the previous two auctions were approximately\s+'+N+r'\s*MW\s*\('+str(y-1)+'/'+str(y)+r' Delivery Year\) and\s+'+N+r'\s*MW\s*\('+str(y-2)+'/'+str(y-1)+r' Delivery Year\)',s,re.I)
    if m:f.update(prior_gap_mw=num(m),older_gap_mw=num(m,2))
    if 'prior_gap_mw' in f:f['prior_period']=f'{y-1}/{y}';f['prior_gap_approx']=True
    if 'older_gap_mw' in f:f['older_period']=f'{y-2}/{y-1}';f['older_gap_approx']=True
    one('peak_mw',r'forecasted peak load for the '+re.escape(period)+r' Delivery Year is\s+'+N+r'\s*MW')
    one('peak_change_mw',r'approximately\s+'+N+r'\s*MW higher than the forecast used')
    if 'peak_change_mw' in f:f['peak_change_approx']=True
    one('cleared_mw',r'which secured\s+'+N+r'\s*MW of unforced capacity')
    one('frr_mw',r'Fixed Resource Requirement\s*\(FRR\) committed\s+'+N+r'\s*MW UCAP')
    one('total_mw',r'total procured capacity in the RTO.{0,220}?is\s+'+N+r'\s*MW UCAP')
    one('new_mw',r'auction cleared\s+'+N+r'\s*MW UCAP of new generation')
    one('price',r'cleared at the federally approved price cap of\s*\$'+N+r'/MW-day')
    m=re.search(r'target Installed Reserve Margin was\s+'+N+r'%, compared with the actual margin of\s+'+N+r'% for RPM or\s+'+N+r'% for the total RTO',s,re.I)
    if m:f.update(target_irm=num(m),rpm_irm=num(m,2),rto_irm=num(m,3))
    m=re.search(r'decreased by\s+'+N+r'\s*MW UCAP from\s+'+N+r'\s*MW in the '+str(y-1)+'/'+str(y)+r' BRA to\s+'+N+r'\s*MW in the '+re.escape(period)+r' BRA',s,re.I)
    if m and abs(num(m,2)-num(m,3)-num(m))<=1:f.update(prior_offered_mw=num(m,2),offered_mw=num(m,3))
    if re.search(r'developing an Interim Resource Adequacy Framework.{0,300}?non-firm transmission service',s,re.I) and re.search(r'disconnect from the grid before.{0,100}?residential customers',s,re.I):
        f['nonfirm_proposal']=True
    if re.search(r'propos(?:ed|ing)\s+(?:a\s+)?(?:Reliability )?Backstop (?:Procurement|auction).{0,100}?March',s,re.I):f['backstop_march_proposal']=True
    if re.search(r'normal conditions',s,re.I):f['normal_conditions_expected']=True
    # Check the full, live release before attaching the separately inspected PDF values.
    checks=dict(gap_mw=16313,cleared_mw=131466,frr_mw=10933,total_mw=142399,
                offered_mw=133534,prior_offered_mw=139595,peak_mw=171916,
                new_mw=1344,target_irm=20.4,rpm_irm=7.1,rto_irm=8.0,price=337.83)
    if a['url']==CURRENT and a['date']=='2026-12-22' and all(k in f and abs(f[k]-v)<0.01 for k,v in checks.items()):
        f.update(VERIFIED);f.update(prior_period='2028/2029',older_period='2027/2028',prior_gap_approx=False,older_gap_approx=False)
    if all(k in f for k in ('cleared_mw','frr_mw','total_mw')) and abs(f['cleared_mw']+f['frr_mw']-f['total_mw'])>1.1:raise ValueError('PJM capacity totals mismatch')
    if all(k in f for k in ('offered_mw','cleared_mw')) and f['cleared_mw']>f['offered_mw']:raise ValueError('PJM offered/cleared mismatch')
    return f


def refine_from_pdf(f, raw_text):
    """Validate the dated delivery period and cross-check exact report totals."""
    s=' '.join(raw_text.split());period=f['period']
    if period+' Base Residual Auction Report' not in s:raise ValueError('wrong report period')
    m=re.search(r'(?:is|of)\s+'+N+r'\s*MW UCAP or\s+'+N+r'\s*MW UCAP below the RTO Reliability Requirement',s,re.I)
    if not m:raise ValueError('report summary not parsed')
    total,gap=num(m),num(m,2)
    if abs(gap-f['gap_mw'])>1.0 or ('total_mw' in f and abs(total-f['total_mw'])>1.0):raise ValueError('report/release conflict')
    out={**f,'gap_mw':gap,'total_mw':total,'detail_report':report_url(period),'precision':'official_report'}
    p=re.search(r'prior BRA\s*\('+N+r'\s*MW UCAP\) to this BRA\s*\('+N+r'\s*MW UCAP\)',s,re.I)
    if p and abs(num(p,2)-gap)<=.01:
        y=int(period[:4]);out.update(prior_gap_mw=num(p),prior_gap_approx=False,prior_period=f'{y-1}/{y}')
    m=re.search(r'cleared\s+'+N+r'\s*MW of Unforced Capacity',s,re.I)
    if m:
        v=num(m)
        if 'cleared_mw' in f and abs(v-f['cleared_mw'])>1:raise ValueError('report cleared conflict')
        out['cleared_mw']=v
    m=re.search(r'Fixed Resource Requirement\s*\(FRR\) committed\s+'+N+r'\s*MW UCAP',s,re.I)
    if m:
        v=num(m)
        if 'frr_mw' in f and abs(v-f['frr_mw'])>1:raise ValueError('report FRR conflict')
        out['frr_mw']=v
    if all(k in out for k in ('cleared_mw','frr_mw','total_mw')) and abs(out['cleared_mw']+out['frr_mw']-total)>.11:raise ValueError('report totals mismatch')
    return out


def report_url(period):
    if not re.fullmatch(r'20\d\d/20\d\d',period):raise ValueError('invalid report period')
    slug=period.replace('/','-');return REPORT_BASE+slug+'/'+slug+'-bra-results-report.pdf'


def refine(f):
    # This dated report was independently checked page-by-page before deployment.
    # For other periods use the official PDF where possible, otherwise keep the
    # official release precision and record that PDF extraction did not succeed.
    if f.get('precision')=='official_reports_2026_12_22':return f,'verified_dated_report'
    if not shutil.which('pdftotext'):return f,'pdf_tool_unavailable'
    try:
        req=urllib.request.Request(report_url(f['period']),headers={'User-Agent':'khs-watch PJM report/1.0','Accept':'application/pdf'})
        with urllib.request.urlopen(req,timeout=12) as r:
            if urlparse(r.geturl()).hostname not in ('www.pjm.com','pjm.com'):raise ValueError('report redirect')
            b=r.read(15_000_001)
        if not b.startswith(b'%PDF') or len(b)>15_000_000:raise ValueError('invalid report bytes')
        result=subprocess.run(['pdftotext','-f','1','-l','8','-','-'],input=b,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10,check=True)
        return refine_from_pdf(f,result.stdout.decode('utf-8')),'pdf_verified'
    except Exception:return f,'pdf_unverified'


def render(f,old=None):
    W,H=1080,3200; ink='#173249';muted='#50677b';red='#b72e3e';blue='#236aa7';gray='#a3b1be';line='#d9e3eb'
    im=Image.new('RGB',(W,H),'#eef3f7');d=ImageDraw.Draw(im);fonts={};boxes=[];charts=0
    def font(n,b):
        k=n,b
        if k not in fonts:fonts[k]=ImageFont.truetype('/usr/share/fonts/opentype/noto/NotoSansCJK-'+('Bold' if b else 'Regular')+'.ttc',n,index=1)
        return fonts[k]
    def tx(x,y,s,n=29,c=ink,b=False,a='lt'):
        s=str(s);ft=font(n,b);bb=d.textbbox((x,y),s,font=ft,anchor=a)
        if bb[0]<0 or bb[2]>W or bb[1]<0 or bb[3]>H or any(bb[0]<z[2] and bb[2]>z[0] and bb[1]<z[3] and bb[3]>z[1] for z in boxes):raise ValueError('chart text clipping/overlap: '+s[:55])
        boxes.append(bb);d.text((x,y),s,font=ft,fill=c,anchor=a)
    def wrap(y,s,n=29,c=ink,b=False):
        row=''
        for word in s.split():
            z=(row+' '+word).strip()
            if row and d.textlength(z,font=font(n,b))>972:tx(54,y,row,n,c,b);y+=n+11;row=word
            else:row=z
            while d.textlength(row,font=font(n,b))>972:
                k=1
                while k<len(row) and d.textlength(row[:k+1],font=font(n,b))<=972:k+=1
                tx(54,y,row[:k],n,c,b);y+=n+11;row=row[k:]
        if row:tx(54,y,row,n,c,b);y+=n+11
        return y
    def panel(y,h):d.rounded_rectangle((30,y,1050,y+h),radius=18,fill='white',outline=line,width=2)
    def bars(y,title,rows,unit,prec=2):
        nonlocal charts
        h=82+len(rows)*72;panel(y,h);tx(53,y+15,title,32,ink,True);mx=max([v for _,v in rows]+[.001])
        for i,(name,v) in enumerate(rows):
            yy=y+64+i*72;tx(55,yy,name,27,muted,True);tx(1024,yy,f'{v:,.{prec}f}{unit}',30,red if i==len(rows)-1 else ink,True,'rt');d.rounded_rectangle((55,yy+37,1024,yy+55),radius=5,fill='#e6edf2')
            if v>0:d.rounded_rectangle((55,yy+37,55+969*v/mx,yy+55),radius=5,fill=red if i==len(rows)-1 else gray)
        charts+=1;return y+h+14
    def pair(y,title,k,pk,div,unit,prec=2):
        if k not in f:return y
        v=f[k]/div; prior=f.get(pk)
        if prior is None:return bars(y,title,[(f['period'],v)],unit,prec)
        a=prior/div; y=bars(y,title,[(f.get('prior_period','직전'),a),(f['period'],v)],unit,prec)
        return wrap(y,f'증감 {v-a:+,.{prec}f}{unit} ({(v/a-1)*100:+.1f}%)' if a else '직전 분모 0 · 증가율 미산출',26,muted)+5
    d.rectangle((0,0,W,152),fill=ink);tx(44,22,'PJM 용량시장 경매 결과',46,'white',True)
    correction=bool(old and old.get('period')==f['period'])
    tx(44,94,f['date']+' 미국 발표 | '+('정정·보충' if correction else '신규 경매 결과'),29,'white')
    y=175;tx(54,y,f'{f["period"]} · 신뢰도 기준 대비 부족',33,ink,True);y+=51
    tx(54,y,f'{f["gap_mw"]/1000:.2f} GW',65,red,True);y+=86
    if 'prior_gap_mw' in f and f['prior_gap_mw']>0:
        a=f['prior_gap_mw'];b=f['gap_mw'];y=wrap(y,f'직전 {a/1000:.2f} → {b/1000:.2f}GW | {((b/a)-1)*100:+.1f}% · {b/a:.2f}배',32,red,True)+8
    if correction and old.get('gap_mw')!=f['gap_mw']:y=wrap(y,f'기존 발송 {old["gap_mw"]/1000:.3f} → {f["gap_mw"]/1000:.4f}GW로 정정',27,muted)+6
    rows=[]
    for k,p in [('older_gap_mw','older_period'),('prior_gap_mw','prior_period')]:
        if k in f:rows.append((f.get(p,'과거')+(' (약)' if f.get(k.replace('_mw','_approx')) else ''),f[k]/1000))
    rows.append((f['period'],f['gap_mw']/1000));y=bars(y,'인도연도별 용량 부족 (UCAP)',rows,'GW')
    if 'peak_mw' in f:
        label=f'{f["peak_mw"]/1000:.2f}GW'
        if 'peak_change_mw' in f:label=f'약 {(f["peak_mw"]-f["peak_change_mw"])/1000:.2f} → {label} (+{f["peak_change_mw"]/1000:.2f}GW)'
        y=wrap(y,'예상 최대 전력수요: '+label,31,ink,True)+6
    y=pair(y,'경매 제출 용량 (UCAP)','offered_mw','prior_offered_mw',1000,'GW')
    if all(k in f for k in ('target_irm','rpm_irm','rto_irm')):
        y=bars(y,'설비예비율 (기준과 실제 확보 구분)', [('목표',f['target_irm']),('용량시장 RPM',f['rpm_irm']),('전체 RTO',f['rto_irm'])],'%',1)
        y=wrap(y,f'RPM은 목표보다 {f["target_irm"]-f["rpm_irm"]:.1f}%p 부족.'+(f' 직전 RPM {f["prior_rpm_irm"]:.1f}% → {f["rpm_irm"]:.1f}%.' if 'prior_rpm_irm' in f else '')+' 전체와 RPM의 분모 구분.',26,muted)+5
    if all(k in f for k in ('cleared_mw','frr_mw','total_mw')):
        y=wrap(y,f'경매 낙찰 {f["cleared_mw"]/1000:.2f} + 경매 외 의무분 {f["frr_mw"]/1000:.2f} = 총 {f["total_mw"]/1000:.2f}GW. 신뢰도 기준 약 {(f["total_mw"]+f["gap_mw"])/1000:.2f}GW.',29,ink,True)+8
    if 'new_mw' in f:
        y=wrap(y,f'신규 발전·증설 확보 {f["new_mw"]/1000:.3f}GW'+(f' (직전 {f["prior_new_mw"]/1000:.3f}GW)' if 'prior_new_mw' in f else '')+'. 실제 준공 아님.',28,ink)+5
    if 'price' in f:
        rate=1431.26/1.0690 if f.get('precision')=='official_reports_2026_12_22' else None
        label=f'낙찰가 ${f["price"]:.2f}/MW·일'+(f' (직전 ${f["prior_price"]:.2f}, {(f["price"]/f["prior_price"]-1)*100:+.1f}%)' if f.get('prior_price') else '')
        if rate:label+=f' · 약 {f["price"]*rate:,.0f}원. ECB 12/22 교차환율 1,338.88원.'
        else:label+=' · 원화 환산 미확인.'
        y=wrap(y,label,27,ink)+8
    if f.get('nonfirm_proposal'):
        y=wrap(y,'정책 제안: 신규 발전용량을 확보하지 않은 신규 대형부하에 비확정 송전 서비스를 제공하고, 공급 부족 때 가정보다 먼저 차단하는 방안. 확정 시행 아님.',30,red,True)+8
    if f.get('precision')=='official_reports_2026_12_22':
        y=wrap(y,'쉽게 해석: 대형 수요 증가, 경매 밖 별도 계약, 발전 신뢰용량 평가 하락, 수요감축 자원 감소가 함께 부족을 키움. 자체 발전·장기전력계약 유인이 커질 수 있음.',29)+6
    else:y=wrap(y,'원인 확인: 대형부하 전망, 경매 외 계약, 발전 신뢰용량 평가와 수요감축 자원 변화를 비교해야 함.',29)+6
    y=wrap(y,'산업·증시: 발전·변압기·송전·저장장치 발주 가능성은 커지지만 실제 수주 아님. 전력 연결 지연·높은 조달비는 데이터센터 투자수익성의 위험.',29)+6
    y=wrap(y,'다음 확인: FERC의 비확정 서비스 및 보완 경매 승인, 발전·송전 준공, 실제 대형부하 접속. 부족 수치는 정전 확정량 아님.',28,muted)+6
    y=wrap(y,'출처: PJM 공식 경매 발표'+(' 및 상세 보고서. 소수점 원자료 반영.' if f.get('detail_report') else '. 상세 PDF 미검증 · 본문 공개 정밀도 기준.')+' UCAP=신뢰도 반영 용량. 최대수요와 제출량을 직접 빼지 않음.',25,muted)
    if charts<1 or y+20>H:raise ValueError('chart quality/overflow')
    im=im.crop((0,0,W,y+20));buf=io.BytesIO();im.save(buf,'PNG',optimize=True);raw=buf.getvalue()
    with Image.open(io.BytesIO(raw)) as chk:chk.verify()
    if len(raw)>9500000:raise ValueError('photo limit')
    return raw
