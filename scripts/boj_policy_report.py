"""BOJ-only data chart renderer; no shared reporter or sender changes."""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import math
import pathlib
import re
import urllib.parse
from PIL import Image, ImageDraw, ImageFont
from zoneinfo import ZoneInfo

OUT=pathlib.Path("out")
PNG=OUT/"boj_policy_report.png"
MODEL=OUT/"boj_policy_report_chart.json"
KST=ZoneInfo("Asia/Seoul")
W=1080
M=48
BG="#F2F5F8"; INK="#14283B"; MUTED="#405665"; BLUE="#20639C"
ORANGE="#B95624"; GREEN="#16745B"; PANEL="#FFFFFF"; LIGHT="#DFE7EE"

def num(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)

def when(v):
    try:
        t=v if isinstance(v,dt.datetime) else dt.datetime.fromisoformat(str(v).replace("Z","+00:00"))
        return t.astimezone(KST) if t.tzinfo else None
    except (TypeError,ValueError): return None

def stamp(v):
    t=when(v)
    return t.strftime("%m-%d %H:%M KST") if t else "시각 미확인"

def font(size,bold=False):
    name="Bold" if bold else "Regular"
    for path in (f"/usr/share/fonts/opentype/noto/NotoSansCJK-{name}.ttc",
                 f"/usr/share/fonts/truetype/nanum/NanumGothic{'Bold' if bold else ''}.ttf"):
        if pathlib.Path(path).is_file():
            return ImageFont.truetype(path,size,index=1 if path.endswith(".ttc") else 0)
    raise RuntimeError("BOJ chart Korean font unavailable")

def chart_model(payload):
    s=payload["signal"]; details=s.get("decision_details") or {}
    market=payload.get("market") or {}
    kind=s.get("event_type")
    rate=s.get("policy_rate"); bp=s.get("hike_bp")
    charts=[]; headline="정책경로 발언 · 새 금리 결정 아님"
    stage="기존 판정 유지 · 확인된 자료만 사용"
    if kind=="decision" and num(rate):
        prior=details.get("old_rate")
        if not num(prior) and num(bp): prior=round(rate-bp/100,6)
        if s.get("rate_unchanged"): prior=rate
        rows=[["직전",prior]] if num(prior) and prior>=0 else []
        rows.append(["이번 결정",rate])
        headline=(f"{prior:.2f}% → {rate:.2f}% ({(rate-prior)*100:+.0f}bp)" if len(rows)>1 else f"정책금리 {rate:.2f}%")
        stage="공식 결정문 확인" if details.get("verification")=="official" or s.get("official_statement_detail_verified") else "결정 보도 확인 · 공식 상세 원문 별도 검증"
        charts.append({"title":"정책금리 비교","unit":"% · 확정 결정값","rows":rows,"note":"직전값은 확인된 비교 기준 또는 명시된 조정폭으로 계산."})
    elif kind=="government_notice" and num(s.get("notice_current")) and num(s.get("notice_target")):
        a,b=s["notice_current"],s["notice_target"]
        headline=f"{a:.2f}% → {b:.2f}% ({(b-a)*100:+.0f}bp)"
        stage="정부 통보 취재 보도 · 실제 정책 결정 아님"
        charts.append({"title":"보도상 인상 방침","unit":"% · 미확정 전망","rows":[["현행",a],["보도상 목표",b]],"note":"예상 금리를 실제 인상으로 표시하지 않음."})
    if kind=="decision":
        y,n=s.get("vote_for"),s.get("vote_against")
        if num(y) and num(n) and y>=0 and n>=0 and y+n==9:
            charts.append({"title":"정책금리 표결","unit":"명 · 정책 표결만","rows":[["찬성",y],["반대",n]],"axis_max":9,"note":f"{y+n:g}명 중 찬성 {y/(y+n)*100:.1f}% · 경제·물가 진단 표결과 별개."})
        for key,label in (("deposit","보완예금금리"),("loan","기준대출금리")):
            # Only put an actual old/new pair in the verified graph if it was
            # independently extracted. Supplied screenshot values are separate.
            v=details.get(key); old=details.get("old_"+key)
            if num(v):
                rows=[["직전",old]] if num(old) and old>=0 else []
                rows.append(["이번",v])
                charts.append({"title":label,"unit":"% · 공식 결정문","rows":rows,"note":"직전 수치 미확인 시 신규 수치만 표시."})
            elif details.get("attachment_numbers"):
                att=details["attachment_numbers"]; v=att.get(key); old=att.get("old_"+key)
                if num(v) and num(old):
                    charts.append({"title":label+" (제공 이미지)","unit":"% · 독립 원문 확인 전","rows":[["직전",old],["신규",v]],"note":"제공 결정문 이미지와 직전 기준을 이용한 보완; 라이브 PDF 검증 아님."})
    conference=s.get("conference_details") or {}
    if kind=="press_conference" and conference:
        current=conference.get("current_rate")
        bounds=conference.get("neutral_range")
        stage="총재 회견 보도 · 새 정책금리 결정 아님"
        if num(current):
            headline=f"정책금리 {current:.2f}% · 추가 인상 시점 미정"
        if (num(current) and isinstance(bounds,list) and len(bounds)==2
                and all(num(x) for x in bounds) and 0<=bounds[0]<bounds[1]<=10):
            charts.append({"title":"기존 중립금리 추정 범위와 현재 금리","unit":"% · 기존 추정 및 오전 확정 결정",
                           "rows":[["추정 하단",bounds[0]],["현재 정책금리",current],["추정 상단",bounds[1]]],
                           "note":"기존 1.1~2.5% 추정 범위; 12월 17일 자료. 오후 회견에서 수정 범위나 최종 금리를 발표한 것은 아님."})
    context=details.get("policy_context") or {}
    poll=context.get("poll") or {}
    history=context.get("history") or {}
    if kind=="decision" and history.get("rows"):
        # Observed meeting values only, not interpolated daily data.
        charts.append({"title":"2026년 실제 정책금리 경로","unit":"% · 확인된 회의별 금리",
                       "rows":history["rows"],"note":"1월·6월·9월·12월 실제 결정. 미래 금리 예측 아님."})
    if kind=="decision" and num(rate) and num(poll.get("expected")):
        charts.append({"title":"시장 조사 예상 대비 실제","unit":"% · Reuters 12월 1~9일 조사",
                       "rows":[["예상",poll["expected"]],["실제",rate]],
                       "note":f"70명 중 70명 인상 예상. 실제-예상 {(rate-poll['expected'])*100:+.0f}bp; 시장 내재확률 아님."})
        charts.append({"title":"2027년 말 금리 전망 수정","unit":"% · Reuters 조사 중앙값(전망)",
                       "rows":[["11월 조사",poll["yearend_old"]],["12월 조사",poll["yearend_new"]]],
                       "note":"민간 전망이며 BOJ 확정 금리경로가 아님."})
        rows=[
            [f"두 후임 비둘기파 예상 ({poll['both_dovish']}/{poll['successor_total']}명)",round(100*poll["both_dovish"]/poll["successor_total"],2)],
            [f"인상 제약 예상 ({poll['hikes_impeded']}/{poll['impeded_total']}명)",round(100*poll["hikes_impeded"]/poll["impeded_total"],2)],
        ]
        charts.append({"title":"위원 인선 관련 전문가 조사","unit":"% · 응답자 비율, 12월 조사",
                       "rows":rows,"axis_max":100,"note":"실제 위원 임명이나 미래 표결 확률이 아님."})
    reaction=context.get("reaction_report") or {}
    if reaction:
        charts.append({"title":"Reuters 보도상 엔화 강세폭","unit":"% · 보도 관측값",
                       "rows":[["장초",reaction["yen_early_strength_pct"]],["11:59",reaction["yen_strength_pct"]]],
                       "note":"12월 18일 11:59 USD/JPY 161.40. 당일 강세폭이며 발표 직전→직후 수익률 아님."})
    pricing=market.get("government_notice_pricing") or {}
    p=pricing.get("probability")
    if num(p) and 0<=p<=100 and pricing.get("observed"):
        charts.append({"title":"시장 내재 인상 기대","unit":"% · 시장금리 기반 추정","axis_max":100,"rows":[["인상",p]],"note":str(pricing.get("source",""))+" · "+str(pricing["observed"])})
    event=when(market.get("event_time"))
    moves=[]
    for key,label in (("usd_jpy_event","달러/엔"),("nikkei_event","닛케이225"),("nasdaq_future_event","나스닥100 선물")):
        q=market.get(key) or {}; observed=when(q.get("latest_time"))
        a,b,c=q.get("reference_price"),q.get("latest_price"),q.get("change_pct")
        ref,last=q.get("reference_epoch"),q.get("latest_epoch")
        if event and observed and observed>event and num(a) and num(b) and a>0 and b>0 and num(c) and num(ref) and num(last) and last>ref:
            # Reject mismatched percentages rather than chart an inconsistent row.
            if abs((b/a-1)*100-c)<=0.035:
                moves.append([f"{label} ({stamp(observed)[:11]})",c])
    if moves:
        charts.append({"title":"자료 공개 이후 시장 반응","unit":"% · 관측 가능한 자산만","signed":True,"rows":moves,"note":"달러/엔 상승은 엔화 약세. 관측 시각 차이 및 동시 뉴스 영향 존재."})
    else:
        q=market.get("usd_jpy") or {}; observed=when(q.get("time"))
        rows=[[f"{n}분",q["m"+str(n)]] for n in (15,30,60) if num(q.get("m"+str(n)))]
        if observed and len(rows)>=2:
            charts.append({"title":"마지막 달러/엔 단기 변동","unit":"% · 마지막 시세 기준, 발표 영향 아님","signed":True,"rows":rows,
                           "note":stamp(observed)+(" · 보도 전" if event and observed<=event else "")+" · 실시간 반응으로 해석하지 않음."})
    flow=[]
    if not charts:
        flow=["확인: "+str(s.get("source","원천 미확인"))+" / "+str(payload.get("level_label","정책경로 확인")),
              "판정: "+str(s.get("note","명시적인 새 금리 결정 없음")),
              "다음: "+str(payload.get("next_official_check","공식 일정 재확인"))]
    return {"headline":headline,"stage":stage,"charts":charts,"flow":flow}

def render(path,title,body,payload):
    model=chart_model(payload)
    im=Image.new("RGB",(W,14000),BG); draw=ImageDraw.Draw(im); y=42
    def wrap(txt,f,width):
        rows=[]
        for para in re.sub(r"[\U0001F300-\U0001FAFF\uFE0F]", "", str(txt)).splitlines() or [""]:
            line=""
            for ch in para:
                if line and draw.textlength(line+ch,font=f)>width:
                    rows.append(line.rstrip()); line=ch.lstrip()
                else: line+=ch
            rows.append(line.rstrip())
        return rows
    def text(txt,size=31,bold=False,color=INK,x=M,width=None,space=11):
        nonlocal y
        f=font(size,bold); width=W-M-x if width is None else width
        for line in wrap(txt,f,width):
            bbox=draw.textbbox((x,y),line,font=f,anchor="lt")
            if bbox[2]>x+width+2 or bbox[3]>=im.height-40:
                raise RuntimeError("BOJ PNG text overflow")
            draw.text((x,y),line,font=f,fill=color,anchor="lt")
            y+=max(size+space,bbox[3]-y+space)
    def chart(c):
        nonlocal y
        rows=c["rows"]; values=[r[1] for r in rows]
        if not rows or not all(num(v) for v in values): raise RuntimeError("Invalid chart observations")
        signed=bool(c.get("signed")); limit=c.get("axis_max",max(abs(v) for v in values))
        if not num(limit) or limit<max(abs(v) for v in values): raise RuntimeError("Invalid chart domain")
        # An all-zero observed series has a zero line rather than invented bars.
        limit=limit or 1
        if not signed and min(values)<0: raise RuntimeError("Negative unsigned chart")
        text(c["title"],34,True,BLUE); text(c["unit"],25,color=MUTED)
        x=M+14; width=W-2*M-28
        for i,(label,value) in enumerate(rows):
            val=f"{value:+.4f}".rstrip("0").rstrip(".") if signed else f"{value:g}"
            text(f"{label}   {val}"+("%" if "%" in c["unit"] else "명" if "명" in c["unit"] else ""),29,True,x=x)
            draw.rounded_rectangle((x,y,x+width,y+30),radius=8,fill=LIGHT)
            if signed:
                zero=x+width//2
                draw.line((zero,y-3,zero,y+33),fill=MUTED,width=3)
                end=zero+round(value/limit*(width//2))
                if end!=zero: draw.rectangle((min(zero,end),y,max(zero,end),y+30),fill=ORANGE if value<0 else GREEN)
            else:
                end=x+round(width*value/limit)
                if end>x: draw.rounded_rectangle((x,y,end,y+30),radius=min(8,(end-x)//2),fill=(BLUE,ORANGE,GREEN)[i%3])
            y+=44
        text(c["note"],24,color=MUTED,space=8); y+=20
    text("BOJ  |  일본은행 정책경로",28,True,BLUE); y+=7
    # Remove the emoji (not a Korean font glyph) without changing title meaning.
    text(title.replace("🏦","").strip(),43,True); text(model["stage"],26,color=MUTED)
    y+=18; top=y
    h=30+len(wrap(model["headline"],font(48,True),W-2*M-38))*65
    draw.rounded_rectangle((M,top,W-M,top+h),radius=18,fill="#DCEAF7")
    y+=15; text(model["headline"],48,True,BLUE,x=M+19,width=W-2*M-38)
    y=max(y+15,top+h)+28
    for c in model["charts"]: chart(c)
    if not model["charts"]:
        text("정책 판단 흐름",33,True,BLUE)
        for i,node in enumerate(model["flow"]):
            text(node,29,True,x=M+13)
            if i<len(model["flow"])-1: text("↓",30,True,BLUE,x=M+25)
        y+=15
    # Keep all original facts, uncertainty labels and links. Long source URLs
    # are wrapped, not silently dropped; clickable original also in caption.
    for line in body.splitlines():
        line=line.strip()
        if not line: y+=12; continue
        if line.startswith("【"):
            draw.line((M,y,W-M,y),fill="#CFDCE6",width=2);y+=18
            text(line,33,True,BLUE)
        else:
            text(line,27 if line.startswith(("원문:","보도 중계 링크:","공개 ","조회 ","※")) else 30,
                 color=MUTED if line.startswith(("원문:","보도 중계 링크:","※")) else INK)
    y+=35
    if not 400<=y<=13950: raise RuntimeError("BOJ PNG dimensions invalid")
    path=pathlib.Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    im.crop((0,0,W,y)).save(path,"PNG",optimize=True)
    with Image.open(path) as check:
        if check.format!="PNG" or check.size!=(W,y):raise RuntimeError("BOJ PNG readback failed")
        check.verify()
    model.update({"width":W,"height":y,"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                  "chart_count":len(model["charts"]),"signal_key":payload["signal"]["key"],
                  "body_sha256":hashlib.sha256(body.encode()).hexdigest()})
    return model

def prepare():
    from boj_policy_pages import render_single
    data=json.loads((OUT/"boj_policy_lead_alert.json").read_text(encoding="utf-8"))
    body=(OUT/"boj_policy_lead_alert.md").read_text(encoding="utf-8").strip()
    title=(OUT/"boj_policy_lead_alert_title.txt").read_text(encoding="utf-8").strip()
    model=render_single(OUT,title,body,data,chart_model(data),font)
    MODEL.write_text(json.dumps(model,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("BOJ_PNG_QUALITY",json.dumps({k:model[k] for k in ("width","height","chart_count","page_count","sha256")}))
    return model

def verified_png():
    from boj_policy_pages import verified_pages
    model=json.loads(MODEL.read_text(encoding="utf-8"))
    data=json.loads((OUT/"boj_policy_lead_alert.json").read_text(encoding="utf-8"))
    body=(OUT/"boj_policy_lead_alert.md").read_text(encoding="utf-8").strip()
    return verified_pages(OUT,model,body,data,chart_model(data))

def make_caption(title,body,data,sheet=None):
    model=chart_model(data)
    caption=f"<b>{html.escape(title)}</b>\n{html.escape(model['headline'])}\n{html.escape(model['stage'])}"
    if sheet and sheet.get("layout_version")==3:
        # The diagram uses numbered source names instead of long URL strings.
        # Every numbered reference remains clickable in this same message.
        links=[]
        for i,url in enumerate(sheet["source_links"],1):
            loc=urllib.parse.urlparse(url)
            host=(loc.hostname or "원문").removeprefix("www.")
            label=f"[{i}] {'원문/중계' if 'news.google.com' in host else host}"
            links.append('<a href="'+html.escape(url,quote=True)+'">'+html.escape(label)+"</a>")
        if links:caption+="\n"+" · ".join(links)
    else:
        url=str(data.get("source_link") or "")
        if urllib.parse.urlparse(url).scheme=="https":
            caption+='\n<a href="'+html.escape(url,quote=True)+'">'+("보도 중계 링크" if "news.google.com" in url else "원문")+"</a>"
    visible=html.unescape(re.sub(r"<[^>]+>","",caption))
    if len(visible.encode("utf-16-le"))//2>1024:raise RuntimeError("BOJ PNG caption too long")
    return caption

def multipart_document(chat_id,caption,content):
    boundary="boj-"+hashlib.sha256(content).hexdigest()[:32]
    parts=[]
    for key,value in (("chat_id",chat_id),("caption",caption),("parse_mode","HTML"),("disable_content_type_detection","true")):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="BOJ_policy_report.png"\r\nContent-Type: image/png\r\n\r\n'.encode()+content+b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts),f"multipart/form-data; boundary={boundary}"

if __name__=="__main__":prepare()
