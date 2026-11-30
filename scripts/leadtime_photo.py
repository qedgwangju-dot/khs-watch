"""Lead-time-only, data-driven PNG reports. No Telegram calls or state writes here."""
from __future__ import annotations
import copy
import html
from html.parser import HTMLParser
import io
import pathlib
import re
from urllib.parse import urlparse

REPORT_FILE = "leadtime_photo_spec.json"
ORDER = ("CPU", "GPU", "DRAM", "NAND(eSSD)", "HDD", "ABF", "MLCC")
NAMES = {"CPU":"CPU", "GPU":"GPU", "DRAM":"DRAM", "NAND(eSSD)":"기업용 SSD", "HDD":"HDD", "ABF":"ABF 기판", "MLCC":"MLCC"}
STATUS = {"Balanced":"균형", "Tightening":"공급 악화 중", "Tight":"공급 제약", "Very Tight":"극심한 부족"}
SEVERITY = {"Balanced":0, "Tightening":0.5, "Tight":1, "Very Tight":2}
FONT_PATH = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
WIDTH, MARGIN = 1200, 44
BG, INK, MUTED, BORDER = "#f4f6fa", "#182436", "#55657a", "#dce3ec"
RED, GREEN, AMBER, GRAY, BLUE = "#bc3038", "#16804c", "#b16d08", "#667588", "#2e62b1"


def span(value):
    m = re.fullmatch(r"(\d{1,3})(?:\s*[-~–]\s*(\d{1,3}))?", str(value or ""))
    if not m:
        return None
    a, b = int(m[1]), int(m[2] or m[1])
    return (a,b) if 0<a<=b<=999 else None


def label(value):
    parsed = span(value)
    return ("미확인" if parsed is None else str(parsed[0]) if parsed[0]==parsed[1]
            else f"{parsed[0]}~{parsed[1]}")


def snapshot(state):
    state = state or {}
    return {"as_of":str(state.get("as_of") or ""),
            "source":str(state.get("source") or ""),
            "source_kind":str(state.get("source_kind") or ""),
            "components":{k:copy.deepcopy((state.get("components") or {}).get(k) or {}) for k in ORDER},
            "last_checked_at_kst":str(state.get("last_checked_at_kst") or ""),
            "source_health":str((state.get("source_health") or {}).get("source_observation") or "not_checked")}


def complete(snap):
    return (bool(re.fullmatch(r"20\d{2}-\d{2}-\d{2}",snap.get("as_of","")))
            and all(span(v.get("current")) and span(v.get("balanced"))
                    and v.get("status") in STATUS for v in snap["components"].values()))


def remember_history(before, after):
    """Actual stored numeric vintages only, never generate a new observation from a teaser."""
    dates = {}
    for item in (before or {}).get("photo_numeric_history",[]):
        if isinstance(item,dict) and "components" in item and set(item["components"])==set(ORDER) and complete(item):
            dates[item["as_of"]]=item
    for item in (snapshot(before),snapshot(after)):
        if complete(item):
            dates[item["as_of"]]=item
    return [dates[d] for d in sorted(dates)[-26:]]


def make_spec(before, after, notice):
    return {"before":snapshot(before),"after":snapshot(after),
            "history":remember_history(before,after),"notice":notice}


def valid_spec(spec, candidate):
    return isinstance(spec,dict) and bool(str(spec.get("notice") or "").strip()) and spec.get("after")==snapshot(candidate)


def ratio(current, balanced):
    a,b = span(current), span(balanced)
    if not a or not b:
        return "—"
    lo,hi = a[0]/b[1], a[1]/b[0]
    def f(x):
        return f"{x:.2f}".rstrip("0").rstrip(".")
    return f"{f(lo)}배" if f(lo)==f(hi) else f"{f(lo)}~{f(hi)}배"


def change(old, new):
    a,b=span(old.get("current")),span(new.get("current"))
    if not a or not b:
        return "비교 불가",GRAY
    x,y=SEVERITY.get(old.get("status")),SEVERITY.get(new.get("status"))
    signs=[(b[i]>a[i])-(b[i]<a[i]) for i in range(2)]
    if x is not None and y is not None:
        signs.append((y>x)-(y<x))
    signs=set(signs)-{0}
    if signs=={1}: return "악화",RED
    if signs=={-1}: return "개선",GREEN
    if signs=={1,-1}: return "혼재",AMBER
    if old.get("balanced")!=new.get("balanced"): return "기준 변경",AMBER
    return "유지",GRAY


def fonts():
    from PIL import ImageFont
    p=pathlib.Path(FONT_PATH)
    if not p.is_file():
        raise RuntimeError("Korean Noto CJK font unavailable; image not sent")
    return {n:ImageFont.truetype(str(p),size,index=1) for n,size in
            (("title",46),("head",33),("body",30),("table",26),("small",24))}


def safe_url(raw):
    u=urlparse(raw)
    return u.scheme in ("https","http") and bool(u.hostname) and not (u.username or u.password) and not re.search(r"[\s<>]",raw)


class Visible(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text=[]
        self.links=[]
        self.href=None

    def handle_starttag(self,tag,attrs):
        if tag=="a":
            self.href=dict(attrs).get("href","")
            if not safe_url(self.href):
                raise ValueError("unsafe source link in lead-time report")
        elif tag=="br":
            self.text.append("\n")

    def handle_endtag(self,tag):
        if tag=="a" and self.href:
            if self.href not in self.links:
                self.links.append(self.href)
            self.text.append(" [원문]")
            self.href=None

    def handle_data(self,data):
        self.text.append(data)


def wrap(text,font,width):
    # Character-level fallback also wraps Korean text and long unbroken identifiers.
    lines=[]
    for block in text.splitlines() or [""]:
        if not block.strip():
            lines.append("")
            continue
        current=""
        for c in block:
            if current and font.getlength(current+c)>width:
                lines.append(current.rstrip())
                current=c.lstrip()
            else:
                current+=c
        lines.append(current.rstrip())
    return lines


def prepare_pages(spec, notice):
    f=fonts()
    snap=spec["after"]
    links=[snap["source"]] if safe_url(snap.get("source","")) else []
    pages=[{"type":"overview","before":spec["before"],"after":snap,"history":spec["history"],"links":links}]
    # Every original notice line is kept. Links stay clickable in its page caption.
    rows=[]
    urls=[]
    for raw in notice.splitlines():
        parser=Visible()
        parser.feed(raw)
        parser.close()
        if parser.href:
            raise ValueError("unclosed lead-time source link")
        line="".join(parser.text).replace("<<<TELEGRAM_MESSAGE_BREAK>>>","").strip()
        if not line and not parser.links:
            if rows and rows[-1]!="": rows.append("")
            continue
        new_links=[u for u in parser.links if u not in urls]
        wrapped=wrap(line,f["body"],WIDTH-2*MARGIN-10)
        # Keep lines with their own references in the same image.
        if rows and (len(rows)+len(wrapped)>32 or len(urls)+len(new_links)>9):
            pages.append({"type":"details","lines":rows,"links":urls});rows=[];urls=[]
        for u in parser.links:
            if u not in urls: urls.append(u)
        if parser.links:
            refs=" / ".join(str(urls.index(u)+1) for u in parser.links)
            wrapped+=wrap("출처 "+refs,f["body"],WIDTH-2*MARGIN-10)
        while wrapped:
            room=34-len(rows)
            if room<=0:
                pages.append({"type":"details","lines":rows,"links":urls});rows=[];room=34
            rows.extend(wrapped[:room]);wrapped=wrapped[room:]
            if wrapped:
                pages.append({"type":"details","lines":rows,"links":urls});rows=[]
        if len(urls)>12:
            raise ValueError("too many sources on one lead-time image page")
    if rows:
        pages.append({"type":"details","lines":rows,"links":urls})
    if len(pages)==1:
        raise ValueError("empty lead-time notice")
    for i,p in enumerate(pages,1):
        p["page"],p["total"]=i,len(pages)
        p["as_of"]=snap["as_of"]
    return pages


def caption(page):
    title=f"<b>리드타임 이미지 보고 {page['page']}/{page['total']}</b>"
    lines=[title]
    for i,u in enumerate(page["links"],1):
        if not safe_url(u): raise ValueError("invalid image source URL")
        lines.append(f'<a href="{html.escape(u,quote=True)}">출처 {i} · {html.escape(urlparse(u).hostname or "")}</a>')
    out="\n".join(lines)
    visible=html.unescape(re.sub("<[^>]+>","",out))
    if len(visible.encode("utf-16-le"))//2>1024:
        raise ValueError("lead-time caption exceeds Telegram limit")
    return out


def render(page):
    from PIL import Image,ImageDraw
    f=fonts()
    overview=page["type"]=="overview"
    # Keep all rows visible, use multiple detail pages instead of truncation.
    height=1450 if overview else max(420,230+42*len(page["lines"]))
    img=Image.new("RGB",(WIDTH,height),BG);d=ImageDraw.Draw(img)
    def txt(x,y,s,style="body",color=INK):
        d.text((x,y),str(s),font=f[style],fill=color,anchor="lt")
    def fit_text(x,y,s,style="small",color=MUTED,width=WIDTH-2*MARGIN):
        for line in wrap(str(s),f[style],width):
            txt(x,y,line,style,color);y+=33 if style=="small" else 42
        return y
    txt(MARGIN,32,"AI 공급망 리드타임" if overview else "공급망 신규 변화 · 근거","title")
    txt(MARGIN,100,f"{page['as_of'] or '수치일 미확인'}  |  {page['page']}/{page['total']}","small",MUTED)
    if overview:
        a,b=page["before"],page["after"]
        previous=a["components"]
        current=b["components"]
        changes={k:change(previous[k],current[k]) if a["as_of"] else ("비교 불가",GRAY) for k in ORDER}
        n=lambda s:sum(v[0]==s for v in changes.values())
        txt(MARGIN,153,f"악화 {n('악화')}  ·  개선 {n('개선')}  ·  유지 {n('유지')}  ·  혼재/기타 {7-n('악화')-n('개선')-n('유지')}","head")
        txt(MARGIN,202,"직전 "+(a["as_of"] or "미확인")+" / 현재 "+(b["as_of"] or "미확인")+" (주) · 막대: 위 현재 / 아래 균형","small")
        y=250
        xs=(44,224,373,523,666,864,1050)
        d.rounded_rectangle((30,y-8,1170,y+43),radius=9,fill="#e3e9f2")
        for x,s in zip(xs,("품목","직전","현재","균형","균형 대비","수급","변화")):
            txt(x,y+4,s,"table")
        y+=55
        maxv=max([max(span(e.get("current")) or (1,1)) for e in current.values()]+[56])
        for k in ORDER:
            old,cur=previous[k],current[k];direction,color=changes[k]
            d.rounded_rectangle((30,y-3,1170,y+85),radius=9,fill="white")
            status=STATUS.get(cur.get("status"),"미확인")
            severity=RED if cur.get("status")=="Very Tight" else GRAY if cur.get("status")=="Balanced" else AMBER
            for x,value,col in zip(xs,(NAMES[k],label(old.get("current")),label(cur.get("current")),label(cur.get("balanced")),ratio(cur.get("current"),cur.get("balanced")),status,direction),(INK,MUTED,INK,MUTED,INK,severity,color)):
                if f["table"].getlength(value)> (145 if x!=864 else 178):
                    txt(x,y+6,value,"small",col)
                else: txt(x,y+6,value,"table",col)
            for offset,kind,col in ((47,"current",severity),(64,"balanced","#9eafc3")):
                vals=span(cur.get(kind))
                if vals:
                    d.rounded_rectangle((224,y+offset,224+max(5,int(790*vals[1]/maxv)),y+offset+9),radius=4,fill=col)
            va,vb=span(old.get("current")),span(cur.get("current"))
            if va and vb:
                diff=vb[1]-va[1]
                txt(1030,y+49,f"상한 {diff:+d}주" if diff else "상한 유지","small",color)
            y+=96
        y+=8
        txt(MARGIN,y,"과거 저장 수치 추세 · 납기 상한(주), 품목별 축","head");y+=52
        h=[s for s in page.get("history",[]) if complete(s)][-8:]
        if len(h)<2:
            txt(MARGIN,y,"비교 가능한 저장일이 2개 미만: 추세선 생략","small",MUTED);y+=44
        else:
            for i,k in enumerate(ORDER):
                col=i%4;rr=i//4;x=MARGIN+col*280;yy=y+rr*100
                vals=[span(s["components"][k]["current"])[1] for s in h]
                txt(x,yy,f"{NAMES[k]} {vals[0]}→{vals[-1]}","small")
                lo,hi=min(vals),max(vals);pts=[(x+3+j*236/(len(vals)-1),yy+80-(v-lo)*35/max(1,hi-lo)) for j,v in enumerate(vals)]
                d.line(pts,fill=BLUE,width=4)
                for px,py in pts:d.ellipse((px-3,py-3,px+3,py+3),fill=BLUE)
            y+=205
            txt(MARGIN,y,h[0]["as_of"]+" ~ "+h[-1]["as_of"]+" · 실제 저장일 순서","small",MUTED);y+=40
        health={"checked":"조회 성공","partial":"일부 조회 실패","lookup_failed":"조회 실패","not_checked":"미확인"}.get(b["source_health"],"미확인")
        y=fit_text(MARGIN,y,f"수집 {b['last_checked_at_kst']} · {health}")
        y=fit_text(MARGIN,y,"출처 수준: "+(b["source_kind"] or "미확인"))
        if y>height-25:
            # Extend instead of cutting evidence. Geometry is otherwise unchanged.
            bigger=Image.new("RGB",(WIDTH,y+42),BG);bigger.paste(img,(0,0));img=bigger
            d=ImageDraw.Draw(img);y2=y-100
            # Source text may have crossed previous edge; redraw footer on extended canvas.
            footer_start=250+55+96*7+8+52+(205+40 if len(h)>=2 else 44)
            fit_text(MARGIN,footer_start,f"수집 {b['last_checked_at_kst']} · {health}")
            yy=footer_start+33*len(wrap(f"수집 {b['last_checked_at_kst']} · {health}",f["small"],WIDTH-2*MARGIN))
            fit_text(MARGIN,yy,"출처 수준: "+(b["source_kind"] or "미확인"))
    else:
        d.rounded_rectangle((28,143,1172,height-28),radius=20,fill="white")
        y=169
        for line in page["lines"]:
            txt(MARGIN,y,line,"body",INK);y+=42
    if img.width+img.height>10000:
        raise ValueError("image exceeds Telegram dimensions")
    stream=io.BytesIO();img.save(stream,format="PNG",optimize=True)
    blob=stream.getvalue()
    if not blob.startswith(b"\x89PNG\r\n\x1a\n") or len(blob)>9_500_000:
        raise ValueError("invalid or oversized lead-time PNG")
    return blob
