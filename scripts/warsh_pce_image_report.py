#!/usr/bin/env python3
"""Image delivery for the existing Warsh BEA monthly PCE alert only.
Official release numbers, optional verified FRED history, durable receipt ledger.
No other Warsh message, schedule, token, or state is changed.
"""
import calendar
import csv
import hashlib
import html
import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo

JOURNAL = "data/warsh_pce_image_delivery_state.json"
LEGACY = "data/warsh_reaction_watch_state.json"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv"
BEA = "https://www.bea.gov"
MONTHS = "|".join(calendar.month_name[1:])
RELEASE_RE = re.compile(r"^/news/20\d{2}/personal-income-and-outlays-[a-z]+-20\d{2}/?$", re.I)
KEYS = ("headline_mom","core_mom","headline_yoy","core_yoy","dpi_pct","spend_pct")
LABELS = {"headline_mom":"종합 PCE 전월비","core_mom":"근원 PCE 전월비",
          "headline_yoy":"종합 PCE 전년비","core_yoy":"근원 PCE 전년비",
          "dpi_pct":"가처분개인소득","spend_pct":"명목 개인소비지출","real_spend":"실질 개인소비지출"}

class NotSent(RuntimeError):
    """Confirmed not sent; a subsequent scheduled run may safely retry."""

def canonical(url):
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or p.hostname not in ("www.bea.gov","bea.gov") or not RELEASE_RE.fullmatch(p.path):
        raise ValueError("unverified BEA release URL")
    return p.path.lower().rstrip("/")

def fetch(url, hosts, timeout=12):
    q = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0 (compatible; macro-monitor/1.0)"})
    with urllib.request.urlopen(q,timeout=timeout) as r:
        p=urllib.parse.urlsplit(r.geturl())
        if p.scheme!="https" or p.hostname not in hosts:
            raise RuntimeError("unexpected official source redirect")
        raw=r.read(10_000_001)
        if not raw or len(raw)>10_000_000:
            raise RuntimeError("invalid source length")
        return raw.decode("utf-8","replace"), r.geturl()

def clean(raw):
    raw=re.sub(r"(?is)<script\b[^>]*>.*?</script>|<style\b[^>]*>.*?</style>"," ",raw)
    return " ".join(html.unescape(re.sub(r"(?s)<[^>]+>"," ",raw)).replace("\xa0"," ").split())

def shift(period,n):
    y,m=map(int,period.split("-"))
    k=y*12+m-1+n
    return f"{k//12:04d}-{k%12+1:02d}"

def round1(n):
    return float(Decimal(str(n)).quantize(Decimal("0.1"),rounding=ROUND_HALF_UP))

def date_key(key):
    s=str(key).strip()
    if re.fullmatch(r"20\d{2}-\d{2}-\d{2}",s):
        return date.fromisoformat(s).isoformat()
    m=re.search(r"\b("+MONTHS+r")\s+(\d{1,2}),\s+(20\d{2})\b",s,re.I)
    if not m:
        raise ValueError("official release date missing")
    return datetime.strptime(" ".join((m[1],m[2],m[3])),"%B %d %Y").date().isoformat()

def value(match):
    if not match:
        return None
    d=match.group(1).lower()
    if "unchanged" in d:
        return 0.0
    v=float(match.group(2))
    return -v if d.startswith("decreas") else v

CHANGE=r"(increased|decreased|was unchanged)(?:\s+([0-9]+(?:\.[0-9]+)?)\s+percent)?"

def table_pairs(raw,period):
    prev=shift(period,-1)
    pmonth=calendar.month_name[int(prev[-2:])]; cmonth=calendar.month_name[int(period[-2:])]
    rowmap={"pce price index":"headline_mom",
            "pce price index excluding food and energy":"core_mom",
            "current-dollar dpi":"dpi_pct","current-dollar pce":"spend_pct",
            "real pce":"real_spend"}
    for table in re.findall(r"<table\b[^>]*>(.*?)</table>",raw,re.I|re.S):
        rows=[]
        for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>",table,re.I|re.S):
            rows.append([clean(c) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>",row,re.I|re.S)])
        if not any(len(r)>=2 and r[-2].lower().startswith(pmonth.lower()) and r[-1].lower().startswith(cmonth.lower()) for r in rows):
            continue
        pairs={}
        for r in rows:
            if len(r)<3: continue
            label=re.sub(r"\s*\d+$","",r[0].lower()).strip()
            k=rowmap.get(label)
            if k and all(re.fullmatch(r"[+\-−]?\d+(?:\.\d+)?",x) for x in r[-2:]):
                pairs[k]=tuple(float(x.replace("−","-")) for x in r[-2:])
        if {"headline_mom","core_mom"}<=pairs.keys():
            return pairs
    return {}

def parse_release(raw,url,expected_date=None):
    path=canonical(url)
    text=clean(raw)
    title=re.search(r"Personal Income and Outlays,\s*("+MONTHS+r")\s+(20\d{2})",text,re.I)
    if not title:
        raise ValueError("official BEA release title missing")
    month=title[1]; y=int(title[2]); n=datetime.strptime(month,"%B").month
    period=f"{y:04d}-{n:02d}"
    if not path.endswith("-"+month.lower()+"-"+str(y)):
        raise ValueError("BEA release period / URL mismatch")
    # The release header may contain a.m./p.m. punctuation. Prefer its dated
    # publication clause rather than the first unrelated date on a web page.
    embargo=re.search(r"(?:embargoed until release|embargoed until|for release at).{0,180}?("+MONTHS+r"\s+\d{1,2},\s+20\d{2})",text[:8000],re.I)
    if not embargo:
        raise ValueError("official BEA publication date missing")
    released=date_key(embargo[1])
    if expected_date and released!=expected_date:
        # The dated statement must match the already discovered release.
        if not re.search(r"\b"+calendar.month_name[int(expected_date[5:7])]+r"\s+0?"+str(int(expected_date[-2:]))+r",\s+"+expected_date[:4]+r"\b",text[:3000],re.I):
            raise ValueError("BEA release date mismatch")
        released=expected_date
    if released>datetime.now(ZoneInfo("America/New_York")).date().isoformat() or released[:7]<period:
        raise ValueError("future or inconsistent BEA release")
    v={}
    for axis,phrase in (("mom","From the preceding month"),("yoy","From the same month one year ago")):
        m=re.search(re.escape(phrase)+r",\s*the PCE price index for\s+"+month+r"\s+"+CHANGE,text,re.I)
        if not m:
            raise ValueError("BEA headline "+axis+" absent")
        v["headline_"+axis]=value(m)
        tail=text[m.end():m.end()+320]
        c=re.search(r"Excluding food and energy,\s*the PCE price index(?: also)?\s+"+CHANGE,tail,re.I)
        v["core_"+axis]=value(c)
    pairs=table_pairs(raw,period)
    for k in ("headline_mom","core_mom"):
        if k in pairs and abs(v[k]-pairs[k][1])>0.051:
            raise ValueError("BEA prose and table price mismatch")
    for k,label in (("dpi_pct",r"Disposable personal income\s*\(DPI\)"),("spend_pct",r"personal consumption expenditures\s*\(PCE\)")):
        if k in pairs:
            v[k]=pairs[k][1]
        else:
            m=re.search(label+r".{0,240}?\b(increased|decreased)\s+\$[\d,.]+\s+(?:billion|million|trillion)\s+\(([\d.]+)\s+percent",text,re.I)
            v[k]=value(m)
    if "real_spend" in pairs: v["real_spend"]=pairs["real_spend"][1]
    if any(v.get(k) is None or not math.isfinite(v[k]) or abs(v[k])>100 for k in KEYS):
        raise ValueError("BEA monthly key metrics incomplete")
    return {"period":period,"released":released,"url":url,"values":v,
            "previous_table":{k:p[0] for k,p in pairs.items()}}

def get_release(snap):
    # Older snapshots may carry the URL or an unrecognized date format as key.
    # Never treat that fallback as a release date; verify the official header.
    raw,url=fetch(snap["url"],{"www.bea.gov","bea.gov"})
    if canonical(url)!=canonical(snap["url"]):
        raise ValueError("BEA redirect to another month")
    return parse_release(raw,url)

def fred_history(report):
    p=report["period"]
    floor=shift(p,-24)+"-01"
    q=urllib.parse.urlencode({"id":"PCEPI,PCEPILFE","cosd":floor,"coed":p+"-01"})
    raw,_=fetch(FRED+"?"+q,{"fred.stlouisfed.org"})
    r=csv.DictReader(io.StringIO(raw))
    if not {"PCEPI","PCEPILFE"}<=set(r.fieldnames or ()):
        raise ValueError("FRED series header mismatch")
    levels={}
    for row in r:
        d=row.get("observation_date") or row.get("DATE")
        if not d or not re.fullmatch(r"\d{4}-\d{2}-01",d):
            raise ValueError("FRED nonmonthly observation")
        k=d[:7]
        if k>p: continue
        try: a,b=float(row["PCEPI"]),float(row["PCEPILFE"])
        except (ValueError,TypeError): continue
        if min(a,b)<=0 or not all(map(math.isfinite,(a,b))) or k in levels:
            raise ValueError("FRED bad or duplicate level")
        levels[k]=(a,b)
    def rate(k,n,i):
        old=shift(k,-n)
        if k not in levels or old not in levels: return None
        return round1((levels[k][i]/levels[old][i]-1)*100)
    trends=[]
    for i in range(-11,1):
        k=shift(p,i)
        row={"period":k,"headline_mom":rate(k,1,0),"core_mom":rate(k,1,1),
             "headline_yoy":rate(k,12,0),"core_yoy":rate(k,12,1)}
        trends.append(row)
    for k in ("headline_mom","core_mom","headline_yoy","core_yoy"):
        x=trends[-1][k]
        if x is None or abs(x-report["values"][k])>0.051:
            raise ValueError("FRED latest month not consistent with BEA release")
        if k in report["previous_table"] and (trends[-2][k] is None or abs(trends[-2][k]-report["previous_table"][k])>0.051):
            raise ValueError("FRED prior month not consistent with BEA revised table")
    return trends

def previous_release(report):
    p=shift(report["period"],-1); y,m=map(int,p.split("-"))
    for year in (y+(m==12),y):
        url=f"{BEA}/news/{year}/personal-income-and-outlays-{calendar.month_name[m].lower()}-{y}"
        try:
            raw,final=fetch(url,{"www.bea.gov","bea.gov"},8)
            if canonical(final)!=canonical(url): continue
            x=parse_release(raw,final)
            if x["period"]==p and x["released"]<report["released"]: return x["values"]
        except Exception: continue
    return {}

def enrich(report):
    previous=dict(report["previous_table"])
    provenance={k:"이번 BEA 발표의 전월 수정치" for k in previous}
    history=[]
    try:
        history=fred_history(report)
        for k in ("headline_mom","core_mom","headline_yoy","core_yoy"):
            if k not in previous and history[-2][k] is not None:
                previous[k]=history[-2][k];provenance[k]="동일 최신 BEA/FRED 지수"
    except Exception as e:
        print(json.dumps({"pce_history":"unverified","error":type(e).__name__}),flush=True)
    if any(k not in previous for k in KEYS):
        for k,v in previous_release(report).items():
            if k not in previous:
                previous[k]=v;provenance[k]="직전 발표 당시 수치"
    return previous,provenance,history

def direction(current,prior):
    if prior is None: return "비교 미확인",None
    d=round1(current-prior)
    return ("확대" if d>0 else "둔화" if d<0 else "보합"),d

def summary(report,previous):
    v=report["values"]; changes=[direction(v[k],previous.get(k))[1] for k in KEYS[:4]]
    if any(x is None for x in changes):
        label="월간 물가 방향 일부 확인"
    elif all(x<=0 for x in changes) and any(x<0 for x in changes):
        label="물가 상승률 둔화"
    elif all(x>=0 for x in changes) and any(x>0 for x in changes):
        label="물가 상승률 확대"
    elif not any(changes):
        label="물가 상승률 보합"
    else:
        label="물가 방향 혼재"
    text=[]
    for k in KEYS[:4]:
        tag,d=direction(v[k],previous.get(k))
        if d is not None:
            text.append(LABELS[k]+" "+tag)
    if v["headline_yoy"]>2:
        policy="종합 물가는 연준의 2% 장기 목표보다 높습니다. 금리 인하 논리를 단정하기 어렵습니다."
    else:
        policy="종합 물가는 연준의 2% 장기 목표 이하입니다. 지속성 및 고용을 함께 확인해야 합니다."
    return label," · ".join(text),policy

def dependencies():
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        subprocess.run([sys.executable,"-m","pip","install","--quiet","Pillow==11.3.0"],check=True,timeout=35)
        from PIL import Image, ImageDraw, ImageFont
    def fonts():
        try:
            paths=subprocess.check_output(["fc-list",":lang=ko","-f","%{file}\n"],text=True,timeout=6).splitlines()
            pref=[x for x in paths if any(t in x.lower() for t in ("nanum","noto","un","malgun"))]
            if not pref: return None
            normal=next((x for x in pref if "nanumgothic.ttf" in x.lower()),pref[0])
            bold=next((x for x in pref if "nanumgothicbold.ttf" in x.lower()),normal)
            ImageFont.truetype(normal,24)
            return normal,bold
        except (OSError,subprocess.SubprocessError): return None
    selected=fonts()
    if not selected:
        subprocess.run(["sudo","-n","apt-get","-qq","update"],check=True,timeout=30)
        subprocess.run(["sudo","-n","apt-get","-qq","install","-y","--no-install-recommends","fonts-nanum"],check=True,timeout=30)
        selected=fonts()
    if not selected: raise RuntimeError("Korean image font unavailable")
    return Image,ImageDraw,ImageFont,selected

def render(report,previous,provenance,history):
    Image,ImageDraw,ImageFont,(normal,bold)=dependencies()
    W,H=1200,1500
    im=Image.new("RGB",(W,H),"#eef3f9"); d=ImageDraw.Draw(im)
    navy="#173252"; muted="#5b6b80"; blue="#1673a4"; teal="#008474"; red="#b32b36"; gray="#68798a"
    def txt(x,y,s,size=30,color=navy,strong=False,anchor=None):
        f=ImageFont.truetype(bold if strong else normal,size)
        d.text((x,y),s,font=f,fill=color,anchor=anchor)
    def wrapped(x,y,s,width=1080,size=27,color=navy):
        f=ImageFont.truetype(normal,size); line=""
        for word in s.split():
            candidate=(line+" "+word).strip()
            if line and d.textlength(candidate,font=f)>width:
                txt(x,y,line,size,color);y+=size+11;line=word
            else: line=candidate
        if line: txt(x,y,line,size,color);y+=size+11
        return y
    def panel(x,y,x2,y2,fill="white"):
        d.rounded_rectangle((x,y,x2,y2),radius=19,fill=fill,outline="#dbe3ed",width=2)
    def pct(n): return f"{n:+.1f}%"
    def metric(x,y,key):
        panel(x,y,x+550,y+143)
        v=report["values"][key]; p=previous.get(key); tag,delta=direction(v,p)
        color=(red if delta is not None and delta>0 else teal if delta is not None and delta<0 else gray)
        txt(x+20,y+13,LABELS[key],26,navy,True)
        txt(x+20,y+48,pct(v),51,navy,True)
        if p is not None:
            txt(x+525,y+54,pct(p)+" → "+pct(v),26,muted,anchor="ra")
            txt(x+525,y+94,f"{tag} {delta:+.1f}%p",27,color,True,anchor="ra")
        else: txt(x+525,y+88,"전월 비교 미확인",25,gray,anchor="ra")
    d.rectangle((0,0,W,163),fill=navy)
    txt(40,20,"Warsh 반응함수 변화 감지",27,"#a9cce6",True)
    txt(40,60,"BEA PCE 개인소비지출 물가",48,"white",True)
    txt(40,123,f"기준월 {report['period']}   |   발표 {report['released']}",25,"white")
    label,details,policy=summary(report,previous)
    txt(40,184,label,34,navy,True)
    txt(1160,194,"전월 → 현재  |  변화폭",23,muted,anchor="ra")
    for i,k in enumerate(KEYS[:4]):
        metric(40+(i%2)*570,233+(i//2)*155,k)
    panel(40,550,1160,696)
    txt(63,565,"소득·소비  |  전월 대비",27,navy,True)
    entries=[("dpi_pct",380),("spend_pct",750)]
    if "real_spend" in report["values"]: entries.append(("real_spend",1100))
    for k,x in entries:
        txt(x,607,LABELS[k],24,muted,anchor="ra")
        txt(x,647,pct(report["values"][k]),34,navy,True,anchor="ra")
        if k in previous: txt(x-165,656,f"전월 {pct(previous[k])}",21,muted,anchor="ra")
    panel(40,714,1160,1084)
    txt(64,730,"물가 추세  |  최근 12개월 전년비",30,navy,True)
    if history:
        # Missing observations break line segments; never interpolate.
        x0,x1,y0,y1=117,1091,812,1010
        vv=[v for row in history for k in ("headline_yoy","core_yoy") if (v:=row.get(k)) is not None]+[2.0]
        lo=math.floor(min(vv)-.3);hi=max(lo+1,math.ceil(max(vv)+.3))
        def py(v):return y1-(v-lo)/(hi-lo)*(y1-y0)
        for t in range(lo,hi+1,max(1,math.ceil((hi-lo)/5))):
            yy=py(t); d.line((x0,yy,x1,yy),fill="#e3e9f1",width=2);txt(x0-12,yy,str(t)+"%",19,muted,anchor="rm")
        yy=py(2)
        for x in range(x0,x1,18):d.line((x,yy,min(x+10,x1),yy),fill=gray,width=2)
        for k,color in (("headline_yoy",blue),("core_yoy",teal)):
            last=None
            for i,row in enumerate(history):
                v=row.get(k); x=x0+(x1-x0)*i/(len(history)-1)
                if v is None: last=None;continue
                pt=(x,py(v))
                if last is not None:d.line((*last,*pt),fill=color,width=5)
                d.ellipse((x-4,pt[1]-4,x+4,pt[1]+4),fill=color);last=pt
            if last: d.ellipse((last[0]-7,last[1]-7,last[0]+7,last[1]+7),fill=color)
        for i in (0,3,6,9,11):
            x=x0+(x1-x0)*i/(len(history)-1)
            txt(x,1018,history[i]["period"][2:],19,muted,anchor="ma")
        txt(64,772,"● 종합 PCE",22,blue,True);txt(280,772,"● 근원 PCE",22,teal,True)
        txt(505,772,"--- 연준 2% 장기 목표",21,gray)
    else:
        txt(64,825,"장기 지수 원천 또는 발표 시점 불일치",29,muted)
        txt(64,870,"검증된 전월 비교만 표시 (미확인 구간 미보간)",26,muted)
        txt(64,935,"종합 / 근원 최신 발표치: "+pct(report["values"]["headline_yoy"])+" / "+pct(report["values"]["core_yoy"]),32,navy,True)
    panel(40,1100,1160,1396)
    txt(64,1118,"쉽게 보면  |  워시 기준",32,navy,True)
    y=wrapped(64,1167,details or "전월 비교에 필요한 자료가 일부 확인되지 않았습니다.",1060,27)
    y=wrapped(64,y+8,policy,1060,27)
    wrapped(64,y+8,"한 달치만으로 정책 전환 확정 불가. 3·6개월 연율 추세는 별도 기존 감시에서 판정.",1060,26,muted)
    notes="전월: 이번 발표 수정치 / 동일 최신 지수 우선"
    fallback=[LABELS[k] for k in KEYS if provenance.get(k)=="직전 발표 당시 수치"]
    if fallback:notes+="; "+", ".join(fallback)+"는 직전 발표 당시"
    wrapped(44,1411,notes,1110,20,muted)
    txt(44,1470,"출처: 미국 경제분석국(BEA) · FRED PCEPI/PCEPILFE (검증 시)",20,muted)
    out=io.BytesIO();im.save(out,"PNG",optimize=True);data=out.getvalue()
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data)>9_500_000:
        raise ValueError("invalid chart PNG")
    return data

def git(*args,input_text=None,env=None,timeout=12):
    p=subprocess.run(["git",*args],input=input_text,text=True,capture_output=True,env=env,timeout=timeout)
    if p.returncode: raise RuntimeError("PCE journal git "+args[0]+" failed")
    return p.stdout

def remote():
    git("fetch","--quiet","origin","main")
    head=git("rev-parse","origin/main").strip()
    if git("ls-tree",head,"--",JOURNAL).strip():
        s=json.loads(git("show",head+":"+JOURNAL))
        if not isinstance(s,dict) or s.get("version")!=1 or not all(isinstance(s.get(k),dict) for k in ("sent","pending")):
            raise RuntimeError("PCE journal invalid")
    else:
        s={"version":1,"last":None,"sent":{},"pending":{}}
    return head,s

def transaction(change):
    for _ in range(3):
        head,s=remote()
        changed,result=change(s,head)
        if not changed:return result
        raw=json.dumps(s,ensure_ascii=False,sort_keys=True,indent=2)+"\n"
        with tempfile.TemporaryDirectory() as p:
            env=dict(os.environ,GIT_INDEX_FILE=str(Path(p)/"index"))
            git("read-tree",head,env=env)
            blob=git("hash-object","-w","--stdin",input_text=raw,env=env).strip()
            git("update-index","--add","--cacheinfo","100644,"+blob+","+JOURNAL,env=env)
            tree=git("write-tree",env=env).strip()
            co=git("-c","user.name=github-actions[bot]","-c","user.email=41898282+github-actions[bot]@users.noreply.github.com",
                   "commit-tree",tree,"-p",head,"-m","Update isolated Warsh PCE image delivery journal",env=env).strip()
            try:git("push","--quiet","origin",co+":refs/heads/main",timeout=18)
            except (RuntimeError,subprocess.TimeoutExpired):continue
        _,verified=remote()
        if verified==s:return result
        raise RuntimeError("PCE journal readback mismatch")
    raise RuntimeError("PCE journal push not confirmed")

def legacy_pce(head):
    if not git("ls-tree",head,"--",LEGACY).strip():return None
    s=json.loads(git("show",head+":"+LEGACY))
    return (s.get("sources") or {}).get("pce")

def sig(report):
    payload={k:report[k] for k in ("period","released","values","previous_table")}
    return hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()

def tg(base,method,fields=None,photo=None):
    root=f"https://api.telegram.org/bot{base.TOKEN}/"
    if photo is None:
        req=urllib.request.Request(root+method,data=urllib.parse.urlencode(fields or {}).encode(),method="POST")
    else:
        boundary="pce"+uuid.uuid4().hex
        chunks=[f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k,v in fields.items()]
        chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="warsh-pce.png"\r\nContent-Type: image/png\r\n\r\n'.encode(),photo,b"\r\n",f"--{boundary}--\r\n".encode()])
        req=urllib.request.Request(root+method,data=b"".join(chunks),method="POST",headers={"Content-Type":"multipart/form-data; boundary="+boundary})
    with urllib.request.urlopen(req,timeout=18) as r:
        return json.loads(r.read())

def recipient(base):
    if not base.TOKEN or not base.CHAT_ID or not base.EXPECTED_BOT:
        raise NotSent("PCE existing Telegram route missing")
    try:
        me=tg(base,"getMe")
        if me.get("ok") is not True or str(me.get("result",{}).get("username","")).lower()!=base.EXPECTED_BOT.lower():
            raise ValueError("bot mismatch")
        r=tg(base,"getChat",{"chat_id":base.CHAT_ID})
        c=r.get("result") or {}; cid=c.get("id")
        valid=(cid==int(base.CHAT_ID) if re.fullmatch(r"-?\d+",base.CHAT_ID) else
               base.CHAT_ID.startswith("@") and str(c.get("username","")).lower()==base.CHAT_ID[1:].lower())
        if r.get("ok") is not True or type(cid) is not int or not valid:
            raise ValueError("recipient mismatch")
        return cid
    except Exception:raise NotSent("PCE recipient preflight failed") from None

def verify_receipt(r,cid):
    x=r.get("result") or {}; mid=x.get("message_id")
    if r.get("ok") is not True or type(mid) is not int or mid<=0 or x.get("chat",{}).get("id")!=cid or not x.get("photo"):
        raise RuntimeError("PCE image delivery response unverified")
    return {"message_id":mid,"recipient_verified":True,"photo_verified":True,
            "recipient_id_hash":hashlib.sha256(str(cid).encode()).hexdigest()}

def send(base,report,previous,photo,cid):
    v=report["values"];label,_,_=summary(report,previous)
    cap=(f"[Warsh 반응함수 변화 감지] BEA PCE · {report['period']}\n"
         f"{label} | 종합 전월 {v['headline_mom']:+.1f}% / 전년 {v['headline_yoy']:+.1f}% · "
         f"근원 전월 {v['core_mom']:+.1f}% / 전년 {v['core_yoy']:+.1f}%\n"
         f'원문: <a href="{html.escape(report["url"],quote=True)}">BEA 공식 발표</a>')
    try:r=tg(base,"sendPhoto",{"chat_id":cid,"caption":cap,"parse_mode":"HTML"},photo)
    except urllib.error.HTTPError as e:
        try:err=json.loads(e.read())
        except Exception:err={}
        if 400<=e.code<500 and err.get("ok") is False:raise NotSent("PCE image explicitly rejected") from None
        raise RuntimeError("PCE image transmission uncertain") from None
    except Exception:raise RuntimeError("PCE image transmission uncertain") from None
    return verify_receipt(r,cid)

def action(last,legacy,report,key):
    if last:
        if (report["period"],report["released"])<(last["period"],last["released"]):
            return "stale"
        return "unchanged" if last["signature"]==key else "send"
    if not legacy:return "baseline"
    olddate=date_key(legacy["key"])
    if report["released"]<olddate:return "stale"
    if canonical(legacy["url"])==canonical(report["url"]) and olddate==report["released"]:
        return "baseline"
    return "send" if report["released"]>olddate else "stale"

def update_legacy(base,snap):
    # Retain the original PCE snapshot field for consumers of the old state.
    s=base.load_state()
    old=s.setdefault("sources",{}).get("pce") or {}
    if old and date_key(old["key"])>date_key(snap["key"]):return
    nextval={k:snap.get(k) for k in ("fingerprint","url","key")}
    if old!=nextval:
        s["sources"]["pce"]=nextval
        base.save_state(s)

def process(base,snap):
    if not snap:raise RuntimeError("PCE official release lookup failed; not no new release")
    head,s=remote(); last=s.get("last")
    # Exact source fingerprint fast path; the previous verified snapshot is
    # retained, but no format migration sends an old alert.
    if last and last.get("source_fingerprint")==snap["fingerprint"] and last.get("source_url")==canonical(snap["url"]):
        snap=dict(snap,key=last["released"])
        update_legacy(base,snap)
        print(json.dumps({"pce_image_status":"no_new_verified_release","pending":len(s["pending"])}),flush=True)
        if s["pending"]:raise RuntimeError("PCE delivery unresolved; resend held")
        return
    report=get_release(snap);key=sig(report)
    snap=dict(snap,key=report["released"])
    choice=action(last,legacy_pce(head),report,key)
    if choice=="stale":
        raise RuntimeError("PCE official source regressed; existing delivery preserved")
    if any(p.get("period")==report["period"] and p.get("released")==report["released"]
           for p in s["pending"].values()):
        raise RuntimeError("PCE image delivery unresolved; automatic resend held")
    entry={"period":report["period"],"released":report["released"],"signature":key,
           "source_url":canonical(report["url"]),"source_fingerprint":snap["fingerprint"]}
    if choice=="unchanged" or key in s["sent"]:
        def advance(j,h):
            old=j.get("last") or {}
            if old and (old["period"],old["released"])>(entry["period"],entry["released"]):
                raise RuntimeError("PCE newer baseline preserved")
            if old==entry:return False,None
            j["last"]=entry
            return True,None
        transaction(advance);update_legacy(base,snap)
        print(json.dumps({"pce_image_status":"no_new_material_data"}),flush=True)
        return
    previous,provenance,history=enrich(report)
    png=render(report,previous,provenance,history)
    print(json.dumps({"pce_image_render":"verified_png","period":report["period"],"values":report["values"],
                      "previous":previous,"comparison_sources":provenance,"trend_points":len(history),"png_bytes":len(png)},ensure_ascii=False),flush=True)
    cid=recipient(base)
    if choice=="baseline":
        def seed(j,h):
            if j.get("last"):return False,None
            j["last"]=entry;j["bootstrap"]="existing_report_preserved_no_resend"
            return True,None
        transaction(seed);update_legacy(base,snap)
        print(json.dumps({"pce_image_status":"baseline_render_and_route_verified","sent":False,"state_saved":True}),flush=True)
        return
    owner=uuid.uuid4().hex
    def lock(j,h):
        # If a lock push was accepted but its HTTP response failed, only this
        # same still-running pre-send owner may proceed on readback.
        own=j["pending"].get(key)
        if own and own.get("owner")==owner and own.get("status")=="inflight":return False,True
        if key in j["sent"] or any(p.get("period")==report["period"] and p.get("released")==report["released"] for p in j["pending"].values()) or (j.get("last") or {}).get("signature")==key:return False,False
        if action(j.get("last"),legacy_pce(h),report,key)!="send":return False,False
        j["pending"][key]={**entry,"owner":owner,"status":"inflight",
                           "at":datetime.now(timezone.utc).isoformat()}
        return True,True
    if not transaction(lock):
        print('{"pce_image_status":"duplicate_or_stale_held"}',flush=True);return
    def finish(j,status,rec=None):
        p=j["pending"].get(key)
        if not p:
            saved=j["sent"].get(key) or {}
            if status=="confirmed" and saved.get("owner")==owner and saved.get("message_id")==rec["message_id"]:
                return False,None
            if status=="not_sent" and key not in j["sent"]:return False,None
            raise RuntimeError("PCE journal ownership mismatch")
        if p.get("owner")!=owner:raise RuntimeError("PCE journal ownership mismatch")
        if status=="confirmed":
            j["sent"][key]={**p,**rec,"status":status,"confirmed_at":datetime.now(timezone.utc).isoformat()}
            j["pending"].pop(key)
            old=j.get("last") or {}
            if not old or (old["period"],old["released"])<=(entry["period"],entry["released"]):j["last"]=entry
        elif status=="not_sent":j["pending"].pop(key)
        else:p["status"]="delivery_uncertain"
        return True,None
    try:
        receipt=send(base,report,previous,png,cid)
        if (receipt.get("recipient_verified") is not True or receipt.get("photo_verified") is not True or
            type(receipt.get("message_id")) is not int or receipt["message_id"]<=0 or
            receipt.get("recipient_id_hash")!=hashlib.sha256(str(cid).encode()).hexdigest()):
            raise RuntimeError("PCE image receipt not confirmed")
    except NotSent:
        transaction(lambda j,h:finish(j,"not_sent"));raise
    except Exception:
        transaction(lambda j,h:finish(j,"delivery_uncertain"));raise
    transaction(lambda j,h:finish(j,"confirmed",receipt))
    update_legacy(base,snap)
    print(json.dumps({"pce_image_status":"confirmed","message_id":receipt["message_id"],
                      "recipient_verified":True,"photo_verified":True,"state_saved":True}),flush=True)

def self_test():
    raw="""<h1>Personal Income and Outlays, October 2026</h1>
    <p>EMBARGOED UNTIL RELEASE AT 8:30 a.m. EST, Wednesday, November 25, 2026</p>
    <p>Disposable personal income (DPI) increased $200.5 billion (0.8 percent), and personal consumption expenditures (PCE) increased $63.8 billion (0.3 percent).</p>
    <p>From the preceding month, the PCE price index for October increased 0.3 percent. Excluding food and energy, the PCE price index also increased 0.3 percent.</p>
    <p>From the same month one year ago, the PCE price index for October increased 3.8 percent. Excluding food and energy, the PCE price index increased 3.3 percent from one year ago.</p>
    <table><tr><th></th><th>September</th><th>October</th></tr>
    <tr><td>PCE price index</td><td>0.5</td><td>0.3</td></tr>
    <tr><td>PCE price index excluding food and energy</td><td>0.3</td><td>0.3</td></tr>
    <tr><td>Current-dollar DPI</td><td>0.3</td><td>0.8</td></tr>
    <tr><td>Current-dollar PCE</td><td>0.6</td><td>0.3</td></tr>
    <tr><td>Real PCE</td><td>0.1</td><td>0.0</td></tr></table>"""
    url=BEA+"/news/2026/personal-income-and-outlays-october-2026"
    r=parse_release(raw,url,"2026-11-25")
    assert r["values"]=={"headline_mom":.3,"core_mom":.3,"headline_yoy":3.8,"core_yoy":3.3,"dpi_pct":.8,"spend_pct":.3,"real_spend":0.0}
    assert r["previous_table"]["headline_mom"]==.5
    p={**r["previous_table"],"headline_yoy":3.7,"core_yoy":3.1}
    assert summary(r,p)[0]=="물가 방향 혼재"
    assert direction(.3,.5)==("둔화",-.2)
    assert direction(.3,.3)==("보합",0)
    assert direction(3.8,3.7)==("확대",.1)
    assert shift("2027-01",-1)=="2026-12"
    assert date_key("2026-11-25")=="2026-11-25"
    from unittest.mock import patch
    with patch.object(sys.modules[__name__],"fetch",return_value=(raw,url)):
        assert get_release({"url":url,"key":url})["released"]=="2026-11-25"
    key=sig(r)
    assert action(None,{"key":"November 25, 2026","url":url},r,key)=="baseline"
    assert action(None,{"key":"October 29, 2026","url":BEA+"/news/2026/personal-income-and-outlays-september-2026"},r,key)=="send"
    assert action({"period":"2026-10","released":"2026-11-25","signature":key},None,r,key)=="unchanged"
    assert verify_receipt({"ok":True,"result":{"chat":{"id":5},"message_id":6,"photo":[{}]}},5)["photo_verified"]
    try:verify_receipt({"ok":True,"result":{"chat":{"id":9},"message_id":6,"photo":[{}]}},5)
    except RuntimeError:pass
    else:raise AssertionError("wrong chat accepted")
    try:parse_release(raw,url.replace("october","september"))
    except ValueError:pass
    else:raise AssertionError("wrong period accepted")
    # Test the complete delivery control flow without any real network sends,
    # repository writes or dependency installs.
    import copy
    from contextlib import redirect_stdout
    from unittest.mock import patch
    module=sys.modules[__name__]
    snap={"url":url,"key":"November 25, 2026","fingerprint":"fixture"}
    old={"key":"October 29, 2026","url":BEA+"/news/2026/personal-income-and-outlays-september-2026"}
    j={"version":1,"last":None,"sent":{},"pending":{}}
    def tx(change):return change(j,"fixture-head")[1]
    rec={"message_id":6,"recipient_verified":True,"photo_verified":True,
         "recipient_id_hash":hashlib.sha256(b"5").hexdigest()}
    def accepted(*args):
        assert len(j["pending"])==1 and not j["sent"]
        return rec
    with (redirect_stdout(io.StringIO()),
          patch.object(module,"remote",side_effect=lambda:("fixture-head",copy.deepcopy(j))),
          patch.object(module,"transaction",side_effect=tx),
          patch.object(module,"legacy_pce",return_value=old),
          patch.object(module,"get_release",return_value=r),
          patch.object(module,"enrich",return_value=(p,{},[])),
          patch.object(module,"render",return_value=b"fixture"),
          patch.object(module,"recipient",return_value=5),
          patch.object(module,"update_legacy"),
          patch.object(module,"send",side_effect=accepted) as sender):
        process(None,snap)
        assert key in j["sent"] and not j["pending"]
        process(None,snap)
        assert sender.call_count==1
        j.update({"last":None,"sent":{},"pending":{}})
        sender.side_effect=TimeoutError("fixture uncertain")
        try:process(None,snap)
        except TimeoutError:pass
        else:raise AssertionError("ambiguous delivery treated as success")
        assert j["pending"][key]["status"]=="delivery_uncertain" and not j["sent"]
        try:process(None,snap)
        except RuntimeError:pass
        else:raise AssertionError("ambiguous delivery not held")
        assert sender.call_count==2
        j.update({"last":None,"sent":{},"pending":{}})
        sender.side_effect=NotSent("explicit rejection")
        try:process(None,snap)
        except NotSent:pass
        else:raise AssertionError("confirmed rejection treated as success")
        assert not j["pending"] and not j["sent"]
    print('{"pce_image_regression":"passed","checks":"official-values,revision-table,direction,month-rollover,legacy-no-resend,new-release,duplicate,receipt,wrong-recipient,period,durable-lock-flow,uncertain-hold,explicit-rejection"}',flush=True)
