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


DETAIL_KEYS = ("fcbga_equipment_watch","upstation_procurement_watch","gpu_model_supply_watch")


def detail_data(state):
    return {k:copy.deepcopy(state[k]) for k in DETAIL_KEYS if isinstance(state.get(k),dict)}


def make_spec(before, after, notice):
    return {"before":snapshot(before),"after":snapshot(after),
            "history":remember_history(before,after),"notice":notice,
            "detail_data":detail_data(after)}


def valid_spec(spec, candidate):
    return (isinstance(spec,dict) and bool(str(spec.get("notice") or "").strip())
            and spec.get("after")==snapshot(candidate)
            and spec.get("detail_data",{})==detail_data(candidate))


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


def prepare_legacy_pages(spec, notice):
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
    label="HBM 가격·구매량 이미지 보고" if page.get("title","").startswith("[HBM 가격·실제 구매량]") else "리드타임 이미지 보고"
    title=f"<b>{label} {page['page']}/{page['total']}</b>"
    lines=[title]
    for i,u in enumerate(page["links"],1):
        if not safe_url(u): raise ValueError("invalid image source URL")
        lines.append(f'<a href="{html.escape(u,quote=True)}">출처 {i} · {html.escape(urlparse(u).hostname or "")}</a>')
    out="\n".join(lines)
    visible=html.unescape(re.sub("<[^>]+>","",out))
    if len(visible.encode("utf-16-le"))//2>1024:
        raise ValueError("lead-time caption exceeds Telegram limit")
    return out


def render_legacy(page):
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


# V2: direct labels, explicit common bar axis, and charts derived from
# typed observations rather than trying to turn arbitrary prose into a series.
CURRENT_BAR="#2563a6"
BALANCED_BAR="#a3afbf"


def pair_values(value):
    if type(value) is int and 0 < value <= 10000:
        return [value,value]
    if isinstance(value,(tuple,list)) and len(value)==2 and all(type(x) is int for x in value) and 0<value[0]<=value[1]<=10000:
        return list(value)
    return None


def value_text(values,unit):
    a,b=values
    return (str(a) if a==b else f"{a}~{b}")+unit


def bars_card(title, rows, unit, note="", date=""):
    values=[(name,pair_values(v)) for name,v in rows]
    if not values or not all(v for _,v in values):
        return None
    return {"kind":"bars","title":title,"date":date,"unit":unit,
            "rows":[{"label":name,"values":v} for name,v in values],"note":note}


def topic_for(title):
    low=title.lower()
    if "fc-bga" in low and ("장비" in low or "부품" in low or "공급망 후속" in low):
        return "장비·부품 조달 병목"
    if "upstation" in low or "b300 조달 조건" in low:
        return "GPU 조달 조건 · 날짜별 변화"
    if "gpu 모델별" in low or "게이밍 gpu" in low:
        return "GPU 모델별 납기 · 공급 배정"
    if "광통신" in low:
        return "광통신 공급·증설·자금 부담"
    return title or "신규 공급망 변화"


def notice_sections(notice):
    sections=[]
    current={"title":"","facts":[]}
    for raw in notice.splitlines():
        if not raw.strip() or raw.strip()=="<<<TELEGRAM_MESSAGE_BREAK>>>":
            continue
        parser=Visible();parser.feed(raw);parser.close()
        if parser.href: raise ValueError("unclosed lead-time source link")
        line="".join(parser.text).strip()
        if re.fullmatch(r"\s*<b>[^<>]+</b>\s*",raw) and not parser.links:
            if current["facts"]: sections.append(current)
            current={"title":line,"facts":[]}
            continue
        if line or parser.links:
            current["facts"].append({"text":line,"links":parser.links})
    if current["facts"]: sections.append(current)
    return sections


def section_charts(section,data):
    title=section["title"]
    body=" ".join(f["text"] for f in section["facts"])
    topic=topic_for(title)
    cards=[]
    if title.startswith("[HBM 가격·실제 구매량]"):
        for fact in section["facts"]:
            match=re.match(r"• (가격|주문·물량|메모리 절약): (.+?) \| (.+)",fact["text"])
            if match:
                cards.append({"kind":"tag","title":match[1],"date":"","value":match[2],"note":match[3]})
            if len(cards)>=4:
                break
        return cards
    if topic=="장비·부품 조달 병목":
        obs=(data.get("fcbga_equipment_watch") or {}).get("observations") or {}
        if ("생산장비" in title or "가공장비" in body or "제조장비" in body) and ("equipment" in obs):
            e=obs["equipment"]
            a,b=e.get("normal_months"),e.get("reported_months")
            if (type(a) is int and type(b) is int and pair_values(a) and pair_values(b)
                    and re.search(rf"(?<!\d){a}\s*개월",body) and re.search(rf"(?<!\d){b}\s*개월",body)):
                cards.append(bars_card("일부 FC-BGA 제조장비",
                    [("통상 납기",a),("이번 보도",b)],"개월",
                    f"통상 대비 {b-a:+d}개월 · {b/a:.2f}".rstrip("0").rstrip(".")+"배",e.get("as_of","")))
        if ("상류 부품" in title or "일본산 장비 부품" in body) and "japanese_parts" in obs:
            p=obs["japanese_parts"];v=p.get("reported_months")
            if type(v) is int and pair_values(v) and re.search(rf"(?<!\d){v}\s*개월",body) and ("즉시" in body or "즉시" in title):
                cards.append({"kind":"transition","title":"일부 일본산 장비 부품","date":p.get("as_of",""),
                    "left":"즉시 구매","right":f"약 {v}개월","note":"과거 조달 방식 → 이번 조달 기간 · 보도"})
    elif topic=="GPU 조달 조건 · 날짜별 변화":
        hist=(data.get("upstation_procurement_watch") or {}).get("history") or {}
        for item in sorted(hist.values(),key=lambda x:(x.get("date",""),x.get("kind",""))):
            date=item.get("date","");kind=item.get("kind");v=item.get("value") or {}
            # Only chart facts in this due notice; no re-alert of unrelated historical events.
            if not date or date not in body: continue
            if kind=="nvidia_quote":
                c=bars_card("공급업체 견적", [("B300",v.get("B300_weeks")),("B200",v.get("B200_weeks"))],"주","별도 모델 견적 · 공급망 조사",date)
                if c: cards.append(c)
            elif kind=="quick_ship":
                c=bars_card("B300 신속 출하 경로",[("종료 전",v.get("prior_weeks")),("종료 후",v.get("reported_weeks"))],"주","서로 다른 조달 경로 · 공급업체 조사",date)
                if c: cards.append(c)
                elif v.get("status") in ("closed","reopened"):
                    cards.append({"kind":"tag","title":"B300 신속 출하 경로","date":date,"value":"종료" if v["status"]=="closed" else "재개","note":"공급망 조사"})
            elif kind=="price_direction" and v.get("direction") in ("up","down"):
                cards.append({"kind":"tag","title":"B200 · B300 가격 방향","date":date,
                    "value":"가격 상승" if v["direction"]=="up" else "가격 하락",
                    "note":"2027년 2분기 B300 원재료비 반영 견적" if v.get("q2_2027_material_cost_quote") else "시스템 제조업체 보고 · 변동률 미공개"})
            elif kind=="oem_deposit" and type(v.get("pct")) is int and 0<=v["pct"]<=100:
                cards.append({"kind":"percent","title":"OEM GPU 주문 선급금","date":date,
                    "value":v["pct"],"note":"엔비디아→OEM 공급망 조사 · 공식 조건 아님"})
    elif topic=="GPU 모델별 납기 · 공급 배정":
        obs=(data.get("gpu_model_supply_watch") or {}).get("observations") or {}
        if "모델별" in title:
            e=obs.get("new_orders") or {}
            c=bars_card("신규 주문 모델별 납기",[("B300",e.get("B300")),("GB300",e.get("GB300"))],"주","산업 평균·기존 출하와 구분 · 공급망 보도",e.get("as_of",""))
            if c: cards.append(c)
        if "게이밍" in title:
            e=obs.get("gaming_allocation") or {};v=pair_values(e.get("cut_pct"))
            if v:
                cards.append({"kind":"tag","title":"게이밍 GPU 공급 배정 축소","date":e.get("as_of",""),"value":value_text(v,"%"),"note":"축소율 보도 · 기준 물량 미확인"})
    # For other verified notices, show an exact figure with its original line
    # rather than infer units, a baseline, or an unsupported time series.
    if not cards:
        metric=re.compile(r"(?<![\d.])(?:약\s*)?\d[\d,.]*(?:\s*~\s*\d[\d,.]*)?\s*(?:개월|주|%p|%|배|조원|억원|억달러|만달러|달러|명|대)")
        for fact in section["facts"]:
            if fact["links"] and not fact["text"].lstrip().startswith("•"): continue
            hits=metric.findall(fact["text"])
            if not hits: continue
            value=hits[0].strip()
            if len(hits)>1 and "→" in fact["text"]:
                value=hits[0].strip()+" → "+hits[1].strip()
            cards.append({"kind":"tag","title":"원문 기재 수치","date":"","value":value,"note":fact["text"]})
            if len(cards)>=2: break
    return [c for c in cards if c]


def prepare_pages(spec, notice):
    f=fonts()
    snap=spec["after"]
    links=[snap["source"]] if safe_url(snap.get("source","")) else []
    overview=spec.get("include_leadtime_overview",True)
    if type(overview) is not bool:
        raise ValueError("invalid Rubin image overview flag")
    pages=[{"type":"overview","layout_version":2,"before":spec["before"],"after":snap,
            "history":spec["history"],"links":links}] if overview else []
    groups=[]
    for section in notice_sections(notice):
        topic=topic_for(section["title"])
        if not groups or groups[-1]["title"]!=topic:
            groups.append({"title":topic,"sections":[]})
        groups[-1]["sections"].append(section)
    for group in groups:
        page={"type":"details","layout_version":2,"title":group["title"],"cards":[],"sections":[],"links":[],"lines":[]}
        def flush():
            nonlocal page
            if page["sections"]:
                pages.append(page)
            page={"type":"details","layout_version":2,"title":group["title"],"cards":[],"sections":[],"links":[],"lines":[]}
        def estimated(rows,cards):
            # conservative height estimate; actual rendering measures each text block.
            return 220+((cards+1)//2)*280+rows*45
        row_count=0
        for section in group["sections"]:
            charts=section_charts(section,spec.get("detail_data") or {})
            facts=[]
            part_links=[]
            section_rows=0
            # Preserve all source lines and split only at fact boundaries.
            for fact in section["facts"]:
                text=fact["text"]
                n=max(1,len(wrap(text,f["table"],WIDTH-2*MARGIN-60)))+1
                new_links=[u for u in fact["links"] if u not in page["links"] and u not in part_links]
                if len(fact["links"])>9: raise ValueError("too many links in one source line")
                if facts and (estimated(row_count+section_rows+n+4,len(page["cards"])+len(charts))>2350
                              or len(page["links"])+len(part_links)+len(new_links)>9):
                    page["cards"].extend(charts);charts=[]
                    page["sections"].append({"title":section["title"],"facts":facts})
                    page["lines"].extend([section["title"]]+[x["text"] for x in facts])
                    page["links"].extend(u for u in part_links if u not in page["links"])
                    flush();row_count=0;section_rows=0;facts=[];part_links=[]
                elif not facts and page["sections"] and (estimated(row_count+n+4,len(page["cards"])+len(charts))>2350
                              or len(page["links"])+len(new_links)>9):
                    flush();row_count=0
                facts.append(fact)
                part_links.extend(u for u in fact["links"] if u not in part_links and u not in page["links"])
                section_rows+=n
            if facts:
                page["cards"].extend(charts)
                page["sections"].append({"title":section["title"],"facts":facts})
                page["lines"].extend([section["title"]]+[x["text"] for x in facts])
                page["links"].extend(u for u in part_links if u not in page["links"])
                row_count+=section_rows+3
        flush()
    if len(pages)==(1 if overview else 0): raise ValueError("empty image notice")
    if not overview and any(not page.get("title","").startswith("[HBM 가격·실제 구매량]") for page in pages):
        raise ValueError("HBM-only image spec contains unrelated content")
    for i,page in enumerate(pages,1):
        page["page"],page["total"]=i,len(pages)
        page["as_of"]=snap["as_of"]
        page["checked"]=snap["last_checked_at_kst"]
    return pages


def render(page):
    if page.get("layout_version")!=2:
        # Preserve replay of existing immutable v1 delivery journals.
        return render_legacy(page)
    from PIL import Image,ImageDraw
    f=fonts()
    # Allocate a safe working canvas and crop to measured content.
    img=Image.new("RGB",(WIDTH,8000),BG);d=ImageDraw.Draw(img)
    def txt(x,y,s,style="body",color=INK):
        d.text((x,y),str(s),font=f[style],fill=color,anchor="lt")
    def lines(x,y,s,width=WIDTH-2*MARGIN,style="small",color=MUTED,step=None):
        for line in wrap(str(s),f[style],width):
            txt(x,y,line,style,color);y+=step or (35 if style=="small" else 38 if style=="table" else 44)
        return y
    def rect(x,y,w,h,fill="white",radius=16):
        d.rounded_rectangle((x,y,x+w,y+h),radius=radius,fill=fill)
    def legend(x,y,color,label):
        rect(x,y+4,42,14,color,5);txt(x+54,y-2,label,"table")
    def bar(x,y,length,value,scale,color):
        rect(x,y,length,13,"#e7edf3",5)
        if value>0: rect(x,y,max(2,round(length*value/scale)),13,color,5)

    if page["type"]=="overview":
        a,b=page["before"],page["after"]
        comparable=bool(a["as_of"] and b["as_of"] and a["as_of"]<b["as_of"])
        txt(MARGIN,28,"AI 공급망 리드타임","title")
        txt(MARGIN,92,f"수치 기준 {b['as_of'] or '미확인'}  |  {page['page']}/{page['total']}","small",MUTED)
        if comparable:
            changes={k:change(a["components"][k],b["components"][k]) for k in ORDER}
            counts=[sum(x[0]==v for x in changes.values()) for v in ("악화","개선","유지")]
            txt(MARGIN,145,f"악화 {counts[0]}  ·  개선 {counts[1]}  ·  유지 {counts[2]}  ·  기타 {7-sum(counts)}","head")
        else:
            changes={k:("비교 보류",GRAY) for k in ORDER}
            txt(MARGIN,145,("동일 수치 기준일 · 주간 비교 보류" if a["components"]==b["components"] else "동일 기준일 수치 정정/갱신 · 주간 비교 보류") if a["as_of"] and a["as_of"]==b["as_of"] else "별도 직전 수치 미확인 · 비교 보류","head",AMBER)
        txt(MARGIN,194,f"직전 수치일 {a['as_of'] or '미확인'} / 현재 수치일 {b['as_of'] or '미확인'}","small",MUTED)
        current=b["components"]
        maxv=max([max(span(e.get(k)) or (1,1)) for e in current.values() for k in ("current","balanced")]+[10])
        scale=((maxv+9)//10)*10
        legend(MARGIN,248,CURRENT_BAR,"현재 납기")
        legend(355,248,BALANCED_BAR,"균형 납기")
        txt(680,248,f"공통 축 0~{scale}주","table")
        txt(MARGIN,285,"막대 길이 = 범위 상한(주) · 균형 대비 = 가능한 최소~최대 배수","small",MUTED)
        y=334
        xs=(44,222,365,515,655,842,1038)
        rect(28,y-8,1144,48,"#e3e9f2",9)
        for x,v in zip(xs,("품목","직전 납기","현재 납기","균형 납기","균형 대비","수급 상태","변화")):txt(x,y+3,v,"small")
        y+=53
        for k in ORDER:
            old,cur=a["components"][k],current[k];direction,color=changes[k]
            rect(28,y-3,1144,116,"white",10)
            status=STATUS.get(cur.get("status"),"미확인")
            severity=RED if cur.get("status")=="Very Tight" else GRAY if cur.get("status")=="Balanced" else AMBER
            for x,val,col in zip(xs,(NAMES[k],label(old.get("current")),label(cur.get("current")),label(cur.get("balanced")),ratio(cur.get("current"),cur.get("balanced")),status,direction),(INK,MUTED,INK,MUTED,INK,severity,color)):
                txt(x,y+6,val,"table" if f["table"].getlength(val)<=140 else "small",col)
            for offset,field,name,col in ((49,"current","현재 납기",CURRENT_BAR),(82,"balanced","균형 납기",BALANCED_BAR)):
                txt(222,y+offset-5,name,"small",INK)
                vals=span(cur.get(field))
                if vals:
                    bar(375,y+offset+2,520,vals[1],scale,col);txt(913,y+offset-5,f"{vals[1]}주","small",INK)
                else:txt(375,y+offset-5,"미확인","small",MUTED)
            va,vb=span(old.get("current")),span(cur.get("current"))
            if comparable and va and vb:
                diff=vb[1]-va[1];txt(1038,y+55,f"{diff:+d}주" if diff else "상한 유지","small",color)
            y+=124
        y+=12
        txt(MARGIN,y,"실제 저장 수치 추세 · 납기 상한(주)","head");y+=52
        hist=[x for x in page.get("history",[]) if complete(x)][-8:]
        if len(hist)<2:
            txt(MARGIN,y,"서로 다른 수치 기준일 2개 미만 · 추세선 생략","small",MUTED);y+=46
        else:
            for i,k in enumerate(ORDER):
                x=MARGIN+(i%4)*280;yy=y+(i//4)*114
                vals=[span(h["components"][k]["current"])[1] for h in hist]
                txt(x,yy,f"{NAMES[k]}  {vals[0]}→{vals[-1]}","small")
                lo,hi=min(vals),max(vals);txt(x,yy+31,f"품목별 축 {lo}~{hi}","small",MUTED)
                points=[(x+3+j*236/(len(vals)-1),yy+100-(v-lo)*30/max(1,hi-lo)) for j,v in enumerate(vals)]
                d.line(points,fill=CURRENT_BAR,width=4)
                for px,py in points:d.ellipse((px-3,py-3,px+3,py+3),fill=CURRENT_BAR)
            y+=232
            txt(MARGIN,y,hist[0]["as_of"]+" ~ "+hist[-1]["as_of"]+" · 확인된 수치일 순서","small",MUTED);y+=40
        health={"checked":"조회 성공","partial":"일부 조회 실패","lookup_failed":"조회 실패","not_checked":"미확인"}.get(b["source_health"],"미확인")
        y=lines(MARGIN,y,"자료 조회 "+b["last_checked_at_kst"]+" · "+health)
        y=lines(MARGIN,y,"수치 확인 근거: "+(b["source_kind"] or "미확인"))
    else:
        price_volume=page.get("title","").startswith("[HBM 가격·실제 구매량]")
        txt(MARGIN,28,"HBM 가격·구매량" if price_volume else "공급망 신규 변화","title")
        txt(1040,39,f"{page['page']}/{page['total']}","small",MUTED)
        y=lines(MARGIN,90,page["title"],style="head",color=INK,step=46)
        y=lines(MARGIN,y+10,"동일 대상·제품·기간만 비교 · 전망/계약/출하 구분" if price_volume else "사건일·단위는 카드별 표기 · 산업 평균 납기와 별도")
        y+=20
        cards=page.get("cards") or []
        if cards:
            # Two-column numerical panels; no sentence-only image for known metrics.
            cw=548
            for start in range(0,len(cards),2):
                batch=cards[start:start+2]
                measured=[]
                for card in batch:
                    note=card.get("note","")
                    header=19+38*len(wrap(card["title"],f["table"],cw-40))+(35*len(wrap(card["date"],f["small"],cw-40)) if card.get("date") else 0)
                    kind=card["kind"]
                    content=60*len(card["rows"])+34 if kind=="bars" else 104 if kind=="transition" else 124 if kind=="percent" else 18+46*len(wrap(card["value"],f["head"],cw-40))
                    measured.append(max(235,header+content+5+35*len(wrap(note,f["small"],cw-40))+20))
                h=max(measured)
                for j,card in enumerate(batch):
                    x=MARGIN+j*(cw+16)
                    rect(x,y,cw,h,"white",18)
                    yy=y+19
                    yy=lines(x+20,yy,card["title"],cw-40,"table",INK)
                    if card.get("date"):yy=lines(x+20,yy,card["date"],cw-40,"small",MUTED)
                    kind=card["kind"]
                    if kind=="bars":
                        vals=card["rows"];mx=max(r["values"][1] for r in vals)
                        for i,r in enumerate(vals):
                            color=(BALANCED_BAR if i==0 else CURRENT_BAR) if r["label"] in ("통상 납기","이번 보도","종료 전","종료 후") else CURRENT_BAR
                            txt(x+20,yy,r["label"],"small")
                            txt(x+300,yy,value_text(r["values"],card["unit"]),"table",INK)
                            bar(x+20,yy+37,cw-44,r["values"][1],mx,color)
                            yy+=60
                        txt(x+20,yy,f"카드 내 공통 축 0~{mx}{card['unit']} · 상한","small",MUTED);yy+=34
                    elif kind=="transition":
                        rect(x+20,yy+8,215,78,"#eef2f6",10);rect(x+cw-235,yy+8,215,78,"#e5effb",10)
                        txt(x+30,yy+30,card["left"],"head",MUTED);txt(x+244,yy+30,"→","head",INK)
                        txt(x+cw-225,yy+30,card["right"],"head",CURRENT_BAR);yy+=104
                    elif kind=="percent":
                        txt(x+20,yy,f"약 {card['value']}%","title",CURRENT_BAR);yy+=62
                        bar(x+20,yy,cw-44,card["value"],100,CURRENT_BAR);yy+=26
                        txt(x+20,yy,"0%","small",MUTED);txt(x+cw-95,yy,"100%","small",MUTED);yy+=36
                    else:
                        yy=lines(x+20,yy+8,card["value"],cw-40,"head",CURRENT_BAR,46);yy+=10
                    yy=lines(x+20,yy+5,card.get("note",""),cw-40,"small",MUTED)
                    if yy>y+h-8: raise ValueError("lead-time graphic card clipped")
                y+=h+18
        for section in page.get("sections",[]):
            fact_lines=[]
            for fact in section["facts"]:
                raw=fact["text"]
                if fact["links"]:
                    refs=" / ".join(str(page["links"].index(u)+1) for u in fact["links"])
                    raw+="  [출처 "+refs+"]"
                fact_lines.append(raw)
            title_rows=wrap(section["title"] or "확인 근거",f["head"],WIDTH-2*MARGIN-40)
            body_rows=[wrap(v,f["table"],WIDTH-2*MARGIN-56) for v in fact_lines]
            height=36+44*len(title_rows)+sum(38*len(r)+10 for r in body_rows)+20
            rect(MARGIN,y,WIDTH-2*MARGIN,height,"white",16)
            yy=y+18
            for v in title_rows:txt(MARGIN+18,yy,v,"head",INK);yy+=44
            for rows in body_rows:
                yy+=6
                for v in rows:txt(MARGIN+24,yy,v,"table",INK);yy+=38
                yy+=4
            y+=height+16
        y=lines(MARGIN,y+3,"출처 링크는 사진 설명에서 확인 · 관측일/보도일 기준, 확정 계약과 구분")
    if y+36>=img.height or WIDTH+y+36>10000: raise ValueError("lead-time image exceeds safe dimensions")
    img=img.crop((0,0,WIDTH,y+36))
    stream=io.BytesIO();img.save(stream,format="PNG",optimize=True)
    blob=stream.getvalue()
    if not blob.startswith(b"\x89PNG\r\n\x1a\n") or len(blob)>9_500_000:raise ValueError("invalid or oversized lead-time PNG")
    return blob
