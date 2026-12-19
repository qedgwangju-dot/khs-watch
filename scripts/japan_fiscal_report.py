"""Japan fiscal/JGB-only data report. Charts use explicitly supplied numeric observations."""
from pathlib import Path
import math
from PIL import Image, ImageDraw, ImageFont

W=1080
M=50
BG='#F1F5F9'; INK='#142B3C'; MUTED='#455A68'; BLUE='#2367A1'; GREEN='#18775B'; ORANGE='#B65B21'; PANEL='#FFFFFF'; LIGHT='#E2EAF0'

def font(size, bold=False):
    name='Bold' if bold else 'Regular'
    for p in (f'/usr/share/fonts/opentype/noto/NotoSansCJK-{name}.ttc',f'/usr/share/fonts/truetype/nanum/NanumGothic{ "Bold" if bold else ""}.ttf'):
        if Path(p).is_file():
            return ImageFont.truetype(p,size,index=1 if p.endswith('.ttc') else 0)
    raise RuntimeError('Korean font unavailable; refusing clipped or missing glyphs')

def render(path, title, subtitle, headline, charts, sections, footer, flow=()):
    """Return layout metadata. Numeric comparisons must produce actual bars."""
    im=Image.new('RGB',(W,8500),BG); d=ImageDraw.Draw(im)
    y=44
    max_x=W-M
    def wrap(value, f, width):
        result=[]
        for para in str(value).splitlines() or ['']:
            line=''
            for c in para:
                if line and d.textlength(line+c,font=f)>width:
                    result.append(line.rstrip()); line=c.lstrip()
                else: line+=c
            result.append(line.rstrip())
        return result
    def text(value,size=31,bold=False,color=INK,x=M,width=None,leading=12):
        nonlocal y
        f=font(size,bold); width=(max_x-x) if width is None else width
        for line in wrap(value,f,width):
            box=d.textbbox((x,y),line,font=f,anchor='lt')
            if box[2]>max_x+1 or box[3]>=im.height-60: raise RuntimeError('layout overflow')
            d.text((x,y),line,font=f,fill=color,anchor='lt')
            y+=max(size+leading,box[3]-y+leading)
    def bar_chart(c):
        nonlocal y
        rows=c['rows']; vals=[float(v) for _,v in rows]
        if not rows or not all(math.isfinite(v) and v>=0 for v in vals) or max(vals)<=0:
            raise RuntimeError('invalid chart data')
        scale=float(c.get('axis_max',max(vals)))
        if not math.isfinite(scale) or scale<max(vals): raise RuntimeError('invalid chart scale')
        text(c['title'],32,True); text(c.get('unit',''),24,color=MUTED,leading=9)
        chart_x=M+14; chart_w=W-2*M-28
        for i,(label,val) in enumerate(rows):
            text(f'{label}  {val:g}{c.get("suffix", "")}',28,True,color=INK,x=chart_x)
            width=round(chart_w*float(val)/scale)
            d.rounded_rectangle((chart_x,y,chart_x+chart_w,y+32),radius=12,fill=LIGHT)
            if width: d.rounded_rectangle((chart_x,y,chart_x+width,y+32),radius=min(12,width//2),fill=(BLUE, GREEN, ORANGE)[i%3])
            y+=47
        text(c.get('note',''),24,color=MUTED,leading=9); y+=17
    text('일본 재정 · 국채 공급',27,True,BLUE); y+=8
    text(title,47,True); text(subtitle,26,color=MUTED); y+=18
    card_top=y
    card_h=max(100, 32+len(wrap(headline,font(43,True),W-2*M-40))*55)
    d.rounded_rectangle((M,card_top,W-M,card_top+card_h),radius=20,fill='#DCEAF7')
    y+=16; text(headline,43,True,BLUE,x=M+20,width=W-2*M-40)
    y=max(y+12,card_top+card_h)+30
    count=0
    for c in charts:
        bar_chart(c); count+=1
    if not count:
        if not flow: raise RuntimeError('PNG quality gate: chart or evidence-based flow required')
        text('확인 경로 · 수치 미확인',32,True)
        for i,node in enumerate(flow):
            h=35+len(wrap(node,font(29),W-2*M-40))*43
            d.rounded_rectangle((M,y,W-M,y+h),radius=15,fill=LIGHT)
            y+=13; text(node,29,True,x=M+20,width=W-2*M-40)
            y+=12
            if i<len(flow)-1: text('↓',32,True,BLUE,x=M+25)
        y+=12
    for heading,lines in sections:
        if not lines: continue
        d.line((M,y,W-M,y),fill='#D5DFE6',width=2); y+=20
        text(heading,33,True,BLUE)
        for line in lines:
            text('• '+str(line),29,False,INK,leading=11)
        y+=12
    d.line((M,y,W-M,y),fill='#D5DFE6',width=2); y+=18
    for line in footer: text(line,23,color=MUTED,leading=9)
    y+=40
    if y>8000 or y<400: raise RuntimeError('PNG layout size invalid')
    im=im.crop((0,0,W,y)); path=Path(path); path.parent.mkdir(parents=True,exist_ok=True); im.save(path,'PNG',optimize=True)
    with Image.open(path) as check:
        if check.format!='PNG' or check.size!=(W,y): raise RuntimeError('PNG readback failed')
        check.verify()
    return {'width':W,'height':y,'chart_count':count,'flow_count':len(flow) if not count else 0}
