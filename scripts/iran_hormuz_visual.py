"""Visual report for this watcher only; existing event gates are untouched."""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, math, os, pathlib, re, subprocess
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from zoneinfo import ZoneInfo
import requests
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
    return out

def collect(now):
    tasks=[("EIA 현물",app.EIA_REFINING_WEEKLY_URL,spot),("EIA 재고",app.EIA_STOCKS_URL,stocks),("EIA 가동률",UTIL,utilization)]
    def fetch(task):
        k,u,p=task
        try: return p(app.fetch_bytes(u,timeout=10,attempts=1).decode("utf-8",errors="replace"),now),k+" 확인"
        except Exception as exc: return [],k+" 미확인("+type(exc).__name__+")"
    out=[];status=[]
    with ThreadPoolExecutor(max_workers=3) as ex:
        for v,s in ex.map(fetch,tasks): out.extend(v);status.append(s)
    return out,status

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

def make_pages(title,text,items,status,outdir=OUT):
    outdir.mkdir(parents=True,exist_ok=True)
    for old in outdir.glob(PREFIX+"_*.png"): old.unlink()
    caps=captions(text);n=max(len(caps),(len(items)+2)//3,1)
    if n>10: raise ValueError("album size")
    pages=[];manifest=[]
    for i in range(n):
        chart=items[i*3:(i+1)*3];cap=caps[i] if i<len(caps) else "보충 지표 · 별도 신규 경보 아님"
        d0=ImageDraw.Draw(Image.new("RGB",(1080,10)))
        heading=wrap(title,font(40,True),d0);body=wrap(plain(cap),font(28),d0)
        notes=wrap(" / ".join(status),font(24),d0) if i==0 else []
        empty=not chart and i==0 and not items
        h=200+52*len(heading)+250*len(chart)+42*len(body)+36*len(notes)+(90 if empty else 0)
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
            dec=3 if s["unit"]=="달러/갤런" else 2
            d.rounded_rectangle((40,y,1040,y+232),16,fill="white")
            d.text((62,y+12),s["label"]+" ("+s["unit"]+")",font=font(28,True),fill="#152c40")
            d.text((62,y+54),f"{v[-2]:,.{dec}f} → {v[-1]:,.{dec}f}",font=font(35,True),fill="#142b42")
            d.text((1020,y+54),f"{delta:+,.{dec}f}",font=font(32,True),fill=color,anchor="ra")
            lo=min(v);span=max(max(v)-lo,abs(max(v))*.003,1e-9)
            pts=[(80+920*j/(len(v)-1),y+177-65*(z-lo)/span) for j,z in enumerate(v)]
            d.line((80,y+182,1000,y+182),fill="#d6dee5",width=2);d.line(pts,fill=color,width=6)
            for x,z in pts: d.ellipse((x-5,z-5,x+5,z+5),fill=color)
            d.text((60,y+186),ds[0],font=font(21),fill="#435669")
            d.text((1020,y+186),ds[-1],font=font(21),fill="#435669",anchor="ra")
            d.text((540,y+216),s["source"],font=font(18),fill="#52677c",anchor="mm")
            y+=250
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
    if sum(len(p["series"]) for p in manifest)!=len(items): raise ValueError("chart coverage")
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

def receipts(result,n,cid):
    rows=result if isinstance(result,list) else [result]
    if len(rows)!=n: raise RuntimeError("receipt count mismatch")
    ids=[]
    for row in rows:
        if not isinstance(row,dict) or str((row.get("chat") or {}).get("id"))!=str(cid) or not isinstance(row.get("message_id"),int): raise RuntimeError("receipt destination mismatch")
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
        ids=receipts(result,len(pages),cid)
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
        s,z=collect(app.now_utc())
        if not s: raise RuntimeError("no verified live data")
        make_pages("실제 원자료 검증","<b>미전송 검증</b>\n신규 발송 조건은 변경하지 않았습니다.",s,z);return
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
    items=event_series(meta);extra,status=collect(app.now_utc())
    labels={x["label"] for x in items};items.extend(x for x in extra if x["label"] not in labels)
    make_pages(title,text,items,status)
if __name__=="__main__": main()
