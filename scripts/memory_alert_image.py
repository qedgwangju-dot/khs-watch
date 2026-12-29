"""Image delivery for the main memory watcher only.

No collection, event detection or durable delivery keys are changed here.
The combined guarded HTML remains the existing semantic-deduplication input.
All images are rendered before any Telegram request. Source/routing/render
failure blocks primary PNG delivery; auxiliary-only text routing is unchanged.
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




def nand_dec12_charts(value):
    active=False; found=False; spot=[]; capacity=[]; comparison=[]; share=[]; revenue=[]
    expected=set()
    for line,_,kind in parsed_lines(value):
        if line is None:
            active=False;continue
        if kind=="title":
            active="NAND 증설 검토·웨이퍼 투입량·현물가격" in line
            found=found or active
        if not active:continue
        line=line.strip()
        if "① 512Gb TLC 현물 호가" in line:expected.add("spot")
        if "② 웨이퍼 투입량" in line:expected.add("capacity")
        if "③ 2026년 3Q NAND 비트 출하" in line:expected.add("share")
        m=re.fullmatch(r"• NAND 현물 호가 (11/30|12/07): (\d+\.\d+)달러(?:\s*\([^)]*\))?",line)
        if m:spot.append((m[1],float(m[2])));continue
        m=re.fullmatch(r"• (YMTC 분기 투입량|SK하이닉스 분기 투입량|SK하이닉스 분기 전망): (20\d{2}년 [1-4]Q) ([\d,]+)장 → (20\d{2}년 [1-4]Q) ([\d,]+)장\(([+-]?\d+\.\d+)%\)\.",line)
        if m:
            a,b=int(m[3].replace(",","")),int(m[5].replace(",",""))
            if a<=0 or abs((b/a-1)*100-float(m[6]))>0.051:raise ValueError("nand_capacity_delta_mismatch")
            capacity.append((m[1],m[2],a,m[4],b));continue
        m=re.fullmatch(r"• 2027년 4Q 투입량 비교: SK하이닉스 ([\d,]+)장 / YMTC ([\d,]+)장\(([+-]?\d+\.\d+)%\)\.",line)
        if m:
            a,b=int(m[1].replace(",","")),int(m[2].replace(",",""))
            if a<=0 or abs((b/a-1)*100-float(m[3]))>0.051:raise ValueError("nand_capacity_cross_delta_mismatch")
            comparison.append((a,b));continue
        m=re.fullmatch(r"• 비트 출하 점유율: 삼성전자 (\d+)% / SK하이닉스 (\d+)% / YMTC (\d+)%\.",line)
        if m:share.append(tuple(map(int,m.groups())));continue
        m=re.fullmatch(r"• 매출 점유율: 삼성전자 (\d+)% / SK하이닉스 (\d+)% / YMTC (\d+)%\.",line)
        if m:revenue.append(tuple(map(int,m.groups())))
    if not found:return []
    if not expected:raise ValueError("nand_chart_sections_missing")
    def panel(title,basis,rows,labels,unit,delta=True):
        return {"kind":"comparison","title":title,"basis":basis,"rows":rows,"labels":labels,
                "unit":unit,"delta":delta,"lower":False,"links":[]}
    result=[]
    if "spot" in expected:
        if spot!=[("11/30",12.659),("12/07",10.069)]:raise ValueError("nand_spot_chart_incomplete")
        result.append(panel("NAND 현물 호가 급락","TrendForce 512Gb TLC · 공식 관측 · 주간 -20.46%",
                     [("512Gb TLC",spot[0][1],spot[1][1])],("2026년 11/30","2026년 12/07"),"달러"))
    if "capacity" in expected:
        if len(capacity)!=3 or len(comparison)!=1 or [x[0] for x in capacity]!=["YMTC 분기 투입량","SK하이닉스 분기 투입량","SK하이닉스 분기 전망"]:
            raise ValueError("nand_capacity_chart_incomplete")
        if [x[1:] for x in capacity]!=[("2026년 1Q",345000,"2027년 4Q",666000),
                                      ("2024년 1Q",525000,"2026년 1Q",450000),
                                      ("2026년 1Q",450000,"2027년 4Q",450000)] or comparison[0]!=(450000,666000):
            raise ValueError("nand_capacity_chart_source_mismatch")
        result.append(panel("분기 웨이퍼 투입량 전망","옴디아 인용 · 2027년 4Q 전망 · 월간 아님",
                            [("YMTC  +93.0%",345000,666000),("SK하이닉스·솔리다임",450000,450000)],("2026년 1Q","2027년 4Q"),"장"))
        result.append(panel("SK하이닉스 투입량 감소","옴디아 인용 · 과거 분기 투입량 -14.3%",
                            [("SK하이닉스·솔리다임",525000,450000)],("2024년 1Q","2026년 1Q"),"장"))
        result.append(panel("2027년 말 투입량 격차","옴디아 인용 · 분기당 장수 · YMTC +48.0%",
                            [("2027년 4Q 전망",450000,666000)],("SK하이닉스","YMTC"),"장"))
    if "share" in expected:
        if share!=[(24,21,16)] or revenue!=[(28,19,13)]:raise ValueError("nand_share_chart_incomplete")
        result.append(panel("2026년 3Q NAND 점유율","Counterpoint · 비트 출하 비중과 매출 비중(분모 구분)",
                            [("삼성전자",24,28),("SK하이닉스",21,19),("YMTC",16,13)],("비트 출하","매출"),"%",delta=False))
    return result



def dec13_detail_charts(value):
    active=False;found=False;expected=set();rows={};quotes={};pct={};orders=set();balance=set()
    expected_rows={
        "2027년 범용 DRAM 수정":(29,38,9),
        "2028년 범용 DRAM 수정":(7,-10,-17),
        "2028년 NAND 수정":(-4,-23,-19),
        "삼성전자 목표주가":(440000,230000,-47.7),
        "SK하이닉스 목표주가":(2700000,1600000,-40.7),
    }
    marks={"① JP모건 기존 전망 대비":"jpm","② DDR4 8Gb 현물":"ddr4","③ 128Gb MLC 고정":"mlc",
           "④ 지역별 주문 흡수 차이":"order","⑤ 번스타인 12/7":"bern","⑥ 삼성증권 12/9":"samsung",
           "⑧ JP모건 2027년 ASP 상향·수급 전환":"jpm2027"}
    for plain,_,kind in parsed_lines(value):
        if plain is None:
            active=False;continue
        if kind=="title":
            active="메모리 전망 하향·가격·지역별 주문" in plain
            found=found or active
        if not active:continue
        line=plain.strip()
        for mark,key in marks.items():
            if line.startswith(mark):expected.add(key)
        m=re.fullmatch(r"• (2027년 범용 DRAM 수정|2028년 범용 DRAM 수정|2028년 NAND 수정): ([+-]?\d+)% → ([+-]?\d+)% \(([+-]?\d+)%p\)\.",line)
        if m:
            rows[m[1]]=tuple(map(int,m.groups()[1:]));continue
        m=re.match(r"^• (삼성전자 목표주가|SK하이닉스 목표주가): ([\d,]+)원 → ([\d,]+)원 \(([+-]?\d+\.\d+)%\)\.",line)
        if m:
            rows[m[1]]=(int(m[2].replace(",","")),int(m[3].replace(",","")),float(m[4]));continue
        m=re.fullmatch(r"• (DDR4 현물 호가 12/02|DDR4 현물 호가 12/08|MLC 계약가격 10월|MLC 계약가격 11월|마이크론 목표주가 기존|마이크론 목표주가 수정): ([\d,]+(?:\.\d+)?)달러(?:\s*\([^)]*\))?",line)
        if m:quotes[m[1]]=float(m[2].replace(",",""));continue
        m=re.match(r"^• (DDR4 주간 변동률|MLC 월간 변동률|마이크론 목표주가 하향률): ([+-]?\d+\.\d+)%\.",line)
        if m:pct[m[1]]=float(m[2]);continue
        if line=="• 서버 DRAM: 중국 일부 CSP의 2027년 비장기계약 비트 수요 축소 → 북미 CSP가 잔여 공급 흡수.":orders.add("dram")
        if line=="• 기업용 SSD: 중국 CSP의 2027년 주문 감소 → 북미 CSP 추가 주문이 감소분에 미달.":orders.add("essd")
        if line=="• DRAM 수급 방향: 2026~2027년 공급 부족 → 2028년 수급 균형 전망.":balance.add("dram")
        if line=="• NAND 수급 방향: 2026~2027년 공급 부족 → 2028년 소폭 공급과잉 전망.":balance.add("nand")
    if not found:return []
    if not expected:raise ValueError("dec13_chart_sections_missing")
    if (("2027년 범용 DRAM 수정" in rows or balance) and "jpm2027" not in expected
            or any(k.startswith("2028년") for k in rows) and "jpm" not in expected
            or any(k.startswith("DDR4") for k in quotes) and "ddr4" not in expected
            or any(k.startswith("MLC") for k in quotes) and "mlc" not in expected
            or any(k.endswith("목표주가") for k in rows) and "bern" not in expected
            or orders and "order" not in expected):raise ValueError("dec13_chart_marker_missing")
    def panel(title,basis,rows,labels,unit,signed=False):
        return {"kind":"comparison","title":title,"basis":basis,"rows":rows,"labels":labels,"unit":unit,
                "delta":True,"lower":False,"signed":signed,"links":[]}
    result=[]
    def exact(keys):
        if any(rows.get(k)!=expected_rows[k] for k in keys):raise ValueError("dec13_comparison_incomplete_or_mismatch")
        for k in keys:
            a,b,delta=rows[k]
            calculated=(b-a) if "수정" in k else (b/a-1)*100
            if abs(calculated-delta)>0.06:raise ValueError("dec13_comparison_delta_mismatch")
    def price(a,b,key,values):
        old,new=quotes.get(a),quotes.get(b)
        if (old,new)!=values or key not in pct or abs((new/old-1)*100-pct[key])>0.06:
            raise ValueError("dec13_price_incomplete_or_mismatch")
        return old,new
    if "jpm2027" in expected:
        keys=("2027년 범용 DRAM 수정",);exact(keys)
        if balance != {"dram","nand"}:raise ValueError("jpm2027_balance_flow_incomplete")
        result.append(panel("2027년 DRAM ASP 전망 상향폭","8/9 → 12/12 JP모건 공개 인용 · 은행 원본 미확인",
                     [("2027년 범용 DRAM",rows[keys[0]][0],rows[keys[0]][1])],("8/9 전망","12/12 전망"),"%",True))
        result.append({"kind":"order_split","title":"메모리 수급 전환 전망","basis":"제공 차트 · 공개 인용 대조 · 수급률 원표 미확인",
                       "rows":[("DRAM","2026~2027년 공급 부족","2028년 수급 균형 전망"),
                               ("NAND","2026~2027년 공급 부족","2028년 소폭 공급과잉 전망")],"links":[]})
    if "jpm" in expected:
        keys=("2028년 범용 DRAM 수정","2028년 NAND 수정");exact(keys)
        result.append(panel("2028년 ASP 전망 하향폭","JP모건 12/12 재전달 · 은행 원본 미확인",
                     [(k.split(" 수정")[0],rows[k][0],rows[k][1]) for k in keys],("기존 전망","수정 전망"),"%",True))
    if "ddr4" in expected:
        a,b=price("DDR4 현물 호가 12/02","DDR4 현물 호가 12/08","DDR4 주간 변동률",(41.57,40.80))
        result.append(panel("DDR4 8Gb 현물 가격 하락","TrendForce 12/9 공식 주간 관측 · -1.85%",
                     [("DDR4 8Gb 3200",a,b)],("12월 2일","12월 8일"),"달러"))
    if "mlc" in expected:
        a,b=price("MLC 계약가격 10월","MLC 계약가격 11월","MLC 월간 변동률",(30.61,28.17))
        result.append(panel("MLC 128Gb 고정거래가격","D램익스체인지 인용 · 원표 미열람 · -7.97%",
                     [("메모리카드·USB용",a,b)],("2026년 10월","2026년 11월"),"달러"))
    if "order" in expected:
        if orders!={"dram","essd"}:raise ValueError("dec13_order_flow_incomplete")
        result.append({"kind":"order_split","title":"중국 주문 감소와 북미 흡수","basis":"2026-11-25 TrendForce 공식 조사 · 2027년 수요",
                       "rows":[("서버 DRAM","중국 비장기계약 비트 수요 축소","북미 고객 흡수"),
                               ("기업용 SSD","중국 주문 감축","북미 증가분 미달")],"links":[]})
    if "bern" in expected:
        keys=("삼성전자 목표주가","SK하이닉스 목표주가");exact(keys)
        result.append(panel("번스타인 국내 목표주가 하향","12/7 리포트 인용 · 실제 주가 아님",
                     [("삼성전자 -47.7%",440000,230000),("SK하이닉스 -40.7%",2700000,1600000)],
                     ("기존 목표","수정 목표"),"원"))
        a,b=price("마이크론 목표주가 기존","마이크론 목표주가 수정","마이크론 목표주가 하향률",(1300,760))
        result.append(panel("번스타인 마이크론 목표주가","12/7 리포트 인용 · -41.5% · 실제 주가 아님",
                     [("마이크론",a,b)],("기존 목표","수정 목표"),"달러"))
    if "samsung" in expected:
        result.append({"kind":"order_split","title":"삼성증권 가격 전망 분화","basis":"2026-12-09 리포트 인용 · 2027년 전망",
                       "rows":[("DRAM","2027년 가격 판단","안정적 흐름 전망"),
                               ("NAND/eSSD","가격 저항·예산 우선순위","2분기부터 ASP 하락 전망")],"links":[]})
    return result


def draw_order_split(d,chart,fonts,left,right,y,h,card):
    card(h)
    navy="#14253E";ink="#182D43";muted="#53677D"
    def fit(txt,x,yy,font,color,anchor="la"):
        box=d.textbbox((x,yy),txt,font=font,anchor=anchor)
        if box[0]<left+8 or box[2]>right-8 or box[1]<y or box[3]>y+h-12:raise ValueError("order_split_label_bounds")
        d.text((x,yy),txt,font=font,fill=color,anchor=anchor)
    fit(chart["title"],left+24,y+12,fonts["section"],navy)
    fit(chart["basis"],left+24,y+63,fonts["small"],muted)
    mid=(left+right)//2
    for i,(label,a,b) in enumerate(chart["rows"]):
        yy=y+112+i*150
        fit(label,left+24,yy,fonts["label"],navy)
        risk=(i in chart["risk_rows"]) if "risk_rows" in chart else i!=0
        color="#B54747" if risk else "#087F72"
        for l,r,txt,fg,bg in ((left+22,mid-35,a,ink,"#EDF2F7"),(mid+35,right-22,b,color,"#FCEEEE" if risk else "#EEF5F4")):
            d.rounded_rectangle((l,yy+42,r,yy+121),radius=13,fill=bg)
            ls=_wrap(d,txt,fonts["chart"],r-l-24)
            if len(ls)>2:raise ValueError("order_split_text_overflow")
            for j,v in enumerate(ls):fit(v,l+12,yy+51+j*29,fonts["chart"],fg)
        fit("→",mid,yy+61,fonts["label"],muted,"ma")


def current_comparison_charts(value):
    """Render only explicit, same-unit source values. No inferred midpoint,
    no invented history, no conversion between unrelated denominators."""
    result=[]; groups={}; ranges={}; seen=set()
    jp=False; jp_present=False; native=False; asp=[]; contract=[]; coverage=[]; payout=[]
    n=r"[+\-−]?\d[\d,]*(?:\.\d+)?"
    unit=r"%p|%|Tbit|GB/s|TB/s|MT/s|Gbps|Gb|GB|TB|EB|만대|천 대|만개|억개|조원|억원|만원|원|억달러|달러|만장|장|대|개|주|일|개월|배|단"
    def num(v):return float(v.replace(",","").replace("−","-"))
    for line,links,kind in parsed_lines(value):
        if line is None:
            jp=False;native=False;continue
        if kind=="title":
            jp="JP모건 메모리 가격 정점·LTA·HBM 수익성" in line
            jp_present=jp_present or jp
            native=any(x in line for x in ("메모리 전망 하향·가격·지역별 주문","NAND 증설 검토·웨이퍼 투입량·현물가격","TrendForce 주간 AI 부품 수급·납기 변화","노무라 범용 D램 평균판매단가·장기계약 상하한","TrendForce AI 서버 출하·설비투자 전망 하향","샌디스크 NAND 수요·기업용 SSD 계약","GPU 실제 임대 거래지수","TrendForce 2027 메모리 수급 전망 반전","DRAM 현물·재고·계약가격 선행경보","Omdia 2027 DRAM 전망 상향·2030년 추세","TrendForce AI 서버 출하 성장률 전망 변경","TrendForce 1Q27 계약가격 전망 하향·공식 확인","TrendForce 3Q26 NAND 매출 내 기업용 SSD 비중 검산"))
        line=line.strip()
        if jp:
            m=re.fullmatch(r"• (범용 DRAM|HBM|NAND) 연간 ASP: 2027년 ("+n+r")% → 2028년 ("+n+r")% \([+\-−]\d+%p\)\.",line)
            if m:
                a,b=num(m[2]),num(m[3])
                change=re.search(r"\(([+\-−]\d+)%p\)\.",line)
                if not change or abs(num(change[1])-(b-a))>1e-9:raise ValueError("jpm_asp_delta_mismatch")
                asp.append((m[1],a,b));continue
            m=re.fullmatch(r"• NAND 2028년 ASP: 장기계약 ("+n+r")% / 비장기계약 ("+n+r")%.*",line)
            if m:
                contract.append(("NAND ASP",num(m[1]),num(m[2])));continue
            m=re.fullmatch(r"• 장기계약 비트 출하 비중: DRAM ("+n+r")% 초과 / NAND ("+n+r")% 초과.*",line)
            if m:
                coverage.append(("비트 출하 비중 하한",num(m[1]),num(m[2])));continue
            m=re.fullmatch(r"• 5개사 현금배분 비율: 2024~2026년 ("+n+r")% → 2027~2028년 ("+n+r")%.*",line)
            if m:
                payout.append(("현금배분 비율",num(m[1]),num(m[2])));continue
        if native:continue
        # A bounded parser for other first/follow-up/correction reports.
        # Require an explicit label and a matching unit on both sides.
        # Ranges and inequalities remain in their native charts or full text.
        if line.count("→")!=1 or re.search(r"검산|가정|가상|예시|공식 아님|시나리오|계산:",line):continue
        period=r"(?:(?:20\d{2}년|[1-4]Q(?:20\d{2})?|20\d{2}[EF]|[1-4]분기)\s*)?"
        rng=re.search(r"^(?:[•■]\s*)?([^:→\n]{2,80}?)(?::\s*|\s+)"+period+r"(?:약\s*)?("+n+r")\s*[~∼]\s*("+n+r")\s*("+unit+r")\s*→\s*"+period+r"(?:약\s*)?("+n+r")\s*[~∼]\s*("+n+r")\s*("+unit+r")(?=$|[\s,.;(·/])",line)
        if rng and rng[4]==rng[7] and not re.search(r"이상|이하|초과|미만|최대|최소|[><]",line):
            a,b,c,e=map(num,(rng[2],rng[3],rng[5],rng[6]))
            label=rng[1].strip(" •■")
            if a<=b and c<=e:
                row=(label,a,b,c,e)
                if (rng[4],row) not in seen:
                    seen.add((rng[4],row));ranges.setdefault(rng[4],[]).append(row)
            continue
        m=re.search(r"^(?:[•■]\s*)?([^:→\n]{2,80}?)(?::\s*|\s+)"+period+r"(?:약\s*)?("+n+r")\s*("+unit+r")\s*→\s*"+period+r"(?:약\s*)?("+n+r")\s*("+unit+r")(?=$|[\s,.;(·/])",line)
        if not m or m[3]!=m[5] or re.search(r"~|∼|이상|이하|초과|미만|최대|최소|[><]",line[:m.end()+4]):continue
        label=m[1].strip(" •■")
        # Do not promote a formula, hypothetical break-even example, or
        # a chain with three or more periods to a two-point observed trend.
        if not label or re.search(r"검산|가정|가상|예시|공식 아님|시나리오|계산:",line) or line.count("→")!=1:continue
        a,b=num(m[2]),num(m[4])
        if not (_number(a) and _number(b)):continue
        row=(label,a,b)
        k=(m[3],row)
        if k in seen:continue
        seen.add(k);groups.setdefault(m[3],[]).append(row)
    def make(title,basis,rows,labels,unit="%",delta=True,lower=False):
        return {"kind":"comparison","title":title,"basis":basis,"rows":rows,
                "labels":labels,"unit":unit,"delta":delta,"lower":lower,"links":[]}
    if jp_present:
        if [x[0] for x in asp]!=["범용 DRAM","HBM","NAND"] or len(contract)!=1 or len(coverage)!=1:
            raise ValueError("jpm_asp_chart_incomplete")
        result.append(make("평균판매단가 전망 변화","12/12 JP모건 인용 · 전년비 전망, 실측 아님",asp,("2027년","2028년")))
    if contract:result.append(make("NAND 가격 방어 효과","2028년 계약군 비교 · 하락률 전망",contract,("장기계약","비장기계약")))
    if coverage:result.append(make("장기계약 출하량 비중","시장 비트 출하량 추정 하한 · 정확한 비중 아님",coverage,("DRAM","NAND"),delta=False,lower=True))
    if payout:result.append(make("5대 제조사 현금배분 비율","기간별 약식 추정 · 확정 배당 아님",payout,("2024~2026","2027~2028")))
    for u,rows in ranges.items():
        for i in range(0,len(rows),4):
            result.append({"kind":"comparison_range","title":"원문 수치 범위 비교","basis":"동일 단위 · 구간 양 끝값 표시, 중간값 추정 없음",
                           "rows":rows[i:i+4],"unit":u,"links":[]})
    for u,rows in groups.items():
        for i in range(0,len(rows),4):
            result.append(make("원문 정량 비교","명시된 동일 단위 수치 · 전망/실측 구분은 본문",rows[i:i+4],("기존 / 앞 기간","신규 / 뒤 기간"),u))
    return result


def comparison_height(chart):
    return 166+len(chart["rows"])*188


def draw_comparison_panel(d,chart,fonts,left,right,y,h,card):
    """All numeric labels are checked against the panel bounds before drawing."""
    card(h)
    navy="#14253E"; ink="#182D43"; muted="#53677D"; old="#718399"; pos="#087F72"; neg="#B54747"
    unit=chart["unit"]; lower=chart["lower"]
    def fit(text,x,yy,font,fill=ink,anchor="la"):
        bb=d.textbbox((x,yy),text,font=font,anchor=anchor)
        if bb[0]<left+8 or bb[2]>right-8 or bb[1]<y or bb[3]>y+h-12:
            raise ValueError("comparison_label_outside_panel")
        d.text((x,yy),text,font=font,fill=fill,anchor=anchor)
    fit(chart["title"],left+24,y+12,fonts["section"],navy)
    fit(chart["basis"],left+24,y+59,fonts["small"],muted)
    fit(chart["labels"][0],left+24,y+103,fonts["label"],old)
    fit(chart["labels"][1],right-24,y+103,fonts["label"],"#286BA2" if lower else pos,"ra")
    x0=left+30;x1=right-30
    lo=min(0,min(v for _,a,b in chart["rows"] for v in (a,b)))
    hi=max(0,max(v for _,a,b in chart["rows"] for v in (a,b)))
    if lower:hi=100
    if lo==hi:hi=lo+1
    def px(v):return x0+(x1-x0)*(v-lo)/(hi-lo)
    zero=px(0)
    def val(v):
        sign="+" if v>0 and (chart["title"]=="평균판매단가 전망 변화" or chart.get("signed")) else ""
        return sign+f"{v:,.4f}".rstrip("0").rstrip(".")+unit+(" 초과" if lower else "")
    for i,(label,a,b) in enumerate(chart["rows"]):
        yy=y+146+i*188
        name=label
        # Preserve full label in the detailed source page; wrap on chart rather than clip.
        label_lines=_wrap(d,name,fonts["label"],right-left-54)
        if len(label_lines)>2:raise ValueError("comparison_label_too_long")
        for j,line in enumerate(label_lines):fit(line,left+24,yy+j*31,fonts["label"],navy)
        yy+=len(label_lines)*31
        color="#286BA2" if lower else neg if b<a else pos
        fit(val(a),left+24,yy,fonts["section"],old)
        fit(val(b),right-24,yy,fonts["section"],color,"ra")
        if chart["delta"]:
            diff=b-a
            deltaunit="%p" if unit=="%" else unit
            arrow="↓" if diff<0 else "↑" if diff>0 else "→"
            diff_label=f"{diff:+,.4f}".rstrip("0").rstrip(".")
            fit(f"{arrow} {diff_label}{deltaunit}",(left+right)//2,yy,fonts["label"],color,"ma")
        for z,v,c in ((yy+53,a,old),(yy+76,b,color)):
            d.line((x0,z+7,x1,z+7),fill="#E2E8F0",width=2)
            d.line((zero,z-2,zero,z+16),fill="#B3C0CD",width=2)
            end=px(v)
            d.rounded_rectangle((min(zero,end),z,max(zero,end)+0.1,z+14),radius=6,fill=c)
    return True



def draw_comparison_range(d,chart,fonts,left,right,y,h,card):
    card(h)
    d.text((left+24,y+12),chart["title"],font=fonts["section"],fill="#14253E")
    d.text((left+24,y+59),chart["basis"],font=fonts["small"],fill="#53677D")
    low=min(0,min(v for _,a,b,c,e in chart["rows"] for v in (a,b,c,e)))
    high=max(0,max(v for _,a,b,c,e in chart["rows"] for v in (a,b,c,e)))
    if low==high:high=low+1
    x0=left+24;x1=right-24
    def px(v):return x0+(x1-x0)*(v-low)/(high-low)
    def fmt(v):return f"{v:,.4f}".rstrip("0").rstrip(".")
    for i,(label,a,b,c,e) in enumerate(chart["rows"]):
        yy=y+113+i*188
        ls=_wrap(d,label,fonts["label"],right-left-54)
        if len(ls)>2:raise ValueError("range_label_too_long")
        for k,line in enumerate(ls):
            d.text((left+24,yy+k*31),line,font=fonts["label"],fill="#14253E")
        yy+=len(ls)*31
        vals=[("기존 "+fmt(a)+"~"+fmt(b)+chart["unit"],a,b,"#718399"),
              ("신규 "+fmt(c)+"~"+fmt(e)+chart["unit"],c,e,"#087F72" if e>=b else "#B54747")]
        for k,(txt,v0,v1,color) in enumerate(vals):
            z=yy+k*47
            if d.textlength(txt,font=fonts["chart"])>right-left-48:raise ValueError("range_value_label_too_long")
            d.text((left+24,z),txt,font=fonts["chart"],fill=color)
            d.line((x0,z+34,x1,z+34),fill="#E2E8F0",width=2)
            d.line((px(v0),z+34,px(v1),z+34),fill=color,width=8)
            for v in (v0,v1):d.ellipse((px(v)-4,z+30,px(v)+4,z+38),fill=color)

def dec21_evidence_charts(value):
    sections={};active=None
    markers={"TrendForce 2027 메모리 수급 전망 반전":"tf","DRAM 현물·재고·계약가격 선행경보":"spot","Omdia 2027 DRAM 전망 상향·2030년 추세":"omdia"}
    for line,_,kind in parsed_lines(value):
        if line is None:active=None;continue
        if kind=="title":
            active=next((k for marker,k in markers.items() if marker in line),None)
            if active:sections.setdefault(active,[])
        if active:sections[active].append(line.strip())
    result=[]
    def exact(lines,line):
        if line not in lines:raise ValueError("dec21_missing_evidence:"+line[:50])
    def val(lines,label,unit,expected):
        pattern=r"^• "+re.escape(label)+r":\s*([+-]?\d[\d,]*(?:\.\d+)?)"+re.escape(unit)+r"(?:\s*\([^)]*\))?\.?$"
        hits=[float(x.group(1).replace(",","")) for line in lines if (x:=re.fullmatch(pattern,line))]
        if len(hits)!=1 or abs(hits[0]-expected)>1e-8:raise ValueError("dec21_numeric_evidence_mismatch:"+label)
        return hits[0]
    def cmp(title,basis,rows,labels,unit,signed=False):
        return {"kind":"comparison","title":title,"basis":basis,"rows":rows,"labels":labels,"unit":unit,"delta":True,"lower":False,"signed":signed,"links":[]}
    def series(title,basis,rows,unit,signed=False):
        return {"kind":"memory_series","title":title,"basis":basis,"rows":rows,"unit":unit,"signed":signed,"links":[]}
    if "tf" in sections:
        a=sections["tf"]
        exact(a,"• DRAM 수급: 11/25 공급 부족 → 12/21 소폭 공급과잉(목차) 전망.")
        exact(a,"• NAND 수급: 11/25 공급과잉 → 12/21 공급과잉 확대 전망.")
        result.append({"kind":"order_split","title":"2027 메모리 수급 전망 반전","basis":"TrendForce 11/25 → 12/21 · 공개 목차/요약 · 원표 미확인",
                       "rows":[("DRAM","11/25 공급 부족","12/21 소폭 공급과잉(목차)"),("NAND","11/25 공급과잉","12/21 공급과잉 확대")],"risk_rows":[0,1],"links":[]})
        result.append({"kind":"order_split","title":"2027 가격·매출 전망 차이","basis":"12/21 전망 · 확정 실적 아님",
                       "rows":[("DRAM","소비자용 연말 가격 하락","연간 ASP·매출 증가"),("NAND","상반기부터 계약가 하락","ASP 보합·출하 성장 의존")],"links":[]})
    if "spot" in sections:
        a=sections["spot"];pairs=[];rates=[]
        for name,date,x,z,r in (("DDR5 16Gb","10월 말",61.5,52.5,-14.6),("DDR4 8Gb","10/27",47.04,39.8,-15.4),("DDR4 16Gb","10/14",83.61,68.5,-18.1)):
            x=val(a,name+" 기존("+date+")","달러",x);z=val(a,name+" 신규(기사 직전일)","달러",z);r=val(a,name+" 기간 변동률","%",r)
            if abs((z/x-1)*100-r)>0.065:raise ValueError("dec21_spot_delta_mismatch")
            pairs.append((name+" · "+date,x,z));rates.append((name,r))
        rates.append(("DDR5 16Gb · 4주",val(a,"DDR5 16Gb 4주 변동률","%",-11.6)))
        val(a,"DDR5 32GB RDIMM 12/7 현물","달러",1365)
        rates.append(("RDIMM 32GB · 주간",val(a,"DDR5 32GB RDIMM 주간 변동률","%",-12.78)))
        exact(a,"• PC DRAM 3Q26 계약가 상승률: +18~23%.");exact(a,"• PC DRAM 4Q26 상승폭 변화: -5%p.")
        result.append(series("DRAM 현물가격 하락률","디일렉 인용 · 품목별 비교기간 다름",rates,"%",True))
        result.append(cmp("칩 현물가격 변화","10월 기준 → 기사 직전일 · 달러 호가",pairs,("기준 가격","신규 가격"),"달러"))
        result.append({"kind":"comparison_range","title":"PC DRAM 계약가 상승폭 둔화","basis":"3Q26 구간 → 4Q26 5%p 차감 계산 · 전망",
                       "rows":[("분기 계약가 상승률",18,23,13,18)],"unit":"%","links":[]})
    if "omdia" in sections:
        a=sections["omdia"]
        for line in ("• 2027년 ASP 상승률 수정: +31.5% → +40.9% (+9.4%p).",
                     "• 2027년 매출 성장률 수정: +57.8% → +66.8% (+9.0%p).",
                     "• 2025~2030년 연평균 성장률 수정: +49.2% → +52.7% (+3.5%p)."):exact(a,line)
        result.append(cmp("Omdia 전망 상향폭","9월 → 12월 인용 · 원표 미확인",[("2027 ASP 상승률",31.5,40.9),("2027 매출 성장률",57.8,66.8),("2025~2030 연평균",49.2,52.7)],("9월 전망","12월 전망"),"%",True))
        rev=[];asp=[];bits=[]
        for y,r,p,q in ((2026,6850,1.67,4093),(2027,11428,2.36,4845),(2028,12604,2.21,5713),(2029,11834,1.68,7026),(2030,12748,1.44,8880)):
            rev.append((str(y),val(a,f"{y}년 시장 매출","억달러",r)))
            asp.append((str(y),val(a,f"{y}년 Gb당 ASP","달러",p)))
            bits.append((str(y),val(a,f"{y}년 비트 출하량","억Gb",q)))
        oldr=[val(a,"2026년 9월 예상 매출","억달러",6348),val(a,"2027년 9월 예상 매출","억달러",10014)]
        oldp=[val(a,"2026년 9월 예상 Gb당 ASP","달러",1.60),val(a,"2027년 9월 예상 Gb당 ASP","달러",2.10)]
        for y,r,p,q in ((2027,66.8,40.9,18.4),(2028,10.3,-6.5,17.9),(2029,-6.1,-23.7,23.0),(2030,7.7,-14.8,26.4)):
            exact(a,f"• {y}년 전년비: 매출 {r:+.1f}% / ASP {p:+.1f}% / 비트 출하 {q:+.1f}%.")
            if abs((1+p/100)*(1+q/100)*100-100-r)>0.15:raise ValueError("omdia_price_volume_revenue_inconsistent")
        result.append(cmp("매출 전망 수정 금액","9월 → 12월 · 억달러",[(str(2026+i),oldr[i],rev[i][1]) for i in range(2)],("9월","12월"),"억달러"))
        result.append(cmp("Gb당 평균판매단가 수정","9월 → 12월 · 달러/Gb",[(str(2026+i),oldp[i],asp[i][1]) for i in range(2)],("9월","12월"),"달러"))
        result.extend([series("세계 DRAM 연간 매출","2026 추정 · 2027~2030 전망 · 억달러",rev,"억달러"),
                       series("Gb당 평균판매단가","2026 추정 · 2027~2030 전망 · 달러",asp,"달러"),
                       series("DRAM 비트 출하량","2026 추정 · 2027~2030 전망 · 억Gb",bits,"억Gb")])
    return result


def draw_memory_series(d,chart,fonts,left,right,y,h,card):
    card(h)
    def fit(txt,x,yy,font,color,anchor="la"):
        bb=d.textbbox((x,yy),txt,font=font,anchor=anchor)
        if bb[0]<left+8 or bb[2]>right-8 or bb[1]<y or bb[3]>y+h-12:raise ValueError("memory_series_label_bounds")
        d.text((x,yy),txt,font=font,fill=color,anchor=anchor)
    fit(chart["title"],left+24,y+12,fonts["section"],"#14253E")
    fit(chart["basis"],left+24,y+62,fonts["small"],"#53677D")
    values=[v for _,v in chart["rows"]];lo=min(0,min(values));hi=max(0,max(values),chart.get("maximum",0))
    if hi==lo:hi=lo+1
    x0=left+325;x1=right-252
    px=lambda v:x0+(x1-x0)*(v-lo)/(hi-lo)
    for i,(label,v) in enumerate(chart["rows"]):
        yy=y+112+i*78
        fit(label,left+24,yy,fonts["chart"],"#182D43")
        d.rounded_rectangle((x0,yy+4,x1,yy+34),radius=6,fill="#E2E8F0")
        z=px(0);end=px(v);color="#B54747" if v<0 else "#087F72"
        d.line((z,yy,z,yy+39),fill="#8398AD",width=2)
        if v:d.rectangle((min(z,end),yy+6,max(z,end),yy+31),fill=color)
        number=(f"{v:+,.2f}" if chart.get("signed") else f"{v:,.2f}").rstrip("0").rstrip(".")
        fit(number+chart["unit"],right-22,yy,fonts["label"],color,"ra")


def tf_ai_revision_charts(value):
    active=False;found=False;basis="";fields={};deltas={}
    pat=r"^• (20\d{2})년 (최초 비교 전망|이전 전망|신규 전망|신규 추정|수정폭|누적 수정폭): (약 )?([+-]?\d+(?:\.\d+)?)(?:~([+-]?\d+(?:\.\d+)?))?(%p|%)\.$"
    for line,_,kind in parsed_lines(value):
        if line is None:active=False;continue
        if kind=="title":
            active="TrendForce AI 서버 출하 성장률 전망 변경" in line
            found=found or active
        if not active:continue
        if line.startswith("기준일:"):basis=line
        match=re.fullmatch(pat,line.strip())
        if not match:continue
        year,role,approx,a,b,unit=match.groups()
        a=float(a);b=float(b) if b is not None else a
        target=deltas if role in ("수정폭","누적 수정폭") else fields
        if a>b or not -500<=a<=b<=500 or (year,role) in target or unit!=("%p" if target is deltas else "%"):
            raise ValueError("tf_ai_range_invalid")
        target[(year,role)]=[a,b,bool(approx)]
    if not found:return []
    prior={y:v for (y,r),v in fields.items() if r=="이전 전망"}
    latest={y:v for (y,r),v in fields.items() if r in ("신규 전망","신규 추정")}
    if not basis or not prior or not latest or not set(prior)<=set(latest):raise ValueError("tf_ai_chart_required")
    def delta(a,b):return [round(b[0]-a[1],6),round(b[1]-a[0],6),a[2] or b[2]]
    for year,old in prior.items():
        if deltas.get((year,"수정폭"))!=delta(old,latest[year]):raise ValueError("tf_ai_delta_mismatch")
    initial="기준일: 2026-12-23 · 이전 비교 2026-12-04" in basis
    if initial or ("2027","최초 비교 전망") in fields:
        if (latest!={"2026":[31,32,False],"2027":[28,29,False],"2028":[8,8,True]}
                or prior!={"2027":[30,30,True],"2028":[10,10,True]}
                or fields.get(("2027","최초 비교 전망"))!=[36,36,True]
                or deltas.get(("2027","누적 수정폭"))!=[-8,-7,True]):
            raise ValueError("tf_ai_dec23_source_mismatch")
    def band(title,basis,rows):return {"kind":"tf_ai_bands","title":title,"basis":basis,"rows":rows,"links":[]}
    rows=[]
    for year,old in sorted(prior.items()):
        if (year,"최초 비교 전망") in fields:rows.append((year+" 최초",*fields[(year,"최초 비교 전망")],False))
        rows.append((year+" 이전",*old,False))
        new=latest[year];rows.append((year+" 신규",*new,new[1]<old[0]))
    result=[band("AI 서버 출하 성장률 전망 수정","전년 대비 · 약값·구간 유지 · 확정 출하 아님",rows[i:i+6]) for i in range(0,len(rows),6)]
    result.append(band("연도별 AI 서버 출하 성장 전망","발행사 전망 · 실제 출하 대수와 구분",[(y,*r,False) for y,r in sorted(latest.items())]))
    return result


def draw_tf_ai_bands(d,chart,fonts,left,right,y,h,card):
    card(h)
    def fit(txt,x,yy,font,color,anchor="la"):
        bb=d.textbbox((x,yy),txt,font=font,anchor=anchor)
        if bb[0]<left+8 or bb[2]>right-8 or bb[1]<y or bb[3]>y+h-12:raise ValueError("tf_ai_label_bounds")
        d.text((x,yy),txt,font=font,fill=color,anchor=anchor)
    fit(chart["title"],left+24,y+12,fonts["section"],"#14253E")
    fit(chart["basis"],left+24,y+62,fonts["small"],"#53677D")
    low=min(0,min(a for _,a,_,_,_ in chart["rows"]));high=max(0,max(b for _,_,b,_,_ in chart["rows"]))
    if low==high:high=low+1
    x0=left+245;x1=right-230
    px=lambda v:x0+(x1-x0)*(v-low)/(high-low)
    for i,(label,a,b,approx,risk) in enumerate(chart["rows"]):
        yy=y+112+i*78;color="#B54747" if risk else "#286BA2"
        fit(label,left+24,yy,fonts["label"],"#182D43")
        d.rounded_rectangle((x0,yy+4,x1,yy+35),radius=6,fill="#E2E8F0")
        z=px(0);l=px(a);r=px(b)
        d.line((z,yy,z,yy+39),fill="#8398AD",width=2)
        if a:d.rectangle((min(z,l),yy+6,max(z,l),yy+32),fill=color)
        if b>a:
            d.rectangle((l,yy+5,r,yy+33),fill="#D89494" if risk else "#93B6D6")
            for p in (l,r):d.line((p,yy+1,p,yy+38),fill=color,width=2)
        s=(f"{a:+g}" if a else "0")+(("~"+(f"{b:+g}" if a<0 or b<0 else f"{b:g}")) if b!=a else "")+"%"
        fit(("약 " if approx else "")+s,right-22,yy,fonts["label"],color,"ra")


def dec29_evidence_charts(value):
    sections={};active=None
    for line,_,kind in parsed_lines(value):
        if line is None:active=None;continue
        if kind=="title":
            active=("price" if "TrendForce 1Q27 계약가격 전망 하향·공식 확인" in line else
                    "mix" if "TrendForce 3Q26 NAND 매출 내 기업용 SSD 비중 검산" in line else None)
            if active:sections.setdefault(active,[])
        if active:sections[active].append(line.strip())
    result=[]
    if "price" in sections:
        a=sections["price"];rows=[]
        expected=(("범용 DRAM",10,15,3,8),("HBM Blended",15,20,10,15),("전체 NAND",8,13,-8,-3))
        for label,x,y,c,d in expected:
            line=f"• {label} 분기 비교: {x:+g}~{y:+g}% → {c:+g}~{d:+g}% (하한 {c-x:+g}%p / 상한 {d-y:+g}%p)."
            if a.count(line)!=1:raise ValueError("dec29_price_row_missing_or_changed")
            rows.append((label,x,y,c,d))
        if a.count("• 1Q27 전체 NAND 동일 분기 수정: -5%~0% → -8%~-3% (하한 -3%p / 상한 -3%p).")!=1:
            raise ValueError("dec29_nand_revision_missing")
        result.append({"kind":"comparison_range","title":"분기 계약가격 전망","basis":"2026년 4분기 추정 → 2027년 1분기 전망 · 전분기비",
                       "rows":rows,"unit":"%","links":[]})
        result.append({"kind":"comparison_range","title":"1Q27 NAND 전망 추가 하향","basis":"11월 19일 → 12월 29일 · 같은 분기 · 양 끝 -3%p",
                       "rows":[("전체 NAND", -5,0,-8,-3)],"unit":"%","links":[]})
    if "mix" in sections:
        a=sections["mix"];rows=[];money=[]
        expected=(("삼성전자",192.1,280.0),("SK하이닉스 그룹",134.727,177.089),("마이크론",116.02,145.0),
                  ("키옥시아",66.06,150.12),("샌디스크",48.0,110.31),("주요 5사 합계",556.907,862.519))
        number=r"([\d,]+(?:\.\d+)?)"
        for name,e,n in expected:
            pattern=r"^• "+re.escape(name)+r": eSSD "+number+r"억달러(?:\s*\([^)]*\))? / NAND "+number+r"억달러(?:\s*\([^)]*\))? / 비중 "+number+r"%\.$"
            matches=[m for line in a if (m:=re.fullmatch(pattern,line))]
            if len(matches)!=1:raise ValueError("dec29_mix_row_missing:"+name)
            x,y,p=(float(v.replace(",","")) for v in matches[0].groups())
            if abs(x-e)>1e-8 or abs(y-n)>1e-8 or abs(p-round(100*x/y,1))>1e-8 or not 0<=p<=100:
                raise ValueError("dec29_mix_row_mismatch:"+name)
            rows.append((name,p));money.append((name,x,y))
        if abs(sum(x for _,x,_ in money[:-1])-money[-1][1])>1e-8 or abs(sum(y for _,_,y in money[:-1])-money[-1][2])>1e-8:
            raise ValueError("dec29_mix_total_mismatch")
        result.append({"kind":"memory_series","title":"NAND 매출 중 기업용 SSD 비중","basis":"2026년 3분기 · 동일 분기 공식 두 표로 계산 · 시장점유율 아님",
                       "rows":rows,"unit":"%","maximum":100,"links":[]})
    return result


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
    charts=dec29_evidence_charts(value)+tf_ai_revision_charts(value)+dec21_evidence_charts(value)+dec13_detail_charts(value)+nand_dec12_charts(value)+current_comparison_charts(value)+charts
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
    if any(label in plain for label in ("TrendForce 1Q27 계약가격 전망 하향·공식 확인","TrendForce 3Q26 NAND 매출 내 기업용 SSD 비중 검산")):ref=None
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


def _requires_explicit_numeric_chart(value):
    # A high-confidence same-unit arrow comparison must not silently degrade
    # into a text-only page or an unrelated historical reference chart.
    n = r"[+\-−]?\d[\d,]*(?:\.\d+)?"
    unit = r"%p|%|Tbit|GB/s|TB/s|MT/s|Gbps|Gb|GB|TB|EB|만대|천 대|만개|억개|조원|억원|만원|원|억달러|달러|만장|장|대|개|주|일|개월|배|단"
    fx = r"(?:\s*\([^)]*원\))?"
    for line,_,_ in parsed_lines(value):
        if not line or line.count("→") != 1 or re.search(r"검산|가정|가상|예시|공식 아님|시나리오|계산:",line):
            continue
        match = re.search(r"("+n+r")\s*("+unit+r")"+fx+r"\s*→\s*("+n+r")\s*("+unit+r")(?=$|[\s,.;(·/])",line)
        if match and match[2] == match[4] and not re.search(r"~|∼|이상|이하|초과|미만|최대|최소|[><]",line[:match.end()+4]):
            return True
    return False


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
    if _requires_explicit_numeric_chart(value) and not any(c["kind"] in {"comparison","comparison_range","gpu","radar_weeks","nomura_asp","shipments","nand_share","memory_series","tf_ai_bands"} for c in charts):
        raise ValueError("explicit_numeric_comparison_missing_chart")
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
        if chart["kind"]=="tf_ai_bands":
            add(("tf_ai_bands",chart),chart["links"],136+len(chart["rows"])*78)
        elif chart["kind"]=="memory_series":
            add(("memory_series",chart),chart["links"],136+len(chart["rows"])*78)
        elif chart["kind"]=="order_split":
            add(("order_split",chart),chart["links"],430)
        elif chart["kind"]=="comparison_range":
            add(("comparison_range",chart),chart["links"],150+len(chart["rows"])*188)
        elif chart["kind"]=="comparison":
            add(("comparison",chart),chart["links"],comparison_height(chart))
        elif chart["kind"]=="radar_weeks":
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
    if not any(c["kind"]!="range" for c in charts):
        # Do not invent a data series when only a qualitative change is known.
        flow=[("관측",title),("판정","신규 정량 비교 미확인; 상세 근거와 확인 수준 참조"),("다음 검증","추가 공식 가격·수량·계약·실제 출하 확인")]
        wrapped=[(label,_wrap(probe,content,fonts["body"],inner-26)) for label,content in flow]
        if not all(len(lines)<=4 for _,lines in wrapped):raise ValueError("flow_label_too_long")
        add(("flow",wrapped),[],sum(91+len(lines)*46 for _,lines in wrapped)+30)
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
            elif kind=="flow":
                yy=y
                for n,(label,lines) in enumerate(block[1]):
                    hh=77+len(lines)*46
                    d.rounded_rectangle((left+14,yy,right-14,yy+hh),radius=16,fill=white,outline=grid,width=2)
                    d.text((left+38,yy+12),label,font=fonts["label"],fill=blue)
                    for k,line in enumerate(lines):d.text((left+38,yy+47+k*46),line,font=fonts["body"],fill=ink)
                    if n<2:d.text(((left+right)//2,yy+hh+1),"↓",font=fonts["label"],fill=muted,anchor="ma")
                    yy+=hh+14
            elif kind=="tf_ai_bands":
                draw_tf_ai_bands(d,block[1],fonts,left,right,y,h,card)
            elif kind=="memory_series":
                draw_memory_series(d,block[1],fonts,left,right,y,h,card)
            elif kind=="order_split":
                draw_order_split(d,block[1],fonts,left,right,y,h,card)
            elif kind=="comparison_range":
                draw_comparison_range(d,block[1],fonts,left,right,y,h,card)
            elif kind=="comparison":
                draw_comparison_panel(d,block[1],fonts,left,right,y,h,card)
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
        with Image.open(path) as check:
            if check.format!="PNG" or check.width!=WIDTH or check.height>MAX_HEIGHT:raise ValueError("png_quality_dimensions")
            check.verify()
        if path.stat().st_size>=9_500_000 or im.width+im.height>10000 or im.height/im.width>20:
            raise ValueError("telegram_photo_limits")
        result.append({"path":str(path),"caption":_caption(ls,index,len(pages))})
    return result


def build_plan(text, out=OUT, renderer=None):
    """Prepare every primary PNG before send; never downgrade it to text."""
    out=pathlib.Path(out)
    renderer=renderer or render_pages
    def legacy(reason):
        print("memory_image_delivery_route="+reason)
        return [{"kind":"text","text":x} for x in split_message(text)]
    primary_expected=(out/SNAPSHOT.name).exists() and bool((out/SNAPSHOT.name).read_text(encoding="utf-8").strip())
    route={}
    try:
        route=json.loads((out/ROUTE.name).read_text(encoding="utf-8"))
        if route.get("digest")!=digest(text):
            if primary_expected or route.get("image_html"):raise ValueError("primary_digest_mismatch")
            return legacy("digest_mismatch_text_fallback")
        primary=route.get("image_html","")
        if not primary:
            if primary_expected:raise ValueError("primary_image_boundary_unverified")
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
        if primary_expected or route.get("image_html"):
            print("memory_image_quality_failed="+type(exc).__name__)
            raise RuntimeError("Primary memory PNG quality gate failed; no Telegram request or state promotion") from exc
        return legacy("auxiliary_text_route:"+type(exc).__name__)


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
