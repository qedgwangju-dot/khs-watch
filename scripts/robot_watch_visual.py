"""ROBOTIS-only deterministic chart rendering. Text remains a separate full alert."""
from __future__ import annotations
import hashlib, html, math, re
from decimal import Decimal
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
W=1080; PAD=60
FONT='/usr/share/fonts/truetype/nanum/NanumGothic.ttf'
BOLD='/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf'
FX=1327.70
BG='#F2F5F9'; INK='#17263D'; MUTED='#4A6077'; BLUE='#1E659D'; GREEN='#097C70'; ORANGE='#AE5B1C'; WHITE='#FFFFFF'; LINE='#DDE5EF'
GARTNER_TITLE='가트너 | 기업용 스마트 로봇 시장 전망'
GARTNER_KEY=hashlib.sha256(b'gartner|enterprise-smart-robotics|2026-12-09|42-54-39-45-80').hexdigest()
def font(size,bold=False):return ImageFont.truetype(BOLD if bold else FONT,size)
def plain(s):return html.unescape(re.sub(r'<[^>]+>','',str(s or '')))
def wrap(s,f,width):
    result=[]
    for p in s.splitlines() or ['']:
        line=''
        for c in p:
            if line and f.getlength(line+c)>width:
                result.append(line.rstrip());line=c.lstrip()
            else:line+=c
        result.append(line.rstrip())
    return result
class Page:
    def __init__(self,title,stamp):
        self.im=Image.new('RGB',(W,4200),BG);self.d=ImageDraw.Draw(self.im);self.y=46
        self.text('ROBOTICS  /  시장·공급망',29,BLUE,True)
        self.text(title,48,INK,True,space=10)
        self.text(stamp,28,MUTED,space=18)
        self.d.line((PAD,self.y,W-PAD,self.y),fill=LINE,width=3);self.y+=26
        self.charts=[]
    def text(self,s,size=34,color=INK,bold=False,space=12,x=PAD,width=None):
        f=font(size,bold);width=width or W-x-PAD
        for line in wrap(str(s),f,width):
            if f.getlength(line)>width+.1 or self.y+size+12>4160:raise ValueError('Text bounds')
            self.d.text((x,self.y),line,font=f,fill=color,anchor='lt')
            self.y+=size+12
        self.y+=space
    def head(self,s):self.text(s,37,BLUE,True,space=12)
    def bars(self,title,rows,unit,source):
        if len(rows)<2 or any(not isinstance(v,(int,float)) or not math.isfinite(v) for _,v,_ in rows):raise ValueError('Invalid comparable data')
        self.head(title); self.text(unit,28,MUTED,space=4)
        maxv=max(0,max(v for _,v,_ in rows));minv=min(0,min(v for _,v,_ in rows))
        if maxv==minv:maxv=1
        for i,(label,v,display) in enumerate(rows):
            self.text(label,34,INK,True,space=0)
            y=self.y; left=PAD; right=W-PAD; scale=right-left
            zero=left+scale*(-minv)/(maxv-minv); end=left+scale*(v-minv)/(maxv-minv)
            self.d.rounded_rectangle((left,y,right,y+26),radius=12,fill=LINE)
            if abs(end-zero)>=1:self.d.rounded_rectangle((min(zero,end),y,max(zero,end),y+26),radius=9,fill=ORANGE if v<0 else BLUE if i!=len(rows)-1 else GREEN)
            self.y+=35
            self.text(display,32,INK,True,space=14)
        self.text(source,27,MUTED,space=20);self.charts.append({'type':'bar','title':title,'values':[v for _,v,_ in rows]})
    def ratio(self,title,value,description):
        if not 0<=value<=100:raise ValueError('Invalid share')
        self.text(title,34,INK,True,space=5)
        y=self.y; self.d.rounded_rectangle((PAD,y,W-PAD,y+32),radius=15,fill=LINE)
        if value:self.d.rounded_rectangle((PAD,y,PAD+(W-2*PAD)*value/100,y+32),radius=14,fill=GREEN)
        self.y+=42;self.text(description,31,INK,space=17);self.charts.append({'type':'ratio','title':title,'value':value})
    def flow(self,steps):
        self.head('확인 경로 / 다음 단계')
        for i,s in enumerate(steps):
            f=font(35,True); lines=wrap(s,f,W-2*PAD-64); h=34+len(lines)*49
            if self.y+h>4160:raise ValueError('Flow bounds')
            self.d.rounded_rectangle((PAD,self.y,W-PAD,self.y+h),radius=18,fill=WHITE,outline=LINE,width=2)
            self.y+=17
            for line in lines:
                self.d.text((PAD+30,self.y),line,font=f,fill=BLUE if i==0 else INK,anchor='lt');self.y+=49
            self.y+=17
            if i!=len(steps)-1:
                x=W//2;y=self.y+2;self.d.line((x,y,x,y+23),fill=MUTED,width=4);self.d.polygon([(x-9,y+17),(x+9,y+17),(x,y+27)],fill=MUTED);self.y+=32
        self.y+=20;self.charts.append({'type':'flow','steps':list(steps)})
    def finish(self,path):
        h=self.y+36
        if h>4160 or not self.charts:raise ValueError('PNG missing chart or exceeds safe layout')
        self.im=self.im.crop((0,0,W,h)); path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);self.im.save(path,format='PNG',optimize=True)
        with Image.open(path) as check:check.verify()
        with Image.open(path) as check:
            if check.size!=(W,h) or check.mode!='RGB':raise ValueError('Invalid image')
            pixels=hashlib.sha256(check.tobytes()).hexdigest()
        return {'width':W,'height':h,'charts':self.charts,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'pixel_sha256':pixels}
def historical_krw(usd_billion):
    return Decimal(str(usd_billion))*Decimal(str(FX))/1000

def gartner(path):
    p=Page(GARTNER_TITLE,'2026.12.09 발표 · 12.11 국내 보도 | 전망치')
    p.text('55.76조원 → 71.70조원',51,INK,True,space=0)
    p.text('원문 420억달러 → 540억달러',31,MUTED,space=8)
    p.text('+28.6%  |  +15.93조원',48,GREEN,True,space=14)
    p.bars('기업용 스마트 로봇 전체 매출', [('2026년 예상',float(historical_krw(42)),'55.76조원 (420억달러)'),('2027년 전망',float(historical_krw(54)),'71.70조원 (540억달러)')], '동일 시장 · 조원 · 하드웨어 + 소프트웨어 + 서비스','출처: Gartner 12/9 공개 발표, 이데일리·NSP통신 12/11')
    p.charts[-1].update(unit='KRW trillion',source_values_usd_billion=[42,54],fx_krw_per_usd=FX)
    p.ratio('2029년 다기능 로봇 비중',45,'45% · 매출 51.78조원 (390억달러) 전망')
    p.ratio('2030년 글로벌 기업 현장 근로자',80,'80%가 피지컬 AI 지원을 받을 것으로 전망')
    p.head('변화 원인과 확인 조건')
    p.text('인력 부족 + AI 인지·센싱 발전 → 제조·물류 외 유통·의료·접객으로 확대 가능.',34)
    p.text('휴머노이드 단독 시장이 아님. 유료 설치, 실제 생산성·회수기간, 안전·책임 검증이 필요.',34)
    p.text('원화 참고환산: 12/11 15:30 달러당 1,327.70원. 전망은 실적 또는 확정 수주가 아님.',26,MUTED)
    return p.finish(path)
def hands(path):
    p=Page('로봇손 전문 업체 기업가치','첨부 NH투자증권 그림 76 | 과거 비교 자료')
    p.text('최고 4.38조원 · 최저 0.40조원',45,INK,True,space=0)
    p.text('원문 33억달러 · 3억달러',30,MUTED,space=6)
    p.text('최대/최소 11배 (도표값 기준)',40,GREEN,True,space=22)
    p.bars('중국 로봇손 업체 비교',[(n,float(historical_krw(v)),f'약 {historical_krw(v):.2f}조원 ({v*10:g}억달러)') for n,v in [('Sharpa',3.3),('Linkerbot',3.0),('AGILINK',1.0),('Inspire',0.3)]],'조원 · 비상장 기업가치, 매출 아님','출처: 사용자 첨부 도표 (상반기 표기). 원화는 동일 12/11 환율 참고환산.')
    p.charts[-1].update(unit='KRW trillion',source_values_usd_billion=[3.3,3.0,1.0,.3],fx_krw_per_usd=FX)
    p.head('판단 및 확인 조건')
    p.text('Sharpa 220억위안은 8월 공개 보도와도 연결됨. 동일 상반기 평가 시점 및 네 회사 전체 투자 조건은 미확인.',32)
    p.text('수백 개 시제품과 수만 개 양산은 다름. 실제 출하·고객 승인·공급망 관리·수율·단가가 관건.',32)
    p.text('기업 전체 평가액을 로봇손 사업 가치나 국내 기업 적정가로 곧바로 적용하지 않음.',30,MUTED)
    return p.finish(path)

# Only explicit same-unit arrow pairs, never arbitrary neighboring numbers.
NUM=r'[+-]?\d[\d,]*(?:\.\d+)?'
UNIT=r'%p|%|억달러|만달러|달러|조원|억원|만원|원|만대|대|만개|개|곳|건|GWh|MWh|kWh|Wh|GW|MW|GB|TB|배|톤|시간|분|초|Ah|mm|kg'
PAIR=re.compile(r'(?<![\d,.~–\-])('+NUM+r')\s*('+UNIT+r')\s*(?:→|->|⇒)\s*('+NUM+r')\s*('+UNIT+r')(?![\w%])',re.I)
RATIO=re.compile(r'(시장점유율|점유율|비중|가동률)\s*(?:은|는|:|이|가)?\s*('+NUM+r')\s*%(?![\w%])(?!(?:\s*(?:p|상승|하락|증가|감소)))',re.I)
def excerpt(s,n):
    s=' '.join(str(s or '').split())
    return s if len(s)<=n else s[:n-1]+'…'
# Monetary comparisons use ONLY the already verified adjacent KRW conversions
# from the final delivered article, not an independently guessed exchange rate.
_CURRENCY=r"(?:싱가포르달러|홍콩달러|캐나다달러|대만달러|호주달러|달러|유로|엔화|위안|파운드|링깃|스위스프랑)"
_FOREIGN=rf"(?:{NUM}\s*(?:조|십억|억|백만|천만|만)?\s*)+{_CURRENCY}"
_KRW_SEG=re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(경|조|억|만|원)")
_KRW_SCALE={"경":Decimal(10)**16,"조":Decimal(10)**12,"억":Decimal(10)**8,"만":Decimal(10)**4,"원":Decimal(1)}
_FX_PAIR=re.compile(rf"(?P<a>{_FOREIGN})\s*\((?P<ak>[^()\n]+)\)\s*(?:→|->|⇒)\s*(?:이번\s*|신규\s*|기존\s*|약\s*)*(?P<b>{_FOREIGN})\s*\((?P<bk>[^()\n]+)\)",re.I)
def parse_krw(value):
    s=re.sub(r"[\s,]","",str(value)).removeprefix("약")
    if not s.endswith("원"):return None
    s=s[:-1] if s.endswith(("경원","조원","억원","만원")) else s
    parts=list(_KRW_SEG.finditer(s))
    if not parts or "".join(m.group(0) for m in parts)!=s:return None
    order=[_KRW_SCALE[m.group(2)] for m in parts]
    if any(a<=b for a,b in zip(order,order[1:])):return None
    return sum((Decimal(m.group(1))*_KRW_SCALE[m.group(2)] for m in parts),Decimal(0))
def fx_pairs(s):
    out=[]
    for m in _FX_PAIR.finditer(s):
        a,b=m.group("a","b")
        ca,cb=re.search(_CURRENCY+"$",a),re.search(_CURRENCY+"$",b)
        if not ca or not cb or ca.group()!=cb.group():continue
        x,y=parse_krw(m.group("ak")),parse_krw(m.group("bk"))
        if x is None or y is None:continue
        hi=max(abs(x),abs(y))
        divisor,unit=(Decimal(10)**12,"조원") if hi>=10**12 else (Decimal(10)**8,"억원") if hi>=10**8 else (Decimal(10)**4,"만원") if hi>=10**4 else (Decimal(1),"원")
        xx,yy=x/divisor,y/divisor
        def label(n):
            return f"{n:,.8f}".rstrip("0").rstrip(".")
        out.append(("외화 원문: "+a+" → "+b+" · 최종 본문 검증 환산값",float(xx),float(yy),unit,label(xx),label(yy)))
    return out

def numbers(block):
    s=plain(block)
    pairs=fx_pairs(s); ratios=[]; seen={(x,y,u.casefold()) for _,x,y,u,_,_ in pairs}
    for m in PAIR.finditer(s):
        a,u,c,v=m.groups()
        if u.casefold()!=v.casefold():continue
        if '달러' in u:continue  # no unconverted foreign-currency chart
        x=float(a.replace(',',''));y=float(c.replace(',',''))
        if not math.isfinite(x) or not math.isfinite(y):continue
        k=(x,y,u.casefold())
        if k in seen:continue
        seen.add(k)
        before=s[max(0,m.start()-90):m.start()]
        label=excerpt(before.split('\n')[-1].split('。')[-1],72) or '본문 명시 수치'
        pairs.append((label,x,y,u,a,c))
    seen=set()
    for m in RATIO.finditer(s):
        name,value=m.groups();v=float(value.replace(',',''))
        if not 0<=v<=100 or (name,v) in seen:continue
        seen.add((name,v));ratios.append((name,v))
    return pairs,ratios
def generic(path,event,block):
    title=excerpt(event.get('title') or '로봇 산업 신규 사실',170)
    raw_date=str(event.get('published') or '')
    try:
        import datetime as dt
        date=dt.datetime.fromisoformat(raw_date.replace('Z','+00:00'))
        stamp_date=date.astimezone(dt.timezone(dt.timedelta(hours=9))).strftime('%Y-%m-%d %H:%M KST') if date.tzinfo else raw_date+' (시간대 미확인)'
    except ValueError:stamp_date=raw_date or '발표일 미확인'
    stamp=excerpt(str(event.get('source') or '출처 미확인')+' | '+stamp_date,150)
    p=Page(title,stamp)
    pairs,ratios=numbers(block)
    if pairs:
        _,x,y,u,a,c=pairs[0]; diff=y-x
        p.text(f'{a}{u} → {c}{u}',46,INK,True,space=0)
        p.text(f'차이 {diff:+,.4g}{("p" if u=="%" else " "+u)}',40,GREEN if diff>=0 else ORANGE,True,space=12)
        for label,x,y,u,a,c in pairs[:3]:
            p.bars('본문의 동일 단위 비교',[('화살표 왼쪽',x,a+u),('화살표 오른쪽',y,c+u)],'단위: '+u+' · 시점/정의는 본문 기준',label)
    for name,v in ratios[:2]:p.ratio('본문 기재 '+name,v,f'{v:g}% · 기준 기간·분모는 상세 본문 참조')
    visible=plain(block)
    if not pairs and not ratios:
        p.text('검증된 동일 단위 비교쌍 없음',36,BLUE,True)
        grade=re.search(r'(?m)^확인[ \t]+([^\n]+)',visible)
        core=re.search(r'(?ms)^💡\s*(?:핵심|확인된 내용)\s*(.*?)(?=^⚠️|^─|^판정 기준|\Z)',visible)
        next_check=re.search(r'(?ms)^⚠️\s*체크\s*(.*?)(?=^─|^판정 기준|\Z)',visible)
        steps=['근거 수준: '+excerpt(grade.group(1) if grade else '공개 제목·배포 정보 기준, 원문 추가 검증 필요',145),
               '핵심 확인사항: '+excerpt(core.group(1) if core else '확인 가능한 세부 근거 부족; 기사 제목 외 추정 금지',200),
               '다음 확인: '+excerpt(next_check.group(1) if next_check else '공식 원문·계약/검수·실적·일정 확인',180)]
        p.flow(steps)
    else:
        p.head('해석과 확인 조건')
        risk=re.search(r'(?:체크|리스크|위험)\s*[:：]?\s*([^\n]+)',visible)
        p.text(excerpt(risk.group(1) if risk else '비교 대상·기간·분모·확정 단계를 원문과 대조. 전망과 실제 계약/실적을 구분.',180),32)
    if len(pairs)>3 or len(ratios)>2:p.text('그 밖의 비교 수치도 별도 전체 본문에 보존됨.',29,MUTED)
    p.text('상세 본문·검증 조건·원문 링크는 함께 전송되는 텍스트에서 확인.',28,MUTED)
    result=p.finish(path)
    if (pairs or ratios) and not any(x['type'] in ('bar','ratio') for x in result['charts']):raise ValueError('Comparable data missing chart')
    return result
