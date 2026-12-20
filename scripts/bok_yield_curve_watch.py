#!/usr/bin/env python3
"""Dedicated BOK curve lane: official observations, Korean chart, durable photo delivery.

Uses the existing BOK workflow/schedule/recipient only. No market or policy
report is changed; no new alert on a repeated official observation.
"""
import argparse
import copy
import datetime as dt
import hashlib
import io
import json
import math
import os
import re
import subprocess
import time
from pathlib import Path
from zoneinfo import ZoneInfo
from xml.etree import ElementTree as ET

import requests

ROOT=Path(__file__).resolve().parents[1]
STATE=ROOT/"data/bok_yield_curve_state.json"
OUT=ROOT/"out"
IMAGE=OUT/"bok_yield_curve_chart.png"
REPORT=OUT/"bok_yield_curve_report.json"
KST=ZoneInfo("Asia/Seoul")
TABLE="817Y002"
SOURCE="https://ecos.bok.or.kr/"
TENORS=(2,3,10)
PATHS=(".github/workflows/bok-mpc-telegram-watch.yml","scripts/bok_yield_curve_watch.py",
       "tests/test_bok_yield_curve_watch.py")
UST_URL="https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
SURVEY_URL="https://www.bok.or.kr/portal/bbs/B0000347/view.do?menuNo=201106&nttId=10092489"

def normalized_name(s):
    return re.sub(r"\s+","",str(s or ""))

def tenor_of(s):
    m=re.fullmatch(r"국고채(?:권)?\((2|3|10)년\)",normalized_name(s))
    return int(m.group(1)) if m else None

def request_json(url):
    # Never print URL or exception contents: ECOS/Telegram keys are embedded.
    for i in range(3):
        try:
            r=requests.get(url,timeout=(5,18),headers={"User-Agent":"Mozilla/5.0"})
            r.raise_for_status()
            return r.json()
        except Exception:
            if i<2: time.sleep(i+1)
    raise RuntimeError("Official ECOS query failed")

def ecos_rows(doc):
    obj=doc.get("StatisticSearch")
    if not isinstance(obj,dict) or not isinstance(obj.get("row"),list):
        raise RuntimeError("ECOS response unavailable")
    rows=obj["row"]
    if not rows or int(obj.get("list_total_count",-1))!=len(rows):
        raise RuntimeError("ECOS response incomplete or empty")
    return rows

def discover_codes(rows):
    out={}
    for r in rows:
        n=tenor_of(r.get("ITEM_NAME1"))
        if n is None: continue
        code=str(r.get("ITEM_CODE1","")).strip()
        if r.get("STAT_CODE")!=TABLE or not code:
            raise ValueError("Wrong ECOS series metadata")
        if n in out and out[n]!=code: raise ValueError("Ambiguous ECOS tenor")
        out[n]=code
    if set(out)!=set(TENORS): raise ValueError("Official 2/3/10-year series not all identified")
    if len(set(out.values()))!=3: raise ValueError("Non-distinct ECOS tenors")
    return out

def parse_rates(rows,tenor,code,start,end):
    values={}
    for r in rows:
        if (r.get("STAT_CODE")!=TABLE or str(r.get("ITEM_CODE1"))!=code
                or tenor_of(r.get("ITEM_NAME1"))!=tenor):
            raise ValueError("ECOS identity mismatch")
        if normalized_name(r.get("UNIT_NAME")) not in ("%","연%","퍼센트"):
            raise ValueError("ECOS unit mismatch")
        day=dt.datetime.strptime(str(r["TIME"]),"%Y%m%d").date()
        rate=float(r["DATA_VALUE"])
        if not start<=day<=end or not math.isfinite(rate) or not 0<rate<30:
            raise ValueError("ECOS date/rate out of bounds")
        d=day.isoformat()
        if d in values and values[d]!=rate: raise ValueError("Conflicting official observations")
        values[d]=rate
    return values

def aligned(series,now):
    if set(series)!=set(TENORS): raise ValueError("Missing tenor")
    dates=[set(series[n]) for n in TENORS]
    if len(dates[0])<2 or any(x!=dates[0] for x in dates[1:]):
        raise ValueError("Tenor observation dates not aligned")
    days=sorted(dates[0])
    lag=(now.date()-dt.date.fromisoformat(days[-1])).days
    if not 0<=lag<=7: raise ValueError("Official data stale or future")
    return [{"date":d,**{str(n):series[n][d] for n in TENORS}} for d in days]

def collect(now):
    key=os.getenv("ECOS_API_KEY","").strip()
    if not key: raise RuntimeError("ECOS API key missing")
    end=now.date()
    start=end-dt.timedelta(days=45)
    base=f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/1000/{TABLE}/D/"
    def query(a,b,code=""):
        return ecos_rows(request_json(base+f"{a:%Y%m%d}/{b:%Y%m%d}"+("/"+code if code else "")))
    codes=discover_codes(query(end-dt.timedelta(days=9),end))
    series={n:parse_rates(query(start,end,code),n,code,start,end) for n,code in codes.items()}
    return aligned(series,now)

def collect_us(now):
    try:
        r=requests.get(UST_URL,params={"data":"daily_treasury_yield_curve",
            "field_tdr_date_value":now.year},timeout=(5,18))
        r.raise_for_status()
        root=ET.fromstring(r.content)
        records={}
        for elem in root.iter():
            if elem.tag.rsplit("}",1)[-1]!="properties": continue
            row={c.tag.rsplit("}",1)[-1]:c.text for c in elem}
            if not all(row.get(k) for k in ("NEW_DATE","BC_2YEAR","BC_10YEAR")): continue
            day=dt.date.fromisoformat(row["NEW_DATE"][:10])
            a,b=float(row["BC_2YEAR"]),float(row["BC_10YEAR"])
            if day<=now.date() and all(math.isfinite(x) and 0<x<30 for x in (a,b)):
                records[day.isoformat()]=round((b-a)*100,3)
        if len(records)<2: raise ValueError("Treasury series incomplete")
        dates=sorted(records)[-2:]
        if (now.date()-dt.date.fromisoformat(dates[-1])).days>7: raise ValueError("Treasury stale")
        return {"date":dates[-1],"previous_date":dates[0],"bp":records[dates[-1]],
                "previous_bp":records[dates[0]]}
    except Exception as exc:
        print("us_context_withheld="+type(exc).__name__)
        return None

def spread(row,n): return round((row["10"]-row[str(n)])*100,3)
def change(a,b,n): return round((b[str(n)]-a[str(n)])*100,3)
def spread_meaning(bp,short=2,long=10):
    if bp==0: return f"{long}년물과 {short}년물 금리 동일"
    direction="높음" if bp>0 else "낮음·역전"
    return f"{long}년물이 {short}년물보다 {abs(bp)/100:.3f}%p {direction}"

def spread_change_meaning(old,new):
    if old==new: return "금리차 보합"
    if old>=0>new: return "역전 진입"
    if old<0<=new: return "역전 해소"
    if old<0 and new<0:
        return "역전 폭 확대" if new<old else "역전 폭 축소"
    return "금리차 확대" if new>old else "금리차 축소"

def describe_transition(a,b,n):
    p,c=spread(a,n),spread(b,n)
    if p>=0>c: return "역전 진입"
    if p<0<=c: return "역전 해소"
    if p<0 and c<p: return "역전 확대"
    return None

def report_events(rows,prior):
    last=rows[-1]
    if not prior:
        return [(len(rows)-1,[(n,"역전 상태 최초 확인") for n in (2,3) if spread(last,n)<0])]
    if prior["date"]>last["date"]: raise ValueError("Official observations regressed")
    matches=[i for i,r in enumerate(rows) if r["date"]==prior["date"]]
    if not matches: raise ValueError("Prior observation missing; historical gap not silently skipped")
    i=matches[0]
    out=[]
    if rows[i]!=prior:
        corrected=[(n,"공식값 정정") for n in (2,3) if spread(rows[i],n)!=spread(prior,n)
                   and min(spread(rows[i],n),spread(prior,n))<0]
        if corrected and i>0: out.append((i,corrected))
        elif corrected: raise ValueError("Correction comparison lacks preceding official row")
    for j in range(i+1,len(rows)):
        events=[(n,v) for n in (2,3) if (v:=describe_transition(rows[j-1],rows[j],n))]
        if events: out.append((j,events))
    return out

def plain_reason(a,b,n=2):
    short,long=change(a,b,n),change(a,b,10)
    if short>0 and long<0: return f"{n}년 금리 상승·10년 금리 하락이 동시에 발생했습니다."
    if short<=0 and long<short: return "장기금리가 더 크게 하락해 금리차가 좁아졌습니다."
    if short>0 and long>=0 and short>long: return "단기금리가 더 많이 올라 금리차가 좁아졌습니다."
    if short<0 and long>short: return "단기금리가 더 빠르게 내려 금리차가 확대됐습니다."
    if long>short: return "장기금리가 상대적으로 더 올라 금리차가 확대됐습니다."
    return "두 만기의 금리 방향과 폭을 함께 확인해야 합니다."

def reason_for_report(report):
    a,b=report["rows"][-2:]
    n=report["events"][0][0] if report["events"] else 2
    return plain_reason(a,b,n)

def curve_reason_lines(report):
    a,b=report["rows"][-2:]
    ns=sorted({n for n,_ in report["events"]}) or [2]
    return [f"판정(10년−{n}년): {plain_reason(a,b,n)} "
            f"({spread_change_meaning(spread(a,n),spread(b,n))})"
            for n in ns]

def impact_for_report(report):
    b=report["rows"][-1]
    if min(spread(b,n) for n in (2,3))>=0:
        return ("금리차가 정상화돼도 은행의 대출 확대를 보장하지 않습니다.",
                "단기금리 하락이 경기 악화 때문인지도 확인해야 합니다.",
                "→ 예대금리차·대출 심사·연체율이 함께 개선되는지 확인")
    return ("은행이 빌리는 비용 대비 대출 이자 수익이 줄 수 있습니다.",
            "부실 위험까지 커지면 심사 강화·대출 한도 축소 가능",
            "→ 가계 소비·기업 투자 둔화 → 실적·증시 부담 가능")

def caption(report):
    a,b=report["rows"][-2:]
    events=" / ".join(f"10년−{n}년 {v}" for n,v in report["events"])
    lines=[f"<b>한국 장단기 금리차(장기−단기) | {b['date']}</b>",
           events, "1bp = 0.01%p"]
    for n in (2,3):
        old,new=spread(a,n),spread(b,n)
        delta=round(new-old,3)
        lines.append(f"10년−{n}년 금리차: {old:+.1f} → {new:+.1f}bp "
                     f"({spread_meaning(new,n)})")
        lines.append(f"전 거래일 대비 {delta:+.1f}bp ({spread_change_meaning(old,new)})")
    lines.extend(curve_reason_lines(report))
    lines.extend([
        "쉽게 보면: 2·3년물(단기)은 한국은행 기준금리 전망의 영향을 많이 받습니다. "
        "10년물(장기)은 성장·물가·재정·국채공급·기간 프리미엄(오래 빌려주는 위험에 대한 추가 보상)의 영향도 받습니다.",
        " ".join(impact_for_report(report)),
        "국채금리차는 실제 은행 예대금리차와 다르며 대출 중단을 뜻하지 않습니다.",
        "다음 확인: 예대금리차·대출태도·실제 대출 증가율·연체율.",
        f'<a href="{SOURCE}">한국은행 ECOS</a> · <a href="{SURVEY_URL}">대출행태 지표 설명</a>'])
    text="\n".join(line for line in lines if line)
    u=report.get("us")
    if u and u["date"]<=b["date"]:
        text+=f"\n미국 10년−2년(2s10s): {u['bp']:+.1f}bp ({spread_meaning(u['bp'])}; {u['date']}, 미 재무부)"
    else: text+="\n미국 비교: 동일 또는 이전 기준일 공식값 미확인"
    if len(text)>1000: raise ValueError("Telegram caption too long")
    return text

def render_image(report):
    from PIL import Image,ImageDraw,ImageFont
    rows=report["rows"][-22:]
    a,b=rows[-2:]
    W,H=1200,1720
    im=Image.new("RGB",(W,H),"#F2F5F9"); d=ImageDraw.Draw(im)
    navy="#18334F"; ink="#182B40"; muted="#536579"; blue="#245AA7"; red="#B3263D"
    cache={}
    def font(size,bold=False):
        k=(size,bold)
        if k not in cache:
            name="Bold" if bold else "Regular"
            cache[k]=ImageFont.truetype(f"/usr/share/fonts/opentype/noto/NotoSansCJK-{name}.ttc",size,index=1)
        return cache[k]
    def line(x,y,s,size=31,color=ink,bold=False,maxw=1100):
        s=str(s)
        while size>22 and d.textlength(s,font=font(size,bold))>maxw: size-=1
        if d.textlength(s,font=font(size,bold))>maxw: raise ValueError("Image layout overflow")
        d.text((x,y),s,font=font(size,bold),fill=color,anchor="lt")
    def box(x,y,w,h,fill,r=20):
        d.rounded_rectangle((x,y,x+w,y+h),radius=r,fill=fill)
    d.rectangle((0,0,W,182),fill=navy)
    line(40,28,"한국 장단기 금리차(장기−단기)",47,"white",True)
    line(42,91,f"공식 관측일 {b['date']}  |  단위 bp = 0.01%p",29,"#DCE8F5")
    label=" / ".join(f"10년−{n}년 {v}" for n,v in report["events"]) or "관측값 검증 · 발송 조건 별도"
    line(42,137,label,28,"white",True)
    for i,n in enumerate((2,3)):
        x=32+i*580; p,c=spread(a,n),spread(b,n); color=blue if c<0 else red
        box(x,200,556,185,"white")
        line(x+20,216,f"10년−{n}년(장기−단기)",28,muted,True,516)
        line(x+20,253,f"{c:+.1f}bp",52,color,True,516)
        line(x+20,313,f"({spread_meaning(c,n)})",24,ink,False,516)
        delta=round(c-p,3)
        line(x+20,350,f"{p:+.1f} → {c:+.1f}  ({delta:+.1f}bp)",27,ink,False,516)
    box(32,405,1136,440,"white")
    line(54,427,"장단기 금리차 추세",33,navy,True)
    line(54,474,"파랑 10년−2년  |  빨강 10년−3년  |  0 아래 = 역전",25,muted)
    vals=[spread(row,n) for row in rows for n in (2,3)]
    lo=min(-5,math.floor(min(vals)/5)*5); hi=max(5,math.ceil(max(vals)/5)*5)
    X0,X1,Y0,Y1=112,1120,528,775
    def yy(v): return Y1-(v-lo)*(Y1-Y0)/(hi-lo)
    def xx(i): return X0+i*(X1-X0)/(len(rows)-1)
    for i in range(5):
        v=lo+(hi-lo)*i/4
        y=yy(v); d.line((X0,y,X1,y),fill="#E0E5EC",width=2)
        line(51,int(y)-12,f"{v:g}",23,muted,False,57)
    d.line((X0,yy(0),X1,yy(0)),fill="#657589",width=3)
    for n,col in ((2,blue),(3,red)):
        pts=[(xx(i),yy(spread(row,n))) for i,row in enumerate(rows)]
        d.line(pts,fill=col,width=5)
        for x,y in pts: d.ellipse((x-4,y-4,x+4,y+4),fill=col)
    for i in sorted({0,len(rows)//2,len(rows)-1}):
        x=max(50,min(1040,int(xx(i))-50))
        line(x,795,rows[i]["date"][5:],24,muted,False,110)
    box(32,865,1136,250,"white")
    line(54,887,"어느 금리가 움직였나? (전 관측일 대비)",32,navy,True)
    changes=[change(a,b,n) for n in TENORS]; scale=max(1,max(map(abs,changes)))
    for i,(n,v) in enumerate(zip(TENORS,changes)):
        y=947+i*47; center=600
        line(65,y,f"{n}년 {b[str(n)]:.3f}%",28,ink,True,350)
        d.line((center,y+3,center,y+31),fill="#8290A0",width=2)
        end=center+v/scale*300
        if v: d.rounded_rectangle((min(center,end),y+7,max(center,end),y+29),radius=4,fill=red if v>0 else blue)
        line(940,y,f"{v:+.1f}bp",27,red if v>0 else blue if v<0 else muted,True,195)
    box(32,1135,1136,442,"white")
    line(54,1154,"쉽게 보면",34,navy,True)
    impacts=impact_for_report(report)
    line(54,1199,reason_for_report(report),29,ink,False,1090)
    line(54,1239,"2·3년물(단기): 한국은행 기준금리 전망의 영향",27,ink)
    line(54,1276,"10년물(장기): 성장·물가·재정·국채공급·장기 위험 보상",27,ink)
    line(54,1313,impacts[0],28,ink)
    line(54,1350,"가정: 1억원 조달 3%·대출 5% → 조달 4%·대출 4.5%",26,muted)
    line(54,1387,"연 이자 차익 200만원 → 50만원 (비용 차감 전)",30,blue,True)
    line(54,1428,impacts[1],28,ink)
    line(54,1467,impacts[2],27,ink)
    line(54,1511,"실제 확인: 예대금리차·대출태도·대출 증가율·연체율",25,muted)
    line(42,1597,"국채 금리차 ≠ 은행의 실제 예대금리차. 역전만으로 침체 확정 금지.",25,muted)
    u=report.get("us")
    us=f"미국 10년−2년(2s10s) {u['bp']:+.1f}bp ({u['date']})" if u and u["date"]<=b["date"] else "미국 비교값 미확인"
    line(42,1638,us+"  |  출처: 한국은행 ECOS · 미 재무부",25,muted)
    line(42,1674,"관측된 공식값만 사용 · 예시 이자 차익은 비용 차감 전 가정",24,muted)
    buf=io.BytesIO(); im.save(buf,format="PNG",optimize=True)
    png=buf.getvalue()
    if not png.startswith(b"\x89PNG") or len(png)>9_500_000: raise ValueError("Invalid PNG")
    return png

def read_state():
    if not STATE.exists(): return {"version":1,"last":None,"pending":{},"sent":{}}
    s=json.loads(STATE.read_text(encoding="utf-8"))
    if s.get("version")!=1 or not isinstance(s.get("pending"),dict) or not isinstance(s.get("sent"),dict):
        raise ValueError("Curve state invalid; do not reset")
    return s

def git(*a):
    return subprocess.check_output(["git",*a],cwd=ROOT,text=True,stderr=subprocess.STDOUT).strip()

def fingerprint(ref): return git("ls-tree",ref,"--",*PATHS)

def persist(before,after,version):
    if before==after: return
    for i in range(5):
        git("fetch","origin","main")
        if fingerprint("origin/main")!=version: raise RuntimeError("Curve code changed during run")
        git("reset","--hard","origin/main")
        if read_state()!=before: raise RuntimeError("Curve state concurrently changed")
        STATE.parent.mkdir(parents=True,exist_ok=True)
        STATE.write_text(json.dumps(after,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        git("config","user.name","bok-curve-watch[bot]")
        git("config","user.email","bok-curve-watch[bot]@users.noreply.github.com")
        git("add",str(STATE.relative_to(ROOT)))
        git("commit","-m","Save BOK curve-only observed or delivery state")
        try:
            git("push","origin","HEAD:main"); return
        except subprocess.CalledProcessError:
            git("fetch","origin","main"); git("reset","--hard","origin/main")
            if read_state()==after: return
            time.sleep(i+1)
    raise RuntimeError("Curve state commit unconfirmed")

def resolve_route():
    token=os.environ["TELEGRAM_BOT_TOKEN"].strip()
    chat=os.environ["TELEGRAM_CHAT_ID"].strip()
    expected=os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"].strip().lstrip("@")
    if not token or not chat or not expected: raise RuntimeError("Route unset")
    def lookup(method,data):
        try:
            r=requests.post(f"https://api.telegram.org/bot{token}/{method}",data=data,timeout=18)
            obj=r.json()
            if not r.ok or obj.get("ok") is not True: raise ValueError()
            return obj["result"]
        except Exception: raise RuntimeError("Telegram route verification failed") from None
    me=lookup("getMe",{})
    if str(me.get("username","")).casefold()!=expected.casefold(): raise RuntimeError("Wrong bot")
    target=lookup("getChat",{"chat_id":chat})
    cid=target.get("id")
    if type(cid) is not int or (chat.startswith("@") and str(target.get("username","")).casefold()!=chat[1:].casefold()) or (not chat.startswith("@") and str(cid)!=chat):
        raise RuntimeError("Wrong chat")
    return token,cid

def classify(status,obj,chat):
    if isinstance(obj,dict) and obj.get("ok") is True:
        r=obj.get("result") or {}; mid=r.get("message_id")
        if (200<=status<300 and (r.get("chat") or {}).get("id")==chat
                and type(mid) is int and mid>0 and isinstance(r.get("photo"),list) and r["photo"]
                and all(isinstance(p,dict) and p.get("file_id") for p in r["photo"])):
            return "confirmed",{"message_id":mid,"chat_verified":True,"photo_verified":True}
        return "uncertain",None
    if isinstance(obj,dict) and obj.get("ok") is False and obj.get("error_code")==status:
        if status==429: return "queued",None
        if status in (400,401,403,404): return "blocked",None
    return "uncertain",None

def deliver(token,chat,png,text):
    try:
        r=requests.post(f"https://api.telegram.org/bot{token}/sendPhoto",
             data={"chat_id":chat,"caption":text,"parse_mode":"HTML"},
             files={"photo":("bok-curve.png",png,"image/png")},timeout=(5,35))
        return classify(r.status_code,r.json(),chat)
    except Exception: return "uncertain",None

def event_id(report):
    # Exclude optional US context and run time; date+official figures+event are immutable.
    obj={"last":report["rows"][-1],"previous":report["rows"][-2],"events":report["events"]}
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def main(dry=False):
    version=fingerprint("HEAD")
    before=read_state(); s=copy.deepcopy(before)
    now=dt.datetime.now(KST)
    try: rows=collect(now)
    except Exception as exc:
        print("curve_source_withheld="+type(exc).__name__); return 2
    us=collect_us(now)
    try: events=report_events(rows,s["last"])
    except Exception as exc:
        print("curve_history_withheld="+type(exc).__name__); return 2
    OUT.mkdir(exist_ok=True)
    for i,labels in events:
        if not labels: continue
        report={"rows":rows[max(0,i-21):i+1],"events":labels,"us":us}
        key=event_id(report)
        if key not in s["sent"] and key not in s["pending"]:
            s["pending"][key]={"status":"queued","report":report}
    # Persist a separate observation baseline. A pending reservation is not success.
    same=s["last"]==rows[-1]
    s["last"]=rows[-1]
    for item in s["pending"].values():
        if item["status"]=="sending": item["status"]="uncertain"
    print("curve_official_date="+rows[-1]["date"])
    if dry:
        i,labels=events[-1] if events else (len(rows)-1,[])
        preview={"rows":rows[max(0,i-21):i+1],"events":labels,"us":us}
        IMAGE.write_bytes(render_image(preview))
        REPORT.write_text(json.dumps({"report":preview,"caption":caption(preview)},ensure_ascii=False,indent=2),encoding="utf-8")
        resolve_route()
        print("curve_dry_run=true png_generated=true telegram_send=false state_write=false"); return 0
    persist(before,s,version); before=copy.deepcopy(s)
    queued=[(k,x) for k,x in s["pending"].items() if x["status"]=="queued"]
    if not queued:
        print("curve_no_new_alert="+("same_official_observation" if same else "conditions_not_met"))
        if s["pending"]: print("curve_unresolved_delivery_count="+str(len(s["pending"]))); return 3
        return 0
    token,chat=resolve_route()
    for key,item in queued:
        report=item["report"]
        png=render_image(report); text=caption(report)
        IMAGE.write_bytes(png)
        REPORT.write_text(json.dumps({"report":report,"caption":text},ensure_ascii=False,indent=2),encoding="utf-8")
        item["status"]="sending"
        persist(before,s,version); before=copy.deepcopy(s)
        status,receipt=deliver(token,chat,png,text)
        item["status"]=status
        if status=="confirmed":
            s["sent"][key]={"date":report["rows"][-1]["date"],"receipt":receipt,
                            "confirmed_at":dt.datetime.now(KST).isoformat(timespec="seconds")}
            del s["pending"][key]
        persist(before,s,version); before=copy.deepcopy(s)
        print("curve_delivery_status="+status+" photo_verified="+str(bool(receipt and receipt["photo_verified"])).lower())
        if status!="confirmed": break
    return 3 if s["pending"] else 0

if __name__=="__main__":
    parser=argparse.ArgumentParser(); parser.add_argument("--dry-run",action="store_true")
    try: raise SystemExit(main(parser.parse_args().dry_run))
    except Exception as exc:
        print("curve_error="+type(exc).__name__)
        raise SystemExit(2)
