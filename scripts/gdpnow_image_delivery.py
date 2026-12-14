#!/usr/bin/env python3
"""GDPNow-only image delivery. No changes to economic calculations or Telegram route.
A durable attempt is recorded before the single Telegram request. Ambiguous
responses are never replayed; verified receipts can restore the ordinary state
without sending again. A failed data-chart quality gate never sends a text-only economic report.
"""
from __future__ import annotations
import datetime as dt
import hashlib
import html
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from gdpnow_history_recovery import git, remote_head
from gdpnow_long_rates_watch import GdpRow, equivalent_gdpnow_observation

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
ALERT = OUT / "gdpnow_long_rates_alert.html"
PENDING = OUT / "gdpnow_long_rates_pending_state.json"
MARKER = OUT / "gdpnow_long_rates_telegram_confirmed.json"
LEDGER = "data/gdpnow_image_delivery_receipts.json"
LIVE = "data/gdpnow_long_rates_state.json"
KST = ZoneInfo("Asia/Seoul")
DECOR = dict.fromkeys(map(ord, "📊⏱🛢🎯📌📈🧭⚠ℹ🗓🔗🟠🔵🟢🔴⚪️"), None)


def stamp():
    return dt.datetime.now(KST).isoformat(timespec="seconds")


class LineParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.links = []
        self.link = None
        self.anchor = []
        self.bold = False

    def handle_starttag(self, tag, attrs):
        if tag == "b":
            self.bold = True
        if tag == "a":
            self.link = dict(attrs).get("href")
            self.anchor = []

    def handle_data(self, data):
        self.parts.append(data)
        if self.link:
            self.anchor.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.link:
            if urllib.parse.urlsplit(self.link).scheme == "https":
                self.links.append(("".join(self.anchor).strip(), self.link))
            self.link = None


def parse_report(report):
    rows, links = [], []
    for raw in report.splitlines():
        p = LineParser()
        p.feed(raw)
        p.close()
        line = "".join(p.parts).translate(DECOR).strip()
        if line and set(line) == {"━"}:
            continue
        if line:
            # Original headings have a bold tag and no bullet.
            heading = p.bold and not line.startswith(("•", "1.", "2.", "3.", "4.", "5.")) and len(line) < 60
            rows.append((line, heading))
        elif rows and rows[-1][0]:
            rows.append(("", False))
        for link in p.links:
            if link not in links:
                links.append(link)
    if not any(line for line, _ in rows):
        raise ValueError("GDPNow report empty")
    return rows, links


def fonts():
    from PIL import ImageFont
    def get(pattern, size):
        raw = subprocess.check_output(
            ["fc-match", "-f", "%{file}\n%{index}\n%{family}\n", pattern],
            text=True, timeout=8).splitlines()
        if len(raw) < 3 or "Noto Sans CJK" not in raw[2]:
            raise RuntimeError("Korean Noto CJK font unavailable")
        return ImageFont.truetype(raw[0], size=size, index=int(raw[1]))
    return get("Noto Sans CJK KR:style=Regular", 36), get("Noto Sans CJK KR:style=Bold", 42), get("Noto Sans CJK KR:style=Bold", 26)


def wrap(text, font, draw, width):
    # Measure rendered glyphs; never truncate a numeric token or a long URL.
    lines, buf = [], ""
    for ch in text:
        candidate = buf + ch
        if buf and draw.textlength(candidate, font=font) > width:
            cut = buf.rfind(" ")
            if cut > 0 and cut >= len(buf) // 2:
                lines.append(buf[:cut])
                buf = buf[cut+1:] + ch
            else:
                lines.append(buf)
                buf = ch
        else:
            buf = candidate
    if buf:
        lines.append(buf)
    return lines



# Visualization uses the exact same validated snapshot and formatted signal as
# the text report. No network, rate scoring, new quote, or state writes here.
NAVY = "#152942"
INK = "#26394C"
MUTED = "#62758A"
PAPER = "#F4F7FB"
WHITE = "#FFFFFF"
RULE = "#D7E0E9"
UP = "#BA590D"
DOWN = "#216EA7"


def number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (ValueError, TypeError, OverflowError):
        return None


def difference(current, prior):
    return current-prior if current is not None and prior is not None else None


def signed(value, digits=2):
    if value is None:
        return "미확인"
    if abs(value) < .5*10**(-digits):
        value = 0.0
    return f"{value:+.{digits}f}"


def direction_color(value):
    return MUTED if value is None or abs(value)<.005 else UP if value>0 else DOWN


def metric_value(value, unit, sign=False, digits=2):
    if value is None:
        return "미확인"
    return (signed(value,digits) if sign else f"{value:.{digits}f}")+unit


def private_value(row):
    vs = [number(row.get(k)) for k in ("pce","equipment","ipp","nonres","residential")]
    return sum(vs) if all(v is not None for v in vs) else None


def data_metrics(row):
    gdp, inv = number(row.get("gdp")),number(row.get("cipi"))
    return {"gdp":gdp,"private":private_value(row),"final":difference(gdp,inv),
            "pce":number(row.get("pce")),"cipi":inv,"net":number(row.get("net_exports")),
            "govt":number(row.get("govt"))}


def verified_trend(snapshot):
    latest=snapshot["latest"]
    date,quarter=latest["date"],latest.get("quarter")
    gdp=number(latest["gdp"])
    history=[r for r in snapshot.get("commentary_history",[]) if isinstance(r,dict) and r.get("quarter")==quarter]
    anchors=[r for r in history if r.get("date")==date and number(r.get("gdp")) is not None and abs(float(r["gdp"])-gdp)<=.051]
    by_date={}
    if anchors:
        for row in history:
            try:
                d=dt.date.fromisoformat(row["date"]).isoformat()
                v=number(row.get("gdp"))
                if v is not None and d<=date:
                    if d in by_date and by_date[d]!=v:
                        raise ValueError("Conflicting official trend values")
                    by_date[d]=v
            except (TypeError,KeyError):
                continue
    prev=snapshot.get("previous") or {}
    if quarter and prev.get("quarter")==quarter and prev.get("date","")<date and number(prev.get("gdp")) is not None:
        if prev["date"] in by_date and abs(by_date[prev["date"]]-float(prev["gdp"]))>.051:
            raise ValueError("GDPNow prior trend value conflicts with official commentary")
        by_date[prev["date"]]=float(prev["gdp"])
    by_date[date]=gdp
    points=sorted(by_date.items())
    return points,anchors[0].get("growth_changes",[]) if anchors else [],bool(anchors)


def contribution_rows(snapshot):
    latest=snapshot["latest"]
    previous=snapshot.get("previous") or {}
    if not (latest.get("quarter") and latest.get("quarter")==previous.get("quarter") and previous.get("date","")<latest["date"]):
        previous={}
    def vals(row):
        bfi=[number(row.get(k)) for k in ("equipment","ipp","nonres")]
        return [number(row.get("pce")),sum(bfi) if all(v is not None for v in bfi) else None,
                number(row.get("residential")),number(row.get("cipi")),number(row.get("net_exports")),number(row.get("govt"))]
    a,b=vals(previous),vals(latest)
    return [{"name":k,"before":x,"current":y,"delta":difference(y,x)} for k,x,y in zip(
        ("민간소비","비주택 고정투자","주택투자","민간재고","순수출","정부지출"),a,b)]


def treasury_pairs(snapshot):
    data=snapshot.get("treasury_daily") or {}
    rows=[]
    for name,key in (("10년물","ust10"),("30년물","ust30")):
        a,b=data.get(key+"_previous"),data.get(key)
        try:
            if not a or not b or len(a)!=2 or len(b)!=2:
                continue
            if dt.date.fromisoformat(a[0])>=dt.date.fromisoformat(b[0]):
                continue
            av,bv=number(a[1]),number(b[1])
            if av is not None and bv is not None:
                rows.append({"name":name,"dates":[a[0],b[0]],"before":av,"current":bv,"delta_bp":(bv-av)*100})
        except (TypeError,ValueError,KeyError):
            continue
    return rows


def arrow(value):
    return "↓ " if value is not None and value<-.005 else "↑ " if value is not None and value>.005 else ""


def time_label(point):
    if not isinstance(point,dict):
        return None
    try:
        t=dt.datetime.fromisoformat(str(point.get("timestamp_kst","")))
        if t.tzinfo is None:
            return None
        return t.astimezone(KST).strftime("%m/%d %H:%M")
    except (TypeError,ValueError):
        return None


def observed(point, field):
    t=time_label(point)
    v=number(point.get(field)) if isinstance(point,dict) else None
    if t is None or v is None:
        return None
    return {"v":v,"time":t}


def visual_model(report, snapshot, reaction):
    latest=snapshot.get("latest") or {}
    previous=snapshot.get("previous") or {}
    date=str(latest.get("date",""))
    quarter=str(latest.get("quarter") or "")
    try:
        gap=(dt.date.fromisoformat(date)-dt.date.fromisoformat(str(previous.get("date","")))).days
    except (ValueError,TypeError):
        gap=None
    comparable=bool(quarter and previous.get("quarter")==quarter and gap is not None and 0<gap<=14)
    current=data_metrics(latest)
    if current["gdp"] is None or current["cipi"] is None:
        raise ValueError("Verified GDP/inventory missing from visual snapshot")
    before=data_metrics(previous) if comparable else data_metrics({})
    metrics=[]
    for key,label,unit,sign in (
        ("gdp","GDPNow 성장률","%",False),
        ("private","민간 최종수요 기여","%p",True),
        ("final","재고 제외 최종판매","%",False),
        ("pce","민간소비 기여","%p",True),
        ("cipi","재고 기여","%p",True),
        ("net","순수출 기여","%p",True),
        ("govt","정부지출 기여","%p",True),
    ):
        metrics.append({"key":key,"label":label,"unit":unit,"sign":sign,
                        "current":current[key],"before":before[key],
                        "delta":difference(current[key],before[key])})
    lines=[v for v,_ in parse_report(report)[0] if v]
    idx=next((i for i,v in enumerate(lines[:7]) if any(k in v for k in
              ("장기금리 상승 압력","장기금리 하락 압력","장기금리 영향 혼합",
               "금리 영향 판단 유보","금리 방향 판단 유보","금리 방향 판단 보류"))),None)
    label=lines[idx].lstrip("🟦🟧🟨 ") if idx is not None else "기존 금리 방향 판정 확인 필요"
    thesis=lines[idx+1] if idx is not None and idx+1<len(lines) else "상세 보고서의 기존 판정 참조"
    if not comparable:
        thesis="직전 동일 분기의 공식 비교값 미확인 또는 비교 불가. 변화폭 표시 보류."
        # The original report remains available. Do not invent a pressure
        # direction when the structured input cannot reproduce its comparison.
        label="비교 불가 — 방향 판단 유보"
    rate_color=UP if "상승 압력" in label else DOWN if "하락 압력" in label else MUTED
    daily=[v for v in lines if re.match(r"•\s*미국\s+(10Y|30Y|10년물|30년물)",v)
           and ("미 재무부" in v or "FRED" in v)]
    next_line=next((v for v in lines if "다음 Atlanta Fed 업데이트:" in v),None)
    # Exact timestamps remain those captured by the existing source step.
    # A mismatched date or absent timestamp invalidates the event quote panel,
    # never the already verified economic observation.
    market_ok=False
    if isinstance(reaction,dict) and reaction.get("event_date")==date:
        try:
            event=dt.datetime.fromisoformat(str(reaction.get("release_timestamp_kst","")))
            market_ok=event.tzinfo is not None
        except (TypeError,ValueError):
            market_ok=False
    def series(key,field,points):
        raw=(reaction.get(key) or {}) if market_ok else {}
        return {k:observed(raw.get(k),field) for k in points}
    rates=[]
    for key,name in (("ten_year","미국 10년물"),("thirty_year","미국 30년물")):
        pts=series(key,"yield_pct",("pre","at_release","plus_5m","plus_30m"))
        changes={}
        for k,dkey in (("at_release","change_at_bp"),("plus_5m","change_5m_bp"),("plus_30m","change_30m_bp")):
            # Do not show a delta unless both exact underlying quotes exist.
            changes[k]=number((reaction.get(key) or {}).get(dkey)) if market_ok and pts["pre"] and pts[k] else None
        rates.append({"name":name,"points":pts,"changes":changes})
    oils=[]
    for key,name in (("brent","Brent"),("wti","WTI")):
        pts=series(key,"price_usd",("previous_close","pre","at_release","plus_30m"))
        raw=(reaction.get(key) or {}) if market_ok else {}
        oils.append({"name":name,"points":pts,
                     "day":number(raw.get("day_change_at_pct")) if pts["previous_close"] and pts["at_release"] else None,
                     "after":number(raw.get("change_30m_pct")) if pts["pre"] and pts["plus_30m"] else None})
    share=current["cipi"]/current["gdp"]*100 if abs(current["gdp"])>.05 else None
    trend,growth,official_history=verified_trend(snapshot)
    components=contribution_rows(snapshot)
    known=[r for r in components if r["delta"] is not None]
    driver=max(known,key=lambda x:abs(x["delta"])) if known else None
    cause=(f"최대 기여도 변화: {driver['name']} {signed(driver['before'])} → {signed(driver['current'])}%p ({signed(driver['delta'])}%p)." if driver else "직전 기여도 비교 미확인.")
    return {"trend":trend,"official_history":official_history,"official_growth":growth,
            "components":components,"driver":driver,"cause":cause,"daily_pairs":treasury_pairs(snapshot),
            "revision":snapshot.get("same_date_revision"),"gaps":snapshot.get("history_gap_candidates") or [],
            "date":date,"quarter":quarter,"prior_date":previous.get("date") if comparable else None,
            "metrics":metrics,"label":label,"thesis":thesis,"rate_color":rate_color,
            "share":share,"rates":rates,"oils":oils,"daily":daily,"next":next_line,
            "event":event.astimezone(KST).strftime("%Y-%m-%d %H:%M KST") if market_ok else None,
            "market_confirmation":str(reaction.get("market_confirmation_30m") or reaction.get("market_confirmation_5m") or "확인 불가") if market_ok else "확인 불가",
            "oil_signal":str(reaction.get("oil_rate_signal") or "판정 보류") if market_ok else "판정 보류"}


def load_visual_inputs(state):
    snapshot=json.loads((OUT/"gdpnow_long_rates_rows.json").read_text(encoding="utf-8"))
    latest=snapshot.get("latest") or {}
    pending=state["latest"]
    # The chart cannot silently use a stale or different observation.
    for key in ("date","quarter","gdp","cipi","pce","equipment","ipp","nonres",
                "residential","govt","net_exports"):
        if latest.get(key)!=pending.get(key):
            raise RuntimeError("GDPNow chart snapshot differs from pending verified state")
    try:
        reaction=json.loads((OUT/"gdpnow_intraday_rate_reaction.json").read_text(encoding="utf-8"))
        if not isinstance(reaction,dict):
            reaction={}
    except (ValueError,OSError):
        reaction={}
    return snapshot,reaction


def draw_dashboards(report,snapshot,reaction):
    from PIL import Image,ImageDraw,ImageFont
    model=visual_model(report,snapshot,reaction)
    normal,bold,small=fonts()
    big=ImageFont.truetype(bold.path,68,index=bold.index)
    medium=ImageFont.truetype(bold.path,32,index=bold.index)
    tiny=ImageFont.truetype(normal.path,23,index=normal.index)
    unit_font=ImageFont.truetype(normal.path,28,index=normal.index)
    width=1200
    images=[]
    def base(height,subtitle):
        im=Image.new("RGB",(width,height),PAPER)
        d=ImageDraw.Draw(im)
        d.rectangle((0,0,width,88),fill=NAVY)
        d.text((54,24),"GDPNow | 미국 장기금리",font=small,fill=WHITE)
        d.text((1146,24),model["date"]+"  "+subtitle,font=small,fill=WHITE,anchor="rt")
        return im,d
    def panel(d,x1,y1,x2,y2,fill=WHITE):
        d.rounded_rectangle((x1,y1,x2,y2),radius=20,fill=fill,outline=RULE,width=2)
    def lines(d,x,y,value,font,color,maxwidth,step):
        for v in wrap(str(value),font,d,maxwidth):
            d.text((x,y),v,font=font,fill=color,anchor="lt")
            y+=step
        return y
    def fit(d,x,y,value,font,color,limit,anchor="lt"):
        # Numbers or labels never clipped. Reduce only when necessary.
        while d.textlength(value,font=font)>limit and font.size>19:
            font=ImageFont.truetype(font.path,font.size-1,index=font.index)
        if d.textlength(value,font=font)>limit:
            raise RuntimeError("Chart label cannot fit")
        d.text((x,y),value,font=font,fill=color,anchor=anchor)
    def kpi(d,x,y,w,m):
        panel(d,x,y,x+w,y+218)
        d.text((x+26,y+22),m["label"],font=medium,fill=MUTED,anchor="lt")
        fit(d,x+26,y+73,metric_value(m["current"],m["unit"],m["sign"]),big,NAVY,w-52)
        a=metric_value(m["before"],m["unit"],m["sign"])
        change=arrow(m["delta"])+metric_value(m["delta"],"%p",True)
        fit(d,x+26,y+164,f"직전 {a}  |  변화 {change}",small,direction_color(m["delta"]),w-52)
    im,d=base(1900,"경제지표 요약")
    d.text((54,116),f"{model['quarter'] or '분기 미확인'} · 공식 전망 갱신",font=medium,fill=MUTED)
    panel(d,54,171,1146,348,WHITE)
    d.rectangle((54,186,64,333),fill=model["rate_color"])
    fit(d,86,195,model["label"],bold,model["rate_color"],1028)
    lines(d,86,252,model["thesis"],unit_font,INK,1028,39)
    kpi(d,54,370,535,model["metrics"][0])
    kpi(d,611,370,535,model["metrics"][1])
    d.text((54,620),"공식 직전 발표 → 신규 발표",font=bold,fill=NAVY)
    compare=(str(model["prior_date"])+" → "+model["date"]) if model["prior_date"] else "직전 동일 분기 공식 비교값 미확인"
    d.text((54,678),compare,font=small,fill=MUTED)
    panel(d,54,722,1146,1514)
    d.text((78,746),"항목",font=small,fill=MUTED)
    d.text((522,746),"직전",font=small,fill=MUTED,anchor="rt")
    d.text((698,746),"현재",font=small,fill=MUTED,anchor="rt")
    d.text((891,746),"변화 방향",font=small,fill=MUTED,anchor="mt")
    d.text((1120,746),"%p 변화",font=small,fill=MUTED,anchor="rt")
    deltas=[abs(m["delta"]) for m in model["metrics"] if m["delta"] is not None]
    scale=max(deltas+[.01])
    mid=888
    d.line((mid,795,mid,1483),fill="#B5C4D2",width=2)
    for i,m in enumerate(model["metrics"]):
        y=810+i*96
        d.line((78,y+76,1120,y+76),fill=RULE,width=1)
        fit(d,78,y+15,m["label"],medium,INK,300)
        fit(d,522,y+15,metric_value(m["before"],m["unit"],m["sign"]),unit_font,MUTED,143,"rt")
        fit(d,698,y+15,metric_value(m["current"],m["unit"],m["sign"]),unit_font,NAVY,163,"rt")
        delta=m["delta"]
        if delta is not None and abs(delta)>.0000001:
            end=mid+delta/scale*118
            d.rounded_rectangle((min(mid,end),y+14,max(mid,end),y+46),radius=3,fill=direction_color(delta))
        elif delta==0:
            d.ellipse((mid-4,y+26,mid+4,y+34),fill=MUTED)
        else:
            d.text((mid,y+15),"—",font=small,fill=MUTED,anchor="mt")
        fit(d,1120,y+15,signed(delta),medium,direction_color(delta),108,"rt")
    d.text((78,1481),"왼쪽: 하락    오른쪽: 상승    회색: 미확인/보합",font=tiny,fill=MUTED)
    panel(d,54,1538,1146,1688)
    d.text((80,1560),"재고 기여 비중",font=medium,fill=MUTED)
    share=metric_value(model["share"],"%",False,1)
    d.text((80,1606),share,font=bold,fill=NAVY)
    lines(d,350,1570,"재고 기여도 ÷ GDP 성장률. 음수 또는 100% 초과도 가능한 기여 비율입니다.",unit_font,INK,750,40)
    fit(d,54,1720,model["cause"],medium,INK,1090)
    d.text((54,1770),"GDP 구성의 이론적 압력과 실제 시장 반응은 별개입니다.",font=unit_font,fill=INK)
    if model["next"]:
        fit(d,54,1828,model["next"].lstrip("• "),small,MUTED,1088)
    images.append(im)

    # The first chart uses a true calendar-date axis and only verified points.
    # Components use a signed zero-centred scale; no artificial values/filled gaps.
    im,d=base(1900,"전망 추세·성장 구성")
    d.text((54,116),"분기 내 GDPNow 전망 추세",font=bold,fill=NAVY)
    pts=model["trend"]
    panel(d,54,180,1146,680)
    fit(d,80,199,f"실제 확인 {len(pts)}개 발표 · {pts[0][0]} ~ {pts[-1][0]}",small,MUTED,1040)
    xs0,xs1,ys0,ys1=140,1086,280,570
    dates=[dt.date.fromisoformat(x[0]) for x in pts]
    vs=[x[1] for x in pts]
    low=math.floor(min(vs)*2)/2-.25
    high=math.ceil(max(vs)*2)/2+.25
    if high-low<.5:
        high=low+.5
    def xp(day):
        return xs0+(day-dates[0]).days/max(1,(dates[-1]-dates[0]).days)*(xs1-xs0)
    def yp(v):
        return ys1-(v-low)/(high-low)*(ys1-ys0)
    for j in range(5):
        v=low+(high-low)*j/4
        y=yp(v)
        d.line((xs0,y,xs1,y),fill=RULE,width=2)
        d.text((xs0-14,y),f"{v:.1f}%",font=tiny,fill=MUTED,anchor="rm")
    coords=[(xp(day),yp(v)) for day,v in zip(dates,vs)]
    if len(coords)>1:
        d.line(coords,fill="#257A73",width=7,joint="curve")
    for i,(x,y) in enumerate(coords):
        rr=9 if i==len(coords)-1 else 5
        d.ellipse((x-rr,y-rr,x+rr,y+rr),fill="#257A73",outline=WHITE,width=2)
    ticks=sorted(set(round(i*(len(pts)-1)/min(4,len(pts)-1)) for i in range(min(4,len(pts)-1)+1))) if len(pts)>1 else [0]
    lastx=-1000
    for j in ticks:
        x=xp(dates[j])
        if j!=ticks[-1] and xp(dates[ticks[-1]])-x<130:
            continue
        if x-lastx<130:
            continue
        d.text((x,ys1+24),dates[j].strftime("%m/%d"),font=small,fill=MUTED,anchor="mt")
        lastx=x
    d.text((xs1,238),f"최신 {vs[-1]:.2f}%",font=medium,fill="#257A73",anchor="rt")
    if len(pts)==1:
        d.text((600,400),"비교 가능한 과거 관측 미확인",font=medium,fill=MUTED,anchor="mm")
    note="공식 발표 이력 + 검증된 직전·최신 정밀값" if model["official_history"] else "공식 전체 이력 미확인 · 확인된 직전·최신만 표시"
    fit(d,80,641,note+" / 미발표일 값 없음",tiny,MUTED,1040)
    d.text((54,711),"성장 기여도 구성 | %p",font=bold,fill=NAVY)
    panel(d,54,777,1146,1353)
    d.text((80,802),"항목",font=small,fill=MUTED)
    d.text((735,802),"현재 기여도",font=small,fill=MUTED,anchor="mt")
    d.text((1120,802),"직전 대비",font=small,fill=MUTED,anchor="rt")
    vals=[abs(r["current"]) for r in model["components"] if r["current"] is not None]
    scale=max(vals+[.01]); mid=700
    d.line((mid,850,mid,1315),fill="#AEBECB",width=2)
    for i,r in enumerate(model["components"]):
        y=858+i*77
        fit(d,80,y+8,r["name"],medium,INK,250)
        v=r["current"]
        if v is not None:
            end=mid+v/scale*275
            if abs(v)>.0000001:
                d.rectangle((min(mid,end),y+10,max(mid,end),y+40),fill=direction_color(v))
            else:
                d.ellipse((mid-4,y+19,mid+4,y+27),fill=MUTED)
            fit(d,365,y+5,signed(v),small,NAVY,100,"rt")
        else:
            d.text((365,y+8),"미확인",font=small,fill=MUTED,anchor="rt")
        fit(d,1120,y+7,arrow(r["delta"])+signed(r["delta"]),small,direction_color(r["delta"]),120,"rt")
        d.line((80,y+64,1120,y+64),fill=RULE,width=1)
    panel(d,54,1380,1146,1842)
    y=1402
    d.text((80,y),"변화 원인과 다음 확인 조건",font=medium,fill=NAVY); y+=52
    y=lines(d,80,y,model["cause"],unit_font,INK,1040,39)+8
    for row in model["official_growth"][:2]:
        if row.get("label") and number(row.get("previous")) is not None and number(row.get("latest")) is not None:
            msg=f"공식 설명: {row['label']} 성장률 {row['previous']:.1f}% → {row['latest']:.1f}% (연율)"
            y=lines(d,80,y,msg,unit_font,INK,1040,39)+4
    if model["revision"]:
        old=number(model["revision"].get("gdp"))
        now=model["metrics"][0]["current"]
        y=lines(d,80,y,f"동일일 수정: {metric_value(old,'%')} → {metric_value(now,'%')} ({metric_value(difference(now,old),'%p',True)}) · 직전 발표와 별개",unit_font,INK,1040,39)+4
    if model["gaps"]:
        y=lines(d,80,y,"중간 공식 관측 발견: 발송 기록은 별도 대조 필요. 누적 변화를 단일 발표로 보지 않음.",unit_font,INK,1040,39)+4
    pressure=model["label"]
    impact=("금리 상승 압력이 실제 금리로 이어지면 성장주 할인율·주택 금융비용 부담." if "상승 압력" in pressure else
            "금리 하락이 이어지면 성장주 할인율에 우호적이나 경기 약화는 실적에 부담." if "하락 압력" in pressure else
            "신호 혼합: 성장주·경기민감주 방향 단정 금지. 실적과 실제 시장금리 확인.")
    y=lines(d,80,y,impact,unit_font,INK,1040,39)+5
    nextcheck="소비·민간투자·물가와 국채수급을 확인. 주택 기여 하락 시 주택·건설 수요 둔화 가능."
    y=lines(d,80,y,nextcheck,unit_font,INK,1040,39)
    if y>1824:
        raise RuntimeError("Trend interpretation panel overflow")
    d.text((54,1864),"출처: 애틀랜타 연준 공식 해설 / GDPNow 기여도 검증 원자료",font=tiny,fill=MUTED)
    images.append(im)

    im,d=base(1980,"시장 반응")
    d.text((54,114),"실제 금리·유가 반응",font=bold,fill=NAVY)
    panel(d,54,173,1146,318)
    d.text((78,195),"FRED 데이터 갱신 시각 (최초 공개 시각과 다를 수 있음)",font=small,fill=MUTED)
    d.text((78,245),model["event"] or "당시 시각 미확인",font=bold,fill=NAVY if model["event"] else MUTED)
    d.text((54,346),"미국 국채금리 | 갱신 직전 대비 bp",font=medium,fill=NAVY)
    panel(d,54,404,1146,802)
    xs=[390,620,842,1120]
    keys=["pre","at_release","plus_5m","plus_30m"]
    for x,t in zip(xs,["직전","갱신 인근","+5분","+30분"]):
        d.text((x,430),t,font=small,fill=MUTED,anchor="rt")
    for i,row in enumerate(model["rates"]):
        y=486+i*142
        d.line((78,y-12,1120,y-12),fill=RULE,width=1)
        fit(d,78,y,row["name"],medium,INK,180)
        for x,key in zip(xs,keys):
            pt=row["points"][key]
            v=metric_value(pt["v"] if pt else None,"%",False,4)
            fit(d,x,y,v,medium,NAVY if pt else MUTED,205,"rt")
            if pt:
                d.text((x,y+43),pt["time"],font=tiny,fill=MUTED,anchor="rt")
            if key!="pre":
                dv=row["changes"].get(key)
                d.text((x,y+81),metric_value(dv,"bp",True),font=small,fill=direction_color(dv),anchor="rt")
    d.text((78,757),"시장 확인: "+model["market_confirmation"],font=small,fill=MUTED)
    d.text((54,830),"유가 | 달러/배럴 · 전일 대비와 갱신 후 변화 분리",font=medium,fill=NAVY)
    panel(d,54,886,1146,1308)
    for x,t in zip(xs,["전일 종가","갱신 인근","전일 대비","+30분"]):
        d.text((x,913),t,font=small,fill=MUTED,anchor="rt")
    for i,row in enumerate(model["oils"]):
        y=966+i*144
        d.line((78,y-12,1120,y-12),fill=RULE,width=1)
        d.text((78,y),row["name"],font=medium,fill=INK)
        for x,key in ((xs[0],"previous_close"),(xs[1],"at_release"),(xs[3],"plus_30m")):
            pt=row["points"][key]
            fit(d,x,y,metric_value(pt["v"] if pt else None,"",False),medium,NAVY if pt else MUTED,190,"rt")
            if pt:
                d.text((x,y+44),pt["time"],font=tiny,fill=MUTED,anchor="rt")
        d.text((xs[2],y),metric_value(row["day"],"%",True),font=medium,fill=direction_color(row["day"]),anchor="rt")
        fit(d,xs[3],y+83,"직전 대비 "+metric_value(row["after"],"%",True),tiny,direction_color(row["after"]),228,"rt")
    fit(d,78,1260,"유가 압력: "+model["oil_signal"],small,MUTED,1042)
    d.text((54,1340),"미 재무부·FRED 일일값 (당시값 아님)",font=medium,fill=NAVY)
    panel(d,54,1394,1146,1722)
    yy=1422
    pairs=model["daily_pairs"]
    if pairs:
        for row in pairs:
            msg=f"{row['name']} {row['dates'][0][5:]} {row['before']:.2f}% → {row['dates'][1][5:]} {row['current']:.2f}%"
            fit(d,78,yy,msg,unit_font,INK,745)
            fit(d,1120,yy,arrow(row["delta_bp"])+metric_value(row["delta_bp"],"bp",True,1),medium,direction_color(row["delta_bp"]),245,"rt")
            # Compare both maturities on the same absolute bp scale.
            maxbp=max(abs(x["delta_bp"]) for x in pairs) or 1
            center=850
            end=center+row["delta_bp"]/maxbp*110
            if abs(row["delta_bp"])>.0001:
                d.rectangle((min(center,end),yy+41,max(center,end),yy+54),fill=direction_color(row["delta_bp"]))
            yy+=70
        extra=[x for x in model["daily"] if "미 재무부" not in x]
    else:
        extra=model["daily"] or ["일일 금리 자료 미확인"]
    for line in extra:
        yy=lines(d,78,yy,line,unit_font,INK,1040,40)+9
        if yy>1706:
            raise RuntimeError("Daily quote panel overflow")
    lines(d,54,1760,"시각·관측값이 없으면 미확인으로 표시하며 현재값으로 대체하지 않습니다. 금리 반응과 GDP 구성 압력의 일치는 인과관계의 증거가 아닙니다.",unit_font,INK,1092,42)
    d.text((54,1910),"출처: 기존 보고의 검증된 관측 및 일일 자료 · 상세 다음 장",font=small,fill=MUTED)
    images.append(im)
    return images,model


def render(report, date, prefix="gdpnow_report", directory=OUT, snapshot=None, reaction=None):
    from PIL import Image, ImageDraw
    rows, links = parse_report(report)
    normal, bold, small = fonts()
    width, max_height = 1200, 2080
    margin, top, bottom = 64, 114, 80
    available = max_height - top - bottom
    dummy = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    pages, page, used = [], [], 0

    def flush():
        nonlocal page, used
        if page:
            pages.append(page)
        page, used = [], 0

    for line, heading in rows:
        if not line:
            if used and used + 16 <= available:
                page.append(("", False, 16))
                used += 16
            continue
        font = bold if heading else normal
        height = 62 if heading else 52
        wrapped = wrap(line, font, dummy, width - margin * 2)
        # Avoid a heading at the bottom with no following context.
        if heading and used and used + len(wrapped)*height + 55 > available:
            flush()
        for part in wrapped:
            if used + height > available:
                flush()
            page.append((part, heading, height))
            used += height
    flush()
    # Avoid a nearly empty orphan page while retaining every original line.
    if len(pages)>1 and sum(x[2] for x in pages[-1])<300:
        while len(pages[-2])>12 and sum(x[2] for x in pages[-1])<560:
            pages[-1].insert(0,pages[-2].pop())
    visuals,model = draw_dashboards(report,snapshot,reaction or {}) if snapshot is not None else ([],None)
    total = len(visuals)+len(pages)
    if not pages or total > 10:
        raise RuntimeError("Report cannot fit a single Telegram photo album without omission")
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob(prefix + "_*.png"):
        old.unlink()
    paths = []
    for i,img in enumerate(visuals,1):
        d=ImageDraw.Draw(img)
        d.text((1146,img.height-22),f"{i}/{total}",font=small,fill=MUTED,anchor="rb")
        path=directory/f"{prefix}_{i:02d}.png"
        img.save(path,optimize=True)
        if path.stat().st_size>10_000_000 or sum(img.size)>10000 or max(img.size)/min(img.size)>20:
            raise RuntimeError("Telegram dashboard dimensions/size rejected locally")
        paths.append(path)
    for i, lines in enumerate(pages, len(visuals)+1):
        h = max(440, top + sum(x[2] for x in lines) + bottom)
        img = Image.new("RGB", (width, h), "#F7F9FC")
        draw = ImageDraw.Draw(img)
        draw.rectangle((0, 0, width, 82), fill="#172D48")
        draw.text((margin, 20), "GDPNow · 미국 장기금리", font=small, fill="#FFFFFF")
        label = f"{date}  |  상세 {i}/{total}"
        draw.text((width-margin, 20), label, font=small, fill="#FFFFFF", anchor="ra")
        y = top
        for line, heading, height in lines:
            if line:
                color = "#152942" if heading else "#25354A"
                if heading and "장기금리 상승 압력" in line:
                    color = "#B45309"
                elif heading and "장기금리 하락 압력" in line:
                    color = "#176A63"
                elif heading and "판단 유" in line:
                    color = "#64748B"
                draw.text((margin, y), line, font=bold if heading else normal, fill=color, anchor="lt")
            y += height
        draw.line((margin, h-54, width-margin, h-54), fill="#CBD5E1", width=2)
        draw.text((margin, h-44), "공식 GDPNow 기반 · 실제 시장 반응과 구분", font=small, fill="#52677E", anchor="lt")
        path = directory / f"{prefix}_{i:02d}.png"
        img.save(path, optimize=True)
        if path.stat().st_size > 10_000_000 or width+h > 10000 or max(width,h)/min(width,h)>20:
            raise RuntimeError("Telegram photo dimensions/size rejected locally")
        paths.append(path)
    if model is not None:
        # Reopen every final PNG before delivery. The checks exercise the
        # rendered chart area, not just the presence of a chart function.
        for p in paths:
            with Image.open(p) as check:
                if check.format!="PNG" or check.width!=1200 or check.height>2080:
                    raise RuntimeError("GDPNow image quality: invalid PNG/dimensions")
                check.verify()
        def pixels(path,box,color):
            with Image.open(path) as check:
                colors=check.convert("RGB").crop(box).getcolors(1000000) or []
            from PIL import ImageColor
            rgb=ImageColor.getrgb(color)
            return next((n for n,c in colors if c==rgb),0)
        if len(visuals)<3:
            raise RuntimeError("GDPNow image quality: missing overview chart pages")
        if len(model["trend"])>1 and pixels(paths[1],(135,275,1095,580),"#257A73")<80:
            raise RuntimeError("GDPNow image quality: trend line missing")
        if any(m["delta"] is not None and abs(m["delta"])>.005 for m in model["metrics"]):
            if sum(pixels(paths[0],(765,800,1015,1480),c) for c in (UP,DOWN))<50:
                raise RuntimeError("GDPNow image quality: change bars missing")
        if any(c["current"] is not None and abs(c["current"])>.005 for c in model["components"]):
            if sum(pixels(paths[1],(420,850,980,1315),c) for c in (UP,DOWN))<80:
                raise RuntimeError("GDPNow image quality: contribution bars missing")
        manifest={"status":"passed","date":model["date"],"pages":[p.name for p in paths],
                  "trend_points":model["trend"],"metrics":model["metrics"],"components":model["components"],
                  "daily_pairs":model["daily_pairs"],"official_growth":model["official_growth"],
                  "prior_date":model["prior_date"],"source_history_anchored":model["official_history"],
                  "human_visual_review":"not performed by automated check"}
        (directory/(prefix+"_quality.json")).write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        print(f"GDPNow PNG quality gate passed: {len(paths)} pages, {len(model['trend'])} verified trend observations")
    return paths, links


def read_json_at(head, path):
    if not git("ls-tree", head, "--", path).stdout.strip():
        return {}
    value = json.loads(git("show", f"{head}:{path}").stdout)
    if not isinstance(value, dict):
        raise RuntimeError("GDPNow delivery/state JSON invalid")
    return value


def equivalent(a, b):
    r = dict(b["latest"])
    r.pop("final_sales", None)
    row = GdpRow(**r)
    v = [getattr(row,k) for k in ("pce","equipment","ipp","nonres","residential")]
    private = sum(v) if all(x is not None for x in v) else None
    return equivalent_gdpnow_observation(a,row,private)


def lookup(ledger, state):
    matches = [(k,v) for k,v in ledger.items()
               if isinstance(v,dict) and isinstance(v.get("observation"),dict)
               and equivalent(v["observation"],state)]
    if len(matches) > 1:
        raise RuntimeError("Multiple matching GDPNow delivery records; manual review required")
    return matches[0] if matches else (None,None)


def transition(key, old, new):
    """Non-force atomic isolated-index update; no writes to other watch lanes."""
    for _ in range(5):
        head = remote_head()
        ledger = read_json_at(head, LEDGER)
        current = ledger.get(key)
        if current == new:
            return
        if current != old:
            raise RuntimeError("GDPNow delivery record changed; refusing overwrite")
        if old is None:
            if lookup(ledger,new["observation"])[1] is not None:
                raise RuntimeError("Equivalent GDPNow delivery already recorded")
            live = read_json_at(head,LIVE)
            if live.get("observation_key") and (
                equivalent(live,new["observation"]) or
                str(live.get("latest",{}).get("date","")) > new["observation"]["latest"]["date"]
            ):
                raise RuntimeError("GDPNow live state already confirmed or newer; refusing replay")
        ledger[key] = new
        value = json.dumps(ledger, ensure_ascii=False, indent=2) + "\n"
        blob = git("hash-object","-w","--stdin",input_text=value).stdout.strip()
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ,GIT_INDEX_FILE=str(pathlib.Path(tmp)/"index"))
            git("read-tree",head,env=env)
            git("update-index","--add","--cacheinfo",f"100644,{blob},{LEDGER}",env=env)
            tree = git("write-tree",env=env).stdout.strip()
        commit = git("-c","user.name=github-actions[bot]","-c",
                     "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                     "commit-tree",tree,"-p",head,"-m",
                     "Record GDPNow image delivery "+new["status"]).stdout.strip()
        if git("push","--quiet","origin",f"{commit}:refs/heads/main",allow_failure=True).returncode == 0:
            if read_json_at(remote_head(),LEDGER).get(key) == new:
                return
    raise RuntimeError("GDPNow image delivery record could not be persisted")


class Rejected(RuntimeError):
    """Telegram explicitly rejected the entire request; not an uncertain send."""


def telegram(token, method, fields, files=()):
    if files:
        boundary = "gdpnow-" + uuid.uuid4().hex
        chunks = []
        for name,value in fields.items():
            chunks.extend([f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n".encode(),
                           str(value).encode("utf-8"),b"\r\n"])
        for name,path,mime in files:
            chunks.extend([f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{path.name}\"\r\nContent-Type: {mime}\r\n\r\n".encode(),
                           path.read_bytes(),b"\r\n"])
        chunks.append(f"--{boundary}--\r\n".encode())
        data = b"".join(chunks)
        headers = {"Content-Type":"multipart/form-data; boundary="+boundary}
    else:
        data = urllib.parse.urlencode(fields).encode("utf-8")
        headers = {}
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}",
                                 data=data,headers=headers,method="POST")
    try:
        with urllib.request.urlopen(req,timeout=35) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:
            payload = {}
        if exc.code in (400,401,403,404,413,429) and payload.get("ok") is False:
            raise Rejected(f"Telegram {method} explicitly rejected ({exc.code})") from None
        raise RuntimeError(f"Telegram {method} response unverified (HTTP {exc.code})") from None
    except Exception as exc:
        raise RuntimeError(f"Telegram {method} response unverified: {type(exc).__name__}") from None
    if result.get("ok") is not True:
        raise RuntimeError(f"Telegram {method} response unverified")
    return result.get("result")


def verify_receipts(result, expected_chat, count, mode):
    messages = result if isinstance(result,list) else [result]
    if len(messages) != count:
        raise RuntimeError("Telegram receipt count mismatch; no automatic replay")
    ids = []
    for receipt in messages:
        if not isinstance(receipt,dict):
            raise RuntimeError("Telegram receipt malformed")
        mid = receipt.get("message_id")
        if (receipt.get("chat") or {}).get("id") != expected_chat or type(mid) is not int or mid <= 0:
            raise RuntimeError("Telegram destination/message receipt mismatch")
        if mode=="image" and not receipt.get("photo"):
            raise RuntimeError("Telegram receipt lacks photo")
        if mode=="document" and not receipt.get("document"):
            raise RuntimeError("Telegram receipt lacks document")
        ids.append(mid)
    if len(set(ids)) != len(ids):
        raise RuntimeError("Telegram returned duplicate message IDs")
    return ids


def caption(date, links):
    text = f"<b>미국 GDPNow·장기금리 | {html.escape(date)}</b>\n공식 출처: "
    text += " · ".join(f'<a href="{html.escape(url,quote=True)}">{html.escape(name)}</a>' for name,url in links)
    # Telegram counts visible UTF-16 text after parsing; source names are short.
    visible = f"미국 GDPNow·장기금리 | {date}\n공식 출처: " + " · ".join(name for name,_ in links)
    if len(visible.encode("utf-16-le"))//2 > 1024:
        raise RuntimeError("Caption exceeds Telegram limit")
    return text


def write_marker(entry):
    OUT.mkdir(exist_ok=True)
    marker = {
        "telegram_delivery_confirmed":True,"chat_id_verified":True,
        "lane":"gdpnow_long_rates","message_ids":entry["message_ids"],
        "delivery_mode":entry["mode"],"confirmed_at_kst":entry["confirmed_at_kst"],
        "observation_key":entry["observation"]["observation_key"],
    }
    MARKER.write_text(json.dumps(marker,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


def main():
    if os.getenv("GITHUB_REF") != "refs/heads/main":
        raise RuntimeError("GDPNow production sender restricted to main")
    if not ALERT.exists():
        return 0
    if MARKER.exists():
        MARKER.unlink()
    state = json.loads(PENDING.read_text(encoding="utf-8"))
    report = ALERT.read_text(encoding="utf-8")
    date = state["latest"]["date"]
    ledger = read_json_at(remote_head(),LEDGER)
    key, old = lookup(ledger,state)
    if old and old.get("status") == "confirmed":
        write_marker(old)
        print("GDPNow confirmed receipt restored; no duplicate send")
        return 0
    if old and old.get("status") != "rejected":
        raise RuntimeError("Prior GDPNow delivery unverified; automatic replay blocked")
    if key is None:
        key = state["observation_key"]+"|"+hashlib.sha256(
            json.dumps({k:v for k,v in state["latest"].items() if k not in ("release",)},sort_keys=True).encode()
        ).hexdigest()[:20]
    rows, links = parse_report(report)
    mode, paths = "image", []
    try:
        if os.getenv("IMAGE_READY") != "yes":
            raise RuntimeError("Image dependency/preflight unavailable")
        snapshot, reaction = load_visual_inputs(state)
        paths, links = render(report,date,snapshot=snapshot,reaction=reaction)
        cap = caption(date,links)
    except Exception as exc:
        # Keep the prior confirmed observation and do not mark a text-only
        # report as success. The ordinary outage path handles this failure.
        raise RuntimeError(f"GDPNow PNG quality/render failed; no send attempted: {type(exc).__name__}") from exc
    token=(os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    target=(os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    expected=(os.getenv("EXPECTED_TELEGRAM_BOT_USERNAME") or "").strip().lstrip("@")
    if not token or not target or not expected:
        raise RuntimeError("Dedicated GDPNow Telegram route missing")
    identity = telegram(token,"getMe",{})
    if str(identity.get("username","")).lower() != expected.lower():
        raise RuntimeError("Wrong GDPNow Telegram bot")
    chat = telegram(token,"getChat",{"chat_id":target})
    canonical = chat.get("id")
    if type(canonical) is not int:
        raise RuntimeError("GDPNow destination unresolved")
    if target.lstrip("-").isdigit():
        if int(target)!=canonical:
            raise RuntimeError("GDPNow chat mismatch")
    elif target.startswith("@"):
        if str(chat.get("username","")).lower()!=target[1:].lower():
            raise RuntimeError("GDPNow destination username mismatch")
    else:
        raise RuntimeError("Unsupported GDPNow destination")
    attempt = {"status":"attempted","observation":state,"attempt_id":uuid.uuid4().hex,
               "run_id":os.getenv("GITHUB_RUN_ID"),"attempted_at_kst":stamp(),
               "mode":mode,"expected_count":len(paths) if mode=="image" else 1,
               "chat_id_verified_before_send":True}
    transition(key,old,attempt)
    try:
        if mode == "image" and len(paths)==1:
            result=telegram(token,"sendPhoto",{"chat_id":target,"caption":cap,"parse_mode":"HTML"},
                            [("photo",paths[0],"image/png")])
        elif mode == "image":
            media=[{"type":"photo","media":f"attach://page{i}"} for i in range(len(paths))]
            media[0].update(caption=cap,parse_mode="HTML")
            result=telegram(token,"sendMediaGroup",{"chat_id":target,"media":json.dumps(media,ensure_ascii=False)},
                            [(f"page{i}",p,"image/png") for i,p in enumerate(paths)])
        elif mode == "text":
            result=telegram(token,"sendMessage",{"chat_id":target,"text":plain,"disable_web_page_preview":"true"})
        else:
            result=telegram(token,"sendDocument",{"chat_id":target,"caption":"GDPNow 이미지 생성 실패 — 전체 원문 보고"},
                            [("document",doc,"text/plain")])
    except Rejected:
        transition(key,attempt,dict(attempt,status="rejected",rejected_at_kst=stamp()))
        raise
    ids=verify_receipts(result,canonical,attempt["expected_count"],mode)
    confirmed=dict(attempt,status="confirmed",message_ids=ids,chat_id_verified=True,confirmed_at_kst=stamp())
    write_marker(confirmed)
    transition(key,attempt,confirmed)
    print(f"GDPNow delivery confirmed: mode={mode}, messages={len(ids)}, destination verified, receipt persisted")
    return 0


def self_test():
    from gdpnow_history_recovery import render_message, ROWS
    from gdpnow_long_rates_reformat import rate_signal
    from PIL import Image
    from unittest.mock import patch
    sample = render_message()
    rows, links = parse_report(sample)
    assert "3.1036%" in "\n".join(x for x,_ in rows) and links
    latest,prior=ROWS[-1],ROWS[-2]
    label,thesis,_=rate_signal(latest,prior)
    fixture="<b>미국 GDPNow 시각화 검증용</b>\n<b>"+label+"</b>\n"+thesis+"\n\n"+sample
    snapshot={"latest":latest.__dict__,"previous":prior.__dict__}
    model=visual_model(fixture,snapshot,{})
    assert model["prior_date"]=="2026-12-01"
    assert abs(model["metrics"][0]["delta"]-(-1.4957))<.00001
    assert abs(model["metrics"][1]["delta"]-(-1.281))<.00001
    assert abs(model["metrics"][2]["delta"]-(-1.4817))<.00001
    assert abs(model["metrics"][5]["delta"]-(-.1764))<.00001
    assert "하락" in model["label"] and model["rate_color"]==DOWN
    assert model["event"] is None and all(v is None for r in model["rates"] for v in r["changes"].values())
    assert all(m["delta"] is None for m in visual_model(fixture,{"latest":latest.__dict__,"previous":{}},{})["metrics"])
    other=dict(prior.__dict__,quarter="2026-Q3")
    assert visual_model(fixture,{"latest":latest.__dict__,"previous":other},{})["prior_date"] is None
    # A dated synthetic market sample is used only in offline tests. It is
    # never sent or persisted as a live observation.
    point=lambda v,t: {"yield_pct":v,"timestamp_kst":t}
    pre=point(5.0,"2026-12-09T01:25:00+09:00")
    at=point(4.98,"2026-12-09T01:26:00+09:00")
    synthetic={"event_date":latest.date,"release_timestamp_kst":"2026-12-09T01:26:00+09:00",
               "ten_year":{"pre":pre,"at_release":at,"change_at_bp":-2,"change_30m_bp":-9}}
    observed_model=visual_model(fixture,snapshot,synthetic)
    assert observed_model["rates"][0]["changes"]["at_release"]==-2
    assert observed_model["rates"][0]["changes"]["plus_30m"] is None
    assert visual_model(fixture,snapshot,dict(synthetic,event_date="2026-12-07"))["event"] is None
    with tempfile.TemporaryDirectory() as tmp:
        ims,_=draw_dashboards(fixture,snapshot,synthetic)
        assert len(ims)==3
    paths, links = render(fixture,"검증용",prefix="gdpnow_report_preview",snapshot=snapshot,reaction={})
    assert len(paths)>=4 and Image.open(paths[0]).size==(1200,1900) and Image.open(paths[1]).size==(1200,1900) and Image.open(paths[2]).size==(1200,1980)
    # Real historical production observation from Actions #515, not a test send.
    actual={"date":"2026-12-09","quarter":"2026-Q4","gdp":1.508,"cipi":.4498,"pce":1.6735,
            "equipment":1.1886,"ipp":.4649,"nonres":.1796,"residential":-.3691,
            "govt":.2481,"net_exports":-2.3273,"release":"FRED/Atlanta Fed"}
    from gdpnow_long_rates_watch import parse_commentary_history
    comment="December 9, 2026 The GDPNow model estimate for real GDP growth (seasonally adjusted annual rate) in the fourth quarter of 2026 is 1.5 percent on December 9, down from 1.6 percent on December 8. The nowcast of fourth-quarter real residential investment growth decreased from -7.4 percent to -10.0 percent. The next GDPNow update is Wednesday, December 16."
    history=parse_commentary_history(comment)
    assert len(history)==1 and history[0]["growth_changes"][0]["latest"]==-10
    history.extend({"date":row.date,"quarter":row.quarter,"gdp":row.gdp,"precision":4} for row in ROWS)
    snap={"latest":actual,"previous":latest.__dict__,"commentary_history":history,
          "treasury_daily":{"ust10_previous":["2026-12-08",5.01],"ust30_previous":["2026-12-08",5.38],
                            "ust10":["2026-12-09",4.92],"ust30":["2026-12-09",5.31]}}
    old_label,old_thesis,_=rate_signal(GdpRow(**actual),latest)
    preview="<b>GDPNow 실제 과거 자료 검증용 (발송 금지)</b>\n<b>"+old_label+"</b>\n"+old_thesis+"\n\n• 공식 다음 Atlanta Fed 업데이트: Wednesday, December 16\n• <a href='https://www.atlantafed.org/research-and-data/data/gdpnow/current-and-past-gdpnow-commentaries'>애틀랜타 연준 공식 해설</a>"
    vm=visual_model(preview,snap,{})
    assert len(vm["trend"])==4 and vm["trend"][-1]==("2026-12-09",1.508)
    assert vm["driver"]["name"]=="주택투자" and abs(vm["driver"]["delta"]+.098)<.00001
    assert vm["official_growth"][0]["latest"]==-10 and abs(vm["daily_pairs"][0]["delta_bp"]+9)<.00001
    assert visual_model(preview,dict(snap,commentary_history=[]),{})["trend"]==[("2026-12-08",1.6079),("2026-12-09",1.508)]
    render(preview,"검증용",prefix="gdpnow_report_verified_preview",snapshot=snap,reaction={})
    print("GDPNow actual historical replay PNG verified offline (Actions #515 data; no sends)")
    print("GDPNow dashboard regression passed: accurate previous/current/delta, same-quarter guard, no fabricated market data, independent market timestamps, three visual overview pages")
    assert paths and len(paths)<=10 and all(Image.open(p).width==1200 for p in paths)
    assert "https://" in caption("검증용",links)
    with tempfile.TemporaryDirectory() as tmp:
        pages,_=render("<b>긴 보고서 검증</b>\n"+("• 한글 숫자 1.6079% "+("누락 없이 " * 15)+"\n")*30,"검증용",directory=pathlib.Path(tmp))
        assert 2<=len(pages)<=10
    assert verify_receipts({"chat":{"id":-1},"message_id":42,"photo":[{}]},-1,1,"image")==[42]
    for bad in ({"chat":{"id":-2},"message_id":42,"photo":[{}]},
                {"chat":{"id":-1},"message_id":42},
                {"chat":{"id":-1},"message_id":0,"photo":[{}]}):
        try:
            verify_receipts(bad,-1,1,"image")
        except RuntimeError:
            pass
        else:
            raise AssertionError("Invalid receipt accepted")
    state={"observation_key":"2026-12-08|1.6079|0.4414","latest":{
        "date":"2026-12-08","release":"fixture","gdp":1.6079,"cipi":.4414,
        "pce":1.6824,"equipment":1.1915,"ipp":.4651,"nonres":.1805,
        "residential":-.2711,"govt":.2484,"net_exports":-2.3302,"quarter":"2026-Q4"}}
    entry={"status":"attempted","observation":state}
    assert lookup({"k":entry},state)==("k",entry)
    altered=json.loads(json.dumps(state))
    altered["latest"]["pce"]+=.2
    assert lookup({"k":entry},altered)==(None,None)
    # Simulate ambiguous and confirmed ledger paths; no network send permitted.
    with tempfile.TemporaryDirectory() as tmp:
        p=pathlib.Path(tmp)
        (p/"a").write_text(sample,encoding="utf-8")
        (p/"s").write_text(json.dumps(state),encoding="utf-8")
        with patch(__name__+".ALERT",p/"a"),patch(__name__+".PENDING",p/"s"),patch(__name__+".MARKER",p/"m"),patch.dict(os.environ,{"GITHUB_REF":"refs/heads/main"}),patch(__name__+".remote_head",return_value="fixture"),patch(__name__+".read_json_at",return_value={"k":entry}),patch(__name__+".telegram",side_effect=AssertionError("Network forbidden")):
            try:
                main()
            except RuntimeError as exc:
                assert "unverified" in str(exc)
            else:
                raise AssertionError("Ambiguous attempt was not blocked")
        done=dict(entry,status="confirmed",mode="image",message_ids=[42],confirmed_at_kst=stamp())
        with patch(__name__+".ALERT",p/"a"),patch(__name__+".PENDING",p/"s"),patch(__name__+".MARKER",p/"m"),patch.dict(os.environ,{"GITHUB_REF":"refs/heads/main"}),patch(__name__+".remote_head",return_value="fixture"),patch(__name__+".read_json_at",return_value={"k":done}),patch(__name__+".telegram",side_effect=AssertionError("Network forbidden")):
            assert main()==0 and json.loads((p/"m").read_text())["message_ids"]==[42]
    print("GDPNow image regression passed: Korean rendering, pagination, source links, receipt validation, economic identity, ambiguous replay block, confirmed receipt restore (no sends)")


if __name__=="__main__":
    if sys.argv[1:]==["--self-test"]:
        self_test()
    elif len(sys.argv)==1:
        raise SystemExit(main())
    else:
        raise SystemExit("Unsupported GDPNow image command")
