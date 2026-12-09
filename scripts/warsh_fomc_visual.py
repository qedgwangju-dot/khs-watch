"""Image presentation for SEP and FOMC statement only, no shared code edits."""
import html
import io
import json
import math
import os
import re
from decimal import Decimal
from datetime import datetime, timezone
import warsh_visual_reports as visual

LABELS={"funds":"정책금리 중앙값","gdp":"실질 GDP 성장률","unemp":"실업률","pce":"종합 PCE 물가","core":"근원 PCE 물가"}
def scope(kind,key,text,token,chat,bot,charts=(),note=None,renderer=None):
    # Local adapter: do not modify the helper or other callers.
    if kind not in ("sep_path","fomc_statement"):
        raise ValueError("invalid FOMC image scope")
    old_topics=visual.TOPICS
    old_render=visual.render
    try:
        visual.TOPICS=old_topics|{kind}
        if renderer is not None:
            visual.render=renderer
        return visual.deliver(kind,key,text,token,chat,bot,charts,note)
    finally:
        visual.TOPICS=old_topics
        visual.render=old_render

def delta(a,b,rate=False):
    if a is None or b is None:return None
    d=Decimal(str(a))-Decimal(str(b))
    return int(d*100) if rate else float(d)
def change(a,b,rate=False):
    if a is None:return "미제시"
    if b is None:return f"{a:.1f}% (신규 전망)"
    d=delta(a,b,rate)
    return f"{b:.1f} → {a:.1f}% ({d:+d}bp)" if rate else f"{b:.1f} → {a:.1f}% ({d:+.1f}%p)"

def sep_direction(cur):
    # Compare all overlapping forecast horizons, not just the current year.
    f=cur["funds"];p=cur["funds_prev"];years=cur["years"]
    changes=[delta(a,b,True) for a,b in zip(f,p)]
    future=[(yr,x) for yr,x in zip(years,changes) if yr!="장기" and x is not None]
    signs={1 if x>0 else -1 for _,x in future if x}
    if signs=={1}: verdict="정책금리 전망 상향 · 긴축 경로 강화"
    elif signs=={-1}:verdict="정책금리 전망 하향 · 완화 경로 확대"
    elif len(signs)>1:verdict="연도별 정책금리 전망 혼재"
    elif future:verdict="연도별 정책금리 전망 유지"
    else:verdict="직전 전망 비교 확인 불가"
    largest=max(future,key=lambda x:abs(x[1]),default=None)
    if largest and largest[1]:verdict+=f" | {largest[0]}년 {largest[1]:+d}bp"
    return verdict,changes

def sep_text(cur,market,correction=False):
    verdict,changes=sep_direction(cur)
    years=cur["years"]; labels=[str(y)+"년 말" if y!="장기" else y for y in years]
    lines=["[Warsh FOMC 점도표·경제전망·시장 경로]","기준: "+cur["date"],
           "판정: "+verdict,"<b>한눈에 보기</b>",
           "• 정책금리: "+" · ".join(f"{y} {change(a,b,True)}" for y,a,b in zip(labels,cur["funds"],cur["funds_prev"])),
           "<b>경제·고용·물가 전망</b>"]
    for k in ("gdp","unemp","pce","core"):
        lines.append("• "+LABELS[k]+": "+" · ".join(f"{y} {change(a,b)}" for y,a,b in zip(years,cur[k],cur[k+"_prev"]) if a is not None))
    if market is not None:
        lines.append(f"• {years[0]}년 말 시장 선물경로 {market:.3f}% · 연준 중앙값 대비 {(market-cur['funds'][0])*100:+.0f}bp")
    else:lines.append("• 시장 선물경로: 최신성 확인 불가 — 비교 보류")
    lines+=["<b>쉽게 보면</b>","• 점도표는 참가자들의 조건부 전망이며 확정 금리 일정이 아닙니다.",
            "• 성장률·물가는 4분기 전년 대비, 실업률은 4분기 평균, 정책금리는 연말 중앙값.",
            "• 장기값은 특정 연도의 전망이 아닙니다.",
            "<b>다음 확인</b>","• 근원 PCE 3·6개월 연율, 고용·실업률, 2년물·금리선물 경로.",
            f'<a href="{html.escape(cur["url"],quote=True)}">연준 공식 경제전망표</a>']
    if correction:lines.insert(2,"기존 표기 정정 · 장기와 연말 전망 분리")
    return "\n".join(lines)

def render_sep(cur,market):
    Image,ImageDraw,ImageFont,(normal,bold)=visual.dependencies()
    W,H=1200,1600
    im=Image.new("RGB",(W,H),"#edf3f8");d=ImageDraw.Draw(im)
    navy="#132e4a";muted="#53687d";blue="#176fa2";red="#b42c39";teal="#18786d";gray="#8796a6"
    def t(x,y,s,n=29,c=navy,b=False,a=None):
        d.text((x,y),str(s),font=ImageFont.truetype(bold if b else normal,n),fill=c,anchor=a)
    def panel(y,h):
        d.rounded_rectangle((32,y,1168,y+h),radius=20,fill="white",outline="#dbe4ed",width=2)
    def wrap(s,x,y,w,n=26,c=navy,b=False):
        f=ImageFont.truetype(bold if b else normal,n);line=""
        for ch in s:
            if line and d.textlength(line+ch,font=f)>w:
                t(x,y,line,n,c,b);y+=n+11;line=""
            line+=ch
        if line:t(x,y,line,n,c,b);y+=n+11
        return y
    ys=cur["years"]; f=cur["funds"];p=cur["funds_prev"];verdict,changes=sep_direction(cur)
    d.rectangle((0,0,W,150),fill=navy)
    t(40,18,"Warsh 반응함수 · 연방공개시장위원회",25,"#a9cce6",True)
    t(40,55,"점도표와 경제전망",49,"white",True)
    t(40,116,f"발표 {cur['date']} · 직전 {cur['prior_label']} 전망 대비",25,"white")
    panel(166,117)
    wrap(verdict,58,185,1090,33,navy,True)
    t(58,245,"현재 연도와 미래 연도 변화폭을 각각 비교",24,muted)
    panel(297,404)
    t(58,310,"정책금리 중앙값 경로 (%)",32,navy,True)
    t(60,355,"● 직전 전망",24,gray,True);t(280,355,"● 이번 전망",24,blue,True)
    vals=[x for x in f+p if x is not None]
    lo=math.floor((min(vals)-.25)*2)/2;hi=math.ceil((max(vals)+.25)*2)/2
    if hi<=lo:hi=lo+1
    x0,x1,yt,yb=120,1100,407,610
    def py(v):return yb-(v-lo)/(hi-lo)*(yb-yt)
    xs=[x0+(x1-x0)*i/(len(ys)-1) for i in range(len(ys))]
    for i in range(5):
        v=lo+(hi-lo)*i/4;y=py(v)
        d.line((x0,y,x1,y),fill="#e1e8ef",width=2);t(105,y,f"{v:.1f}",20,muted,a="rm")
    # Keep long-run forecasts visually separate from dated points.
    if ys[-1]=="장기":
        x=(xs[-1]+xs[-2])/2
        d.line((x,yt-6,x,yb+15),fill="#cbd5e1",width=2)
    for arr,color,offset in ((p,gray,22),(f,blue,-28)):
        last=None
        for i,v in enumerate(arr):
            if v is None:last=None;continue
            x=xs[i];y=py(v)
            if last is not None and ys[i]!="장기":d.line((*last,x,y),fill=color,width=5)
            d.ellipse((x-6,y-6,x+6,y+6),fill=color)
            t(x,y+offset,f"{v:.1f}",22,color,True,"mm")
            last=(x,y)
    for x,y,c in zip(xs,ys,changes):
        t(x,627,y,23,navy,True,"ma")
        t(x,658,"미제시" if c is None else f"{c:+d}bp",22,gray if c is None or c==0 else red if c>0 else teal,True,"ma")
    panel(718,537)
    t(58,733,"경제·고용·물가 전망 | 직전 → 이번",31,navy,True)
    t(60,779,"단위: %, 변화폭 %p",22,muted)
    xstart=300;step=830/len(ys)
    for i,y in enumerate(ys):t(xstart+step*(i+.5),814,y,25,navy,True,"ma")
    for j,k in enumerate(("gdp","unemp","pce","core")):
        y=858+j*92
        if j%2==0:d.rectangle((46,y-6,1154,y+75),fill="#f3f7fa")
        t(58,y+10,LABELS[k],25,navy,True)
        for i,(a,b) in enumerate(zip(cur[k],cur[k+"_prev"])):
            x=xstart+step*(i+.5)
            if a is None:t(x,y+18,"미제시",22,gray,a="ma");continue
            t(x,y+1,f"{b:.1f} → {a:.1f}" if b is not None else f"신규 {a:.1f}",24,navy,True,"ma")
            v=delta(a,b)
            if v is not None:t(x,y+36,f"{v:+.1f}%p",22,gray if v==0 else red if v>0 else teal,False,"ma")
    panel(1270,270)
    y=1285;t(58,y,"해석과 다음 확인",31,navy,True);y+=43
    y=wrap("시장 선물경로: "+("최신성 미확인 — 비교 보류" if market is None else f"{ys[0]}년 말 {market:.3f}% (연준 대비 {(market-f[0])*100:+.0f}bp)"),58,y,1080,25,muted)
    y=wrap("점도표는 확정 정책 일정이 아닌 참가자의 조건부 전망. 근원 PCE·고용·2년물과 금리선물로 지속성을 확인합니다.",58,y+8,1080,26)
    wrap("GDP·물가: 4분기 전년 대비 / 실업률: 4분기 평균 / 금리: 연말 중앙값",58,y+8,1080,22,muted)
    t(38,1562,"출처: 연준 공식 경제전망표 · 장기값은 연도별 전망과 별개",21,muted)
    out=io.BytesIO();im.save(out,"PNG",optimize=True);data=out.getvalue()
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data)>9_500_000:raise ValueError("SEP PNG invalid")
    return data

def rate_info(rows):
    text=" ".join(str(x) for x in rows)
    def n(s):
        s=s.strip()
        if "-" in s:
            a,b=s.split("-",1);q,r=b.split("/");return float(a)+float(q)/float(r)
        if "/" in s:
            a,b=s.split("/");return float(a)/float(b)
        return float(s)
    number=r"(\d+(?:\.\d+)?(?:-\d+/\d+)?|\d+/\d+)"
    # Fraction alternative comes first for the increment.
    inc=r"(\d+-\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)"
    m=re.search(r"decided to (raise|lower|maintain) the target range for the federal funds rate (?:by\s+"+inc+r"\s+percentage points?\s+to|at|to)\s+"+number+r"\s+to\s+"+number+r"\s+percent",text,re.I)
    if not m:raise ValueError("FOMC target range unverified")
    verb=m[1].lower();lo,hi=n(m[3]),n(m[4]);move=0 if verb=="maintain" else n(m[2])*(1 if verb=="raise" else -1)
    if hi<lo or not (0<=lo<=hi<=30):raise ValueError("FOMC invalid rate")
    vote=re.search(r"(\d+)\s*[–—-]\s*(\d+)\s+vote",text,re.I)
    return {"lo":lo,"hi":hi,"move":move,"vote":(int(vote[1]),int(vote[2])) if vote else None}

def statement_text(snap,translated,prior=None,prior_label=None):
    cur=rate_info(snap["summary"]);a,b=cur["lo"],cur["hi"];move=cur["move"]
    # If prior official statement cannot be obtained, label the exact inverse of
    # the announced change rather than representing it as a separate observation.
    if prior is not None:
        old=rate_info(prior["summary"])
        if abs(a-old["lo"]-move)>1e-7 or abs(b-old["hi"]-move)>1e-7:
            raise ValueError("announced rate change differs from preceding statement")
        old_label="직전 공식 결정"
    else:
        old={"lo":a-move,"hi":b-move,"vote":None};old_label="발표된 변화폭으로 역산"
    vote=cur["vote"];ov=old.get("vote")
    vote_text="찬성·반대 수 확인 불가" if vote is None else f"찬성 {vote[0]}명 · 반대 {vote[1]}명"
    if ov:vote_text=f"직전 {ov[0]}대 {ov[1]} → 이번 "+vote_text
    direction="금리 인상 · 긴축" if move>0 else "금리 인하 · 완화" if move<0 else "금리 동결"
    ds=snap["url"].split("monetary")[-1][:8]
    lines=["[Warsh 반응함수 변화 감지] FOMC 금리 결정",f"기준: {ds[:4]}-{ds[4:6]}-{ds[6:]} (미국 현지일)",f"판정: {direction}",
           "<b>핵심 판정</b>",f"• 정책금리 {old['lo']:.2f}~{old['hi']:.2f}% → {a:.2f}~{b:.2f}% ({move*100:+.0f}bp)",
           "• 비교 기준: "+old_label,"• 표결: "+vote_text]
    if prior is not None:
        prevset={" ".join(x.split()) for x in prior["summary"]}
        added=[x for x in snap["summary"] if " ".join(x.split()) not in prevset]
        currentset={" ".join(x.split()) for x in snap["summary"]}
        removed=[x for x in prior["summary"] if " ".join(x.split()) not in currentset]
        lines+=["<b>성명 변화</b>",f"• 직전 결정({prior_label}) 대비 변경·신규 문장 {len(added)}개, 삭제·대체 문장 {len(removed)}개."]
        for item in removed:
            if any(word in item.lower() for word in ("inflation","more information","policy stance","return")) and "decided to" not in item.lower():
                lines.append("• 직전 문구: "+translated(item))
        for item in added:
            lines.append("• 이번 문구: "+translated(item))
    else:lines+=["<b>성명 변화</b>","• 직전 원문 조회 미확인 — 비교 판정 보류."]
    lines+=["<b>이번 성명 전체 요지</b>"]+["• "+translated(x) for x in snap["summary"]]
    lines+=["<b>쉽게 보면</b>",
            ("• 금리 인상은 차입비용과 증시 할인율 부담을 높이는 방향입니다. 실제 시장 반응은 선반영·향후 경로에 따라 다릅니다." if move>0 else "• 금리 인하는 차입비용과 할인율 부담을 낮추는 방향입니다. 경기 둔화가 원인인지도 확인합니다." if move<0 else "• 이번 목표범위는 유지입니다. 성명과 경제전망 변화로 다음 경로를 확인합니다."),
            "• 실제 금리 결정은 확정입니다. 점도표의 미래 금리 전망은 조건부이며 확정 계획이 아닙니다.",
            "• 고용과 물가, 국채금리 및 선물 경로를 함께 보아 다음 방향을 판단합니다.",
            "<b>원천</b>",f'<a href="{html.escape(snap["url"],quote=True)}">연준 이번 공식 성명</a>']
    if prior:lines.append(f'<a href="{html.escape(prior["url"],quote=True)}">연준 직전 공식 성명</a>')
    points=[("직전",round((old["lo"]+old["hi"])/2,3)),("이번",round((a+b)/2,3))]
    return "\n".join(lines),[visual.chart("정책금리 목표범위 중간값 (%) | "+old_label,points,"%")]

def self_test():
    cur={"years":["2026","2027","2028","2029","장기"],"funds":[4.1,4.6,4.1,3.6,3.4],"funds_prev":[4.1,4.1,3.9,3.6,3.2]}
    assert sep_direction(cur)[1]==[0,50,20,0,20]
    assert "2027년 +50bp" in sep_direction(cur)[0]
    assert delta(2.7,2.5)==.2
    r=rate_info(["The Federal Open Market Committee approved the following statement for release by a 12-0 vote:","The Committee decided to raise the target range for the federal funds rate by 1/4 percentage point to 4 to 4-1/4 percent."])
    assert r=={"lo":4.0,"hi":4.25,"move":.25,"vote":(12,0)}
    assert rate_info(["The Committee decided to maintain the target range for the federal funds rate at 3-3/4 to 4 percent."])["move"]==0
    assert rate_info(["The Committee decided to lower the target range for the federal funds rate by 1/2 percentage point to 3-1/2 to 3-3/4 percent."])["move"]==-.5
    print('{"fomc_visual_regression":"passed","checks":"all-year revisions,decimal bp,raise,hold,cut"}',flush=True)
