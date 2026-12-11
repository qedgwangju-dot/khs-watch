"""Bank-capital-only numeric PNG. No shared configuration or delivery state."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import hashlib
import html
import io
import re
import subprocess
import urllib.parse
import urllib.request

ROOT = 'https://www.federalreserve.gov'
FINAL_URL = ROOT + '/newsevents/pressreleases/bcreg20261210a.htm'
DOCS = {
    'march': ROOT + '/aboutthefed/boardmeetings/files/board-memo-basel-gsib-standardized-approach-20260319.pdf',
    'final': ROOT + '/aboutthefed/boardmeetings/files/fact-sheet-20261210.pdf',
    'gsib': ROOT + '/aboutthefed/boardmeetings/files/frn-gsib-20261210.pdf',
    'cook': ROOT + '/aboutthefed/boardmeetings/files/cook-statement-20261210.pdf',
}
NUM = r'([+\-]?\d+(?:\.\d+)?)'
PCT = NUM + r'\s*%'


def normal(s):
    return ' '.join(s.replace('\u2212', '-').replace('\u2013', '-').replace('\u00ad', '').split())


def require(pattern, text, label):
    m = re.search(pattern, text, re.I)
    if not m:
        raise RuntimeError('bank capital source field unverified: ' + label)
    return m


def totals(text):
    s = normal(text)
    m = require(r'Table\s+1\s*[-:.]?\s*Cumulative Change in Aggregate (?:Common Equity Tier 1|CET\s*1) Capital Requirements(.{0,5500}?)\bTotal\s+' + r'\s+'.join([PCT]*3), s, 'CET1 table 1')
    if not all(x in m[1].lower() for x in ('basel iii', 'gsib surcharge', 'standardized approach', 'stress test')):
        raise RuntimeError('bank capital table labels unverified')
    values = [float(m[i]) for i in (2, 3, 4)]
    if not all(-100 < v < 100 for v in values):
        raise RuntimeError('bank capital table values outside range')
    return values


def parse_package(docs):
    f, g, c = [normal(docs[k]) for k in ('final', 'gsib', 'cook')]
    old, new = totals(docs['march']), totals(docs['final'])
    require(r'take effect on January\s+0?1,\s+2028', f, 'effective date')
    require(r'\bACTION:\s*Final Rule\b', g, 'GSIB final legal status')
    table = require(r'Table\s+8[.:]?\s*Estimated GSIB Surcharges Applicable in 2026(.{0,7000}?)\bBaseline\s+' + PCT + r'\s+' + PCT + r'\s+' + PCT + r'\s+(\d+)\s+\$?(\d+(?:\.\d+)?)\s+.{0,30}?\bFinal rule\s+' + PCT + r'\s+' + PCT + r'\s+' + PCT + r'\s+(\d+)\s+\$?(\d+(?:\.\d+)?)\s+' + PCT, g, 'GSIB table 8')
    before, after = float(table[3]), float(table[8])
    dollars_before, dollars_after, reduction = float(table[6]), float(table[11]), float(table[12])
    relief = dollars_before - dollars_after
    bp = int((Decimal(str(before))-Decimal(str(after)))*100)
    require(r'\$\s*'+re.escape(f'{relief:g}')+r'\s*billion\s*\(\s*'+re.escape(f'{abs(reduction):g}')+r'\s*percent\s*\)\s*reduction in the aggregate dollar amount of GSIB surcharges', g, 'GSIB dollar crosscheck')
    if bp <= 0 or relief <= 0 or reduction >= 0 or abs(relief/dollars_before*100+reduction) > 1.0:
        raise RuntimeError('bank capital GSIB table inconsistent')
    loans = require(NUM+r'\s*[- ]*to\s*[- ]*'+NUM+r'\s*[- ]*percent increase in commercial and industrial lending by GSIBs', g, 'loan estimate')
    total = require(r'requirements for the entire banking system are projected to decrease by more than five percent, or about \$\s*'+NUM+r'\s*billion', c, 'cumulative system estimate')
    large = require(r'projected decline is\s*'+NUM+r'\s*percent of their current CET1 requirements, or about \$\s*'+NUM+r'\s*billion', c, 'cumulative largest estimate')
    if abs(float(large[1])+new[0]) > .11 or float(total[1]) < float(large[2]):
        raise RuntimeError('bank capital cumulative amounts inconsistent')
    full = require(r'will not be fully based on the revised rule and the amended FR Y-15 report until\s+(20\d\d)', g, 'full implementation')
    cap = require(r'with regard to surcharges effective in (20\d\d), the Board intends to take action, outside of this rulemaking, to cap the method 2 surcharges for GSIBs at their (20\d\d) levels', g, 'cap intention')
    return {'old': old, 'new': new, 'before': before, 'after': after, 'bp': bp,
            'dollars_before': dollars_before, 'dollars_after': dollars_after,
            'relief': relief, 'reduction': reduction, 'loans': [float(loans[1]), float(loans[2])],
            'total': float(total[1]), 'large': float(large[2]), 'effective': '2028-01-01',
            'full': full[1], 'cap_year': cap[1], 'cap_base': cap[2]}


def pdf_text(url):
    if url not in DOCS.values():
        raise ValueError('unapproved bank capital PDF')
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; bank-capital-watch/1.0)'})
    with urllib.request.urlopen(req, timeout=18) as r:
        actual = urllib.parse.urlsplit(r.geturl())
        if actual.scheme != 'https' or actual.hostname != 'www.federalreserve.gov':
            raise RuntimeError('bank capital PDF redirect unverified')
        raw = r.read(40_000_001)
    if len(raw) > 40_000_000 or not raw.startswith(b'%PDF-'):
        raise RuntimeError('bank capital PDF invalid')
    p = subprocess.run(['pdftotext', '-layout', '-', '-'], input=raw, capture_output=True, timeout=35)
    if p.returncode or not p.stdout.strip():
        raise RuntimeError('bank capital PDF extraction failed')
    return p.stdout.decode('utf-8', errors='replace')


def collect_package():
    with ThreadPoolExecutor(max_workers=4) as pool:
        data = dict(zip(DOCS, pool.map(pdf_text, DOCS.values())))
    out = parse_package(data)
    try:
        from fx_api import daily_krw
        q = daily_krw('USD')
        out['fx'] = q.rate
        out['fx_basis'] = q.basis
    except Exception:
        out['fx'] = None
        out['fx_basis'] = '환율 미확인 · 임의 환산 금지'
    return out


def amount(v, d):
    return f'{v*10:,.0f}억달러' + (f' (약 {v*d["fx"]/1000:,.2f}조원)' if d.get('fx') else ' (원화 환산 미확인)')


def render(event, message, data=None, assets=None):
    if assets is None:
        from warsh_visual_reports import dependencies
        assets = dependencies()
    Image, ImageDraw, ImageFont, (regular, bold) = assets
    W = 1200
    navy, muted, teal, amber, grey = '#142d46', '#52677b', '#117b70', '#ad5723', '#a3afbb'
    im = Image.new('RGB', (W, 8500), '#edf3f7')
    draw = ImageDraw.Draw(im)
    fonts = {}
    def font(n, strong=False):
        k = n, strong
        if k not in fonts:
            fonts[k] = ImageFont.truetype(bold if strong else regular, n)
        return fonts[k]
    def text(x, y, s, n=32, color=navy, strong=False):
        f = font(n, strong)
        box = draw.textbbox((x,y), str(s), font=f)
        if box[0] < 0 or box[2] > W-20 or box[3] > 8500:
            raise RuntimeError('bank capital PNG text outside canvas')
        draw.text((x,y), str(s), font=f, fill=color)
    def wrap(s, width, n=30, strong=False):
        out, line = [], ''
        for word in str(s).split():
            trial=(line+' '+word).strip()
            if line and draw.textlength(trial,font=font(n,strong)) > width:
                out.append(line); line=''
            if draw.textlength(word,font=font(n,strong)) > width:
                for ch in word:
                    if line and draw.textlength(line+ch,font=font(n,strong)) > width:
                        out.append(line); line=''
                    line+=ch
            else: line=(line+' '+word).strip()
        if line: out.append(line)
        return out
    def panel(y,h):
        draw.rounded_rectangle((30,y,1170,y+h),radius=22,fill='white',outline='#dce5ed',width=2)
    def para(y, label, body, n=30):
        lines=wrap(body,1060,n)
        h=80+len(lines)*(n+13)
        panel(y,h); text(60,y+16,label,32,teal,True)
        for i,line in enumerate(lines): text(60,y+66+i*(n+13),line,n)
        return y+h+18
    draw.rectangle((0,0,W,145),fill=navy)
    text(45,20,'WARSH · 은행 자본규제 감시',29,'#b9d6e4',True)
    text(45,66,'바젤 III · 대형은행 추가 자본규제',46,'white',True)
    y=165
    if data:
        d=data; panel(y,215)
        text(60,y+17,'핵심 판정 | 자본규제 완화 확정 · 시행 유예',37,teal,True)
        text(60,y+72,f'{d["before"]:.1f}% → {d["after"]:.1f}%',64,navy,True)
        text(680,y+90,f'-{d["bp"]}bp',49,teal,True)
        text(60,y+160,'8대 G-SIB 평균 추가 자본비율 · 2026년 적용치 모형 추정',28,muted)
        y+=233
        panel(y,205)
        text(60,y+15,'추가 자본요건 감소 추정',31,muted,True)
        text(60,y+64,amount(d['relief'],d),48,teal,True)
        text(60,y+138,f'기준액 {d["dollars_before"]*10:,.0f}억 → {d["dollars_after"]*10:,.0f}억달러 ({d["reduction"]:.1f}%)',29,muted)
        y+=223
        panel(y,555)
        text(60,y+15,'은행별 요구자본 변화율 비교',37,navy,True)
        text(60,y+66,'기존 규제 대비 누적 추정 · 스트레스 테스트 포함',28,muted)
        text(60,y+112,'■ 3월 제안',27,grey,True);text(410,y+112,'■ 12월 확정 패키지',27,teal,True)
        scale=max(1,max(abs(v) for v in d['old']+d['new']))
        for i,(label,a,b) in enumerate(zip(('초대형 은행','기타 대형은행','소형은행'),d['old'],d['new'])):
            yy=y+159+i*125
            text(60,yy,label,31,navy,True)
            text(650,yy,f'{a:+.1f}% → {b:+.1f}% ({b-a:+.1f}%p)',31,amber if b>a else teal,True)
            for j,(v,col) in enumerate(((a,grey),(b,teal))):
                base=yy+45+j*30
                draw.rounded_rectangle((60,base,60+int(abs(v)/scale*930),base+21),radius=8,fill=col)
        y+=573
        y=para(y,'유동성 효과는 추정치', '은행권 누적 CET1 요구액 감소 '+amount(d['total'],d)+' · 최대 은행 '+amount(d['large'],d)+f'. 기업대출 증가 추정 {d["loans"][0]:.1f}~{d["loans"][1]:.1f}%. 실제 현금 공급이나 대출 실행 확정 아님.')
        panel(y,330);text(60,y+15,'시행 시간표 | 즉시 유동성 공급 아님',35,navy,True)
        stages=[('2026-12-10','최종 확정'),(d['cap_year']+'년',d['cap_base']+'년 수준 상한 추진'),(d['effective'],'법적 시행'),(d['full']+'년','개정 G-SIB 완전 적용')]
        for i,(date,label) in enumerate(stages):
            yy=y+78+i*57
            draw.ellipse((66,yy+6,88,yy+28),fill=teal if i==0 else grey)
            if i<3:draw.line((77,yy+29,77,yy+62),fill=grey,width=3)
            text(112,yy,date,33,navy,True);text(430,yy,label,31,muted)
        y+=348
        y=para(y,'해석 · 다음 확인','상한 조치는 별도 추진 단계입니다. 은행의 대출·자사주·배당 계획, 신용 수요, 실제 자본요건 적용 및 추가 규제 발표를 확인합니다. 금리 인하·양적완화와 구분해야 합니다.')
        y=para(y,'자료 기준','연준 3월 이사회 메모 표 1, 12월 자료 표 1, G-SIB 최종안 표 8·경제분석, 쿡 이사 12/10 발언. '+d.get('fx_basis','환율 미확인'),26)
    else:
        y=para(y,'정책 단계',event['date']+' · '+{'near_final':'최종 확정 예고','final':'최종 규정 확정','proposal':'규제 제안','interim':'잠정 최종규정','guidance':'감독 지침','annual_update':'연례 자료'}.get(event['stage'],event['stage']))
        panel(y,205);text(60,y+15,'정책 전달 경로',35,navy,True)
        labels=('규제 발표','자본요건 변화','은행 집행 판단')
        for i,label in enumerate(labels):
            x=58+i*371
            draw.rounded_rectangle((x,y+85,x+326,y+167),radius=15,fill='#e1f0ee')
            text(x+20,y+106,label,32,teal,True)
            if i<2:text(x+333,y+105,'→',35,muted,True)
        y+=223
        plain=html.unescape(re.sub(r'<[^>]+>','',message))
        y=para(y,'확인된 공식 내용',plain,29)
    if y > 8500: raise RuntimeError('bank capital PNG exceeds canvas')
    im=im.crop((0,0,W,y+12)); out=io.BytesIO(); im.save(out,format='PNG',optimize=True)
    raw=out.getvalue()
    with Image.open(io.BytesIO(raw)) as check:
        check.load()
        if check.format!='PNG' or check.width!=W or check.height+check.width>10000 or check.height/check.width>20 or len(raw)>9_500_000:
            raise RuntimeError('bank capital PNG quality/Telegram size failure')
        info={'image_sha256':hashlib.sha256(raw).hexdigest(),'width':check.width,'height':check.height,'bytes':len(raw),'chart_groups':2 if data else 1}
    return raw,info


def prepare(event,message):
    data=collect_package() if event['source']==FINAL_URL else None
    if data is not None:
        if 'January 1, 2028' not in event.get('effective',[]):
            raise RuntimeError('bank capital effective date mismatch')
        message += '\n'+' · '.join(f'<a href="{u}">{k} 공식 자료</a>' for k,u in DOCS.items())
    png,info=render(event,message,data)
    return message,png,info
