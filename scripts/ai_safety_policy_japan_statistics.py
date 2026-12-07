"""Japan cyber statistics image substage, only for AI Safety Standards Policy Watch.
Publisher counts are kept separate. Live extraction, not copied chart values.
No new schedule, chat or paid service. The existing durable journal gates photos.
"""
from __future__ import annotations
import datetime as dt
import hashlib, html, json, os, pathlib, re, subprocess, sys, tempfile, time, unicodedata
import urllib.parse, urllib.request, urllib.error
from html.parser import HTMLParser
try:
    from .ai_safety_policy_delivery import deliver_batch, read_journal, blocked_records, is_blocked, DefiniteReject, AmbiguousDelivery
except ImportError:
    from ai_safety_policy_delivery import deliver_batch, read_journal, blocked_records, is_blocked, DefiniteReject, AmbiguousDelivery

ROOT=pathlib.Path(__file__).resolve().parents[1]
STATE=ROOT/"data/ai_safety_policy_japan_statistics.json"
OUT=ROOT/"out"
REPORT=OUT/"ai_safety_policy_japan_statistics.png"
STATUS=OUT/"ai_safety_policy_japan_statistics_status.json"
RECEIPT=OUT/"ai_safety_policy_japan_statistics_telegram_confirmed.json"
UTC=dt.timezone.utc
KST=dt.timezone(dt.timedelta(hours=9))
RF="https://www.recordedfuture.com/blog/japan-cyber-crisis-warnings"
RF_JP="https://www.recordedfuture.com/jp/blog/japan-cyber-crisis-warnings"
MM="https://www.m2ri.jp/release/detail.html?id=746"
MM_OLD="https://www.m2ri.jp/release/detail.html?id=741"
JIJI="https://www.jiji.com/jc/article?k=2026120500348&g=eco"
JIJI_ALT="https://www.thenews.ne.jp/detail/4056683/"
INDEXES={"rf":"https://www.recordedfuture.com/blog","mm":"https://www.m2ri.jp/release/category.html?id=4"}
KEY_PREFIX="japan_stats:"
SCHEMA=1

def clean(s):
    return " ".join(unicodedata.normalize("NFKC",html.unescape(str(s or ""))).split())
class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]; self.links=[]; self.hidden=0; self.href=None; self.words=[]
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style","noscript"):self.hidden+=1
        if tag=="a":
            self.href=dict(attrs).get("href"); self.words=[]
    def handle_endtag(self,tag):
        if tag in ("script","style","noscript"):self.hidden=max(0,self.hidden-1)
        if tag=="a" and self.href:
            self.links.append((self.href,clean(" ".join(self.words))));self.href=None
    def handle_data(self,s):
        if self.hidden:return
        self.parts.append(s)
        if self.href:self.words.append(s)
def parse_page(raw):
    p=Page();p.feed(raw);return p
def host(url):
    p=urllib.parse.urlsplit(url)
    if p.scheme!="https" or p.username or p.password:return ""
    return (p.hostname or "").lower().removeprefix("www.")
def fetch(url,timeout=12):
    req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0 (compatible; ai-policy-statistics/1.0)","Accept":"text/html,application/xhtml+xml"})
    with urllib.request.urlopen(req,timeout=timeout) as r:
        if host(r.geturl())!=host(url):raise ValueError("unexpected publisher redirect")
        data=r.read(4_000_001)
        if len(data)>4_000_000:raise ValueError("response too large")
        charset=r.headers.get_content_charset() or "utf-8"
        return data.decode(charset,"replace")
def number(s):
    n=int(s.replace(",",""))
    if n<0 or n>10**10:raise ValueError("count outside range")
    return n
def rate(a,b):
    return round((b-a)*100/a,1) if a else None
def dstr(y,m,d):
    return dt.date(int(y),int(m),int(d)).isoformat()
def publication(raw,text,url):
    # Exact dated known report may have no date on the publisher page; date
    # checked against contemporaneous Tech+ article (2026-10-25).
    candidates=[]
    for m in re.finditer(r'(?i)(?:datePublished|article:published_time|published_at)["\s:=]+(?:content=["\'])?(\d{4})-(\d{2})-(\d{2})',raw):
        try:candidates.append(dstr(*m.groups()))
        except ValueError:pass
    for m in re.finditer(r"(?<!\d)(20\d{2})年\s*(\d{1,2})月\s*(\d{1,2})日",text[:2000]):
        try:candidates.append(dstr(*m.groups()))
        except ValueError:pass
    if url in (RF,RF_JP):return "2026-10-22"
    if url in (JIJI,JIJI_ALT):return "2026-12-05"
    if not candidates:raise ValueError("publication date not extracted")
    return candidates[0]
def parse_rf(raw,url):
    text=clean(" ".join(parse_page(raw).parts))
    if not (("Japan" in text or "日本" in text) and ("Recorded Future" in text or "RecordedFuture" in text)):
        raise ValueError("Japan/source scope missing")
    en=re.search(r"Between Q([1-4]) and Q([1-4]),\s*reports of such incidents\s+(?:rose|fell|increased|decreased)\s+([\d.]+)%,\s*from\s+([\d,]+)\s+to\s+([\d,]+)",text,re.I)
    jp=re.search(r"第([1-4])四半期から第([1-4])四半期にかけて.{0,100}?([\d,]+)件から([\d,]+)件へと\s*([\d.]+)%",text)
    if en:
        q0,q1=int(en[1]),int(en[2]); a,b=number(en[4]),number(en[5]); pct=float(en[3])
        y=re.search(r"Q"+str(q1)+r"\s+(20\d{2})",text)
    elif jp:
        q0,q1=int(jp[1]),int(jp[2]); a,b=number(jp[3]),number(jp[4]); pct=float(jp[5])
        y=re.search(r"(20\d{2})年第"+str(q1)+r"四半期",text)
    else:raise ValueError("quarter comparison not extracted")
    if not y or q1!=(q0%4)+1 or not a or abs(abs(rate(a,b))-pct)>1.1:
        raise ValueError("quarter/year/percent inconsistent")
    year=int(y[1]); prior=year-1 if q1==1 else year
    return {"series":"rf","publisher":"Recorded Future","published":publication(raw,text,url),"url":url,
            "period":f"{year}-Q{q1}","order":year*12+q1*3,
            "data":{"quarters":[[f"{prior} Q{q0}",a],[f"{year} Q{q1}",b]],"qoq":rate(a,b)},
            "basis":"Japan-targeted cyberattack reports; not all attacks or unique data breaches","confidence":"issuer"}
def parse_mm(raw,url):
    text=clean(" ".join(parse_page(raw).parts))
    if not all(t in text for t in ("初報","重複排除","情報漏えい","サイバー攻撃")):
        raise ValueError("MM incident-count scope missing")
    m=re.search(r"(20\d{2})年\s*1\s*[~〜\-]\s*(\d{1,2})月に初報があった事案は\s*([\d,]+)件で[、,]\s*前年同期の\s*([\d,]+)件から\s*([\d.]+)%\s*(増|減)",text)
    if not m:raise ValueError("matched YTD comparison not extracted")
    year,month=int(m[1]),int(m[2]); count,prev=number(m[3]),number(m[4]); pct=float(m[5])
    if not 1<=month<=12 or prev==0 or abs(abs(rate(prev,count))-pct)>1.1 or ((count>=prev)!=(m[6]=="増")):
        raise ValueError("YTD count/period/percentage mismatch")
    hist={year-1:prev,year:count}
    h=re.search(r"同じ期間で比べると[、,]([^。]{1,300})",text[m.end():])
    if h:
        for yy,v in re.findall(r"(20\d{2})年\s*([\d,]+)件",h[1]):
            yy=int(yy);v=number(v)
            if yy in hist and hist[yy]!=v:raise ValueError("historical series mismatch")
            if yy>year:raise ValueError("future year")
            hist[yy]=v
    monthly={}
    p=re.search(r"月別にみると[、,](.{0,1000})",text)
    if p:
        part=p[1].split("上場企業",1)[0].split("対象期間",1)[0]
        ymatch=re.search(str(year)+r"年は",part)
        if ymatch:
            for mm,v in re.findall(r"(\d{1,2})月(?:に|は|が|も|には)?\s*(?:暫定値で)?\s*([\d,]+)件",part[ymatch.end():]):
                mm=int(mm);v=number(v)
                if not 1<=mm<=12:raise ValueError("invalid month")
                if mm in monthly and monthly[mm]!=v:raise ValueError("duplicate month mismatch")
                monthly[mm]=v
    data={"ytd_month":month,"ytd":sorted(hist.items()),"yoy":rate(prev,count),"months":sorted(monthly.items()),"year":year}
    cumulative=re.search(str(year)+r"年(\d{1,2})月(\d{1,2})日までの累計で\s*([\d,]+)件",text)
    latest=max([month]+list(monthly))
    if cumulative:
        cm,cd,total=int(cumulative[1]),int(cumulative[2]),number(cumulative[3])
        data["cumulative"]={"asof":dstr(year,cm,cd),"count":total}
        if cm<month or total<count:raise ValueError("cumulative comparison inconsistent")
        if cm==month+1 and cm in monthly and total!=count+monthly[cm]:raise ValueError("YTD and monthly totals do not reconcile")
        latest=max(latest,cm)
    # Optional damage magnitude stays separate from incident counts.
    exposed=re.search(str(year)+r"年は(\d{1,2})月(\d{1,2})日までで約\s*([\d,]+)億\s*([\d,]+)万件",text)
    if exposed:
        data["exposed_approx"]={"asof":dstr(year,exposed[1],exposed[2]),"records":number(exposed[3])*100_000_000+number(exposed[4])*10000}
    return {"series":"mm","publisher":"MM종합연구소","published":publication(raw,text,url),"url":url,
            "period":f"{year}-{latest:02}","order":year*12+latest,
            "data":data,"basis":"deduplicated first disclosures; includes suspected leaks; not persons or attacks","confidence":"issuer"}
def parse_jiji(raw,url):
    text=clean(" ".join(parse_page(raw).parts))
    if not all(t in text for t in ("時事通信","MM総研","外部サービス","同一サービス")):
        raise ValueError("MMRI/Jiji attribution and method missing")
    m=re.search(r"(\d{1,2})月は\s*([\d,]+)件と全\s*([\d,]+)件",text)
    if not m:raise ValueError("reported subtotal/total not extracted")
    month,sub,total=int(m[1]),number(m[2]),number(m[3])
    if not 1<=month<=12 or total<=0 or sub>total:raise ValueError("subset mismatch")
    # This exact dated December 5 wire article only; do not assume new articles
    # or that the prior issuer's month was revised on the same basis.
    if month!=11:raise ValueError("unexpected period for dated wire report")
    return {"series":"jiji","publisher":"시사통신(MM종합연구소 인용)","published":"2026-12-05","url":url,"period":"2026-11","order":2026*12+11,
            "data":{"month":month,"year":2026,"count":total,"external":sub,"share":round(sub*100/total,1)},
            "confidence":"reported","basis":"media-cited survey; issuer November report not confirmed"}
def discover(raw,index,kind):
    result=[]
    for href,title in parse_page(raw).links:
        url=urllib.parse.urljoin(index,href)
        p=urllib.parse.urlsplit(url)
        if host(url)!=host(index):continue
        if kind=="mm":
            good=p.path=="/release/detail.html" and re.fullmatch(r"id=\d+",p.query or "") and ("情報漏えい" in title or "情報漏洩" in title or "漏えい情報" in title) and ("サイバー攻撃" in title or "動向調査" in title)
        else:
            good=bool(re.fullmatch(r"/(?:jp/)?(?:blog|research)/[a-zA-Z0-9-]+/?",p.path)) and ("japan" in title.lower() or "日本" in title) and any(t in title.lower() for t in ("cyber","attack","incident","サイバー","攻撃"))
        if good and url not in result:result.append(url)
    return result[:8]
def collect(now,get=fetch):
    rows={}; health={}; errors={}
    for kind,known,parser in (("rf",[RF,RF_JP],parse_rf),("mm",[MM,MM_OLD],parse_mm),("jiji",[JIJI,JIJI_ALT],parse_jiji)):
        urls=list(known); misses=[]; candidates=[]; discovery="not_applicable"
        if kind in INDEXES:
            try:
                links=discover(get(INDEXES[kind]),INDEXES[kind],kind)
                if not links:raise ValueError("no relevant publisher links parsed")
                urls=list(dict.fromkeys(links+urls));discovery="index_retrieved"
            except Exception as e:
                discovery="index_access_limited";misses.append("index: "+type(e).__name__+": "+str(e)[:120])
        for url in urls:
            try:
                row=parser(get(url),url)
                if row["published"]>now.date().isoformat():raise ValueError("future publication")
                candidates.append(row)
                if kind=="jiji":break
            except Exception as e:
                misses.append(type(e).__name__+": "+str(e)[:120]+" ["+url+"]")
        if candidates:
            row=max(candidates,key=lambda r:(r["order"],r["published"]))
            if kind=="mm":
                earlier=[r for r in candidates if r["published"]<row["published"] and r["data"]["year"]==row["data"]["year"] and r["data"]["ytd_month"]==row["data"]["ytd_month"]]
                if earlier:
                    old=max(earlier,key=lambda r:r["published"])
                    before=old["data"]["ytd"][-1][1]; after=row["data"]["ytd"][-1][1]
                    if before!=after:row["previous_ytd"]={"count":before,"published":old["published"],"url":old["url"]}
            rows[kind]=row
        health[kind]={"status":"retrieved" if candidates and not misses else ("retrieved_with_source_gaps" if candidates else "source_access_or_parse_limited"),"discovery":discovery,"checked_at":now.isoformat(),"sources_checked":len(urls)}
        if misses:errors[kind]=misses
    return rows,health,errors

def event_key(row):
    # Same metric + observation period + numeric content + evidence level.
    # Never use article title, URL, timestamp, chart pixels or article copies.
    payload={k:row[k] for k in ("series","period","data","confidence")}
    digest=hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()[:24]
    return KEY_PREFIX+row["series"]+":"+row["period"]+":"+digest
def confirmed_snapshots(journal):
    out={}
    for b in journal.get("batches",[]):
        if b.get("status")!="confirmed":continue
        for e in b.get("events",[]):
            row=e.get("snapshot")
            if isinstance(row,dict) and e.get("key","").startswith(KEY_PREFIX) and event_key(row)==e["key"]:
                old=out.get(row["series"])
                if not old or (row["order"],row["published"]) >= (old["order"],old["published"]):out[row["series"]]=row
    return out
def select(rows,latest,journal):
    held=[];new=[]
    for k,row in sorted(rows.items()):
        old=latest.get(k)
        if old and (row["order"],row["published"]) < (old["order"],old["published"]):continue
        if old and event_key(row)==event_key(old):continue
        # Once the original issuer covers a secondary period, no repeated
        # dispatch of that earlier secondary figure.
        if k=="jiji" and max((r["order"] for r in (latest.get("mm"),rows.get("mm")) if r),default=0)>=row["order"]:continue
        record={"key":event_key(row),"title":"Japan "+k+" "+row["period"],"category":"일본 사이버 통계 이미지","url":row["url"],"snapshot":row}
        if is_blocked(record,blocked_records(journal)):held.append(record["key"])
        else:new.append(record)
    return new,held

def dependencies():
    try:from PIL import Image
    except ImportError:
        subprocess.run([sys.executable,"-m","pip","install","--disable-pip-version-check","--retries","1","--timeout","10","Pillow==11.3.0"],check=True,timeout=80,stdout=subprocess.DEVNULL)
    fonts=pathlib.Path("/usr/share/fonts/opentype/noto")
    if (fonts/"NotoSansCJK-Regular.ttc").exists() and (fonts/"NotoSansCJK-Bold.ttc").exists():
        return str(fonts/"NotoSansCJK-Regular.ttc"),str(fonts/"NotoSansCJK-Bold.ttc"),1
    # Use public font on the ephemeral runner only; never upload font bytes.
    path=OUT/"_japan_chart_font.ttf"
    if not path.exists():
        url="https://raw.githubusercontent.com/google/fonts/main/ofl/notosanskr/NotoSansKR%5Bwght%5D.ttf"
        with urllib.request.urlopen(url,timeout=20) as r:
            if host(r.geturl())!="raw.githubusercontent.com":raise ValueError("font redirect")
            content=r.read(16_000_001)
        if not content.startswith(b"\x00\x01\x00\x00") or len(content)>16_000_000:raise ValueError("invalid font")
        path.write_bytes(content)
    return str(path),str(path),0

def render(rows,path,now,health,fonts=None):
    from PIL import Image,ImageDraw,ImageFont
    regular,bold,index=fonts or dependencies()
    W=1120; panels=[]
    rf=rows.get("rf"); mm=rows.get("mm"); j=rows.get("jiji")
    if rf:
        q=rf["data"]["quarters"]; panels.append(("사이버공격 보고 건수",[(p,v) for p,v in q],rf["data"]["qoq"],"전분기 대비",rf["publisher"]+" · "+rf["published"]+" · 보고 건수",False))
    if mm:
        v=mm["data"]; panels.append(("정보유출 사고 · 연도별 1~"+str(v["ytd_month"])+"월",[(str(y),n) for y,n in v["ytd"][-5:]],v["yoy"],"전년 동기",mm["publisher"]+" · "+mm["published"]+" · 최초 공표 사고 기준",False))
        months=v["months"][-5:]; vals=[(str(m)+"월",n) for m,n in months]; pct=None
        if len(months)>=2 and months[-1][0]-months[-2][0]==1:pct=rate(months[-2][1],months[-1][1])
        star=bool(j and j["data"]["year"]==v["year"] and (not months or j["data"]["month"]>months[-1][0]))
        note=mm["publisher"]+" · "+mm["published"]
        if star:
            vals.append((str(j["data"]["month"])+"월*",j["data"]["count"]));note+=" / * 언론 인용, 원발행사 미확인"
        if vals:panels.append(("월별 정보유출 사고",vals,pct,str(months[-1][0])+"월 전월비" if months else "",note,star))
    elif j:
        panels.append(("정보유출 사고 · 언론 인용",[(str(j["data"]["month"])+"월*",j["data"]["count"])],None,"","시사통신 · "+j["published"]+" · 원발행사 미확인",True))
    if not panels:raise ValueError("no verified numeric panel")
    detail=[]
    if mm:
        v=mm["data"]
        if "cumulative" in v:detail.append(f"{v['cumulative']['asof']} 누적 사고 {v['cumulative']['count']:,}건")
        if "exposed_approx" in v:detail.append(f"유출 정보 약 {v['exposed_approx']['records']/100000000:.2f}억 건 (가능성 포함)")
        if mm.get("previous_ytd"):detail.append(f"동일 기간 {mm['previous_ytd']['count']:,}건 → {v['ytd'][-1][1]:,}건 정정")
    if j and (not mm or j["order"]>mm["order"]):detail.append(f"{j['period']} 외부서비스 {j['data']['external']:,}/{j['data']['count']:,}건 ({j['data']['share']:.1f}%) · 언론 인용")
    limited=[k for k,v in health.items() if v["status"]!="retrieved"]
    H=170+len(panels)*300+max(80,45+36*len(detail))+120
    image=Image.new("RGB",(W,H),"#f2f5f9");d=ImageDraw.Draw(image)
    def f(size,b=False):return ImageFont.truetype(bold if b else regular,size,index=index)
    def t(x,y,s,size=24,color="#213447",b=False,anchor=None):d.text((x,y),str(s),font=f(size,b),fill=color,anchor=anchor)
    navy="#142d48";blue="#2467ad";mut="#5b7187"
    d.rectangle((0,0,W,148),fill=navy);t(45,20,"AI 보안 감시 | 일본",23,"#b9d5ee",True);t(45,55,"사이버공격·정보유출 통계",40,"white",True)
    t(45,111,now.astimezone(KST).strftime("%Y.%m.%d %H:%M KST")+" · 원자료 기준",20,"#d1e2f1")
    y=166
    for title,vals,pct,unit,note,star in panels:
        d.rounded_rectangle((40,y,1080,y+282),radius=20,fill="white",outline="#d7e0eb",width=2)
        t(65,y+15,title,27,navy,True)
        if pct is not None:t(1055,y+22,f"{pct:+.1f}% {unit}",22,blue,True,"ra")
        maxv=max(1,max(v for _,v in vals)); ceiling=maxv*1.18
        x0,x1=100,1020;bottom=y+211;height=146
        d.line((x0,bottom,x1,bottom),fill="#c8d4e0",width=2)
        n=len(vals);step=(x1-x0)/n;bw=min(116,step*.5)
        for i,(lab,v) in enumerate(vals):
            x=x0+(i+.5)*step;top=bottom-v/ceiling*height
            c="#d1a252" if star and i==n-1 else blue if i==n-1 or (star and i==n-2) else "#9eb9d6"
            d.rounded_rectangle((x-bw/2,top,x+bw/2,bottom),radius=4,fill=c)
            t(x,top-8,f"{v:,}",26,navy,True,"mb");t(x,bottom+10,lab,20,mut,False,"mt")
        t(65,y+249,note,18,mut)
        y+=300
    for line in detail:t(55,y+5,line,23,navy,True);y+=36
    y=max(y+12,H-111)
    t(45,y,"* 보고 건수·유출 사고·유출 정보 건수는 서로 다른 지표입니다.",19,mut)
    t(45,y+29,"신고 의무 변화·공개 지연·중복 제거·수정치에 유의. 합산하지 않습니다.",18,mut)
    t(45,y+57,"일부 원천 조회 제한: "+(", ".join(limited) if limited else "없음")+" · 제한 시 최신값 미확인",18,mut)
    image.save(path,optimize=True)
    if path.stat().st_size>9_000_000:raise ValueError("photo too large")

def photo_post(token,chat,path,caption,opener=urllib.request.urlopen,sleep=time.sleep):
    boundary="JapanStats"+hashlib.sha256(path.read_bytes()).hexdigest()[:32]
    fields={"chat_id":chat,"caption":caption[:1000]}
    chunks=[]
    for name,value in fields.items():
        chunks.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n").encode())
    chunks.extend([f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"japan-cyber.png\"\r\nContent-Type: image/png\r\n\r\n".encode(),path.read_bytes(),f"\r\n--{boundary}--\r\n".encode()])
    req=urllib.request.Request("https://api.telegram.org/bot"+token+"/sendPhoto",data=b"".join(chunks),headers={"Content-Type":"multipart/form-data; boundary="+boundary},method="POST")
    for i in range(3):
        try:
            with opener(req,timeout=40) as r:result=json.loads(r.read().decode())
            break
        except urllib.error.HTTPError as e:
            if e.code==429 and i<2:sleep(3*(i+1));continue
            if 400<=e.code<500 and e.code not in (408,425):raise DefiniteReject("Telegram photo rejected HTTP "+str(e.code)) from None
            raise AmbiguousDelivery("Telegram photo response uncertain") from None
        except (urllib.error.URLError,TimeoutError,OSError,ValueError):raise AmbiguousDelivery("Telegram photo outcome uncertain") from None
    if not isinstance(result,dict) or result.get("ok") is not True:
        raise AmbiguousDelivery("Telegram photo success not established")
    r=result.get("result") or {}; mid=r.get("message_id"); actual=(r.get("chat") or {}).get("id")
    if mid is None or actual is None or str(actual)!=str(chat) or not r.get("photo"):raise AmbiguousDelivery("Telegram photo receipt not verified")
    return {"message_id":mid,"chat_id_verified":True,"photo_verified":True}
def save_state(data):
    # Independent file only; no reset of shared checkout, never force push.
    rel=str(STATE.relative_to(ROOT)); before=STATE.read_bytes() if STATE.exists() else None
    body=(json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+"\n").encode()
    def git(*args,input=None,env=None):
        return subprocess.check_output(["git","-C",str(ROOT),*args],input=input,env=env,stderr=subprocess.PIPE,timeout=25)
    for i in range(3):
        git("fetch","origin","main");parent=git("rev-parse","FETCH_HEAD").decode().strip()
        try:actual=git("show",parent+":"+rel)
        except subprocess.CalledProcessError:
            if git("ls-tree",parent,"--",rel).strip():raise
            actual=None
        if actual!=before:raise RuntimeError("Japan statistics state changed concurrently")
        with tempfile.TemporaryDirectory() as temp:
            env=dict(os.environ,GIT_INDEX_FILE=str(pathlib.Path(temp)/"index"),GIT_AUTHOR_NAME="ai-safety-policy-watch[bot]",GIT_AUTHOR_EMAIL="ai-safety-policy-watch[bot]@users.noreply.github.com",GIT_COMMITTER_NAME="ai-safety-policy-watch[bot]",GIT_COMMITTER_EMAIL="ai-safety-policy-watch[bot]@users.noreply.github.com")
            git("read-tree",parent,env=env)
            blob=git("hash-object","-w","--stdin",input=body,env=env).decode().strip()
            git("update-index","--add","--cacheinfo","100644,"+blob+","+rel,env=env)
            tree=git("write-tree",env=env).decode().strip()
            commit=git("commit-tree",tree,"-p",parent,"-m","Update AI policy Japan cyber statistics",env=env).decode().strip()
            try:git("push","origin",commit+":refs/heads/main")
            except subprocess.CalledProcessError:
                if i==2:raise RuntimeError("Japan statistics state push failed")
                time.sleep(1);continue
        STATE.parent.mkdir(parents=True,exist_ok=True);STATE.write_bytes(body);return
def write_status(data):
    OUT.mkdir(exist_ok=True);STATUS.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
def run():
    now=dt.datetime.now(UTC);OUT.mkdir(exist_ok=True)
    for p in (REPORT,RECEIPT):p.unlink(missing_ok=True)
    state=json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"version":SCHEMA}
    if state.get("version")!=SCHEMA:raise ValueError("unrecognized Japan stats state")
    # Scan every three hours through the existing schedule; failures retry in one hour.
    last=state.get("last_check")
    if last and not os.getenv("AI_POLICY_JAPAN_FORCE_CHECK"):
        wait=1 if state.get("errors") else 3
        if dt.timedelta(0)<=now-dt.datetime.fromisoformat(last)<dt.timedelta(hours=wait):
            write_status({"status":"not_due","last_check":last});print("ai_policy_japan_stats=not_due");return
    journal=read_journal();latest=confirmed_snapshots(journal)
    rows,health,errors=collect(now);new,held=select(rows,latest,journal)
    status={"version":SCHEMA,"last_check":now.isoformat(),"health":health,"errors":errors,"held":held,"confirmed":latest,"observed":rows}
    status["status"]="new_data" if new else ("delivery_held" if held else ("source_gaps_no_verified_new_data" if errors else "no_change"))
    write_status(status)
    if not new:
        save_state(status);print("ai_policy_japan_stats="+status["status"]);return
    selected=dict(latest)
    for rec in new:selected[rec["snapshot"]["series"]]=rec["snapshot"]
    fonts=dependencies();render(selected,REPORT,now,health,fonts)
    caption="일본 사이버공격·정보유출 통계 | 신규·정정 "+str(len(new))+"개 지표\n"+"\n".join(r["snapshot"]["publisher"]+" "+r["snapshot"]["period"]+" / "+r["url"] for r in new)
    token=os.environ["TELEGRAM_BOT_TOKEN"].strip();chat=os.environ["RESOLVED_CHAT_ID"].strip()
    try:
        ids=deliver_batch([REPORT],new,lambda p:photo_post(token,chat,p,caption),journal=journal,batch_id=os.environ.get("GITHUB_RUN_ID","local")+":"+os.environ.get("GITHUB_RUN_ATTEMPT","1")+":japan_stats")
    except Exception:
        status["status"]="photo_unconfirmed_or_rejected";write_status(status);raise
    RECEIPT.write_text(json.dumps({"status":"confirmed","messages":ids},ensure_ascii=False)+"\n",encoding="utf-8")
    status.update(status="confirmed",confirmed=selected);write_status(status);save_state(status)
    print("ai_policy_japan_stats=confirmed events="+str(len(new))+" photos="+str(len(ids)))
def selftest():
    rf=parse_rf("<p>Throughout Q3 2026 Japan Recorded Future. Between Q2 and Q3, reports of such incidents rose 48%, from 621 to 918.</p>",RF)
    assert rf["data"]["qoq"]==47.8
    mm=parse_mm("<p>2026年11月04日 国内サイバー攻撃による情報漏えい 重複排除。2026年1～9月に初報があった事案は468件で、前年同期の303件から54％増えた。同じ期間で比べると、2022年237件、2023年207件、2024年271件、2025年303件。2026年10月31日までの累計で661件。月別にみると、2026年は8月に72件、9月に81件と増え、10月は193件。</p>",MM)
    assert mm["data"]["months"][-1]==(10,193) and mm["data"]["yoy"]==54.5 and rate(81,193)==138.3
    jj=parse_jiji("<p>時事通信 ＭＭ総研 外部サービス 同一サービス １１月は５２件と全２３７件</p>",JIJI)
    assert jj["data"]["share"]==21.9
    def bad(func,raw,url):
        try:func(raw,url)
        except ValueError:return
        raise AssertionError("malformed source accepted")
    bad(parse_rf,"Japan Recorded Future Throughout Q3 2026 Between Q2 and Q3, reports of such incidents rose 99%, from 621 to 918.",RF)
    bad(parse_jiji,"時事通信 MM総研 外部サービス 同一サービス 11月は300件と全237件",JIJI)
    assert event_key(rf)==event_key(dict(rf,url=RF_JP,published="2026-10-23"))
    rows={"rf":rf,"mm":mm,"jiji":jj};journal={"version":1,"batches":[]}
    new,held=select(rows,{},journal);assert len(new)==3 and not held
    journal["batches"]=[{"status":"confirmed","events":new}]
    assert len(confirmed_snapshots(journal))==3 and not select(rows,confirmed_snapshots(journal),journal)[0]
    journal["batches"][0]["status"]="uncertain";assert len(select(rows,{},journal)[1])==3
    updated=dict(mm,data=dict(mm["data"],months=[(8,72),(9,81),(10,195)]),published="2026-12-07")
    assert len(select({"mm":updated},{"mm":mm},{"version":1,"batches":[]})[0])==1
    assert discover('<a href="/release/detail.html?id=800">サイバー攻撃による情報漏えい動向調査</a><a href="https://evil.invalid/release/detail.html?id=9">サイバー攻撃 情報漏えい</a>',INDEXES["mm"],"mm")==["https://www.m2ri.jp/release/detail.html?id=800"]
    print("ai_policy_japan_stats_regression=PASS")
if __name__=="__main__":
    if "--selftest" in sys.argv:selftest()
    else:run()
