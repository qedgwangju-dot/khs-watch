"""Scoped ROBOTIS research-forecast recovery and quantitative chart reports.

This edition is a dated, reviewed research forecast, not a new contract.
The six trajectory values are the user's supplied rounded transcription.
The public Morgan Stanley page and two independent report/index sources
corroborate the broad forecast, not every precise chart value. Do not invent
a timestamp for a manually reviewed, bounded recovery or claim a runtime
fetch of the reviewed sources. Future RSS discoveries remain headline-grade.
"""
from __future__ import annotations
import datetime as dt
import hashlib
import html
import json
import re
from decimal import Decimal
from urllib.parse import urlparse

KST=dt.timezone(dt.timedelta(hours=9))
GROUP="morgan_stanley_robot_almanac"
MARKER="__reviewed_ms_robot_almanac__"
RECOVERY="__reviewed_ms_almanac_20261226__"
KEY=hashlib.sha256(b"morgan-stanley|robot-almanac|2027|volume-1|2026-12-20").hexdigest()
TITLE="모건스탠리 2027 로봇 연감 제1권 — 12/20 전망 누락 복구"
CATEGORY="글로벌 로봇 하드웨어 · 장기 전망과 부품 수요"
DISC_CATEGORY="모건스탠리 로봇 연감 · 별도 보고서/수정 전망 발견"
OFFICIAL="https://www.morganstanley.com/insights/videos/robot-almanac"
REPORT="https://www.xxquant.com/en/institution/institutional-research/09d05faaf800441e2960ef433a206263"
INDEX="https://www.yanxiangreport.com/report/MLHFGGOH3EEK0IBQ"
MEDIA="https://wallstreetcn.com/articles/3788693"
OLD="https://longbridge.com/en/quote/08347.HK/news/269671298"
FX_SOURCE="https://www.yna.co.kr/view/AKR20261224123600002"
FX_OFFICIAL="https://english.mofe.go.kr/?boardCd=N0001&division=023"
FX=Decimal("1335.40")
TRAJECTORY=((2026,"0.118"),(2030,"0.451"),(2035,"2.58"),(2040,"8.61"),(2045,"16.83"),(2050,"24.55"))
SCENARIOS=(("비관",10),("기준",25),("낙관",39))
COMPONENTS=(
    ("카메라",76,"7,600만개 → 58억개"),
    ("라이다",241,"290만개 → 7억개"),
    ("레이더",210,"2050년 6억개"),
    ("모터",229,"1.28억개 → 290억개"),
    ("감속기",323,"2,800만개 → 90억개"),
    ("베어링",192,"2.55억개 → 490억개"),
    ("희토류 자석",502,"4,500톤 → 약 220만톤"),
    ("배터리",1160,"22GWh → 26TWh"),
)
QUERIES=(
    '(site:morganstanley.com OR "Morgan Stanley") ("Robot Almanac" OR "Global Robot Model") (forecast OR hardware OR shipments OR revision)',
    '(모건스탠리 OR "Morgan Stanley") (로봇 연감 OR 로보틱스 연감 OR 로봇 시장 OR 피지컬 AI) (2050 OR 전망 수정 OR 보고서 OR 부품 수요)',
    '(摩根士丹利 OR 大摩) (机器人年鉴 OR 机器人硬件 OR 具身智能) (预测 OR 2050 OR 减速器 OR 出货 OR 修订)',
)
def krw(trillion):
    # Inputs are USD trillion; result is rounded KRW hundred-million won.
    n=int((Decimal(str(trillion))*FX*10000).quantize(Decimal("1")))
    g,n=divmod(n,100000000);j,e=divmod(n,10000)
    value=" ".join(x for x in (f"{g:,}경" if g else "",f"{j:,}조" if j else "",f"{e:,}억원" if e else "") if x) or "0원"
    return value if value.endswith("원") else value+"원"

def amount(value):
    d=Decimal(str(value))
    usd=(f"{int(d*10000):,}억달러" if d<1 else f"{d.normalize():f}조달러")
    return usd+"("+krw(d)+")"

MULT=float(Decimal(TRAJECTORY[-1][1])/Decimal(TRAJECTORY[0][1]))
CAGR=(MULT**(1/24)-1)*100
GROWTH=[(a[0],z[0],((float(z[1])/float(a[1]))**(1/(z[0]-a[0]))-1)*100) for a,z in zip(TRAJECTORY,TRAJECTORY[1:])]
DETAIL=(
    "■ 판정: 2027 로봇 연감 제1권(12/20 외부 보고서 색인, 12/22 WallStreetCN 보도) 누락 복구. "
    "12/26 공식 공개 페이지·독립 보도 직접 확인. 2050년 약 "+amount(25)+" 전망은 2025년 12월에도 공개된 장기 전망으로, 신규 상향이 아님.\n"
    "■ 첨부 본문의 반올림 전망(원보고서 전체 PDF·정밀 원표 미확보):\n"+
    "\n".join(f"{year}년: {amount(value)}" for year,value in TRAJECTORY)+
    f"\n2026년 예상→2050년 전망 {MULT:.1f}배, 24년 연평균 {CAGR:.1f}% (첨부값 자체 계산). "
    "구간 연평균 성장률: "+", ".join(f"{a}~{z}년 {c:.1f}%" for a,z,c in GROWTH)+".\n"
    "■ 공개 과거/현재 근사 전망 비교: 2025년 12월 보도 2030년 약 "+amount(".5")+" → 이번 약 "+amount(".45")+
    "; 2040년 약 "+amount(9)+" → 이번 약 "+amount("8.6")+"; 2050년 약 "+amount(25)+
    " 유지. 동일 원표·가정까지 확인하지 못해 공식 하향률로 확정하지 않음.\n"
    "■ 2050년 시나리오: "+", ".join(f"{label} {amount(n)}" for label,n in SCENARIOS)+
    ". 모두 추정. 하드웨어 원장비 연간 판매 기준, 자율주행차·드론·산업용·휴머노이드·가정용·전문 서비스·대형 수직이착륙기 포함; 교체·유지보수·소프트웨어 제외. "
    "전체 판매·서비스 잠재 규모는 별도 "+amount(50)+"~"+amount(75)+" 추정이며 확정 또는 단순 합산 금지.\n"
    "■ 판매량 전망(2030/2040/2050): 8,400만/6억/14억대; 가동 중 대수 3.2억/22억/65억대(교체·퇴역 고려, 연간 판매량과 다름).\n"
    "■ 2026→2050 부품 전망(12/22 보도 기준, 원표 미확보):\n"+
    "\n".join(f"{name}: {ends}; 보도상 {multiple:,}배" for name,multiple,ends in COMPONENTS)+
    "\n아날로그 반도체·MCU "+amount(".002")+" → "+amount(".329")+"(보도상 166배), 엣지 연산능력 797→약 1,260만 엑사플롭스(약 15,800배). "
    "반올림 물량으로 역산한 배수와 보도상 배수는 차이 가능. "
    "모터·베어링·감속기 시장은 2030년 "+amount(".095")+", 2040년 "+amount("1.29")+", 2050년 "+amount("3.76")+" 전망.\n"
    "■ 산업 영향: 액추에이터는 휴머노이드 자재비의 45~50% 추정; 감속기·모터·센서·자석의 공급능력과 가격 하락을 동시 추적. "
    "2027년 휴머노이드 상용화는 기대보다 느릴 수 있음. 모델 데이터, 안전·규제, 사회 수용, 핵심 소재, 전력·연산, 정비 인력이 장기 제약. "
    "원화 공통 참고환율 2026-12-24 15:30 KST 달러당 1,335.40원."
)
RISK=("전망치와 확정 주문·연간 실제 매출을 구분. 6~12개월 유료 설치·작업 성공률·수율·단가·재주문·가동률, "
      "24개월 증설·고객 발주·실제 현금회수 확인. 감속기·배터리·소프트웨어의 매출 및 마진은 최종 로봇 매출과 다름.")
NAME=re.compile(r"morgan\s*stanley|모건스탠리|摩根士丹利|大摩",re.I)
ROBOT=re.compile(r"robot|로봇|로보틱스|机器人|具身智能",re.I)
ALMANAC=re.compile(r"almanac|yearbook|연감|年鉴",re.I)
EDIT=re.compile(r"정정|수정|상향|하향|변경|revis|correction|upgrade|downgrade|上调|下调|修订",re.I)
OTHER_VOLUME=re.compile(r"(?:volume|vol\.?|part)\s*[-:]?\s*(?:2|3|ii|iii)\b|제\s*[23]\s*권|第[二三23]卷|年鉴[（(][二三23][）)]",re.I)
ONE=re.compile(r"(?:volume|vol\.?|part)\s*[-:]?\s*(?:1|i)\b|제\s*1\s*권|第一卷|年鉴[（(][一1][）)]|robot brains|机器人大脑|로봇 두뇌",re.I)
SCOPE=re.compile(r"25\s*(?:조\s*달러|trillion)|25\s*万亿|323\s*(?:배|fold|倍)|502\s*(?:배|fold|倍)",re.I)
TRUST=("morganstanley.com","wallstreetcn.com","xxquant.com","yanxiangreport.com","reuters.com","bloomberg.com","hankyung.com","yna.co.kr","edaily.co.kr","sedaily.com","mk.co.kr","etnews.com","techflowpost.com","longbridge.com","yeouidonews.com")
def norm(s):return re.sub(r"[^a-z0-9가-힣\u3400-\u9fff]+","",str(s or "").casefold())
def loc(s):
    try:
        p=urlparse(str(s or ""))
        return (p.hostname or "").casefold(),p.path.rstrip("/")
    except ValueError:return ("","")
def domains(item):
    return {loc(item.get(k))[0] for k in ("source_url","original_url","link")}-{""}
def trusted(item):
    return any(h==d or h.endswith("."+d) for h in domains(item) for d in TRUST)
def known(item):
    if item.get("ms_almanac_reviewed"):return True
    t=str(item.get("title") or "")
    if EDIT.search(t) or OTHER_VOLUME.search(t):return False
    if any(loc(item.get(k)) in {loc(REPORT),loc(INDEX),loc(MEDIA)} for k in ("link","original_url","source_url")):return True
    return bool(NAME.search(t) and ROBOT.search(t) and ALMANAC.search(t) and "2027" in t and (ONE.search(t) or SCOPE.search(t)))
def discovered(item):
    t=str(item.get("title") or "")
    if known(item) or not trusted(item) or not (NAME.search(t) and ROBOT.search(t)):return False
    if not (ALMANAC.search(t) or re.search(r"forecast|전망|预测",t,re.I)):return False
    # Never replay the old 25-trillion headline. Distinct report edition,
    # other volume or explicitly changed forecasts may remain separate.
    if not (OTHER_VOLUME.search(t) or (ALMANAC.search(t) and re.search(r"\b202[89]\b|\b2030\b",t)) or (EDIT.search(t) and re.search(r"\d",t))):return False
    if re.search(r"특징주|관련주|급등|주가만",t):return False
    try:
        ts=dt.datetime.fromisoformat(str(item.get("published") or "").replace("Z","+00:00"))
        return ts.tzinfo is not None
    except ValueError:return False
def reviewed(base):
    day=base.NOW.astimezone(KST).date()
    if not dt.date(2026,12,26)<=day<dt.date(2026,12,31):return []
    state=base.load_state()
    if not state.get("seeded") or KEY in set(state.get("seen") or []):return []
    # Reviewed evidence has a report date, not an invented release time.
    # The bounded manual recovery is intentionally not limited by the
    # ordinary four-day RSS window; the real dates remain in the text.
    print("ROBOTIS reviewed MS almanac recovery: 12/20 report index; 12/22 media; reviewed 12/26; no synthetic publication time",flush=True)
    return [dict(title=TITLE,description=MARKER+" "+DETAIL,source="모건스탠리 공개자료·12/20 보고서 색인·12/22 WallStreetCN",
                 link=MEDIA,source_url=MEDIA,published=None,ms_almanac_reviewed=True)]
def install(base):
    if getattr(base,"_ms_almanac_installed",False):return
    old={k:getattr(base,k) for k in ("query_news","topic_group","score","key","category","meaning","risk","verification","tag_for","select_diverse","clean_title")}
    def query(q):
        if q==RECOVERY:return reviewed(base)
        out=[]
        for item in old["query_news"](q):
            if known(item):
                out.append(dict(item,description=str(item.get("description") or "")+" "+MARKER,ms_almanac_reprint=True))
            elif discovered(item):
                out.append(dict(item,description=str(item.get("description") or "")+" "+MARKER,ms_almanac_discovery=True))
            else:out.append(item)
        return out
    def group(t):return GROUP if MARKER in t or TITLE in t else old["topic_group"](t)
    def key(x):
        if known(x):return KEY
        if x.get("ms_almanac_discovery") and discovered(x):
            t=str(x.get("title") or "");s=str(x.get("source") or "")
            if s and t.endswith(" - "+s):t=t[:-len(s)-3]
            return hashlib.sha256(("ms-almanac|discovery|"+norm(t)).encode()).hexdigest()
        return old["key"](x)
    def score(x):
        if x.get("ms_almanac_reviewed"):return 88
        if known(x):return 0
        if x.get("ms_almanac_discovery"):return 43 if discovered(x) else 0
        return old["score"](x)
    def category(t,g):
        if g==GROUP:return CATEGORY if TITLE in t else DISC_CATEGORY
        return old["category"](t,g)
    def meaning(c):
        if c==CATEGORY:return DETAIL
        if c==DISC_CATEGORY:return "별도 연감 권차·수정 전망 제목 발견. 공개 본문·시장 정의·원표·기존 전망을 대조하기 전 새 수치·확정 실적·수혜 기업으로 단정하지 않음."
        return old["meaning"](c)
    def risk(c):return RISK if c in (CATEGORY,DISC_CATEGORY) else old["risk"](c)
    def verification(x,g,t):
        if g==GROUP:
            if x.get("ms_almanac_reviewed"):return "12/26 공식 공개 페이지·12/22 보도 본문 및 12/20 외부 색인 직접 대조; 140쪽 원보고서 PDF 미확보. 첨부 여섯 시점은 제공 본문 반올림값."
            return "신뢰 도메인·별도 권차/수정 제목 확인; 원문 전문 미확인, 제목 기반 선행경보"
        return old["verification"](x,g,t)
    def tag(g):return "로봇 시장 전망" if g==GROUP else old["tag_for"](g)
    def select(items,seen,force,limit):
        chosen=old["select_diverse"](items,seen,force,limit)
        row=next((x for x in items if x.get("ms_almanac_reviewed") and x.get("key") not in seen),None)
        if row and limit>0 and not any(x.get("key")==KEY for x in chosen):chosen=[row,*chosen][:limit]
        return chosen
    def clean_title(t,s):return t if t==TITLE else old["clean_title"](t,s)
    for k,fn in (("query_news",query),("topic_group",group),("score",score),("key",key),("category",category),("meaning",meaning),("risk",risk),("verification",verification),("tag_for",tag),("select_diverse",select),("clean_title",clean_title)):setattr(base,k,fn)
    for q in (RECOVERY,*QUERIES):
        if q not in base.QUERIES:base.QUERIES.append(q)
    base._ms_almanac_installed=True
def enrich_rendered(base):
    from robot_watch_delivery import _ARTICLE, _html_links
    if not base.ALERT_PATH.exists() or not base.PENDING_PATH.exists():return
    text=base.ALERT_PATH.read_text(encoding="utf-8")
    pending=json.loads(base.PENDING_PATH.read_text(encoding="utf-8"))
    events={e["link"]:e for e in pending.get("last_selected_events",[])}
    ms=list(_ARTICLE.finditer(text))
    if not ms:return
    parts=[text[:ms[0].start()]]
    for i,m in enumerate(ms):
        block=text[m.start():ms[i+1].start() if i+1<len(ms) else len(text)]
        links=_html_links(block)
        if any(events.get(u,{}).get("key")==KEY for u in links):
            block=re.sub(r"(?m)^(<b>\d+\.\s+)[^\n]+?</b>$",lambda x:x.group(1)+html.escape(TITLE,quote=False)+"</b>",block,count=1)
            if re.sub(r"\s+"," ",DETAIL) not in re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>","",block))):
                h=re.search(r"(?ms)^💡 <b>핵심</b>[ \t]*.*?(?=^📦|^⚠️|^<a |^─|\Z)",block)
                if not h:raise ValueError("MS almanac detail block missing")
                block=block[:h.start()]+"💡 <b>핵심</b>  "+html.escape(DETAIL,quote=False)+"\n"+block[h.end():]
            extras=((OFFICIAL,"공식 공개자료"),(REPORT,"12/20 보고서 요약"),(INDEX,"보고서 색인"),(OLD,"2025년 전망"),(FX_SOURCE,"환율"))
            add=" · ".join('<a href="'+html.escape(u,quote=True)+'">'+label+'</a>' for u,label in extras if u not in links and u not in events)
            if add:block=re.sub(r'(?m)^(<a href="[^\n]+</a>)$',lambda x:x.group(1)+" · "+add,block,count=1)
        parts.append(block)
    new="".join(parts)
    if new!=text:base.ALERT_PATH.write_text(new,encoding="utf-8")

def market_png(path):
    """KRW-first, fixed common source-date FX; retain the exact USD series."""
    from robot_watch_visual import Page,font,INK,MUTED,BLUE,GREEN,LINE,PAD,W
    p=Page("모건스탠리 | 글로벌 로봇 하드웨어","2027 로봇 연감 제1권 · 12/20 색인 · 12/22 보도 · 12/26 검토")
    p.text("2050년 약 3경 2,784조원",51,INK,True,space=0)
    p.text("원문 24.55조달러 · 전망치",31,MUTED,space=8)
    p.text(f"{MULT:.1f}배  |  연평균 +{CAGR:.1f}%",48,GREEN,True)
    p.head("연간 매출 전망 | 원화 기준")
    p.text("세로축·점의 숫자: 조원 · 첨부 반올림 전망값",30,MUTED)
    left=PAD+116;right=W-PAD-70;top=p.y+43;height=430;bottom=top+height
    f=font(25);vf=font(29,True);axismax=35000
    for tick in (0,10000,20000,30000,35000):
        y=bottom-height*tick/axismax
        p.d.line((left,y,right,y),fill=LINE,width=2)
        p.d.text((left-15,y),f"{tick:,}",font=f,fill=MUTED,anchor="rm")
    values=[Decimal(value)*FX for _,value in TRAJECTORY]
    pts=[(left+(right-left)*(year-2026)/24,bottom-height*float(val)/axismax) for (year,_),val in zip(TRAJECTORY,values)]
    p.d.line(pts,fill=BLUE,width=7)
    bounds=[]
    for ((year,_),val,(x,y)) in zip(TRAJECTORY,values,pts):
        p.d.ellipse((x-7,y-7,x+7,y+7),fill=GREEN if year==2050 else BLUE)
        label=f"{val:,.1f}"
        box=p.d.textbbox((x,y-18),label,font=vf,anchor="mb")
        if box[0]<PAD or box[2]>W-PAD or box[1]<p.y:raise ValueError("KRW trend label bounds")
        if any(box[0]<b[2]+5 and box[2]+5>b[0] and box[1]<b[3]+5 and box[3]+5>b[1] for b in bounds):raise ValueError("KRW trend label overlap")
        bounds.append(box)
        p.d.text((x,y-18),label,font=vf,fill=INK,anchor="mb")
        p.d.text((x,bottom+14),str(year),font=f,fill=MUTED,anchor="mt")
    p.y=bottom+72
    p.charts.append({"type":"line","title":"연간 하드웨어 매출 전망","years":[y for y,_ in TRAJECTORY],
        "values":[float(x) for x in values],"unit":"KRW trillion","source_values_usd_trillion":[float(v) for _,v in TRAJECTORY],
        "fx_krw_per_usd":float(FX),"fx_basis":"2026-12-24 15:30 KST","source_grade":"user_attachment_rounded"})
    p.head("연도별 원화 환산 | 달러 원문")
    # Separate columns so the primary Korean amounts remain readable at phone width.
    y=p.y;yf=font(29);kf=font(34,True);uf=font(29)
    p.d.text((PAD,y),"연도",font=yf,fill=MUTED,anchor="lt")
    p.d.text((PAD+126,y),"원화 환산",font=yf,fill=MUTED,anchor="lt")
    p.d.text((W-PAD,y),"달러 원문",font=yf,fill=MUTED,anchor="rt")
    p.y+=51
    for year,value in TRAJECTORY:
        label=krw(value)
        usd=amount(value).split("(",1)[0]
        y=p.y
        if kf.getlength(label)>550 or uf.getlength(usd)>252:raise ValueError("KRW table label exceeds column")
        p.d.line((PAD,y-9,W-PAD,y-9),fill=LINE,width=2)
        p.d.text((PAD,y),str(year),font=yf,fill=MUTED,anchor="lt")
        p.d.text((PAD+126,y),label,font=kf,fill=GREEN if year==2050 else INK,anchor="lt")
        p.d.text((W-PAD,y+3),usd,font=uf,fill=MUTED,anchor="rt")
        p.y+=66
    p.y+=14
    p.text("2030~35년 +41.7% → 2045~50년 +7.8% (구간 연평균 자체 계산)",30,INK,space=14)
    p.bars("2050년 시나리오 | 원화 기준",
           [(n,float(Decimal(v)*FX),f"{krw(v)}  ({v}조달러)") for n,v in SCENARIOS],
           "조원 · 외부 보고서 요약의 반올림 전망","비관~낙관 격차: "+krw(29)+" (29조달러). 확정 수요 아님.")
    p.charts[-1].update(unit="KRW trillion",source_values_usd_trillion=[v for _,v in SCENARIOS],fx_krw_per_usd=float(FX))
    p.head("기존 전망과 시장 범위")
    p.text("2025년 12월에도 2050년 약 3경 3,385조원(25조달러) 전망. 이번 공개 근사치: 2030년 600조 9,300억원(0.45조달러), 2040년 1경 1,484조 4,400억원(8.6조달러). 동일 원표·가정 미확인.",31)
    p.text("휴머노이드 단독 시장이 아님: 자율주행차·드론·산업용·서비스·가정용 등 원장비 판매; 교체·정비·소프트웨어 제외.",31)
    p.text("출처: 첨부 본문, Morgan Stanley 공식 공개자료, Hilo 보고서 요약, WallStreetCN 12/22. 원보고서 PDF 미확보.",27,MUTED)
    p.text("공통 환산: 2026-12-24 15:30 KST, 1달러 = 1,335.40원. 미래 환율 예측이 아닌 동일 기준 참고환산.",28,MUTED)
    return p.finish(path)
def component_png(path):
    from robot_watch_visual import Page,INK,MUTED,GREEN
    p=Page("로봇 공급망 | 장기 부품 수요","모건스탠리 2027 연감 제1권 · 12/22 외부 보도 기준")
    p.text("감속기 323배 · 배터리 1,160배",45,INK,True,space=0)
    p.text("2026년 → 2050년 장기 수요 전망",36,GREEN,True)
    p.bars("부품별 수요 확대 배수",[(n,m,f"{m:,}배  |  {ends}") for n,m,ends in COMPONENTS],
           "배 · 보도에 적힌 배수, 실제 실적 아님","원표 미확보. 반올림 물량으로 역산한 배수와 일부 차이 가능.")
    p.head("수요가 매출로 전환되는 조건")
    p.text("2030/2040/2050 연간 로봇 판매: 8,400만/6억/14억대. 감속기·모터·베어링 시장과 로봇 완제품 시장은 별개.",32)
    p.text("2027년 상용화 속도는 기대보다 느릴 수 있음. 유료 설치·고객 승인·재주문·수율·단가·마진을 함께 확인.",32)
    p.text("출처: WallStreetCN 2026-12-22 본문. 모건스탠리 공식 공개자료와 외부 보고서 요약 교차 검토; 원표 미확보.",27,MUTED)
    return p.finish(path)


# Scope FX and source-link normalization to the reviewed MS edition.
def normalize_report(text,pending,remove_auto_footer=False):
    from robot_watch_delivery import _ARTICLE,_html_links,build_chunks
    events={x["link"]:x["key"] for x in pending.get("last_selected_events",[])}
    if KEY not in pending.get("last_selected",[]):return text
    money=re.compile(r"(?P<n>\d[\d,.]*)(?P<u>조|억)달러(?P<tail>(?:\([^()\n]*\))*)")
    def replace_money(m):
        n,u,tail=m.group("n","u","tail")
        value=Decimal(n.replace(",",""))/(10000 if u=="억" else 1)
        keep=[]
        for p in re.findall(r"\(([^()]*)\)",tail):
            visible=html.unescape(re.sub(r"<[^>]+>","",p)).strip()
            if not (re.fullmatch(r"(?:약\s*)?[\d,. \t경조억만원]+",visible) and re.search(r"[경조억만원]",visible)):
                keep.append(p)
        return n+u+"달러("+krw(value)+")"+"".join("("+p+")" for p in keep)
    ms=list(_ARTICLE.finditer(text))
    if not ms:raise ValueError("MS almanac article missing")
    parts=[text[:ms[0].start()]]
    changed=0
    for i,m in enumerate(ms):
        block=text[m.start():ms[i+1].start() if i+1<len(ms) else len(text)]
        links=_html_links(block)
        if any(events.get(u)==KEY for u in links):
            changed+=1
            block=money.sub(replace_money,block)
            extras=((OFFICIAL,"공식 공개자료"),(REPORT,"12/20 보고서 요약"),(INDEX,"보고서 색인"),(OLD,"2025년 전망"),(FX_SOURCE,"환율"))
            add=" · ".join('<a href="'+html.escape(u,quote=True)+'">'+label+'</a>' for u,label in extras if u not in links and u not in events)
            if add:
                pattern=r'<a href="'+re.escape(html.escape(MEDIA,quote=True))+r'">[^<]*(?:<b>[^<]*</b>)?</a>'
                block,n=re.subn(pattern,lambda x:x.group(0)+" · "+add,block,count=1)
                if n!=1:raise ValueError("MS almanac source link missing")
        parts.append(block)
    if changed!=1:raise ValueError("MS almanac event mapping differs")
    result="".join(parts)
    if remove_auto_footer:
        if pending.get("last_selected")!=[KEY]:raise ValueError("FX footer removal restricted to original single-event correction")
        result=re.sub(r"(?m)^환율 기준: USD/KRW [^\n]*\n?$","",result).strip()
    if [x["event_keys"] for x in build_chunks(result,pending)]!=[x["event_keys"] for x in build_chunks(text,pending)]:raise ValueError("MS normalization changed event grouping")
    return result

def finalize_report(base):
    if not base.ALERT_PATH.exists() or not base.PENDING_PATH.exists():return
    p=json.loads(base.PENDING_PATH.read_text(encoding="utf-8"))
    text=base.ALERT_PATH.read_text(encoding="utf-8")
    revised=normalize_report(text,p)
    if revised!=text:base.ALERT_PATH.write_text(revised,encoding="utf-8")
