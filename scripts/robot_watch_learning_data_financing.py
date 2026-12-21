"""Robot-learning data financing on the existing ROBOTIS route only.

Reviewed Dec 8 Mecka Series C, Dec 10 SBVA statement, Dec 21 Korean report.
One financing round, not three new investments or a robot-hand supply contract.
Do not change the existing route, schedule, state, or shared FX guard.
"""
from __future__ import annotations
import datetime as dt
import hashlib
import html
import re
from urllib.parse import urlparse

KST=dt.timezone(dt.timedelta(hours=9))
GROUP="robot_learning_data_financing"
MARKER="__robot_learning_data_financing__"
RECOVERY="__reviewed_mecka_series_c_dec21__"
KEY=hashlib.sha256(b"robot-learning-data|mecka|series-c|2026-12-08").hexdigest()
REPORT="2026-12-21T19:53:00+09:00"
NAVER="https://n.news.naver.com/mnews/article/215/0001277010"
WOW="https://www.wowtv.co.kr/NewsCenter/News/Read?articleId=A202612210127"
MECKA="https://www.mecka.ai/"
NEWS="https://www.mecka.ai/news"
SBVA="https://www.sbvacorp.com/en/press/40?page=1"
BROUND="https://www.mecka.ai/news/series-b"
INDEPENDENT="https://techcrunch.com/2026/12/08/robotics-startup-mecka-raises-126m-at-1-4b-valuation-just-2-months-after-last-round/"
ORIGINAL_TITLE="[단독] 삼성, 미 유니콘에 투자…휴머노이드 손에 감각 입힌다"
TITLE="삼성 등 Mecka 로봇 학습 데이터 시리즈 C 참여 — 12월 8일 발표 누락 복구"
REC_CATEGORY="로봇 학습 데이터 · Mecka 투자유치 누락 복구"
DISC_CATEGORY="로봇 학습 데이터 · 신규 투자유치 보도(원문·계약 추가 확인)"
DETAIL=(
    "■ 2026-12-08 Mecka 공식 발표: 시리즈 C 총 1억2,600만 달러 투자유치, 기업가치 14억 달러. "
    "라이트스피드 주도, CapitalG·세쿼이아 등 참여. 12/10 SBVA 공식 참여 발표. "
    "12/21 19:53 한국경제TV는 삼성·엔비디아·퀄컴의 연속 투자 참여를 보도했다. "
    "삼성 등은 회사 투자자 목록에서도 확인되나 개별 투자액·계약 법인은 미공개.\n"
    "■ 2026-10-07 시리즈 B 총 6,000만 달러 투자유치, 삼성·엔비디아·퀄컴벤처스·M12 참여 공식 발표. "
    "두 라운드는 별개이고 이번 한국어 보도는 12/8 시리즈 C의 후속 확인이지 새로운 시리즈 C가 아니다.\n"
    "■ Mecka는 사람의 움직임·힘·촉각 등 실제 작업 데이터를 수집·가공해 로봇 모델 학습과 현장 도입에 활용한다. "
    "회사가 제시한 연 환산 매출 1억 달러 초과는 감사된 연간 실적이 아니다. "
    "삼성 휴머노이드에 Mecka 센서 탑재·데이터 구매계약·실제 매출이 확정된 것은 아니다."
)
RISK=("로봇 완제품·손 구동부·촉각센서와 학습 데이터 공급을 구분. 투자유치 총액과 "
      "삼성 개별 투자금액, 기업가치와 매출을 혼동하지 않음. 실제 데이터 계약·사용량·작업 성공률·반복매출 확인.")
QUERIES=(
    '(Mecka OR "Mecka AI" OR 메카) (robotics OR "robot learning" OR "robot training" OR 로봇 OR 피지컬AI) (funding OR "Series C" OR investment OR 투자 OR 투자유치)',
    '("robot learning data" OR "robot training data" OR "robotics data" OR "egocentric data" OR "physical AI data" OR "tactile data") (funding OR raises OR "Series A" OR "Series B" OR "Series C" OR investment)',
    '(로봇 OR 휴머노이드 OR 피지컬AI) (학습 데이터 OR 훈련 데이터 OR 작업 데이터 OR 촉각 데이터 OR 데이터 수집) (투자유치 OR 시리즈 OR 전략적 투자 OR 삼성넥스트 OR 삼성벤처투자 OR SBVA)',
    '(삼성 OR 삼성전자 OR "Samsung Next" OR "Samsung Venture Investment" OR SBVA) (휴머노이드 OR 로봇손 OR 로봇 손 OR humanoid OR robotics) (유니콘 OR 투자 OR investment OR funding OR 학습 데이터 OR tactile)',
)
DATA=re.compile(r"robot(?:ics)?\s+(?:learning\s+|training\s+)?data|robot(?:ic)?\s+learning\s+data|physical[\s-]+ai\s+data|egocentric\s+data|tactile\s+data|(?:로봇|휴머노이드|피지컬\s*AI).{0,28}(?:학습|훈련|작업|촉각|동작)\s*데이터|(?:학습|훈련|작업|촉각)\s*데이터.{0,25}(?:로봇|휴머노이드)",re.I)
FUND=re.compile(r"\b(?:raises?|raised|secures?|secured|closes?|closed|funding|financing|invests?|invested|investment)\b|투자\s*(?:유치|참여|단행|확정|받)|투자했다",re.I)
ROUND=re.compile(r"(?:series|시리즈)\s*[- ]?([A-H])(?:\s*(?:round|라운드))?(?![a-zA-Z])",re.I)
NON_EVENT=re.compile(r"투자\s*(?:검토|추진|예정|계획|협의|가능성|기대)|관련주|특징주|주가\s*(?:급등|상승)|\b(?:plans? to raise|seeks? funding|in talks|rumou?r|denies?|may raise|could raise|not raised)\b|무산|철회|취소|정정",re.I)
DISTINCT=re.compile(r"시리즈\s*[D-H]\b|series\s*[D-H]\b|라운드\s*(?:연장|증액)|(?:round|series\s*c)\s+extension|후속\s*(?:계약|수주|납품)|공급\s*계약|데이터\s*(?:공급|구매)\s*계약|투자\s*(?:철회|취소)|\b(?:acquisition|acquires?|contract|cancels?)\b",re.I)
TRUSTED=("techcrunch.com","reuters.com","forbes.com","bloomberg.com","betakit.com","theinformation.com","therobotreport.com","wowtv.co.kr","hankyung.com","yna.co.kr","etnews.com","mk.co.kr","as iae.co.kr".replace(" ",""),"edaily.co.kr","sedaily.com","sbvacorp.com","mecka.ai","lw.com","newsis.com")
def norm(x):
    return re.sub(r"[^a-z0-9가-힣]+","",str(x or "").lower())
def domain(item):
    for k in ("source_url","original_url","link"):
        try:
            h=(urlparse(str(item.get(k) or "")).hostname or "").lower()
        except ValueError:
            continue
        if h and h!="news.google.com":
            return h
    return ""
def trusted(item):
    h=domain(item)
    return any(h==d or h.endswith("."+d) for d in TRUSTED)
def mecka_c(item):
    title=str(item.get("title") or "")
    if item.get("mecka_reviewed") or norm(ORIGINAL_TITLE) in norm(title):
        return True
    links=" ".join(str(item.get(k) or "") for k in ("link","source_url","original_url"))
    if "A202612210127" in links or "215/0001277010" in links:
        return True
    if DISTINCT.search(title) or NON_EVENT.search(title):
        return False
    # Match the actual startup, not Neuromeka/뉴로메카 or a generic mecha robot.
    name=re.search(r"\bmecka\b|(?<![가-힣])메카(?=\s|에|가|의|[,·]|$)",title,re.I)
    return bool(name and re.search(r"series\s*c\b|시리즈\s*C(?![a-zA-Z])",title,re.I) and FUND.search(title))
def named_round(item):
    title=str(item.get("title") or "")
    desc=str(item.get("description") or "")
    if NON_EVENT.search(title) or not trusted(item) or not DATA.search(title+" "+desc):
        return ""
    r=ROUND.search(title)
    if not r or not FUND.search(title):
        return ""
    name=re.search(r"(?:기업|스타트업|업체)\s*[\"'“‘]?([A-Za-z0-9가-힣][A-Za-z0-9가-힣 .&-]{1,38}?)[\"'”’]?(?=\s*[,·]|(?:에|이|가|은|는)\s)",title)
    if not name:
        name=re.search(r"(?:startup|company|firm|provider|platform)\s+([A-Za-z][A-Za-z0-9&.-]*(?:\s+[A-Za-z][A-Za-z0-9&.-]*){0,2})\s+(?:raises?|raised|secures?|secured|closes?|closed|announces?|has raised)\b",title,re.I)
    if not name:
        return ""
    company=norm(name.group(1))
    if len(company)<2 or company in {"미국","한국","유니콘","글로벌","국내","해외","robotics","data"}:
        return ""
    if company in {"메카","mecka","meckaai"}:
        company="mecka"
    suffix="extension" if re.search(r"라운드\s*(?:연장|증액)|\bextension\b",title,re.I) else "round"
    return f"{company}|series-{r.group(1).lower()}|{suffix}"
def _page(base,url):
    raw=base.fetch(url,timeout=10)
    if isinstance(raw,bytes):
        raw=raw.decode("utf-8","replace")
    raw=html.unescape(str(raw))
    visible=re.sub(r"<[^>]+>"," ",raw)
    return raw, re.sub(r"\s+"," ",visible)
def verify_review(base):
    home_raw,home=_page(base,MECKA)
    _,news=_page(base,NEWS)
    _,sbva=_page(base,SBVA)
    # Require the independently dated company announcement and an investor
    # announcement, plus the company investor list. Fail closed on a challenge
    # page, missing fields or changed terms. Never invent publication timestamps.
    amount=r"(?:\$\s*126\s*m(?:illion)?\b|126\s*m(?:illion)?\s*(?:USD|dollars?)?)"
    value=r"(?:\$\s*1[.]4\s*b(?:illion)?\b|1[.]4\s*billion)"
    if not (re.search(amount,home,re.I) and re.search(value,home,re.I)
            and re.search(r"Samsung|삼성",home_raw,re.I)
            and re.search(r"Dec(?:ember)?\s*8,\s*2026|2026-12-08",news,re.I)
            and re.search(amount,news,re.I)
            and re.search(r"2026[-./]\s*12[-./]\s*10",sbva)
            and re.search(r"1\s*억\s*2[, ]?600\s*만\s*달러",sbva)
            and re.search(r"14\s*억\s*달러",sbva)
            and re.search(r"시리즈\s*C|series\s*C",sbva,re.I)
            and re.search(r"메카|Mecka",sbva,re.I)):
        raise RuntimeError("Mecka reviewed recovery: official content/date/amount validation failed")
def reviewed(base):
    now=base.NOW.astimezone(KST)
    start=dt.datetime.fromisoformat(REPORT)
    if not start<=now<start+dt.timedelta(days=4):
        return []
    state=base.load_state()
    if not state.get("seeded") or KEY in set(state.get("seen") or []):
        return []
    verify_review(base)
    print("robot_learning_data_mecka_recovery=verified_company_and_investor",flush=True)
    return [dict(title=TITLE,description=MARKER+" "+DETAIL,source="한국경제TV·Mecka·SBVA",
                 link=NAVER,source_url=WOW,published=REPORT,mecka_reviewed=True)]
def install(base):
    if getattr(base,"_robot_learning_data_financing_installed",False):
        return
    old={k:getattr(base,k) for k in ("query_news","topic_group","score","key","category","meaning","risk","verification","tag_for","select_diverse","clean_title")}
    def query(q):
        if q==RECOVERY:
            return reviewed(base)
        rows=old["query_news"](q)
        result=[]
        for x in rows:
            if mecka_c(x):
                # Same event is recovered only after two official sources.
                result.append(dict(x,description=str(x.get("description") or "")+" "+MARKER,mecka_reprint=True))
            elif (ident:=named_round(x)):
                result.append(dict(x,description=str(x.get("description") or "")+" "+MARKER,robot_data_round=ident))
            else:
                result.append(x)
        return result
    def group(text):
        return GROUP if MARKER in text or TITLE in text else old["topic_group"](text)
    def score(x):
        if x.get("mecka_reviewed"):
            return 89
        if mecka_c(x):
            return 0
        if x.get("robot_data_round") and named_round(x)==x["robot_data_round"]:
            return 42
        return old["score"](x)
    def key(x):
        if mecka_c(x):
            return KEY
        if x.get("robot_data_round") and named_round(x)==x["robot_data_round"]:
            return hashlib.sha256(("robot-learning-data|"+x["robot_data_round"]).encode()).hexdigest()
        return old["key"](x)
    def category(text,g):
        if g==GROUP:
            return REC_CATEGORY if TITLE in text else DISC_CATEGORY
        return old["category"](text,g)
    def meaning(cat):
        if cat==REC_CATEGORY:
            return DETAIL
        if cat==DISC_CATEGORY:
            return "신뢰 발행처에서 로봇 학습 데이터 기업의 명시적 신규 투자 라운드 보도를 발견. 기사 제목·검색 요약 기준으로, 당사자 원문·실제 납입·개별 투자액·고객 계약은 별도 확인 대상."
        return old["meaning"](cat)
    def risk(cat):
        return RISK if cat in (REC_CATEGORY,DISC_CATEGORY) else old["risk"](cat)
    def verification(x,g,text):
        if g==GROUP:
            return ("12/8 회사 공식 발표·12/10 투자사 공식자료 운영 재조회 성공; 12/21 19:53 한국경제TV 네이버 원문 확인. 시리즈 C 누락 복구."
                    if x.get("mecka_reviewed") else "신뢰 발행처 도메인·투자 라운드·대상 기업명 확인; 기사 제목·요약 기반, 계약·납입 추가 검증 필요")
        return old["verification"](x,g,text)
    def tag(g):
        return "로봇 학습 데이터" if g==GROUP else old["tag_for"](g)
    def select(items,seen,force,limit):
        selected=old["select_diverse"](items,seen,force,limit)
        # Do not force historical reprints. The existing state and receipt
        # gates are authoritative; keep the existing cap for other candidates.
        row=next((x for x in items if x.get("mecka_reviewed") and x.get("key") not in seen),None)
        if row and limit>0 and not any(x.get("key")==KEY for x in selected):
            selected=[row,*selected][:limit]
        return selected
    def clean_title(title,source):
        return title if title==TITLE else old["clean_title"](title,source)
    for name,fn in (("query_news",query),("topic_group",group),("score",score),("key",key),
                    ("category",category),("meaning",meaning),("risk",risk),("verification",verification),
                    ("tag_for",tag),("select_diverse",select),("clean_title",clean_title)):
        setattr(base,name,fn)
    for q in (RECOVERY,*QUERIES):
        if q not in base.QUERIES:
            base.QUERIES.append(q)
    base._robot_learning_data_financing_installed=True
