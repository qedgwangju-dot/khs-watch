#!/usr/bin/env python3
"""Isolated Fed Board communication / S&P 500 valuation image watcher.
No Bloomberg entitlement, no synthetic data, no forced startup notification.
Only this module's state is written via the existing repository token.
"""
import base64, concurrent.futures, csv, hashlib, io, json, math, os, re
import statistics, subprocess, sys, tempfile, urllib.error, urllib.parse, urllib.request
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

FED = "https://www.federalreserve.gov"
FACT = "https://insight.factset.com/hubfs/Website/Resources%20Section/Research%20Desk/Earnings%20Insight/"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv"
STATE = "data/warsh_valuation_tone_state.json"
NY = ZoneInfo("America/New_York")
IDS = ("DGS2", "DGS10", "DFII10", "BAMLC0A0CM", "BAMLH0A0HYM2")
DOC_RE = re.compile(r"/newsevents/(?:speech|testimony)/([a-z]+)(20\d{6})[a-z]?\.htm", re.I)
UA = "Mozilla/5.0 (compatible; private macro report watcher/1.0)"
MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
PER_RE = re.compile(r"forward\s+12[-– ]month\s+P/E\s+ratio\s+for\s+the\s+S&P\s+500\s+is\s+([0-9]+(?:\.[0-9]+)?)", re.I)
# Conservative explicit policy-preference signals, not generic words such as inflation.
STANCE = re.compile(r"\b(?:i\s+(?:support|supported|favor|favored|prefer|preferred|believe|think|expect|would|am|was|see|view|remain)|my\s+(?:view|preference|assessment|vote)|(?:we|the committee|policy)\s+(?:need|should|must|will need|may need|needs|should remain|must remain))\b", re.I)
HAWK = re.compile(r"\b(?:rais(?:e|ing|ed)\s+(?:the\s+)?(?:policy\s+|interest\s+|target\s+)?rates?|rais(?:e|ing|ed)\s+(?:the\s+)?target\s+range|rate\s+increases?|higher\s+(?:policy\s+|interest\s+)?rates|further\s+tighten(?:ing)?|(?:maintain|keep|remain)\w*\s+(?:a\s+)?(?:sufficiently\s+)?restrictive|too\s+accommodative|not\s+(?:yet\s+)?sufficiently\s+restrictive|not\s+.*?\s+enough\s+to\s+(?:bring|reduce|change))\b", re.I)
DOVE = re.compile(r"\b(?:cut(?:ting|s)?\s+(?:the\s+)?(?:policy\s+|interest\s+|target\s+)?rates?|lower(?:ing|ed)?\s+(?:the\s+)?(?:policy\s+|interest\s+)?rates|lower(?:ing|ed)?\s+(?:the\s+)?target\s+range|rate\s+(?:cuts?|reductions?)|eas(?:e|ing)\s+(?:monetary\s+)?policy|(?:reduce|reducing)\s+(?:the\s+)?degree\s+of\s+restriction|too\s+restrictive|less\s+restrictive)\b", re.I)
CONDITIONAL = re.compile(r"\b(?:if|unless|hypothetical|scenario|could have|would have|in the past|historically)\b", re.I)

def fetch(url, hosts, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        if urllib.parse.urlsplit(res.geturl()).scheme != "https" or urllib.parse.urlsplit(res.geturl()).hostname not in hosts:
            raise ValueError("unexpected source redirect")
        b = res.read(24_000_001)
        if len(b) > 24_000_000 or not b:
            raise ValueError("invalid source size")
        return b

def utcnow():
    return datetime.now(timezone.utc).isoformat()

def day(s):
    return date.fromisoformat(s)

def parallel(items, fn, workers=5):
    out = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        fs = {pool.submit(fn, x): x for x in items}
        for f in concurrent.futures.as_completed(fs):
            x = fs[f]
            try:
                out[x] = (f.result(), None)
            except Exception as exc:
                # Never log credentials, URLs containing tokens or complete source bodies.
                out[x] = (None, type(exc).__name__ + (":" + str(exc.code) if isinstance(exc, urllib.error.HTTPError) else ""))
    return out

def fact_text(text, expected):
    header = text.split("\f")[0]
    dates = re.findall(MONTH + r"\s+\d{1,2},\s+20\d{2}", header)
    if not dates or datetime.strptime(dates[0], "%B %d, %Y").date() != expected:
        raise ValueError("FactSet report date mismatch")
    m = PER_RE.search(re.sub(r"\s+", " ", header))
    if not m:
        raise ValueError("FactSet key metrics forward PE missing")
    pe = float(m.group(1))
    if not 5 <= pe <= 60:
        raise ValueError("FactSet PE outside guard")
    flat = re.sub(r"\s+", " ", text)
    p = re.search(r"bottom-up target price for the S&P 500 is .*?closing price of\s+\$?([0-9,]+\.[0-9]{2})", flat, re.I)
    price = float(p.group(1).replace(",", "")) if p else None
    if price is not None and not 100 <= price <= 50000:
        raise ValueError("invalid report closing price")
    nxt = re.search(r"next edition of the report will be published on\s+(" + MONTH + r"\s+\d{1,2})(?:,\s+(20\d{2}))?", flat, re.I)
    next_date = None
    if nxt:
        next_date = datetime.strptime(nxt.group(1) + ", " + (nxt.group(2) or str(expected.year)), "%B %d, %Y").date()
        if next_date <= expected and not nxt.group(2):
            next_date = next_date.replace(year=expected.year + 1)
    return {"date": expected.isoformat(), "pe": pe, "price": price,
            "eps_approx": round(price / pe, 2) if price else None,
            "next_report": next_date.isoformat() if next_date else None}

def fact_report(ds):
    d = day(ds)
    stem = "EarningsInsight_" + d.strftime("%m%d%y")
    # Only publicly accessible official report URLs. Never bypass a paywall.
    last = None
    for domain in ("insight.factset.com", "advantage.factset.com"):
        for suffix in (".pdf", "A.pdf"):
            url = FACT.replace("insight.factset.com", domain) + stem + suffix
            try:
                data = fetch(url, {domain, "insight.factset.com", "advantage.factset.com"}, 12)
                if not data.startswith(b"%PDF"):
                    raise ValueError("not a PDF")
                result = subprocess.run(["pdftotext", "-f", "1", "-l", "13", "-layout", "-", "-"],
                                        input=data, capture_output=True, timeout=15, check=True)
                rec = fact_text(result.stdout.decode("utf-8"), d)
                rec["url"] = url
                return rec
            except (urllib.error.URLError, ValueError, subprocess.SubprocessError) as exc:
                last = exc
                # A rate limit or forbidden response is not an invitation to retry alternative hosts.
                if isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 403, 429):
                    raise
    raise last or ValueError("report not verified")

def candidate_dates(today):
    # Weekly report dates and holiday Thursday alternatives. Backfill older
    # observations monthly, then progressively fill weekly gaps.
    friday = today - timedelta(days=(today.weekday() - 4) % 7)
    recent = [friday - timedelta(days=7*i) for i in range(8)]
    rest = [friday - timedelta(days=7*i) for i in range(8, 55)]
    monthly = []
    for d in rest:
        if not monthly or d.month != monthly[-1].month:
            monthly.append(d)
    return list(dict.fromkeys([x.isoformat() for d in recent+monthly+rest for x in (d, d-timedelta(days=1)) if x <= today]))

def collect_facts(state, today):
    facts = state.setdefault("facts", {})
    attempts = state.setdefault("fact_attempts", {})
    now = datetime.now(timezone.utc)
    candidates = candidate_dates(today)
    latest = max(facts, default="")
    skip_until = (facts.get(latest) or {}).get("next_report")
    chosen = []
    for ds in candidates:
        if ds in facts:
            continue
        # Do not probe known skipped publication dates; retry other failures.
        if skip_until and latest < ds < skip_until:
            continue
        when = attempts.get(ds)
        retry_hours = 6 if day(ds) >= today-timedelta(days=28) else 168
        if when and (now-datetime.fromisoformat(when)).total_seconds() < retry_hours*3600:
            continue
        # A Thursday alternate is not needed once the Friday edition exists.
        if day(ds).weekday() == 3 and (day(ds)+timedelta(days=1)).isoformat() in facts:
            continue
        chosen.append(ds)
        if len(chosen) >= 6:
            break
    errors = {}
    for ds, (value, err) in parallel(chosen, fact_report, 3).items():
        if value:
            facts[ds] = value
            attempts.pop(ds, None)
        else:
            attempts[ds] = now.isoformat()
            errors[ds] = err
    return errors

class Paragraphs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.buf = []
        self.paras = []
    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.depth = 1
            self.buf = []
    def handle_data(self, data):
        if self.depth:
            self.buf.append(data)
    def handle_endtag(self, tag):
        if tag == "p" and self.depth:
            self.paras.append(" ".join(" ".join(self.buf).split()))
            self.depth = 0

def score_text(paras):
    h = d = 0
    for p in paras:
        if re.match(r"^\d+\.\s", p) or "Return to text" in p or len(p) < 30:
            continue
        for sent in re.split(r"(?<=[.!?])\s+", p):
            if not STANCE.search(sent) or CONDITIONAL.search(sent):
                continue
            # Avoid reading a negated rate action or hypothetical as an endorsement.
            if re.search(r"\b(?:not|never|no need to|against)\s+(?:to\s+)?(?:raise|raising|cut|cutting|lower|lowering)\b", sent, re.I):
                continue
            a, b = bool(HAWK.search(sent)), bool(DOVE.search(sent))
            if a and not b: h += 1
            if b and not a: d += 1
    return (1 if h > d else -1 if d > h else 0) if h+d else None, h, d

def doc_meta(url):
    m = DOC_RE.search(url)
    if not m:
        raise ValueError("invalid official document")
    return m.group(1).lower(), datetime.strptime(m.group(2), "%Y%m%d").date()

def catalog(today):
    urls = [FED+"/feeds/speeches_and_testimony.xml"]
    for year in {today.year, (today-timedelta(days=395)).year}:
        urls.append(FED+f"/newsevents/{year}-speeches.htm")
    found, errors, fresh_catalog = set(), [], False
    for url, (raw, err) in parallel(urls, lambda u: fetch(u, {"www.federalreserve.gov"})).items():
        if err:
            errors.append(err)
            continue
        text = raw.decode("utf-8", "replace")
        if url.endswith("speeches_and_testimony.xml") or url.endswith(f"/{today.year}-speeches.htm"):
            if DOC_RE.search(text): fresh_catalog = True
        for match in DOC_RE.finditer(text):
            u = FED+match.group(0)
            _, dt = doc_meta(u)
            if today-timedelta(days=395) <= dt <= today:
                found.add(u)
    if not found:
        raise RuntimeError("official Fed document catalog unavailable")
    return sorted(found, key=lambda u:(doc_meta(u)[1],u), reverse=True), errors, fresh_catalog

def speech(url):
    person, dt = doc_meta(url)
    text = fetch(url, {"www.federalreserve.gov"}).decode("utf-8", "replace")
    p = Paragraphs()
    p.feed(text)
    paras = [s for s in p.paras if len(s) > 30]
    if sum(len(s) for s in paras) < 350 or not re.search(MONTH+r"\s+\d{1,2},\s+"+str(dt.year), text):
        raise ValueError("speech body/date not verified")
    # Link date must agree with the displayed document date, not just the year.
    if not re.search(dt.strftime("%B")+r"\s+0?"+str(dt.day)+r",\s+"+str(dt.year), text):
        raise ValueError("speech date mismatch")
    v,h,d = score_text(paras)
    # Same person/date counts at most once in the index, preventing repeated remarks inflation.
    return {"date":dt.isoformat(),"speaker":person,"score":v,"hawk":h,"dove":d,
            "url":url}

def collect_speeches(state, today):
    urls, errors, fresh_catalog = catalog(today)
    docs = state.setdefault("docs", {})
    attempts = state.setdefault("doc_attempts", {})
    now = datetime.now(timezone.utc)
    wanted = [u for u in urls if u not in docs and
              (u not in attempts or (now-datetime.fromisoformat(attempts[u])).total_seconds()>=21600)][:15]
    for u,(value,err) in parallel(wanted, speech, 5).items():
        if err:
            attempts[u] = now.isoformat()
            errors.append(err)
        else:
            docs[u] = value
            attempts.pop(u,None)
    # No "all officials" claim: this is Board published speeches/testimony only.
    recent_missing = [u for u in urls if doc_meta(u)[1] >= today-timedelta(days=27) and u not in docs]
    return errors, bool(fresh_catalog and not recent_missing)

def tone_on(docs, d):
    d = day(d) if isinstance(d,str) else d
    latest = {}
    for rec in sorted(docs.values(), key=lambda x:(x["date"],x["url"])):
        dt=day(rec["date"])
        if d-timedelta(days=27) <= dt <= d and rec["score"] is not None:
            latest[rec["speaker"]]=rec
    if len(latest)<2:
        return None
    return {"score":round(100*statistics.mean(x["score"] for x in latest.values()),1),
            "n":len(latest),"members":{k:v["score"] for k,v in latest.items()},
            "date":max(x["date"] for x in latest.values()),
            "documents":sorted(x["url"] for x in latest.values())}

def series_parse(raw, sid, today):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not reader.fieldnames or sid not in reader.fieldnames or not ({"DATE","observation_date"} & set(reader.fieldnames)):
        raise ValueError("FRED CSV header mismatch")
    ans={}
    for row in reader:
        ds=row.get("observation_date") or row.get("DATE")
        dt=day(ds)
        if dt>today or dt<today-timedelta(days=400):
            continue
        v=row.get(sid)
        if v in (None,"","."):
            continue
        val=float(v)
        if not math.isfinite(val) or not -5<=val<=40:
            raise ValueError("invalid rates or spread")
        if ds in ans and ans[ds]!=val:
            raise ValueError("conflicting FRED observations")
        ans[ds]=val
    if len(ans)<6:
        raise ValueError("insufficient FRED series")
    return dict(sorted(ans.items()))

def market(today):
    def one(s):
        params=urllib.parse.urlencode({"id":s,"cosd":(today-timedelta(days=395)).isoformat(),"coed":today.isoformat()})
        return series_parse(fetch(FRED+"?"+params,{"fred.stlouisfed.org"}),s,today)
    results=parallel(IDS,one)
    return {k:v for k,(v,e) in results.items() if not e}, {k:e for k,(v,e) in results.items() if e}

def market_now(data,today):
    out={}
    for k,rows in data.items():
        ds=list(rows)
        if (today-day(ds[-1])).days<=10:
            delta=round(100*(rows[ds[-1]]-rows[ds[-6]]),2)
            out[k]={"date":ds[-1],"v":rows[ds[-1]],"move5":delta,
                    "zone":1 if delta>=(20 if k.startswith("BAML") else 10) else -1 if delta<=-(20 if k.startswith("BAML") else 10) else 0}
    return out

def snapshot(state, markets,today):
    facts=sorted(state.get("facts",{}).values(),key=lambda x:x["date"])
    if not facts:
        return None
    tone=tone_on(state.get("docs",{}),today)
    return {"fact":facts[-1],"tone":tone,"market":market_now(markets,today),"asof":today.isoformat()}

def signal(old,new):
    reasons=[]
    a,b=old["fact"],new["fact"]
    if b["date"]>a["date"]:
        if abs(b["pe"]-a["pe"])>=0.5:
            reasons.append(("PER",f'선행 PER {a["pe"]:.1f}→{b["pe"]:.1f}배'))
        if a.get("eps_approx") and b.get("eps_approx") and abs(b["eps_approx"]/a["eps_approx"]-1)>=0.02:
            reasons.append(("EPS",f'추정 EPS {100*(b["eps_approx"]/a["eps_approx"]-1):+.1f}%'))
    x,y=old.get("tone"),new.get("tone")
    if x and y and y["date"]>=x["date"] and y["members"]!=x["members"]:
        if abs(y["score"]-x["score"])>=25 or (x["score"]*y["score"]<0):
            reasons.append(("TONE",f'연준 발언 자체 지수 {x["score"]:+.0f}→{y["score"]:+.0f}'))
    for k in ("DGS2","DFII10","BAMLC0A0CM","BAMLH0A0HYM2"):
        x,y=old["market"].get(k),new["market"].get(k)
        if x and y and y["date"]>x["date"] and y["zone"] and y["zone"]!=x["zone"]:
            reasons.append((k,f'{k} 최근 5거래일 {y["move5"]:+.1f}bp'))
    return reasons

def series_corr(facts,docs):
    pts=[]
    for f in facts:
        t=tone_on(docs,f["date"])
        if t is not None:
            pts.append((f["date"], f["pe"],t["score"]))
    out=[]
    # Compare matched publication changes, not trending levels or artificial daily fills.
    diffs=[(b[0],b[1]-a[1],b[2]-a[2]) for a,b in zip(pts,pts[1:])]
    for i in range(7,len(diffs)):
        win=diffs[max(0,i-12):i+1]
        if (day(win[-1][0])-day(win[0][0])).days>180:
            continue
        try:
            out.append((win[-1][0],statistics.correlation([x[1] for x in win],[x[2] for x in win])))
        except statistics.StatisticsError:
            pass
    return out

def changes(facts):
    last=facts[-1]; d=day(last["date"]); parts=[]
    for n, label in ((30,"1개월"),(90,"3개월"),(180,"6개월"),(365,"1년")):
        cutoff=d-timedelta(days=n)
        xs=[f for f in facts if day(f["date"])<=cutoff]
        if xs and (cutoff-day(xs[-1]["date"])).days<=45:
            parts.append(f'{label} {last["pe"]-xs[-1]["pe"]:+.1f}배')
        else:
            parts.append(label+" 미확인")
    return " / ".join(parts)

def render(state,data,new,out):
    try:
        import matplotlib
    except ImportError:
        subprocess.run([sys.executable,"-m","pip","install","--quiet","matplotlib==3.10.8"],check=True,timeout=100)
        import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    from matplotlib import font_manager as fm
    from matplotlib.ft2font import FT2Font
    def font():
        try:
            paths=subprocess.check_output(["fc-list",":lang=ko","-f","%{file}\n"],text=True,timeout=8).splitlines()
            for f in paths:
                if all(ord(c) in FT2Font(f).get_charmap() for c in "연준발언긴축완화추세금리회사채주가"):
                    fm.fontManager.addfont(f)
                    return fm.FontProperties(fname=f).get_name()
        except (OSError,subprocess.SubprocessError,ValueError,RuntimeError):
            pass
        return None
    family=font()
    if not family:
        subprocess.run(["sudo","-n","apt-get","-qq","update"],check=True,timeout=60)
        subprocess.run(["sudo","-n","apt-get","-qq","install","-y","--no-install-recommends","fonts-nanum"],check=True,timeout=60)
        family=font()
    if not family:
        raise RuntimeError("Korean chart font unavailable")
    plt.rcParams.update({"font.family":family,"axes.unicode_minus":False,"font.size":10})
    fs=sorted(state["facts"].values(),key=lambda x:x["date"])
    docs=state["docs"]
    fig,axes=plt.subplots(5,1,figsize=(10,15),layout="constrained")
    fig.suptitle("Warsh 반응함수 · 연준 발언과 S&P 500 평가 압력",fontsize=18,fontweight="bold")
    def line(ax, pairs, label, color, marker=None):
        if pairs:
            ax.plot([day(x[0]) for x in pairs],[x[1] for x in pairs],color=color,label=label,lw=1.6,marker=marker,ms=3)
    def fmt(ax):
        ax.grid(alpha=.2)
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4,maxticks=8))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
        ax.tick_params(axis="x",labelsize=9)
    def legends(ax,other=None):
        h,l=ax.get_legend_handles_labels()
        if other:
            a,b=other.get_legend_handles_labels(); h+=a;l+=b
        if h: ax.legend(h,l,loc="best",fontsize=9,frameon=False)
    a=axes[0]; b=a.twinx()
    line(a,[(f["date"],f["pe"]) for f in fs],"선행 PER (팩트셋 발표치)","#c81d32","o")
    td=sorted({r["date"] for r in docs.values()})
    tones=[(ds,tone_on(docs,ds)) for ds in td]
    line(b,[(ds,t["score"]) for ds,t in tones if t],"연준 이사회 자체 발언지수 (역축)","#222222","o")
    b.set_ylim(105,-105); b.axhline(0,color="#777777",lw=.6,ls="--")
    a.set_ylabel("PER (배)"); b.set_ylabel("매파 + / 비둘기파 -")
    a.set_title("① 연준 긴축 성향과 선행 PER · "+changes(fs),loc="left",fontsize=11)
    legends(a,b)
    a=axes[1]
    for k,l,c in (("DGS2","2년물","#2769ad"),("DGS10","10년물","#aa5a14"),("DFII10","10년물 실질","#303030")):
        line(a,list(data.get(k,{}).items()),l,c)
    a.set_title("② 미국 국채금리 및 실질금리",loc="left"); a.set_ylabel("%"); legends(a)
    a=axes[2]; b=a.twinx()
    line(a,[(f["date"],f["price"]) for f in fs if f.get("price") is not None],"S&P 500 보고서 종가","#2769ad","o")
    line(b,[(f["date"],f["eps_approx"]) for f in fs if f.get("eps_approx") is not None],"추정 EPS (종가 / PER, 근삿값)","#c81d32","o")
    a.set_title("③ 주가와 12개월 선행 이익 · 보고서 관측치",loc="left"); a.set_ylabel("지수"); b.set_ylabel("추정 EPS"); legends(a,b)
    a=axes[3]
    for k,l,c in (("BAMLC0A0CM","투자등급","#2769ad"),("BAMLH0A0HYM2","고수익채권","#c81d32")):
        line(a,list(data.get(k,{}).items()),l,c)
    a.set_title("④ 회사채 신용스프레드 (옵션조정)",loc="left");a.set_ylabel("%p");legends(a)
    a=axes[4]
    corr=series_corr(fs,docs)
    line(a,corr,"최대 13개 발표 변화의 이동 상관계수","#303030","o")
    a.set_ylim(-1.05,1.05);a.axhline(0,color="#888888",ls="--",lw=.8)
    a.set_title("⑤ 발언지수 변화와 선행 PER 변화의 상관관계",loc="left"); legends(a)
    if not corr: a.text(.5,.5,"유효 관측치 부족 · 상관관계 판정 보류",ha="center",va="center",transform=a.transAxes)
    for ax in axes: fmt(ax)
    fig.text(.01,.002,"자료: Federal Reserve Board, FactSet Earnings Insight, FRED / ICE BofA. 블룸버그 원본 아님. 주간 공개 발표치만 사용; 빈 자료 미보간. 상관관계는 인과관계 아님.",fontsize=8)
    fig.savefig(out,dpi=150,bbox_inches="tight",pad_inches=.12)
    plt.close(fig)
    if not Path(out).read_bytes().startswith(b"\x89PNG\r\n\x1a\n") or Path(out).stat().st_size>10_000_000:
        raise ValueError("invalid PNG")

def caption(new,reasons,old):
    f=new["fact"]; t=new["tone"]; m=new["market"]
    parts=["[Warsh 반응함수 · 증시 밸류에이션 압력]","■ "+" / ".join(x[1] for x in reasons)]
    parts.append(f'선행 PER {f["pe"]:.1f}배 ({f["date"]}, 팩트셋)')
    if t:
        parts.append(f'연준 이사회 자체 발언지수 {t["score"]:+.0f} (28일, {t["n"]}명, 최근 발언 {t["date"]})')
        prior=old.get("tone") or {}
        changed=[f'{k}: {prior.get("members",{}).get(k,"미확인")}→{v}' for k,v in t["members"].items() if prior.get("members",{}).get(k)!=v]
        if changed: parts.append("위원별 변화 (+1 긴축/-1 완화/0 혼재): "+", ".join(changed)[:175])
    else: parts.append("발언지수: 유효 발언 표본 부족")
    names={"DGS2":"2년물","DGS10":"10년물","DFII10":"10년 실질","BAMLC0A0CM":"투자등급","BAMLH0A0HYM2":"고수익채"}
    for k in IDS:
        if k in m:
            x=m[k];parts.append(f'{names[k]} {x["v"]:.2f}% ({x["date"]}, 5거래일 {x["move5"]:+.0f}bp)')
    pe_delta=f["pe"]-old["fact"]["pe"]
    ep0=old["fact"].get("eps_approx"); ep1=f.get("eps_approx")
    if pe_delta<0 and ep0 and ep1 and ep1>=ep0:
        why="이익 추정이 유지·개선돼도 평가배수가 낮아지는 흐름입니다. 금리·신용위험의 영향을 함께 확인합니다."
    elif ep0 and ep1 and ep1<ep0:
        why="이익 추정 하락도 동반돼 금리만으로 주가 변화를 설명할 수 없습니다."
    else:
        why="금리·발언·평가배수의 동반 변화 여부를 확인합니다. 원인 확정은 아닙니다."
    parts+=["해석: "+why,"연준 원문: "+FED+"/newsevents/speeches.htm","팩트셋: "+f["url"],"금리·신용: https://fred.stlouisfed.org/"]
    text="\n".join(parts)
    if len(text)>1024:
        text=text[:1018]+"…"
    return text

class State:
    def __init__(self):
        repo=os.environ["GITHUB_REPOSITORY"]
        self.url=f"https://api.github.com/repos/{repo}/contents/{STATE}"
        self.token=os.environ["VALUATION_GH_TOKEN"]
        self.sha=None
    def req(self,method="GET",payload=None):
        req=urllib.request.Request(self.url+("?ref=main" if method=="GET" else ""),
            data=json.dumps(payload).encode() if payload is not None else None,method=method,
            headers={"Authorization":"Bearer "+self.token,"Accept":"application/vnd.github+json","User-Agent":UA,
                     "X-GitHub-Api-Version":"2022-11-28","Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=20) as r:
            return json.loads(r.read())
    def load(self):
        try: obj=self.req()
        except urllib.error.HTTPError as e:
            if e.code==404: return {}
            raise
        self.sha=obj["sha"]
        data=json.loads(base64.b64decode(obj["content"]))
        if not isinstance(data,dict) or data.get("version")!=1:
            raise ValueError("invalid existing valuation state")
        return data
    def put(self,data):
        data["version"]=1
        payload={"message":"Update isolated Warsh valuation watch state","branch":"main",
                 "content":base64.b64encode(json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).decode()}
        if self.sha: payload["sha"]=self.sha
        obj=self.req("PUT",payload)
        self.sha=obj["content"]["sha"]
        if not self.sha: raise RuntimeError("state persistence unverified")

def tg_call(method,fields=None,photo=None):
    token=os.environ["TELEGRAM_BOT_TOKEN"].strip()
    if not token: raise RuntimeError("Telegram token missing")
    url=f"https://api.telegram.org/bot{token}/{method}"
    if photo is None:
        data=urllib.parse.urlencode(fields or {}).encode()
        req=urllib.request.Request(url,data=data,method="POST")
    else:
        boundary="warsh"+os.urandom(12).hex()
        chunks=[]
        for k,v in fields.items():
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="warsh_valuation.png"\r\nContent-Type: image/png\r\n\r\n'.encode(),photo,b"\r\n",f"--{boundary}--\r\n".encode()])
        req=urllib.request.Request(url,data=b"".join(chunks),method="POST",headers={"Content-Type":f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req,timeout=30) as r:
        obj=json.loads(r.read())
    if obj.get("ok") is not True: raise RuntimeError("Telegram response unverified")
    return obj["result"]

def route():
    expected=os.environ["EXPECTED_BOT_USERNAME"].strip().lstrip("@").lower()
    dest=os.environ["TELEGRAM_CHAT_ID"].strip()
    if not expected or not dest: raise RuntimeError("Telegram route missing")
    me=tg_call("getMe")
    if str(me.get("username","")).lower()!=expected: raise RuntimeError("bot identity mismatch")
    chat=tg_call("getChat",{"chat_id":dest})
    if not isinstance(chat.get("id"),int): raise RuntimeError("recipient id missing")
    if dest.lstrip("-").isdigit():
        if chat["id"]!=int(dest): raise RuntimeError("recipient mismatch")
    elif dest.startswith("@"):
        if str(chat.get("username","")).lower()!=dest[1:].lower(): raise RuntimeError("recipient mismatch")
    else: raise RuntimeError("recipient format invalid")
    return chat["id"]

def receipt(obj,dest):
    mid=obj.get("message_id")
    if type(mid) is not int or mid<=0 or obj.get("chat",{}).get("id")!=dest or not obj.get("photo"):
        raise RuntimeError("image delivery receipt unverified")
    return {"message_id":mid,"recipient_verified":True,"photo_verified":True,"at":utcnow()}

def key_for(new,reasons):
    axes=[]
    for name,_ in reasons:
        if name in ("PER","EPS"): axes.append((name,new["fact"]["date"]))
        elif name=="TONE": axes.append((name,new["tone"]["date"],new["tone"]["members"]))
        else: axes.append((name,new["market"][name]["date"],new["market"][name]["zone"]))
    return hashlib.sha256(json.dumps(axes,sort_keys=True).encode()).hexdigest()[:24]

def self_test():
    sample="November 20, 2026\nValuation: The forward 12-month P/E ratio for the S&P 500 is 17.1.\fThe bottom-up target price for the S&P 500 is 9,099.54, which is 26.8% above the closing price of 7,175.83."
    r=fact_text(sample,date(2026,11,20)); assert r["pe"]==17.1 and r["eps_approx"]==419.64
    try: fact_text(sample,date(2026,11,21))
    except ValueError: pass
    else: raise AssertionError("wrong report date accepted")
    assert score_text(["I preferred to raise the target range another quarter percentage point."])[0]==1
    assert score_text(["I favor cutting interest rates to support employment."])[0]==-1
    assert score_text(["Inflation was high and rates rose last year."])[0] is None
    assert score_text(["I would raise rates if inflation were to rise."])[0] is None
    assert score_text(["I do not support raising rates in this environment."])[0] is None
    docs={"a":{"date":"2026-11-10","speaker":"a","score":1,"url":"a"},"b":{"date":"2026-11-20","speaker":"b","score":-1,"url":"b"}}
    assert tone_on(docs,"2026-11-20")["score"]==0
    assert tone_on(docs,"2026-11-10") is None
    old={"fact":{"date":"2026-11-13","pe":18,"eps_approx":400},"tone":None,"market":{}}
    new={"fact":{"date":"2026-11-20","pe":17.1,"eps_approx":400},"tone":None,"market":{}}
    assert signal(old,new)==[("PER","선행 PER 18.0→17.1배")]
    assert signal(new,new)==[]
    assert receipt({"message_id":1,"chat":{"id":5},"photo":[{}]},5)["photo_verified"]
    try: receipt({"message_id":1,"chat":{"id":6},"photo":[{}]},5)
    except RuntimeError: pass
    else: raise AssertionError("wrong recipient accepted")
    print('{"warsh_valuation_regression":"passed","checks":"report-date,per,eps,explicit-tone,conditional,coverage,signal,dedup,recipient"}')

def main():
    self_test()
    if "--self-test" in sys.argv: return
    st=State(); s=st.load(); before=json.dumps(s,sort_keys=True)
    if s.get("pending"):
        raise RuntimeError("prior image delivery unconfirmed; no automatic resend")
    today=datetime.now(NY).date()
    fact_errors=collect_facts(s,today)
    try: speech_errors,speech_complete=collect_speeches(s,today)
    except Exception as e: speech_errors=[type(e).__name__]; speech_complete=False; s.setdefault("docs",{})
    data,market_errors=market(today)
    new=snapshot(s,data,today)
    old=s.get("baseline")
    fact_status="unverified"
    if new:
        f=new["fact"]; next_date=f.get("next_report")
        completed=today-timedelta(days=1) if today.weekday()==4 and datetime.now(NY).hour<18 else today
        friday=completed-timedelta(days=(completed.weekday()-4)%7)
        if next_date and day(next_date)>today:
            fact_status="official_skip_or_next_report_not_due"
        elif day(f["date"])>=friday-timedelta(days=1):
            fact_status="latest_weekly_report_verified"
    print(json.dumps({"fact_status":fact_status,"speech_recent_complete":speech_complete,"fact_dates":sorted(s.get("facts",{}))[-5:],"fact_count":len(s.get("facts",{})),
        "speech_count":len(s.get("docs",{})),"fact_errors":fact_errors,"speech_errors":speech_errors,
        "market_errors":market_errors,"snapshot":new},ensure_ascii=False))
    # Market and report source age are checked independently; gaps do not become zero.
    good=bool(new and new.get("tone") and len(s["facts"])>=2 and len(new["market"])==len(IDS)
        and (today-day(new["fact"]["date"])).days<=21 and fact_status!="unverified"
        and not market_errors and speech_complete)
    if not good:
        if json.dumps(s,sort_keys=True)!=before: st.put(s)
        print('{"valuation_status":"source_incomplete_or_insufficient","sent":false}')
        return
    if not old:
        # Real-data rendering and route preflight during bootstrap, without sending.
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/"chart.png";render(s,data,new,out)
            print(json.dumps({"chart":"real_data_png_verified","bytes":out.stat().st_size}))
        route()
        s["baseline"]=new;st.put(s)
        print('{"valuation_status":"initial_baseline_only","route_verified":true,"sent":false}')
        return
    if new["fact"]["date"]<old["fact"]["date"] or any(new["market"].get(k,{}).get("date","")<v["date"] for k,v in old["market"].items()):
        if json.dumps(s,sort_keys=True)!=before: st.put(s)
        print('{"valuation_status":"source_regression_held","sent":false}')
        return
    reasons=signal(old,new)
    # Require an additional official statement, not rolling-window expiry or historical backfill.
    if old.get("tone") and new.get("tone"):
        fresh=set(new["tone"].get("documents",[]))-set(old["tone"].get("documents",[]))
        if not any(doc_meta(u)[1]>=day(old["tone"]["date"]) for u in fresh):
            reasons=[x for x in reasons if x[0]!="TONE"]
    key=key_for(new,reasons)
    if not reasons or key in s.get("receipts",{}):
        # Do not overwrite a newer saved snapshot with older observations.
        if new["fact"]["date"]>=old["fact"]["date"] and all(new["market"].get(k,{}).get("date","")>=v["date"] for k,v in old["market"].items()):
            s["baseline"]=new
        if json.dumps(s,sort_keys=True)!=before: st.put(s)
        print('{"valuation_status":"no_new_material_event","sent":false}')
        return
    with tempfile.TemporaryDirectory() as td:
        out=Path(td)/"chart.png";render(s,data,new,out)
        photo=out.read_bytes()
    dest=route()
    text=caption(new,reasons,old)
    # Persist an uncertain-delivery lock before making the actual network request.
    s["pending"]={"key":key,"status":"inflight","snapshot":new,"at":utcnow()}
    st.put(s)
    try:
        result=tg_call("sendPhoto",{"chat_id":dest,"caption":text},photo)
        rec=receipt(result,dest)
    except urllib.error.HTTPError as e:
        if e.code in (400,401,403,404,413,429):
            s["pending"]=None;st.put(s)
            raise RuntimeError("Telegram explicitly rejected image request") from None
        raise RuntimeError("image delivery uncertain; locked against resend") from None
    except Exception:
        raise RuntimeError("image delivery uncertain; locked against resend") from None
    s.setdefault("receipts",{})[key]=rec
    s["pending"]=None;s["baseline"]=new
    st.put(s)
    print(json.dumps({"valuation_status":"confirmed_image_delivery","message_id":rec["message_id"],"recipient_verified":True,"photo_verified":True,"state_saved":True}))

if __name__=="__main__":
    try: main()
    except Exception as exc:
        # Avoid traceback of token-bearing urllib requests.
        print(json.dumps({"valuation_status":"failed","error_type":type(exc).__name__,
                          "safe_reason":str(exc) if type(exc) is RuntimeError and "http" not in str(exc).lower() else "see stage logs"},ensure_ascii=False),file=sys.stderr)
        sys.exit(1)
