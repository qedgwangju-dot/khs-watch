"""Deterministic, Korean-language Treasury positioning photo report.

All displayed financial observations are the same verified data used by the
existing text report. No raster-model inference or OCR is used for numbers.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import hashlib
from pathlib import Path
import math
from PIL import Image, ImageDraw, ImageFont

from us_positioning_fx import checked_fx

WIDTH = 1440
MARGIN = 58
FONT_ROOT = Path("/usr/share/fonts/opentype/noto")
REGULAR = FONT_ROOT / "NotoSansCJK-Regular.ttc"
BOLD = FONT_ROOT / "NotoSansCJK-Bold.ttc"
INK = "#172638"
MUTED = "#53677B"
NAVY = "#17364E"
BLUE = "#17618A"
RED = "#B54539"
GREEN = "#16735E"
BG = "#F0F4F7"
WHITE = "#FFFFFF"
LINE = "#DFE7EC"

def _integer(n):
    if isinstance(n, bool) or not isinstance(n, (int, float)) or not math.isfinite(n) or n != int(n):
        raise ValueError("contract count must be a finite integer")
    return int(n)

def _fmt(n, signed=False):
    return f"{_integer(n):+,}" if signed else f"{_integer(n):,}"

def _delta(n, precision=1):
    value = round(float(n), precision)
    return f"{value if value else 0:+.{precision}f}"

def repo_krw(repo, fx):
    snap = checked_fx(fx, repo["dvp_date"])
    if snap is None:
        return None
    rate = Decimal(snap["krw_per_usd"])
    eok = (Decimal(str(repo["dvp_value"])) * rate / Decimal(100_000_000)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP)
    jo, rest = divmod(int(eok), 10000)
    return f"약 {jo:,}조 {rest:,}억원" if rest else f"약 {jo:,}조원"

def _validate_positions(rows):
    required = ("2년", "5년", "10년", "30년", "초장기(UB)")
    for name in required:
        x = rows[name]
        lng, short, net, oi, prior, delta, ld, sd = (
            _integer(x[k]) for k in ("long", "short", "net", "oi", "previous_net",
                                    "net_change", "long_change", "short_change"))
        if (min(lng, short) < 0 or oi <= 0 or net != lng-short or
                net-prior != delta or ld-sd != delta or
                abs(net/oi*100 - float(x["net_oi_pct"])) > 1e-6):
            raise ValueError("Treasury image position arithmetic mismatch: "+name)

def _anchor(mapping, month):
    # JSON serialization may turn integer month keys into string keys.
    return mapping.get(month) or mapping.get(str(month))

def rate_cells(anchors, value_key, current, precision):
    result = []
    for n in (1, 2, 3):
        a = _anchor(anchors, n)
        if not a or not a.get("row") or a["row"].get(value_key) is None:
            result.append(["확인 불가", "목표 "+str(a.get("target_date", "미확인") if a else "미확인")])
            continue
        value = float(a["row"][value_key])
        change = (float(current)-value)*100
        result.append([f"{value:.{precision}f}%", _delta(change)+"bp",
                       "목표 "+a["target_date"], "관측 "+a["observation_date"]])
    return result

class Page:
    def __init__(self):
        self.image = Image.new("RGB", (WIDTH, 7600), BG)
        self.draw = ImageDraw.Draw(self.image)
        self.fonts = {}
        self.y = 48

    def font(self, size, bold=False):
        key = (size, bold)
        if key not in self.fonts:
            # The Noto Sans CJK collection index 1 is the Korean face.
            self.fonts[key] = ImageFont.truetype(str(BOLD if bold else REGULAR), size, index=1)
        return self.fonts[key]

    def text(self, x, y, value, size=32, color=INK, bold=False):
        self.draw.text((x, y), str(value), font=self.font(size, bold),
                       fill=color, anchor="lt")

    def width(self, value, size, bold=False):
        return self.draw.textlength(value, font=self.font(size, bold))

    def wrap(self, value, maxwidth, size, bold=False):
        # Character-safe fallback also wraps Korean text without spaces.
        lines = []
        for paragraph in str(value).splitlines() or [""]:
            line = ""
            for ch in paragraph:
                if line and self.width(line+ch, size, bold) > maxwidth:
                    lines.append(line.rstrip())
                    line = ch.lstrip()
                else:
                    line += ch
            if line or not paragraph:
                lines.append(line.rstrip())
        return lines

    def para(self, value, size=31, color=INK, bold=False, indent=0, gap=10):
        lines = self.wrap(value, WIDTH-2*MARGIN-indent, size, bold)
        for line in lines:
            self.text(MARGIN+indent, self.y, line, size, color, bold)
            self.y += size+15
        self.y += gap

    def heading(self, value):
        self.y += 26
        self.draw.line((MARGIN, self.y, WIDTH-MARGIN, self.y), fill=LINE, width=3)
        self.y += 22
        self.para(value, size=39, color=NAVY, bold=True, gap=18)

    def card(self, title, message, subline):
        x = MARGIN
        width = WIDTH-2*MARGIN
        lines = self.wrap(message, width-64, 39, True)
        sub = self.wrap(subline, width-64, 30)
        h = 58+len(lines)*54+len(sub)*45+30
        self.draw.rounded_rectangle((x,self.y,x+width,self.y+h),radius=24,fill=WHITE)
        self.draw.rounded_rectangle((x,self.y,x+10,self.y+h),radius=5,fill=BLUE)
        self.text(x+32,self.y+24,title,26,BLUE,True)
        yy=self.y+62
        for line in lines:
            self.text(x+32,yy,line,39,NAVY,True); yy+=54
        for line in sub:
            self.text(x+32,yy,line,30,MUTED); yy+=45
        self.y += h+22

    def table(self, headers, widths, rows, *, size=30):
        if sum(widths) != WIDTH-2*MARGIN:
            raise ValueError("bad table width")
        x=MARGIN
        y=self.y
        self.draw.rounded_rectangle((x,y,WIDTH-MARGIN,y+52),radius=9,fill=NAVY)
        xx=x
        for h,w in zip(headers,widths):
            self.text(xx+12,y+10,h,25,WHITE,True)
            xx+=w
        y+=52
        for index,row in enumerate(rows):
            cells=[]
            for cell,w in zip(row,widths):
                # Cell is list of (text, color, bold) triples.
                lines=[]
                for value,color,bold in cell:
                    lines.extend((line,color,bold) for line in self.wrap(value,w-24,size,bold))
                cells.append(lines)
            h=max(len(c) for c in cells)*(size+13)+24
            self.draw.rectangle((x,y,WIDTH-MARGIN,y+h),fill=WHITE if index%2==0 else "#E7EEF3")
            xx=x
            for cell,w in zip(cells,widths):
                yy=y+12
                for line,color,bold in cell:
                    self.text(xx+12,yy,line,size,color,bold)
                    yy+=size+13
                xx+=w
            y+=h
        self.y=y+14

    def finish(self, path):
        height=self.y+48
        if height>7600 or WIDTH+height>10000 or height/WIDTH>20:
            raise RuntimeError("Image exceeds safe Telegram dimensions")
        cropped=self.image.crop((0,0,WIDTH,height))
        path=Path(path)
        path.parent.mkdir(parents=True,exist_ok=True)
        cropped.save(path,format="PNG",optimize=True)
        if path.stat().st_size>9_500_000:
            raise RuntimeError("Image exceeds safe Telegram size")
        return {"width":WIDTH,"height":height,"bytes":path.stat().st_size,
                "sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"format":"PNG"}

def render_image(verification, text, path):
    c=verification["cftc"]; rows=c["rows"]
    _validate_positions(rows)
    repo=verification["repo"]
    curve=verification["treasury_curve_monthly_comparisons"]
    ten=verification["treasury_10y"]; thirty=verification["treasury_30y"]
    cls=verification["classification"]
    page=Page()
    page.para("미 국채 포지셔닝 Watch",size=58,bold=True,color=NAVY,gap=12)
    page.para(f"CFTC {c['latest']}  |  직전 {c['previous']}  |  레포 {repo['date']}",
              size=29,color=MUTED,gap=22)
    page.card("전체 판정 · 추론",cls["overall"],cls["reason"])
    page.card("기술·포지셔닝",cls["technical"],cls["technical_reason"])
    page.para("핵심 2·5·10·30년만 종합 판정에 사용 · 초장기 UB는 별도 관찰",
              size=26,color=MUTED)
    page.heading("01  만기별 레버리지 펀드 포지션")
    page.para("CFTC TFF 선물만 · 계약 수 · 순포지션 = 총롱 − 총숏 · OI = 미결제약정",
              size=26,color=MUTED,gap=10)
    tab=[]
    for name,x in rows.items():
        label={"30년":"30년 ZB","초장기(UB)":"초장기 UB"}.get(name,name)
        change=_integer(x["net_change"])
        delta_color=GREEN if change>0 else RED if change<0 else MUTED
        # Color means a numerical change only; not a trading recommendation.
        driver=verification["position_drivers"][name]
        tab.append([
            [(label,NAVY,True)],
            [(_fmt(x["previous_net"]),MUTED,False),(_fmt(x["net"]),INK,True),
             (f"OI {x['net_oi_pct']:+.1f}%",MUTED,False)],
            [(_fmt(change,True),delta_color,True),(driver,INK,False)],
            [("롱 "+_fmt(x["long_change"],True),INK,False),
             ("숏 "+_fmt(x["short_change"],True),INK,False)]
        ])
    page.table(["만기","직전 → 현재 순포지션","주간 순변화 / 원인","주간 총롱·총숏 변화"],
               [184,354,440,346],tab,size=29)
    page.para("순포지션 개선(+)과 신규 매수·총숏 감소는 동일하지 않습니다.",
              size=27,color=MUTED)

    page.heading("02  미 재무부 국채금리 · 레포 조달금리")
    page.para("달력월 비교 · 변화(bp) = 현재 − 과거 · 1bp = 0.01%p",
              size=26,color=MUTED,gap=9)
    series=[
        ("10년",ten["yield"],ten["date"],curve["10Y"],"10Y",3),
        ("30년",thirty["yield"],thirty["date"],curve["30Y"],"30Y",3),
        ("SOFR",repo["sofr"],repo["date"],repo["monthly_comparisons"]["sofr"],"SOFR",2),
        ("TGCR",repo["tgcr"],repo["date"],repo["monthly_comparisons"]["tgcr"],"TGCR",2),
    ]
    tab=[]
    for name,now,date,anchors,key,precision in series:
        row=[[(name,NAVY,True)],[(f"{now:.{precision}f}%",NAVY,True),(date,MUTED,False)]]
        for values in rate_cells(anchors,key,now,precision):
            lines=[]
            for i,val in enumerate(values):
                color=(RED if val.startswith("+") and val not in ("+0.0bp","+0.00bp") else
                       BLUE if val.startswith("-") else MUTED if i>0 else INK)
                lines.append((val,color,i<2))
            row.append(lines)
        tab.append(row)
    page.table(["지표","현재 / 관측일","1개월 전","2개월 전","3개월 전"],
               [144,280,300,300,300],tab,size=25)
    page.para("목표일이 휴일인 경우 목표일 이전 실제 관측일 사용(최대 7일). 보간 없음.",
              size=25,color=MUTED)
    page.para("SOFR: 담보부 익일물 조달금리 · TGCR: 삼자간 일반담보 레포 금리",
              size=25,color=MUTED)

    page.heading("03  레포 및 장기금리 기술선")
    page.card("레포 "+repo["date"],
              f"{repo['state']}  |  SOFR {repo['sofr']:.2f}%  /  TGCR {repo['tgcr']:.2f}%",
              f"SOFR − TGCR {_delta(repo['spread_bp'],0)}bp  ·  SOFR 전일 {_delta(repo['move_bp'],0)}bp")
    krw=repo_krw(repo,verification.get("dvp_fx"))
    page.para(f"DVP 레포 거래량: {repo['dvp_value']/1e12:,.2f}조달러"
              + (" ("+krw+")" if krw else " (원화 환산 확인 대기)"),
              size=34,bold=True)
    page.para(f"약 1주 {repo['dvp_week_pct']:+.1f}%  |  {repo['dvp_old_date']} → {repo['dvp_date']}",
              size=29,color=MUTED)
    if krw:
        fx=verification["dvp_fx"]
        page.para(f"한국은행 ECOS {fx['date']} · 1달러={fx['krw_per_usd']}원 · 현재 거래량×동일일 환율",
                  size=25,color=MUTED)
    page.para("DVP: 증권과 대금의 동시 결제 방식 · 거래량은 순유입이나 레포 잔액이 아님",
              size=25,color=MUTED)
    page.card("JPM 30년 기술선 · 사용자 제공 2026-09-29 기준",
              f"{thirty['yield']:.2f}%  ({thirty['date']})",
              verification["jpm_30y_signal"])
    page.para("상단  5.59% → 5.78% → 6.00%   /   하단  5.25% → 5.15%",
              size=31,color=NAVY,bold=True)

    page.heading("04  베이시스 · CTD 확인 및 다음 점검")
    # Preserve all original methodology and next-check statements. Source
    # URLs are placed as clickable links in the photo caption, not rasterized.
    selected=False
    for line in text.splitlines():
        if line.startswith("베이시스 해석:"):
            selected=True
        if not selected or not line.strip():
            continue
        if line.startswith(("CTD 공식 설명:","CME CTD·DV01 조회 안내:")):
            continue
        if line.startswith("출처:"):
            page.para(line,size=25,color=MUTED)
        else:
            page.para(line,size=28,color=INK,
                      bold=line.startswith(("베이시스 해석:","CTD·금리 민감도 확인:","다음 확인:")),gap=5)
    page.para("CTD = 최저 인도비용 채권 · DV01 = 금리 1bp 변동당 가치 변화. "
              "현물·선물 순베이시스 및 실제 CTD 교체는 직접 확인 전.",
              size=26,color=MUTED,gap=10)
    page.para("공식 원문 링크는 이미지 아래 설명에 제공 · 모든 관측일과 조회일은 별도 구분",
              size=24,color=MUTED,gap=5)
    page.para("조회: "+verification["checked_at_kst"][:19].replace("T"," ")+" KST",
              size=23,color=MUTED,gap=5)
    return page.finish(path)
