#!/usr/bin/env python3
"""ROBOTIS-only reducer competitive economics, December 2026.

Reviewed December 8/9 events are bounded to their actual publication dates.
No changes to scheduling, recipient, delivery, old keys, or any other watch.
Dedicated discovery supplements existing lanes; headline-only evidence is
never represented as a verified contract, financial statement or actual SOP.
"""
from __future__ import annotations
import datetime as dt
import hashlib
import html
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

KST=dt.timezone(dt.timedelta(hours=9))
START=dt.date(2026,12,8)
END=dt.date(2026,12,13)
GROUP="humanoid_reducer_competition_economics"
MARKER="휴머노이드 감속기 경쟁 추적"
REVIEW="__reviewed_reducer_competition_20261209__"
NEO_URL="https://www.hankyung.com/article/202612099133i"
NEO_REPORT="https://www.newspim.com/news/view/20261209000097"
NEO_DISC="https://samara.kr/disclosure/20261001000333"
NEO_OFFICIAL="https://www.neooto.kr/kr/sub/company/group.php"
SUPPLY_URL="https://www.hankyung.com/article/2026120874641"
SUPPLY_OTHER="https://www.moneytoring.ai/mv/2634926"
USER_URL="https://n.news.naver.com/article/015/0005363911"
SBB_DISC="https://samara.kr/disclosure/20261112000519"
SPG_DISC="https://dartbrief.com/disclosures/20261112900261"
HDS_DISC="https://fs2.magicalir.net/tdnet/2026/6324/20261111573783.pdf"
LEADER_DISC="https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=12687992"
SDI_DISC="https://www.samsungsdi.co.kr/sdi-now/sdi-news/5065.html"
LG_DISC="https://lg.co.kr/media/release/30741"
QUERIES=(
 '(휴머노이드 OR 로봇) (하모닉감속기 OR 하모닉 감속기 OR 유성감속기 OR 사이클로이드 OR 정밀감속기 OR 준직구동 OR QDD) (설비 반입 OR 생산능력 OR 증설 OR 수주 OR 공급계약 OR 고객 검증 OR 양산 OR 가격 OR 마진)',
 '(네오오토 OR 에스비비테크 OR 에스피지 OR 우림피티에스 OR 이랜시스 OR 삼현 OR 한국피아이엠 OR 로보티즈) (로봇 OR 휴머노이드) (감속기 OR 정밀기어 OR QDD) (발주 OR 생산설비 OR 승인 OR 공급계약 OR 원가 OR 수율 OR 가동률 OR 판가)',
 '(Leaderdrive OR Leaderharmonic OR 绿的谐波 OR LAIFUAL OR 来福谐波 OR Zhongda Leader OR 中大力德 OR Newstart OR 双环传动) (humanoid OR robot OR 机器人 OR 人形) (reducer OR harmonic OR planetary OR 减速器) (order OR capacity OR price OR margin OR earnings OR 订单 OR 产能 OR 毛利率 OR 降价)',
 '(Harmonic Drive Systems OR Nabtesco OR Nidec Shimpo OR ハーモニック OR ナブテスコ OR ニデック) (robot OR humanoid OR ロボット) (reducer OR gear OR 減速機) (orders OR capacity OR price OR margin OR earnings OR 受注 OR 生産能力 OR 利益率)',
 '(현대모비스 OR 현대차 OR HL만도 OR 삼성전자 OR LG전자 OR 레인보우로보틱스) (휴머노이드 OR 로봇) (감속기 OR 관절부품 OR 액추에이터) (독점 공급 OR 공급사 선정 OR 구매주문 OR 공급계약 OR 양산 OR 검증 OR 공동개발)',
 '(site:dart.fss.or.kr OR site:kind.krx.co.kr OR site:neooto.kr OR site:cninfo.com.cn OR site:hds.co.jp OR site:leaderdrive.com) (로봇 감속기 OR humanoid reducer OR 机器人减速器 OR ロボット減速機) (공시 OR 계약 OR 생산 OR order OR financial results OR 产能 OR 受注)',
)
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
NEO_KEY=digest("neooto|yesan3|humanoid-planetary-reducer|equipment-movein|2026-12-09")
SUPPLY_KEY=digest("korea|humanoid-reducer-supplier-competition|reported-discussions|2026-12-08")
NEO_TITLE=MARKER+" — 네오오토 예산 유성감속기 가공설비 반입·2028년 초 양산 목표"
SUPPLY_TITLE=MARKER+" — 삼성·LG·현대차 핵심 부품사 확보 및 독점공급 협의 보도"
NEO_DETAIL=(
 "■ 신규 설비·시간표\n"
 "12/9 한국경제 현장 보도와 삼성증권 탐방 인용 뉴스핌 보도: 네오오토(212560)는 충남 예산 3공장 내 로봇용 초소형 정밀기어 가공·검사설비를 확충 중. "
 "수백억원 투자 계획, 유성감속기 2028년 초 양산 목표, 수요 증가 시 4공장 부지 활용 계획. 정확한 투자액·로봇 감속기 연간 생산능력·고객·확정 수주·매출은 미공개.\n"
 "10/1 증권신고서: 자체 브랜드 편심 감속기는 개발·성능검증, 주문자상표부착생산(OEM) 유성 감속기는 잠재 고객 접촉·사전 인프라 준비 단계. "
 "기존 준비→가공설비 반입 보도로 진전됐으나 양산·공급계약 확정은 아님.\n"
 "■ 원가·경쟁\n"
 "삼성증권 12/9 탐방 인용: 자동차용 피니언 기어 연간 생산능력 약 4,000만개, 휴머노이드 1대당 피니언 400~500개 추정, 준직구동(QDD) 액추에이터 원가 중 감속기 45% 추정. "
 "자동차 기어 생산능력을 휴머노이드 감속기 생산능력으로 환산하지 않음. 투자의견 미제시(Not Rated), 목표주가 미제시.\n"
 "■ 실적 기준선(휴머노이드 전용 마진 아님)\n"
 "에스비비테크 2026년 3분기 별도 영업이익률 -35.6%, 매출총이익률 15.3%; 1~9월 감속기 매출 47.08억원, 생산 12,934개/52,500개(가동률 24.6%, 2025년 4.4%). "
 "에스피지 3분기 연결 영업이익률 4.2%. 일본 하모닉드라이브 4~9월 연결 영업이익률 11.6%(전년 1.7%). "
 "중국 리더드라이브 1~9월 매출총이익률 36.6%→32.7%, 3분기 지배주주순이익률 21.4%(영업이익률 아님). "
 "삼성SDI 배터리 부문 3분기 영업이익률 8.2%, LG에너지솔루션 7.8%(생산세액공제 제외 3.7%). "
 "한·중·일 경쟁과 신규 자동차부품사 진입, 가격 인하와 저가 유성감속기 대체 위험을 확인하되 회사 전체 이익률을 개별 로봇 부품 마진으로 오인하지 않음.\n"
 "■ 검증 한계: 사용자가 제공한 네이버 기사 직접 열람 실패. 별도 한국경제·뉴스핌 검색 결과와 10/1 공시 복제본, 각사 발표/정정 분기보고서 자료로 검증. 고객 실명·독점 계약·실제 양산은 미확인."
)
SUPPLY_DETAIL=(
 "■ 12/8 한국경제 취재 보도: 삼성전자·LG전자가 현대차그룹 로봇 부품 협력사들과 공급 협의를 진행. "
 "현대차 협력사 일부와 독점 공급 방안 논의, 일부 업체는 공급 일정·물량도 논의한 것으로 보도. "
 "삼성은 2027년 1월 CES 자체 휴머노이드 공개 계획. 익명 부품사 실명·최소 구매물량·계약금액·독점 적용 기간은 미공개.\n"
 "■ 업체별 공급망(보도상 협력·접촉 후보)\n"
 "현대차그룹: 현대모비스·HL만도 관절 구동장치, 에스비비테크·우림피티에스 감속기. "
 "삼성전자/레인보우로보틱스: 에스피지·이랜시스 감속기 접촉 보도. LG전자: 에스피지 등 협력 논의 보도. "
 "보스턴다이내믹스 아틀라스 전용 공급·독점·최종 공급사 선정 확정으로 해석하지 않음.\n"
 "■ 협상경제성: 설계 공동개발과 가공 수율·생산능력 확보를 위해 공급사 선점이 중요하나, 독점 공급은 다른 고객의 수주 기회를 제한할 수 있음. "
 "최소 구매약정·설비투자 분담·단가 인하·검수·품질책임·수출 허용 범위가 실제 이익을 결정. "
 "12/9 네오오토 신규 설비는 별도 사건. 이 보도 자체는 신규 확정 수주가 아님.\n"
 "■ 검증: 한국경제 보도와 유통 요약 대조, 독립 계약 문서·양측 공식 공급계약 미확인. 제공 네이버 기사와 동일 기사라는 확인은 하지 못함."
)
RISK=("■ 확인 조건: 신규 고객 승인→구매주문→양산설비 검수→생산량·수율→실제 출하·매출→현금 회수.\n"
      "하모닉·유성·편심 감속기는 관절별 규격이 다름. 판매가격·제품 구성·생산원가·가동률·마모·내구성·수율·증설 투자·독점 조건을 구분해 추적. "
      "전사 마진과 로봇 부품 마진을 혼합하지 않음.")
ROBOT=re.compile(r"휴머노이드|로봇|humanoid|robot|人形|机器人|ロボット",re.I)
GEAR=re.compile(r"감속기|정밀\s*기어|준직구동|\bQDD\b|reducer|gearbox|減速機|减速器|谐波",re.I)
VENDOR=re.compile(r"네오오토|NEOOTO|에스비비테크|SBB\s*Tech|에스피지|\bSPG\b|우림피티에스|이랜시스|삼현|한국피아이엠|로보티즈|ROBOTIS|Leaderdrive|Leaderharmonic|绿的谐波|LAIFUAL|来福谐波|中大力德|Zhongda|Newstart|双环传动|Harmonic Drive|ハーモニック|Nabtesco|ナブテスコ|Nidec|ニデック|현대모비스|현대차|삼성전자|LG전자|레인보우로보틱스|HL만도",re.I)
STAGE=re.compile(r"설비.{0,12}(?:반입|설치|검수|증설|투자)|공작기계.{0,12}(?:반입|도입)|생산능력.{0,20}(?:확대|증가|감소|확정)|"
 r"(?:신규\s*)?(?:공급계약|구매주문|수주|발주).{0,12}(?:체결|확정|확보|취소|해지|변경|증액|감액)|"
 r"고객.{0,12}(?:승인|선정|검증\s*완료)|양산.{0,10}(?:개시|시작|완료|지연|연기|목표)|"
 r"(?:납품|출하).{0,10}(?:개시|시작|완료)|(?:단가|판가|가격|영업이익률|매출총이익률|마진|가동률).{0,25}(?:인하|하락|상승|개선|악화|[+-]?\d[\d,.]*\s*%|변경)|"
 r"(?:equipment|machinery).{0,30}(?:installed|delivered|arrival)|(?:order|contract).{0,30}(?:signed|secured|cancelled|awarded)|"
 r"(?:capacity|price|margin).{0,45}(?:cut|rise|increase|decrease|\d[\d,.]*\s*%)|(?:产能|毛利率|价格|订单).{0,25}(?:增长|下降|扩产|签订|[0-9]+% )|(?:受注|生産能力|利益率).{0,25}(?:増加|減少|拡大|[0-9]+%)",re.I)
UPGRADE=re.compile(r"추가\s*(?:계약|수주|발주|설비|투자|공장)|별도\s*(?:계약|공장)|공급계약|구매주문|실제\s*(?:양산|출하|납품)|"
 r"양산.{0,10}(?:시작|개시|지연|연기)|검수\s*완료|고객\s*(?:승인|선정|공개)|(?:목표|계약|일정|물량).{0,15}(?:변경|상향|하향|취소|해지)|"
 r"정정|수정\s*공시",re.I)
NOISE=re.compile(r"특징주|테마주|상한가|급등|주가|관련주",re.I)
NEG=re.compile(r"미체결|미확정|미승인|않았다|없다|없음|검토|협의|기대|전망|예정|목표|가능성|not signed|planned|expected",re.I)
OFFICIAL=("neooto.kr","sbbtech.co.kr","spg.co.kr","robotis.com","hds.co.jp","nabtesco.com","nidec.com","leaderdrive.com","cninfo.com.cn","sse.com.cn","dart.fss.or.kr","kind.krx.co.kr","hkexnews.hk")
MEDIA=("hankyung.com","newspim.com","yna.co.kr","irobotnews.com","etnews.com","edaily.co.kr","nikkei.com","reuters.com","stcn.com","cnstock.com")
def clean(v):return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>"," ",str(v or "")))).strip()
def title(x):
    t=clean(x.get("title"));s=clean(x.get("source"))
    return t[:-len(s)-3].strip() if s and t.endswith(" - "+s) else t
def norm(t):return re.sub(r"[^a-z0-9가-힣\u4e00-\u9fff\u3040-\u30ff]","",unicodedata.normalize("NFKC",clean(t)).casefold())
def day(x):
    try:
        d=dt.datetime.fromisoformat(str(x.get("published") or "").replace("Z","+00:00"))
        return d.astimezone(KST).date() if d.tzinfo else None
    except (TypeError,ValueError,OverflowError):return None
def domain(x):
    for k in ("source_url","original_url","link"):
        try:
            h=(urlparse(str(x.get(k) or "")).hostname or "").lower()
            if h and h!="news.google.com":return h
        except ValueError:pass
    return ""
def allowed(x,hosts):return any(domain(x)==h or domain(x).endswith("."+h) for h in hosts)
def headline_only(x):
    t,s=norm(title(x)),norm(x.get("source"))
    return all(norm(x.get(k)) in {"",t,t+s,s+t,t+s+s} for k in ("description","summary","body","content","article_text"))
def scope(t):return bool(ROBOT.search(t) and GEAR.search(t) and VENDOR.search(t))
def family(x):
    if x.get("reducer_reviewed") in {"neo","supply"}:return x["reducer_reviewed"]
    d=day(x);t=title(x)
    if not d or not START<=d<END or not headline_only(x) or UPGRADE.search(t):return ""
    if not allowed(x,MEDIA+OFFICIAL):return ""
    # Verified reports only; no blanket merging of same-company developments.
    if re.search(r"네오오토",t) and re.search(r"감속기",t) and (
        re.search(r"국내 최대 로봇 감속기 양산라인 구축",t) or
        norm(t)==norm('[모닝 리포트] "네오오토, 로봇 감속기 사업 확대 기대"')):
        return "neo"
    if re.search(r"네오오토",t) and re.search(r"신규 설비가 들어왔다",t) and re.search(r"삼성증권|리포트 브리핑",t):return "neo"
    if re.search(r"삼성 휴머노이드 참전에.{0,8}로봇 협력사 쟁탈전 가열|현대차 공급망 파고드는 삼성.{0,12}휴머노이드 부품사 쟁탈전",t):return "supply"
    return ""
def reviewed(now):
    d=now.astimezone(KST).date()
    rows=[]
    for name,pub,key,t,detail,url,source in (
        ("neo","2026-12-09T14:05:00+09:00",NEO_KEY,NEO_TITLE,NEO_DETAIL,NEO_URL,"한국경제·뉴스핌(삼성증권 탐방 인용)"),
        ("supply","2026-12-08T18:03:00+09:00",SUPPLY_KEY,SUPPLY_TITLE,SUPPLY_DETAIL,SUPPLY_URL,"한국경제(업계 취재)")):
        if START<=d<END and d>=dt.date.fromisoformat(pub[:10]):
            rows.append(dict(title=t,description=MARKER+" "+detail,source=source,source_url=url,link=url,published=pub,reducer_reviewed=name))
    return rows

def install(base):
    if getattr(base,"_reducer_competition_dec09",False):return
    prev={k:getattr(base,k) for k in ("query_news","topic_group","key","score","category","meaning","risk","verification","tag_for","select_diverse")}
    def query(q):
        if q==REVIEW:return reviewed(base.NOW)
        rows=prev["query_news"](q)
        if q not in QUERIES:return rows
        # Mark only newly found scoped facts with real dates and acceptable
        # source provenance. Never substitute a synthetic date or success.
        out=[]
        for x in rows:
            if family(x) or (day(x) and day(x)>=START and scope(title(x)) and STAGE.search(title(x)) and allowed(x,OFFICIAL+MEDIA) and not NOISE.search(title(x))):
                y=dict(x)
                y["description"]=str(x.get("description") or "")+" "+MARKER
                y["reducer_discovery"]=True
                out.append(y)
            else:out.append(x)
        return out
    def plain_item(x):
        if not x.get("reducer_discovery"):return x
        y=dict(x);y["description"]=str(y.get("description") or "").removesuffix(" "+MARKER)
        return y
    def group(text):
        if MARKER in text:return GROUP
        return prev["topic_group"](text)
    def key(x):
        x0=plain_item(x)
        f=family(x0)
        if f:return NEO_KEY if f=="neo" else SUPPLY_KEY
        # Existing specialized event keys are retained for unrelated lanes.
        old=prev["key"](x0)
        return old
    def score(x):
        x0=plain_item(x)
        if x.get("reducer_reviewed"):return 84
        if family(x0):
            # The reviewed record carries actual date and details; do not
            # send headline-only reprints as new events while recovery is open.
            return 0
        if x.get("reducer_discovery"):
            t=title(x0)
            if scope(t) and STAGE.search(t) and day(x0) and allowed(x0,OFFICIAL+MEDIA) and not NOISE.search(t):
                return 53 if allowed(x0,OFFICIAL) else 36
            return 0
        return prev["score"](x)
    def select(items,seen,force,limit):
        chosen=prev["select_diverse"](items,seen,force,limit)
        # Only promote genuinely unseen reviewed events; never bypass receipt
        # protection or remove old seen keys.
        for x in reversed(items):
            if x.get("reducer_reviewed") and (force or x.get("key") not in seen) and not any(y.get("key")==x.get("key") for y in chosen):
                chosen=[x,*chosen][:limit]
        return chosen
    def category(text,g):
        if g==GROUP:
            if NEO_TITLE in text:return "로봇 감속기 · 네오오토 설비 반입 보도·양산 목표"
            if SUPPLY_TITLE in text:return "로봇 감속기 · 공급사 협의·독점 논의 보도"
            return "로봇 감속기 · 신규 사업 단계 발견(원문 확인 필요)"
        return prev["category"](text,g)
    def meaning(c):
        if c=="로봇 감속기 · 네오오토 설비 반입 보도·양산 목표":return NEO_DETAIL
        if c=="로봇 감속기 · 공급사 협의·독점 논의 보도":return SUPPLY_DETAIL
        if c.startswith("로봇 감속기 · 신규 사업 단계"):return "공식 배포처 또는 신뢰 매체 제목에서 구체적 변화 발견. 해당 기사 제목의 단계만 확인했으며 실제 계약·공장·단가·이익률은 원문 확보 후 판정."
        return prev["meaning"](c)
    def risk(c):
        if c.startswith("로봇 감속기 ·"):return RISK
        return prev["risk"](c)
    def verification(x,g,text):
        if g==GROUP:
            if x.get("reducer_reviewed")=="neo":return "12/9 한국경제·뉴스핌 검색 자료와 10/1 공시 복제본 대조; 확정 발주·양산 아님"
            if x.get("reducer_reviewed")=="supply":return "12/8 한국경제 취재 보도; 확정 계약·익명 업체 실명 미확인"
            return "공식 배포처 RSS 제목 확인·본문 미열람" if allowed(x,OFFICIAL) else "신뢰 매체 제목 기반 선행경보·본문/공식 확인 전"
        return prev["verification"](x,g,text)
    def tag(g):return "감속기 경쟁" if g==GROUP else prev["tag_for"](g)
    base.query_news=query;base.topic_group=group;base.key=key;base.score=score;base.select_diverse=select
    base.category=category;base.meaning=meaning;base.risk=risk;base.verification=verification;base.tag_for=tag
    for q in (REVIEW,*QUERIES):
        if q not in base.QUERIES:base.QUERIES.append(q)
    base._reducer_competition_dec09=True

def enrich_rendered(base):
    from robot_watch_delivery import _ARTICLE
    if not base.ALERT_PATH.exists() or not base.PENDING_PATH.exists():return
    text=base.ALERT_PATH.read_text(encoding="utf-8")
    matches=list(_ARTICLE.finditer(text))
    if not matches:return
    pending=json.loads(base.PENDING_PATH.read_text(encoding="utf-8"))
    events={x["link"]:x for x in pending.get("last_selected_events",[])}
    parts=[text[:matches[0].start()]]
    for i,m in enumerate(matches):
        end=matches[i+1].start() if i+1<len(matches) else len(text)
        block=text[m.start():end]
        links=[html.unescape(u) for u in re.findall(r'''href=["']([^"']+)["']''',block)]
        ev=next((events[u] for u in links if u in events and events[u].get("group")==GROUP),None)
        if ev and ev.get("key") in (NEO_KEY,SUPPLY_KEY):
            detail,extras=(NEO_DETAIL,((NEO_REPORT,"탐방 보도"),(NEO_DISC,"10월 공시"),(SBB_DISC,"SBB 실적"),(SPG_DISC,"SPG 실적"),(HDS_DISC,"일본 실적"),(LEADER_DISC,"중국 정정 실적"),(SDI_DISC,"SDI"),(LG_DISC,"LG엔솔"))) if ev["key"]==NEO_KEY else (SUPPLY_DETAIL,((SUPPLY_OTHER,"보도 유통 요약"),))
            # Existing finalizers sometimes replace exact event headings.
            # Restore only the selected reviewed event's own title.
            block=re.sub(r"(?m)^(<b>\d+\.\s+)[^\n]+?</b>$",lambda x:x.group(1)+html.escape(ev["title"],quote=False)+"</b>",block,count=1)
            # The category meaning already carries full text. Verify it
            # survives legacy processing; restore the block if shortened.
            head=re.search(r"(?m)^💡 <b>핵심</b>[^\n]*(?:\n(?!⚠️|<a |<b>|─)[^\n]*)*",block)
            if head:
                # Replace only this reviewed article's known core text.
                block=block[:head.start()]+"💡 <b>핵심</b>  "+html.escape(detail)+ "\n"+block[head.end():].lstrip("\n")
            extra=" · ".join('<a href="'+html.escape(u,quote=True)+'">'+label+'</a>' for u,label in extras if u not in links and u not in events)
            if extra:block=re.sub(r'(?m)^(<a href="[^\n]+</a>)$',lambda x:x.group(1)+" · "+extra,block,count=1)
        parts.append(block)
    revised="".join(parts)
    if revised!=text:base.ALERT_PATH.write_text(revised,encoding="utf-8")
