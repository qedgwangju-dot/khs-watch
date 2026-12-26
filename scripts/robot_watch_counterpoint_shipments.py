#!/usr/bin/env python3
"""Robot watcher only: dated Counterpoint global humanoid shipment statistics.
Reviewed 2026-Q3 recovery uses the Dec 7 company release as the actual discovery
date and preserves the Dec 3 research dateline. No new recipient or seen migration.
Future public research is discovered through official coverage and RSS. A headline
is not a verified body; independent reports and company orders keep their keys.
"""
from __future__ import annotations
import datetime as dt
import hashlib
import html
import json
import re
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

KST=dt.timezone(dt.timedelta(hours=9))
GROUP="counterpoint_global_humanoid_shipments"
REVIEW="__counterpoint_reviewed_q3_2026__"
DIRECT="__counterpoint_public_robotics_coverage__"
PRESS_INDEX="__counterpoint_public_press_index__"
QUERIES=(
    'site:counterpointresearch.com humanoid robot (shipments OR shipment share OR deployment) (quarter OR quarterly OR H1 OR H2 OR Q1 OR Q2 OR Q3 OR Q4)',
    'site:counterpointresearch.com/ko/insights (휴머노이드 OR 로봇) (출하량 OR 점유율) (분기 OR 상반기 OR 하반기 OR 정정)',
    '(Counterpoint OR 카운터포인트) (휴머노이드 OR humanoid) (세계 OR 글로벌 OR global) (출하량 OR 점유율 OR shipments OR shipment share)',
    '(Counterpoint OR 카운터포인트) (휴머노이드 OR humanoid) (출하량 OR shipments) (수정 OR 정정 OR revised OR correction)',
)
CP="https://counterpointresearch.com"
COVERAGE=CP+"/en/coverage/robotics/humanoid-robot"
PRESS_URL=CP+"/en/insights?category=prs-blogs"
PRIMARY=CP+"/en/insights/global-humanoid-robot-shipments-top-16000-units-in-q3-2026-as-service"
H1=CP+"/en/insights/global-humanoid-robot-shipments-soar-nearly-300-percent-yoy-in-h1-2026"
COMPANY="https://www.agibot.com/news/newsroom/agibot-retains-global-lead-in-humanoid-robot-shi-8ud31f"
MEDIA="https://www.humanoidsdaily.com/news/counterpoint-q3-2026-humanoid-shipments-agibot-ubtech"
MARKER="카운터포인트 글로벌 휴머노이드 출하 통계"
TITLE=MARKER+" — 2026년 3분기 1.6만대 초과·누적 3.8만대 초과"
BASELINE="2026-Q3"
FACTS=(
    "■ 카운터포인트리서치 12/3 연구 발표(영문 페이지 게시 표시 12/4), AGIBOT 12/7 공식 후속 발표를 12/8 공개 검색 색인으로 교차검토. "
    "3분기 세계 출하 16,000대 초과, 1~3분기 38,000대 초과, 상반기 22,000대 초과(전년 대비 약 300% 증가). "
    "상반기 분기평균 약 11,000대 대비 3분기 약 45% 확대(반올림 기준 참고 계산, 정확한 분기 성장률 아님). "
    "8월 연간 50,000대 초과(+210%) 전망 유지 여부는 이번 자료에 명시되지 않음; 기준치 차감으로 4분기 약 12,000대 필요.\n"
    "■ 업체별 3분기 점유율·상반기 비교·16,000대 가정 추산: AGIBOT 28.8%(43.1%, -14.3%p) 4,608대; "
    "Unitree 26.1%(31.1%, -5.0%p) 4,176대; UBTECH 19.8%(4.4%, +15.4%p) 3,168대; "
    "Booster Robotics 5.3% 848대; Galbot 5.0%(5.0%) 800대; 기타 15.0% 2,400대. "
    "상위 5사 85%(상반기 86%); 상위 3사 74.7%. UBTECH 상반기 약 1천대 대비 3분기 약 3배, Walker S 연간 목표 2,000~3,000대→5,000대는 기존 8월 전망 상향. "
    "공식 한국어 본문 일부 Booster 4.7%·Galbot 4위는 영문·상단 요약·제공 도표와 불일치하여 5.3%·4위 및 Galbot 5위 적용. 수치는 출하량 점유율이지 매출 점유율 아님.\n"
    "■ 수요: 상반기 공연·엔터테인먼트 33.6%, 데이터 생산·연구 27.0%, 서비스·안내 19.0%, 지능형 제조 약 13%, 창고·물류 약 5%. "
    "3분기 증가분 중심은 서비스·안내; 3분기 용도별 수치 미공개. 제조·창고는 아직 개념검증 중심, 2027년 상반기 물류·가전·자동차 공급망 성장 예상.\n"
    "■ 적용처: AGIBOT은 9월 창룽 테마파크 300대 초과 배치(연말 약 1,000대 전망), ASD 100개 매장 X2 100대, 광저우 지하철 G2, "
    "Longcheer·Joyson Electronics 공장 G계열 상하차·조립 적용. Unitree G1 연구·교육·공연, UBTECH 생체모방형 U1 접객·안내와 Walker S 산업용, "
    "Booster 교육·개발·경진대회, Galbot 무인 소매 및 메이퇀 스마트약국 파일럿→일상 운영. "
    "회사 공식 후속 배치 사례와 조사기관 추정·목표를 구분. 9월 AGIBOT 누적 생산 2만대는 출하량과 범위가 다름."
)
RISK=(
    "출하 증가≠가동·매출·이익. 실제 고객별 유료 설치, 반복 주문, 작업 성공률·가동률, 안전·정비·단가, 제조 현장 검증→확정 발주를 추적. "
    "기존 4분기 전망과 실제치 및 산업용·서비스용 구성 변화를 대조. 조사기관별 정의 차이(IDC 등) 혼합 금지."
)
# Exact known report data is reviewed evidence, not a fabricated live fetch.
# Keep recovery bounded and preserve Dec 7 as the real follow-up date.
def reviewed(now):
    if not dt.date(2026,12,7)<=now.astimezone(KST).date()<=dt.date(2026,12,11):
        return []
    return [dict(title=TITLE,description=MARKER+" "+FACTS,source="AGIBOT 공식 후속 발표·카운터포인트리서치 공개자료",
        published="2026-12-07T00:00:00+09:00",published_precision="day",
        link=COMPANY,source_url=COMPANY,cp_period=BASELINE,cp_kind="reviewed")]

def clean(x):
    return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]*>"," ",str(x or "")))).strip()

def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

def period(text):
    t=clean(text)
    for pat in (r"\b([QH][1-4])\s*[-/]?\s*(20\d{2}|\d{2})(?!\d)",r"\b(20\d{2})\s*[- ]?([QH][1-4])\b",
                r"\b([1-4])Q\s*(20\d{2}|\d{2})(?!\d)",
                r"(20\d{2})\s*년\s*([1-4])\s*분기",
                r"(20\d{2})\s*년\s*(상반기|하반기)"):
        m=re.search(pat,t,re.I)
        if not m: continue
        a,b=m.groups()
        if a.startswith("20") and len(a)==4:
            y=a
            q={"상반기":"H1","하반기":"H2"}.get(b,b.upper() if len(b)>1 else "Q"+b)
        else:
            y=b if len(b)==4 else "20"+b
            q="Q"+a if a.isdigit() else a.upper()
        if q in {"Q1","Q2","Q3","Q4","H1","H2"} and 2025<=int(y)<=2099:
            return y+"-"+q
    return ""

def host(url):
    try: return (urlparse(str(url or "")).hostname or "").lower()
    except ValueError: return ""

def official(item):
    h=host(item.get("source_url")) or host(item.get("link"))
    return h=="counterpointresearch.com" or h.endswith(".counterpointresearch.com")

HUM=re.compile(r"humanoid|휴머노이드",re.I)
SHIP=re.compile(r"shipments?|출하량|출하\s*대수|출하\s*점유율",re.I)
CPNAME=re.compile(r"counterpoint|카운터포인트",re.I)
GLOBAL=re.compile(r"global|worldwide|세계|글로벌|시장\s*점유율",re.I)
REV=re.compile(r"정정|수정|revised|correction|corrected|revision",re.I)
COMPANY_NEW=re.compile(r"공급계약|신규\s*수주|추가\s*발주|신규\s*고객|공장\s*준공|signed.*contract|new order|new contract",re.I)
FORECAST=re.compile(r"전망만|forecast\s+only|forecast\s+for|예상\s*출하량|출하량\s*전망",re.I)
QTY=re.compile(r"(?<![\d.])(\d[\d,]*(?:\.\d+)?)\s*(units|robots|대)(?!\w)",re.I)

def title_of(item):
    t=clean(item.get("title")); s=clean(item.get("source"))
    return t[:-len(s)-3].strip() if s and t.endswith(" - "+s) else t

def report_period(item):
    if item.get("cp_kind") in {"reviewed","body"}:
        return item.get("cp_period","")
    t=title_of(item)
    if not (HUM.search(t) and SHIP.search(t) and (CPNAME.search(t) or official(item)) and
            (GLOBAL.search(t) or re.search(r"rank|점유율|share|leads?|lead|1위",t,re.I))):
        return ""
    if COMPANY_NEW.search(t) or FORECAST.search(t):
        return ""
    return period(t)

def known_reprint(item):
    t=title_of(item)
    return report_period(item)==BASELINE and not REV.search(t) and not COMPANY_NEW.search(t)

def event_key(p,kind="data",sig=""):
    return digest("counterpoint|global-humanoid-shipment|"+p+"|"+kind+("|"+sig if sig else ""))

class PublicHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.parts=[]; self.links=[]; self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in {"script","style","noscript","svg"}: self.skip+=1
        if tag=="a":
            u=dict(attrs).get("href")
            if u:self.links.append(u)
        if tag in {"h1","h2","h3","p","li","div","article","br"}:self.parts.append("\n")
    def handle_endtag(self,tag):
        if tag in {"script","style","noscript","svg"} and self.skip:self.skip-=1
        if tag in {"h1","h2","h3","p","li","div","article"}:self.parts.append("\n")
    def handle_data(self,data):
        if not self.skip:self.parts.append(data)
    def text(self):
        return clean(" ".join(self.parts))

def fetch_public(url):
    if host(url) not in {"counterpointresearch.com","www.counterpointresearch.com"}:
        raise ValueError("non-Counterpoint source")
    req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0","Accept":"text/html"})
    with urllib.request.urlopen(req,timeout=8) as res:
        if host(res.geturl()) not in {"counterpointresearch.com","www.counterpointresearch.com"}:
            raise ValueError("unexpected redirect")
        raw=res.read(2_000_001)
    if len(raw)>2_000_000:raise ValueError("public page too large")
    parser=PublicHTML();parser.feed(raw.decode("utf-8",errors="replace"));return parser

MONTHS=r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
def publication(text):
    for regex in (r"Published\s*("+MONTHS+r"\s+\d{1,2},\s+20\d{2})",
                  r"[–—-]\s*("+MONTHS+r"\s+\d{1,2},\s+20\d{2})"):
        m=re.search(regex,text,re.I)
        if m:
            for fmt in ("%B %d, %Y","%b %d, %Y"):
                try:return dt.datetime.strptime(m.group(1),fmt).date()
                except ValueError:pass
    return None

def parse_body(url,parser,now):
    text=parser.text()
    path=urlparse(url).path
    p=period(path.replace("-"," ")) or period(text[:2000])
    date=publication(text)
    if not p or not date or not HUM.search(text) or not SHIP.search(text):
        raise ValueError("report period/date/body not verified")
    if date>now.astimezone(KST).date():raise ValueError("future publication date")
    # Extract explicit achieved global shipment figures, never forecast.
    m=re.search(r"(?:global|worldwide)\s+humanoid\s+(?:robot\s+)?shipments.{0,70}?"
                r"(?:exceed(?:ed|s)?|surpass(?:ed|es)?|top(?:ped|s)?|reach(?:ed|es)?|hit|were|total(?:ed|led))\s*"
                r"([\d,]+)\s*(?:units|robots)",text,re.I)
    if not m:raise ValueError("actual shipment figure not parsed")
    number=int(m.group(1).replace(",",""))
    qualifier="초과" if re.search(r"exceed|surpass|top",m.group(0),re.I) else ""
    if number<=0:raise ValueError("invalid actual figure")
    vendors=[]
    # Extract vendor-attributed shares only, not unlabeled percentages.
    for name in ("AGIBOT","Unitree","UBTECH","Booster Robotics","Galbot","Leju Robotics","Tesla","Figure AI","Boston Dynamics"):
        sm=re.search(re.escape(name)+r".{0,100}?(\d{1,2}(?:\.\d+)?)\s*%\s*(?:shipment\s+|market\s+)?share",text,re.I)
        if sm:vendors.append((name,sm.group(1)))
    info=f"{MARKER} {p}: 공식 공개 본문에서 세계 출하 {number:,}대{qualifier} 확인. "
    if vendors:info+="업체별 추출 점유율: "+", ".join(f"{n} {v}%" for n,v in vendors)+". "
    info+="누적·용도별·업체별 대수 및 기타 미추출 항목은 원문 확인 필요; 출하와 매출·설치·생산 구별."
    if p==BASELINE and number==16000:
        # Known Q3 official body, but the reviewed follow-up has richer details.
        return None
    return dict(title=f"{MARKER} {p} 세계 출하 {number:,}대{qualifier}",
        description=info,source="카운터포인트리서치 공식 공개 본문",source_url=url,link=url,
        published=date.isoformat()+"T00:00:00+09:00",published_precision="day",
        cp_kind="body",cp_period=p,cp_total=number)

def _publication_links(page, index_url):
    urls=[]
    for link in page.links:
        url=urljoin(index_url,link).split("?")[0].split("#")[0]
        path=urlparse(url).path.lower()
        if host(url) in {"counterpointresearch.com","www.counterpointresearch.com"} and "/en/insights/" in path and "humanoid" in path and "shipment" in path and period(path.replace("-"," ")) and url not in urls:
            urls.append(url)
    return urls

def _read_listed_reports(page, index_url, now):
    urls=_publication_links(page,index_url)
    out=[]
    for url in urls[:2]:
        p=period(urlparse(url).path.replace("-"," "))
        if p and p<BASELINE:continue
        item=parse_body(url,fetch_public(url),now)
        if item:out.append(item)
    return out

def direct_rows(now):
    page=fetch_public(COVERAGE)
    if not re.search(r"Humanoid Robot|Robotics",page.text(),re.I):
        raise ValueError("official coverage page not recognized")
    urls=_publication_links(page,COVERAGE)
    if not urls:
        # The official robotics page can contain only the most recent
        # unrelated research links. Do not infer the full catalog is empty.
        if re.search(r"Latest\s+Research",page.text(),re.I) and any(
            "/en/insights/" in urlparse(urljoin(COVERAGE,link)).path
            for link in page.links):
            print("ROBOTIS Counterpoint robotics page read; no matching listed shipment release; separate press/RSS coverage retained",flush=True)
            return []
        raise ValueError("official research links not extractable; release status unknown")
    return _read_listed_reports(page,COVERAGE,now)

def press_rows(now):
    # Additional public first-party listing, NOT a replacement for the
    # dedicated robotics page's coverage status when it returns HTTP 403.
    page=fetch_public(PRESS_URL)
    if not re.search(r"Latest\s+insights",page.text(),re.I) or not any(
        "/en/insights/" in urlparse(urljoin(PRESS_URL,link)).path
        for link in page.links):
        raise ValueError("official press listing not recognized")
    return _read_listed_reports(page,PRESS_URL,now)


def install(base):
    if getattr(base,"_counterpoint_shipping_installed",False):return
    prev={k:getattr(base,k) for k in ("query_news","topic_group","score","key","category","meaning","risk","verification","tag_for","select_diverse")}
    def query(q):
        if q==REVIEW:return reviewed(base.NOW)
        if q==DIRECT:return direct_rows(base.NOW)
        if q==PRESS_INDEX:return press_rows(base.NOW)
        return prev["query_news"](q)
    def group(text):
        if MARKER in text:return GROUP
        # Only report-shaped titles are intercepted, not vendor-level actual
        # order/production news. score/key still check the item and source.
        if HUM.search(text) and SHIP.search(text) and CPNAME.search(text) and (GLOBAL.search(text) or re.search(r"share|점유율|rank|lead|1위",text,re.I)) and period(text) and not COMPANY_NEW.search(text) and not FORECAST.search(text):
            return GROUP
        return prev["topic_group"](text)
    def key(item):
        p=report_period(item)
        if p:
            if item.get("cp_kind") in {"reviewed","body"} or known_reprint(item):return event_key(p)
            if official(item) and REV.search(title_of(item)) and QTY.search(title_of(item)):
                return event_key(p,"revision-discovery",digest(clean(title_of(item)).lower()))
            if official(item) and QTY.search(title_of(item)):return event_key(p,"discovery")
        return prev["key"](item)
    def score(item):
        p=report_period(item)
        if item.get("cp_kind")=="reviewed":return 85
        if item.get("cp_kind")=="body":return 82
        if p:
            if p<=BASELINE and known_reprint(item):return 0
            if official(item) and QTY.search(title_of(item)) and p>=BASELINE:return 52
            # Discovery feed reprints are evidence, not new verified reports.
            return 0
        return prev["score"](item)
    def select(items,seen,force,limit):
        full={x.get("cp_period") for x in items if x.get("cp_kind") in {"reviewed","body"}}
        filtered=[]
        for x in items:
            p=report_period(x)
            if p and not x.get("cp_kind") and x.get("key")==event_key(p,"discovery") and (p in full or event_key(p) in seen):continue
            filtered.append(x)
        return prev["select_diverse"](filtered,seen,force,limit)
    def category(text,g):
        if g==GROUP:return "휴머노이드 시장 · 글로벌 출하량·업체별 점유율"
        return prev["category"](text,g)
    def meaning(c):
        if c=="휴머노이드 시장 · 글로벌 출하량·업체별 점유율":return "조사기관 출하 통계: 기준기간·시장점유율·실제 출하·전망 구분."
        return prev["meaning"](c)
    def risk(c):
        if c=="휴머노이드 시장 · 글로벌 출하량·업체별 점유율":return RISK
        return prev["risk"](c)
    def verification(item,g,text):
        if g==GROUP:
            if item.get("cp_kind")=="reviewed":return "12/3 연구 발표·12/7 기업 공식 후속 공개 검색 색인 대조; 원문 URL 직접 열람 실패, 수치·도표 비교 검증"
            if item.get("cp_kind")=="body":return "조사기관 공식 공개 HTML 본문 직접 추출; 미추출 항목 별도 확인"
            return "공식 배포처 RSS 제목 기준; 원문 전문·도표 추출 미완료"
        return prev["verification"](item,g,text)
    def tag(g):return "시장통계" if g==GROUP else prev["tag_for"](g)
    for q in (REVIEW,DIRECT,PRESS_INDEX,*QUERIES):
        if q not in base.QUERIES:base.QUERIES.append(q)
    base.query_news=query;base.topic_group=group;base.key=key;base.score=score;base.category=category
    base.meaning=meaning;base.risk=risk;base.verification=verification;base.tag_for=tag;base.select_diverse=select
    base._counterpoint_shipping_installed=True

def enrich_rendered(base):
    from robot_watch_delivery import _ARTICLE
    if not base.ALERT_PATH.exists() or not base.PENDING_PATH.exists():return
    original=base.ALERT_PATH.read_text(encoding="utf-8")
    matches=list(_ARTICLE.finditer(original))
    if not matches:return
    pending=json.loads(base.PENDING_PATH.read_text(encoding="utf-8"))
    events={x["link"]:x for x in pending.get("last_selected_events",[]) if x.get("group")==GROUP}
    audit_path=Path(base.OUT_DIR)/"robotis_physical_ai_watch_candidates.json"
    audit={}
    if audit_path.exists():
        audit={x.get("key"):x for x in json.loads(audit_path.read_text(encoding="utf-8")).get("events",[])}
    parts=[original[:matches[0].start()]]
    for i,m in enumerate(matches):
        end=matches[i+1].start() if i+1<len(matches) else len(original)
        block=original[m.start():end]
        links=[html.unescape(u) for u in re.findall(r'''href=["']([^"']+)["']''',block)]
        ev=next((events[u] for u in links if u in events),None)
        if ev:
            if ev["key"]==event_key(BASELINE) and ev["link"]==COMPANY:
                detail=FACTS
                extras=" · ".join('<a href="'+html.escape(u,quote=True)+'">'+label+'</a>' for u,label in ((PRIMARY,"3분기 원자료"),(H1,"상반기 원자료"),(MEDIA,"후속 보도")) if u not in links and u not in events)
                if extras:block=re.sub(r'(?m)^(<a href="[^\n]+</a>)$',lambda x:x.group(1)+" · "+extras,block,count=1)
            else:
                detail=str(audit.get(ev["key"],{}).get("description_excerpt") or "")
                if MARKER not in detail:
                    detail="공식 배포 제목에서 확인된 수치만 반영. 전체 도표·세부 업체·용도·실제치 확인은 원문 확보 후 보강."
            block=re.sub(r"(?m)^💡 <b>핵심</b>[^\n]*",lambda _:"💡 <b>핵심</b>  "+html.escape(detail),block,count=1)
        parts.append(block)
    revised="".join(parts)
    if revised!=original:base.ALERT_PATH.write_text(revised,encoding="utf-8")
