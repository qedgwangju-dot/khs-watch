"""30Y crossing-only data chart. No network, no state, no sender."""
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont

UP=(559,578,600)
DOWN=(525,515)


def pct(v):
    return f"{v/100:.2f}%"


def diagnosis(context):
    if not context or 'nominal' not in context:
        return '만기별 공식금리 확인 불가 (원인 판정 보류).'
    a,b=context['nominal']
    s,m,l=(b[i]-a[i] for i in range(3))
    if s>0 and s>max(m,l):
        return '2년물 상승 주도: 연준 긴축·인하 지연 기대 가능.'
    if min(m,l)>max(s,0):
        return '10·30년물 상승 주도: 장기 물가·재정·공급 위험 보상 점검.'
    if s<0<min(m,l):
        return '2년물 하락·장기물 상승: 완화 기대와 장기 조달 부담 공존.'
    if s>0>max(m,l):
        return '2년물 상승·장기물 하락: 긴축 기대와 경기 둔화 우려 공존 가능.'
    if s<min(m,l) and s<0 and max(m,l)<=0:
        return '2년물 하락 주도: 금리 인하 기대 또는 경기 둔화 가능.'
    if max(m,l)<min(s,0) and s<=0:
        return '장기물 하락 주도: 성장·물가 둔화 또는 안전자산 수요 가능.'
    if min(s,m,l)>0:
        return '전반적 금리 상승: 단기 정책 기대와 장기 요인을 함께 확인.'
    if max(s,m,l)<0:
        return '전반적 금리 하락: 완화 기대와 경기 둔화 여부를 함께 확인.'
    return '만기별 변화 혼재: 단일 원인으로 단정하지 않음.'


def render_png(history, triggers, context=None):
    rows=list(history)[-22:]
    if len(rows)<2 or rows!=sorted(rows) or len({x[0] for x in rows})!=len(rows):
        raise ValueError('Insufficient or unordered chart observations')
    (prev,p),(date,v)=rows[-2:]
    delta=v-p
    if any(not isinstance(x,int) for _,x in rows): raise ValueError('Invalid chart rate')
    if any((d not in ('상향','하향') or t not in UP+DOWN) for d,t in triggers):
        raise ValueError('Invalid trigger')
    if context and 'nominal' in context:
        a,b=context['nominal']
        if len(a)!=3 or len(b)!=3 or (a[2],b[2])!=(p,v):
            raise ValueError('Curve chart context mismatch')
    W,H=1200,1780
    im=Image.new('RGB',(W,H),'#F3F6FA'); dr=ImageDraw.Draw(im)
    navy='#19334F'; ink='#192D40'; muted='#526479'; red='#B32840'; blue='#2861A5'; teal='#187D78'
    fonts={}
    def f(sz,bold=False):
        key=(sz,bold)
        if key not in fonts:
            face='Bold' if bold else 'Regular'
            fonts[key]=ImageFont.truetype(f'/usr/share/fonts/opentype/noto/NotoSansCJK-{face}.ttc',sz,index=1)
        return fonts[key]
    def text(x,y,s,sz=30,col=ink,bold=False,width=1100):
        s=str(s)
        while sz>23 and dr.textlength(s,font=f(sz,bold))>width: sz-=1
        if dr.textlength(s,font=f(sz,bold))>width: raise ValueError('Chart text overflow')
        bounds=dr.textbbox((x,y),s,font=f(sz,bold),anchor='lt')
        if bounds[0]<0 or bounds[1]<0 or bounds[2]>W or bounds[3]>H: raise ValueError('Chart text outside image')
        dr.text((x,y),s,font=f(sz,bold),fill=col,anchor='lt')
    def box(x,y,w,h,fill='white'): dr.rounded_rectangle((x,y,x+w,y+h),radius=20,fill=fill)
    dr.rectangle((0,0,W,178),fill=navy)
    text(40,24,'미국 국채 30년물 기술선',48,'white',True)
    text(42,88,f'공식 관측일 {date}  |  장중 실시간 시세 아님',29,'#DDE7F2')
    direction='장기채 약세 위험 강화' if triggers and delta>0 else '장기채 기술적 반등 후보' if triggers else '검증용 관측 · 신규 발송 아님'
    text(42,130,direction,31,'white',True)
    box(30,198,1140,185)
    col=red if delta>0 else blue if delta<0 else muted
    text(54,218,f'{pct(p)} → {pct(v)}',65,col,True,735)
    text(850,236,f'{delta:+d}bp',43,col,True,280)
    levels=' / '.join(pct(t)+' '+d+' 통과' for d,t in triggers) if triggers else '신규 돌파 없음 (미발송 검증)'
    text(55,303,levels,31,ink,True,1090)
    text(55,343,'1bp = 0.01%p  |  금리 상승은 채권 가격 하락 압력',25,muted)
    box(30,402,1140,443)
    text(52,420,f'최근 {len(rows)}개 공식 관측 추세',34,navy,True)
    vals=[v for _,v in rows]
    lo=min(min(vals)-5,515); hi=max(max(vals)+5,600)
    x0,x1,y0,y1=108,1035,492,768
    def yy(v): return y1-(v-lo)*(y1-y0)/(hi-lo)
    def xx(i): return x0+i*(x1-x0)/(len(rows)-1)
    for t in (515,525,559,578,600):
        y=yy(t); hit=any(k==t for _,k in triggers)
        dr.line((x0,y,x1,y),fill=red if hit else '#D7DFE9',width=3 if hit else 2)
        text(1045,int(y)-12,pct(t),23,red if hit else muted,hit,110)
    pts=[(xx(i),yy(v)) for i,(_,v) in enumerate(rows)]
    dr.line(pts,fill=navy,width=6)
    for x,y in pts: dr.ellipse((x-4,y-4,x+4,y+4),fill=navy)
    x,y=pts[-1]; dr.ellipse((x-8,y-8,x+8,y+8),fill=col)
    for i in sorted({0,len(rows)//2,len(rows)-1}):
        text(max(55,min(980,int(xx(i))-40)),790,rows[i][0][5:],24,muted,False,110)
    box(30,862,1140,285)
    text(52,880,'어느 만기가 움직였나? (전 거래일 대비)',32,navy,True)
    if context and 'nominal' in context:
        a,b=context['nominal']; changes=[b[i]-a[i] for i in range(3)]
        limit=max(1,*map(abs,changes))
        for i,(n,z) in enumerate(zip((2,10,30),changes)):
            y=936+i*46
            text(55,y,f'{n}년  {pct(a[i])} → {pct(b[i])}',26,ink,True,510)
            end=715+z/limit*210
            dr.line((715,y,715,y+28),fill='#9AA8B7',width=2)
            if z: dr.rectangle((min(715,end),y+5,max(715,end),y+28),fill=red if z>0 else blue)
            text(956,y,f'{z:+d}bp',28,red if z>0 else blue if z<0 else muted,True,180)
        text(55,1083,f'10년−2년 {a[1]-a[0]:+d} → {b[1]-b[0]:+d}bp   |   30년−2년 {a[2]-a[0]:+d} → {b[2]-b[0]:+d}bp',27,muted)
    else:
        text(55,965,'2·10년물 동일 기준일 자료 미확인 · 임의 추정 금지',29,muted)
        text(55,1025,f'30년물 {pct(p)} → {pct(v)} ({delta:+d}bp)',35,col,True)
    box(30,1164,1140,245)
    text(52,1182,'30년 명목금리 변화 분해',32,navy,True)
    if context and 'real30' in context:
        r0,r1=context['real30']; r=r1-r0; be0=p-r0; be1=v-r1; be=be1-be0
        lim=max(1,abs(r),abs(be));
        for i,(name,z,old,new,c) in enumerate((('실질금리',r,r0,r1,teal),('물가 보상',be,be0,be1,'#B77A25'))):
            y=1235+i*54
            text(55,y,f'{name} {pct(old)} → {pct(new)}',27,ink,True,510)
            end=715+z/lim*210
            dr.line((715,y,715,y+30),fill='#9AA8B7',width=2)
            if z: dr.rectangle((min(715,end),y+4,max(715,end),y+29),fill=c)
            text(956,y,f'{z:+d}bp',28,c,True,180)
        text(55,1353,'물가 보상 = 명목−실질 (물가 위험·유동성 영향 포함)',25,muted)
    else:
        text(55,1260,'동일 기준일 실질금리 자료 미확인 · 분해 보류',29,muted)
    box(30,1426,1140,304)
    text(52,1444,'쉽게 보면 · 다음 확인',32,navy,True)
    text(55,1492,diagnosis(context),27,ink,False,1090)
    text(55,1534,'2년물(연준 금리 전망), 장기물(물가·성장·재정·공급 위험도 반영)',25,muted)
    text(55,1575,'금리 상승: 장기채·성장주 할인율 부담 / 하락: 부담 완화 가능',26,ink)
    text(55,1616,'6%는 환산계수 가정; CTD(최저비용 인도채권) 자동 교체 아님',25,ink)
    text(55,1657,'확인 조건: 계약월별 CTD·DV01(1bp당 손익)·레포·CFTC 포지션',25,muted)
    text(42,1743,'출처: 미 재무부 공식 명목·실질금리  |  CTD 구조: CME  |  기술선은 감시 기준',23,muted)
    buf=BytesIO(); im.save(buf,format='PNG',optimize=True); png=buf.getvalue()
    if len(png)>9500000: raise ValueError('Chart too large')
    return png
