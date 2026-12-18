"""BOJ-only mobile layout and one-request PNG document albums.

No signal classification or source values are modified. Every nonblank report
line and every chart is accounted for in the page manifest.
"""
from __future__ import annotations
import hashlib
import json
import pathlib
import re
from PIL import Image, ImageDraw

W=1080
H=2240
M=48
TOP=142
BOTTOM=H-84
MAX_PAGES=10
BG="#F5F7FA"; INK="#192B3A"; MUTED="#455766"; BLUE="#205F91"; ORANGE="#B95122"; GREEN="#197456"; LIGHT="#E1E9EF"; WHITE="#FFFFFF"


def digest(content):
    return hashlib.sha256(content).hexdigest()


def text_clean(value):
    return re.sub(r"[\U0001F300-\U0001FAFF\uFE0F]", "", str(value)).strip()


def line_key(line):
    # Only literal duplicate facts (or identical expectation wording with
    # different labels) can be collapsed. Never summarize with a model.
    t=text_clean(line)
    t=re.sub(r"^[-•]\s*","",t)
    t=re.sub(r"^(?:시장 기대|상대 판정):\s*","시장 기대: ",t)
    return t


def sections_and_lines(body):
    sections=[]; unique={}; aliases={}; current=None
    for idx,raw in enumerate(body.splitlines()):
        line=raw.strip()
        if not line: continue
        if line.startswith("【") and "】" in line:
            current={"heading":line,"heading_id":idx,"lines":[]}
            sections.append(current)
            continue
        if current is None:
            current={"heading":"【핵심 판단】","heading_id":None,"lines":[]}
            sections.append(current)
        key=line_key(line)
        if key in unique:
            aliases[str(idx)]=unique[key]
            continue
        unique[key]=idx
        current["lines"].append((idx,line))
    return sections,aliases


def plan_blocks(body,model):
    sections,aliases=sections_and_lines(body)
    # Move only whole sections; policy facts and market observations stay separate.
    priority=("한눈에 보기","핵심 판단","핵심 내용","정책경로","직전 결정","결정문 세부",
              "금리 경로","물가·가이던스","물가·임금","경기·투자","시장 예상 대비",
              "2026년 실제","심의위원 임기","시장 선반영","보도에서 확인","시장 반응",
              "시장 해석","시장 영향","최신 시장","마지막 시세","시장 시세","기자회견 확인","다음 확인","검증 상태")
    def rank(sec):
        return next((i for i,key in enumerate(priority) if key in sec["heading"]),10)
    sections.sort(key=rank)
    if not sections: sections=[{"heading":"【핵심 판단】","heading_id":None,"lines":[]}]
    chart_ids={i for i in range(len(model["charts"]))}
    by_section={i:[] for i in range(len(sections))}
    for idx,c in enumerate(model["charts"]):
        title=c["title"]
        keys=()
        if title in ("정책금리 비교","정책금리 표결","보도상 인상 방침"):
            keys=("한눈에 보기","핵심 판단","핵심 내용")
        elif "보완예금금리" in title or "기준대출금리" in title:
            keys=("결정문 세부","직전 결정")
        elif "실제 정책금리 경로" in title:
            keys=("실제 금리 경로","시장 예상 대비")
        elif "시장 조사 예상" in title or "금리 전망" in title:
            keys=("시장 예상 대비","시장 선반영")
        elif "위원 인선" in title:
            keys=("심의위원 임기",)
        elif "시장 내재" in title:
            keys=("시장 선반영","핵심 판단")
        elif "Reuters 보도상" in title:
            keys=("보도에서 확인",)
        elif "시장 반응" in title or "달러/엔 단기" in title:
            keys=("시장 시세","최신 시장","마지막 시세","시장 반응","시장 해석")
        matches=[i for key in keys for i,sec in enumerate(sections) if key in sec["heading"]]
        by_section[matches[0] if matches else 0].append(idx)
    blocks=[]
    for i,sec in enumerate(sections):
        h=sec["heading"]
        blocks.append({"type":"heading","text":h,"section":h,"id":sec["heading_id"]})
        # First page: key text before charts. Else show data next to its subject.
        if i!=0:
            blocks.extend({"type":"chart","chart":c,"section":h} for c in by_section[i])
        blocks.extend({"type":"line","text":line,"section":h,"id":idx} for idx,line in sec["lines"])
        if i==0:
            blocks.extend({"type":"chart","chart":c,"section":h} for c in by_section[i])
            if model["flow"]:
                blocks.extend({"type":"flow","text":node,"section":h} for node in model["flow"])
    if {b["chart"] for b in blocks if b["type"]=="chart"}!=chart_ids:
        raise RuntimeError("BOJ page plan lost chart")
    return blocks,aliases


class Layout:
    def __init__(self,font):
        self.font=font
        self.measure_draw=ImageDraw.Draw(Image.new("RGB",(2,2)))
        self.fonts={}
    def f(self,size,bold=False):
        if (size,bold) not in self.fonts:
            self.fonts[size,bold]=self.font(size,bold)
        return self.fonts[size,bold]
    def wrap(self,value,size,bold,width):
        f=self.f(size,bold); out=[]
        for para in text_clean(value).splitlines() or [""]:
            while para:
                if self.measure_draw.textlength(para,font=f)<=width:
                    out.append(para); break
                lo,hi=1,len(para)
                while lo<hi:
                    mid=(lo+hi+1)//2
                    if self.measure_draw.textlength(para[:mid],font=f)<=width: lo=mid
                    else: hi=mid-1
                if lo==0:raise RuntimeError("BOJ glyph exceeds available width")
                # Prefer a word boundary, but allow long URLs and Korean text.
                cut=para.rfind(" ",0,lo+1)
                if cut<lo//2:cut=lo
                out.append(para[:cut].rstrip());para=para[cut:].lstrip()
        return out or [""]
    def txt(self,draw,value,y,size=36,bold=False,color=INK,x=M,width=None,gap=9):
        f=self.f(size,bold); width=W-M-x if width is None else width
        for line in self.wrap(value,size,bold,width):
            bbox=self.measure_draw.textbbox((x,y),line,font=f,anchor="lt")
            if bbox[2]>x+width+2: raise RuntimeError("BOJ page text clipped")
            if draw: draw.text((x,y),line,font=f,fill=color,anchor="lt")
            y+=max(size+gap,bbox[3]-y+gap)
        return y
    def chart(self,draw,c,y):
        vals=[r[1] for r in c["rows"]]
        if not vals: raise RuntimeError("BOJ chart empty")
        signed=bool(c.get("signed")); limit=c.get("axis_max",max(abs(v) for v in vals)) or 1
        if limit<max(abs(v) for v in vals) or (not signed and min(vals)<0):raise RuntimeError("BOJ chart invalid")
        y=self.txt(draw,c["title"],y,38,True,BLUE,gap=8)
        y=self.txt(draw,c["unit"],y,30,color=MUTED,gap=8)
        x=M+12; w=W-2*M-24
        for i,(label,v) in enumerate(c["rows"]):
            val=(f"{v:+.4f}".rstrip("0").rstrip(".") if signed else f"{v:g}")
            unit="%" if "%" in c["unit"] else "명" if "명" in c["unit"] else ""
            y=self.txt(draw,f"{label}  {val}{unit}",y,34,True,x=x,gap=6)
            if draw:
                draw.rounded_rectangle((x,y,x+w,y+20),radius=7,fill=LIGHT)
                if signed:
                    zero=x+w//2; end=zero+round(v/limit*(w//2))
                    draw.line((zero,y-2,zero,y+22),fill=MUTED,width=2)
                    if end!=zero: draw.rectangle((min(zero,end),y,max(zero,end),y+20),fill=ORANGE if v<0 else GREEN)
                else:
                    end=x+round(w*v/limit)
                    if end>x:draw.rounded_rectangle((x,y,end,y+20),radius=min(7,(end-x)//2),fill=(BLUE,ORANGE,GREEN)[i%3])
            y+=31
        return self.txt(draw,c["note"],y,30,color=MUTED,gap=7)+20
    def block(self,draw,b,model,y):
        kind=b["type"]
        if kind=="chart":
            return self.chart(draw,model["charts"][b["chart"]],y)
        if kind=="heading":
            if draw:draw.line((M,y+5,W-M,y+5),fill="#CDDCE7",width=2)
            return self.txt(draw,b["text"],y+20,40,True,BLUE,gap=12)+4
        if kind=="flow":
            return self.txt(draw,"→ "+b["text"],y,36,True,BLUE,gap=10)+7
        line=b["text"]
        is_source=bool(re.search(r"https?://",line))
        return self.txt(draw,line,y,30 if is_source else 36,color=MUTED if is_source else INK,gap=9)+6


def manifest_hash(pages):
    rows=[{k:p[k] for k in ("name","sha256","size")} for p in pages]
    return digest(json.dumps(rows,sort_keys=True,separators=(",",":")).encode())


def render_pages(directory,title,body,payload,model,font):
    directory=pathlib.Path(directory);directory.mkdir(parents=True,exist_ok=True)
    for p in directory.glob("boj_policy_report_*.png"):p.unlink()
    layout=Layout(font)
    blocks,aliases=plan_blocks(body,model)
    pages=[]; current=None; draw=None; y=0; ids=[]; chart_indices=[]; active=""
    def new_page(first=False,continuation=""):
        nonlocal current,draw,y,ids,chart_indices
        current=Image.new("RGB",(W,H),BG);draw=ImageDraw.Draw(current)
        draw.rectangle((0,0,W,100),fill=BLUE)
        layout.txt(draw,"BOJ  |  일본은행 정책경로",27,40,True,WHITE,gap=0)
        ids=[];chart_indices=[];y=TOP
        if first:
            t=re.sub(r"^BOJ\s*\|\s*","",text_clean(title))
            y=layout.txt(draw,t,y,47,True,gap=11)
            y=layout.txt(draw,model["stage"],y,33,color=MUTED,gap=9)+10
            end=layout.txt(None,model["headline"],y+19,58,True,width=W-2*M-36,gap=12)
            if end+16>BOTTOM:raise RuntimeError("BOJ headline overflow")
            draw.rounded_rectangle((M,y,W-M,end+16),radius=19,fill="#E0EDF8")
            y=layout.txt(draw,model["headline"],y+19,58,True,BLUE,x=M+18,width=W-2*M-36,gap=12)+30
            ctx=(payload["signal"].get("decision_details") or {}).get("policy_context") or {}
            poll=ctx.get("poll") or {}
            if poll.get("expected") is not None and payload["signal"].get("policy_rate") is not None:
                y=layout.txt(draw,f"시장 예상 {poll['expected']:.2f}% · 실제 {payload['signal']['policy_rate']:.2f}%",y,36,True,gap=9)+8
            terms=ctx.get("terms") or []
            if terms and len(terms)>=2 and terms[0].get("end")==terms[1].get("end"):
                y=layout.txt(draw,f"위원 교체 확인: {terms[0]['end']} 두 위원 임기 만료",y,34,True,BLUE,gap=9)+8
        elif continuation:
            y=layout.txt(draw,continuation+" (계속)",y,38,True,BLUE,gap=12)+10
    def finish():
        if current is None:return
        pages.append({"image":current,"used":y,"line_ids":ids.copy(),"chart_ids":chart_indices.copy()})
    new_page(True)
    for i,b in enumerate(blocks):
        # Never leave a section title stranded at the bottom of a page.
        end=layout.block(None,b,model,y)
        if b["type"]=="heading" and i+1<len(blocks) and blocks[i+1]["type"]!="heading":
            end=max(end,layout.block(None,blocks[i+1],model,end))
        if end>BOTTOM:
            finish()
            new_page(False,active if b["type"]!="heading" else "")
            end=layout.block(None,b,model,y)
        if end>BOTTOM:raise RuntimeError("BOJ page block too tall; refuse clipping")
        y=layout.block(draw,b,model,y)
        if b.get("id") is not None:ids.append(b["id"])
        if b["type"]=="chart":chart_indices.append(b["chart"])
        active=b["section"]
    finish()
    if not 1<=len(pages)<=MAX_PAGES:
        raise RuntimeError("BOJ page count exceeds one Telegram album; no data truncation")
    results=[]
    for i,page in enumerate(pages,1):
        im=page["image"];d=ImageDraw.Draw(im)
        h=min(H,max(840,page["used"]+82))
        d.line((M,h-70,W-M,h-70),fill="#CDDCE7",width=2)
        layout.txt(d,f"{i:02d} / {len(pages):02d}  ·  한국시간 기준  ·  전체 내용은 페이지 순서대로 확인",h-58,28,True,MUTED,gap=0)
        name=f"boj_policy_report_{i:02d}.png";path=directory/name
        im.crop((0,0,W,h)).save(path,"PNG",optimize=True)
        with Image.open(path) as check:
            if check.format!="PNG" or check.size!=(W,h):raise RuntimeError("BOJ page readback failed")
            check.verify()
        raw=path.read_bytes()
        results.append({"name":name,"sha256":digest(raw),"size":len(raw),"width":W,"height":h,
                        "line_ids":page["line_ids"],"chart_ids":page["chart_ids"]})
    model={**model,"layout_version":2,"pages":results,"page_count":len(results),"aliases":aliases,
           "width":W,"height":max(p["height"] for p in results),"sha256":manifest_hash(results),
           "chart_count":len(model["charts"]),"signal_key":payload["signal"]["key"],"body_sha256":digest(body.encode())}
    validate_layout(model,body,payload,model)
    return model


# Single-sheet layout: no repeated page headers, no full-width stacked bars.
# Keep the former paginated renderer for historical regression checks only.
SINGLE_MAX_HEIGHT=14000
SINGLE_MIN_BODY_FONT=34
SINGLE_VERSION=3

def source_links(body,payload):
    links=[]
    for url in [str(payload.get("source_link") or "")]+re.findall(r"https?://[^\s<>()]+",body):
        url=url.rstrip(".,);]")
        if url.startswith("https://") or url.startswith("http://"):
            if url not in links:links.append(url)
    return links


def compact_source_text(value,links):
    from urllib.parse import urlparse
    for i,url in enumerate(links,1):
        host=urlparse(url).hostname or "원문"
        if host.startswith("www."):host=host[4:]
        value=value.replace(url,f"[{i}] {host}")
    return value


def render_single(directory,title,body,payload,model,font):
    """One original PNG, with every source line and chart accounted for.
    Long reports grow vertically rather than reducing the body font.
    Sources are represented by numbered links in the same Telegram caption.
    """
    directory=pathlib.Path(directory);directory.mkdir(parents=True,exist_ok=True)
    for p in directory.glob("boj_policy_report_*.png"):p.unlink()
    layout=Layout(font)
    blocks,aliases=plan_blocks(body,model)
    links=source_links(body,payload)
    # Use the same audited blocks, except consolidate chart cards into a
    # compact grid after the key conclusion. Preserve every chart and row.
    charts=[b["chart"] for b in blocks if b["type"]=="chart"]
    text_blocks=[b for b in blocks if b["type"]!="chart"]
    split=next((i for i,b in enumerate(text_blocks[1:],1) if b["type"]=="heading"),len(text_blocks))
    first=text_blocks[:split];rest=text_blocks[split:]
    chart_width=(W-2*M-20)//2
    card_pad=20
    def card(draw,c,x,y,width,frame=True):
        start=y
        inside=width-2*card_pad
        xx=x+card_pad
        yy=y+card_pad
        yy=layout.txt(draw,c["title"],yy,31,True,BLUE,x=xx,width=inside,gap=6)
        yy=layout.txt(draw,c["unit"],yy,25,color=MUTED,x=xx,width=inside,gap=5)+8
        vals=[v for _,v in c["rows"]]
        if not vals:raise RuntimeError("BOJ empty chart")
        signed=bool(c.get("signed")); limit=c.get("axis_max",max(abs(v) for v in vals)) or 1
        if limit<max(abs(v) for v in vals) or (not signed and min(vals)<0):raise RuntimeError("BOJ invalid chart domain")
        unit="%" if "%" in c["unit"] else "명" if "명" in c["unit"] else ""
        # Same observation values; range charts are more meaningful than
        # three unrelated bars for the neutral-rate estimate.
        if ("중립금리 추정 범위" in c["title"] and len(vals)==3
            and vals[0]<vals[2] and vals[0]<=vals[1]<=vals[2]):
            lo,cur,hi=vals
            yy=layout.txt(draw,f"현재 {cur:.2f}%",yy,37,True,BLUE,x=xx,width=inside,gap=6)
            bx=xx+8; bw=inside-16; marker=bx+round(bw*(cur-lo)/(hi-lo))
            if draw:
                draw.rounded_rectangle((bx,yy+9,bx+bw,yy+27),radius=9,fill=LIGHT)
                draw.rounded_rectangle((bx,yy+9,marker,yy+27),radius=7,fill=BLUE)
                draw.ellipse((marker-8,yy+10,marker+8,yy+26),fill=BLUE,outline=WHITE,width=2)
            yy+=37
            yy=layout.txt(draw,f"하단 {lo:g}%  ·  상단 {hi:g}%",yy,27,True,x=xx,width=inside,gap=6)
        else:
            for i,(label,v) in enumerate(c["rows"]):
                value=f"{v:+.4f}".rstrip("0").rstrip(".") if signed else f"{v:g}"
                yy=layout.txt(draw,f"{label}  {value}{unit}",yy,29,True,x=xx,width=inside,gap=4)
                if draw:
                    draw.rounded_rectangle((xx,yy,xx+inside,yy+13),radius=6,fill=LIGHT)
                    if signed:
                        zero=xx+inside//2;end=zero+round(v/limit*(inside//2))
                        draw.line((zero,yy-2,zero,yy+15),fill=MUTED,width=2)
                        if end!=zero:draw.rectangle((min(zero,end),yy,max(zero,end),yy+13),fill=ORANGE if v<0 else GREEN)
                    else:
                        end=xx+round(inside*v/limit)
                        if end>xx:draw.rounded_rectangle((xx,yy,end,yy+13),radius=min(6,(end-xx)//2),fill=(BLUE,ORANGE,GREEN)[i%3])
                yy+=22
        yy=layout.txt(draw,c["note"],yy+5,25,color=MUTED,x=xx,width=inside,gap=5)+card_pad
        return yy
    def block(draw,b,y):
        kind=b["type"]
        if kind=="heading":
            label=b["text"].strip("【】")
            if draw:
                draw.rounded_rectangle((M,y+8,W-M,y+62),radius=10,fill="#E7EFF6")
            end=layout.txt(draw,label,y+17,36,True,BLUE,x=M+13,width=W-2*M-26,gap=8)
            return max(y+72,end+13)
        if kind=="flow":
            return layout.txt(draw,"→ "+b["text"],y,34,True,BLUE,gap=7)+6
        value=compact_source_text(b["text"],links)
        source=bool(re.search(r"https?://",b["text"]))
        # Source URL shortening only: original links are retained in caption
        # and the complete Markdown artifact.
        return layout.txt(draw,value,y,30 if source else SINGLE_MIN_BODY_FONT,color=MUTED if source else INK,gap=7)+6
    def paint(draw):
        y=34
        if draw:draw.rectangle((0,0,W,90),fill=BLUE)
        layout.txt(draw,"BOJ  |  일본은행 정책경로",24,37,True,WHITE,gap=0)
        y=116
        t=re.sub(r"^BOJ\s*\|\s*","",text_clean(title))
        y=layout.txt(draw,t,y,43,True,gap=8)
        y=layout.txt(draw,model["stage"],y,30,color=MUTED,gap=7)+12
        end=layout.txt(None,model["headline"],y+18,52,True,width=W-2*M-36,gap=8)
        if draw:draw.rounded_rectangle((M,y,W-M,end+13),radius=17,fill="#DFEDF8")
        y=layout.txt(draw,model["headline"],y+18,52,True,BLUE,x=M+18,width=W-2*M-36,gap=8)+27
        # Key judgment is always above any data grid.
        for b in first:y=block(draw,b,y)
        if charts:
            y+=9
            for i in range(0,len(charts),2):
                row=charts[i:i+2]
                width=chart_width if len(row)==2 else W-2*M
                end=max(card(None,model["charts"][k],M+j*(chart_width+20),y,width) for j,k in enumerate(row))
                if draw:
                    for j,k in enumerate(row):
                        x=M+j*(chart_width+20)
                        draw.rounded_rectangle((x,y,x+width,end),radius=15,fill=WHITE,outline="#D6E0E9",width=2)
                        card(draw,model["charts"][k],x,y,width)
                y=end+14
        for b in rest:y=block(draw,b,y)
        y+=13
        if draw:draw.line((M,y,W-M,y),fill="#CCD9E4",width=2)
        y+=16
        if links:y=layout.txt(draw,"출처 번호는 텔레그램 메시지의 원문 링크와 연결",y,29,color=MUTED,gap=6)
        y=layout.txt(draw,"한국시간 기준 · 확정 결정 / 전망 / 실제 시세 구분",y,29,True,MUTED,gap=6)
        return max(840,y+33)
    height=paint(None)
    if height>SINGLE_MAX_HEIGHT:raise RuntimeError("BOJ one-sheet content exceeds safe image height; no truncation")
    image=Image.new("RGB",(W,height),BG);draw=ImageDraw.Draw(image)
    if paint(draw)!=height:raise RuntimeError("BOJ one-sheet layout mismatch")
    name="boj_policy_report_01.png";path=directory/name
    image.save(path,"PNG",optimize=True)
    with Image.open(path) as check:
        if check.format!="PNG" or check.size!=(W,height):raise RuntimeError("BOJ single-sheet readback failed")
        check.verify()
    raw=path.read_bytes()
    ids=[b["id"] for b in text_blocks if b.get("id") is not None]
    pages=[{"name":name,"sha256":digest(raw),"size":len(raw),"width":W,"height":height,
            "line_ids":ids,"chart_ids":charts}]
    result={**model,"layout_version":SINGLE_VERSION,"pages":pages,"page_count":1,"aliases":aliases,
            "width":W,"height":height,"sha256":manifest_hash(pages),"chart_count":len(charts),
            "signal_key":payload["signal"]["key"],"body_sha256":digest(body.encode()),
            "source_links":links,"body_font_px":SINGLE_MIN_BODY_FONT}
    validate_layout(result,body,payload,model)
    return result


def validate_layout(model,body,payload,expected):
    version=model.get("layout_version")
    if version not in (2,SINGLE_VERSION) or model.get("signal_key")!=payload["signal"]["key"] or model.get("body_sha256")!=digest(body.encode()):
        raise RuntimeError("BOJ page manifest signal/body mismatch")
    if any(model.get(k)!=expected.get(k) for k in ("headline","stage","charts","flow")):
        raise RuntimeError("BOJ page chart model differs from source")
    pages=model["pages"]; blocks,aliases=plan_blocks(body,expected)
    if not 1<=len(pages)<=MAX_PAGES or model["page_count"]!=len(pages) or model["sha256"]!=manifest_hash(pages):
        raise RuntimeError("BOJ page manifest invalid")
    expected_ids=[b["id"] for b in blocks if b.get("id") is not None]
    ids=[v for p in pages for v in p["line_ids"]]
    charts=[v for p in pages for v in p["chart_ids"]]
    all_ids={i for i,line in enumerate(body.splitlines()) if line.strip()}
    if ids!=expected_ids or model["aliases"]!=aliases or set(ids)|{int(k) for k in aliases}!=all_ids:
        raise RuntimeError("BOJ page text coverage invalid")
    if sorted(charts)!=list(range(len(expected["charts"]))) or model["chart_count"]!=len(charts):
        raise RuntimeError("BOJ page chart coverage invalid")
    if not charts and not expected["flow"]:raise RuntimeError("BOJ report no chart or flow")
    if version==SINGLE_VERSION and (len(pages)!=1 or model.get("source_links")!=source_links(body,payload) or model.get("body_font_px")!=SINGLE_MIN_BODY_FONT):
        raise RuntimeError("BOJ one-sheet source or font manifest invalid")
    max_height=SINGLE_MAX_HEIGHT if version==SINGLE_VERSION else H
    for i,p in enumerate(pages,1):
        if p["name"]!=f"boj_policy_report_{i:02d}.png" or p["width"]!=W or not 840<=p["height"]<=max_height:
            raise RuntimeError("BOJ mobile page dimension or order invalid")


def verified_pages(directory,model,body,payload,expected):
    validate_layout(model,body,payload,expected)
    contents=[]
    for p in model["pages"]:
        path=pathlib.Path(directory)/p["name"];raw=path.read_bytes()
        if digest(raw)!=p["sha256"] or len(raw)!=p["size"]:raise RuntimeError("BOJ PNG page hash mismatch")
        with Image.open(path) as check:
            if check.format!="PNG" or check.size!=(p["width"],p["height"]):raise RuntimeError("BOJ PNG page invalid")
            check.verify()
        contents.append(raw)
    return model,contents


def multipart_pages(chat_id,caption,model,contents):
    if len(contents)!=model["page_count"]:raise RuntimeError("BOJ album page count mismatch")
    boundary="boj-"+model["sha256"][:32]
    parts=[]
    def field(name,value):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    def attachment(name,p,raw):
        if digest(raw)!=p["sha256"] or len(raw)!=p["size"]:raise RuntimeError("BOJ attachment mismatch")
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{p["name"]}"\r\nContent-Type: image/png\r\n\r\n'.encode()+raw+b"\r\n")
    field("chat_id",chat_id)
    if len(contents)==1:
        method="sendDocument";field("caption",caption);field("parse_mode","HTML");field("disable_content_type_detection","true")
        attachment("document",model["pages"][0],contents[0])
    else:
        method="sendMediaGroup";media=[]
        for i,(p,raw) in enumerate(zip(model["pages"],contents)):
            name=f"page{i+1}"
            entry={"type":"document","media":f"attach://{name}","disable_content_type_detection":True}
            if i==0:entry.update(caption=caption,parse_mode="HTML")
            media.append(entry)
            attachment(name,p,raw)
        field("media",json.dumps(media,ensure_ascii=False))
    parts.append(f"--{boundary}--\r\n".encode())
    return method,b"".join(parts),f"multipart/form-data; boundary={boundary}"


def verify_page_receipts(result,chat_id,model):
    rows=result if isinstance(result,list) else [result]
    if len(rows)!=model["page_count"]:raise RuntimeError("BOJ delivery outcome unconfirmed: missing pages")
    out=[]; ids=set();groups=set()
    for p,row in zip(model["pages"],rows):
        if not isinstance(row,dict):raise RuntimeError("BOJ invalid receipt")
        doc=row.get("document") or {};mid=row.get("message_id")
        if ((row.get("chat") or {}).get("id")!=chat_id or type(mid) is not int or mid<=0 or mid in ids
                or doc.get("file_name")!=p["name"] or doc.get("file_size")!=p["size"] or not doc.get("file_id")):
            raise RuntimeError("BOJ delivery outcome unconfirmed: recipient or PNG page mismatch")
        ids.add(mid);groups.add(row.get("media_group_id"))
        out.append({"name":p["name"],"sha256":p["sha256"],"size":p["size"],"message_id":mid,"document_file_id":doc["file_id"]})
    if len(rows)>1 and (len(groups)!=1 or None in groups or "" in groups):
        raise RuntimeError("BOJ delivery outcome unconfirmed: incomplete album")
    return out
