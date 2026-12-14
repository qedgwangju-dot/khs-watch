"""Reviewed Gartner release plus future enterprise robotics market discovery.
Historic user-provided hand valuations are supplementary context, not new deals.
"""
from __future__ import annotations
import datetime as dt
import hashlib, html, json, re
from urllib.parse import urlparse
GROUP='enterprise_smart_robotics_market'
MARKER='기업용 스마트 로봇 시장 통계'
REVIEW='__reviewed_gartner_robot_market_20261214__'
KEY=hashlib.sha256(b'gartner|enterprise-smart-robotics|2026-12-09|42-54-39-45-80').hexdigest()
KST=dt.timezone(dt.timedelta(hours=9))
TITLE=MARKER+' — 가트너 2027년 540억달러(71조6,958억원)·28.6% 성장 전망'
GARTNER='https://www.gartner.com/en/newsroom/press-releases/2026-12-9-gartner-forecasts-smart-robotics-revenue-to-total-us-dollars-54-billion-in-2027'
EDAILY='https://www2.edaily.co.kr/News/Read?mediaCodeNo=257&newsId=02053286645677536'
NSP='https://www.nspna.com/news/?mode=view&newsid=840204'
NH='https://www.newspim.com/news/view/20261111000706'
SHARPA='https://autonews.gasgoo.com/articles/other/august-embodied-robot-financing-total-56-rounds-5-firms-raised-14-billion-yuan-nearly-half-not-yet-at-series-a-2097888362349547521'
FX='https://www.yna.co.kr/view/AKR20261211125600002'
DETAIL=(
'■ 신규 전망: 12/9 가트너 발표, 12/11 국내 보도. 2026년 420억달러(55조7,634억원) → 2027년 540억달러(71조6,958억원), +120억달러(15조9,324억원), +28.6%. 기업용 스마트 로봇 하드웨어·소프트웨어·서비스 합산 시장이며 휴머노이드 단독 시장 아님.\\n'
'■ 2028년까지 단일 기능 로봇이 가장 큰 비중, 2029년 다기능 로봇이 45%·390억달러(51조7,803억원)로 최대 비중 전망. 다기능에는 휴머노이드·사족보행·협동 로봇 포함. 2030년 글로벌 기업의 현장 근로자 80%가 피지컬 AI 지원을 받을 전망.\\n'
'■ 수요 원인: 인력 부족·AI 시각 인식과 인지·센서 기술 개선. 제조·물류에서 유통·의료·접객 서비스로 적용 확대 가능. 실제 유료 설치·작업 성공률·가동률·총소유비용·안전·책임·투자수익률을 검증해야 함. 시장 전망을 기업 확정 수주·매출로 환산하지 않음.\\n'
'■ 첨부 과거 비교 도표(상반기 표기, 독립 시점 검증 전): 중국 로봇손 전문 업체 기업가치 Sharpa 33억달러(약 4.38조원), Linkerbot 30억달러(약 3.98조원), AGILINK 10억달러(약 1.33조원), Inspire 3억달러(약 0.40조원), 최고/최저 11배. Sharpa 220억위안 평가는 8월 공개 보도와도 연결되어 도표의 동일 상반기 기준을 확정할 수 없음. 네 회사 투자조건·평가시점 및 사업범위 동일성 미확인. 수백 개 시제품과 수만 개 양산의 생산·공급망 난도가 달라 실제 출하·고객 승인·수율·단가·반복매출을 추적. 비상장 회사 전체 가치이지 로봇손 단독 사업 가치 아님.\\n'
'■ 검증: 가트너 공식 공개 발표 검색 본문과 이데일리·NSP통신 대조. 제공 네이버 단축 링크 직접 열람 실패. 기업가치는 제공 도표·11/11 NH 보고서 공개 요약·Sharpa 8월 보도 참고; 전체 원보고서 미확보. 원화 환산 12/11 15:30 1달러=1,327.70원(공통 참고환율).'
)
RISK='시장 전망·기업가치와 확정 실적·납품을 분리. 선행지표는 실제 주문·유료 배치·가동률·단가·고객 재구매·안전·현금 회수. 보고 기관 정의가 다른 시장 전망을 합산하지 않음.'
QUERIES=(
 '(Gartner OR 가트너) ("smart robotics" OR "기업용 스마트 로봇" OR "기업용 로봇") (forecast OR revenue OR 시장 OR 매출 OR 전망)',
 '(Sharpa OR Linkerbot OR AGILINK OR Inspire OR 원익로보틱스 OR 원익홀딩스) (robot hand OR dexterous hand OR 로봇손 OR 로봇 손) (funding OR valuation OR 기업가치 OR 투자유치 OR 출하량 OR 공급계약)',
)
def reviewed(now):
    d=now.astimezone(KST).date()
    if not dt.date(2026,12,14)<=d<dt.date(2026,12,16):return []
    return [dict(title=TITLE,description=MARKER+' '+DETAIL,source='가트너 공개 발표·이데일리·NSP통신',source_url=GARTNER,link=GARTNER,published='2026-12-11T09:06:19+09:00',market_reviewed=True)]
def old_report(item):
    t=str(item.get('title',''))+' '+str(item.get('description',''))
    return bool(re.search(r'가트너|Gartner',t,re.I) and re.search(r'기업용.{0,15}로봇|enterprise.{0,20}robot|smart robotics',t,re.I) and re.search(r'2027|내년',t) and re.search(r'540\s*억\s*달러|71\s*조|54\s*billion|28[.]6%',t,re.I) and not re.search(r'정정|수정|하향|상향|revis|correction',str(item.get('title','')),re.I))
def source(item):
    for k in ('source_url','original_url','link'):
        try:
            h=(urlparse(str(item.get(k) or '')).hostname or '').lower()
            if h and h!='news.google.com':return h
        except ValueError:pass
    return ''
def fresh(item):
    t=str(item.get('title',''))
    if not re.search(r'가트너|Gartner',t,re.I):return False
    if not re.search(r'로봇|robot',t,re.I) or not re.search(r'전망|forecast|매출|revenue|시장',t,re.I):return False
    try:dt.datetime.fromisoformat(str(item.get('published') or '').replace('Z','+00:00'))
    except ValueError:return False
    return any(source(item)==d or source(item).endswith('.'+d) for d in ('gartner.com','edaily.co.kr','nspna.com','yna.co.kr','zdnet.co.kr','etnews.com'))
def install(base):
    if getattr(base,'_gartner_robot_market_installed',False):return
    prev={k:getattr(base,k) for k in ('query_news','topic_group','key','score','category','meaning','risk','verification','tag_for','select_diverse')}
    def query(q):
        if q==REVIEW:return reviewed(base.NOW)
        rows=prev['query_news'](q)
        if q!=QUERIES[0]:return rows
        return [dict(x,description=str(x.get('description') or '')+' '+MARKER,market_discovery=True) if fresh(x) or old_report(x) else x for x in rows]
    def group(t):return GROUP if MARKER in t else prev['topic_group'](t)
    def key(x):
        if x.get('market_reviewed') or old_report(x):return KEY
        return prev['key'](x)
    def score(x):
        if x.get('market_reviewed'):return 88
        if old_report(x):return 0
        if x.get('market_discovery'):return 42 if fresh(x) else 0
        return prev['score'](x)
    def category(t,g):
        if g==GROUP:return '기업용 로봇 시장 · 가트너 전망' if TITLE in t else '기업용 로봇 시장 · 신규 전망 발견'
        return prev['category'](t,g)
    def meaning(c):
        if c=='기업용 로봇 시장 · 가트너 전망':return DETAIL
        if c=='기업용 로봇 시장 · 신규 전망 발견':return '공개 제목 기반 전망 발견; 원문 기간·시장 범위·기준과 수정 여부를 검증하기 전 신규 확정 실적으로 처리하지 않음.'
        return prev['meaning'](c)
    def risk(c):return RISK if c.startswith('기업용 로봇 시장 ·') else prev['risk'](c)
    def verification(x,g,t):
        if g==GROUP:return '공식 발표 공개 검색 본문·국내 독립 보도 대조; 전망, 과거 첨부 자료 별도' if x.get('market_reviewed') else '공개 제목 기반 발견; 전문 미확인'
        return prev['verification'](x,g,t)
    def tag(g):return '로봇 시장 전망' if g==GROUP else prev['tag_for'](g)
    def select(items,seen,force,limit):
        chosen=prev['select_diverse'](items,seen,force,limit)
        row=next((x for x in items if x.get('market_reviewed') and (force or x.get('key') not in seen)),None)
        if row and not any(x.get('key')==KEY for x in chosen):chosen=[row,*chosen][:limit]
        return chosen
    base.query_news=query;base.topic_group=group;base.key=key;base.score=score;base.category=category;base.meaning=meaning;base.risk=risk;base.verification=verification;base.tag_for=tag;base.select_diverse=select
    for q in (REVIEW,*QUERIES):
        if q not in base.QUERIES:base.QUERIES.append(q)
    base._gartner_robot_market_installed=True
def enrich_rendered(base):
    from robot_watch_delivery import _ARTICLE
    if not base.ALERT_PATH.exists() or not base.PENDING_PATH.exists():return
    text=base.ALERT_PATH.read_text(encoding='utf-8'); ms=list(_ARTICLE.finditer(text))
    if not ms:return
    p=json.loads(base.PENDING_PATH.read_text(encoding='utf-8')); events={x['link']:x for x in p.get('last_selected_events',[])}
    parts=[text[:ms[0].start()]]
    for i,m in enumerate(ms):
        block=text[m.start():ms[i+1].start() if i+1<len(ms) else len(text)]
        links=[html.unescape(u) for u in re.findall(r'''href=["']([^"']+)["']''',block)]
        ev=next((events[u] for u in links if u in events and events[u].get('key')==KEY),None)
        if ev:
            block=re.sub(r'(?m)^(<b>\d+\.\s+)[^\n]+?</b>$',lambda x:x.group(1)+html.escape(TITLE,quote=False)+'</b>',block,count=1)
            h=re.search(r'(?m)^💡 <b>핵심</b>[^\n]*(?:\n(?!⚠️|<a |<b>|─)[^\n]*)*',block)
            if h:block=block[:h.start()]+'💡 <b>핵심</b>  '+html.escape(DETAIL).replace('\\n','\n')+'\n'+block[h.end():].lstrip('\n')
            extra=' · '.join('<a href="'+html.escape(u,quote=True)+'">'+label+'</a>' for u,label in ((EDAILY,'이데일리'),(NSP,'NSP통신'),(NH,'NH 요약'),(SHARPA,'Sharpa 보도'),(FX,'환율')) if u not in links and u not in events)
            if extra:block=re.sub(r'(?m)^(<a href="[^\n]+</a>)$',lambda x:x.group(1)+' · '+extra,block,count=1)
        parts.append(block)
    new=''.join(parts)
    if new!=text:base.ALERT_PATH.write_text(new,encoding='utf-8')
