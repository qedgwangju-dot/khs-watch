"""Fiscal-only verification of material food-tax changes; no BOJ policy signal mutation."""
from __future__ import annotations
import datetime as dt
import html
import re
import unicodedata
from zoneinfo import ZoneInfo
from krw_fx import format_trillion_yen, format_krw, yen_to_krw

KST=ZoneInfo("Asia/Seoul")
CABINET="https://www.cas.go.jp/jp/seisaku/shouhizei_zeigakukoujo/index.html"
LOWER_HOUSE="https://www.shugiin.go.jp/internet/itdb_rchome.nsf/html/rchome/Horitsu/zaimu63B322221EAAB32B49258E970010F6F1.htm"
NTA="https://www.nta.go.jp/taxes/shiraberu/taxanswer/shohi/6102.htm"
LOWER_TRANSCRIPT="https://www.shugiin.go.jp/internet/itdb_kaigiroku.nsf/html/kaigiroku/000122220261020004.htm"
PARTY="https://www.jimin.jp/news/information/214841.html"
OANDA="https://www.oanda.jp/lab-education/market_news/20261214_food_tax_law_enacted/"
YOMIURI="https://news.livedoor.com/article/detail/33055958/"
KYODO="https://news.livedoor.com/article/detail/33055908/"
YOMIURI_DETAIL="https://news.livedoor.com/article/detail/33058762/"
TBS="https://newsdig.tbs.co.jp/articles/withbloomberg/3155223?display=1"
NIPPON="https://www.nippon.com/ja/articles/-/58876"
SUPPORT="https://news.livedoor.com/article/detail/33029685/"
DEFENSE="https://www.kantei.go.jp/jp/105/statement/2026/1211kaiken.html"
DEFENSE_COMPARISON="https://www.newsweekjapan.jp/articles/-/343035?display=b"
ANCHOR_TIME=dt.datetime(2026,12,14,15,47,tzinfo=KST)
TAX_ID="food_tax|222|cabinet_bill_1|enacted_2026-12-14"
TAX_TOPIC="일본 식료품 소비세·재정 부담 변화"

def normalize(raw):
    raw=re.sub(r"<(script|style|nav|header|footer)\b[^>]*>.*?</\1\s*>"," ",raw or "",flags=re.I|re.S)
    return re.sub(r"\s+"," ",unicodedata.normalize("NFKC",html.unescape(re.sub(r"<[^>]+>"," ",raw)))).strip()

def compact(raw):
    return re.sub(r"\s+","",normalize(raw))

def has_enactment(text):
    venue=("参院本会議" in text or "参議院本会議" in text)
    positive=bool(re.search(r"可決[、,・]?(?:し[、,]?)?成立|可決された.{0,24}成立|法(?:律)?が.{0,18}成立(?:した|しました)|法が成立",text))
    return venue and positive

def publication_day(raw):
    # Article headers and JSON-LD may carry the publication date; body parsing
    # deliberately excludes scripts. No time is inferred from the fetch time.
    t=unicodedata.normalize("NFKC",html.unescape(raw or ""))
    return bool(re.search(r"2026(?:[-./]12[-./]14|年12月14日)|12月14日",t))

def vote_pairs(text):
    return {(int(a),int(b)) for a,b in re.findall(r"賛成(?:票|が)?[:：]?(\d+)票?[、,・]?(?:で)?反対(?:票|が)?[:：]?(\d+)票?",text)}


def tax_headline_candidate(raw):
    t=compact(raw)
    return any(x in t for x in ("消費税","消費減税","食料品減税","foodtax","consumptiontax")) and any(x in t for x in ("食料品","飲食料品","food","支援金","就業者負担"))

def verified_dec14(documents, now):
    """Incident anchor expires; never use historical documents to manufacture a new report."""
    if not dt.timedelta(0)<=now-ANCHOR_TIME<=dt.timedelta(hours=18):
        return None
    docs={url:compact(v) for url,v in documents.items() if v}
    gov=" ".join(docs.get(u,"") for u in (CABINET,LOWER_HOUSE,NTA,LOWER_TRANSCRIPT))
    government_terms=("令和9年4月1日" in gov or "令和九年四月一日" in gov) and ("2年間" in gov or "二年間" in gov) and ("1%" in gov or "1パーセント" in gov or "一パーセント" in gov)
    party=docs.get(PARTY,"")
    official_enacted="12月14日" in party and "消費税" in party and has_enactment(party)
    independent=[]
    for url in (OANDA,YOMIURI,KYODO,YOMIURI_DETAIL,TBS,NIPPON):
        t=docs.get(url,"")
        if publication_day(documents.get(url,"")) and has_enactment(t) and any(k in t for k in ("消費税","消費減税")):
            independent.append(url)
    media=" ".join(docs[u] for u in independent)
    rate_ok=bool(re.search(r"8%から1%|8%→1%|8%に対して1%",media)) or ("現行の八パーセントから一パーセント" in gov and "1%" in media)
    pairs=set().union(*(vote_pairs(docs[u]) for u in independent)) if independent else set()
    originals=set("Yomiuri" if u in (YOMIURI,YOMIURI_DETAIL) else "Kyodo" if u==KYODO else "TBS" if u==TBS else "Nippon/Jiji" if u==NIPPON else "OANDA" for u in independent)
    # If the party's direct page is blocked, require two independent publisher
    # reports plus the official government bill terms; label that limitation.
    fallback_count=len(originals-{"OANDA"})
    print("FISCAL_TAX_VERIFY",{"government_terms":government_terms,"party_enactment":official_enacted,
          "independent":sorted(originals),"rate_ok":rate_ok,"vote_pairs":sorted(pairs)})
    if not (government_terms and (official_enacted or fallback_count>=2) and independent and rate_ok and len(pairs)==1): return None
    yes,no=next(iter(pairs))
    if yes<=no or yes+no>248: return None
    sources=[u for u in (CABINET,LOWER_HOUSE,NTA,LOWER_TRANSCRIPT,PARTY) if docs.get(u)]+independent
    status="국회 가결·법률 성립" if official_enacted else "법률 성립 보도 교차확인 · 정부 법안 대조"
    e={"id":TAX_ID,"published":ANCHOR_TIME,"old":8,"new":1,"restored":8,"yes":yes,"no":no,
       "sources":sources,"status":status,"period":"2027.4.1~2029.3.31"}
    # Numbers below are accepted only in the correct fiscal/benefit context.
    if re.search(r"(?:年(?:間)?4[.・]3兆円.{0,22}(?:税収減|減収)|(?:税収.{0,10}減少|税収減|減収).{0,35}(?:年(?:間)?(?:約)?4[.・]3兆円|4兆3000億円))",media):
        e["loss"]=4.3
    if re.search(r"(?:1%分|1%相当分|原資).{0,55}(?:約)?6000億円|年約6000億円",media):
        e["grant"]=.6
    if "2兆円台後半" in media: e["grant_later"]="2조엔대 후반"
    if "3400万人" in media: e["eligible"]=3400
    if re.search(r"最大(?:2万5000|2万5千)円",media): e["initial_person"]=25000
    if "最大10万円" in media: e["later_person"]=100000
    if re.search(r"子ども1人につき.{0,12}5000円",media): e["initial_child"]=5000
    if re.search(r"子ども1人につき.{0,12}4万円|こども加算.{0,5}4万円",media+party): e["later_child"]=40000
    sup=docs.get(SUPPORT,"")
    if "12月10日" in sup and "外食" in sup and "農家" in sup:
        if "5.4%" in sup and "税抜き売上高" in sup: e["farm_pct"]=5.4
        if "年3千億円" in sup or "年3000億円" in sup: e["industry_support"]=.3
        if "31万5千円" in sup or "31万5000円" in sup: e["coupon_cap"]=315000
        if "7%相当" in sup and ("割引券" in sup or "クーポン" in sup): e["restaurant_pct"]=7
        if any(k in e for k in ("farm_pct","industry_support","coupon_cap","restaurant_pct")): sources.append(SUPPORT)
    defense=docs.get(DEFENSE,"")
    if "66兆3,000億円" in defense or "66.3兆円" in defense or "66兆3000億円" in defense:
        e["defense_plan"]=66.3; sources.append(DEFENSE)
        if "43兆円" in docs.get(DEFENSE_COMPARISON,"") and "66.3兆円" in docs.get(DEFENSE_COMPARISON,""):
            e["defense_old"]=43; sources.append(DEFENSE_COMPARISON)
    return e

def collect_dec14(fetch,now):
    if not dt.timedelta(0)<=now-ANCHOR_TIME<=dt.timedelta(hours=18):
        return None, [], False
    documents={}; errors=[]
    for url in (CABINET,LOWER_HOUSE,NTA,LOWER_TRANSCRIPT,PARTY,OANDA,YOMIURI,KYODO,YOMIURI_DETAIL,TBS,NIPPON,SUPPORT,DEFENSE,DEFENSE_COMPARISON):
        try:
            documents[url]=fetch(url,timeout=8)
        except Exception as exc:
            errors.append(url.split("/")[2]+":"+type(exc).__name__)
            print("FISCAL_TAX_SOURCE_FAILURE",url.split("?")[0],type(exc).__name__,getattr(exc,"code",""))
    result=verified_dec14(documents,now)
    return result,errors,result is None

def make_report(e,quote,now):
    money=lambda x:format_trillion_yen(x,quote,3 if x<1 else 1)
    person=lambda n:f"{n:,}엔 (약 {format_krw(yen_to_krw(n,quote))})"
    old,new=e["old"],e["new"]
    y,n=e["yes"],e["no"]; total=y+n
    title="식료품 소비세 감세법 성립"
    headline=f"{old:g}% → {new:g}%  ({new-old:+g}%p)"
    charts=[
        {"title":"식료품 소비세율","unit":"세율 (%) · 법률상 적용 기간","suffix":"%","axis_max":10,
         "rows":[("현행",old),("2027.4~2029.3",new),("2029.4 이후 복귀",e["restored"])],
         "note":"주류·외식 제외. 실제 판매가격과 소비지출 증가는 별도 검증."},
        {"title":"참의원 본회의 의결","unit":f"찬반 {total}표","suffix":"표","axis_max":total,
         "rows":[("찬성",y),("반대",n)],"note":f"찬성 {y/total:.1%} · 반대 {n/total:.1%} · {y-n}표 차이"},
    ]
    amounts=[(label,e[key]) for key,label in (("loss","세수 감소 추정"),("grant","초기 취업자 지원금"),("industry_support","외식·농가 지원 전망")) if key in e]
    if amounts:
        charts.append({"title":"연간 재정 관련 금액","unit":"조엔 · 별도 항목, 합산하지 않음","suffix":"조엔","rows":amounts,"note":"세수 감소 추정 및 지원 방침. 신규 국채 발행 확정액 아님."})
    if "defense_plan" in e and "defense_old" in e:
        charts.append({"title":"5년 방위력 정비계획 (별도 정책)","unit":"조엔 · 현행 계획과 차기 계획","suffix":"조엔",
                       "rows":[("현행 계획",e["defense_old"]),("2027~2031년 계획",e["defense_plan"])],
                       "note":f"기존 대비 {(e['defense_plan']/e['defense_old']-1)*100:+.1f}%. 소비세 인하의 직접 감액 효과는 미확인."})
    details=["2027년 4월 1일부터 2029년 3월 31일까지 2년간 인하; 2029년 4월부터 8% 복귀.",
             "지원금 대상·금액은 시행령·예산 확정 전. 실제 세율 0%와 대상자 지원 효과를 구분.",
             "제공 메모의 세수 감소 상단 5조엔은 동일 기준 공식 확인 전."]
    if "loss" in e: details.append("연간 세수 감소 정부 추정 "+money(e["loss"]))
    if "grant" in e: details.append("초기 연간 지원금 방침 "+money(e["grant"]))
    if "grant_later" in e: details.append("2029회계연도 이후 지원금 "+e["grant_later"]+" 계획 (정확액 미확정).")
    if "eligible" in e: details.append(f"대상 약 {e['eligible']:,}만 명 전망.")
    for key,label in (("initial_person","2027~28년 개인당 연 최대"),("later_person","2029년 이후 개인당 연 최대"),("initial_child","초기 자녀 1명당 추가"),("later_child","본격 시행 자녀 1명당 추가")):
        if key in e: details.append(label+" "+person(e[key])+" (정부 제시안).")
    industry=[]
    if "industry_support" in e: industry.append("외식·농가 지원 연간 필요액 전망 "+money(e["industry_support"]))
    if "farm_pct" in e: industry.append(f"농가 지원: 세전 매출의 {e['farm_pct']:g}% 제시.")
    if "restaurant_pct" in e: industry.append(f"외식 할인쿠폰 {e['restaurant_pct']:g}% 지원 제시.")
    else: industry.append("제공 메모의 외식 할인쿠폰 7%는 직접 원문 교차확인 전.")
    if "coupon_cap" in e: industry.append("외식 할인권 점포당 최대 "+person(e["coupon_cap"])+" 제시.")
    if "defense_plan" in e: industry.append("12월 11일 별도 방위계획 "+money(e["defense_plan"])+"; 기존 70~80조엔 검토안과 확정 지출 계획을 구분하고 소비세 감세에 의한 직접 감액은 미확인.")
    price=(100+new)/(100+old)*100-100
    sections=[("핵심 정책·재원",details),("별도 산업 지원·계획",industry),
              ("쉽게 보는 시장 영향",[
                  f"세전 가격 100엔이 같고 감세를 전액 가격에 반영하면 소비자가격 {100+old:g}엔→{100+new:g}엔({price:+.2f}%). 계산 예시이며 실제 가격 아님.",
                  "식품 소매·포장 음식 수요는 늘 수 있지만 가격 경쟁·세금 전가에 따라 매출 및 이익 효과가 달라짐.",
                  "외식은 기존 세율 유지로 상대 가격 격차가 확대될 수 있음. 재정 공백을 국채로 메울지는 미확정.",
                  "세수·재원·장기 국채 공급 → 금리·엔화로 전달. BOJ 공식 금리 결정 및 엔캐리 실제 청산과 구분.",
              ]),("관련 소매 종목 (제공 후보·실적 수혜 미확정)",["이온(8267, 이온몰 아님)·고베물산(3038)·라이프(8194)·팬퍼시픽(7532, 돈키호테).","블루존(417A)·트라이얼(141A)·아크스(9948)·바루(9956)·벨크(9974)."]),("다음 확인",["2027회계연도 예산안, 지원금 시행령, 세수 보전 재원, 국채 발행계획, 실제 식료품 판매가격·판매량."])]
    footer=[f"공개 2026-12-14 15:47 KST (OANDA 보고 기준) · 조회 {now.astimezone(KST):%Y-%m-%d %H:%M KST}",
            f"환산: 100엔={quote.krw_per_100_yen:,.2f}원 · {quote.source} 기준일 {quote.date}",
            "출처: "+", ".join(dict.fromkeys(u.split("/")[2] for u in e["sources"]))+" · 원문은 메시지 링크."]
    return title,headline,charts,sections,footer
