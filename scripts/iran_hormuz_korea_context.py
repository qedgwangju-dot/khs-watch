"""Korean fuel-cost transmission, dated company evidence and policy context.

Supplement to the existing Hormuz alert. No new alert event, recipient, state
key, or schedule. Numerical observations are not a stock recommendation.
"""
from __future__ import annotations
import argparse, datetime as dt, hashlib, html, json, math, pathlib, re
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin, urlsplit
from zoneinfo import ZoneInfo
from scripts import iran_hormuz_market_turn_alert as app

KST=ZoneInfo("Asia/Seoul")
OUT=pathlib.Path("out")
CONTEXT=OUT/"iran_hormuz_korea_context.json"
MOTIR="https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/"
POLICY13=MOTIR+"172532/view"
POLICY12=MOTIR+"172406/view"
KOREA13="https://m.korea.kr/briefing/pressReleaseView.do?newsId=156793439"
YNA13="https://www.yna.co.kr/view/AKR20261211137100003?section=industry%2Fall"
NOTICE13="https://www.motir.go.kr/attach/down/aa4abe331409819421ff269b271f06a6/479bb98eb3cc4c75ee2042b975af6881/778bdbf5db9ced7c8fd52756c00bf0cd"
SILLA="https://financialfilings.com/filings/silla-coltd/interim-quarterly-report/2026/76334183/"
DONGWON="https://bullga.ai/disclosures/123716"
HC="https://financialfilings.com/filings/hc-bokwang-industry-coltd/interim-quarterly-report/2026/76312294/"
TRINITY="https://www.hankyung.com/article/202611160027g"
CJ="https://www.cjlogistics.com/ko/newsroom/news/NR_00001405"
SURCHARGE="https://www.yna.co.kr/view/AKR20261116121200003?section=culture%2Flife-information"
KAL="https://news.koreanair.com/대한항공-2026년-3분기-잠정실적-발표"
JEJU="https://www.jejuair.net/ko/about/newsDetail.do?billboardNo=0000000879"
JIN="https://dartbrief.com/disclosures/20261106800652"
BUSAN="https://www.yna.co.kr/view/AKR20261104155200051"
BUS1="https://www.awakeplus.co.kr/data/view/20261116001372"
BUS2="https://www.awakeplus.co.kr/data/view/20261113001193"
TRINITY2="https://www.ajunews.com/view/20261116175242323"
DART_SILLA="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261116000727"
DART_HC="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261116001716"
# A dated evidence register. Never call these live prices or automatically
# extrapolate quarterly/cumulative purchases into annual profit.
SECTORS=[
 ("원양어업","매우 높음","신라교역(004970)·동원수산(030720)·사조산업(007160)·동원산업(006040)","직접 선박유; 참치 판매가·어획량·해외급유 환율 확인"),
 ("저비용항공","매우 높음","제주항공·트리니티항공(옛 티웨이항공)·진에어·에어부산","항공유; 할증료·헤지·환율·탑승률·합병/상장상태 확인"),
 ("고속버스","높음","동양고속(084670)·천일고속(000650)","경유; 운임·유가보조금·승객·부동산 기대 분리"),
 ("대형 항공","높음","대한항공","항공유; 여객·화물 할증료 및 통합 관련 비용"),
 ("육운·항만하역","중간~높음","동방·KCTC(009070)·세방(004360)·인터지스(129260)·삼일","화물차·하역장비; 자체 차량/외주·유가연동"),
 ("택배·종합물류","중간","CJ대한통운(000120)·한진(002320)·현대글로비스","운송·외주비; 운임 및 연료 부담 주체 확인"),
 ("아스콘·레미콘·골재","중간~높음","HC보광산업(225530)·유진기업(023410)·HC홈센타(060560)·동양(001520)","아스팔트유·운송비; 납품단가·조달·건설물량"),
 ("석유화학","조건부 높음","대한유화·롯데케미칼·LG화학","나프타; 제품가격 하락과 스프레드·재고평가 확인"),
 ("합성수지·포장재","간접·조건부","삼륭물산·율촌화학·태림포장","수지·운송비; 원지 등 다른 원가와 납품가"),
 ("타이어","간접·조건부","금호타이어·넥센타이어·한국타이어앤테크놀로지","합성고무·물류; 천연고무·판매가·환율"),
 ("해운","계약별","HMM·팬오션·대한해운·KSS해운","선박유; 용선/운항 계약·연료할증·운임 하락"),
 ("여행","간접","하나투어·모두투어·노랑풍선","항공권 부담 완화; 실제 예약·객단가·경기"),
 ("소비·유통","간접","이마트·BGF리테일·GS리테일","가처분소득; 주유소 실제 가격·소비·유통마진"),
]
PRIORITY=[
 "1 원양어업: 신라교역·동원수산 — 직접 선박연료",
 "2 저비용항공: 제주항공·트리니티항공 — 연료비·손익 민감도",
 "3 고속버스: 동양고속·천일고속 — 운임 유지 시 적자 축소",
 "4 아스콘: HC보광산업 — 아스팔트유 원가 상승폭",
 "5 물류: 동방·KCTC·세방 — 경유/운송비",
 "6 석유화학: 대한유화·롯데케미칼 — 나프타와 제품마진",
]
BASE_POLICY={"round":13,"published":"2026-12-11","effective":"2026-12-12","weeks":2,
             "caps":[1724,1713,1320],"previous":[1784,1773,1380],"previous_round":12,
             "source":POLICY13,"status":"2026-12-11 공식 발표·고시·독립 보도 확인 참고값",
             "island":[1743,1732,1339],"export":[[100,110],[110,120]]}
INTERNATIONAL={"asof":"2026-12-10","dates":["6/26","9월","11월","12/10"],
 "rows":[["휘발유",99,136,100,96],["경유",110,178,148,127],["등유",112,170,146,125],
         ["두바이유",65,114,91,83],["브렌트유",72,102,95,90],["WTI",69,96,87,82]],
 "fx":[1532,1359,1339,1321],"source":POLICY13}
BASE_COSTS={
 "silla":{"name":"신라교역(004970)","period":"2026.09","comparison":"2025년 연간 → 2026년 1~3분기",
          "prices":[919,1468],"unit":"원/L","purchase_eok":353.34406,"purchase_share":96,
          "source":SILLA,"status":"공시 전문 재게시본 확인(2026.11.16 제출)"},
 "dongwon":{"name":"동원수산(030720)","period":"2026.09","comparison":"2025년 연간 → 2026년 1~3분기",
            "prices":[1000.242,1586.883],"unit":"원/L","source":DONGWON,"status":"공시 재게시본 확인; F/O 원/kL을 원/L로 환산"},
 "hc":{"name":"HC보광산업(225530)","period":"2026.09","comparison":"2025년 연간 → 2026년 1~3분기",
       "prices":[690,1145],"unit":"원/kg","source":HC,"status":"공시 전문 재게시본 확인"},
}
AIR=[["대한항공",4212,"별도 잠정",KAL],["제주항공",549,"별도 잠정",JEJU],
     ["진에어",78,"별도·반올림",JIN],["에어부산",47,"별도·반올림",BUSAN],
     ["트리니티항공",-419,"별도",TRINITY]]
LOGISTICS=[["한진(확인)",16.8],["KCTC(메모)",15.7],["세방(반기)",18.4],["인터지스(확인)",17.2],["CJ대한통운(확인)",17.6]]
LOGISTICS_EVIDENCE={
 "hanjin":{"source":"https://samara.kr/disclosure/20261113000980","period":"2026.09","prices":[1472.71,1720.84],"land_oil_eok":12.24,"total_goods_eok":19.75,"tokens":["육상유","1,224","1,720.84","1,472.71"]},
 "cj":{"source":"https://financialfilings.com/filings/cj-logistics-corporation/interim-quarterly-report/2026/76209309/","period":"2026.09","prices":[1445,1699],"volume_kl":[1635,1397],"cost_eok":[23.62,23.73],"tokens":["경유","1,397","1,635","2,373","2,362","1,699","1,445"]},
 "intergis":{"source":"https://gongsifactory.com/disclosures/5085/","period":"2026.09","prices":[1349,1581],"tokens":["경유","1,581","1,349"]},
 "sebang":{"source":"https://samara.kr/disclosure/20260814002634","period":"2026.06","prices":[1556,1843],"purchase_eok":15.92976,"tokens":["경유","1,592,976","1,843","1,556"]},
}
def logistics_context():
    def read(pair):
        key,row=pair;v=dict(row)
        try:
            raw=plain(fetch(row["source"],12))
            ok=all(x in raw for x in row["tokens"])
            v["status"]="공시 재게시본 이번 수치 재확인" if ok else "과거 확인값 · 이번 원표 재확인 불완전"
        except Exception as exc:v["status"]="과거 확인값 · 이번 조회 실패("+type(exc).__name__+")"
        return key,v
    with ThreadPoolExecutor(max_workers=4) as pool:return dict(pool.map(read,LOGISTICS_EVIDENCE.items()))
# Logistics exact unit-price increases supplied by the user; distinct source
# status and denominator are kept, not promoted to verified observations.
FILING_SPECS=[
 ("silla","silla-coltd","004970",SILLA),
 ("dongwon","dongwon-fisheries-coltd","030720",DONGWON),
 ("hc","hc-bokwang-industry-coltd","225530",HC),
]
def pct(a,b):
    if a<=0: raise ValueError("nonpositive comparison base")
    return (b/a-1)*100
def savings(cost,rate):
    if not math.isfinite(cost) or cost<0 or not 0<=rate<=100: raise ValueError("cost scenario")
    return cost*rate/100
def number(s): return float(s.replace(",",""))
def fetch(url,timeout=9):
    return app.fetch_bytes(url,timeout=timeout,attempts=1).decode("utf-8","replace")
def plain(raw): return app._visible_text(raw)

class Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.rows=[];self.current=None
    def handle_starttag(self,tag,attrs):
        if tag=="a":
            a=dict(attrs);self.current=[a.get("href",""),a.get("title","")]
    def handle_data(self,s):
        if self.current is not None:self.current[1]+=" "+s
    def handle_endtag(self,tag):
        if tag=="a" and self.current is not None:self.rows.append(tuple(self.current));self.current=None
def links(raw):
    p=Links();p.feed(raw);p.close();return p.rows

def policy_parse(raw,url,today):
    host=(urlsplit(url).hostname or "").lower()
    if host not in ("www.motir.go.kr","motir.go.kr","www.korea.kr","m.korea.kr"):raise ValueError("unofficial policy host")
    t=plain(raw)
    # Require a dated ministry release and a single coherent supply-price row.
    if "산업통상부" not in t or "최고가격" not in t: raise ValueError("ministry/title")
    d=re.search(r"등록일\s*(20\d\d)[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})",t)
    if not d:d=re.search(r"(20\d\d)[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})\s*산업통상부",t)
    if not d:raise ValueError("publication date")
    day=dt.date(*(int(x) for x in d.groups()))
    if day>today:raise ValueError("future policy")
    n=re.search(r"(\d{1,2})\s*차\s*(?:석유\s*)?최고\s*가격",t)
    if not n:raise ValueError("policy round")
    values=re.search(r"휘발유\s*([0-9,]+)\s*원\s*[,·，]?\s*경유\s*([0-9,]+)\s*원\s*[,·，]?\s*등유\s*([0-9,]+)\s*원",t)
    if not values:raise ValueError("cap table")
    caps=[int(x.replace(",","")) for x in values.groups()]
    if not all(500<=x<=4000 for x in caps):raise ValueError("cap unit")
    e=re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일(?:\s*\([^)]{1,5}\))?\s*00\s*시\s*부터",t)
    if not e:raise ValueError("effective date")
    eff=dt.date(day.year,int(e.group(1)),int(e.group(2)))
    if eff<day-dt.timedelta(days=1):eff=eff.replace(year=eff.year+1)
    if abs((eff-day).days)>31:raise ValueError("effective date mismatch")
    duration=re.search(r"(?:향후\s*)?([124])\s*주\s*(?:간)?\s*적용",t)
    weeks=int(duration.group(1)) if duration else None
    # Read export changes only if both items are explicitly present.
    exp=re.search(r"휘발유(?:의)?\s*수출\s*허용한도는\s*기존\s*(\d+)\s*%\s*에서\s*(\d+)\s*%\s*로\s*,?\s*경유는\s*(\d+)\s*%\s*에서\s*(\d+)\s*%",t)
    return {"round":int(n.group(1)),"published":day.isoformat(),"effective":eff.isoformat(),"caps":caps,
            "weeks":weeks,"source":url,"export":[[int(exp.group(1)),int(exp.group(2))],[int(exp.group(3)),int(exp.group(4))]] if exp else None}

def discover_policy(raw,base):
    found=[]
    for href,title in links(raw):
        if not re.search(r"\d{1,2}\s*차\s*(?:석유\s*)?최고\s*가격",title):continue
        u=urljoin(base,href);p=urlsplit(u)
        if p.scheme!="https":continue
        if p.hostname=="www.motir.go.kr" and re.fullmatch(r"/kor/article/ATCL3f49a5a8c/\d+/view",p.path):
            u="https://www.motir.go.kr"+p.path
        elif p.hostname in ("www.korea.kr","m.korea.kr") and p.path.endswith("pressReleaseView.do") and re.search(r"(?:^|&)newsId=\d+",p.query):
            u="https://www.korea.kr/briefing/pressReleaseView.do?"+re.search(r"(?:^|&)(newsId=\d+)",p.query).group(1)
        else:continue
        if u not in found:found.append(u)
    return found[:6]

def policy_context(now):
    today=now.astimezone(KST).date()
    start=(today-dt.timedelta(days=75)).isoformat()
    boards=[MOTIR+"list?"+urlencode({"searchCondition":"1","searchKeyword":"최고가격","pageIndex":1}),
            "https://www.korea.kr/briefing/pressReleaseList.do?"+urlencode({"srchWord":"최고가격","startDate":start,"endDate":today.isoformat(),"pageIndex":1})]
    def board(u):
        try:return discover_policy(fetch(u),u),True
        except Exception:return [],False
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(board,boards))
    urls=list(dict.fromkeys([u for arr,_ in results for u in arr]+[POLICY13,KOREA13,POLICY12]))[:9]
    def read(u):
        try:return policy_parse(fetch(u),u,today)
        except Exception:return None
    with ThreadPoolExecutor(max_workers=6) as pool:rows=[x for x in pool.map(read,urls) if x]
    rows.sort(key=lambda x:(x["published"],x["round"]),reverse=True)
    if not rows:
        row=dict(BASE_POLICY);row["status"]="공식 발표 당시 확인값 · 이번 직접 조회 실패"
    else:
        row=dict(rows[0])
        peer=[x for x in rows if (x["round"],x["published"])==(row["round"],row["published"])]
        if any(x["caps"]!=row["caps"] for x in peer):
            row=dict(BASE_POLICY);row["status"]="공식 경로 수치 충돌 · 13차 역사자료만 표시"
        elif row["round"]<13:
            row=dict(BASE_POLICY);row["status"]="공식 경로에서 최신 기준값 재확인 실패 · 13차 역사자료"
        else:
            row["status"]="공식 본문 재조회 확인(동일 발표의 재게시본은 독립 근거 아님)"
            prev=next((x for x in rows if x["round"]==row["round"]-1),None)
            if prev:row.update(previous=prev["caps"],previous_round=prev["round"])
            if row["round"]==13 and row["caps"]==BASE_POLICY["caps"]:
                for k in ("previous","previous_round","export","weeks","island"):
                    if row.get(k) is None:row[k]=BASE_POLICY[k]
    row["discovery"]="후속 목록 조회 "+("성공" if any(ok and arr for arr,ok in results) else "불완전")
    row["discovery_count"]=sum(len(arr) for arr,_ in results)
    row["checked_at"]=now.astimezone(KST).isoformat(timespec="seconds")
    eff=dt.date.fromisoformat(row["effective"])
    row["within_stated_window"]=bool(row.get("weeks") and eff<=today<eff+dt.timedelta(weeks=row["weeks"]))
    return row

def report_period(title):
    m=re.search(r"(?:분기보고서|반기보고서|사업보고서)\s*\(\s*(20\d{2})\.(0[369]|12)\s*\)",title)
    return m.group(1)+"."+m.group(2) if m else None

def discover_filings(raw,slug,now):
    out=[]
    for href,title in links(raw):
        p=report_period(title)
        if not p or "XBRL" in title.upper():continue
        u=urljoin("https://financialfilings.com/",href);parts=urlsplit(u)
        if parts.hostname!="financialfilings.com" or not parts.path.startswith("/filings/"+slug+"/"):continue
        if p>now.astimezone(KST).strftime("%Y.%m"):continue
        out.append((p,u,"정정" in title))
    return sorted(set(out),key=lambda x:(x[0],x[2]),reverse=True)

def parse_cost(raw,key,period,url):
    t=plain(raw)
    # Identity, reporting scope, and units must all match the exact table.
    ptn=period.replace(".",r"\s*[.\-/]\s*")
    # Mirror pages can have an English document title and Korean original body.
    if key=="silla":
        if not re.search(r"신라교역|SILLA CO",t,re.I) or "선박용연료" not in t.replace(" ",""):raise ValueError("silla identity")
        scope=re.search(r"3\.\s*원재료\s*및\s*생산설비((?:(?!3\)\s*생산능력).){0,13000}?)3\)\s*생산능력",t)
        if scope and "선박용" in scope.group(1):x=scope.group(1)
        else:
            anchor=re.search(r"1\)\s*주요 원재료.{0,500}?선박용\s*연료",t)
            if not anchor:raise ValueError("silla raw material section")
            x=t[anchor.start():anchor.start()+3500]
        m=re.search(r"선박용\s*연료\s*([\d,]+)\s*(\d{1,3})\s*%",x)
        p=re.search(r"디젤오일\s*([\d,]+)\s*/\s*KL\s*([\d,]+)\s*/\s*KL",x,re.I)
        if not m or not p or not re.search(r"단위\s*:\s*천원",x):raise ValueError("silla cost/unit")
        values=[number(p.group(2)),number(p.group(1))]
        extra={"purchase_eok":number(m.group(1))/100000,"purchase_share":int(m.group(2))}
        if not 0<extra["purchase_share"]<=100:raise ValueError("silla share")
    elif key=="hc":
        if not re.search(r"HC\s*보광산업|HC BoKwang Industry",t,re.I):raise ValueError("hc identity")
        scope=re.search(r"3\.\s*원재료\s*및\s*생산설비(.{0,13000}?)",t)
        if not scope:raise ValueError("hc section")
        p=re.search(r"아스팔트유\s*\(\s*1\s*Kg\s*\)\s*([\d,]+)\s*([\d,]+)",t,re.I)
        if not p:raise ValueError("hc cost row")
        values=[number(p.group(2)),number(p.group(1))];extra={}
    else:
        if not re.search(r"동원수산|DONGWON FISHERIES",t,re.I) or "총매입액" not in t.replace(" ",""):raise ValueError("dongwon identity")
        p=re.search(r"F\s*/\s*O\s*KL\s*([\d,]+)\s*([\d,]+)",t,re.I)
        if not p:raise ValueError("F/O kL")
        values=[number(p.group(2))/1000,number(p.group(1))/1000];extra={}
    if not all(100<=x<=10000 for x in values):raise ValueError("price bounds")
    # Future tables may add a prior-interim column; do not infer the comparison
    # year unless exact report-period and header are known. Current parser is
    # locked to the validated 2026.09 source layout.
    if period!="2026.09":raise ValueError("new reporting layout requires verification")
    return {**BASE_COSTS[key],**extra,"prices":values,"source":url,"period":period,
            "status":"이번 실행 공시 재게시본 수치 재추출 · 원본 DART 별도 확인 필요"}

def company_context(now):
    def read(spec):
        key,slug,code,fixed=spec;base=dict(BASE_COSTS[key]);year=now.astimezone(KST).year
        newer=[]
        for y in dict.fromkeys([year,year-1]):
            try:newer.extend(discover_filings(fetch("https://financialfilings.com/companies/"+slug+"/"+str(y)+"/"),slug,now))
            except Exception:pass
        future=[x for x in newer if x[0]>"2026.09"]
        # Corrections/new period are not silently ignored or passed off as the
        # old result. Preserve dated data while requiring actual new evidence.
        if future:
            p,u,_=future[0];base["newer_filing"]={"period":p,"url":u};base["status"]+=" · 신규 보고서 발견, 해당 원가 재검증 필요"
        current=[x for x in newer if x[0]=="2026.09" and x[2]]
        urls=[x[1] for x in current[:1]]+[fixed]+({"silla":["https://samara.kr/disclosure/20261116000727"],"hc":["https://samara.kr/disclosure/20261116001716"]}.get(key,[]))
        for u in urls:
            try:
                item=parse_cost(fetch(u,12),key,"2026.09",u)
                # On this known report, require exact values or mark revised
                # rather than attributing old original figures to current.
                if item["prices"]!=base["prices"]:item["status"]+=" · 기존 확인값과 차이, 정정 여부 확인"
                if future:item["newer_filing"]=base["newer_filing"];item["status"]+=" · 신규 분기 원가 미검증"
                return key,item
            except Exception:pass
        base["status"]+=" · 이번 재조회/재추출 미확인"
        return key,base
    with ThreadPoolExecutor(max_workers=3) as pool:return dict(pool.map(read,FILING_SPECS))

def ytd_rows(payload,now):
    result=(payload.get("chart",{}).get("result") or [None])[0]
    if not result:raise ValueError("market data")
    name=(result.get("meta") or {}).get("exchangeTimezoneName")
    if not name:raise ValueError("timezone")
    zone=ZoneInfo(name);today=now.astimezone(zone).date()
    arr=(result.get("indicators",{}).get("quote") or [{}])[0].get("close") or []
    stamps=result.get("timestamp") or []
    if len(arr)!=len(stamps):raise ValueError("daily close alignment")
    data={}
    for a,b in zip(stamps,arr):
        if a is None or b is None:continue
        d=dt.datetime.fromtimestamp(a,dt.timezone.utc).astimezone(zone).date();v=float(b)
        if d>=today or not math.isfinite(v) or v<=0:continue
        if d in data and data[d]!=v:raise ValueError("conflicting day")
        data[d]=v
    last_year=sorted(d for d in data if d.year==today.year-1)
    this_year=sorted(d for d in data if d.year==today.year)
    if not last_year or not this_year:raise ValueError("YTD baseline unavailable")
    a,b=last_year[-1],this_year[-1]
    if (dt.date(today.year,1,1)-a).days>7 or (today-b).days>7:raise ValueError("stale YTD")
    return [a.isoformat(),b.isoformat()],[data[a],data[b]]

def gasoline_ytd(now):
    try:
        q=urlencode({"interval":"1d","range":"2y","includePrePost":"false"})
        rows=[ytd_rows(json.loads(fetch(h+"/RB%3DF?"+q)),now) for h in app.YAHOO_BASES]
        a,b=rows
        if a[0]!=b[0] or any(abs(x/y-1)>.002 for x,y in zip(a[1],b[1])):raise ValueError("dual path mismatch")
        return {"dates":a[0],"prices":a[1],"pct":pct(*a[1]),"source":"Yahoo RB=F 동일 제공자 2경로, 연속물 롤 효과 포함"}
    except Exception as exc:return {"status":"실시간 연초대비 검증 실패("+type(exc).__name__+")","memo_pct":36.91}

def collect(now):
    # Only public sources, parallelized, independent of the alert decision.
    with ThreadPoolExecutor(max_workers=4) as pool:
        policy=pool.submit(policy_context,now);costs=pool.submit(company_context,now);ytd=pool.submit(gasoline_ytd,now);logistics=pool.submit(logistics_context)
        def safe(f,fallback):
            try:return f.result()
            except Exception as exc:
                print("korea_context_partial "+type(exc).__name__);return fallback
        fallback_policy={**BASE_POLICY,"status":"이번 정책 조회 실패 · 과거 공식 발표","discovery":"후속 목록 미확인","within_stated_window":False}
        obj={"schema":2,"checked_at":now.astimezone(KST).isoformat(timespec="seconds"),
             "policy":safe(policy,fallback_policy),"costs":safe(costs,{k:{**x,"status":x["status"]+" · 이번 조회 실패"} for k,x in BASE_COSTS.items()}),
             "ytd":safe(ytd,{"status":"이번 조회 실패","memo_pct":36.91}),
             "logistics":safe(logistics,{k:{**x,"status":"과거 확인값 · 이번 조회 실패"} for k,x in LOGISTICS_EVIDENCE.items()}),
             "international_reference":INTERNATIONAL,"sector_count":len(SECTORS)}
    return obj

def save_context(now):
    data=collect(now);OUT.mkdir(parents=True,exist_ok=True)
    CONTEXT.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("korea_context_verified policy_round="+str(data["policy"]["round"])+" discovery="+data["policy"]["discovery"]+" sectors="+str(len(SECTORS)))
    for key,x in data["costs"].items():print("korea_cost_context "+key+" "+x["status"])
    print("korea_ytd_status="+("verified" if "pct" in data["ytd"] else "unavailable"))
    for key,x in data["logistics"].items():print("korea_logistics "+key+" "+x["status"])
    return data

def lines_for_policy(c):
    p=c["policy"];ref=c["international_reference"];y=c["ytd"]
    prev=p.get("previous")
    out=[("title","국내 최고가격 · 국제 정제품 가격"),("small",p["status"]+" | "+p["discovery"]),
         ("line",f"{p['round']}차 발표 {p['published']} / 적용 {p['effective']} / 적용기간 "+(str(p["weeks"])+"주" if p.get("weeks") else "미확인")),
         ("small","발표 적용기간 안" if p["within_stated_window"] else "발표 적용기간 밖 또는 기간 미확인 — 현재 효력 단정 금지")]
    for i,name in enumerate(("휘발유","경유","등유")):
        v=p["caps"][i]
        if prev:out.append(("pair",name+" 공급상한 (원/L)",prev[i],v,f"{v-prev[i]:+,.0f}원/L ({pct(prev[i],v):+.2f}%)"))
        else:out.append(("line",f"{name} {v:,}원/L · 직전 비교 미확인"))
    if p.get("island"):out.append(("line","도서지역 상한(휘발유/경유/등유): "+" / ".join(f"{x:,}" for x in p["island"])+"원/L"))
    if p.get("export"):out.append(("line",f"수출 허용한도: 휘발유 {p['export'][0][0]}→{p['export'][0][1]}%, 경유 {p['export'][1][0]}→{p['export'][1][1]}%"))
    out.extend([("small","정유사 공급 상한 ≠ 주유소 실판매가·항공유·해외 벙커유. 면세·보조금·계약별 실제 구매가 확인."),
      ("heading","산업부 2026-12-11 발표의 가격 비교"),("small","9월 → 12월 10일, 배럴당 달러. 당시 발표값·현재 실시간값 아님."),
      ("bars",[(r[0],pct(r[2],r[4])) for r in ref["rows"]],"%","9월 대비 변화율"),
      ("small"," / ".join(f"{r[0]} {r[2]}→{r[4]}" for r in ref["rows"])),
      ("small","원·달러: 6/26 1,532 → 9월 1,359 → 11월 1,339 → 12/10 1,321원(산업부 당시 발표)."),
      ("line","경유·등유는 6월말 대비 아직 높음. 공급 정상화인지 수요 감소인지 재고·정제마진·가동률로 구분.")])
    if "pct" in y:out.append(("line",f"휘발유 선물 연초 대비 {y['pct']:+.2f}% ({y['dates'][0]}→{y['dates'][1]}; 동일 제공자 2경로, 연속물 롤 포함)."))
    else:out.append(("small","이번 최신 연초 대비 미확인."))
    out.append(("small","제공 차트 +36.91%는 관측일 미확인 참고값으로 별도 보존."))
    out.append(("line","급락해도 연초/전년 대비 높다면 저유가가 아니라 고유가 부담 완화 구간."))
    return out

def lines_for_cost(c):
    a=c["costs"];s=a["silla"];d=a["dongwon"];h=a["hc"]
    out=[("title","실제 기업 원가 · 비용 절감 민감도"),("small","2026년 1~3분기 원가 및 3분기 실적 기준. 매입액·비용과 영업이익을 구별."),
      ("heading","원양어업·아스콘: 2025년 연간 → 2026년 1~3분기")]
    for item in (s,d,h):
        p,q=item["prices"];out.append(("pair",item["name"]+" ("+item["unit"]+")",p,q,f"{pct(p,q):+.1f}%"))
        out.append(("small",item["status"]+" | 관측 "+item["period"]))
    cost=s["purchase_eok"]
    out.extend([("line",f"신라교역 선박용 유류 매입 {cost:,.2f}억원 / 원양어업 주요 원재료 매입액의 {s['purchase_share']}%."),
      ("bars",[(f"{x}% 하락",savings(cost,x)) for x in (10,15,20,30,40)],"억원","신라교역 동일 1~3분기 매입량 가정"),
      ("small","2025년 연간과 2026년 누적 단가 비교. 연간 비용으로 환산하지 않음. 어획량·참치 판매가·급유 지역 확인."),
      ("heading","항공·고속버스: 2026년 3분기 영업이익(억원)"),
      ("bars",[(name,value) for name,value,_,_ in AIR]+[("동양고속",-1),("천일고속",-16)],"억원","분기 손익 · 회계 기준 주석"),
      ("small","대한항공·제주항공 별도 잠정 / 진에어·에어부산 별도 반올림 / 트리니티 별도 / 동양고속·천일고속 공시 재게시 반올림(회계 범위 상이)."),
      ("pair","트리니티항공 2분기→3분기 유류비(억원)",2875,2379,"-496억원"),
      ("line","1분기 1,800억원 → 2분기 2,875억원 → 3분기 2,379억원. 3분기 비용 10% 하락 가정: 237.9억원 절감(보도 확인)."),
      ("line","국제선 유류할증료 2026년 11월 27단계 → 12월 25단계(11/16 보도). 절감액 전부가 이익은 아님."),
      ("small","고속버스: 실제 연료사용량·보조금·운임·개발 기대 검증 전. 항공: 공급석·운항량·헤지·환율·노선구성."),
      ("heading","육운·물류: 경유 매입단가 상승률"),
      ("bars",LOGISTICS,"%","공시 재게시 확인/제공 메모 구분"),
      ("small","CJ대한통운 전년 동기 비교, 한진·인터지스는 2025년 연간 대비 2026년 1~3분기, 세방은 2026년 반기. KCTC 15.7%·세방 3분기 18.4%는 제공 메모·해당 분기 원표 미확인."),
      ("line","한진 육상유 1,472.71→1,720.84원/L, 1~3분기 매입 12.24억원(상품). 해상유·윤활유 포함 19.75억원. 자체 소비분/판매분 구분 필요."),
      ("line","CJ대한통운 1~3분기 단가 1,445→1,699원/L, 사용량 1,635→1,397kL(-14.6%), 경유비 23.62→23.73억원(+0.5%)."),
      ("small","CJ대한통운 동일 사용량에서 해당 공시 경유비 10% 하락 시 2.373억원 절감 가정; 외주 운송비 전체 절감과 다름."),
      ("line","인터지스 하역·주유소 경유 1,349→1,581원/L. 주유소 판매 상품·해운·하역별 부담 구분; 전사 경유비로 확대 금지."),
      ("line","세방 2026년 상반기 실제 경유 매입 15.93억원, 2025 연간 1,556→2026 반기 1,843원/L. 3분기 금액/단가는 재검증 필요."),
      ("small","위 4개 공시 재게시본 기준·원본 DART 독립 재확인 전. "+ " / ".join(k+":"+x.get("status","과거 확인값") for k,x in c.get("logistics",LOGISTICS_EVIDENCE).items())),
      ("line","CJ대한통운 2026년 3분기 연결 매출 3조3,581억원(+9.5%), 영업이익 1,105억원(-25.3%). 회사는 영업일수·투자비·운영원가를 복합 원인으로 설명."),
      ("small","매입비용 절감 = 동일 기간 연료비 × 단가 하락률 × 자체 부담 비중(확인된 경우). 운임 인하·할증료 감소·헤지·재고·환율·물량을 차감해야 실제 이익.")])
    return out

def lines_for_sectors(c):
    out=[("title","국내 수혜·피해 업종 지도"),("small","정성적 원가 민감도·조사 후보. 현재 상장·합병 및 실제 계약 구조는 별도 확인. 매수 순위 아님.")]
    for name,level,companies,why in SECTORS:
        out.extend([("heading",name+" | "+level),("line",companies),("small",why)])
    out.append(("heading","원가 개선 조사 우선순위(제공 메모 기준)"))
    out.extend(("small",line) for line in PRIORITY)
    out.extend([("heading","공통 비용절감 시나리오"),
                ("bars",[(f"{x}% 하락",savings(1000,x)) for x in (10,15,20,30,40)],"억원","예시 연간 비용 1,000억원 · 15%=150억원"),
                ("small","예시일 뿐 개별 기업 연간 비용 추정 아님. 물량·환율·판매가 유지, 보조금·헤지·할증료 제외."),
                ("heading","반대편·다음 확인"),
                ("line","정유사는 원유와 정제품 가격차·재고평가·수출한도 영향. 유가 하락만으로 수익 악화/개선을 확정하지 않음."),
                ("line","공급 회복: 재고 증가·운임/보험료 하락·가동 정상화와 함께 비용 개선. 수요 둔화: 수송량·어획/판매가격·석화 제품 마진 악화 가능."),
                ("line","2027년 실적 회복 조건: 실제 구매단가 하락이 운임/제품가격 하락보다 크고 물량·환율·고객 계약이 유지될 것."),
                ("small","다음 확인: 최고가격 후속 발표/실제 주유소 가격, 기업 차기 분기 공시, 연료비·자체부담률·판매가·영업현금흐름. 신규 자료가 없으면 과거 자료임을 표시.")])
    return out

def caption_for(group,c):
    if group=="policy":return "<b>국내 최고가격·국제 제품가격</b>\n<a href=\""+html.escape(c["policy"]["source"],quote=True)+"\">산업부/정책브리핑 원문</a> · <a href=\""+NOTICE13+"\">13차 고시</a> · <a href=\""+YNA13+"\">독립 보도</a>\n국제가격은 2026-12-11 발표 기준. 실제 공급가·주유소 판매가는 별도."
    if group=="cost":
        pairs=[("신라교역",c["costs"]["silla"]["source"]),("동원수산",c["costs"]["dongwon"]["source"]),("HC보광산업",c["costs"]["hc"]["source"]),("대한항공",KAL),("제주항공",JEJU),("진에어",JIN),("에어부산",BUSAN),("트리니티",TRINITY),("동양고속",BUS1),("천일고속",BUS2),("CJ대한통운",CJ),("한진 원가",LOGISTICS_EVIDENCE["hanjin"]["source"]),("CJ 원가",LOGISTICS_EVIDENCE["cj"]["source"]),("인터지스 원가",LOGISTICS_EVIDENCE["intergis"]["source"]),("세방 반기",LOGISTICS_EVIDENCE["sebang"]["source"]),("유류할증료",SURCHARGE)]
        return "<b>기업별 과거 공시·민감도</b>\n"+" · ".join('<a href="'+html.escape(u,quote=True)+'">'+n+'</a>' for n,u in pairs)+"\n물류는 공시 재게시 확인분/메모 구분. 세방 반기 수치. 실제 이익은 별도."
    return "<b>수혜·피해 업종 지도</b>\n13개 업종의 원가 경로와 실패 조건, 동일 비용·물량 가정 절감액. 조사 후보이지 매수 추천 아님."

def append_pages(context,outdir=OUT):
    # Existing renderer retains original alert and its clickable captions.
    # The additional pages are part of the same Telegram album/receipt.
    from PIL import Image,ImageDraw
    from scripts import iran_hormuz_visual as v
    manifest_path=outdir/(v.PREFIX+"_manifest.json")
    m=json.loads(manifest_path.read_text(encoding="utf-8"));entries=m["pages"]
    groups=[("policy",lines_for_policy(context)),("cost",lines_for_cost(context)),("sectors",lines_for_sectors(context))]
    room=10-len(entries)
    if room<1:raise ValueError("no album room for Korea context")
    packed=[[(key,rows)] for key,rows in groups]
    if room==2:packed=[packed[0],packed[1]+packed[2]]
    if room==1:packed=[packed[0]+packed[1]+packed[2]]
    for pack in packed:
        rows=[("small","국내 보충 자료 · 기존 경보 조건 변경 없음")]+[row for _,arr in pack for row in arr]
        scratch=ImageDraw.Draw(Image.new("RGB",(1080,10)))
        blocks=[];height=44
        for row in rows:
            typ=row[0]
            if typ=="pair":size=112;lines=[]
            elif typ=="bars":size=100+50*len(row[1]);lines=[]
            else:
                fs={"title":39,"heading":31,"line":28,"small":23}[typ]
                f=v.font(fs,typ in ("title","heading"))
                lines=v.wrap(str(row[1]),f,scratch)
                size=(fs+13)*len(lines)+15
            blocks.append((row,lines,size));height+=size
        height+=60
        if height>14000:raise ValueError("Korea context page too tall")
        im=Image.new("RGB",(1080,height),"#f2f5f8");d=ImageDraw.Draw(im)
        d.rectangle((0,0,1080,12),fill="#203b53");y=35
        for row,lines,size in blocks:
            typ=row[0]
            if typ=="pair":
                _,label,a,b,delta=row
                d.rounded_rectangle((40,y,1040,y+100),14,fill="white")
                d.text((60,y+6),label,font=v.font(27,True),fill="#18334b")
                def fmt(x):return f"{x:,.0f}" if x==int(x) else f"{x:,.3f}".rstrip("0").rstrip(".")
                d.text((60,y+43),f"{fmt(a)} → {fmt(b)}",font=v.font(33,True),fill="#18334b")
                d.text((1020,y+45),delta,font=v.font(28,True),fill="#b13730" if b>a else "#176b8a",anchor="ra")
            elif typ=="bars":
                _,values,unit,label=row;d.rounded_rectangle((40,y,1040,y+size-10),14,fill="white")
                d.text((60,y+8),label+" ("+unit+")",font=v.font(25,True),fill="#18334b")
                scale=max(max(abs(x[1]) for x in values),1e-9)
                mixed=any(x[1]<0 for x in values) and any(x[1]>0 for x in values)
                neg=all(x[1]<=0 for x in values)
                zero=665 if mixed else 850 if neg else 360;span=175 if mixed else 490
                for i,(k,val) in enumerate(values):
                    yy=y+58+50*i
                    d.text((60,yy),k,font=v.font(25),fill="#22364a")
                    end=zero+span*val/scale
                    d.rectangle((min(zero,end),yy+3,max(zero,end),yy+29),fill="#b13730" if val>0 else "#176b8a")
                    f=f"{val:,.1f}" if unit!="억원" or val!=int(val) else f"{val:,.0f}"
                    d.text((1020,yy),f+unit,font=v.font(25,True),fill="#22364a",anchor="ra")
            else:
                fs={"title":39,"heading":31,"line":28,"small":23}[typ];f=v.font(fs,typ in ("title","heading"))
                yy=y
                for line in lines:
                    if d.textlength(line,font=f)>984:raise ValueError("Korean context text overflow")
                    d.text((48,yy),line,font=f,fill="#18334b" if typ!="small" else "#52677c");yy+=fs+13
            y+=size
        if y+20>height:raise ValueError("Korea context layout")
        n=len(entries)+1
        d.text((1030,height-38),"국내 보충 보고서 · 과거 자료/실시간 구분",font=v.font(22),fill="#52677c",anchor="ra")
        p=outdir/f"{v.PREFIX}_{n:02d}.png"
        ratio=min(1,9900/(1080+height))
        if ratio<1:im=im.resize((int(1080*ratio),int(height*ratio)),Image.Resampling.LANCZOS)
        width,actual_height=im.size
        if actual_height>20*width:raise ValueError("Korea PNG aspect ratio")
        im.save(p,optimize=True)
        with Image.open(p) as ck:ck.verify()
        if p.stat().st_size>9_000_000:raise ValueError("Korea PNG size")
        cap="\n\n".join(caption_for(k,context) for k,_ in pack)
        if v.length(cap)>950:raise ValueError("Korea caption limit")
        entries.append({"file":p.name,"series":[],"korea_sections":[k for k,_ in pack],"caption":cap,
                        "width":width,"height":actual_height,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()})
    m["korea_context"]=context
    manifest_path.write_text(json.dumps(m,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"korea_visual_verified=true pages={len(packed)} total_album={len(entries)} sectors={len(SECTORS)}")

def main():
    p=argparse.ArgumentParser();p.add_argument("--check",action="store_true");args=p.parse_args()
    if args.check:save_context(app.now_utc())
if __name__=="__main__":main()
