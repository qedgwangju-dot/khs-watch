"""Image delivery for the main memory watcher only.

No collection, event detection or durable delivery keys are changed here.
The combined guarded HTML remains the existing semantic-deduplication input.
All images are rendered before any Telegram request. Source/routing/render
failure can fall back to legacy text before sending, never after an uncertain
network request.
"""
from __future__ import annotations

import hashlib
import html
import json
import pathlib
import re
import sys
import urllib.parse
import urllib.request
import uuid
from html.parser import HTMLParser

OUT = pathlib.Path("out")
MAIN = OUT / "memory_spot_cycle_watch_telegram.txt"
SNAPSHOT = OUT / "memory_alert_image_source.txt"
ROUTE = OUT / "memory_alert_image_route.json"
ATTEMPTS = OUT / "memory_alert_image_delivery_attempts.json"
BREAK = "<<<TELEGRAM_MESSAGE_BREAK>>>"
BOUNDARY = "__MEMORY_IMAGE_ROUTING_BOUNDARY_6b32ea__"
FONT_REGULAR = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
FONT_BOLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
WIDTH, MAX_HEIGHT = 1200, 1860
PAD, TOP, FOOT = 56, 176, 82


def digest(value):
    return hashlib.sha256(value.strip().encode("utf-8")).hexdigest()


def snapshot(main=MAIN, dest=SNAPSHOT):
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(main.read_text(encoding="utf-8") if main.exists() else "", encoding="utf-8")


def split_guarded(raw, primary, enforce):
    """Verify producer boundary and preserve EXACT legacy guarded combined body.

    Other watchers use append-only writes. The marker is used in a temporary
    string, never transmitted, and removed before comparing canonical content.
    """
    canonical = enforce(raw)
    primary = primary.strip()
    if not primary:
        return canonical, "", canonical.strip(), "text_only"
    if raw.strip() == primary:
        return canonical, canonical.strip(), "", "image_only"
    if (not raw.startswith(primary) or not raw[len(primary):].startswith("\n")
            or BOUNDARY in raw):
        return canonical, "", canonical.strip(), "boundary_fallback_text"
    boundary = len(primary) + 1
    marked = raw[:boundary] + BOUNDARY + "\n" + raw[boundary:]
    checked = enforce(marked)
    delim = BOUNDARY + "\n"
    if checked.count(delim) != 1:
        return canonical, "", canonical.strip(), "boundary_fallback_text"
    first, rest = checked.split(delim, 1)
    if first + rest != canonical:
        return canonical, "", canonical.strip(), "boundary_fallback_text"
    # The final combined FX guard may append a common basis line at the end.
    # Keep that line unchanged in the other watchers' text and repeat ONLY
    # that metadata in the memory image if its own section lacks the basis.
    image = first.strip()
    fx = [x for x in rest.splitlines() if x.startswith("환율 기준:")]
    for line in fx:
        if line not in image.splitlines():
            image += "\n" + line
    return canonical, image, rest.strip(), "mixed"


def prepare(main=MAIN, source=SNAPSHOT, route=ROUTE, enforce=None):
    if not main.exists():
        return
    if enforce is None:
        from currency_krw_guard import enforce_text
        enforce = enforce_text
    raw = main.read_text(encoding="utf-8")
    primary = source.read_text(encoding="utf-8") if source.exists() else ""
    canonical, image, other, mode = split_guarded(raw, primary, enforce)
    main.write_text(canonical, encoding="utf-8")
    route.write_text(json.dumps({"digest": digest(canonical), "image_html": image,
                                 "other_html": other, "route": mode},
                                ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print("memory_image_route_prepared="+mode)


def split_message(value, limit=3900):
    # Existing text split semantics, unchanged for the non-memory watchers.
    chunks = []
    for segment in value.split(BREAK):
        current = ""
        for line in segment.strip().splitlines():
            candidate = line if not current else current + "\n" + line
            if len(candidate) <= limit:
                current = candidate
            else:
                if current:
                    chunks.append(current)
                current = line
        if current:
            chunks.append(current)
    return chunks


class LineParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.links = [], []
        self.anchor = None
        self.anchor_parts = []
        self.bold = False

    def handle_starttag(self, tag, attrs):
        if tag in ("b", "strong"):
            self.bold = True
        if tag == "a":
            href = dict(attrs).get("href") or ""
            u = urllib.parse.urlparse(href)
            if u.scheme not in ("http","https") or not u.hostname:
                raise ValueError("unsupported_source_link")
            self.anchor, self.anchor_parts = href, []
        elif tag == "br":
            self.handle_data(" ")
        elif tag not in ("b","strong","i","em","u","ins","s","strike","del","code",
                         "pre","blockquote","span","tg-spoiler","tg-emoji"):
            raise ValueError("unsupported_telegram_html:"+tag)

    def handle_data(self, data):
        self.parts.append(data)
        if self.anchor:
            self.anchor_parts.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor:
            label = "".join(self.anchor_parts).strip() or "원문"
            self.links.append((label,self.anchor))
            self.anchor = None

    def finish(self):
        if self.anchor:
            raise ValueError("unterminated_link")
        plain = "".join(self.parts)
        known = {u for _,u in self.links}
        for url in re.findall(r'https?://[^\s<>"\']+',plain):
            url = url.rstrip(".,;)]")
            if url and url not in known:
                self.links.append(("원문",url))
                known.add(url)
        return plain, self.links, self.bold


def parsed_lines(value):
    for segment in value.split(BREAK):
        if not segment.strip():
            continue
        for raw in segment.strip().splitlines():
            parser = LineParser()
            parser.feed(raw)
            parser.close()
            plain, links, bold = parser.finish()
            stripped = plain.strip()
            is_title = (stripped.startswith("[") and stripped.endswith("]"))
            is_section = (bold and len(stripped)<=100) or stripped.startswith("■")
            yield plain, links, "title" if is_title else "section" if is_section else "body"
        yield None, [], "break"


def _fonts():
    from PIL import ImageFont
    for path in (FONT_REGULAR,FONT_BOLD):
        if not pathlib.Path(path).is_file():
            raise FileNotFoundError("Korean Noto CJK font missing")
    return {"title":ImageFont.truetype(FONT_BOLD,43,index=1),
            "section":ImageFont.truetype(FONT_BOLD,36,index=1),
            "body":ImageFont.truetype(FONT_REGULAR,32,index=1),
            "small":ImageFont.truetype(FONT_REGULAR,25,index=1),
            "header":ImageFont.truetype(FONT_BOLD,40,index=1)}


def _wrap(draw, text, font, width):
    """Wrap by measured pixel widths, preserving every character and space."""
    if not text:
        return [""]
    result, current = [], ""
    # Korean has no mandatory word spaces; split on whitespace/words and
    # split long tokens (including source URLs) by individual characters.
    for token in re.findall(r"\s+|\S+", text):
        if draw.textlength(current+token,font=font)<=width:
            current+=token
            continue
        if current:
            result.append(current)
            current=""
        if draw.textlength(token,font=font)<=width:
            current=token
        else:
            for ch in token:
                if current and draw.textlength(current+ch,font=font)>width:
                    result.append(current)
                    current=""
                current+=ch
    if current:
        result.append(current)
    return result


def _caption(links, page, count):
    unique = {}
    for label,url in links:
        unique.setdefault(url,label)
    result = [f"메모리·GPU 수급 보고서 {page}/{count}"]
    visible = result[0]
    for url,label in unique.items():
        label = label.strip().replace("\n"," ")[:60] or "원문"
        result.append(f'<a href="{html.escape(url,quote=True)}">{html.escape(label)}</a>')
        visible += "\n"+label
    if len(visible.encode("utf-16-le"))//2>950:
        raise ValueError("source_caption_too_long")
    return "\n".join(result)


def _number(value):
    import math
    return type(value) in (int,float) and math.isfinite(value)


def dashboard_charts(value, state=None):
    """Only explicitly comparable series. Reference values are dated forecasts,
    never promoted to new observations or used for detection/deduplication."""
    rows=list(parsed_lines(value))
    charts=[]
    # The producer declares the observation date and 7d/30d columns.
    gpu=False
    observation=""
    models=[]
    for plain, _, kind in rows:
        if plain is None:
            gpu=False
            continue
        if kind=="title":
            gpu="GPU 실제 임대 거래지수" in plain
        if not gpu:
            continue
        if plain.startswith("관측일:"):
            observation=plain
        match=re.fullmatch(r"\s*•\s*(H100 SXM|H200|B200|B300):\s*(.+?)\s*/\s*([+\-−]?\d+(?:\.\d+)?)%\s*/\s*([+\-−]?\d+(?:\.\d+)?)%\s*",plain)
        if match:
            name,price,week,month=match.groups()
            models.append((name,price,float(week.replace("−","-")),float(month.replace("−","-"))))
    if observation and models:
        charts.append({"kind":"gpu","title":"모델별 실제 GPU 임대 거래지수",
                       "basis":observation+" · 변화율은 동일 지수 기준",
                       "rows":models,"links":[]})
    # Only render a dated, explicitly labelled, complete series emitted by
    # the verified producer. Do not synthesize missing observations.
    shipment=[]; server_section=False; share_section=False
    for plain,_,kind in rows:
        if plain is None:
            server_section=False;share_section=False;continue
        if kind=="title":
            server_section="TrendForce AI 서버 출하·설비투자 전망 하향 — 12/4" in plain
            share_section="샌디스크 NAND 수요·기업용 SSD 계약 — 12/2 UBS" in plain
        if server_section:
            m=re.fullmatch(r"\s*•\s*(20\d{2}):\s*([\d,]+)천 대\s*/\s*\+(\d+(?:\.\d+)?)%\s*/\s*(과거값|추정|전망)\s*",plain)
            if m:
                shipment.append((int(m[1]),int(m[2].replace(",","")),float(m[3]),m[4]))
        if share_section:
            m=re.fullmatch(r"한눈에:\s*데이터센터 NAND 시장 비중 약 (\d+)% → 1~2년 내 약 (\d+)% 전망",plain.strip())
            if m and 0<=int(m[1])<=100 and 0<=int(m[2])<=100:
                charts.append({"kind":"nand_share","title":"데이터센터 NAND 시장 비중",
                               "basis":"샌디스크 12/2 경영진 추정·전망 · 시장 전체 · 정확한 분모 미공개",
                               "rows":[("현재 추정",int(m[1])),("1~2년 전망",int(m[2]))],"links":[]})
    if ([x[0] for x in shipment]==list(range(2023,2029))
            and [x[3] for x in shipment]==["과거값"]*3+["추정"]+["전망"]*2
            and all(x[1]>0 and 0<=x[2]<=100 for x in shipment)
            and all(abs((b[1]/a[1]-1)*100-b[2])<0.15 for a,b in zip(shipment,shipment[1:]))):
        charts.insert(0,{"kind":"shipments","title":"글로벌 AI 서버 출하량·성장률",
                         "basis":"첨부 TrendForce 2026.12 차트 · 과거값 / 추정 / 전망 · 천 대",
                         "rows":shipment,"links":[]})
    nomura=[]; nomura_section=False
    for plain,_,kind in rows:
        if plain is None:
            nomura_section=False;continue
        if kind=="title":
            nomura_section="노무라 범용 D램 평균판매단가·장기계약 상하한 — 12/3" in plain
        if nomura_section:
            m=re.fullmatch(r"\s*•\s*범용 D램 ASP (20\d{2})F:\s*([+\-−]\d+)%\s*",plain)
            if m:nomura.append((m[1]+"F",int(m[2].replace("−","-"))))
    if [y for y,_ in nomura]==["2026F","2027F","2028F"] and all(-100<=v<=1000 for _,v in nomura):
        charts.insert(0,{"kind":"nomura_asp","title":"범용 D램 평균판매단가 전망",
                         "basis":"노무라 12/3 제공 메모 · 전년비(%) · 원본 리서치 미확인",
                         "rows":nomura,"links":[]})
    radar=[]; radar_section=False
    for plain,_,kind in rows:
        if plain is None:
            radar_section=False;continue
        if kind=="title":
            radar_section="TrendForce 주간 AI 부품 수급·납기 변화" in plain
        if radar_section:
            m=re.fullmatch(r"\s*•\s*(GPU|CPU|DRAM|eSSD|HDD|ABF|MLCC):\s*(\d+)(?:~(\d+))?주\s*→\s*(\d+)(?:~(\d+))?주\s*/\s*(균형|부족|완화|심각한 부족)\s*",plain)
            if m:
                radar.append((m[1],int(m[2]),int(m[3] or m[2]),int(m[4]),int(m[5] or m[4]),m[6]))
    if [x[0] for x in radar]==["GPU","CPU","DRAM","eSSD","HDD","ABF","MLCC"] and all(0<a<=b<=150 and 0<c<=d<=150 for _,a,b,c,d,_ in radar):
        charts.insert(0,{"kind":"radar_weeks","title":"AI 핵심 부품 7종 납기 변화",
                         "basis":"메리츠 재전달 기준 · 유료 원표 미확인 · 주 단위, 범위 상한 막대",
                         "rows":radar,"links":[]})
    # A qualitative NAND/DRAM alert may have no price measurement at all.
    # Use the persisted, previously validated TrendForce table ONLY as context.
    # Do not connect forecasts into a time series, or mix different sources.
    if state is None:
        try:
            state=json.loads(pathlib.Path("data/memory_spot_cycle_watch_state.json").read_text(encoding="utf-8"))
        except (OSError,ValueError):
            state={}
    ref=state.get("trendforce_3q4q_pace") if isinstance(state,dict) else None
    plain="\n".join(x[0] or "" for x in rows)
    if isinstance(ref,dict) and ref.get("source")=="TrendForce" and re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?",str(ref.get("as_of",""))) and str(ref.get("source_url","")).startswith("https://www.trendforce.com/"):
        specs=[]
        if re.search(r"NAND|eSSD|기업용 SSD|Enterprise SSD|낸드",plain,re.I):
            specs.extend([("전체 NAND · 3Q","q3_total_nand"),("전체 NAND · 4Q","q4_total_nand"),("기업용 SSD · 4Q","q4_enterprise_ssd")])
        if re.search(r"DRAM|디램|DDR",plain,re.I):
            specs.extend([("범용 DRAM · 3Q","q3_conventional_dram"),("범용 DRAM · 4Q","q4_conventional_dram")])
        if re.search(r"\bHBM\b|고대역폭",plain,re.I):
            specs.extend([("HBM 혼합 · 3Q","q3_hbm_blended"),("HBM 혼합 · 4Q","q4_hbm_blended")])
        ranges=[]
        for label,key in specs:
            lo,hi=ref.get(key+"_min_pct"),ref.get(key+"_max_pct")
            if _number(lo) and _number(hi) and 0<=lo<=hi<=500:
                ranges.append((label,lo,hi))
        if ranges:
            charts.append({"kind":"range","title":"참고 · 기존 메모리 계약가격 전망",
                           "basis":str(ref["as_of"])+" TrendForce 전망 · 2026년 분기 전분기비 · 신규 실측 아님",
                           "rows":ranges,"links":[("기존 TrendForce 전망 근거",ref["source_url"])]})
    return charts


def render_pages(value, out=OUT):
    from PIL import Image, ImageDraw, ImageFont
    fonts=_fonts()
    fonts["metric"]=ImageFont.truetype(FONT_BOLD,52,index=1)
    fonts["label"]=ImageFont.truetype(FONT_BOLD,28,index=1)
    fonts["chart"]=ImageFont.truetype(FONT_REGULAR,27,index=1)
    probe=ImageDraw.Draw(Image.new("RGB",(WIDTH,10)))
    navy="#14253E"; ink="#182D43"; muted="#53677D"; blue="#286BA2"; amber="#A76A24"
    bg="#F0F4FA"; white="#FFFFFF"; grid="#DFE6EE"
    left=PAD-8; right=WIDTH-PAD+8; inner=right-left-48
    pages=[]; blocks=[]; links=[]; used=TOP
    rows=list(parsed_lines(value))
    source_count=len({u for _,ls,_ in rows for _,u in ls})
    body="\n".join(p or "" for p,_,_ in rows)
    count=re.search(r"핵심 변화\s*(\d+)건",body)
    observed=next((p.strip() for p,_,_ in rows if p and p.strip().startswith(("조회 ","관측일:","보도 기준:","기준일:"))),"기준일은 본문 참조")
    headline=next((p.split("한눈에:",1)[1].strip() for p,_,_ in rows if p and p.startswith("한눈에:")),None)
    title=next((p.strip("[] ") for p,_,k in rows if p and k=="title"),"메모리·GPU 수급 변화")
    charts=dashboard_charts(value)
    def finish():
        nonlocal blocks,links,used
        if blocks:
            pages.append((blocks,links,used))
        blocks=[]; links=[]; used=TOP
    def add(block, newlinks, cost):
        nonlocal used
        if blocks and (used+cost+FOOT>MAX_HEIGHT or len({u for _,u in links+newlinks})>10):
            finish()
        if used+cost+FOOT>MAX_HEIGHT or len({u for _,u in newlinks})>10:
            raise ValueError("oversized_dashboard_block")
        blocks.append((block,cost));links.extend(newlinks);used+=cost

    add(("overview",count.group(1)+"건" if count else "본문 참조",str(source_count)+"개",observed),[],158)
    summary=headline or title
    summary_lines=_wrap(probe,summary,fonts["section"],inner)
    for i in range(0,len(summary_lines),12):
        chunk=summary_lines[i:i+12]
        add(("card","이번 핵심 변화" if i==0 else "핵심 변화 · 계속",chunk,"summary"),[],82+len(chunk)*52)

    # Put compact comparable charts before detailed evidence. Split reference
    # charts into at most 4 rows, preserving a common scale per chart.
    for chart in charts:
        if chart["kind"]=="radar_weeks":
            add(("radar_weeks",chart),chart["links"],795)
        elif chart["kind"]=="nomura_asp":
            add(("nomura_asp",chart),chart["links"],360)
        elif chart["kind"]=="shipments":
            add(("shipments",chart),chart["links"],610)
        elif chart["kind"]=="nand_share":
            add(("nand_share",chart),chart["links"],306)
        elif chart["kind"]=="gpu":
            for start in range(0,len(chart["rows"]),4):
                part={**chart,"rows":chart["rows"][start:start+4]}
                add(("gpu",part),chart["links"],122+len(part["rows"])*133)
        else:
            maximum=max(10,max(hi for _,_,hi in chart["rows"]))
            for start in range(0,len(chart["rows"]),4):
                part={**chart,"rows":chart["rows"][start:start+4],"max":maximum}
                add(("range",part),chart["links"],158+len(part["rows"])*78)
    if not re.search(r"\d(?:\.\d+)?\s*(?:%|달러|억원|조원|GB|TB|대|개|주|개월)",body):
        add(("card","신규 정량지표",["이번 원문 요약에 비교 가능한 신규 수치 없음","과거 전망은 참고값이며 신규 가격·주문 변화로 판정하지 않음"],"note"),[],178)

    # Keep the entire guarded source report, with headings and interpretation
    # grouped into white cards. Links remain in the captions of their pages.
    group=[]; group_links=[]; group_title="근거 및 상세"; style="detail"
    def flush():
        nonlocal group,group_links
        if group:
            start=0
            while start<len(group):
                chunk=group[start:start+19]
                end=start+len(chunk)
                ls=[link for _,line_links in chunk for link in line_links]
                lines=[line for line,_ in chunk]
                add(("card",group_title if start==0 else group_title+" · 계속",lines,style),ls,76+len(lines)*46)
                start=end
        group=[];group_links=[]
    for plain,ls,kind in rows:
        if plain is None:
            flush();group_title="근거 및 상세";style="detail"
            continue
        if not plain.strip():
            continue
        stripped=plain.strip()
        # The overview already preserves the title, query and headline.
        if stripped==title or stripped.strip("[] ")==title or stripped==observed or (headline is not None and stripped=="한눈에: "+headline):
            if not ls: continue
        if kind in ("title","section") and not stripped.startswith("※"):
            flush()
            group_title="상세 변화" if kind=="title" else "변화 근거"
            style="detail"
        elif re.match(r"^(의미|해석|실적 의미|원인|공급|역풍|위험|다음 확인|검증|확인 수준|기준 구분|성격|환율 기준)\s*:",stripped):
            flush()
            group_title=stripped.split(":",1)[0]
            style="note" if group_title in ("역풍","위험","검증","확인 수준","기준 구분") else "detail"
        for n,line in enumerate(_wrap(probe,plain,fonts["body"],inner)):
            # Attach sources to the final wrapped line only.
            group.append((line,[]))
        if ls and group:
            line,_=group[-1];group[-1]=(line,ls)
        if len(group)>=19 or len({u for _,ll in group for _,u in ll})>=8:
            flush()
    flush();finish()
    if not pages:
        raise ValueError("empty_image_report")
    out=pathlib.Path(out);out.mkdir(parents=True,exist_ok=True)
    result=[]
    for index,(page,ls,height) in enumerate(pages,1):
        im=Image.new("RGB",(WIDTH,max(410,height+FOOT)),bg)
        d=ImageDraw.Draw(im)
        d.rectangle((0,0,WIDTH,134),fill=navy)
        d.text((PAD,20),"메모리·GPU 수급 대시보드",font=fonts["header"],fill=white)
        d.text((PAD,84),"신규 사건 · 정량 비교 · 확인 수준",font=fonts["small"],fill="#C9DAEC")
        y=TOP
        def card(h,fill=white):
            d.rounded_rectangle((left,y,right,y+h-12),radius=20,fill=fill)
        for block,h in page:
            kind=block[0]
            if kind=="overview":
                _,n,s,when=block
                mid=WIDTH//2
                for x0,x1,label,val in ((left,mid-8,"이번 감지 건수",n),(mid+8,right,"원문 링크 수",s)):
                    d.rounded_rectangle((x0,y,x1,y+106),radius=16,fill=white)
                    d.text((x0+22,y+10),label,font=fonts["label"],fill=muted)
                    d.text((x0+22,y+43),val,font=fonts["metric"],fill=navy)
                for k,line in enumerate(_wrap(d,when,fonts["small"],right-left-24)[:1]):
                    d.text((left+8,y+115),line,font=fonts["small"],fill=muted)
            elif kind=="card":
                _,label,lines,mode=block
                card(h,"#E6EEF7" if mode=="summary" else "#FFF8EC" if mode=="note" else white)
                d.text((left+24,y+12),label,font=fonts["label"],fill=amber if mode=="note" else blue)
                f=fonts["section"] if mode=="summary" else fonts["body"]
                step=52 if mode=="summary" else 46
                for j,line in enumerate(lines):
                    d.text((left+24,y+51+j*step),line,font=f,fill=ink)
            elif kind=="radar_weeks":
                chart=block[1];card(h)
                d.text((left+24,y+12),chart["title"],font=fonts["section"],fill=navy)
                d.text((left+24,y+63),chart["basis"],font=fonts["small"],fill=muted)
                x0=left+245;x1=right-190;mx=max(60,max(max(b,e) for _,a,b,c,e,s in chart["rows"]))
                for n,(label,a,b,c,e,status) in enumerate(chart["rows"]):
                    yy=y+117+n*89
                    d.text((left+24,yy),label,font=fonts["label"],fill=navy)
                    d.text((left+24,yy+35),status,font=fonts["small"],fill=amber if status=="심각한 부족" else muted)
                    for j,(lo,hi,color) in enumerate(((a,b,"#9CA9B8"),(c,e,amber if status=="심각한 부족" else blue))):
                        z=yy+j*32
                        d.rounded_rectangle((x0,z+4,x1,z+21),radius=5,fill=grid)
                        d.rounded_rectangle((x0,z+4,x0+(x1-x0)*hi/mx,z+21),radius=5,fill=color)
                        val=str(lo) if lo==hi else f"{lo}~{hi}"
                        d.text((right-24,z),val+"주",font=fonts["chart"],fill=color,anchor="ra")
                d.text((x0,y+749),"전주: 회색 · 금주: 파랑/갈색",font=fonts["small"],fill=muted)
            elif kind=="nomura_asp":
                chart=block[1];card(h)
                d.text((left+24,y+12),chart["title"],font=fonts["section"],fill=navy)
                d.text((left+24,y+63),chart["basis"],font=fonts["small"],fill=muted)
                lo=min(-30,min(v for _,v in chart["rows"]));hi=max(30,max(v for _,v in chart["rows"]))*1.1
                x0=left+240;x1=right-150
                px=lambda v:x0+(x1-x0)*(v-lo)/(hi-lo)
                for n,(label,v) in enumerate(chart["rows"]):
                    yy=y+120+n*68
                    d.text((left+24,yy),label,font=fonts["label"],fill=ink)
                    d.rounded_rectangle((x0,yy+6,x1,yy+32),radius=6,fill=grid)
                    zero=px(0);end=px(v);color=blue if v>=0 else amber
                    d.line((zero,yy,zero,yy+39),fill="#8398AD",width=2)
                    if v:d.rectangle((min(zero,end),yy+6,max(zero,end),yy+32),fill=color)
                    d.text((right-22,yy),f"{v:+d}%",font=fonts["label"],fill=color,anchor="ra")
                d.text((px(0),y+321),"0%",font=fonts["small"],fill=muted,anchor="ma")
                d.text((x1,y+321),f"{hi:.0f}%",font=fonts["small"],fill=muted,anchor="ra")
            elif kind=="shipments":
                chart=block[1];card(h)
                d.text((left+24,y+12),chart["title"],font=fonts["section"],fill=navy)
                d.text((left+24,y+63),chart["basis"],font=fonts["small"],fill=muted)
                d.text((left+24,y+109),"출하량(천 대)",font=fonts["label"],fill=blue)
                x0=left+80;x1=right-60;stepx=(x1-x0)/6
                maximum=max(v for _,v,_,_ in chart["rows"])*1.12
                bottom=y+330;top=y+145
                for j in range(3):
                    gy=bottom-(bottom-top)*j/2
                    d.line((x0,gy,x1,gy),fill=grid,width=2)
                centers=[]
                for n,(year,units,growth,phase) in enumerate(chart["rows"]):
                    cx=x0+stepx*(n+0.5);centers.append(cx)
                    py=bottom-(bottom-top)*units/maximum
                    color=blue if phase=="과거값" else "#7298B8" if phase=="추정" else "#92AEC8"
                    d.rounded_rectangle((cx-41,py,cx+41,bottom),radius=6,fill=color)
                    d.text((cx,py-30),f"{units:,}",font=fonts["chart"],fill=ink,anchor="ma")
                    d.text((cx,bottom+12),str(year),font=fonts["chart"],fill=ink,anchor="ma")
                    d.text((cx,bottom+43),phase,font=fonts["small"],fill=muted,anchor="ma")
                d.text((left+24,y+408),"전년 대비 성장률(%)",font=fonts["label"],fill=amber)
                gy0=y+551;gy1=y+448
                maxg=max(v for _,_,v,_ in chart["rows"])*1.15
                pts=[(cx,gy0-(gy0-gy1)*v/maxg) for cx,(_,_,v,_) in zip(centers,chart["rows"])]
                d.line((x0,gy0,x1,gy0),fill=grid,width=2)
                d.line(pts,fill=amber,width=4)
                for (cx,yy),(_,_,v,_) in zip(pts,chart["rows"]):
                    d.ellipse((cx-5,yy-5,cx+5,yy+5),fill=amber)
                    d.text((cx,yy-8),f"{v:.1f}%",font=fonts["small"],fill=amber,anchor="mb")
            elif kind=="nand_share":
                chart=block[1];card(h)
                d.text((left+24,y+12),chart["title"],font=fonts["section"],fill=navy)
                d.text((left+24,y+63),chart["basis"],font=fonts["small"],fill=muted)
                x0=left+270;x1=right-135
                for n,(label,v) in enumerate(chart["rows"]):
                    yy=y+116+73*n
                    d.text((left+24,yy),label,font=fonts["chart"],fill=ink)
                    d.rounded_rectangle((x0,yy+5,x1,yy+33),radius=7,fill=grid)
                    d.rounded_rectangle((x0,yy+5,x0+(x1-x0)*v/100,yy+33),radius=7,fill=blue if n==0 else "#92AEC8")
                    d.text((right-22,yy-2),f"{v}%",font=fonts["label"],fill=navy,anchor="ra")
                d.text((x0,y+266),"0%",font=fonts["small"],fill=muted)
                d.text((x1,y+266),"100%",font=fonts["small"],fill=muted,anchor="ra")
            elif kind=="range":
                chart=block[1];card(h)
                d.text((left+24,y+12),chart["title"],font=fonts["section"],fill=navy)
                for j,line in enumerate(_wrap(d,chart["basis"],fonts["small"],inner)[:2]):
                    d.text((left+24,y+63+j*30),line,font=fonts["small"],fill=muted)
                x0=left+345;x1=right-185;maximum=chart["max"]
                top=y+126
                for n,(label,lo,hi) in enumerate(chart["rows"]):
                    yy=top+n*78
                    d.text((left+24,yy+1),label,font=fonts["chart"],fill=ink)
                    d.rounded_rectangle((x0,yy+5,x1,yy+29),radius=6,fill=grid)
                    a=x0+(x1-x0)*lo/maximum;b=x0+(x1-x0)*hi/maximum
                    d.line((x0,yy+17,a,yy+17),fill="#C3D8EB",width=8)
                    d.rounded_rectangle((a,yy+5,max(a+4,b),yy+29),radius=5,fill=blue)
                    d.text((x1+12,yy-1),f"+{lo:g}~{hi:g}%",font=fonts["label"],fill=blue)
                    d.line((x0,yy+44,x1,yy+44),fill=grid,width=1)
                d.text((x0,top+len(chart["rows"])*78-31),"0%",font=fonts["small"],fill=muted)
                d.text((x1,top+len(chart["rows"])*78-31),f"{maximum:g}%",font=fonts["small"],fill=muted,anchor="ra")
            elif kind=="gpu":
                chart=block[1];card(h)
                d.text((left+24,y+10),chart["title"],font=fonts["section"],fill=navy)
                for j,line in enumerate(_wrap(d,chart["basis"],fonts["small"],inner)[:2]):
                    d.text((left+24,y+58+j*30),line,font=fonts["small"],fill=muted)
                extent=max(10,max(abs(v) for _,_,a,b in chart["rows"] for v in (a,b)))
                cx=left+686;span=240
                for n,(name,price,week,month) in enumerate(chart["rows"]):
                    yy=y+118+n*133
                    d.text((left+24,yy),name,font=fonts["label"],fill=navy)
                    # Keep the full amount including existing KRW conversion in detail.
                    for j,line in enumerate(_wrap(d,price,fonts["chart"],350)[:2]):
                        d.text((left+24,yy+36+j*30),line,font=fonts["chart"],fill=ink)
                    for j,(period,v) in enumerate((("7일",week),("30일",month))):
                        z=yy+j*46+8
                        d.text((cx-span-62,z-7),period,font=fonts["small"],fill=muted)
                        d.line((cx-span,z+10,cx+span,z+10),fill=grid,width=2)
                        d.line((cx,z-2,cx,z+22),fill="#8398AD",width=2)
                        end=cx+span*v/extent;color=blue if v>=0 else amber
                        if v:
                            d.rectangle((min(cx,end),z+2,max(cx,end),z+18),fill=color)
                        d.text((right-22,z-8),f"{v:+.1f}%",font=fonts["chart"],fill=color,anchor="ra")
                    d.line((left+24,yy+113,right-24,yy+113),fill=grid,width=1)
            y+=h
        footer=im.height-FOOT+10
        d.line((PAD,footer,WIDTH-PAD,footer),fill="#C8D2DE",width=2)
        d.text((PAD,footer+10),"원문 링크: 사진 설명란 · 전망과 실제 거래를 구분",font=fonts["small"],fill=muted)
        d.text((WIDTH-PAD,footer+10),f"{index}/{len(pages)}",font=fonts["small"],fill=muted,anchor="ra")
        path=out/f"memory_alert_image_page_{index:03d}.png"
        im.save(path,format="PNG",optimize=True)
        if path.stat().st_size>=9_500_000 or im.width+im.height>10000 or im.height/im.width>20:
            raise ValueError("telegram_photo_limits")
        result.append({"path":str(path),"caption":_caption(ls,index,len(pages))})
    return result


def build_plan(text, out=OUT, renderer=None):
    """Prepare every photo before send. A failure BEFORE send can use legacy text."""
    out=pathlib.Path(out)
    renderer=renderer or render_pages
    def legacy(reason):
        print("memory_image_delivery_route="+reason)
        return [{"kind":"text","text":x} for x in split_message(text)]
    try:
        route=json.loads((out/ROUTE.name).read_text(encoding="utf-8"))
        if route.get("digest")!=digest(text):
            return legacy("digest_mismatch_text_fallback")
        primary=route.get("image_html","")
        if not primary:
            return legacy(route.get("route","text_only"))
        photos=renderer(primary,out)
        if not photos:
            raise ValueError("no_photos")
        # Each 2-10 photo batch is a single API request. One photo uses sendPhoto.
        plan=[{"kind":"photo","pages":photos[i:i+10]} for i in range(0,len(photos),10)]
        plan.extend({"kind":"text","text":x} for x in split_message(route.get("other_html","")))
        print(f"memory_image_delivery_route=image:{len(photos)}:text:{sum(x['kind']=='text' for x in plan)}")
        return plan
    except Exception as exc:
        return legacy("pre_send_render_failure_text_fallback:"+type(exc).__name__)


def make_request(token, chat_id, item):
    """Build upload without contacting Telegram; safe to test without credentials."""
    base=f"https://api.telegram.org/bot{token}/"
    if item["kind"]=="text":
        fields={"chat_id":chat_id,"text":item["text"],"parse_mode":"HTML","disable_web_page_preview":"true"}
        return urllib.request.Request(base+"sendMessage",data=urllib.parse.urlencode(fields).encode(),method="POST")
    pages=item["pages"]
    if not 1<=len(pages)<=10:
        raise ValueError("invalid_album_size")
    boundary="memory"+uuid.uuid4().hex
    parts=[]
    def field(name,value):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8"))
    def attachment(name,p):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="report.png"\r\nContent-Type: image/png\r\n\r\n'.encode())
        parts.append(pathlib.Path(p).read_bytes())
        parts.append(b"\r\n")
    field("chat_id",chat_id)
    if len(pages)==1:
        method="sendPhoto"
        field("caption",pages[0]["caption"])
        field("parse_mode","HTML")
        attachment("photo",pages[0]["path"])
    else:
        method="sendMediaGroup"
        media=[{"type":"photo","media":f"attach://p{i}","caption":p["caption"],"parse_mode":"HTML"} for i,p in enumerate(pages)]
        field("media",json.dumps(media,ensure_ascii=False))
        for i,p in enumerate(pages):
            attachment(f"p{i}",p["path"])
    parts.append(f"--{boundary}--\r\n".encode())
    return urllib.request.Request(base+method,data=b"".join(parts),
                                  headers={"Content-Type":"multipart/form-data; boundary="+boundary},method="POST")


def validate_response(response, item, chat_id, expected_chat_id=None):
    """Do not confirm an image from a successful HTTP status alone."""
    if not response.get("ok"):
        raise RuntimeError("telegram_ok_false")
    photo=item["kind"]=="photo"
    expected=len(item["pages"]) if photo else 1
    raw=response.get("result")
    messages=raw if isinstance(raw,list) else [raw]
    if len(messages)!=expected:
        raise RuntimeError("telegram_message_count_mismatch")
    ids=[]
    for msg in messages:
        if not isinstance(msg,dict):
            raise RuntimeError("telegram_result_missing")
        chat=msg.get("chat") or {}
        message_id=msg.get("message_id")
        matches=(str(chat.get("username") or "").casefold()==chat_id[1:].casefold()
                 if chat_id.startswith("@") else str(chat.get("id") or "")==chat_id)
        if expected_chat_id is not None:
            # Username is resolved through getChat before any image send.
            matches=str(chat.get("id"))==str(expected_chat_id)
        if not matches or type(message_id) is not int or message_id<=0:
            raise RuntimeError("telegram_recipient_or_message_mismatch")
        if photo and not msg.get("photo"):
            raise RuntimeError("telegram_photo_missing")
        ids.append(message_id)
    if len(set(ids))!=len(ids):
        raise RuntimeError("telegram_duplicate_message_id")
    return ids


if __name__=="__main__":
    if sys.argv[1:]==["snapshot"]:
        snapshot()
    elif sys.argv[1:]==["prepare"]:
        prepare()
    else:
        raise SystemExit("usage: memory_alert_image.py snapshot|prepare")
