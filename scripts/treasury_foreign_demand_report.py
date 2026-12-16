#!/usr/bin/env python3
"""Isolated actual-data PNG renderer and acknowledged Telegram delivery.
Only this workflow writes its own state; no automatic retry after uncertain API delivery.
"""
from __future__ import annotations

import html
import json
import math
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from scripts import treasury_foreign_demand_watch as watch
    from scripts import treasury_foreign_demand_easy_alert as easy
except ImportError:
    import treasury_foreign_demand_watch as watch
    import treasury_foreign_demand_easy_alert as easy

ROOT=watch.ROOT
OUT=watch.OUT
STATE=watch.STATE
NEXT=watch.NEXT_STATE
DETAIL=watch.DETAIL
PHOTO=OUT/"treasury_foreign_demand_report.png"
ARM=OUT/"treasury_foreign_demand_armed.json"
RECEIPT=OUT/"treasury_foreign_demand_telegram_confirmed.json"
DIAG=OUT/"treasury_foreign_demand_delivery_status.json"
SOURCE=OUT/"treasury_foreign_demand_source_status.json"
KST=ZoneInfo("Asia/Seoul")
BG,WHITE,INK,MUTED="#F3F6FA","#FFFFFF","#14263B","#53677C"
GREEN,RED,BLUE,PURPLE,GRAY,AMBER="#087F68","#B73545","#2360A7","#7654B5","#60758B","#93631B"
COLORS=(BLUE,GREEN,PURPLE)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, value):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+".tmp")
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    temp.replace(path)


def now():
    return datetime.now(KST).isoformat(timespec="seconds")


def font(size,bold=False):
    from PIL import ImageFont
    p=Path("/usr/share/fonts/truetype/nanum")/("NanumGothicBold.ttf" if bold else "NanumGothic.ttf")
    if not p.is_file():
        raise RuntimeError("Korean report font unavailable")
    return ImageFont.truetype(str(p),size)


def bn(v,signed=False):
    if v is None:
        return "미확인"
    return f"{v*10:+,.0f}" if signed else f"{v*10:,.0f}"


def tone(v):
    return GREEN if v is not None and v>0 else RED if v is not None and v<0 else GRAY


def quote_fx():
    try:
        from fx_api import daily_krw
        q=daily_krw()
        return {"rate":q.rate,"date":q.date,"basis":q.basis}
    except Exception:
        return None


def won(v,fx):
    if v is None or not fx:
        return "원화 환산 미확인"
    return f"약 {v*fx['rate']/1000:+,.1f}조원"


class Page:
    def __init__(self,height):
        from PIL import Image,ImageDraw
        self.image=Image.new("RGB",(1500,height),BG)
        self.d=ImageDraw.Draw(self.image)

    def text(self,x,y,value,size=30,color=INK,bold=False,width=None,anchor=None):
        value=str(value)
        f=font(size,bold)
        while width and self.d.textlength(value,font=f)>width and size>18:
            size-=1;f=font(size,bold)
        if width and self.d.textlength(value,font=f)>width:
            raise ValueError("chart label exceeds available width")
        self.d.text((x,y),value,font=f,fill=color,anchor=anchor)

    def card(self,rect):
        self.d.rounded_rectangle(rect,radius=18,fill=WHITE)

    def wrap(self,x,y,value,width,size=27,color=INK,bold=False,gap=10):
        f=font(size,bold); lines=[]; line=""
        for word in value.split():
            trial=(line+" "+word).strip()
            if line and self.d.textlength(trial,font=f)>width:
                lines.append(line);line=word
            else:line=trial
        if line:lines.append(line)
        for s in lines:
            self.text(x,y,s,size,color,bold,width)
            y+=size+gap
        return y

    def plot(self,rect,labels,series,unit="",tick_count=4):
        x0,y0,x1,y1=rect
        clean=[float(v) for _,vals,_ in series for v in vals if v is not None]
        if not clean:
            raise ValueError("No actual plot observations")
        low=min(clean); high=max(clean)
        span=max(high-low,abs(high)*0.005,1e-6)
        low-=span*.12; high+=span*.12
        ys=lambda v:y1-(v-low)/(high-low)*(y1-y0)
        xs=[x0+(x1-x0)*i/max(1,len(labels)-1) for i in range(len(labels))]
        for i in range(tick_count+1):
            v=low+(high-low)*i/tick_count
            yy=ys(v)
            self.d.line((x0,yy,x1,yy),fill="#E3E9F0",width=2)
            self.text(x0-12,yy,f"{v:,.2f}" if unit=="조달러" else f"{v:,.0f}",21,MUTED,anchor="rm")
        for i,label in enumerate(labels):
            if i%max(1,math.ceil(len(labels)/6))==0 or i==len(labels)-1:
                self.text(xs[i],y1+26,label,20,MUTED,anchor="mm")
        for name,vals,c in series:
            prev=None
            for x,v in zip(xs,vals):
                if v is None:
                    prev=None;continue
                pt=(x,ys(v))
                if prev is not None:self.d.line((*prev,*pt),fill=c,width=5)
                self.d.ellipse((pt[0]-5,pt[1]-5,pt[0]+5,pt[1]+5),fill=c)
                prev=pt


def render_tic(detail,destination,fx=None):
    month=detail["month"]; vals=detail["countries"]
    if any(n not in vals for n in watch.TRACKED):
        raise ValueError("Tracked country rows incomplete")
    p=Page(1940)
    p.text(45,30,"미 국채 해외수요 | TIC "+month,48,bold=True,width=1410)
    one=easy.tic_easy(detail)[1][2:]
    p.wrap(48,100,one,1400,30,INK,True,gap=7)
    cards=[("전체 외국인 보유액",detail["total_bn"],detail["total_change_bn"],detail["total_previous_bn"]),
           ("일본·영국·중국 합계",detail["core3_holding_bn"],detail["core3_change_bn"],detail["core3_previous_bn"]),
           ("3개국 순거래",None,detail["core3_net_bn"],None)]
    for i,(label,level,delta,previous) in enumerate(cards):
        x=45+i*475
        p.card((x,203,x+455,406))
        p.text(x+20,220,label,26,MUTED,True,width=415)
        if level is None:
            p.text(x+20,262,bn(delta,True)+"억달러",42,tone(delta),True,width=415)
            p.text(x+20,325,won(delta,fx),25,MUTED,width=415)
        else:
            p.text(x+20,257,watch.fmt_bn(level),40,INK,True,width=415)
            p.text(x+20,311,"전월 "+watch.fmt_bn(previous),23,MUTED,width=415)
            p.text(x+20,352,("↑ " if delta>0 else "↓ " if delta<0 else "— ")+bn(delta,True)+"억달러",30,tone(delta),True,width=415)
    p.card((45,425,1455,523))
    p.text(68,443,"전체 순거래 "+bn(detail.get("total_net_bn"),True)+"억달러",27,tone(detail.get("total_net_bn")),True,width=670)
    p.text(775,443,"3개국 장기채 평가 "+bn(detail["core3_lt_val_bn"],True)+"억달러",26,BLUE,True,width=655)
    p.text(68,483,"3개국 미설명 차액 "+bn(detail["core3_other_bn"],True)+"억달러 · 거래/평가 외 조정 가능, 원인 미확정",23,MUTED,width=1360)

    months=list(reversed(detail["months"])); ser=detail["series"]
    labels=[m[2:].replace("-","/") for m in months]
    p.card((45,541,1455,903))
    p.text(70,555,"최근 공식 보유액 추세 (조달러)",31,bold=True)
    p.text(85,606,"전체 외국인",25,BLUE,True)
    p.text(805,606,"일본·영국·중국 합계",25,PURPLE,True)
    total=[None if x is None else x/1000 for x in reversed(ser["Grand Total"])]
    core=[sum(v)/1000 if all(x is not None for x in v) else None for v in zip(*[list(reversed(ser[n])) for n in watch.CORE3])]
    p.plot((145,655,711,839),labels,[("전체",total,BLUE)],"조달러")
    p.plot((865,655,1400,839),labels,[("3개국",core,PURPLE)],"조달러")
    p.card((45,921,1455,1370))
    p.text(70,939,"국가별 전월 변화 · 순거래 · 장기채 평가 (억달러)",30,bold=True,width=1380)
    for i,(label,c) in enumerate(zip(("보유액 변화","실제 순거래","장기채 평가"),COLORS)):
        x=75+i*315;p.d.rectangle((x,992,x+23,1015),fill=c);p.text(x+34,988,label,23,MUTED)
    keys=("change_bn","net_bn","lt_val_bn")
    ext=max(abs(float(vals[n][k])*10) for n in watch.TRACKED for k in keys)
    ext=max(ext,1); x0=850;scale=475/ext
    p.d.line((x0,1030,x0,1351),fill="#A8B5C3",width=2)
    for i,n in enumerate(watch.TRACKED):
        yy=1044+i*44
        p.text(70,yy+9,watch.DISPLAY[n],23,INK,True,anchor="lm")
        for j,k in enumerate(keys):
            v=float(vals[n][k])*10;end=x0+v*scale
            p.d.rectangle((min(x0,end),yy+j*12,max(x0,end),yy+j*12+8),fill=COLORS[j])
            p.text(end+(8 if v>=0 else -8),yy+j*12+4,f"{v:+,.0f}",18,INK,anchor="lm" if v>=0 else "rm")
    p.card((45,1387,1455,1705))
    p.text(70,1401,"국가별 실제 보유액 비교 (억달러)",30,bold=True)
    xs=(135,390,645,900,1170,1360)
    for x,l in zip(xs,("국가","전월","최신","보유액 변화","순거래","평가")):
        p.text(x,1455,l,23,MUTED,True,anchor="mm")
    for i,n in enumerate(watch.TRACKED):
        a=vals[n];yy=1490+i*29
        for j,(x,label) in enumerate(zip(xs,(watch.DISPLAY[n],bn(a["previous_bn"]),bn(a["holding_bn"]),bn(a["change_bn"],True),bn(a["net_bn"],True),bn(a["lt_val_bn"],True)))):
            p.text(x,yy,label,23,tone(a["change_bn"]) if j==3 else tone(a["net_bn"]) if j==4 else INK,j in (0,2,3,4),anchor="mm")
    p.text(48,1726,"경제·증시 영향 / 다음 확인",27,bold=True)
    p.wrap(48,1764,"순매도가 확대되고 실질금리도 오르면 국채 흡수 부담 및 AI·성장주 할인율 부담이 커질 수 있습니다. 다음 TIC, 연준 H.4.1, 10·30년 입찰 응찰률·꼬리·간접낙찰 비중으로 확인합니다.",1404,25,MUTED,gap=6)
    p.text(48,1860,"출처: 미 재무부 TIC 표 5·3 | 보유기관 위치와 실제 소유자·거래를 구분",21,MUTED,width=1400)
    p.text(48,1892,("원화 환산: "+fx["basis"] if fx else "원화 환산: 검증 환율 조회 실패 · 원문 달러값 유지"),19,MUTED,width=1400)
    p.image.save(destination,"PNG",optimize=True)


def render_h41(detail,destination,fx=None):
    p=Page(1180);day=watch.date_key(detail["date"])
    v=detail["value_bn"];d=detail["weekly_bn"];four=detail.get("four_week_bn");yoy=detail["yoy_bn"]
    p.text(45,31,"해외 공식계정 미 국채 보관잔액",43,bold=True,width=1410)
    p.text(45,93,"H.4.1 | 관측주 종료일 "+day+" | 주간 일평균",26,MUTED)
    p.card((45,145,1455,325))
    p.text(68,164,"보관잔액 "+watch.fmt_bn(v),46,bold=True,width=1360)
    p.text(68,235,"직전주 "+watch.fmt_bn(detail["previous_bn"])+" → 최신 "+watch.fmt_bn(v),30,MUTED,width=1360)
    for i,(name,value) in enumerate((("1주 변화",d),("4주 변화",four),("전년 대비",yoy))):
        x=45+i*475;p.card((x,343,x+455,479))
        p.text(x+20,360,name,25,MUTED,True)
        p.text(x+20,401,bn(value,True)+"억달러" if value is not None else "미확인",39,tone(value),True,width=415)
    p.card((45,497,1455,851));p.text(70,514,"최근 확인된 주간 보관잔액 (조달러)",31,bold=True)
    history=sorted(detail["history"],key=lambda r:watch.date_key(r["date"]))
    p.plot((150,590,1400,785),[watch.date_key(r["date"])[5:] for r in history],
           [("보관잔액",[r["value_bn"]/1000 for r in history],BLUE)],"조달러")
    p.text(48,878,"경제·증시 영향 / 다음 확인",28,bold=True)
    p.wrap(48,922,easy.h41_easy(detail)[1][2:]+" 지속 감소 및 장기 실질금리 상승이 함께 나타나는지, 다음 TIC와 10·30년 입찰로 확인합니다.",1400,26,MUTED)
    p.text(48,1084,"출처: 연준 H.4.1 표 1A · 일평균 보관잔액, 실제 순매매 또는 전체 해외보유액 아님",22,MUTED,width=1400)
    p.text(48,1124,("원화 환산: "+fx["basis"] if fx else "원화 환산: 검증 환율 조회 실패 · 원문 달러값 유지"),19,MUTED,width=1400)
    p.image.save(destination,"PNG",optimize=True)


def render(detail,destination,fx=None):
    destination=Path(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    if detail["type"]=="tic":render_tic(detail,destination,fx)
    elif detail["type"]=="h41":render_h41(detail,destination,fx)
    else:raise ValueError("Unsupported report type")
    from PIL import Image
    with Image.open(destination) as image:
        image.verify()
    return destination


def caption(detail):
    if detail["type"]=="tic":
        title=f"TIC {detail['month']} | 미 국채 해외수요"
        lines=[f"<b>{html.escape(title)}</b>",
               html.escape(easy.tic_easy(detail)[1]),
               f"전체 보유액 {watch.fmt_bn(detail['total_previous_bn'])} → {watch.fmt_bn(detail['total_bn'])} ({watch.fmt_bn(detail['total_change_bn'],signed=True)})",
               "전체 순거래 "+watch.fmt_bn(detail.get("total_net_bn"),signed=True),
               "일본·영국·중국 순거래 "+watch.fmt_bn(detail["core3_net_bn"],signed=True)+" / 장기채 평가 "+watch.fmt_bn(detail["core3_lt_val_bn"],signed=True),
               "미설명 차액 "+watch.fmt_bn(detail["core3_other_bn"],signed=True)+" — 기타 조정 등, 원인 미확정",
               "순매도 지속·실질금리 상승이 겹치면 AI·성장주 할인율 부담. 보유기관과 실소유자는 다를 수 있습니다.",
               "다음 확인: TIC·H.4.1·10/30년 입찰.",
               f'<a href="{watch.TABLE5}">공식 보유액</a> · <a href="{watch.TABLE3}">순거래·평가</a>']
    else:
        lines=["<b>미 국채 해외 공식계정 보관잔액</b>",
               "관측주 "+watch.date_key(detail["date"])+" · 일평균",
               html.escape(easy.h41_easy(detail)[1]),
               "보관액 "+watch.fmt_bn(detail["previous_bn"])+" → "+watch.fmt_bn(detail["value_bn"]),
               "1주 "+watch.fmt_bn(detail["weekly_bn"],signed=True)+" / 4주 "+watch.fmt_bn(detail.get("four_week_bn"),signed=True)+" / 전년 "+watch.fmt_bn(detail["yoy_bn"],signed=True),
               "다음 확인: 월간 TIC·장기 실질금리·10/30년 입찰. 보관액 변화는 실제 매매가 아닙니다.",
               f'<a href="{watch.H41}">연준 공식 자료</a>']
    result="\n".join(lines)
    if len(result.encode("utf-16-le"))//2>1024:
        raise ValueError("caption exceeds Telegram limit; do not truncate")
    return result


def chart_main():
    PHOTO.unlink(missing_ok=True)
    if not DETAIL.is_file():return
    d=read(DETAIL)
    fx=quote_fx()
    render(d,PHOTO,fx)
    caption(d)
    print("foreign_demand_png=verified event="+d["event_id"])


def chat_matches(configured,actual):
    if configured.lstrip("-").isdigit():
        return str(actual.get("id"))==configured
    return configured.startswith("@") and str(actual.get("username") or "").lower()==configured[1:].lower()


def creds():
    token=os.getenv("TELEGRAM_BOT_TOKEN","").strip()
    chat=(os.getenv("TELEGRAM_CHAT_ID","").strip() or os.getenv("FALLBACK_CHAT_ID","").strip())
    expected=os.getenv("EXPECTED_TELEGRAM_BOT_USERNAME","").strip().lstrip("@")
    if not token or not chat or not expected:raise ValueError("기존 송출 경로 설정 누락")
    return token,chat,expected


def api_get(token,method):
    try:
        with urllib.request.urlopen("https://api.telegram.org/bot"+token+"/"+method,timeout=15) as r:
            return json.load(r)
    except Exception as exc:
        raise RuntimeError("Telegram read preflight "+type(exc).__name__) from None


def attempt_key():
    return os.environ["GITHUB_RUN_ID"]+":"+os.environ.get("GITHUB_RUN_ATTEMPT","1")


def arm(state,event,attempt):
    item=next((p for p in state.get("pending_reports",[]) if p["id"]==event),None)
    if item is None or item.get("status")!="queued":
        raise ValueError("event not queued")
    item.update(status="attempted",attempt=attempt,armed_at=now())
    return item


def prepare():
    ARM.unlink(missing_ok=True);RECEIPT.unlink(missing_ok=True);DIAG.unlink(missing_ok=True)
    state=read(NEXT)
    try:
        if DETAIL.is_file():
            if not PHOTO.is_file():
                raise RuntimeError("PNG 미생성 — 대기 유지")
            d=read(DETAIL);caption(d)
            token,chat,expected=creds()
            me=api_get(token,"getMe")
            actual=str((me.get("result") or {}).get("username") or "")
            if not me.get("ok") or actual.lower()!=expected.lower():raise ValueError("기존 지정 봇과 불일치")
            item=arm(state,d["event_id"],attempt_key())
            save(ARM,{"id":item["id"],"attempt":item["attempt"],"bot":actual})
            save(DIAG,{"status":"armed","id":item["id"]})
    except Exception as exc:
        save(DIAG,{"status":"prepare_failed","error":type(exc).__name__})
    # The workflow must commit this state to main before sending any message.
    save(STATE,state)


class Rejected(Exception):
    def __init__(self,code,retry_after=0):
        self.code=code;self.retry_after=retry_after


def post_photo(token,chat,path,body):
    boundary="foreign"+secrets.token_hex(16)
    chunks=[]
    for k,v in (("chat_id",chat),("caption",body),("parse_mode","HTML")):
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="foreign-demand.png"\r\nContent-Type: image/png\r\n\r\n'.encode())
    chunks.extend([Path(path).read_bytes(),f"\r\n--{boundary}--\r\n".encode()])
    req=urllib.request.Request("https://api.telegram.org/bot"+token+"/sendPhoto",data=b"".join(chunks),
                               headers={"Content-Type":"multipart/form-data; boundary="+boundary},method="POST")
    try:
        with urllib.request.urlopen(req,timeout=30) as r:return json.load(r)
    except urllib.error.HTTPError as exc:
        try:result=json.loads(exc.read().decode())
        except Exception:raise RuntimeError("Telegram ambiguous HTTP response") from None
        if result.get("ok") is False and result.get("error_code") in (400,401,403,429):
            raise Rejected(result["error_code"],(result.get("parameters") or {}).get("retry_after",0)) from None
        raise RuntimeError("Telegram ambiguous HTTP response") from None
    except Exception as exc:
        raise RuntimeError("Telegram uncertain "+type(exc).__name__) from None


def apply_delivery(state,armed,token,chat,body,path,post=post_photo):
    item=next((p for p in state.get("pending_reports",[]) if p["id"]==armed["id"]),None)
    if item is None or item.get("status")!="attempted" or item.get("attempt")!=armed["attempt"]:
        raise RuntimeError("durable attempt missing")
    receipt={"id":item["id"],"attempt":item["attempt"],"bot_username":armed["bot"],"at":now()}
    try:
        result=post(token,chat,path,body)
        if result.get("ok") is False and result.get("error_code") in (400,401,403,429):
            raise Rejected(result["error_code"],(result.get("parameters") or {}).get("retry_after",0))
        msg=result.get("result") or {}
        mid=msg.get("message_id")
        if not result.get("ok") or type(mid) is not int or mid<=0 or not msg.get("photo") or not chat_matches(chat,msg.get("chat") or {}):
            raise RuntimeError("API acknowledgement, photo or recipient not confirmed")
        receipt.update(status="confirmed",message_id=mid,chat_id_match=True,delivery_format="photo")
        state.setdefault("delivery_history",{})[item["id"]]=receipt
        if item["detail"]["type"]=="tic":
            state["last_tic_month"]=max(state.get("last_tic_month",""),item["detail"]["month"])
        state["pending_reports"].remove(item)
    except Rejected as exc:
        receipt.update(status="rejected",error_code=exc.code)
        if exc.code==429:
            item.update(status="queued",retry_after=time.time()+max(60,int(exc.retry_after or 0)))
        else:item.update(status="blocked",last_error="Telegram confirmed rejection "+str(exc.code))
    except Exception as exc:
        item.update(status="uncertain",last_error=type(exc).__name__)
        receipt.update(status="uncertain",error=type(exc).__name__)
    return receipt


def send():
    a=read(ARM);state=read(STATE);d=read(DETAIL)
    if a["attempt"]!=attempt_key() or a["id"]!=d["event_id"]:raise RuntimeError("attempt binding mismatch")
    token,chat,expected=creds()
    if a["bot"].lower()!=expected.lower():raise RuntimeError("bot binding mismatch")
    receipt=apply_delivery(state,a,token,chat,caption(d),PHOTO)
    # Receipt is written before state commit; if commit fails, previous durable
    # attempt still blocks automatic resend, and this artifact can reconcile it.
    save(DIAG,receipt)
    if receipt["status"]=="confirmed":save(RECEIPT,receipt)
    save(STATE,state)
    print("foreign_demand_delivery="+json.dumps(receipt,ensure_ascii=False))


def finish():
    s=read(SOURCE)
    problems=list(s.get("failures") or [])
    if s.get("preview") and not PHOTO.is_file():problems.append("preview PNG missing")
    if DIAG.is_file() and read(DIAG).get("status") not in ("confirmed",):problems.append(read(DIAG).get("status"))
    if not s.get("preview"):
        state=read(STATE)
        if any(p.get("status") in ("attempted","uncertain","blocked") for p in state.get("pending_reports",[])):
            problems.append("pending delivery reconciliation")
    if problems:
        print("foreign_demand_incomplete="+",".join(map(str,problems)))
        return 1
    return 0


if __name__=="__main__":
    command=sys.argv[1]
    if command=="render":chart_main()
    elif command=="prepare":prepare()
    elif command=="send":send()
    elif command=="finish":raise SystemExit(finish())
    else:raise SystemExit("unknown command")
