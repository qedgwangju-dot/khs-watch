"""Visual report for this watcher only; existing event gates are untouched."""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, math, os, pathlib, re, subprocess
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from zoneinfo import ZoneInfo
import requests
import urllib.parse
from PIL import Image, ImageDraw, ImageFont
from scripts import iran_hormuz_market_turn_alert as app
from scripts.iran_hormuz_telegram_format import render_telegram_html, telegram_visible_length

OUT=pathlib.Path("out")
PREFIX="iran_hormuz_visual"
JOURNAL=pathlib.Path("data/iran_hormuz_visual_delivery_journal.json")
UTIL="https://www.eia.gov/dnav/pet/PET_SUM_SNDW_A_%28NA%29_YUP_PCT_W.htm"
FONT="/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
BOLD="/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
KST=ZoneInfo("Asia/Seoul")

def series(label,unit,dates,values,source):
    d=list(dates); v=[float(x) for x in values]
    if len(d)!=len(v) or len(v)<2 or not all(math.isfinite(x) for x in v): raise ValueError("series")
    return dict(label=label,unit=unit,dates=d,values=v,source=source)

def weekly_dates(t,anchor,now):
    if anchor not in t: raise ValueError("table missing")
    ds=[dt.datetime.strptime(x,"%m/%d/%y").date() for x in re.findall(r"(?<!\d)\d{2}/\d{2}/\d{2}(?!\d)",t.split(anchor,1)[0])]
    if len(ds)!=6 or any((b-a).days!=7 for a,b in zip(ds,ds[1:])): raise ValueError("date columns")
    if not 0<=(now.date()-ds[-1]).days<=14: raise ValueError("stale data")
    return [d.isoformat() for d in ds]

def spot(raw,now):
    t=app._visible_text(raw);d=weekly_dates(t,"WTI - Cushing, Oklahoma",now)
    row=lambda s,a,b: app._eia_weekly_table_values(s,a,b,len(d))
    w=row(t,"WTI - Cushing, Oklahoma","Brent - Europe")
    g=row(t.split("Conventional Gasoline",1)[1].split("RBOB Regular Gasoline",1)[0],"New York Harbor, Regular","U.S. Gulf Coast, Regular")
    z=row(t.split("Ultra-Low-Sulfur No. 2 Diesel Fuel",1)[1].split("Kerosene-Type Jet Fuel",1)[0],"New York Harbor","U.S. Gulf Coast")
    j=row(t.split("Kerosene-Type Jet Fuel",1)[1],"U.S. Gulf Coast","Propane")
    if not all(.25<=v<=20 for v in j): raise ValueError("jet unit")
    m=[app._eia_refining_spread(*x) for x in zip(w,g,z)]
    return [series(k,u,d,v,"EIA 주간 현물"+(" 자체 계산" if k.startswith("현물 3") else "")) for k,u,v in [
        ("뉴욕항 휘발유 현물","달러/갤런",g),("뉴욕항 초저유황경유 현물","달러/갤런",z),("미 걸프 연안 항공유","달러/갤런",j),
        ("현물 3:2:1 유사 정제마진","달러/배럴",m),("WTI 원유 현물","달러/배럴",w)]]


HISTORY_SPECS=[
 ("WTI 원유 현물","달러/배럴","RWTC","Cushing, OK WTI Spot Price",15,350),
 ("뉴욕항 휘발유 현물","달러/갤런","EER_EPMRU_PF4_Y35NY_DPG","New York Harbor Conventional Gasoline Regular Spot Price",.25,20),
 ("뉴욕항 초저유황경유 현물","달러/갤런","EER_EPD2DXL0_PF4_Y35NY_DPG","New York Harbor Ultra-Low Sulfur No 2 Diesel Spot Price",.25,20),
 ("미 걸프 연안 항공유","달러/갤런","EER_EPJK_PF4_RGC_DPG","U.S. Gulf Coast Kerosene-Type Jet Fuel Spot Price",.25,20),
]
def history_weekly(raw,spec,now):
    label,unit,_,marker,low,high=spec
    t=app._visible_text(raw)
    norm=lambda s: re.sub(r"[^a-z0-9]","",s.lower())
    if "weekly" not in t.lower() or norm(marker) not in norm(t): raise ValueError("history identity")
    unit_marker="Dollars per Barrel" if unit=="달러/배럴" else "Dollars per Gallon"
    if norm(unit_marker) not in norm(t): raise ValueError("history unit")
    mon=r"(?<!\d)(20\d{2})[- ](Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)(?=\s)"
    hits=list(re.finditer(mon,t,re.I)); data={}
    for i,hit in enumerate(hits):
        y=int(hit.group(1));m=dt.datetime.strptime(hit.group(2).title(),"%b").month
        end=hits[i+1].start() if i+1<len(hits) else len(t)
        block=t[hit.end():end].split("Release Date:",1)[0]
        for a,b,rawv in re.findall(r"(?<!\d)(\d{2})/(\d{2})\s+(\d+(?:\.\d+)?)(?![\d/])",block):
            if int(a)!=m: continue
            d=dt.date(y,m,int(b));value=float(rawv)
            if d>now.date() or not low<=value<=high: continue
            if d in data and data[d]!=value: raise ValueError("history conflict")
            data[d]=value
    dates=sorted(data)
    if len(dates)<2 or not 0<=(now.date()-dates[-1]).days<=14: raise ValueError("history stale or empty")
    # Do not interpolate missing weeks; only use the most recent consecutive observations.
    tail=[dates[-1]]
    for d in reversed(dates[:-1]):
        if (tail[-1]-d).days!=7: break
        tail.append(d)
        if len(tail)==6: break
    tail.reverse()
    if len(tail)<2: raise ValueError("history previous week missing")
    return series(label,unit,[x.isoformat() for x in tail],[data[x] for x in tail],"EIA 개별 주간 공식 원표")

def history_prices(now):
    def get(spec):
        url="https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?f=W&n=PET&s="+spec[2]
        try:
            raw=app.fetch_bytes(url,timeout=12,attempts=1).decode("utf-8",errors="replace")
            return history_weekly(raw,spec,now),spec[0]+" 확인"
        except Exception as exc: return None,spec[0]+" 미확인("+type(exc).__name__+": "+str(exc)[:100]+")"
    out=[];notes=[]
    with ThreadPoolExecutor(max_workers=4) as ex:
        for row,stat in ex.map(get,HISTORY_SPECS):
            if row: out.append(row)
            notes.append(stat)
    lookup={x["label"]:x for x in out}
    wanted=[HISTORY_SPECS[i][0] for i in (0,1,2)]
    if all(k in lookup for k in wanted):
        maps=[dict(zip(lookup[k]["dates"],lookup[k]["values"])) for k in wanted]
        days=sorted(set(maps[0])&set(maps[1])&set(maps[2]))
        if len(days)>=2 and all(m["dates"][-1]==days[-1] for m in [lookup[k] for k in wanted]) and all((dt.date.fromisoformat(b)-dt.date.fromisoformat(a)).days==7 for a,b in zip(days,days[1:])):
            out.append(series("현물 3:2:1 유사 정제마진","달러/배럴",days,[app._eia_refining_spread(*(m[d] for m in maps)) for d in days],"EIA 동일주 WTI·휘발유·경유 자체 계산"))
    return out,notes

def stocks(raw,now):
    t=app._visible_text(raw);d=weekly_dates(t,"Total Crude Oil and Petroleum Products (Incl. SPR)",now)
    c=app._eia_stock_row(t,"Commercial Crude Oil (Excl. Lease Stock)");s=app._eia_stock_row(t,"SPR")
    a=app._eia_stock_row(t,"Crude Oil (Including SPR)")
    if any(abs(x+y-z)>1 for x,y,z in zip(c,s,a)): raise ValueError("stock sum")
    g=app._eia_stock_row(t,"Total Motor Gasoline");z=app._eia_stock_row(t,"Distillate Fuel Oil")
    return [series(k,"백만 배럴",d,[x/1000 for x in v],"EIA 주간 재고") for k,v in [("상업용 원유 재고",c),("휘발유 재고",g),("중간유분 재고",z),("전략비축유",s)]]

def utilization(raw,now):
    t=app._visible_text(raw);d=weekly_dates(t,"PADD 1",now)
    m=re.search(r"(?<!\S)U\.S\.\s+((?:\d{1,3}\.\d\s+){5}\d{1,3}\.\d)(?=\s|$)",t)
    if not m: raise ValueError("util row")
    v=[float(x) for x in m.group(1).split()]
    if not all(0<x<=110 for x in v): raise ValueError("util range")
    return [series("미국 정유공장 가동률","%",d,v,"EIA 주간 가동률")]

def from_quote(q,label=None):
    p=float(q["previous_close"]);v=float(q["price"])
    if not p or not math.isclose(v-p,float(q["change"]),rel_tol=1e-6,abs_tol=1e-7): raise ValueError("quote mismatch")
    return series(label or q["label"],q["unit"],["직전 종가",str(q["timestamp_utc"])[:16]+" UTC"],[p,v],"Yahoo 동일 제공자 두 경로 대조")

def event_series(meta):
    out=[]
    for q in (meta.get("market") or {}).values():
        if isinstance(q,dict):
            try: out.append(from_quote(q))
            except (KeyError,ValueError,TypeError): pass
    rows=[]
    for n in meta.get("news") or []:
        try: rows.append(app.NewsItem(**n))
        except (TypeError,ValueError): pass
    a=app._eia_stock_metrics(rows)
    if a:
        d=[(dt.date.fromisoformat(a["week"])-dt.timedelta(days=7)).isoformat(),a["week"]]
        for k,x,z in [("상업용 원유 재고","commercial","c_delta"),("휘발유 재고","gasoline","g_delta"),("중간유분 재고","distillate","d_delta"),("전략비축유","spr","spr_delta")]:
            out.append(series(k,"백만 배럴",d,[(a[x]-a[z])/1000,a[x]/1000],"경보 원자료 EIA"))
    a=app._extract_eia_refining_metrics(rows)
    if a: out.append(series("현물 3:2:1 유사 정제마진","달러/배럴",[(dt.date.fromisoformat(a["week"])-dt.timedelta(days=7)).isoformat(),a["week"]],[a["previous"],a["latest"]],"경보 원자료 EIA"))
    sig=meta.get("signal") or {}
    if all(k in sig for k in ("date","brent_usd","brent_pct","us10y_pct","us10y_bp")):
        price=float(sig["brent_usd"]);pct=float(sig["brent_pct"]);y=float(sig["us10y_pct"]);bp=float(sig["us10y_bp"])
        if price>0 and pct>-100:
            out.append(series("브렌트 선물 경보 기준","달러/배럴",["직전 거래일",sig["date"]],[price/(1+pct/100),price],"경보 수치 · 직전값 역산"))
        out.append(series("미국 국채 10년물 경보 기준","%",["직전 거래일",sig["date"]],[y-bp/100,y],"경보 수치 · 직전값 역산"))
    reports=list(meta.get("additional_broker_forecasts") or [])
    if isinstance(meta.get("broker_outlook"),dict): reports.append(meta["broker_outlook"])
    for x in reports:
        if all(k in x for k in ("brent_annual_avg_2027_usd","brent_annual_avg_2028_usd")):
            out.append(series("Bernstein 브렌트 연평균 전망","달러/배럴",["2027년 전망","2028년 전망"],[x["brent_annual_avg_2027_usd"],x["brent_annual_avg_2028_usd"]],"보도 인용 전망 · 확정 실적 아님"))
    return out

def collect(now):
    tasks=[("EIA 현물",app.EIA_REFINING_WEEKLY_URL,spot),("EIA 재고",app.EIA_STOCKS_URL,stocks),("EIA 가동률",UTIL,utilization)]
    def fetch(task):
        k,u,p=task
        try: return p(app.fetch_bytes(u,timeout=10,attempts=1).decode("utf-8",errors="replace"),now),k+" 확인"
        except Exception as exc: return [],k+" 미확인("+type(exc).__name__+": "+str(exc)[:100]+")"
    out=[];status=[]
    with ThreadPoolExecutor(max_workers=3) as ex:
        for rows,note in ex.map(fetch,tasks): out.extend(rows);status.append(note)
    if not any(x["label"]=="뉴욕항 휘발유 현물" for x in out):
        alt,notes=history_prices(now)
        out=alt+out;status.extend(notes)
    return out,status


def korea_daily_rows(payload,now):
    result=(payload.get("chart",{}).get("result") or [None])[0]
    if not result or (result.get("meta") or {}).get("exchangeTimezoneName")!="Asia/Seoul": raise ValueError("KRX timezone")
    now=now.astimezone(KST)
    limit=now.date() if (now.hour,now.minute)>=(15,40) else now.date()-dt.timedelta(days=1)
    q=(result.get("indicators") or {}).get("quote") or []
    if not q: raise ValueError("close rows")
    stamps=result.get("timestamp") or [];closes=q[0].get("close") or []
    if len(stamps)!=len(closes): raise ValueError("row alignment")
    data={}
    for stamp,close in zip(stamps,closes):
        if stamp is None or close is None: continue
        d=dt.datetime.fromtimestamp(float(stamp),dt.timezone.utc).astimezone(KST).date();p=float(close)
        if d>limit or d.weekday()>=5 or not math.isfinite(p) or p<=0: continue
        if d in data and data[d]!=p: raise ValueError("duplicate daily close")
        data[d]=p
    days=sorted(data)
    if len(days)<2 or not 0<=(now.date()-days[-1]).days<=5: raise ValueError("stale KRX close")
    return [d.isoformat() for d in days[-2:]],[data[d] for d in days[-2:]]

def korea_daily_verified(symbol,now):
    params=urllib.parse.urlencode({"interval":"1d","range":"10d","includePrePost":"false"})
    rows=[]
    for host in app.YAHOO_BASES:
        url=f"{host}/{urllib.parse.quote(symbol,safe='')}?{params}"
        rows.append(korea_daily_rows(json.loads(app.fetch_bytes(url,timeout=8,attempts=1).decode("utf-8")),now))
    if len(rows)!=2 or rows[0][0]!=rows[1][0] or any(abs(x/y-1)>.002 for x,y in zip(rows[0][1],rows[1][1])): raise ValueError("daily dual-path mismatch")
    return rows[0]

def market_context(now):
    # Supplemental market observations only: no new eligibility, no claim of
    # exchange confirmation from two Yahoo URLs operated by the same vendor.
    specs=[("RB=F","휘발유 선물 연속물(RB)","달러/갤런"),("HO=F","초저유황경유 선물 연속물(HO)","달러/갤런"),
           ("KRW=X","원·달러","원/달러"),("^KS11","코스피","지수"),("003490.KS","대한항공","원"),
           ("000120.KS","CJ대한통운","원"),("010950.KS","S-OIL","원")]
    def get(s):
        try:
            q=app.fetch_quote(app.SymbolSpec(*s))
            age=(now.timestamp()-q.timestamp_epoch)/3600
            if not 0<=age<=96: raise ValueError("stale quote")
            return s[0],q
        except Exception: return s[0],None
    with ThreadPoolExecutor(max_workers=3) as ex: quotes=dict(ex.map(get,specs[:3]))
    out=[];notes=[]
    for sym,lab,_ in specs[:3]:
        q=quotes[sym]
        if q is None: notes.append(lab+" 미확인");continue
        from dataclasses import asdict
        out.append(from_quote(asdict(q),lab))
        notes.append(lab+" 시장 참고")
    def daily(s):
        try: return s[0],korea_daily_verified(s[0],now)
        except Exception as exc: return s[0],None
    with ThreadPoolExecutor(max_workers=4) as ex: daily_rows=dict(ex.map(daily,specs[3:]))
    idx=daily_rows["^KS11"]
    for sym,lab,_ in specs[4:]:
        q=daily_rows[sym]
        if idx is None or q is None: notes.append(lab+" 종가 상대수익률 미확인");continue
        if q[0]!=idx[0]: notes.append(lab+" 비교 거래일 불일치");continue
        idx_return=(idx[1][-1]/idx[1][-2]-1)*100;q_return=(q[1][-1]/q[1][-2]-1)*100
        a=series(lab+" / 코스피 일간 수익률 비교","%",["코스피",lab],[idx_return,q_return],"Yahoo 동일 제공자 종가 · "+q[0][-1]+" · 차이 %p")
        a["comparison"]=True;out.append(a)
    return out,notes

class Plain(HTMLParser):
    def __init__(self): super().__init__(convert_charrefs=True); self.parts=[]
    def handle_data(self,s): self.parts.append(s)
def plain(s):
    p=Plain();p.feed(s);p.close();return "".join(p.parts)
def length(s): return len(plain(s).encode("utf-16-le"))//2
def captions(s):
    out=[];acc=""
    for line in s.splitlines():
        if length(line)>950: raise ValueError("caption line too long")
        candidate=(acc+"\n"+line) if acc else line
        if length(candidate)>950: out.append(acc);acc=line
        else: acc=candidate
    if acc: out.append(acc)
    if not out or len(out)>10: raise ValueError("caption count")
    return out

def font(n,b=False): return ImageFont.truetype(BOLD if b else FONT,n,index=1)
def wrap(s,f,d):
    out=[]
    for p in s.splitlines():
        line=""
        for c in p:
            if line and d.textlength(line+c,font=f)>984: out.append(line);line=c
            else: line+=c
        out.append(line)
    return out


def apply_krw_reference(items):
    fx=next((s for s in items if s["label"]=="원·달러" and s["unit"]=="원/달러"),None)
    if not fx or not 500<=fx["values"][-1]<=3000: return
    rate=fx["values"][-1]
    for s in items:
        if s["unit"] in ("달러/갤런","달러/배럴"):
            s["reference_krw"]={"rate":rate,"date":fx["dates"][-1],"previous":s["values"][-2]*rate,"latest":s["values"][-1]*rate,"basis":"same observed exchange rate; not domestic transaction price"}


SPR_HISTORY_URL = "https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?f=W&n=PET&s=WCSSTUS1"


def spr_history(raw, now, metrics):
    """Official weekly stocks, thousand barrels; compare exactly to alert inputs."""
    t = app._visible_text(raw)
    if not re.search(r"Weekly U\.S\. Ending Stocks of Crude Oil in SPR\s*\(Thousand Barrels\)", t, re.I):
        raise ValueError("SPR history identity/unit")
    hits = list(re.finditer(r"(?<!\d)((?:19|20)\d{2})[- ](Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)(?=\s)", t, re.I))
    data = {}
    for i,h in enumerate(hits):
        year=int(h.group(1)); month=dt.datetime.strptime(h.group(2).title(),"%b").month
        end=hits[i+1].start() if i+1<len(hits) else len(t)
        block=t[h.end():end].split("Release Date:",1)[0]
        for mm,dd,v in re.findall(r"(?<!\d)(\d{2})/(\d{2})\s+(\d{1,3}(?:,\d{3})+)(?![\d,])",block):
            if int(mm)!=month: continue
            day=dt.date(year,month,int(dd)); value=int(v.replace(",",""))
            if not 0<value<=1_000_000 or day>now.date() or day.weekday()!=4:
                raise ValueError("SPR invalid historical row")
            if day in data and data[day]!=value: raise ValueError("SPR conflicting row")
            data[day]=value
    if not data: raise ValueError("SPR missing history")
    week=dt.date.fromisoformat(str(metrics["week"]))
    if max(data)!=week: raise ValueError("SPR table/history publication mismatch")
    app._eia_weekly_release_window(t,week,now)
    if data.get(week)!=int(metrics["spr"]) or data.get(week-dt.timedelta(days=7))!=int(metrics["spr"])-int(metrics["spr_delta"]):
        raise ValueError("SPR table/history value mismatch")
    days=[week-dt.timedelta(weeks=i) for i in range(104,-1,-1)]
    if any(day not in data for day in days): raise ValueError("SPR two-year weekly history incomplete")
    vals=[data[d] for d in days]
    peak_i=max(range(len(vals)),key=lambda i: vals[i])
    draw_i=min(range(1,len(vals)),key=lambda i: vals[i]-vals[i-1])
    release=re.search(r"(?<!Next )Release Date:\s*(\d{1,2}/\d{1,2}/\d{4})",t,re.I)
    following=re.search(r"Next Release Date:\s*(\d{1,2}/\d{1,2}/\d{4})",t,re.I)
    if not release or not following: raise ValueError("SPR official publication dates missing")
    return dict(week=week.isoformat(),
        release=dt.datetime.strptime(release.group(1),"%m/%d/%Y").date().isoformat(),
        next_release=dt.datetime.strptime(following.group(1),"%m/%d/%Y").date().isoformat(),
        dates=[d.isoformat() for d in days],kbar=vals,peak_i=peak_i,draw_i=draw_i,
        record_low=(len(data)>=2100 and min(data)==dt.date(1982,8,20) and vals[-1]==min(data.values())),
        metrics=dict(metrics),source=SPR_HISTORY_URL)


def make_spr_focus(report, outdir=OUT):
    """A real 105-observation line chart plus four weekly-change bars."""
    outdir.mkdir(parents=True,exist_ok=True)
    dates=report["dates"]; vals=[x/1000 for x in report["kbar"]]
    assert len(vals)==len(dates)==105
    metrics=report["metrics"]; latest=vals[-1]; prev=vals[-2]; delta=latest-prev
    if not math.isclose(delta,metrics["spr_delta"]/1000,abs_tol=1e-8): raise ValueError("SPR chart delta")
    if any((dt.date.fromisoformat(b)-dt.date.fromisoformat(a)).days!=7 for a,b in zip(dates,dates[1:])):
        raise ValueError("SPR chart discontinuity")
    W,H=1080,2100
    im=Image.new("RGB",(W,H),"#f2f5f8");d=ImageDraw.Draw(im)
    ink="#142b42"; muted="#52677c"; down="#176b8a"; up="#b13730"; teal="#087f83"
    def text(x,y,t,n=28,b=False,c=ink,a="lt"):
        f=font(n,b); bb=d.textbbox((x,y),str(t),font=f,anchor=a)
        if bb[0]<18 or bb[2]>1062 or bb[1]<0 or bb[3]>H-8:
            raise ValueError("SPR text overflow: "+str(t)[:70])
        d.text((x,y),str(t),font=f,fill=c,anchor=a)
    def card(y,h): d.rounded_rectangle((40,y,1040,y+h),18,fill="white")
    def color(v): return down if v<0 else up if v>0 else muted
    def direction(v): return "감소" if v<0 else "증가" if v>0 else "보합"
    d.rectangle((0,0,W,12),fill=ink)
    text(48,28,"원유 공급 감시  |  EIA 공식 주간 재고",26,False,muted)
    text(48,76,"미국 전략비축유(SPR)",47,True)
    text(48,134,f"{direction(delta)}  ·  {report['week']} 주간",36,True,color(delta))
    card(196,190)
    text(64,214,"현재 재고 · 백만 배럴",27,False,muted)
    text(64,252,f"{latest:,.3f}",68,True)
    text(1016,214,"전주 대비",27,False,muted,"rt")
    text(1016,254,f"{delta:+,.3f}",56,True,color(delta),"rt")
    text(1016,326,f"{delta/prev*100:+.2f}%",32,True,color(delta),"rt")
    text(64,338,f"전주 {prev:,.3f} → 최신 {latest:,.3f}",29)
    card(408,620)
    text(64,426,"최근 2년 실제 주간 재고 추세",35,True)
    text(64,475,"단위: 백만 배럴  ·  105개 실측 관측값",25,False,muted)
    x0,x1,y0,y1=128,1004,550,916
    span=max(max(vals)-min(vals),5)
    step=10 if span<=60 else 25 if span<=140 else 50 if span<=350 else 100
    lo=math.floor((min(vals)-step*.15)/step)*step
    hi=math.ceil((max(vals)+step*.15)/step)*step
    if hi<=lo: raise ValueError("SPR axis")
    def xp(i): return x0+(x1-x0)*i/(len(vals)-1)
    def yp(v): return y1-(y1-y0)*(v-lo)/(hi-lo)
    for tick in range(int(lo),int(hi)+1,step):
        y=yp(tick);d.line((x0,y,x1,y),fill="#d9e2ea",width=2)
        text(x0-12,y-12,f"{tick:,}",22,False,muted,"rt")
    pts=[(xp(i),yp(v)) for i,v in enumerate(vals)]
    d.polygon([(x0,y1),*pts,(x1,y1)],fill="#e0eef2")
    d.line(pts,fill=teal,width=6,joint="curve")
    for i in {0,report["peak_i"],len(vals)-1}:
        x,y=pts[i];d.ellipse((x-7,y-7,x+7,y+7),fill=teal,outline="white",width=2)
    for i in (0,26,52,78,104):
        x=xp(i);a="lt" if i==0 else "rt" if i==104 else "mt"
        text(x,937,dates[i][:7],22,False,muted,a)
    text(64,980,"축 범위는 실제 재고 범위에 맞춤 · 누락/보간 없음",23,False,muted)
    p=report["peak_i"]; k=report["draw_i"]
    stats=[
        ("2년 전", dates[0], vals[0], latest-vals[0]),
        ("1년 전", dates[52], vals[52], latest-vals[52]),
        ("2년 내 고점", dates[p], vals[p], latest-vals[p]),
        ("최대 주간 감소",dates[k],vals[k]-vals[k-1],None),
    ]
    for i,(label,date,value,diff) in enumerate(stats):
        x=40+(i%2)*505;y=1048+(i//2)*135
        d.rounded_rectangle((x,y,x+495,y+123),14,fill="white")
        text(x+18,y+10,label+" · "+date,23,True)
        if diff is None: text(x+18,y+49,f"{value:+,.3f}",37,True,color(value))
        else:
            text(x+18,y+47,f"{value:,.3f}",34,True)
            text(x+477,y+55,f"{diff/value*100:+.2f}%",29,True,color(diff),"rt")
            text(x+477,y+92,f"{diff:+,.3f}",24,False,color(diff),"rt")
    card(1320,365)
    text(64,1338,"같은 주간 원유·정제품 재고 변화",32,True)
    text(64,1382,"직전 → 최신 재고 (백만 배럴) · 막대는 증감량",24,False,muted)
    pairs=[("전략비축유","spr","spr_delta"),("상업용 원유","commercial","c_delta"),
           ("휘발유","gasoline","g_delta"),("중간유분","distillate","d_delta")]
    limit=max(abs(metrics[k])/1000 for _,_,k in pairs) or 1
    zero=746
    d.line((zero,1423,zero,1654),fill="#bdc9d4",width=2)
    for i,(label,key,change) in enumerate(pairs):
        y=1427+i*56; val=metrics[key]/1000; diff=metrics[change]/1000
        text(64,y,label,26,True)
        text(64,y+28,f"{val-diff:,.3f} → {val:,.3f}",21,False,muted)
        end=zero+diff/limit*120
        d.rectangle((min(zero,end),y+10,max(zero,end),y+36),fill=color(diff))
        text(1016,y+4,f"{diff:+,.3f}",30,True,color(diff),"rt")
    card(1705,283)
    text(64,1722,"그래서 무엇이 달라지나",35,True)
    if delta<0:
        lines=["비축유 감소는 비상 대응 여력 축소 신호입니다.",
               "방출 종료·재비축은 유가 상승 요인이 될 수 있습니다.",
               "생산 증가·수요 둔화 시 반등이 제한될 수 있습니다.",
               "유가 상승 시 한국 수입비·항공/운송비·물가 부담 확대."]
    elif delta>0:
        lines=["비축유 증가로 비상 대응 여력이 개선될 수 있습니다.",
               "재고 순증가는 총매입량 또는 총반환량과 다릅니다.",
               "원유 구매 수요·생산·수입·상업재고를 함께 확인합니다.",
               "실제 유가 방향에 따라 한국 수입비와 물가가 달라집니다."]
    else:
        lines=["비축유 보합은 실제 방출·반환 중단의 증거가 아닙니다.",
               "상업용 원유·제품 재고 변화와 분리해 확인합니다.",
               "공급·수요·정제마진이 실제 유가와 산업 이익을 결정합니다.",
               "다음 주 공식 재고·미국 에너지부 방출/반환량을 확인합니다."]
    for i,line in enumerate(lines): text(64,1780+i*43,"• "+line,26)
    text(64,2004,f"EIA 발표 {report['release']}  |  다음 발표 {report['next_release']}",25,True)
    text(64,2044,"출처: EIA WCSSTUS1 주간 공식표 · 시장 가격은 별도 지표",22,False,muted)
    path=outdir/(PREFIX+"_spr.png");im.save(path,optimize=True)
    with Image.open(path) as ck:
        if ck.format!="PNG" or ck.size!=(W,H): raise ValueError("SPR PNG geometry")
        ck.verify()
    if path.stat().st_size>9_000_000: raise ValueError("SPR PNG size")
    cap=(f"<b>미국 전략비축유(SPR) {direction(delta)}</b>\n"
         f"기준 {report['week']} · EIA 발표 {report['release']}\n"
         f"전주 {prev:.3f} → {latest:.3f}백만 배럴 ({delta:+.3f}, {delta/prev*100:+.2f}%)\n"
         f"2년 전 {vals[0]:.3f} → {latest:.3f} ({latest-vals[0]:+.3f}, {(latest/vals[0]-1)*100:+.2f}%)\n"
         f"1년 전 {vals[52]:.3f} · 2년 고점 {vals[p]:.3f}({dates[p]})\n"
         f"최대 주간 감소 {vals[k]-vals[k-1]:+.3f}({dates[k]})\n"
         +("EIA 주간 공개 기록 최저 수준.\n" if report["record_low"] else "")
         +"재고 순증감은 총방출/반환량과 구분. 방출 종료·재비축은 조건부 유가 상승 요인.\n"
         f"다음 공식 발표 {report['next_release']} · "
         f'<a href="{SPR_HISTORY_URL}">EIA 2년 추세</a> · <a href="{app.EIA_STOCKS_URL}">주간 재고 원표</a>')
    if length(cap)>950: raise ValueError("SPR caption limit")
    entry=dict(file=path.name,series=[series("전략비축유","백만 배럴",dates,vals,"EIA WCSSTUS1 공식 주간 원표")],
               spr_details=report,caption=cap,width=W,height=H,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    print(f"spr_visual_quality_verified=true observations={len(vals)} comparison_bars=4 week={report['week']} "
          f"latest_kbar={report['kbar'][-1]} previous_kbar={report['kbar'][-2]} png_sha256={entry['sha256']}",flush=True)
    return entry



def make_lpg_focus(report,outdir=OUT):
    """Price-event-first, real monthly observations, two line series and bars."""
    dates=list(report["months"]);p=list(report["propane"]);b=list(report["butane"])
    if len(dates)!=len(p) or len(p)!=len(b) or len(p)<2 or len(p)>13 or any(
        app._lpg_month_shift(x,1)!=y for x,y in zip(dates,dates[1:])):
        raise ValueError("LPG chart month alignment")
    if dates[-1]!=report["month"] or any(not math.isfinite(x) or x<=0 for x in p+b):
        raise ValueError("LPG chart data")
    direction,streak=app._lpg_direction(report);fx=report.get("fx")
    W,H=1080,1770
    im=Image.new("RGB",(W,H),"#f1f5f9");d=ImageDraw.Draw(im)
    ink="#142b42"; muted="#52677c"; blue="#167b99"; orange="#c37622"; red="#b13730";green="#167563"
    def t(x,y,s,n=28,bold=False,c=ink,anchor="lt"):
        f=font(n,bold);bbox=d.textbbox((x,y),str(s),font=f,anchor=anchor)
        if bbox[0]<18 or bbox[2]>W-18 or bbox[1]<0 or bbox[3]>H-8:
            raise ValueError("LPG text overflow: "+str(s)[:80])
        d.text((x,y),str(s),font=f,fill=c,anchor=anchor)
    def card(y,h):d.rounded_rectangle((36,y,W-36,y+h),18,fill="white")
    def c(v):return green if v<0 else red if v>0 else muted
    d.rectangle((0,0,W,12),fill=ink)
    t(48,28,"원유·정제품 감시  |  LPG 월별 기준가격",26,False,muted)
    t(48,72,"사우디 아람코 LPG 계약가격",43,True)
    t(48,133,f"{report['month']} 선적분  ·  {direction}"+(" · 정정" if report.get("revision") else ""),34,True)
    for i,(label,values) in enumerate((("프로판",p),("부탄",b))):
        x=36+510*i;prev,now=values[-2:];delta=now-prev
        d.rounded_rectangle((x,190,x+498,390),18,fill="white")
        t(x+20,210,label+" · 달러/톤",27,True)
        t(x+20,251,f"{prev:,.0f} → {now:,.0f}",47,True)
        t(x+20,320,f"{delta:+,.0f} ({delta/prev*100:+.2f}%)",36,True,c(delta))
        if fx:t(x+20,361,f"약 {now*fx['rate']:,.0f}원/톤",23,False,muted)
    card(415,560)
    t(60,435,f"실제 월별 가격 추세  ·  {len(dates)}개월",35,True)
    t(60,486,"FOB 라스타누라 · 미터톤당 달러",25,False,muted)
    t(690,489,"● 프로판",25,True,blue);t(840,489,"● 부탄",25,True,orange)
    low=min(p+b);high=max(p+b);span=max(high-low,5)
    step=25 if span<100 else 50 if span<350 else 100 if span<700 else 250
    lo=math.floor((low-step*.1)/step)*step;hi=math.ceil((high+step*.1)/step)*step
    x0,x1,y0,y1=132,1000,560,860
    def xx(i):return x0+(x1-x0)*i/(len(dates)-1)
    def yy(v):return y1-(y1-y0)*(v-lo)/(hi-lo)
    for value in range(int(lo),int(hi)+1,step):
        y=yy(value);d.line((x0,y,x1,y),fill="#dce4ed",width=2)
        t(x0-13,y-11,str(value),22,False,muted,"rt")
    for vals,col in ((p,blue),(b,orange)):
        points=[(xx(i),yy(v)) for i,v in enumerate(vals)]
        d.line(points,fill=col,width=5,joint="curve")
        for x,y in points:d.ellipse((x-5,y-5,x+5,y+5),fill=col)
    ticks=sorted(set([0,len(dates)//2,len(dates)-1]+([3,9] if len(dates)>=12 else [])))
    for i in ticks:t(xx(i),879,dates[i],22,False,muted,"lt" if i==0 else "rt" if i==len(dates)-1 else "mt")
    t(60,935,"실제 공개 월별 기준가격표 · 누락값 보간 없음",24,False,muted)
    card(1000,223)
    t(60,1018,"전월 대비 변화폭",33,True)
    ds=[p[-1]-p[-2],b[-1]-b[-2]];scale=max(abs(x) for x in ds) or 1
    zero=640;d.line((zero,1073,zero,1193),fill="#bbc7d2",width=2)
    for i,(name,v) in enumerate(zip(("프로판","부탄"),ds)):
        y=1080+i*58;t(60,y,name,27,True)
        end=zero+v/scale*215
        d.rectangle((min(zero,end),y+4,max(zero,end),y+32),fill=c(v))
        t(1014,y,f"{v:+,.0f}달러/톤",29,True,c(v),"rt")
    card(1248,355)
    t(60,1267,"핵심 의미 · 다음 확인",35,True)
    summary=[]
    if direction=="동반 인하" and streak:summary.append(f"직전 {streak}개월 동반 인상 종료.")
    summary.append("LPG 구매 원가 부담 완화 가능." if direction=="동반 인하" else "LPG 구매 원가 부담 확대 가능." if direction=="동반 인상" else "품목별 구매 비용을 별도 판단.")
    summary.extend(["한국: LPG 수입·프로판 원료 업체 비용에 영향.",
                    "판매가·운임·환율에 따라 실제 이익은 달라짐.",
                    "LNG·원유 동반 하락 또는 공급 정상화 의미 아님.",
                    "다음 확인: 새 계약월 가격·실제 선적·현물·마진."])
    for i,line in enumerate(summary):t(62,1328+i*42,"• "+line,27)
    t(48,1625,f"자료 갱신 {report['published']}  |  회사 원문 직접 확인 전",25,True)
    t(48,1668,"ChemPortal 가격표 · 별도 공개자료 대조",25,False,muted)
    t(48,1708,(f"원화: ECB {fx['rate']:,.2f}원/달러 ({fx['date']})" if fx else "원화: 독립 환율 검증값 부재 시 생략"),24,False,muted)
    outdir.mkdir(parents=True,exist_ok=True)
    path=outdir/(PREFIX+"_lpg.png");im.save(path,optimize=True)
    with Image.open(path) as ck:
        if ck.format!="PNG" or ck.size!=(W,H):raise ValueError("LPG PNG size")
        ck.verify()
    if path.stat().st_size>9_000_000:raise ValueError("LPG PNG file size")
    cap=(f"<b>사우디 LPG {report['month']} {direction}</b>\n"
         f"프로판 {p[-2]:g} → {p[-1]:g}달러/톤 ({(p[-1]/p[-2]-1)*100:+.2f}%)\n"
         f"부탄 {b[-2]:g} → {b[-1]:g}달러/톤 ({(b[-1]/b[-2]-1)*100:+.2f}%)\n"
         "회사 성명 원본 미확보 · 공개 기준가격 교차대조\n"
         + " · ".join(f'<a href="{app.html.escape(x["url"],quote=True)}">{app.html.escape(x["label"])}</a>' for x in report["sources"][:3]))
    if length(cap)>950:raise ValueError("LPG caption")
    charts=[series("프로판 CP","달러/톤",dates,p,"ChemPortal 월별 CP 공개표"),
            series("부탄 CP","달러/톤",dates,b,"ChemPortal 월별 CP 공개표")]
    entry={"file":path.name,"series":charts,"lpg_details":report,"caption":cap,"width":W,"height":H,
           "sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
    print(f"lpg_visual_quality_verified=true months={len(dates)} series=2 comparison_bars=2 month={report['month']} png_sha256={entry['sha256']}",flush=True)
    return entry


def make_pages(title,text,items,status,outdir=OUT,max_core=10):
    apply_krw_reference(items)
    outdir.mkdir(parents=True,exist_ok=True)
    for old in outdir.glob(PREFIX+"_*.png"): old.unlink()
    caps=captions(text);budget=max(max_core,len(caps));chunk=max(3,math.ceil(len(items)/budget));n=max(len(caps),math.ceil(len(items)/chunk),1)
    if n>10: raise ValueError("album size")
    pages=[];manifest=[]
    for i in range(n):
        start=i*len(items)//n; end=(i+1)*len(items)//n
        chart=items[start:end]
        if items and not chart:
            chart=[{**items[0],"label":"참고 재표시 · "+items[0]["label"],"reference_repeat":True}]
        cap=caps[i] if i<len(caps) else "보충 지표 · 별도 신규 경보 아님"
        d0=ImageDraw.Draw(Image.new("RGB",(1080,10)))
        heading=wrap(title,font(40,True),d0);body=wrap(plain(cap),font(28),d0)
        notes=wrap(" / ".join(status),font(24),d0) if i==0 else []
        empty=not chart and i==0 and not items
        h=200+52*len(heading)+280*len(chart)+42*len(body)+36*len(notes)+(90 if empty else 0)
        if h>7000: raise ValueError("page height")
        im=Image.new("RGB",(1080,h),"#f2f5f8");d=ImageDraw.Draw(im)
        d.rectangle((0,0,1080,12),fill="#203b53");y=32
        d.text((48,y),"이란·호르무즈 | 데이터 보고서",font=font(28),fill="#506477");y+=48
        for line in heading: d.text((48,y),line,font=font(40,True),fill="#142b42");y+=52
        if empty:
            d.text((48,y),"비교 수치 미확인 · 원문 사건 단계만 표시",font=font(30,True),fill="#52677c");y+=90
        for s in chart:
            v=s["values"];ds=s["dates"];delta=v[-1]-v[-2]
            color="#b13730" if delta>0 else "#176b8a" if delta<0 else "#596575"
            dec=4 if "선물 연속물" in s["label"] else 3 if s["unit"] in ("달러/갤런","백만 배럴") else 2
            d.rounded_rectangle((40,y,1040,y+262),16,fill="white")
            d.text((62,y+12),s["label"]+" ("+s["unit"]+")",font=font(28,True),fill="#152c40")
            d.text((62,y+54),f"{v[-2]:,.{dec}f} "+(" / " if s.get("comparison") else "→ ")+f"{v[-1]:,.{dec}f}",font=font(35,True),fill="#142b42")
            d.text((1020,y+54),f"{delta:+,.{dec}f}"+(" %p" if s["unit"]=="%" else ""),font=font(32,True),fill=color,anchor="ra")
            lo=min(v);span=max(max(v)-lo,abs(max(v))*.003,1e-9)
            pts=[(80+920*j/(len(v)-1),y+177-48*(z-lo)/span) for j,z in enumerate(v)]
            d.line((80,y+182,1000,y+182),fill="#d6dee5",width=2)
            if s.get("comparison"):
                scale=max(abs(v[0]),abs(v[1]),.01);zero=y+149
                d.line((280,zero,800,zero),fill="#a0aab6",width=2)
                for x,val in zip((360,720),v):
                    z=zero-29*val/scale;d.rectangle((x-45,min(z,zero),x+45,max(z,zero)),fill="#b13730" if val>0 else "#176b8a")
            else:
                d.line(pts,fill=color,width=6)
                for x,z in pts: d.ellipse((x-5,z-5,x+5,z+5),fill=color)
            d.text((60,y+186),ds[0],font=font(21),fill="#435669")
            d.text((1020,y+186),ds[-1],font=font(21),fill="#435669",anchor="ra")
            d.text((540,y+216),s["source"],font=font(18),fill="#52677c",anchor="mm")
            if s.get("reference_krw"):
                fx=s["reference_krw"]; rate=fx["rate"]
                d.text((540,y+241),f"동일 조회환율 {rate:,.2f}원: {v[-2]*rate:,.0f} → {v[-1]*rate:,.0f}원 · 환율효과 제외",font=font(19),fill="#52677c",anchor="mm")
            if not s.get("comparison") and len(ds)>2:
                d.text((540,y+98),"직전 "+ds[-2]+" → "+ds[-1],font=font(19),fill="#52677c",anchor="ma")
            y+=280
        for line in notes: d.text((48,y),line,font=font(24),fill="#52677c");y+=36
        y+=18
        for line in body:
            if d.textlength(line,font=font(28))>984: raise ValueError("text overflow")
            d.text((48,y),line,font=font(28),fill="#22364a");y+=42
        if y+38>h: raise ValueError("layout overflow")
        d.text((1030,h-38),f"{i+1}/{n} · 원자료 기준",font=font(22),fill="#52677c",anchor="ra")
        p=outdir/f"{PREFIX}_{i+1:02d}.png";im.save(p,optimize=True)
        with Image.open(p) as ck: ck.verify()
        with Image.open(p) as ck:
            if ck.format!="PNG" or ck.width!=1080 or ck.width+ck.height>10000 or p.stat().st_size>9_000_000: raise ValueError("PNG quality")
        pages.append((p,cap));manifest.append(dict(file=p.name,series=chart,caption=cap,width=1080,height=h,sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
    if sum(not row.get("reference_repeat",False) for p in manifest for row in p["series"])!=len(items): raise ValueError("chart coverage")
    if items and any(not p["series"] for p in manifest): raise ValueError("data exists but a core page has no chart")
    (outdir/f"{PREFIX}_manifest.json").write_text(json.dumps({"pages":manifest,"sources":status},ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"visual_quality_verified=true pages={n} charts={len(items)}")
    return pages

def git(*args):
    p=subprocess.run(["git",*args],capture_output=True,text=True)
    if p.returncode: raise RuntimeError("journal git "+args[0]+" failed")
    return p.stdout.strip()
def durable(j):
    JOURNAL.parent.mkdir(parents=True,exist_ok=True);JOURNAL.write_text(json.dumps(j,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    git("config","user.name","github-actions[bot]");git("config","user.email","41898282+github-actions[bot]@users.noreply.github.com")
    git("add",str(JOURNAL));git("commit","-m","Hormuz visual delivery receipt")
    for _ in range(3):
        try: git("fetch","origin","main");git("rebase","origin/main");git("push","origin","HEAD:main");return
        except RuntimeError: subprocess.run(["git","rebase","--abort"],capture_output=True)
    raise RuntimeError("journal persistence failed")

class Rejected(RuntimeError): pass
def api(token,method,data=None,files=None):
    try:
        r=requests.post("https://api.telegram.org/bot"+token+"/"+method,data=data or {},files=files,timeout=(10,60));v=r.json()
    except Exception as exc: raise RuntimeError("Telegram response unknown: "+type(exc).__name__) from None
    if not isinstance(v,dict) or v.get("ok") is not True:
        if isinstance(v,dict) and v.get("ok") is False and 400<=r.status_code<500: raise Rejected("Telegram rejected "+str(r.status_code))
        raise RuntimeError("Telegram response unknown")
    return v.get("result")

def receipts(result,n,cid,require_photo=False):
    rows=result if isinstance(result,list) else [result]
    if len(rows)!=n: raise RuntimeError("receipt count mismatch")
    ids=[]
    for row in rows:
        if not isinstance(row,dict) or str((row.get("chat") or {}).get("id"))!=str(cid) or not isinstance(row.get("message_id"),int): raise RuntimeError("receipt destination mismatch")
        if require_photo and not row.get("photo"): raise RuntimeError("missing photo receipt")
        ids.append(row["message_id"])
    if len(set(ids))!=n or (n>1 and (not rows[0].get("media_group_id") or any(x.get("media_group_id")!=rows[0]["media_group_id"] for x in rows))): raise RuntimeError("album mismatch")
    return ids
def confirmation(record):
    app.TELEGRAM_CONFIRMED_PATH.write_text(json.dumps({"status":"confirmed","chat_id_verified":True,**record},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
def event_keys(state,pending):
    a=state.get("alerted_events") or {};b=pending.get("alerted_events") or {}
    return sorted(hashlib.sha256((k+"\0"+str(a.get(k,""))).encode()).hexdigest() for k,v in b.items() if a.get(k)!=v)

def send(meta,text,pages):
    token=os.environ.get("TELEGRAM_BOT_TOKEN","").strip()
    target=os.environ.get("TELEGRAM_PRIMARY_CHAT_ID","").strip() or os.environ.get("TELEGRAM_FALLBACK_CHAT_ID","").strip()
    if not token or not target: raise RuntimeError("route missing")
    actual=(api(token,"getMe") or {}).get("username")
    if actual!=os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"].strip(): raise RuntimeError("bot mismatch")
    chat=api(token,"getChat",{"chat_id":target}) or {};cid=chat.get("id")
    if not isinstance(cid,int) or (target.startswith("@") and str(chat.get("username","")).lower()!=target[1:].lower()) or (not target.startswith("@") and str(cid)!=target): raise RuntimeError("chat mismatch")
    if meta.get("test_mode"):
        ids=receipts(api(token,"sendMessage",{"chat_id":str(cid),"text":text,"parse_mode":"HTML","disable_web_page_preview":"true"}),1,cid)
        confirmation({"chat_id":cid,"message_id":ids[0],"bot":"@"+actual});return
    pending=json.loads(app.PENDING_STATE_PATH.read_text(encoding="utf-8"))
    if not meta.get("event_id") or meta["event_id"]!=pending.get("last_event_id"): raise RuntimeError("event metadata mismatch")
    keys=event_keys(app.load_state(),pending)
    if not keys: raise RuntimeError("no new pending state")
    j=json.loads(JOURNAL.read_text(encoding="utf-8")) if JOURNAL.exists() else {}
    old=[j.get(k,{}) for k in keys];batch=hashlib.sha256("".join(keys).encode()).hexdigest()
    if all(x.get("status")=="confirmed" and x.get("batch")==batch for x in old):
        confirmation({"receipt_digest":old[0]["digest"],"recovered":True});print("delivery_recovered=true");return
    if any(x.get("status") in ("attempting","confirmed") for x in old): raise RuntimeError("delivery_unknown or partial overlap: no blind resend")
    for k in keys: j[k]={"status":"attempting","batch":batch,"at":dt.datetime.now(KST).isoformat()}
    durable(j)
    handles=[]
    try:
        if len(pages)==1:
            p,c=pages[0];h=p.open("rb");handles.append(h)
            result=api(token,"sendPhoto",{"chat_id":str(cid),"caption":c,"parse_mode":"HTML"},{"photo":(p.name,h,"image/png")})
        else:
            media=[];files={}
            for i,(p,c) in enumerate(pages):
                k=f"img{i}";h=p.open("rb");handles.append(h);files[k]=(p.name,h,"image/png")
                media.append(dict(type="photo",media="attach://"+k,caption=c,parse_mode="HTML"))
            result=api(token,"sendMediaGroup",{"chat_id":str(cid),"media":json.dumps(media,ensure_ascii=False)},files)
        ids=receipts(result,len(pages),cid,require_photo=True)
    except Rejected:
        for k in keys: j[k]["status"]="rejected"
        durable(j);raise
    finally:
        for h in handles: h.close()
    confirmation({"bot":"@"+actual,"chat_id":cid,"message_id":ids[0],"message_ids":ids,"confirmed_at_kst":dt.datetime.now(KST).isoformat()})
    digest=hashlib.sha256(json.dumps(ids).encode()).hexdigest()
    for k in keys: j[k].update(status="confirmed",digest=digest,count=len(ids))
    durable(j);print(f"telegram_delivery_confirmed=true chat_id_verified=true message_count={len(ids)}")

def main():
    p=argparse.ArgumentParser();p.add_argument("--send",action="store_true");p.add_argument("--probe",action="store_true");a=p.parse_args()
    if a.send and (a.probe or os.getenv("TELEGRAM_DRY_RUN")=="true"): raise RuntimeError("dry-run send forbidden")
    if a.probe:
        now=app.now_utc();s,z=collect(now);extra,notes=market_context(now);s.extend(extra);z.extend(notes)
        if not any(x["source"].startswith("EIA") for x in s): raise RuntimeError("no verified live data")
        make_pages("실제 원자료 검증","<b>미전송 검증</b>\n신규 발송 조건은 변경하지 않았습니다.",s,z,max_core=7)
        from scripts import iran_hormuz_korea_context as korea
        context=json.loads(korea.CONTEXT.read_text(encoding="utf-8")) if korea.CONTEXT.exists() else korea.save_context(now)
        korea.append_pages(context);return
    if not app.BODY_PATH.exists(): return
    meta=json.loads(app.ALERT_JSON_PATH.read_text(encoding="utf-8"))
    title=app.TITLE_PATH.read_text(encoding="utf-8").strip();body=app.BODY_PATH.read_text(encoding="utf-8").strip()
    text=render_telegram_html(title,body)
    if telegram_visible_length(text)>4096: raise ValueError("existing text limit")
    if meta.get("test_mode"):
        if a.send: send(meta,text,[])
        return
    if a.send:
        m=json.loads((OUT/f"{PREFIX}_manifest.json").read_text(encoding="utf-8"))
        pages=[]
        for row in m["pages"]:
            p=OUT/row["file"]
            if hashlib.sha256(p.read_bytes()).hexdigest()!=row["sha256"]: raise ValueError("PNG changed")
            pages.append((p,row["caption"]))
        if not pages: raise RuntimeError("PNG missing")
        send(meta,text,pages);return
    now=app.now_utc();items=event_series(meta);extra,status=collect(now);context,notes=market_context(now);extra.extend(context);status.extend(notes)
    labels={x["label"] for x in items};items.extend(x for x in extra if x["label"] not in labels)
    stock=app._eia_stock_metrics([app.NewsItem(**row) for row in (meta.get("news") or []) if row.get("event_kind")=="eia_weekly_stock_balance"])
    spr=None
    if stock:
        raw=app.fetch_bytes(SPR_HISTORY_URL,timeout=15,attempts=2).decode("utf-8","replace")
        spr=spr_history(raw,now,stock)
        items=[x for x in items if x["label"]!="전략비축유"]
        status.insert(0,"EIA 전략비축유 105개 실측값과 당주 표 일치")
    lpg=meta.get("saudi_lpg_cp")
    if lpg and not items:
        items=[series("프로판 CP","달러/톤",lpg["months"],lpg["propane"],"ChemPortal 월별 CP 공개표"),
               series("부탄 CP","달러/톤",lpg["months"],lpg["butane"],"ChemPortal 월별 CP 공개표")]
    if not items and not spr:
        raise ValueError("verified comparable data unavailable; PNG delivery deferred")
    make_pages(title,text,items,status,max_core=6 if spr or lpg else 7)
    if spr:
        mpath=OUT/(PREFIX+"_manifest.json")
        manifest=json.loads(mpath.read_text(encoding="utf-8"))
        manifest["pages"].insert(0,make_spr_focus(spr))
        if len(manifest["pages"])>=10: raise ValueError("SPR album room exhausted")
        mpath.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    if lpg:
        mpath=OUT/(PREFIX+"_manifest.json")
        manifest=json.loads(mpath.read_text(encoding="utf-8"))
        manifest["pages"].insert(0,make_lpg_focus(lpg))
        if len(manifest["pages"])>=10:raise ValueError("LPG album room exhausted")
        mpath.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    from scripts import iran_hormuz_korea_context as korea
    context=json.loads(korea.CONTEXT.read_text(encoding="utf-8")) if korea.CONTEXT.exists() else korea.save_context(now)
    korea.append_pages(context)
if __name__=="__main__": main()
