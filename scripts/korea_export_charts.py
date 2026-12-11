"""Data-backed PNGs for the Korean transformer export alert only."""
from __future__ import annotations
import html, io, math, re
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont

CODES = ('850422','850423','850434')
NAMES = ('액체절연 중형','액체절연 10,000kVA 초과','기타 500kVA 초과')
OFFICIAL = ('official_us_month','official_us_revision','official_us_format_upgrade')
BG, INK, MUTED, BLUE, RED, LINE = '#edf2f7','#142b42','#506578','#1767a5','#b73a42','#d6e0e9'
WIDTH=1080


def shift(month, delta):
    y,m=map(int,month.split('-')); n=y*12+m-1+delta
    return f'{n//12:04d}-{n%12+1:02d}'


def check(row,month):
    if not isinstance(row,dict) or row.get('month')!=month or row.get('destination')!='US' or tuple(row.get('hs_codes',()))!=CODES:
        raise ValueError('wrong export period, destination or scope')
    hs=row.get('by_hs',{})
    if set(hs)!=set(CODES): raise ValueError('incomplete HS data')
    for field,total in [('kg','net_weight_kg'),('usd','export_usd')]:
        if type(row.get(total)) is not int or row[total]<=0 or any(type(hs[c].get(field)) is not int or hs[c][field]<0 for c in CODES) or sum(hs[c][field] for c in CODES)!=row[total]:
            raise ValueError('HS sum or field mismatch')
    if not math.isclose(row['export_usd']/row['net_weight_kg'],row.get('average_usd_per_kg',0),abs_tol=1e-6): raise ValueError('unit value mismatch')
    return row


def metrics(row):
    return (row['net_weight_kg']/1000,row['export_usd']/1e6,row['export_usd']/row['net_weight_kg'])


def signed(v,n=1): return f'{v:+,.{n}f}' if v else f'{0:,.{n}f}'
def color(v): return BLUE if v>0 else RED if v<0 else MUTED
def pct(a,b): return (a/b-1)*100 if b else None
def pct_label(a,b):
    x=pct(a,b);return '분모 0 · 증감률 미산출' if x is None else signed(x)+'%'
def won(usd,rate): return f'약 {usd*rate/1e8:,.0f}억원' if rate is not None else '원화 미확인'
def clean(s): return html.unescape(re.sub(r'<[^>]*>','',s))


class Page:
    def __init__(self,title,subtitle,height=3600):
        self.im=Image.new('RGB',(WIDTH,height),BG);self.d=ImageDraw.Draw(self.im);self.fonts={};self.chart_count=0;self.boxes=[]
        self.d.rectangle((0,0,WIDTH,160),fill=INK)
        self.text(42,24,title,46,'white',True); self.text(42,91,subtitle,29,'white')
        self.y=182
    def font(self,n,bold=False):
        k=(n,bold)
        if k not in self.fonts:
            self.fonts[k]=ImageFont.truetype('/usr/share/fonts/opentype/noto/NotoSansCJK-'+('Bold' if bold else 'Regular')+'.ttc',n,index=1)
        return self.fonts[k]
    def text(self,x,y,s,n=30,c=INK,b=False,anchor='lt'):
        s=str(s);f=self.font(n,b); bb=self.d.textbbox((x,y),s,font=f,anchor=anchor)
        if bb[0]<0 or bb[2]>WIDTH or bb[1]<0 or bb[3]>self.im.height: raise ValueError('text clipping: '+s[:60])
        if any(bb[0]<b0[2] and bb[2]>b0[0] and bb[1]<b0[3] and bb[3]>b0[1] for b0 in self.boxes): raise ValueError('overlapping text: '+s[:60])
        self.boxes.append(bb);self.d.text((x,y),s,font=f,fill=c,anchor=anchor)
    def wrap(self,x,y,s,n=30,c=MUTED,b=False,w=970):
        for para in str(s).splitlines():
            line=''
            for word in para.split():
                trial=(line+' '+word).strip()
                if line and self.d.textlength(trial,font=self.font(n,b))>w:
                    self.text(x,y,line,n,c,b);y+=n+12;line=word
                else: line=trial
                while self.d.textlength(line,font=self.font(n,b))>w:
                    k=1
                    while k<len(line) and self.d.textlength(line[:k+1],font=self.font(n,b))<=w:k+=1
                    self.text(x,y,line[:k],n,c,b);y+=n+12;line=line[k:]
            if line: self.text(x,y,line,n,c,b); y+=n+12
        return y
    def panel(self,y,h): self.d.rounded_rectangle((28,y,1052,y+h),radius=20,fill='white',outline=LINE,width=2)
    def finish(self,minimum):
        if self.chart_count<minimum: raise ValueError('chart quality gate failed')
        if self.y+25>self.im.height: raise ValueError('page overflow')
        im=self.im.crop((0,0,WIDTH,self.y+25)); buf=io.BytesIO();im.save(buf,'PNG',optimize=True);raw=buf.getvalue()
        if im.height+WIDTH>10000 or len(raw)>9_500_000: raise ValueError('Telegram photo limit')
        with Image.open(io.BytesIO(raw)) as v: v.verify()
        return raw
    def trend(self,label,months,vals,n):
        y=self.y; self.panel(y,235); self.text(50,y+14,label,30,INK,True)
        xs=[120+i*840/max(1,len(months)-1) for i in range(len(months))]; top=y+76; bottom=y+181
        maximum=max([v for v in vals if v is not None]+[1])*1.15
        self.d.line((100,bottom,980,bottom),fill=LINE,width=2);self.text(58,bottom,'0',20,MUTED,anchor='lm');last=None
        for x,m,v in zip(xs,months,vals):
            self.text(x,y+198,m[2:],23,MUTED,anchor='mt')
            if v is None: self.text(x,bottom-5,'미확인',23,MUTED,anchor='mb');last=None;continue
            yy=bottom-(bottom-top)*v/maximum
            if last is not None: self.d.line((last[0],last[1],x,yy),fill=BLUE,width=5)
            self.d.ellipse((x-6,yy-6,x+6,yy+6),fill=BLUE);self.text(x,yy-9,f'{v:,.{n}f}',24,BLUE,True,anchor='mb');last=(x,yy)
        self.chart_count+=1;self.y=y+249
    def diverge(self,y,value,maximum,label):
        center=350; span=150; x=center+span*value/maximum if maximum else center
        self.d.line((center,y-5,center,y+25),fill=LINE,width=2)
        if value: self.d.rounded_rectangle((min(x,center),y,max(x,center),y+20),radius=5,fill=color(value))
        self.text(1018,y+10,label,27,color(value),True,anchor='rm')
        self.chart_count+=1


def render(spec):
    kind=spec['kind'];month=spec['month'];history=spec['history'];rate=spec.get('rate');day=spec.get('rate_date') or '미확인'
    if rate is not None and (not isinstance(rate,(int,float)) or not math.isfinite(rate) or not 500<=rate<=3000): raise ValueError('bad FX')
    fx=f'환율 1달러={rate:,.2f}원 ({day})' if rate is not None else '환율 원자료 미확인 · 원화 미표시'
    for m,r in history.items(): check(r,m)
    if kind not in OFFICIAL:
        p=Page('한국 변압기 수출 | 확인 알림',f'{month} · '+{'article_reference':'보도 기준선','kcs_connection_restored':'API 연결 회복','kcs_access_blocker':'API 접근 장애'}.get(kind,'후속 확인'))
        if kind=='article_reference':
            ref=spec['reference'];p.text(45,p.y,'보도 성장률 · 미국향 단독 아님',35,INK,True);p.y+=58
            vals=[ref['yoy_pct'],ref['mom_pct'],ref['unit_price_yoy_pct'],ref['unit_price_mom_pct']];labels=['금액 전년비','금액 전월비','단가 전년비','단가 전월비'];mx=max(abs(v) for v in vals) or 1
            for label,v in zip(labels,vals):
                p.text(45,p.y,label,29);p.diverge(p.y+3,v,mx,signed(v)+'%');p.y+=64
            p.y+=12
        elif history:
            last=max(history);ms=[shift(last,i) for i in range(-3,1)];p.trend('이전 확인 중량(톤) · 이번 자료 아님',ms,[metrics(history[m])[0] if m in history else None for m in ms],0)
        else:
            p.text(45,p.y,'자료 검증 흐름 · 수치 미확인',35,INK,True);p.y+=60
            for i,s in enumerate(('관세청 원자료 조회','접근·완전성 확인','확인 시에만 수치 및 전송')):
                p.panel(p.y,78);p.text(55,p.y+18,s,31,INK,True);p.y+=93
            p.chart_count+=1
        p.y=p.wrap(44,p.y,clean(spec['notice']),30,INK,w=990)+15
        p.y=p.wrap(44,p.y,'경제·증시 해석: 이번 확인만으로 신규 수요·실적을 단정하지 않음. 다음 확인: 공식 미국향 3개 HS 자료와 수주·검수.',28,MUTED)+12
        return [p.finish(1)]
    cur=check(history.get(month),month);prev=history.get(shift(month,-1));yoy=history.get(shift(month,-12));a=metrics(cur);b=metrics(prev) if prev else None;c=metrics(yoy) if yoy else None
    label={'official_us_month':'신규 월간','official_us_revision':'공식 정정','official_us_format_upgrade':'보충·재확인'}[kind]
    p=Page('한국 → 미국 변압기 수출',f'{month} · {label} · 1/2 | 순중량·FOB')
    def direction(v):return '↑' if v>0 else '↓' if v<0 else '유지'
    if b:
        p.y=p.wrap(44,p.y,f'전월: 중량 {direction(a[0]-b[0])} · 금액 {direction(a[1]-b[1])} · 중량당 금액 {direction(a[2]-b[2])}',32,INK,True)+8
    if c:
        p.y=p.wrap(44,p.y,f'전년동월: 중량 {pct_label(a[0],c[0])} / 금액 {pct_label(a[1],c[1])}',30,INK,True)+8
    for i,(name,n,unit) in enumerate(zip(('수출 순중량','수출금액(FOB)','중량당 금액'),(3,2,2),('톤','백만달러','달러/kg'))):
        y=p.y; h=304 if i==1 else 224;p.panel(y,h);p.text(50,y+16,name,30,MUTED,True);p.text(50,y+62,f'{a[i]:,.{n}f} {unit}',47,INK,True)
        if i==0:p.text(1025,y+22,f'{cur["net_weight_kg"]:,}kg',27,INK,True,anchor='rt')
        if i==1:p.text(1025,y+22,won(cur['export_usd'],rate),29,INK,True,anchor='rt')
        if i==2 and rate is not None:p.text(1025,y+22,f'약 {a[i]*rate:,.0f}원/kg',29,INK,True,anchor='rt')
        for j,(old,tag) in enumerate(((b,'전월'),(c,'전년동월'))):
            yy=y+135+j*(82 if i==1 else 42)
            if old is None:p.text(52,yy,tag+' 비교 원자료 미확인',28,MUTED);continue
            diff=a[i]-old[i];p.text(52,yy,f'{tag} {old[i]:,.{n}f} → {a[i]:,.{n}f}',27,INK);p.text(1026,yy, f'{signed(diff,n)} ({pct_label(a[i],old[i])})',29,color(diff),True,anchor='rt')
            if i==1 and rate is not None:
                p.text(52,yy+39,f'{won(old[i]*1e6,rate)} → {won(cur["export_usd"],rate)}',26,MUTED)
                p.text(1026,yy+39,f'{signed(diff*1e6*rate/1e8,0)}억원',26,color(diff),True,anchor='rt')
        p.y=y+h+14
    if kind=='official_us_revision':
        p.text(44,p.y,'같은 기준월 정정 전 → 정정 후',32,INK,True);p.y+=52
        old=spec.get('before')
        if old:
            z=metrics(check(old,month))
            for i,name in enumerate(('톤','백만달러','달러/kg')):p.y=p.wrap(45,p.y,f'{name}: {z[i]:,.3f} → {a[i]:,.3f} ({signed(a[i]-z[i],3)})',29,color(a[i]-z[i]))
        else:p.y=p.wrap(45,p.y,'정정 전 수치 미확인',29)
    ms=[shift(month,i) for i in range(-3,1)];p.trend('순중량 추세(톤)',ms,[metrics(history[m])[0] if m in history else None for m in ms],0);p.trend('수출액 추세(백만달러)',ms,[metrics(history[m])[1] if m in history else None for m in ms],1);p.trend('중량당 금액 추세(달러/kg)',ms,[metrics(history[m])[2] if m in history else None for m in ms],2)
    p.y=p.wrap(44,p.y,'파랑=증가, 빨강=감소(투자 호재·악재 아님). 순중량은 대수·용량 아님.',27,MUTED)+4
    p.y=p.wrap(44,p.y,fx,27,MUTED)+8
    page1=p.finish(3)
    p=Page('품목별 변화와 실적 해석',f'{month} · {label} · 2/2 | HS 6단위')
    p.text(44,p.y,'품목별 전월 변화 · 0 중심 막대',34,INK,True);p.y+=58
    if prev:
        ds=[(cur['by_hs'][h]['kg']-prev['by_hs'][h]['kg'],cur['by_hs'][h]['usd']-prev['by_hs'][h]['usd']) for h in CODES]; mx=[max(abs(d[i]) for d in ds) or 1 for i in (0,1)]
        for h,name,d in zip(CODES,NAMES,ds):
            y=p.y;p.panel(y,208);p.text(50,y+14,f'HS {h} · {name}',30,INK,True)
            for i,(field,u,scale) in enumerate((('kg','톤',1000),('usd','백만달러',1e6))):
                yy=y+66+i*53;old=prev['by_hs'][h][field];new=cur['by_hs'][h][field];p.text(51,yy,'중량' if i==0 else '금액',27,MUTED,True)
                p.diverge(yy+5,d[i],mx[i],f'{signed(d[i]/scale,3 if i==0 else 2)}{u} ({pct_label(new,old)})')
                if i==1 and rate is not None:p.text(1018,yy+41,f'{signed(d[i]*rate/1e8,0)}억원',25,color(d[i]),True,anchor='rt')
            p.y=y+222
        for i,field in enumerate(('kg','usd')):
            if sum(d[i] for d in ds)!=cur['net_weight_kg' if i==0 else 'export_usd']-prev['net_weight_kg' if i==0 else 'export_usd']:raise ValueError('delta sum mismatch')
    else:p.y=p.wrap(45,p.y,'전월 원자료 미확인 · 품목별 증감 미산출',30)
    p.text(44,p.y,'이번 달 수출금액 구성(전체=100%)',32,INK,True);p.y+=55
    x=50;palette=('#5b8db7','#174d77','#a8bacb')
    for h,col in zip(CODES,palette):
        share=cur['by_hs'][h]['usd']/cur['export_usd'];end=x+980*share;p.d.rectangle((x,p.y,end,p.y+32),fill=col);x=end
    p.chart_count+=1;p.y+=47
    for h,name,col in zip(CODES,NAMES,palette):
        r=cur['by_hs'][h];p.d.rectangle((48,p.y+6,72,p.y+30),fill=col);p.text(86,p.y,f'{h}  {r["kg"]/1000:,.3f}톤',27);p.text(1030,p.y,f'{r["usd"]/1e6:,.2f}백만달러 · {r["usd"]/cur["export_usd"]*100:.1f}%',27,INK,True,anchor='rt');p.y+=44
    p.y=p.wrap(44,p.y,'비중 합계는 반올림으로 100%와 차이가 날 수 있음.',25,MUTED)+12
    p.text(44,p.y,'쉬운 해석 · 다음 확인 조건',34,INK,True);p.y+=56
    if prev:
        biggest=max(range(3),key=lambda i:abs(ds[i][0]));p.y=p.wrap(44,p.y,f'중량 변화의 최대 기여 품목은 HS {CODES[biggest]}({signed(ds[biggest][0]/1000,3)}톤). 전체 중량 {pct_label(a[0],b[0])}, 금액 {pct_label(a[1],b[1])}, 중량당 금액 {pct_label(a[2],b[2])}. 물량과 제품 구성의 산술 효과이며 실제 주문·가격 원인은 추가 확인 필요.',29,INK)+8
    p.y=p.wrap(44,p.y,'산업·증시: 수출액과 중량 증가가 지속되고 북미 수주·마진·가동률까지 개선되면 실적 신뢰도가 높아짐. 반대로 출하 감소가 누적되면 지연·수요 둔화 여부 점검. 다음 1~2개월 수출 추세로 방향 재확인.',29,INK)+8
    p.y=p.wrap(44,p.y,'HD현대일렉트릭·효성중공업·LS ELECTRIC: 수주 → 납품 → 검수 → 매출 → 현금회수. 6~12개월 증설·시험·인증·검수 지연과 다음 월 수출·신규수주 확인.',29,INK)+8
    p.y=p.wrap(44,p.y,f'중량당 금액은 개별 계약단가 아님. 미국 현지 생산은 한국 수출 제외. 미국 수입 최신월 {spec.get("import_month") or "미확인"}; Census 원산지 수입과 FOB(본선 인도) 수출은 평가·기간·범위가 달라 직접 비교 금지. 관세청 품목별 국가별 API · 사후 정정 가능. {fx}.',27,MUTED)+8
    return [page1,p.finish(7 if prev else 1)]
