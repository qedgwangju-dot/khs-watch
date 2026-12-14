"""Dedicated official-source renewable auction extension for the energy-mix watcher."""
from __future__ import annotations
import hashlib, html, json, re, unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit
import requests
from bs4 import BeautifulSoup

try:
    from alert_timeline_dates import extract_original_dates, parse_timestamp
except ModuleNotFoundError:
    from scripts.alert_timeline_dates import extract_original_dates, parse_timestamp

KST = timezone(timedelta(hours=9))
PRIMARY = "https://m.korea.kr/briefing/pressReleaseView.do?gubun=pressRelease&newsId=156792859&pageIndex=1&repCode="
ALTERNATE = "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156792859"
PRIOR = "https://www.mcee.go.kr/home/web/board/read.do?boardId=1877880&boardMasterId=939&menuId=10598"
TENDER = "https://www.knrec.or.kr/biz/pds/businoti/view.do?no=7344"
SYSTEM = "https://rps.energy.or.kr/login_fst.do"
BRIEFING = "https://www.knrec.or.kr/biz/pds/notice/view.do?no=7363"
LISTS = (
    "https://www.mcee.go.kr/home/web/board/rss.do?menuId=10598&boardMasterId=939",
    "https://www.knrec.or.kr/biz/pds/businoti/list.do",
    "https://www.knrec.or.kr/biz/pds/notice/list.do",
)
HOSTS = ("korea.kr", "mcee.go.kr", "knrec.or.kr", "energy.or.kr", "kdi.re.kr")
KDI_NOTICE = "https://eiec.kdi.re.kr/policy/materialView.do?num=291019&pg=1&pp=20&topic=C"
MEDIA_NOTICES = (
    "https://ferrotimes.com/news/articleView.html?idxno=52032",
    "https://www.fksm.co.kr/news/79352",
    "https://www.ebiznews.co.kr/news/articleView.html?idxno=7482",
)
# Immutable reference to the independently checked Dec 9 government notice.
# The reference is not a substitute for live evidence: the fallback below
# requires a fresh official core AND a full matching published account.
DEC9 = {"price":146.915,"ratio":1.1,"premium1":16,"premium2":7,
        "old_docs":21,"new_docs":5,"term":20,
        "vintage":[172.197,167.931,162.504,155.219,146.915],
        "no_cap":True,"close_spot":"2029-12-31","transition":"2027~2029","briefing":"2026-12-16"}
HEADERS = {"User-Agent": "Mozilla/5.0 Chrome/151.0 Safari/537.36", "Accept-Language": "ko-KR,ko;q=0.9"}
RECOVERY_DAYS = 21

def compact(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(s)).lower()).replace(",", "").replace("·", "")

def official(url):
    u = urlsplit(url)
    return u.scheme == "https" and any(u.hostname == h or (u.hostname or "").endswith("." + h) for h in HOSTS)

def get_doc(session, url):
    if not official(url):
        raise ValueError("not an official source")
    r = session.get(url, timeout=12, headers=HEADERS, allow_redirects=True)
    r.raise_for_status()
    if not official(r.url):
        raise ValueError("unexpected source redirect")
    soup = BeautifulSoup(r.text, "html.parser")
    evidence = extract_original_dates(r.text)
    for node in soup.select("script, style, noscript, nav, footer, header"):
        node.decompose()
    # The official vintage-price table can be represented by an image alt.
    for node in soup.find_all("img"):
        alt = node.get("alt", "")
        if "상한가격" in alt or "준공연도" in alt:
            node.replace_with(" " + alt + " ")
    doc = soup.get_text(" ", strip=True)
    if len(doc) < 100:
        raise ValueError("source body missing")
    return doc, evidence, r.url, soup

def number(s, pattern):
    m = re.search(pattern, s)
    return float(m.group(1)) if m else None

def published(evidence, body, known=None):
    p = parse_timestamp(evidence.get("published", ""))
    if p:
        day = p.astimezone(KST).date().isoformat()
        if not known or known == day:
            return day
    if known:
        y,m,d = map(int, known.split("-"))
        if re.search(fr"{y}\s*[.\-/년]\s*0?{m}\s*[.\-/월]\s*0?{d}(?:일|\b)", body):
            return known
    # Only explicit posting-date labels; never a contract deadline or RSS index date.
    m = re.search(r"(?:게시일|등록일(?:자)?|작성일|공고일)\s*[:：]?\s*(20\d\d)[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})", body)
    if m:
        try:
            return datetime(*map(int, m.groups())).date().isoformat()
        except ValueError:
            pass
    return None

def parse_main_notice(body):
    """Extract actual quantities from the official body, not from a headline."""
    s = compact(body)
    if not all(x in s for x in ("태양광", "경쟁입찰", "고정가격계약", "마지막", "신규설비", "현물시장")):
        return None
    if not re.search(r"공고물량.{0,20}상한.{0,18}(?:두지않|없|폐지)",s):
        return None
    f = {
        "price": number(s, r"신규설비.{0,110}?상한가격.{0,100}?(\d+\.\d+)원/kwh"),
        "ratio": number(s, r"경쟁률.{0,12}?(\d+(?:\.\d+)?)대1"),
        "premium1": number(s, r"1등급.{0,22}?(\d+(?:\.\d+)?)원/kwh"),
        "premium2": number(s, r"2등급.{0,22}?(\d+(?:\.\d+)?)원/kwh"),
        "old_docs": number(s, r"제출서류.{0,35}?기존(\d+)종"),
        "new_docs": number(s, r"기존\d+종에서(\d+)종"),
        "term": number(s, r"계약기간.{0,35}?신규설비.{0,20}?(\d+)년"),
    }
    if any(v is None for v in f.values()) or f["ratio"] <= 1 or f["old_docs"] <= 0:
        return None
    # The official table lists these five prices in vintage order. For this
    # specific notice verify all table entries (also accept its image alt).
    # Parse the five values together, without taking numbers from unrelated sections.
    vintage = re.search(r"(?:준공연도|상한가격).{0,220}?(\d{3}\.\d{3}).{0,20}?(\d{3}\.\d{3}).{0,20}?(\d{3}\.\d{3}).{0,20}?(\d{3}\.\d{3}).{0,20}?(\d{3}\.\d{3})", s)
    if not vintage:
        return None
    vals = [float(x) for x in vintage.groups()]
    if vals[-1] != f["price"]:
        return None
    f["vintage"] = vals
    if not (re.search(r"2029년12월31일",s) and re.search(r"2027년부터2029년까지",s)
            and re.search(r"12월16일",s) and "기존운영기간" in s):
        return None
    f.update({"no_cap":True,"close_spot":"2029-12-31","transition":"2027~2029","briefing":"2026-12-16"})
    return f

def matches_dec9_core(body):
    s=compact(body)
    checks=(
        "태양광" in s and "경쟁입찰" in s and "고정가격계약" in s,
        bool(re.search(r"2026년도?제?2차|['’]?26년(?:도)?제?2차",s)),
        "공고물량" in s and bool(re.search(r"상한.{0,22}(?:두지않|없|폐지)",s)),
        bool(re.search(r"경쟁률.{0,20}1\.1대1",s)),
        "146.915" in s and ("상한가격" in s or "상한가" in s),
        bool(re.search(r"1등급.{0,30}(?:16원/kwh|kwh당16원|16원)",s)),
        bool(re.search(r"2등급.{0,30}(?:7원/kwh|kwh당7원|7원)",s)),
        bool(re.search(r"제출서류.{0,30}21종.{0,10}5종",s)),
    )
    return all(checks)

def matches_dec9_full(body):
    s=compact(body)
    if not matches_dec9_core(body):return False
    # Ordered vintage values and the stated calendar/contract terms must all be present.
    table=r"172\.197.{0,35}167\.931.{0,35}162\.504.{0,35}155\.219.{0,45}146\.915"
    return bool(re.search(table,s) and re.search(r"신규설비.{0,25}20년",s)
        and "운영기간" in s and re.search(r"2029년12월31일",s)
        and re.search(r"2027년(?:부터|~|∼)?2029년까지|2027~2029년",s)
        and ("12월16일" in s or "오는16일" in s))

def get_media_doc(session,url):
    if url not in MEDIA_NOTICES:raise ValueError("unapproved media source")
    response=session.get(url,headers=HEADERS,timeout=12,allow_redirects=True)
    response.raise_for_status()
    before=(urlsplit(url).hostname or "").removeprefix("www.")
    after=(urlsplit(response.url).hostname or "").removeprefix("www.")
    if urlsplit(response.url).scheme!="https" or before!=after:raise ValueError("unexpected media redirect")
    soup=BeautifulSoup(response.text,"html.parser")
    for node in soup.select("script,style,nav,header,footer,noscript"):node.decompose()
    return soup.get_text(" ",strip=True)

def restore_dec9(session,errors):
    # Exact government announcement is preferred; official KDI copy provides
    # an independent direct host if the publisher HTML omits its table.
    for u in (PRIMARY,ALTERNATE,KDI_NOTICE):
        try:
            body,ev,url,_=get_doc(session,u)
            f=parse_main_notice(body); day=published(ev,body,"2026-12-09")
            print("energy_solar_document_fields host="+str(urlsplit(url).hostname)
                  +" full="+str(bool(f))+" core="+str(matches_dec9_core(body))+" date="+str(day))
            if f and day=="2026-12-09":
                return f,body,url,"정부 원문 직접 확인"
            if day!="2026-12-09" or not matches_dec9_core(body):
                raise ValueError("official date/core not verified")
            # Never accept media alone. A complete matching account may restore
            # the table and details unavailable in the live official HTML.
            for media in MEDIA_NOTICES:
                try:
                    detail=get_media_doc(session,media)
                    if matches_dec9_full(detail):
                        f=dict(DEC9)
                        f["source_notes"]="공식 핵심값 직접 확인 + 보도 원문 상세표 대조: "+media
                        return f,body+"\n"+detail,url,f["source_notes"]
                    errors.append("태양광 상세표 대조 불일치: "+str(urlsplit(media).hostname))
                except Exception as exc:
                    errors.append("태양광 상세표 원문 "+type(exc).__name__)
            raise ValueError("official core confirmed, full table still held")
        except Exception as exc:
            errors.append("태양광 12월9일 공식원문: "+type(exc).__name__+": "+str(exc)[:90])
    return None

def prior_comparison(body):
    s=compact(body)
    if not all(x in s for x in ("2026년도제1차태양광","공고용량","입찰상한가격")):
        return None
    cap=number(s,r"공고용량.{0,20}?(\d+)mw")
    price=number(s,r"입찰상한가격.{0,20}?(\d+\.\d+)원/kwh")
    if cap is None or price is None:
        return None
    return {"capacity":cap,"price":price}

def auction_title(t):
    s=compact(t)
    return ("태양광" in s and "경쟁입찰" in s) or (
        "재생에너지" in s and any(x in s for x in ("계약시장","계약전환시장","현물시장")) and any(x in s for x in ("고시","제정","개정","공고","시행")))

def generic_facts(title, body):
    """Conservative future notices: require round/stage plus actual labelled values.
    A result with only a PDF link is held, not confused with a new contract."""
    t,s=compact(title),compact(body)
    if not auction_title(title):
        return None
    if any(x in t for x in ("설명회","설문","참여의향","faq","질의응답")):
        return None
    a=re.search(r"(?<!\d)(20\d{2}|\d{2})년(?:도)?제?(\d+)차",t)
    if a:
        year,round_=a.groups()
        if len(year)==2:year="20"+year
        phase="result" if any(x in t for x in ("선정결과","낙찰결과")) else "notice"
        if "태양광" not in s or "경쟁입찰" not in s:
            return None
        metrics={}
        patterns={
            "공고용량 (MW)":r"공고용량.{0,30}?(\d+(?:\.\d+)?)mw",
            "입찰 상한가 (원/kWh)":r"(?:입찰상한가격|입찰상한가).{0,35}?(\d+(?:\.\d+)?)원/kwh",
            "응찰용량 (MW)":r"(?:총응찰용량|응찰용량|접수용량).{0,30}?(\d+(?:\.\d+)?)mw",
            "선정용량 (MW)":r"(?:최종선정용량|총선정용량|선정용량).{0,30}?(\d+(?:\.\d+)?)mw",
            "평균 낙찰가 (원/kWh)":r"평균(?:낙찰가격|낙찰가|선정가격).{0,35}?(\d+(?:\.\d+)?)원/kwh",
            "경쟁률 (대 1)":r"경쟁률.{0,12}?(\d+(?:\.\d+)?)대1",
        }
        for k,pat in patterns.items():
            v=number(s,pat)
            if v is not None:
                metrics[k]=v
        if phase=="result" and not any(k.startswith("선정용량") or k.startswith("평균 낙찰가") for k in metrics):
            return None
        if phase=="notice" and not any(k.startswith("공고용량") or k.startswith("입찰 상한가") for k in metrics):
            return None
        return {"year":year,"round":round_,"phase":phase,"metrics":metrics}
    # New contract-market regulation: exact official stage and explicit operative date/threshold.
    if "계약시장" in s and any(x in t for x in ("고시","제정","개정","시행","공고")):
        eff=re.search(r"(20\d\d)년(\d{1,2})월(\d{1,2})일(?:부터)?시행",s)
        if eff:
            return {"year":eff[1],"round":"market","phase":"regulation","effective":"-".join(eff.groups()),"metrics":{}}
    return None

def key(f):
    material={k:v for k,v in f.items() if k not in ("prior","deadline","briefing_time","source_notes")}
    identity="renewable-contract|" + str(f.get("year","2026"))+"|"+str(f.get("round","2"))+"|"+str(f.get("phase","notice"))
    # Different official mirrors with partial metric subsets are not new rounds.
    if "vintage" not in f:return identity
    return identity+"|"+hashlib.sha256(json.dumps(material,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:16]

def record(f, title, url, day, body):
    f=dict(f)
    k=key(f)
    return {"id":hashlib.sha256(k.encode()).hexdigest(),"title":title,"publisher":"정부·한국에너지공단 공식자료",
        "source":"재생에너지 계약시장 직접 조회","official":True,"url":url,"published":day,
        "category":"재생에너지 계약시장·태양광 입찰","plan_stage":"입찰 공고 (낙찰 전)" if f.get("phase")=="notice" else ("선정 결과" if f.get("phase")=="result" else "공식 제도 변경"),
        "stage":8,"event_key":k,"_solar_facts":f,"_original_body":body,"_original_url":url,
        "_original_fetch_error":"","_timeline_evidence":{"published":day,"published_source":"공식 게시일"}}

def candidates(soup, base):
    out={}
    for a in soup.find_all("a",href=True):
        t=a.get_text(" ",strip=True)
        u=urljoin(base,a["href"])
        if official(u) and auction_title(t) and not u.lower().endswith((".pdf",".zip",".hwp",".hwpx")):
            out[u]=t
    # RSS XML links may be text children rather than href attributes.
    for item in soup.find_all("item"):
        t=item.find("title"); link=item.find("link")
        if t and link and auction_title(t.get_text()):
            u=link.get_text(strip=True) or (link.get("href") or "")
            if official(u):out[u]=t.get_text(strip=True)
    return out

def collect():
    now=datetime.now(KST); rows=[]; errors=[]
    session=requests.Session()
    title="2026년 제2차 태양광 고정가격계약 경쟁입찰 공고"
    # Known missed official announcement: a bounded 21-day recovery, never
    # backdating the publication or suppressing it just because RSS was late.
    known_day="2026-12-09"
    if timedelta(0) <= now.date()-datetime.fromisoformat(known_day).date() <= timedelta(days=RECOVERY_DAYS):
        recovered=restore_dec9(session,errors)
        if recovered:
            f,body,url,note=recovered
            f.update({"year":"2026","round":"2","phase":"notice"})
            for name,src in (("1차 비교",PRIOR),("입찰 접수",SYSTEM),("설명회",BRIEFING)):
                try:
                    extra,_,_,_=get_doc(session,src)
                    es=compact(extra)
                    if name=="1차 비교":
                        prior=prior_comparison(extra)
                        if not prior:raise ValueError("prior comparison missing")
                        f["prior"]=prior
                    elif name=="입찰 접수":
                        if not re.search(r"2027[.\-/년]0?1[.\-/월]15.{0,14}18:00",es):
                            raise ValueError("closing date missing")
                        f["deadline"]="2027-01-15 18:00"
                    elif name=="설명회":
                        if not re.search(r"2026[.\-/년]12[.\-/월]16.{0,20}14:00.{0,6}14:30",es):
                            raise ValueError("briefing time missing")
                        f["briefing_time"]="14:00~14:30"
                except Exception as exc:
                    errors.append("태양광 "+name+": "+type(exc).__name__)
            rows.append(record(f,title,url,known_day,body))
            print("energy_solar_official_verified=true fields="+str(len(f))+" basis="+note)
        else:
            print("energy_solar_official_held=true")
    discovered={}
    for url in LISTS:
        try:
            r=session.get(url,headers=HEADERS,timeout=10);r.raise_for_status()
            if not official(r.url): raise ValueError("unexpected listing redirect")
            soup=BeautifulSoup(r.text,"xml" if "rss.do" in url else "html.parser")
            if "rss.do" in url and not soup.find(["rss","rdf:RDF","channel"]):
                raise ValueError("invalid RSS")
            if "rss.do" not in url and ("사업공고" not in soup.get_text() and "공지사항" not in soup.get_text()):
                raise ValueError("listing body missing")
            found=candidates(soup,url); discovered.update(found)
            print("energy_solar_discovery_ok="+urlsplit(url).hostname+" candidates="+str(len(found)))
        except Exception as exc:
            errors.append("태양광 공식 목록 "+urlsplit(url).hostname+": "+type(exc).__name__)
    for u,t in list(discovered.items())[:8]:
        title_key=compact(t)
        known_notice=bool(re.search(r"(?:2026|26)년(?:도)?제?2차",title_key)) and "태양광" in title_key and "공고" in title_key and "정정" not in title_key and "결과" not in title_key
        if u in (PRIMARY,ALTERNATE,TENDER,BRIEFING) or known_notice:
            continue
        try:
            body,ev,url,_=get_doc(session,u);day=published(ev,body)
            if not day:
                raise ValueError("original posting date unavailable")
            age=(now.date()-datetime.fromisoformat(day).date()).days
            if age<0 or age>RECOVERY_DAYS:continue
            f=generic_facts(t,body)
            if f:
                rows.append(record(f,t,url,day,body))
            elif auction_title(t) and not any(x in t for x in ("설명회","설문","FAQ","Q&A")):
                errors.append("재생에너지 원문 핵심값 확인 보류: "+t[:90])
        except Exception as exc:
            errors.append("재생에너지 공식 공고 "+type(exc).__name__)
    unique={x["event_key"]:x for x in rows}
    return list(unique.values()),errors

def lines(f):
    if "vintage" not in f:
        out=[f"• 공식 공고 단계: {f.get('phase','미확인')}"]
        out += [f"• {k}: {v:g}" for k,v in f.get("metrics",{}).items()]
        if f.get("effective"):out.append("• 시행일: "+f["effective"])
        out += ["• 발표·선정 결과와 실제 계약·설치·발전 매출은 별개.","• 다음 확인: 정정 공고·선정 MW·낙찰가격·실제 장기계약."]
        return out
    p=f["price"]; pr=f.get("prior")
    out=["• 현행 RPS(재생에너지 공급의무화) 마지막 입찰; 공고물량 상한 폐지, 낙찰용량은 아직 미확정."]
    if pr:
        delta=p-pr["price"]
        out+= [f"• 1차 공고용량 약 {pr['capacity']:,.0f}MW → 물량 상한 없음.",
               f"• 신규 설비 상한가격 {pr['price']:.3f} → {p:.3f}원/kWh ({delta:+.3f}원, {delta/pr['price']*100:+.2f}%)."]
    else:out.append(f"• 신규 상한가격 {p:.3f}원/kWh; 이전 공고 비교 원문 재확인 전.")
    if f.get("source_notes"):out.append("• "+f["source_notes"])
    out += [f"• 적격 응찰 경쟁률 {f['ratio']:g}:1, 선정용량은 적격 응찰의 약 {100/f['ratio']:.1f}% (공고 기준 계산, 실제 선정량 아님).",
        "• 기존 설비 준공연도별 상한가격(원/kWh): "+", ".join(a+" "+f"{v:.3f}" for a,v in zip(("2017년 이전~2017","2018","2019","2020","2021~2026"),f["vintage"])),
        f"• 탄소검증모듈 1등급 +{f['premium1']:g}원, 2등급 +{f['premium2']:g}원/kWh (선정가격에 추가, 1차와 동일).",
        f"• 계약기간 신규 {f['term']:g}년; 기존은 {f['term']:g}년에서 운영기간을 뺀 잔여기간.",
        f"• 제출서류 {f['old_docs']:g}→{f['new_docs']:g}종 ({(f['new_docs']/f['old_docs']-1)*100:+.1f}%).",
        "• 온라인 설명회 "+f["briefing"]+" "+f.get("briefing_time","시각 미확인"),
        "• 접수 마감: "+f.get("deadline","입찰시스템 원문 재확인 전"),
        "• 2027~2029년 매년 현물설비 계약 전환시장; 2029-12-31 REC(재생에너지 공급인증서) 현물시장 종료.",
        "• 의미: 발전사업자의 장기 수입 불확실성 완화 가능. 가격 경쟁·금융비용·계통 접속·출력제어 위험은 남음.",
        "• 저탄소 모듈 수요 및 태양광 설비 발주에 우호적일 수 있으나 실제 계약·발주·매출과 주가 반영은 별도 확인.",
        "• 다음 확인: 신청 → 적격 응찰·선정 MW/가격 → 공급의무자 계약 → 착공·계통 접속 및 발전. 2027년 새 계약시장 고시·운영."]
    return out
