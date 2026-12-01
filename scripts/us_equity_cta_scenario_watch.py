#!/usr/bin/env python3
"""Secondary Goldman US-equity CTA scenarios; separate from CFTC and Treasury."""
from __future__ import annotations
import argparse, datetime as dt, hashlib, html, json, os, re
from pathlib import Path
from urllib.parse import quote, urlparse, urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"out"
STATE=ROOT/"data/us_equity_cta_scenario_state.json"
STATUS=OUT/"us_equity_cta_scenario_status.json"
PENDING=OUT/"us_equity_cta_scenario_pending.json"
RECEIPT=OUT/"us_equity_cta_scenario_receipt.json"
EXPECTED_BOT="khs887900887900008879_bot"
NY=ZoneInfo("America/New_York")
KST=ZoneInfo("Asia/Seoul")
TRUSTED={"reuters.com","investing.com","marketwatch.com","cnbc.com","bloomberg.com",
         "qz.com","benzinga.com","finance.yahoo.com","hankyung.com",
         "mk.co.kr","edaily.co.kr","geukjin.com","tickmill.com","itiger.com","hkwdb.com",
         "hedgeweek.com","fa-mag.com","infomaxai.com","goldmansachs.com"}
NUM=r"(\d{1,4}(?:,\d{3})*(?:\.\d+)?)"
GLOBAL=re.compile(r"글로벌\s*주식(?:\s*기준)?[^0-9]{0,35}"+NUM+r"\s*억\s*달러")
US=re.compile(r"미국\s*주식(?:에서는|에서|으로는|에는)?[^0-9]{0,35}"+NUM+r"\s*억\s*달러")

def fetch(url, timeout=9):
    req=Request(url,headers={"User-Agent":"Mozilla/5.0 (khs-watch)", "Accept-Language":"ko,en;q=0.8"})
    with urlopen(req,timeout=timeout) as r:
        return r.geturl(),r.read(1600000).decode("utf-8","replace")

def publisher(url):
    host=(urlparse(url).hostname or "").lower().removeprefix("www.")
    if host in ("sg.finance.yahoo.com","finance.yahoo.com"):
        return "yahoo.com"
    return next((x for x in TRUSTED if host==x or host.endswith("."+x)),None)

def rss_discovery(reader=fetch):
    from email.utils import parsedate_to_datetime
    items={}
    query_buckets=[]
    feed_ok=0
    feed_failed=0
    queries=('"Goldman" "CTA" "flat tape" "buy"','"Eq Positioning and Key Levels" CTA',
             '"골드만삭스" "CTA" "횡보" "매수"',
             'Goldman systematic equity selling CTA repurchases',
             'Goldman prime brokerage hedge funds net buyers sellers US equities',
             'Goldman CTA systematic global equity flows cumulative selloff')
    for q in queries:
        bucket={}
        query_buckets.append(bucket)
        for url in ("https://www.bing.com/news/search?q="+quote(q)+"&format=rss",
                    "https://news.google.com/rss/search?q="+quote(q)+"&hl=ko&gl=KR&ceid=KR:ko"):
            try:
                _,xml=reader(url,timeout=7)
                root=ET.fromstring(xml)
                feed_ok+=1
                for item in root.findall(".//item")[:12]:
                    link=(item.findtext("link") or "").strip()
                    title=(item.findtext("title") or "")
                    if not link.startswith("https://") or not re.search("cta|골드만|Goldman|hedge funds?|systematic|automated|trend.follow|헤지펀드|퀀트",title,re.I):
                        continue
                    try:date=parsedate_to_datetime(item.findtext("pubDate")).date()
                    except (TypeError,ValueError,OverflowError):continue
                    items[link]=(link,date,title)
                    bucket[link]=items[link]
            except (OSError,ET.ParseError,ValueError,RuntimeError):
                feed_failed+=1
                continue
    # Direct dated public index is a single secondary publisher, not an
    # independent Goldman note. Expire this known 2026-11-17 index observation.
    now=dt.datetime.now(NY).date()
    if dt.date(2026,11,17)<=now<=dt.date(2026,11,24):
        url="https://geukjin.com/telegram"
        items.setdefault(url,(url,dt.date(2026,11,17),"YM리서치 11월17일 CTA 공개요약"))
    # Dated discovery seeds are URLs, not embedded observations; all numbers must
    # be parsed from a newly retrieved article. They expire after seven days.
    seeds=[
        ("2026-11-30","https://www.tickmill.com/blog/institutional-insights-goldman-sachs-the-global-government-puts"),
        ("2026-12-01","https://www-web.itiger.com/news/1163340851"),
        ("2026-12-01","https://www.hkwdb.com/en/news/1276570"),
        ("2026-11-27","https://www.marketwatch.com/story/stocks-are-poised-for-a-friday-jump-right-into-a-100-billion-wave-of-automated-selling-goldman-sachs-warns-aba6440f"),
        ("2026-11-27","https://finance.yahoo.com/markets/stocks/articles/stocks-poised-friday-jump-100-105400563.html"),
        ("2026-11-27","https://qz.com/goldman-sachs-automated-selling-100-billion-stocks-112726"),
        ("2026-11-30","https://hedgeweek.com/news/hedge-funds-return-to-buying-us-equities-after-month-long-selloff"),
        ("2026-11-30","https://www.fa-mag.com/news/goldman-says-hedge-funds-return-to-buying-u-s--stocks-after-month-89367.html"),
        ("2026-12-01","https://en.infomaxai.com/news/articleView.html?idxno=150976"),
    ]
    fresh=[(url,dt.date.fromisoformat(day),"dated public report") for day,url in seeds
           if 0<=(now-dt.date.fromisoformat(day)).days<=7]
    merged={url:(url,day,title) for url,day,title in fresh}
    # Fairly interleave each search axis so earlier full-scenario queries
    # cannot use the entire article budget before weekly-flow queries.
    # Within each axis prioritize newest publications and usable direct links.
    ordered=[sorted(b.values(),key=lambda x:(bool(publisher(x[0])),x[1]),reverse=True)
             for b in query_buckets]
    for i in range(max((len(b) for b in ordered),default=0)):
        for bucket in ordered:
            if i<len(bucket):
                item=bucket[i]
                if 0<=(now-item[1]).days<=7:
                    merged.setdefault(item[0],item)
    for url,item in items.items():
        if 0<=(now-item[1]).days<=7:
            merged.setdefault(url,item)
    print(f"cta_public_feeds_ok={feed_ok} failed={feed_failed} candidates={len(merged)}")
    return list(merged.values())[:30]


def datetime_month(s):
    names=("jan","feb","mar","apr","may","jun","jul","aug","sep","oct","nov","dec")
    return names.index(s[:3].lower())+1

def parse_note(text,published):
    text=" ".join(html.unescape(text or "").split())
    if not re.search(r"(?:골드만삭스|Goldman Sachs)",text,re.I) or not re.search("CTA",text,re.I):
        return None
    dated=re.search(r"11월\s*17일\s*골드만삭스",text)
    # Report date must be in body; publication metadata is not an observed CTA date.
    if dated and published.year==2026:
        report=dt.date(2026,11,17)
    else:
        pattern=re.search(r"(20\d{2}-\d{2}-\d{2}).{0,90}(?:Goldman|골드만)",text,re.I)
        report=None
        if pattern:
            try:report=dt.date.fromisoformat(pattern.group(1))
            except ValueError:pass
        if report is None:
            named=re.search(
                r"(?:Goldman Sachs.{0,110}?)?\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|"
                r"May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|"
                r"Nov(?:ember)?|Dec(?:ember)?)\.?\s*(\d{1,2}),?\s*(20\d{2})\b",
                text,re.I)
            if named:
                try:
                    month=datetime_month(named.group(1))
                    report=dt.date(int(named.group(3)),month,int(named.group(2)))
                except ValueError:pass
        if report is None:return None
    if not 0<=(published-report).days<=7:
        return None
    start=re.search(r"향후\s*1\s*주일.{0,80}(?:CTA|수급)|over\s+the\s+next\s+1\s+week",text,re.I)
    if not start:return None
    remainder=text[start.end():]
    stop=re.search(r"향후\s*1\s*개월|over\s+the\s+next\s+1\s+month",remainder,re.I)
    if not stop:return None
    week=remainder[:stop.start()][:1900]
    month=remainder[stop.start():stop.start()+750]
    pats={"up":r"상승할\s*경우|상승\s*시|Up\s*tape",
          "flat":r"횡보하는\s*상황에서도|횡보\s*시|Flat\s*tape",
          "down":r"하락\s*시나리오에서는|하락\s*시|Down\s*tape"}
    hit={k:re.search(v,week,re.I) for k,v in pats.items()}
    if any(v is None for v in hit.values()):return None
    u,f,d=(hit[k].start() for k in ("up","flat","down"))
    if not u<f<d:return None
    chunks={"up":week[u:f],"flat":week[f:d],"down":week[d:]}
    result={}
    for key,chunk in chunks.items():
        g,s=GLOBAL.search(chunk),US.search(chunk)
        if g and s:
            numbers=[float(v.group(1).replace(",",""))/10 for v in (g,s)]
        else:
            figs=re.findall(r"\$\s*(\d+(?:\.\d+)?)\s*(?:bn|billion)",chunk,re.I)
            if len(figs)<2 or not re.search(r"\bUS\b|\bU\.S\.\b",chunk,re.I):return None
            numbers=[float(figs[0]),float(figs[1])]
        if not all(0<x<500 for x in numbers):return None
        sign=-1 if key=="down" else 1
        result[key]=[round(sign*n,2) for n in numbers]
    up_mark=re.search(r"(?:상승\s*시|up tape)",month,re.I)
    down_mark=re.search(r"(?:하락\s*시|down tape)",month,re.I)
    if not up_mark or not down_mark or down_mark.start()<=up_mark.start():return None
    up=month[up_mark.start():down_mark.start()]
    down=month[down_mark.start():down_mark.start()+220]
    def monthly(s):
        m=re.search(NUM+r"\s*억\s*달러",s)
        if m:return float(m.group(1).replace(",",""))/10
        m=re.search(r"\$\s*(\d+(?:\.\d+)?)\s*(?:bn|billion)",s,re.I)
        return float(m.group(1)) if m else None
    a,b=monthly(up),monthly(down)
    if a is None or b is None or not(0<a<500 and 0<b<500):return None
    return {"report":report.isoformat(),"week":result,
            "month":{"up_global":round(a,2),"down_global":-round(b,2)}}

def semantic_key(e):
    return hashlib.sha256(json.dumps(e,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def collect(*,today=None, discovery=rss_discovery, reader=fetch):
    today=today or dt.datetime.now(NY).date()
    votes={}
    counters={"candidate":0,"parsed":0,"publishers":0}
    for url,pub,title in discovery():
        if not 0<=(today-pub).days<=7 or not publisher(url):continue
        counters["candidate"]+=1
        try:
            final,raw=reader(url,timeout=9)
            dom=publisher(final)
            if not dom:continue
            soup=BeautifulSoup(raw,"html.parser")
            for tag in soup(["script","style","nav","footer"]):tag.decompose()
            body=(soup.find("article") or soup.find("main") or soup).get_text(" ",strip=True)
            note=parse_note(body,pub)
            if note is None:continue
            counters["parsed"]+=1
            votes.setdefault(semantic_key(note),{})[dom]=(final,note,body[:3000])
        except (OSError,ValueError,RuntimeError,TypeError):
            continue
    candidates=[]
    for key,by_domain in votes.items():
        bodies={hashlib.sha256(" ".join(obj[2].split()).encode()).hexdigest()
                for obj in by_domain.values()}
        note=next(iter(by_domain.values()))[1]
        if len(by_domain)>=2 and len(bodies)>=2:
            candidates.append((2,note["report"],key,by_domain,note))
        elif len(by_domain)==1:
            candidates.append((1,note["report"],key,by_domain,note))
    # Inconsistent publishers quoting the same report must not generate even
    # a one-source preliminary direction alert.
    if len(votes)>=2:
        all_dates={next(iter(x.values()))[1]["report"] for x in votes.values()}
        if len(all_dates)==1:
            return {"status":"withheld","reason":"같은 골드만삭스 기준일에 상충하는 시나리오 수치",
                    "diagnostics":counters}
    if not candidates:
        return {"status":"withheld","reason":"기준일·전망치 검증 가능한 공개 기사 미확보",
                "diagnostics":counters}
    tier,_,key,by_domain,note=max(candidates)
    counters["publishers"]=len(by_domain)
    level="verified_secondary" if tier==2 else "reported_single"
    return {"status":level,"key":level+":"+key,"note":note,
            "sources":[v[0] for v in by_domain.values()],"diagnostics":counters}



# These supplemental signals are separate from the full 1W/1M scenario table.
# A press report on Goldman model estimates is NOT an actual CTA trade tape.
_MONEY = r"\$\s*(\d+(?:\.\d+)?)\s*(?:billion|bn|B)\b"
_MONTHS = r"January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
_WORDS={"one":1,"two":2,"three":3,"four":4,"fifth":5,"five":5,"fourth":4,
        "six":6,"seven":7,"eight":8,"nine":9,"ten":10,"eleven":11,"eleventh":11,
        "sixth":6,"seventh":7,"eighth":8,"ninth":9,"tenth":10,
        "twelfth":12,"twelve":12}
_COUNT=r"(?:\d{1,2}(?:st|nd|rd|th)?|"+ "|".join(_WORDS)+r")"
_US=r"(?:U\.?\s*S\.?|American|United States)"
_NET=r"net\s+(buyers?|sellers?|bought|buying|sold|selling|purchases?|sales?)"

def _clean(text):
    return " ".join(html.unescape(text or "").replace("’","'").split())

def _day_before(pub, month, day, year=None):
    try:
        y=int(year) if year else pub.year
        if not year and month>pub.month:y-=1
        val=dt.date(y,month,int(day))
        return val if 0<=(pub-val).days<=10 else None
    except (ValueError,TypeError):return None

def _weekly_reference(text,pub):
    prefix=r"week\s+(?:ending(?:\s+on)?|ended|through|to|ended\s+on)\s+(?:the\s+)?"
    m=re.search(prefix+r"("+_MONTHS+r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(20\d{2}))?",text,re.I)
    if m:return _day_before(pub,datetime_month(m.group(1)),m.group(2),m.group(3))
    m=re.search(prefix+r"(\d{1,2})(?:st|nd|rd|th)?\s+("+_MONTHS+r")\.?(?:\s+(20\d{2}))?",text,re.I)
    if m:return _day_before(pub,datetime_month(m.group(2)),m.group(1),m.group(3))
    m=re.search(prefix+r"(\d{1,2})(?:st|nd|rd|th)\b",text,re.I)
    if m:
        # A day-only statement is accepted only if its unique nearby date is
        # within the preceding ten days, including month rollover.
        matches=[pub-dt.timedelta(days=i) for i in range(11)
                 if (pub-dt.timedelta(days=i)).day==int(m.group(1))]
        if len(matches)==1:return matches[0]
    return None

def _signed(word):
    return -1 if re.search(r"sell|sold|sale",word,re.I) else 1

def _count(value):
    if value.lower() in _WORDS:return _WORDS[value.lower()]
    m=re.match(r"\d+",value)
    return int(m.group()) if m else None

def _streaks(text):
    # Optional evidence: keep geography and product scope in the same clause.
    # A single report's streak counts are not extrapolated into other regions.
    parts=re.split(r"(?<=[.!?])\s+(?=[A-Z])|;\s+",text)
    out={}
    for part in parts:
        if len(part)>700:continue
        scopes=[]
        if re.search(r"\bindex\b|\bindices\b|\bETF",part,re.I):
            scopes.append("index_etf")
        if re.search(r"\bglobal(?:ly)?\b|\binternational markets\b|on a global scale",part,re.I):
            if re.search(r"single stocks|individual stocks|individual equities",part,re.I):
                scopes.append("global_single")
            else:scopes.append("global")
        for scope in scopes:
            # require both a directional word and an explicit consecutive count
            near=re.search(r"\b("+_COUNT+r")[-\s]+(?:consecutive|straight|successive)[-\s]+weeks?\b",part,re.I)
            if not near:
                near=re.search(r"\b("+_COUNT+r")\s+week(?:s)?\s+(?:in a row|running)\b",part,re.I)
            if not near:continue
            n=_count(near.group(1))
            if not n or n>52:continue
            if scope=="index_etf":
                if not re.search(r"net\s+(?:buy|bought|purchases?|inflows)|buying|bought",part,re.I):continue
                out["index_etf_buy_weeks"]=n
            elif scope=="global_single":
                if re.search(r"net\s+(?:sell|sold|sales?)|selling",part,re.I):
                    out["global_single_sell_weeks"]=n
            elif scope=="global":
                if re.search(r"net\s+(?:sell|sold|sales?)|selling",part,re.I):
                    out["global_sell_weeks"]=n
    # Common two-clause summaries with both global and single-stock counts.
    m=re.search(r"(?:globally|on a global scale|global(?:ly)?[,]?\s+hedge funds)[^.;]{0,160}?"
                r"net\s+sell(?:ers|ing)[^.;]{0,80}?\b("+_COUNT+r")[-\s]+(?:consecutive|straight|successive)[-\s]+weeks?",text,re.I)
    if m:out["global_sell_weeks"]=_count(m.group(1))
    m=re.search(r"(?:global(?:ly)?\s+)?(?:single stocks|individual stocks|individual equities)"
                r"[^.;]{0,120}?(?:net\s+sold|net\s+selling|net\s+sales?|net\s+selloff)"
                r"[^.;]{0,80}?\b("+_COUNT+r")[-\s]+(?:consecutive|straight|successive)[-\s]+weeks?",text,re.I)
    # Do not assume that an unqualified US single-stock sentence is global.
    if m and re.search(r"global|international",text[max(0,m.start()-160):m.start()+25],re.I):
        out["global_single_sell_weeks"]=_count(m.group(1))
    return {k:v for k,v in out.items() if type(v) is int and 1<=v<=52}

def parse_hedge_week(text,pub):
    text=_clean(text)
    if not (re.search(r"Goldman(?: Sachs|'s)",text,re.I) and
            re.search(r"prime[- ]broker(?:age)?|prime desk",text,re.I) and
            re.search(r"hedge funds?|fund managers",text,re.I)):return None
    ref=_weekly_reference(text,pub)
    if not ref:return None
    # Regional direction must be stated explicitly: global net selling does not
    # establish US net selling. Preserve the same observation date.
    m=re.search(_NET+r"\s+(?:of\s+|in\s+)?"+_US+r"\s+(?:equities|stocks|shares)",text,re.I)
    if not m:
        m=re.search(r"hedge funds?[^.;]{0,100}?\b"+_NET+r"\b[^.;]{0,65}?"+_US+r"\s+(?:equities|stocks|shares)",text,re.I)
    if not m:return None
    direction=_signed(m.group(1))
    zmatch=re.search(r"(\d+(?:\.\d+)?)\s+standard deviations?\s+(above|below|higher than|lower than)"
                     r"[^.;]{0,25}(?:one[- ]year|1[- ]year|12[- ]month)\s+average",text,re.I)
    z=None
    if zmatch:
        z=round(float(zmatch.group(1))*(-1 if zmatch.group(2).lower() in ("below","lower than") else 1),3)
        if abs(z)>10:return None
    core={"kind":"hedge_week","reference":ref.isoformat(),"direction":direction}
    if z is not None:core["z"]=z
    metrics=_streaks(text)
    if re.search(r"(?:first time in (?:a month|four weeks)|first in (?:a month|four weeks)|"
                 r"after (?:four|4) (?:consecutive )?weeks? of (?:net )?selling|"
                 r"ending (?:a )?four[- ]week (?:selling|selloff))",text,re.I) and direction==1:
        metrics["buy_after_selling"]=True
    if re.search(r"(?:individual|single)\s+stocks?[^.;]{0,85}"
                 r"(?:modest(?:ly)?\s+(?:net\s+)?(?:buying|bought|net inflows)|"
                 r"(?:modest|small)\s+net\s+(?:purchases|buying|inflows))",text,re.I):
        metrics["us_single_modest_buy"]=True
    if re.search(r"(?:continued|continue|persistent|ongoing)\s+(?:ETF\s+shorting|short selling of ETFs|"
                 r"to short ETFs)|short selling of ETFs continued",text,re.I):
        metrics["etf_shorting_continues"]=True
    return {"core":core,"metrics":metrics}

def parse_systematic(text,pub):
    text=_clean(text)
    if not (re.search(r"Goldman Sachs|\bGoldman's\b",text,re.I) and
            re.search(r"\bsystematic\b|\bquant(?:itative)?\b",text,re.I) and
            re.search(r"\bCTAs?\b",text,re.I)):return []
    found=[]
    start=r"(?:since\s+(?:late\s+|early\s+|the start of (?:this|the) selling trend in\s+)?|"
    start+=r"(?:initiated|began|started|start of this selling trend)\s+in\s+)"
    month=re.search(start+r"("+_MONTHS+r")\b",text,re.I)
    if month:
        # Scope is explicit: overall systematic sales, then the CTA subset.
        # Match in the same short passage rather than guessing from two unrelated amounts.
        patterns=[
            _MONEY+r"\s+(?:in\s+)?global equit(?:y|ies)[^.;]{0,120}?(?:sell(?:ing|[- ]?off| wave)|sales?)[^.;]{0,110}?(?:including|of which)\s*"+_MONEY+r"\s+(?:from|by)\s+CTAs?",
            r"(?:systematic strategies|systematic funds)[^.;]{0,120}?(?:unloaded|sold|sales of|selling)[^.;]{0,45}?"+_MONEY+r"[^.;]{0,100}?global equit(?:y|ies)[^.;]{0,80}?"+_MONEY+r"\s+(?:from|by)\s+CTAs?",
            r"(?:total|scale of)[^.;]{0,100}?global equity[^.;]{0,120}?(?:reach(?:ed)?|hit|of)\s*"+_MONEY+r"[^.;]{0,100}?(?:CTAs?|CTA)[^.;]{0,60}?(?:contribut(?:ed|ing)|account(?:ed|ing) for)[^.;]{0,30}?"+_MONEY,
            r"(?:total|scale of)[^.;]{0,100}?(?:selling|trading volume)[^.;]{0,80}?(?:reach(?:ed)?|hit)\s*"+_MONEY+r"[^.;]{0,100}?(?:CTAs?|CTA)[^.;]{0,60}?(?:contribut(?:ed|ing)|account(?:ed|ing) for)[^.;]{0,30}?"+_MONEY,
        ]
        pair=next((m for pat in patterns if (m:=re.search(pat,text,re.I))),None)
        if pair:
            total,cta=map(float,pair.groups())
            if 0<cta<=total<=2000:
                mo=datetime_month(month.group(1))
                yr=pub.year-(mo>pub.month)
                found.append({"core":{"kind":"systematic_cumulative","since":f"{yr}-{mo:02d}",
                                      "total_bn":total,"cta_bn":cta},"metrics":{}})
    # Explicit matched two-standard-deviation up/down outcomes. Do not assume
    # one-month horizon if the report has not specified it.
    m=re.search(r"(?:2|two)[- ]standard[- ]deviation(?:s)?\s+(?:rise|increase|rally)"
                r"[^.;]{0,120}?"+_MONEY+r"[^.;]{0,150}?(?:decline|fall|drop)"
                r"[^.;]{0,100}?"+_MONEY,text,re.I)
    if not m:
        m=re.search(r"(?:rise|increase|rally)\s+of\s+(?:2|two)\s+standard deviations?"
                    r"[^.;]{0,150}?"+_MONEY+r"[^.;]{0,150}?(?:decline|fall|drop)"
                    r"[^.;]{0,100}?"+_MONEY,text,re.I)
    if (m and re.search(r"same magnitude|same size|equivalent|symmetr",m.group(),re.I)
            and re.search(r"buy|repurchas",text[m.start():m.end()+100],re.I)
            and re.search(r"sell|sale",text[m.start():m.end()+100],re.I)):
        u,d=map(float,m.groups())
        if 0<u<=1000 and 0<d<=1000:
            found.append({"core":{"kind":"systematic_asymmetry","up_bn":u,"down_bn":d,
                                   "shock_sd":2},"metrics":{}})
    # Last-week and next-week projected sales are not the cumulative CTA totals.
    last=re.search(r"(?:sold|sales(?:\s+of)?|selling)[^.;]{0,35}?"+_MONEY+
                   r"[^.;]{0,80}?(?:prior|past|last)\s+(?:one\s+)?week",text,re.I)
    if not last:
        last=re.search(_MONEY+r"\s+(?:of\s+)?global equity sales\s+in\s+the\s+last\s+(?:one\s+)?week",text,re.I)
    upcoming=re.search(_MONEY+r"[^.;]{0,55}?(?:upcoming\s+for\s+the\s+next|(?:over|in|during)\s+the\s+(?:coming|next))\s+(?:one\s+)?week",text,re.I)
    # Only assert the forward direction if the surrounding text says selling,
    # and explicitly says it is a forecast.
    ending=re.search(r"(?:early|opening days of)\s+("+_MONTHS+r")\b",text,re.I)
    if (last and upcoming and ending and
        re.search(r"repurchases|net buyers|small purchases|replenishment",text,re.I)
        and re.search(r"baseline scenario|base case|baseline tape",text,re.I)):
        l,n=float(last.group(1)),float(upcoming.group(1))
        if 0<l<=1000 and 0<n<=1000:
            mo=datetime_month(ending.group(1));yr=pub.year+(mo<pub.month)
            found.append({"core":{"kind":"systematic_forward","last_week_sell_bn":l,
                                   "next_week_sell_bn":n,"baseline_buy_month":f"{yr}-{mo:02d}"},
                          "metrics":{}})
    return found

def _news_identity(core):
    return "flows:"+semantic_key(core)

def collect_flow_news(*,today,discovery,reader):
    groups={}
    counters={"candidates":0,"readable":0,"parsed":0}
    for url,pub,title in discovery():
        if not 0<=(today-pub).days<=7:continue
        host=(urlparse(url).hostname or "").lower()
        # RSS redirect URLs are only discovery transports. Never trust their
        # text/domain; require the final article URL to be an allowed publisher.
        if not publisher(url) and host not in ("news.google.com","www.bing.com","bing.com"):continue
        counters["candidates"]+=1
        try:
            final,raw=reader(url,timeout=9)
            dom=publisher(final)
            if not dom:continue
            soup=BeautifulSoup(raw,"html.parser")
            for tag in soup(["script","style","nav","footer"]):tag.decompose()
            body=_clean((soup.find("article") or soup.find("main") or soup).get_text(" ",strip=True))
            if not body:continue
            counters["readable"]+=1
            events=parse_systematic(body,pub)
            hedge=parse_hedge_week(body,pub)
            if hedge:events.append(hedge)
            for event in events:
                counters["parsed"]+=1
                key=_news_identity(event["core"])
                # Reprints of the known Bloomberg and MarketWatch stories
                # are not independent datasets or separate new events.
                origin=("bloomberg.com" if dom=="fa-mag.com" or
                        re.search(r"provided by Bloomberg News",body,re.I) else
                        "marketwatch.com" if (dom=="yahoo.com" or dom=="qz.com") and "MarketWatch" in body else dom)
                groups.setdefault(key,{})[origin]={"source":final,"pub":pub.isoformat(),
                                                   "core":event["core"],"metrics":event["metrics"]}
        except (OSError,ValueError,TypeError,RuntimeError,AttributeError):
            continue
    candidates=[]
    for key,items in groups.items():
        reports=list(items.values());core=reports[0]["core"]
        # For optional metrics, hold an explicitly contradictory value.
        metric_votes={}
        for item in reports:
            for k,v in item["metrics"].items():metric_votes.setdefault(k,set()).add(v)
        metrics={k:next(iter(v)) for k,v in metric_votes.items() if len(v)==1}
        candidates.append({"key":key,"core":core,"metrics":metrics,
                           "sources":[i["source"] for i in reports],
                           "publications":sorted({i["pub"] for i in reports}),
                           "stage":"multiple_reports" if len(reports)>=2 else "single_report"})
    # Never publish conflicting same-week US directions/z-scores or conflicting
    # cumulative estimates for the same starting period in one execution.
    buckets={}
    for event in candidates:
        c=event["core"]
        bucket=(c["kind"],c.get("reference") or c.get("since") or "")
        buckets.setdefault(bucket,[]).append(event)
    accepted=[]
    for bucket,items in buckets.items():
        if bucket[0]=="hedge_week":
            # A report with no standardized value can corroborate direction
            # but not fabricate a second source for the numeric z-score.
            directions={x["core"]["direction"] for x in items}
            zs={x["core"]["z"] for x in items if "z" in x["core"]}
            if len(directions)!=1 or len(zs)>1:continue
            ranked=sorted(items,key=lambda x:("z" in x["core"],len(x["sources"])),reverse=True)
            accepted.append(ranked[0])
        elif len(items)==1:
            accepted.append(items[0])
    # Latest explicitly dated hedge week only; publication metadata is not
    # the observation date for the systematic cumulative/model reports.
    latest=max((x["core"]["reference"] for x in accepted if x["core"]["kind"]=="hedge_week"),default=None)
    accepted=[x for x in accepted if x["core"]["kind"]!="hedge_week" or x["core"]["reference"]==latest]
    return accepted,counters

def render_flow_news(event,rate=None,fxdate=None):
    c=event["core"];m=event["metrics"];kind=c["kind"]
    def money(v):
        return f"{abs(v)*10:,.0f}억달러({format_won(v,rate)})"
    prefix="[복수 보도 수치 일치]" if event["stage"]=="multiple_reports" else "[단일 보도·미확정]"
    if kind=="hedge_week":
        direction="순매수" if c["direction"]>0 else "순매도"
        title="헤지펀드 미국 주식 "+direction+(" 전환" if m.get("buy_after_selling") else "")
        rows=[f"• 관측주간 종료일: {c['reference']} · GS 프라임브로커리지 고객 거래",
              f"• 미국 주식: {direction}"+(f" · 1년 평균 대비 {c['z']:+.2f}표준편차(매매 강도)" if "z" in c else ""),
              "• 달러 순매매액 미공개: 표준편차를 거래금액으로 환산하지 않음"]
        labels={"index_etf_buy_weeks":"지수·ETF 연속 순매수",
                "global_sell_weeks":"글로벌 주식 연속 순매도",
                "global_single_sell_weeks":"글로벌 개별주식 연속 순매도"}
        rows.extend(f"• {label}: {m[key]}주" for key,label in labels.items() if key in m)
        if m.get("us_single_modest_buy"):rows.append("• 미국 개별 주식: 소폭 매수 보도")
        if m.get("etf_shorting_continues"):rows.append("• ETF 공매도도 지속: 매수와 헤지 병존")
        rows.append("• 판정: 미국 순매수와 글로벌 순매도는 분리; 광범위한 위험선호 회복·주가 상승 확정 아님")
    elif kind=="systematic_cumulative":
        title="글로벌 규칙 기반 전략 누적 매도"
        rows=[f"• 기간: {c['since']} 이후(정확한 관측 종료일 미공개)",
              f"• 전체 규칙 기반 전략: {money(c['total_bn'])} 매도 추정",
              f"• 그중 CTA: {money(c['cta_bn'])} 매도 추정",
              "• 전체 매도와 CTA 하위집단을 합산하지 않음; 거래 체결 원자료 아님"]
    elif kind=="systematic_asymmetry":
        title="규칙 기반 전략 매수·매도 비대칭"
        rows=[f"• +{c['shock_sd']}표준편차 반등: {money(c['up_bn'])} 매수 예상",
              f"• -{c['shock_sd']}표준편차 하락: {money(c['down_bn'])} 매도 예상",
              f"• 예상 매수/매도 규모: {c['up_bn']/c['down_bn']:.2f}배",
              "• 모형 시나리오·기간 미공개; CTA 단독 수치나 실제 자금 유입으로 해석 금지"]
    else:
        title="규칙 기반 전략 매도 종료·재매수 전망"
        rows=[f"• 직전 1주 매도 추정 {money(c['last_week_sell_bn'])}",
              f"• 향후 1주 추가 매도 전망 {money(c['next_week_sell_bn'])}",
              f"• 기본 시나리오: {c['baseline_buy_month']} 초 소규모 재매수 전망",
              "• 매도 종료 시점은 전망, 실제 매수 전환 확인 전"]
    return "\n".join([f"<b>{prefix} {title}</b>",
                      "• 보도일: "+", ".join(event["publications"])+" · GS 고객 전용 원문 미확인",
                      *rows,
                      ("• 환율: "+str(fxdate)+" 한국은행 1달러="+str(rate)+"원" if rate else
                       "• 원화 환산: 해당일 한국은행 환율 미확인 시 보류") if kind!="hedge_week" else "",
                      "• 출처: "+" / ".join('<a href="'+html.escape(u,quote=True)+'">보도'+str(i+1)+'</a>'
                                          for i,u in enumerate(event["sources"][:3])),
                      "• 동일 GS 모델·프라임 자료의 복수 보도이며 독립 원자료 검증은 아님"])

def format_won(bn,rate):
    if rate is None:return "원화 환산 보류"
    from decimal import Decimal,ROUND_HALF_UP
    amount=(Decimal(str(abs(bn)))*Decimal(str(rate))*10).quantize(Decimal("1"),rounding=ROUND_HALF_UP)
    jo,eok=divmod(int(amount),10000)
    return "약 "+(f"{jo:,}조 {eok:,}억원" if jo and eok else
                  f"{jo:,}조원" if jo else f"{eok:,}억원")

def rate_for_today(today):
    try:
        from us_positioning_fx import collect_fx,checked_fx
        class Reader:
            def get(self,url,*,evidence_url=None):return fetch(url)[1]
        snapshot=checked_fx(collect_fx(Reader(),today.isoformat()),today.isoformat())
        return (snapshot["krw_per_usd"],snapshot["date"]) if snapshot else (None,None)
    except Exception:return (None,None)

def render(data,rate=None,fxdate=None):
    n=data["note"];w=n["week"];m=n["month"]
    def fmt(v):
        return ("+" if v>0 else "-" if v<0 else "")+f"{abs(v)*10:,.0f}억달러({format_won(v,rate)})"
    bias="횡보에도 매수 우위 전망" if w["flat"][1]>0 else "횡보에서도 매도 위험"
    preliminary=data["status"]=="reported_single"
    stage="[미국 주식 CTA 단일 보도 선행경보·미확정]" if preliminary else "[미국 주식 CTA 보도 교차확인 경보]"
    provenance=("단일 공개 보도·골드만삭스 원본 미확인" if preliminary else
                "서로 다른 공개 발행처 2곳 수치 일치·골드만삭스 원본 미확인")
    lines=[
        f"<b>{stage} {bias}</b>",
        f"• 보고 기준일 {n['report']} · {provenance}",
        f"• 미국 주식 1주일: 상승 {fmt(w['up'][1])} / 횡보 {fmt(w['flat'][1])} / 하락 {fmt(w['down'][1])}",
        f"• 글로벌 주식 1주일: 상승 {fmt(w['up'][0])} / 횡보 {fmt(w['flat'][0])} / 하락 {fmt(w['down'][0])}",
        f"• 글로벌 주식 1개월: 상승 {fmt(m['up_global'])} / 하락 {fmt(m['down_global'])}",
        "• 실제 체결된 CTA 매수·매도가 아니라 모델 예상 수급; 1주일과 1개월을 혼동하지 않음",
        "• CFTC Leveraged Funds는 별도 모집단이며 골드만삭스의 CTA 원본 수치와 동일시하지 않음",
        f"• 환율: 한국은행 {fxdate} 1달러={rate}원" if rate else "• 원화 환산: 한국은행 동일 날짜 자료 미확인",
        "• 판정: 가격·모멘텀 개선 여부 추가 확인 전, 상승 추세 확정 불가",
        "• 출처: "+" / ".join('<a href="'+html.escape(url,quote=True)+'">공개보도'+str(i+1)+'</a>'
                                for i,url in enumerate(data["sources"][:3])),
    ]
    result="\n".join(lines)
    if len(result)>3900:raise ValueError("Telegram payload too large")
    return result

def read_state(path):
    if not path.exists():return {"sent_keys":[]}
    state=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state,dict) or not isinstance(state.get("sent_keys"),list):
        raise ValueError("Existing CTA state invalid; refuse reset")
    return state

def send(text):
    token=os.environ.get("TELEGRAM_BOT_TOKEN","").strip()
    chat=os.environ.get("TELEGRAM_CHAT_ID","").strip()
    if not token or not chat:raise RuntimeError("Existing Telegram credentials absent")
    who=json.loads(fetch("https://api.telegram.org/bot"+token+"/getMe")[1])
    bot=(who.get("result") or {}).get("username")
    expected=os.environ.get("EXPECTED_TELEGRAM_BOT_USERNAME",EXPECTED_BOT)
    if not who.get("ok") or str(bot).lower()!=expected.lower():
        raise RuntimeError("Telegram bot does not match existing US Positioning route")
    req=Request("https://api.telegram.org/bot"+token+"/sendMessage",
        data=urlencode({"chat_id":chat,"text":text,"parse_mode":"HTML",
                        "disable_web_page_preview":"true"}).encode(),method="POST")
    # No retry: an accepted response can time out locally.
    with urlopen(req,timeout=30) as response:
        payload=json.loads(response.read().decode())
    obj=payload.get("result") or {}
    msgid=obj.get("message_id")
    remote=obj.get("chat") or {}
    rid=remote.get("id")
    match=(str(rid)==chat if chat.lstrip("-").isdigit() else
           str(remote.get("username","")).lower()==chat[1:].lower() if chat.startswith("@") else False)
    if not payload.get("ok") or type(msgid)!=int or msgid<=0 or type(rid)!=int or not match:
        raise RuntimeError("Telegram delivery or target not confirmed")
    return {"bot_username":bot,"chat_id_returned":True,"chat_id_match":True,"message_id":msgid}

def run(*,validate_only=False,today=None,discovery=rss_discovery,reader=fetch,
        state_path=STATE,sender=send,fx_reader=rate_for_today):
    OUT.mkdir(parents=True,exist_ok=True)
    for file in (STATUS,PENDING,RECEIPT):file.unlink(missing_ok=True)
    state=read_state(state_path)
    checked=today or dt.datetime.now(NY).date()
    # Cache fetched bodies across lanes for consistent evidence and runtime.
    articles=discovery()
    cache={}
    def cached_read(url,timeout=9):
        if url not in cache:
            try:cache[url]=reader(url,timeout=timeout)
            except Exception as exc:cache[url]=exc
        if isinstance(cache[url],Exception):raise cache[url]
        return cache[url]
    found=collect(today=checked,discovery=lambda:articles,reader=cached_read)
    extra,diagnostics=collect_flow_news(today=checked,discovery=lambda:articles,reader=cached_read)
    due=[]
    latest_news=state.get("flow_latest",{})
    if not isinstance(latest_news,dict):raise ValueError("Existing flow_latest state invalid")
    if found["status"] in ("verified_secondary","reported_single"):
        if found["key"] not in state["sent_keys"]:
            due.append(("scenario",found))
    for event in extra:
        c=event["core"];kind=c["kind"]
        old=latest_news.get(kind,{})
        if kind=="hedge_week":
            if old.get("reference","")>c["reference"]:continue
            if old.get("reference")==c["reference"]:
                old_core=old.get("core") or {}
                if old_core.get("direction")==c["direction"] and "z" in old_core and "z" not in c:continue
                if old_core!=c and event["stage"]!="multiple_reports":continue
        if kind!="hedge_week" and old.get("publication","")>max(event["publications"]):continue
        # Do not resend unchanged facts merely because a new publisher appears.
        if event["key"] in state["sent_keys"]:continue
        due.append(("news",event))
    if not due:
        status={"status":"duplicate_suppressed" if found["status"] in ("verified_secondary","reported_single") or extra else "source_withheld",
                "telegram_sent":False,"diagnostics":found.get("diagnostics",{}),
                "flow_news_diagnostics":diagnostics,"flow_news_candidates":[e["core"] for e in extra],
                "validate_only":validate_only}
    else:
        status={"status":"alert_due","telegram_sent":False,"validate_only":validate_only,
                "flow_news_diagnostics":diagnostics,
                "flow_news_candidates":[{"core":e["core"],"metrics":e["metrics"],"stage":e["stage"]} for e in extra],
                "due_keys":[event["key"] for _,event in due]}
        if len(due)==1 and due[0][0]=="scenario":
            event=due[0][1];status.update({"stage":event["status"],"report":event["note"]["report"],"key":event["key"]})
        rate,date=fx_reader(dt.datetime.now(KST).date())
        blocks=[render(e,rate,date) if lane=="scenario" else render_flow_news(e,rate,date) for lane,e in due]
        content="\n\n".join(blocks)
        # One confirmed Telegram request / one state transition. Avoid partial
        # multi-message sends that could strand already-sent duplicate keys.
        if len(content)>3900:
            # Keep the original scenario and prioritize new explicitly dated
            # facts across different event types on subsequent runs.
            kept=[];msg=[]
            for item,block in zip(due,blocks):
                if len("\n\n".join(msg+[block]))<=3900:
                    kept.append(item);msg.append(block)
            due=kept;content="\n\n".join(msg)
            status["due_keys"]=[event["key"] for _,event in due]
        status["rendered"]=True
        status["fx_verified"]=bool(rate and date)
        if not validate_only and due:
            receipt=sender(content)
            if (receipt.get("chat_id_match") is not True or receipt.get("chat_id_returned") is not True or
                type(receipt.get("message_id")) is not int or receipt["message_id"]<=0):
                raise RuntimeError("CTA delivery receipt invalid; preserve sent keys")
            state["sent_keys"]=(state["sent_keys"]+[e["key"] for _,e in due])[-80:]
            for lane,event in due:
                if lane=="news":
                    c=event["core"]
                    latest_news[c["kind"]]={"key":event["key"],"reference":c.get("reference",""),
                                               "publication":max(event["publications"]),"core":c}
            if latest_news:state["flow_latest"]=latest_news
            state["last_alert"]={**receipt,"key":due[0][1]["key"],"keys":[e["key"] for _,e in due],
                                 "report":due[0][1].get("note",{}).get("report") or
                                          due[0][1].get("core",{}).get("reference"),
                                 "sent_at_kst":dt.datetime.now(KST).isoformat(timespec="seconds")}
            PENDING.write_text(json.dumps(state,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            RECEIPT.write_text(json.dumps(state["last_alert"],ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            status["telegram_sent"]=True;status["message_id"]=receipt["message_id"]
    STATUS.write_text(json.dumps(status,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("us_equity_cta_status="+json.dumps(status,ensure_ascii=False))
    return status

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--validate-only",action="store_true")
    cli=ap.parse_args()
    run(validate_only=cli.validate_only)
