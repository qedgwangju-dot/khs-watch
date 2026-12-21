#!/usr/bin/env python3
"""Korean AI-RAN scope only: Dec 8 government hub and distinct KT research.
Preserve both already-confirmed message-459 keys. Do not replay that MOU.
One bounded, independently reviewed KT event uses its real publication date.
New budgets, delivery/installation, performance and contract changes are not
treated as old reprints. Existing delivery and state code remains unchanged.
"""
from __future__ import annotations
import datetime as dt
import hashlib
import html
import json
import re
import unicodedata
from urllib.parse import urlparse
from pathlib import Path

KST=dt.timezone(dt.timedelta(hours=9))
DAY=dt.date(2026,12,8)
END=dt.date(2026,12,12)
GROUP="korea_airan_physical_ai_projects"
MARKER="국내 AI-RAN 프로젝트"
REVIEW="__korea_airan_kt_20261208_reviewed__"
RECORDS=json.loads("[{\"key\":\"41ad160b21603cd2971b2d46f1efdda46ba1495e06f4108b5846a6e8455b5640\",\"group\":\"airan\",\"title\":\"과기정통부·엔비디아, 연세대에 'AI-RAN 실증 거점' 구축 - 뉴시스\",\"link\":\"https://news.google.com/rss/articles/CBMiYEFVX3lxTE1YdGFURDFEalRwM2kxeWttWXJUb2JuUkFOTzZpa01BS2U5Qjh0Z0lNT3U1NDR4WTFfUjlVR3Q2dkRBZEMzS3Y4a252SEFOZ3lLRS0tN0RGMUt5YlQ2eDMxSdIBeEFVX3lxTFBWc0pLZEJBdHI3QnRSbENHNlZ5ME1JN1lheWZsTGpoOG1jQmV5ZmVHUVEydVNCX3FlNEg3aXhBVDZubnlxZU42ZVdzWFl2ZEh1V21oT3pRVzF6SzI5dENKQUN4aFB2dDhLZzlzdDBNUWEyVmtWNkwwWA?oc=5\",\"source\":\"뉴시스\",\"source_url\":\"https://www.newsis.com\",\"published\":\"2026-12-08T07:00:00+00:00\"},{\"key\":\"8ba1ec30d1a6386654e44d98f5b11996edb9727a5ada5cabeedffe797ca1dad5\",\"group\":\"airan\",\"title\":\"과기정통부, 엔비디아와 AI-RAN 협력 본격화…피지컬 AI 시대 대비 - 디지털투데이\",\"link\":\"https://news.google.com/rss/articles/CBMic0FVX3lxTFA1cEdyamZrcHZjdUJSd2pSX2VXeDJNX294V1Q2XzhqNG9VRVdUVVZYdmlQekFsMGNuVmRCM3QwbUtJdVllaV9WRTFZeExBc1BfRTBnR3diSDFtVS1Md1FsVXdGLVY3SFJibjRxa1hGRWdEOGM?oc=5\",\"source\":\"디지털투데이\",\"source_url\":\"https://www.digitaltoday.co.kr\",\"published\":\"2026-12-08T07:00:00+00:00\"}]")
HISTORY=frozenset(x["key"] for x in RECORDS)
MOU_KEY=RECORDS[0]["key"]
KT_KEY=hashlib.sha256(b"korea|nvidia|kt|2026-12-08|three-research-tracks").hexdigest()
KT_URL="https://www.yna.co.kr/amp/view/AKR20261208098200017"
KT_NEWSIS="https://www.newsis.com/view/NISX20261208_0003899842"
KT_ET="https://www.etnews.com/20261208000310"
GOV_URL="https://m.korea.kr/briefing/pressReleaseView.do?newsId=156792777&pWise=mSub&pWiseSub=C2"
GOV_NEWS="https://www.yna.co.kr/amp/view/AKR20261208132200017"
PLAN="https://www.korea.kr/news/policyNewsView.do?newsId=148956736"
NVIDIA="https://www.nvidia.com/en-us/industries/telecommunications/ai-ran/"
RFHIC="https://rfhic.com/news/rfhic-newsletter-november-2026/"
KMW="https://samara.kr/disclosure/20260814003461"
EXHIBIT="https://6gvisionfest.org/en/exhibitorlist"
USER_MARKET="https://www.market-ink.co.kr/news/articleView.html?idxno=16612"
USER_MK="https://stock.mk.co.kr/news/view/1213507"
QUERIES=(
 '(KT OR 케이티) (엔비디아 OR NVIDIA) (6G OR "AI-RAN" OR 시맨틱 OR "마이크로 AI 엣지" OR "semantic communication" OR "micro AI edge")',
 '(과기정통부 OR 연세대 OR MSIT OR Yonsei) (엔비디아 OR NVIDIA) ("AI-RAN" OR 지능형기지국 OR 지능형 기지국 OR "6G AI-RAN Research and Education Open Hub") (협약 OR 장비 OR 납품 OR 실증 OR 개소 OR 발주 OR 구축 OR 검수)',
 '(site:kt.com OR site:kt.co.kr OR site:msit.go.kr OR site:korea.kr OR site:yonsei.ac.kr OR site:nvidia.com) (AI-RAN OR 6G OR 시맨틱 OR semantic OR "micro AI edge") (KT OR 연세 OR Korea OR 국내 OR 한국)',
 '(RFHIC OR 알에프에이치아이씨 OR KMW OR 케이엠더블유 OR HFR OR 쏠리드 OR 우리넷 OR 자람테크놀로지 OR 코위버) (AI-RAN OR 6G OR 지능형기지국) (공급계약 OR 수주 OR 납품 OR 발주 OR 고객승인 OR 검증 OR 실증 OR 단가 OR 지연 OR 취소)',
)
TITLE=MARKER+" — KT·엔비디아 3개 분야 연구개발 협력, 2027년 국사 GPU 실증 추진"
DETAIL=(
 "■ 신규 사건: 12/8 모바일 코리아 2026에서 KT·엔비디아가 AI 기반 6G 연구개발 협력을 공개. "
 "① 마이크로 AI 엣지: 2027년부터 일부 통신 국사에 GPU(그래픽처리장치) 가속 컴퓨팅 적용 검증. "
 "② 시맨틱 통신: Jetson Orin NX 소형 연산 모듈·CUDA-X를 활용해 영상·음성 중 필요한 정보를 추출해 전송하고 로봇 서비스 적용성 검증. "
 "③ AI-RAN(인공지능 기반 무선접속망): Aerial 플랫폼으로 통신망 운용과 AI 연산 공유 가능성 단계적 검증. "
 "KT·HD현대삼호는 GPU와 5G를 연결한 피지컬 AI 서비스 실증 중이며 통신시설 점검 로봇 자동화는 검토 단계. "
 "국사 수·GPU 물량·투자금·상용 계약액·매출은 미공개.\n"
 "■ 기존 정부 협약(459번에서 이미 발송): 12/8 과기정통부·엔비디아 업무협약, 2025년 10월 K-컨소시엄 협력의 후속. "
 "연세대 개방형 연구·실증 허브에 엔비디아가 장비를 현물 지원하고 정부가 연구개발·실증·인력양성 연계. "
 "장비 금액·수량 및 실제 반입·가동은 미확인. 2030년 AI-RAN 500개 이상은 2025년 12월 18일 정부 전략의 기존 산업·서비스 거점 목표이며 "
 "신규 500개 발주나 엔비디아의 500개 직접 투자·납품 확약이 아님. 참여 주체는 통신 3사·삼성전자·ETRI(한국전자통신연구원)·연세대.\n"
 "■ 기술·수혜 구분: NVIDIA 공식 Aerial 설명에서 소프트웨어 기반 6G 전환을 제시하지만 해당 플랫폼을 전제로 한 주장. "
 "기존의 모든 5G 무선장비가 무교체로 6G를 지원한다는 확정 사실은 아님. 주파수·안테나·무선부·연산용량·표준 호환성 검증 필요. "
 "RFHIC(218410)는 질화갈륨 고주파 전력증폭 소자·증폭기, 이번 6G 행사 전시 확인. "
 "케이엠더블유(032500)는 기지국 필터·안테나·무선장비 사업 확인. 양사 이번 공급계약 미확인. "
 "행사 공식 전시 명단의 HFR·쏠리드·우리넷·자람테크놀로지·코위버도 참여 자체를 수주로 판단하지 않음. "
 "장비 재사용은 신규 무선부 교체 수요를 낮출 수 있는 반면 GPU·엣지 서버·전력·네트워크 및 소프트웨어 수요는 별도 검증.\n"
 "■ 출처 한계: KT 발표 인용 연합뉴스·뉴시스·전자신문 대조, KT 자체 발표 원문 미확보. 정부 발표 검색 결과·기존 정책·엔비디아 공식 기술 페이지·RFHIC 공식 전시 공지 대조. "
 "사용자가 제공한 마켓잉크·매일경제 링크는 직접 열람 및 대체주소 재시도 실패; 매일경제 발언 전문은 미확인."
)
RISK=("협약→예산·구매주문→연구장비 반입→검증→유료 실증·상용화→매출로 단계 추적. "
      "통신 지연·작업 성공률·GPU 이용률·전력/냉각·데이터 보안·장비 재사용 범위·인증·표준·실제 발주량을 확인. "
      "연구·정책 목표·전시 참여는 확정 수주가 아님.")
NV=re.compile(r"엔비디아|\bNVIDIA\b",re.I)
KT=re.compile(r"(?<![A-Za-z0-9])KT(?![A-Za-z0-9])|케이티",re.I)
GOV=re.compile(r"과기정통부|과학기술정보통신부|(?:한국|대한민국)\s*정부|정부|MSIT|연세대|Yonsei",re.I)
NETWORK=re.compile(r"AI[-\s]?RAN|지능형\s*기지국|6G|6세대|시맨틱\s*통신|semantic communication|마이크로\s*AI\s*엣지|micro AI edge",re.I)
MATERIAL=re.compile(
 r"추가\s*(?:발주|수주|납품|계약|지원|예산|투자|물량|공급)|신규\s*(?:계약|수주|발주|고객)|"
 r"(?:납품|반입|설치|구축|검수|인증|검증|실증|상용화)\s*(?:을|를|이|가)?\s*(?:완료|통과|성공)|"
 r"(?:장비|허브|거점|국사|기지국|서비스)\s*(?:이|가)?\s*(?:개소|가동\s*개시|운영\s*개시|착공)|"
 r"본계약|공급계약|확정\s*발주|수주\s*확정|입찰|낙찰|매출\s*인식|실제\s*(?:납품|출하|가동|발주|설치)|"
 r"(?:규모|금액|예산|물량|일정|목표|계약|사업).{0,18}(?:상향|하향|변경|철회|취소|연기|지연|확정)|"
 r"정정|수정\s*발표|additional\s+(?:order|investment|delivery)|contract\s+signed|"
 r"(?:opened|commissioned|cancelled|revised|awarded)|pilot\s+(?:completed|succeeded)",re.I)
COOP=re.compile(r"협력|협약|맞손|동맹|공동\s*(?:개발|연구)|개발\s*추진|연구\s*개발|cooperat|collaborat|partnership",re.I)
STOCK=re.compile(r"특징주|급등|상한가|테마주|주가|관련주",re.I)

def clean(v):
    return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]*>"," ",str(v or "")))).strip()
def title(item):
    t=clean(item.get("title")); s=clean(item.get("source"))
    return t[:-len(s)-3].strip() if s and t.endswith(" - "+s) else t
def norm(v):
    return re.sub(r"[^a-z0-9가-힣]","",unicodedata.normalize("NFKC",clean(v)).casefold())
def day(item):
    try:
        x=dt.datetime.fromisoformat(str(item.get("published") or "").replace("Z","+00:00"))
        return x.astimezone(KST).date() if x.tzinfo else None
    except (ValueError,TypeError,OverflowError):return None
def host(url):
    try:return (urlparse(str(url or "")).hostname or "").lower()
    except ValueError:return ""
def same_url(url,ref):
    try:
        u,v=urlparse(str(url or "")),urlparse(ref)
        return u.hostname==v.hostname and u.path==v.path and (not v.query or u.query==v.query)
    except ValueError:return False
def plain_rss(item):
    t,s=norm(title(item)),norm(item.get("source"))
    allow={"",t,t+s,t+s+s,s+t}
    return all(norm(item.get(k)) in allow for k in ("description","summary","body","content","article_text"))
def combined_body(item):
    return " ".join(clean(item.get(k)) for k in ("description","summary","body","content","article_text"))
def official(item):
    h=host(item.get("source_url")) or host(item.get("link"))
    return any(h==x or h.endswith("."+x) for x in ("kt.com","kt.co.kr","msit.go.kr","korea.kr","yonsei.ac.kr","nvidia.com","rfhic.com","rfhic.co.kr","kmw.co.kr","hfrnet.com","solid.co.kr","dart.fss.or.kr","kind.krx.co.kr"))
def reliable(item):
    h=host(item.get("source_url")) or host(item.get("link"))
    return official(item) or any(h==x or h.endswith("."+x) for x in ("yna.co.kr","newsis.com","etnews.com","edaily.co.kr","mk.co.kr","digitaltoday.co.kr"))
def identity(item):
    return (norm(title(item)),norm(item.get("source")),day(item))
EXACT={identity(x) for x in RECORDS}
def family(item):
    if item.get("korea_airan_reviewed"):return "kt"
    d=day(item); t=title(item)
    if not d or not DAY<=d<END or MATERIAL.search(t):return ""
    # Do not consume a later substantive body merely because it shares a title.
    # Known literal publisher URLs can be recognized when their body is unchanged
    # or the available input is only the headline. Other detailed bodies retain
    # independent processing.
    if not plain_rss(item):return ""
    if identity(item) in EXACT:return "mou"
    urls=[item.get(k) for k in ("link","original_url","canonical_url")]
    if any(same_url(u,v) for u in urls for v in (GOV_URL,GOV_NEWS,USER_MARKET)):
        return "mou"
    if any(same_url(u,v) for u in urls for v in (KT_URL,KT_NEWSIS,KT_ET)):
        return "kt"
    if NV.search(t) and KT.search(t) and NETWORK.search(t) and COOP.search(t) and not GOV.search(t):
        return "kt"
    if NV.search(t) and GOV.search(t) and NETWORK.search(t) and re.search(r"연세대|Yonsei|연구.{0,10}거점|실증.{0,8}거점|개방형.{0,8}거점|장비.{0,10}지원",t,re.I) and re.search(r"구축|설립|조성|지원|협약|협력",t):
        return "mou"
    # Exactly the user-supplied headline refers to the existing policy target;
    # it is not independently verified as a new company order.
    if "엔비디아" in t and "500" in t and re.search(r"6G통신|6G\s*통신",t,re.I) and "지원" in t and "RFHIC" in t:
        return "mou"
    return ""
def scope(text):
    return bool(NETWORK.search(text) and (
        (NV.search(text) and (KT.search(text) or GOV.search(text))) or
        (re.search(r"RFHIC|알에프에이치아이씨|케이엠더블유|KMW|HFR|쏠리드|우리넷|자람테크놀로지|코위버",text,re.I) and MATERIAL.search(text))))
def reviewed(now):
    if not DAY<=now.astimezone(KST).date()<END:return []
    return [dict(title=TITLE,description=MARKER+" "+DETAIL,source="연합뉴스·뉴시스·전자신문(KT 발표 인용)",
        published="2026-12-08T13:33:00+09:00",link=KT_URL,source_url=KT_URL,korea_airan_reviewed=True)]

def install(base):
    if getattr(base,"_korea_airan_dec08",False):return
    prev={k:getattr(base,k) for k in ("query_news","topic_group","key","score","category","meaning","risk","verification","tag_for","select_diverse")}
    def query(q):
        if q==REVIEW:return reviewed(base.NOW)
        return prev["query_news"](q)
    def group(text):
        if MARKER in text:return GROUP
        if scope(text):return GROUP
        return prev["topic_group"](text)
    def key(item):
        f=family(item)
        if f=="mou":return MOU_KEY
        if f=="kt":return KT_KEY
        old=prev["key"](item)
        t=title(item);d=day(item)
        # Explicit upgrades must survive a previous actor/date/stage collision.
        # Exact normalized headline aliases, not whole-sector blanket suppression.
        if d and scope(t) and MATERIAL.search(t):
            sig="korea-airan|material|"+d.isoformat()+"|"+norm(t)
            if not plain_rss(item) and MATERIAL.search(combined_body(item)):
                sig+="|"+norm(combined_body(item))
            return hashlib.sha256(sig.encode()).hexdigest()
        return old
    def score(item):
        f=family(item)
        if item.get("korea_airan_reviewed"):return 87
        if f=="mou":return 62
        if f=="kt":return 63 if reliable(item) else 0
        t=title(item)
        try:
            old=prev["score"](item)
        except KeyError as exc:
            # Only handle the exact delegated topic mismatch, not unrelated
            # missing fields or programming errors. The material-change gate
            # below remains authoritative for this extension.
            text=" ".join(str(item.get(k) or "") for k in ("title","description","source"))
            if exc.args != (GROUP,) or not scope(text):
                raise
            old=0
        if scope(t) and STOCK.search(t) and not MATERIAL.search(t):return 0
        if scope(t) and reliable(item) and day(item) and MATERIAL.search(t):return max(old,55)
        return old
    def select(items,seen,force,limit):
        chosen=prev["select_diverse"](items,seen,force,limit)
        if not force and KT_KEY not in seen:
            hit=next((x for x in items if x.get("korea_airan_reviewed") and x.get("key")==KT_KEY),None)
            if hit and all(x.get("key")!=KT_KEY for x in chosen):
                chosen=[hit,*chosen][:limit]
        return chosen
    def category(text,g):
        if g==GROUP:return "국내 AI-RAN·피지컬 AI 통신 인프라"
        return prev["category"](text,g)
    def meaning(c):
        if c=="국내 AI-RAN·피지컬 AI 통신 인프라":
            return "기사 제목의 사업 단계와 구체적 변경을 추적; 협약·예산 목표·검증·장비 발주·실제 가동·매출은 구분."
        return prev["meaning"](c)
    def risk(c):
        if c=="국내 AI-RAN·피지컬 AI 통신 인프라":return RISK
        return prev["risk"](c)
    def verification(item,g,text):
        if g==GROUP:
            if item.get("korea_airan_reviewed"):return "KT 발표 인용 복수 보도 본문 대조, KT 공식 원문 미확보; 정부 공식 발표 검색 결과·기술자료 대조"
            return ("공식 배포처 RSS 제목 기준; 원문 전문 미확인" if official(item)
                    else "언론 배포 제목·요약 기준; 공식·원문 추가 확인 필요")
        return prev["verification"](item,g,text)
    def tag(g):return "국내 AI-RAN" if g==GROUP else prev["tag_for"](g)
    base.query_news=query;base.topic_group=group;base.key=key;base.score=score;base.category=category
    base.meaning=meaning;base.risk=risk;base.verification=verification;base.tag_for=tag;base.select_diverse=select
    for q in (REVIEW,*QUERIES):
        if q not in base.QUERIES:base.QUERIES.append(q)
    base._korea_airan_dec08=True

def enrich_rendered(base):
    from robot_watch_delivery import _ARTICLE
    if not base.ALERT_PATH.exists() or not base.PENDING_PATH.exists():return
    original=base.ALERT_PATH.read_text(encoding="utf-8")
    matches=list(_ARTICLE.finditer(original))
    if not matches:return
    pending=json.loads(base.PENDING_PATH.read_text(encoding="utf-8"))
    events={x.get("link"):x for x in pending.get("last_selected_events",[]) if x.get("group")==GROUP}
    if not events:return
    parts=[original[:matches[0].start()]]
    for i,m in enumerate(matches):
        end=matches[i+1].start() if i+1<len(matches) else len(original)
        block=original[m.start():end]
        links=[html.unescape(x) for x in re.findall(r'''href=["']([^"']+)["']''',block)]
        e=next((events[x] for x in links if x in events),None)
        if e and e.get("key")==KT_KEY and e.get("link")==KT_URL:
            block=re.sub(r"(?m)^💡 <b>핵심</b>[^\n]*",lambda _:"💡 <b>핵심</b>  "+html.escape(DETAIL),block,count=1)
            # One mapped article link; additional independent evidence links do
            # not replace or duplicate another selected event's source URL.
            evidence=((KT_NEWSIS,"KT 보도"),(KT_ET,"추가 보도"),(GOV_URL,"정부 협약"),(PLAN,"기존 500개 목표"),(NVIDIA,"엔비디아 기술"),(RFHIC,"RFHIC 공지"),(KMW,"KMW 사업"),(EXHIBIT,"행사 명단"))
            all_selected={x.get("link") for x in pending.get("last_selected_events",[])}
            extras=" · ".join('<a href="'+html.escape(u,quote=True)+'">'+label+'</a>' for u,label in evidence if u not in links and u not in all_selected)
            if extras:block=re.sub(r'(?m)^(<a href="[^\n]+</a>)$',lambda x:x.group(1)+" · "+extras,block,count=1)
        parts.append(block)
    revised="".join(parts)
    if revised!=original:base.ALERT_PATH.write_text(revised,encoding="utf-8")
