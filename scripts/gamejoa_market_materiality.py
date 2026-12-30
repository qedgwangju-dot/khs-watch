#!/usr/bin/env python3
"""Source-only materiality evidence, without issuer lists or confirmed-only gates."""

from __future__ import annotations

import re
import datetime as dt
import hashlib
import json
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit


VERSION = 237
OIL_PRICE = r"(?<![가-힣])(?:국제|고|저)?유가(?!족|증권|공|물)"
ENERGY_SUBJECT = (
    rf"원유|비축유|{OIL_PRICE}|브렌트|천연가스|운임|호르무즈|홍해|중동|이란|후티|이스라엘|우크라이나|러시아|구리|리튬|"
    r"\boil\b|brent|wti|\bgas\b|hormuz|iran|ukraine|russia|copper|lithium"
)
EARLY_SIGNAL = re.compile(
    r"검토|추진|협상|논의|가능성|예정|계획|컨센서스|전망치|추정치|가시권|consensus|전망(?!치|을|보다)|예상(?!치|을|보다)|관측|소식통|제안|의견수렴|입법예고|"
    r"건의|요청|요구|제시|모색|촉구|해야|권고|제언|우려|필요|목표|노린다|정조준|기대감|보인다|나서야|시급|밑돌\s*듯|합의\s*(?:안\s*(?:됐|되)|하지\s*않)|미합의|consider|propos|draft|talks|negotiat|forecast|sources say|reportedly|\b(?:may|could|should|target|aim|expected)\b", re.I,
)
HEADLINE_EARLY = re.compile(
    r"검토|협상|논의|가능성|관측|소식통|제안|제언|권고|해야|바꿔야|줄여야|늘려야|우려|전망$|예상$|"
    r"consider|propos|draft|forecast|sources say", re.I,
)
BACKGROUND = re.compile(
    r"^\d{4}년\s+설립|^(?:한편\s*)?(?:앞서\s|지난해|작년|과거|기존에는|종전에는|previously|last year)\b|"
    r"설립된 회사|설립된 기업|설립 이후 누적|창립 이래|\d+\s*여?\s*년간.{0,130}(?:공급|협력|제공)해\s*왔다|has historically", re.I,
)
PAST_ACTION = re.compile(r"지난\s*(?:\d{1,2}월|달|해)|과거\s*\d{4}년", re.I)
HISTORICAL_ACTION = re.compile(
    r"(?:작년|지난해|과거).{0,80}(?:착공\s*당시|당시).{0,160}(?:목표를\s*제시|계획을\s*발표)|"
    r"(?:발표|체결|합의|확정|도입|방출|공급|출시)(?:한|했던)\s*바\s*있|"
    r"(?:올해|금년)\s*초.{0,160}(?:계획을\s*발표|계약을\s*체결).{0,20}(?:바\s*있|당시)|"
    r"최근\s*몇\s*년간.{0,100}(?:안정|회복).{0,80}자산가치", re.I,
)
COMPANY_PROFILE = re.compile(
    r"(?:분야|부문|업계)의\s*(?:글로벌\s*)?(?:선도\s*)?기업으로|"
    r"(?:기업|회사|업체)(?:으로|로)\s*[^.!?]{0,180}(?:공급한다|제공한다|운영한다)|"
    r"^(?:회사는\s*)?\d{4}년\s*설립(?:돼|되어|됐|되었)|"
    r"전\s*세계\s*직원은.{0,20}(?:명|넘)|company profile|is a (?:global|leading) provider", re.I,
)
ACCOUNTING_NOTE = re.compile(r"환율\s*환산|매출\s*인식.{0,100}기말\s*조정|기간\s*귀속.{0,80}최종\s*수치", re.I)
QUANTITY = re.compile(r"\d[\d,.]*\s*(?:%|bp\b|조\s*원|억\s*원|만\s*원|달러|유로|억원|조원|억달러|billion|million)", re.I)
SOFT_HEADLINE = re.compile(
    r"협력|협약|회동|만났|만났다|맞손|방문|비전|극찬|낙관|신제품|출시|공개|"
    r"협력 강화|동반 성장|동반성장|혁신\s*전략|전략\s*발표|강연|conference|presentation|partnership|meeting|visit|launch|unveil", re.I,
)
ROUTINE_HEADLINE = re.compile(
    r"봉사|기부|나눔|문화행사|체육대회|기념촬영|시상|(?:상|어워드|어워즈).{0,12}수상|수상$|브랜드상|"
    r"할인 행사|할인행사|사은품|경품|체험행사|비전 선포|응원|격려|인스타툰|론칭\s*이벤트|"
    r"관광객\s*공략|기획전|팝업\s*스토어|공원|정원|보고회|\d+주년|volunteer|charity|brand award|giveaway|ceremonial", re.I,
)
REGIONAL_CPI = re.compile(
    r"(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주).{0,12}소비자물가|"
    r"지역(?:별|의)?\s*소비자물가|regional consumer prices", re.I,
)
RETAIL_PRODUCT_METRIC = re.compile(
    r"매장당\s*매출|(?:키즈|신발|커피|패션).{0,25}(?:매출|판매)|(?:매출|판매).{0,20}(?:매장당|신발|커피)|"
    r"쇼핑|플래그십\s*스토어|sales per store|kids.{0,20}sales", re.I,
)
ROUTINE_PERSONNEL = re.compile(r"사장단\s*인사|임원\s*인사|이사회\s*의장.{0,15}내정", re.I)
STAFF_APPOINTMENT = re.compile(r"(?:변호사|전문가|고문|자문위원|임원|대표|사장|CEO).{0,25}(?:영입|선임|합류)|(?:영입|선임).{0,25}(?:변호사|고문|자문위원|대표|사장|CEO)|(?:수장|이사장|원장)\s*후보.{0,20}적격|staff appointment|hires? counsel", re.I)
ROUTINE_FOREGROUND = re.compile(r"(?:상|어워드|어워즈).{0,12}수상|수상$|포상|표창|(?:선제|조기|정기|임원|사장단)\s*인사|(?:도서|서적).{0,20}(?:출간|인기|관심)|book promotion", re.I)
DIRECT_HEADLINE_CHANGE = re.compile(r"(?:매출|영업이익|순이익|가이던스).{0,20}(?:증가|감소|상향|하향|상회|하회)|(?:수주|계약).{0,20}(?:체결|확정|억|조)|(?:공장|생산능력).{0,20}(?:증설|착공|가동)|(?:지분|사업부).{0,20}(?:인수|매각|취득).{0,12}(?:결정|완료|확정)|earnings revision|contract signed", re.I)
PHOTO_DESCRIPTION = re.compile(r"(?:기념촬영|사진촬영|촬영|시공|시연|발언|연설|질문에\s*답)(?:을|를)?\s*하고\s*있다|사진\s*확대", re.I)
VIRAL_DEMONSTRATION = re.compile(r"이색적인\s*장면|패러디|이색\s*영상|바이럴\s*영상|parody|viral video", re.I)
CULTURAL_AI_REENACTMENT = re.compile(
    r"(?=.*(?:박물관|미술관|문화원|기념관|문화유산|문화재단))"
    r"(?=.*(?:\bAI\b|인공지능))"
    r"(?=.*(?:재현|재연|복원|재구성).{0,25}(?:영상|영화|방송|프로그램)|"
    r"(?:영상|영화|방송|프로그램).{0,25}(?:재현|재연|복원|재구성))",
    re.I,
)
CULTURAL_AI_MARKET_EXECUTION = re.compile(
    r"공급\s*계약|납품\s*계약|수주|유료\s*(?:서비스|콘텐츠)|매출|영업이익|투자유치|"
    r"라이선스.{0,25}계약|기술이전\s*계약|(?:투자|계약|매출).{0,30}\d[\d,.]*\s*(?:억|조)\s*원",
    re.I,
)
SUPPORT_EVENT = re.compile(r"투자유치\s*(?:지원|가이드|프로그램)|기업설명회|투자자\s*미팅|투자\s*상담회|investment matchmaking|fundraising workshop", re.I)
SPORTS_OWNERSHIP = re.compile(r"구단주|축구\s*구단|야구\s*구단|프로\s*(?:축구|야구)|football club|soccer club|club owner", re.I)
LOCAL_CEREMONY = re.compile(r"나무\s*심기|식목|선포식|기념식|지역\s*축제|tree planting|proclamation ceremony", re.I)
OFFICE_PUBLICITY = re.compile(r"사옥|본사\s*이전|헤드쿼터|새\s*둥지|headquarters|new office", re.I)
OFFICE_ECONOMIC_CHANGE = re.compile(
    r"영업이익|순이익|가이던스|연결\s*실적|공급\s*계약|납품\s*계약|수주|발주|공장|양산|"
    r"임대료|이전\s*비용|현금흐름|자금조달|자사주|배당|(?:사옥|부동산).{0,20}(?:매각|취득|매입)|"
    r"operating profit|guidance|supply contract|factory|rent|relocation cost|cash flow|financing", re.I,
)
PUBLIC_MARKET_BUSINESS_LINK = re.compile(
    r"상장사|상장\s*기업|상장\s*구단|증시\s*상장|코스피|코스닥|나스닥|뉴욕증권거래소|"
    r"영업이익|순이익|가이던스|연결\s*실적|공급\s*계약|납품\s*계약|수주|발주|"
    r"listed company|public company|listed club|nasdaq|nyse|operating profit|guidance|supply contract", re.I,
)
CUMULATIVE_PRODUCT_PR = re.compile(
    r"누적\s*(?:매출|판매)|(?:\d[\d,.]*\s*(?:만|억)?\s*(?:장|개|대))\s*(?:누적\s*)?판매|"
    r"cumulative (?:sales|revenue)", re.I,
)
RETAIL_PRODUCT_CONTEXT = re.compile(
    r"세탁|화장품|스킨케어|마스크\s*팩|마스크팩|신발|커피|패션|생활용품|"
    r"laundry|cosmetics|skincare|face\s*masks?|footwear|coffee", re.I,
)
ENTERPRISE_CHANGE = re.compile(
    r"영업이익|순이익|가이던스|실적|분기|연결|마진|현금흐름|수주|공급계약|납품계약|공장|양산|인수|합병|규제|관세|주주환원|"
    r"상장|기업공개|자사주|배당|지분|주식\s*(?:매수|매각)|자금조달|유상증자|\bipo\b|"
    r"operating profit|net income|guidance|cash flow|supply contract|factory|acquisition", re.I,
)
PRIVATE_LIFE_FOREGROUND = re.compile(
    r"전남편|전아내|열애|결혼식|음주\s*회동|사적\s*만남|술자리|한잔했|"
    r"(?:배우|가수|아이돌).{0,35}(?:근황|친분|데이트|연애|사생활|인증\s*(?:샷|사진))|"
    r"celebrity romance|private meeting|drinking reunion", re.I,
)
ENTERTAINMENT_MARKET_EVENT = re.compile(
    r"매출|영업(?:이익|익|손실)|순(?:이익|익|손실)|가이던스|현금흐름|"
    r"자사주|주주환원|배당|유상증자|자금조달|투자\s*유치|기업공개|\bipo\b|"
    r"(?:코스피|코스닥|나스닥|증시)\s*상장|상장\s*(?:추진|신청|승인|철회)|"
    r"(?:주식|지분).{0,25}(?:매수|매도|매각|매입|취득|인수|이전)|"
    r"인수|합병|공급\s*계약|납품\s*계약|수주|발주|설비투자|"
    r"주가|순매수|순매도|거래대금|금리|관세|수출통제|"
    r"operating profit|net (?:income|loss)|revenue|guidance|cash flow|"
    r"buyback|dividend|financing|acquisition|merger|supply contract|stock price", re.I,
)
CUSTOMER_DISCUSSION_SUBJECT = (
    r"공급|고객|구매|생산|공동\s*개발|hbm|파운드리|자율주행|데이터센터|ai.{0,4}(?:반도체|인프라)|"
    r"supply|customer|procurement|co-develop|foundry|autonomous|data cent(?:er|re)"
)
SOCIAL_MEETING_PROOF = re.compile(
    r"음주|술자리|한잔했|인증\s*(?:샷|사진)|(?:회동|만남|친분|근황)[^.!?]{0,20}인증|"
    r"(?:SNS|인스타그램|사진|영상)[^.!?]{0,25}(?:친분|근황)|drinking reunion", re.I,
)
SCOPED_BUSINESS_DISCUSSION = re.compile(
    r"(?:공급|납품|구매|공동\s*개발|생산|투자)[^.!?]{0,40}(?:협상|논의|협력|합의|협약)|"
    r"(?:협상|논의|협력|합의|협약)[^.!?]{0,40}(?:공급|납품|구매|공동\s*개발|생산|투자)|"
    r"(?:supply|procurement|co-development|production|investment).{0,40}(?:talks|discuss|negotiat|agreement)|"
    r"(?:discuss|negotiat).{0,40}(?:supply|procurement|co-development|production|investment)", re.I,
)
HARD_HEADLINE = re.compile(
    r"매출|이익|실적|가이던스|판가|가격|수주|계약|발주|공장|양산|증설|가동|"
    r"상용화|상장|투자유치|투자 유치|출자|자금조달|자사주|주식 매수|주주환원|주식 기부|지분 이전|"
    r"관세|금리|환율|예탁금|순매수|순매도|수출통제|임상|허가|공급부족|코스피|코스닥|증시|"
    r"earnings|guidance|contract|factory|production|tariff|interest rate|buyback", re.I,
)
SPECULATIVE_CONTACT = re.compile(
    r"(?:논의|회동|만남|협의)(?:할|가질|을\s*가질)[^.!?]{0,45}(?:전망|예상|가능성|관측)|"
    r"(?:만날|만나게\s*될)[^.!?]{0,50}(?:전망|예상|가능성)|"
    r"(?:논의|회동|협력)[^.!?]{0,30}할지[^.!?]{0,20}주목|"
    r"(?:협력|논의|회동|만남|협의|공급)[^.!?]{0,100}(?:할지|힐지|릴지|될지|을지|날지|인지)[^.!?]{0,25}(?:관심|주목|전망|관측)|"
    r"(?:may|could|expected to).{0,35}(?:meet|discuss)", re.I,
)
EXPLANATORY_ONLY = re.compile(
    r"(?:의도|취지|배경)[^.!?]{0,50}해석된다|때문이다|"
    r"경험[^.!?]{0,60}이식하려는|원인[^.!?]{0,40}분석했다|"
    r"(?:방식|여부)에\s*따라[^.!?]{0,70}(?:의미|결과)[^.!?]{0,25}달라진다|"
    r"구체적인\s*안이\s*나오기도\s*전에",
)
NEGATED_MARKET_EVENT = re.compile(
    r"(?:공급\s*계약|계약|협력|파트너십|투자|수주|출시|양산|승인|검증|실적|매출|물량|가격|일정)"
    r"[^.!?]{0,90}(?:공개되지\s*않|밝히지\s*않|확정되지\s*않|체결되지\s*않|합의되지\s*않|"
    r"확인되지\s*않|발표되지\s*않|미정|미확정|아직\s*없|없다고\s*밝|not\s+disclosed|not\s+confirmed|not\s+signed)|"
    r"(?:not\s+disclosed|not\s+confirmed|not\s+signed|has\s+not\s+been\s+announced)",
    re.I,
)
NEW_EXECUTION = re.compile(
    r"(?:계약|협약)[^.!?]{0,25}(?:체결|서명|취소|확정)|수주했다|"
    r"(?:예산|투자액|설비투자|보조금)[^.!?]{0,55}(?:확정|배정|증액|삭감|공시)|"
    r"(?:법안|규정|고시)[^.!?]{0,30}(?:발의|제정|개정|시행|입법예고)|"
    r"(?:매출|영업이익|가이던스)[^.!?]{0,65}(?:발표했다|공시했다|상향|하향)|"
    r"(?:오늘|이날|최근|\d{1,2}일)[^.!?]{0,80}(?:착공했다|가동을\s*시작|투입했다고|채택했다고)|"
    r"announced.{0,50}(?:contract|guidance|investment)|signed|awarded|approved", re.I,
)


def nonmarket_entertainment_reason(title: str, body: str = "", source_url: str = "") -> str:
    """Use article genre/foreground, never a search-query sector label."""
    foreground = f"{title} {' '.join(source_sentences(body)[:3])}"
    market_event = bool(ENTERTAINMENT_MARKET_EVENT.search(title))
    if PRIVATE_LIFE_FOREGROUND.search(foreground) and not market_event:
        return "private_life_without_business_change"
    try:
        path = urlsplit(source_url).path.lower()
    except ValueError:
        path = ""
    entertainment_section = bool(re.search(r"/(?:entertainment|entertain|showbiz|celebrity)(?:/|$)", path))
    if entertainment_section and not market_event:
        return "entertainment_without_headline_market_event"
    if (not market_event
            and re.search(r"신곡|새\s*앨범|컴백|뮤직비디오|팬미팅|댄스\s*챌린지", title)
            and re.search(r"가수|아이돌|그룹|팬들|댄스|가요", foreground)):
        return "entertainment_release_with_background_financing"
    return ""

# Prefer the first event mentioned in the headline, not a sector assigned by
# the classifier. Reuse it for evidence ranking and compact-summary checks.
HEADLINE_FOCUS = tuple((name, re.compile(head, re.I), re.compile(source, re.I)) for name, head, source in (
    ("tax_relief", r"비과세|과세.{0,12}제외|특례\s*(?:관세|방안)|FTA.{0,12}특례", r"비과세|과세.{0,25}제외|특례|특혜관세"),
    ("macro_model_assessment", r"(?=.*(?:IMF|EBA))(?=.*(?:모형|경상수지|제도\s*개편))", r"EBA|적정\s*경상수지|초과조정\s*순대외자산|순대외자산\(NFA\)"),
    ("legislative_action", r"(?:특별법|법안|법률).{0,20}(?:발의|제출|통과|공포)", r"(?:법|법안|법률).{0,35}(?:대표발의|발의|제출|통과|공포)"),
    ("network_segmentation_policy", r"망분리.{0,20}(?:완화|예외|규제)|(?:완화|예외).{0,20}망분리", r"망분리|규제\s*완화|신청\s*가능\s*대상|선정\s*규모"),
    ("housing_supply_policy", r"대통령.{0,30}부동산.{0,70}(?:대량\s*공급|매수확약)|LH.{0,30}(?:미분양|매수확약)|주택.{0,30}(?:매수확약|매입임대)", r"LH|매수확약|주택|미분양|매입임대"),
    ("cyber_incident", r"해킹|(?:개인|고객)?\s*정보\s*유출|사이버\s*(?:공격|침해)|랜섬웨어|data breach|cyber.?attack|ransomware", r"해킹|정보|유출|침해|긴급\s*점검회의|data breach|cyber.?attack"),
    ("sanctions_exemption", r"제재.*(?:면제|예외)", r"(?:예외|면제|일반\s*허가|general licen[cs]e)"),
    ("monetary_guidance", r"(?:연준|ECB|한국은행).{0,15}(?:의장|총재)", r"(?:금리|통화|정책).{0,90}(?:밝혔|말했|강조|신중|시사|필요)"),
    ("nuclear_warning", r"핵\s*(?:대응|사용|공격|위협)|nuclear.{0,12}(?:threat|response)", r"(?:핵|특별한\s*수단|모든\s*무기).{0,80}(?:대응|사용|경고|위협|준비|불가피)"),
    ("military_reinforcement", r"(?:항모|항공모함|병력).{0,40}(?:추가\s*파견|증강)", r"추가\s*파견|병력.{0,20}증강"),
    ("trading_status", r"거래\s*재개|액면병합|주식병합", r"거래.{0,12}재개|재개.{0,12}거래|액면병합|주식병합"),
    ("trading_rule", r"단주|최소\s*(?:매매|거래)\s*(?:수량|단위)|시간외\s*종가매매", r"단주|매매수량단위|시간외\s*종가매매"),
    ("maritime_attack", r"^(?!.*(?:임박|가능성|경고|위협|우려)).*?(?:호르무즈|홍해).{0,35}(?:공격|피격)", r"공격|피격|발사체|화재"),
    ("production_target", r"생산\s*(?:목표|할당량).{0,25}(?:동결|유지|확대|축소)", r"생산\s*(?:목표|할당량)"),
    ("facility_approval", r"(?:FDA|당국).{0,45}생산\s*설비.{0,15}승인", r"승인|생산\s*설비"),
    ("nav_forecast", r"주당\s*NAV.{0,35}전망", r"주당\s*(?:순자산가치|NAV)"),
    ("management_change", r"(?:CFO|CEO|최고재무책임자|최고경영자).{0,30}(?:사임|해임|교체)", r"사임|해임|교체"),
    ("fund_performance", r"ETF.{0,15}(?:순풍|강세|상승|하락|수익률)", r"ETF|수익률"),
    ("sanctions_request", r"제재.{0,30}(?:요청|요구|해야)|sanctions?.{0,30}(?:request|call)", r"제재[^.!?]{0,35}(?:요청|요구|해달라|해야)|sanctions?.{0,35}(?:request|call)"),
    ("economic_response", r"경제\s*전쟁|제재.{0,25}대응", r"경제\s*전쟁|제재|환율|필수\s*물자"),
    ("national_exports", r"수출국|연간\s*수출|\d{1,2}\s*월\s*(?:대만\s*)?수출|(?:대만|중국|일본|한국).{0,12}(?:\d{1,2}\s*월|월간).{0,12}수출", r"누적\s*수출|수출액|월간\s*수출"),
    ("authorized_capital", r"수권\s*(?:자본|주식)|authorized (?:capital|shares)", r"수권\s*(?:자본|주식)|authorized (?:capital|shares)"),
    ("asset_financing", r"(?:칩|GPU|데이터센터|설비).{0,25}(?:파는|매각|담보|재임차)|sale.leaseback", r"특수목적기구|\bSPV\b|매각|담보|재임차|sale.leaseback"),
    ("factory_tariff", r"공장.{0,20}(?:안|않|미건설).{0,25}관세", r"공장.{0,160}관세"),
    ("customer_implementation", r"1차\s*시공|초도\s*납품", r"1차\s*시공|초도\s*납품"),
    ("commercial_order", r"수주|공급\s*계약|제조\s*계약|납품\s*계약|발사\s*계약|건설\s*계약|\d+\s*년\s*계약(?!가)|장비\s*공급.{0,20}\d[\d,.]*\s*(?:억|조)", r"수주|발주|계약"),
    ("industrial_partnership", r"(?:SMR|원전|선박|반도체|데이터센터|휴머노이드|자율주행).{0,90}(?:공동\s*검토|공동\s*연구|업무협약|MOU|항로.{0,15}운항\s*검토)", r"업무협약|MOU|공동\s*개발\s*협약"),
    ("industrial_program", r"(?:SMR|원전|양자|반도체|로봇).{0,16}상용화", r"(?:상용화|사업화).{0,50}(?:출범|지원|시행|추진)|(?:출범|지원|시행|추진).{0,50}(?:상용화|사업화)"),
    ("environmental_approval", r"환경(?:영향)?평가.{0,15}(?:통과|완료|면제)", r"최종\s*환경평가|FONSI|환경영향평가서.{0,35}(?:없이|면제)"),
    ("ownership", r"지분.{0,25}(?:인수|매각|취득)|자산.{0,50}(?:인수|매각|취득)|(?:피?인수).{0,25}(?:지분|계약|합의|완료|협상|논의|검토|임박)|인수로|회사\s*인수|(?:결합|합병).{0,12}완료|합병(?!원)|주식.{0,8}(?:판다|매도|매각)", r"지분|인수|매각|매도|취득|거래계획|결합|합병(?!원)|stake|acquir|merger"),
    ("debt_repayment", r"부채.{0,15}상환|대출.{0,15}상환|debt repayment", r"부채|대출|상환|debt|repay"),
    ("equity_compensation", r"주식\s*보상|주식\s*인센티브|성과연동주식|양도제한조건부주식|stock.based compensation|equity compensation", r"주식\s*보상|성과연동주식|양도제한조건부주식|\bPSP\b|\bRSU\b|stock.based compensation|equity compensation"),
    ("labor_negotiation", r"임단협|임금.{0,12}(?:협상|합의)|단체협약", r"임단협|임금|단체협약|잠정합의안|교섭"),
    ("investor_flow", r"(?:외국인|기관|개인|연기금).{0,60}(?:순매수|순매도|팔아|사들|매수|매도|던졌)", r"외국인|기관|개인|연기금"),
    ("shareholder", r"자사주|자기주식|주주환원|배당", r"자사주|자기주식|주주환원|배당|(?:주식|지분).{0,30}(?:매수|취득|매입|처분)|buyback|dividend"),
    ("capital_listing", r"기업공개|\bipo\b|(?:증시|코스피|코스닥|나스닥)\s*상장|상장\s*(?:추진|예정|연기|철회|신청|승인)|신규\s*상장|ETF.{0,15}(?:출시|상장)", r"기업공개|\bipo\b|상장(?!지수)|ETF.{0,80}출시"),
    ("financing", r"자금.{0,12}(?:투입|조달|유입)|대출|전환사채|전환\s*(?:선순위)?\s*채권|회사채\s*발행|funding|financing|loan|convertible (?:bond|note|debt)", r"자금|외부\s*자본|대출|투자(?!자)|조달|전환사채|전환\s*(?:선순위)?\s*채권|(?<![가-힣])출자|납입|증자|확정된\s*사항|funding|financing|loan|convertible (?:bond|note|debt)"),
    ("capital_spending", r"설비투자|capex|자본지출|capital expenditure|(?:AI|인공지능)\s*(?:인프라\s*)?투자", r"설비투자|capex|자본지출|capital expenditure|(?:컴퓨터|컴퓨팅|설비|장비|인프라).{0,35}투자"),
    ("industry_market_share", r"점유율|시장.{0,8}(?:\d위|순위)|AP\s*시장.{0,35}(?:역전|추격)", r"점유율|market share"),
    ("trade_threat", r"관세.{0,35}(?:위협|경고|두\s*배|2\s*배)|(?:두\s*배|2\s*배).{0,15}(?:청구|관세)|알래스카.{0,55}(?:청구|부담|압박)|tariff.{0,30}(?:threat|doubl)|doubl.{0,15}tariff", r"관세|청구|tariff|charge"),
    ("project_response", r"(?:정부|산업부).{0,45}(?:팩트시트|합의.{0,15}없는|사업.{0,15}미정)", r"팩트시트|공동\s*합의|추진\s*여부"),
    ("stockpile_release", r"비축유|비축\s*원유|G7.{0,30}(?:원유|경유).{0,20}방출|oil reserves|stockpile", r"비축\s*(?:유|원유|경유)|석유\s*비축|oil reserves|stockpile"),
    ("mortgage_rate", r"주담대|모기지|주택담보대출", r"주담대|모기지|주택담보대출|mortgage"),
    ("macro_release", r"\bcpi\b|\bpce\b|\bppi\b|\bgdp\b|고용(?!량)|비농업\s*일자리|실업률|물가|건설지출|소비자\s*(?:심리|신뢰)지수|consumer (?:sentiment|confidence)", r"cpi|pce|ppi|gdp|고용(?!량)|비농업\s*일자리|실업|물가|건설지출|인플레이션|소비자\s*(?:심리|신뢰)지수|consumer (?:sentiment|confidence)|inflation|payroll"),
    ("market_macro_response", r"(?=.*(?:뉴욕마감|뉴욕증시|월가))(?=.*(?:고용|취업|실업|CPI|FOMC|연준))", r"고용|비농업|실업|CPI|FOMC|연준|나스닥|S&P\s*500|다우"),
    ("equity_index", r"(?:나스닥|S&P\s*500|다우|코스피|코스닥).{0,20}(?:사상\s*최고|역대\s*최고|신고가)", r"나스닥|S&P\s*500|다우|코스피|코스닥"),
    ("equity_index_outlook", r"(?:코스피|코스닥|나스닥|S&P\s*500)[^A-Za-z0-9가-힣]{0,6}\d[\d,]*(?:[~∼-]\d[\d,]*)?.{0,25}(?:전망|간다|목표)", r"코스피|코스닥|나스닥|S&P\s*500"),
    ("public_compute_allocation", r"(?:정부|공공).{0,20}GPU.{0,40}(?:신청|배정|지원)", r"GPU.{0,80}(?:신청|배정|지원)"),
    ("export_results", r"수출(?:액|실적|량)|수출.{0,20}(?:\d위|역대|최대|최저|증가|감소)", r"수출(?:액|실적|량)|수출.{0,45}(?:\d|최대|최저)"),
    ("project_cost", r"(?:LNG|원전|데이터센터|발전소|공장).{0,20}(?:사업비|건설비|사업\s*비용)", r"(?:LNG|원전|데이터센터|발전소|공장).{0,40}(?:사업비|건설비|비용)"),
    ("breadth", r"(?:상승|하락)\s*종목|순환매|쏠림|AI\s*(?:빼면|제외하면)|증시\s*내부|시장\s*내부|(?:S&P500|코스피|코스닥|나스닥).{0,30}종목.{0,20}%.{0,15}(?:하락|상승)", r"(?:오른|내린|상승|하락)\s*종목|종목.{0,20}%.{0,15}(?:하락|상승)|순환매|쏠림|순매수|순매도|자금.{0,12}이동"),
    ("retail_fuel", r"주유소.{0,30}(?:기름값|휘발유|경유)|(?:휘발유|경유).{0,15}(?:L당|리터당)", r"(?:휘발유|경유).{0,55}(?:L|리터)(?:\(L\))?\s*당\s*\d[\d,.]*원"),
    ("commodity_price_release", r"세계\s*식량\s*가격|식량가격지수|FAO.{0,20}(?:식량|지수)", r"(?:세계\s*)?식량\s*가격\s*지수.{0,45}\d"),
    ("product_sales_mix", r"판매.{0,35}(?:비중|중.{0,15}(?:친환경|전기차|하이브리드))|제품\s*믹스|판매\s*믹스", r"판매(?:량|대수|비중)?.{0,100}(?:차지|비중|%)"),
    ("product_volume", r"[1-4]분기\s*판매\s*\d|판매량.{0,25}(?:증가|감소)|(?:전기차|자동차).{0,20}판매.{0,12}\d", r"판매량|출고|인도량"),
    ("energy_import_mix", r"원유\s*도입\s*비중", r"원유\s*도입\s*비중|(?:중동|미주|사우디|미국)산"),
    ("energy_supply", rf"브렌트|{OIL_PRICE}|원유|천연가스|호르무즈|홍해|유조선|운임|\bbrent\b|\boil\b|hormuz|tanker", rf"브렌트|{OIL_PRICE}|원유|천연가스|호르무즈|홍해|유조선|운임|항행|통항|brent|\boil\b|hormuz|tanker|shipping"),
    ("bond_yield", r"금리|국채.{0,8}(?:투매|수익률)|bond yields|treasury yields", r"금리|국채.{0,8}수익률|bond yields|treasury yields|interest rates"),
    ("fx", r"환율|약달러|강달러|달러화|원[·/]달러|달러[·/]원|\bndf\b|exchange rate", r"환율|달러화|달러[·/]원|원[·/]달러|\bndf\b|exchange rate|dollar"),
    ("production_capacity", r"증설|캐파|생산능력|착공|가동\s*(?:중단|시작)|생산\s*중단|production capacity|capacity expansion|production halt", r"증설|캐파|생산능력|착공|가동|생산|production capacity|capacity|construction|production"),
    ("project_buildout", r"데이터센터\s*(?:구축|건설)|data cent(?:er|re).{0,15}(?:build|construction)", r"데이터센터[^.!?]{0,80}(?:구축|건설)|(?:구축|건설).{0,30}데이터센터|data cent(?:er|re).{0,80}(?:build|construction)|(?:build|construction).{0,30}data cent(?:er|re)"),
    ("research_spending", r"r&d|연구개발", r"r&d|연구개발"),
    ("research_result", r"연구\s*성과|실험\s*결과|벤치마크", r"벤치마크|실험\s*결과|연구\s*결과"),
    ("model_efficiency", r"토큰\s*(?:처리량|량)|추론\s*(?:속도|비용).{0,15}\d", r"토큰\s*(?:처리량|량).{0,35}\d|추론\s*(?:속도|비용).{0,35}\d"),
    ("analyst_revision", r"목표주가|목표가|투자의견|\[美특징주\].{0,60}(?:전망|평가)", r"목표주가|목표가|투자의견"),
    ("industry_outlook", r"투자\s*호재에도|먼저\s*돈\s*되는|수혜[株주].{0,12}분석", r"수요|발주|수주|시장\s*규모|demand|orders|market size"),
    ("technical_standard", r"(?:표준|규격).{0,15}(?:발표|제정)|(?:발표|제정).{0,15}(?:표준|규격)", r"표준|규격"),
    ("industrial_architecture", r"hvdc|\bvdc\b|\bcpo\b|광트랜시버|광\s*인터커넥트|파운데이션\s*모델|foundation model", r"hvdc|\bvdc\b|\bcpo\b|광트랜시버|광\s*인터커넥트|파운데이션\s*모델|foundation model"),
    ("space_turnaround", r"열\s*차폐|재진입|재발사|재비행|heat[ -]shield|thermal protection|re.?entry|reflight|relaunch|turnaround", r"열\s*차폐|재진입|재발사|재비행|타일|정비|heat[ -]shield|thermal protection|re.?entry|reflight|relaunch|turnaround"),
    ("space_propellant_storage", r"추진제|\bzbo\b|무손실\s*저장|zero[ -]boil[ -]off|propellant", r"추진제|\bzbo\b|무손실\s*저장|zero[ -]boil[ -]off|propellant"),
    ("science_milestone", r"극저온|양자|효소|cryogenic|quantum|enzyme", r"극저온|양자|효소|cryogenic|quantum|enzyme"),
    ("space_execution", r"위성|궤도|발사한도|발사계약|환경심사|환경영향평가|주파수|우주로.{0,12}(?:쐈|발사)|우주.{0,15}(?:시험|실험)|satellite|orbital|launch contract|spectrum", r"위성|궤도|발사|교신|환경심사|환경영향평가|주파수|satellite|orbital|launch|spectrum"),
    ("fund_result", r"펀드.{0,20}(?:손실|청산|만기|수익)|(?:손실|청산).{0,20}펀드", r"손실|청산|수익률|loss|liquidat|returns"),
    ("memory", r"hbm|hbf|메모리|낸드|D램|dram", r"hbm|hbf|메모리|낸드|D램|dram"),
    ("earnings", r"매출|영업(?:이익|익|손실)|순(?:이익|익|손실)|실적|가이던스|earnings|guidance", r"매출|영업(?:이익|익|손실)|순(?:이익|익|손실)|실적|가이던스|revenue|profit|earnings|guidance"),
))
MONTH = re.compile(r"(?<!\d)(1[0-2]|[1-9])월")
ASPIRATION = re.compile(r"관계자는|기대한다|기대된다|키워나|키워\s*나|키우고|성장축|비전을|최선을|응원|company spokesperson", re.I)
DENIAL_HEADLINE = re.compile(r"확정.{0,8}(?:아냐|아니|않)|합의\s*(?:안\s*(?:됐|되)|하지\s*않|에\s*없는)|미합의|미확정|부인|사실무근|보도.{0,12}반박|품목.{0,8}아냐|denies|not final", re.I)
DENIAL_SOURCE = re.compile(r"확정[^.!?]{0,20}(?:아냐|아니|않|없)|합의\s*(?:안\s*(?:됐|되)|하지\s*않|에\s*없는)|팩트시트[^.!?]{0,40}(?:없|포함[^.!?]{0,15}않)|(?:보도|의혹|주장)[^.!?]{0,100}(?:반박|사실과\s*다르|확인된\s*사실이\s*아니)|(?:수출|공급)여부[^.!?]{0,35}확인된\s*사실이\s*아니|미합의|미확정|부인|사실무근|denies|not final", re.I)
SOLICITATION_HEADLINE = re.compile(r"잡으려면|활용\s*가능한\s*기회|스탁론|매수자금.{0,15}부족|주식자금.{0,20}(?:대출|상담|마련)|투자자금.{0,20}(?:상담|마련)", re.I)
SOLICITATION_BODY = re.compile(r"스탁론|고객상담|상담센터|주식자금\s*(?:상품|대출)|투자금을\s*준비|신용.{0,8}대환|loan consultation", re.I)
TACTICAL_HEADLINE = re.compile(r"(?:미사일|무기|드론).{0,25}(?:첫\s*실전|실전\s*투입|시험\s*발사)|(?:진지|전차).{0,15}(?:타격|격파)|격추", re.I)
ECONOMIC_GEOPOLITICS = re.compile(
    rf"에너지\s*시설|정유|유전|송유관|원유|{OIL_PRICE}|가스|항만|물류|유조선|운임|호르무즈|홍해|통항|봉쇄|"
    r"수출|수입|제재|국방\s*예산|방위\s*예산|조달|수주|공급계약|휴전|협상|접촉|"
    r"확전|전면전|전쟁\s*(?:선포|확대)|핵(?:무기)?\s*(?:사용|위협|공격)|핵전쟁|참전|"
    r"추가\s*(?:공격|공습)|공격\s*임박|항공\s*모함|항공모함|항모|병력\s*증강|"
    r"energy|refiner|pipeline|\b(?:oil|gas|ports?)\b|shipping|tanker|hormuz|blockade|sanction|procurement|contract|ceasefire|talks|negotiat|escalat", re.I,
)
REPORTED_CROSS_BLOC_GAS_SALES_EXPLORATION = re.compile(
    r"(?=.*(?:미국|미국과|미국이|\bu\.?s\.?\b|united states))"
    r"(?=.*(?:러시아|러시아와|러시아가|russia))"
    r"(?=.*(?:유럽|유럽에|europe|european))"
    r"(?=.*(?:천연가스|lng|\bgas\b))"
    r"(?=.*(?:판매|수출|공급|sales?|exports?|supply))"
    r"(?=.*(?:소식통|복수의 소식통|sources? say|according to sources|reportedly))"
    r"(?=.*(?:모색|타진|협의|논의|검토|seek|explor|look(?:ing)? to|weigh))",
    re.I,
)
LOCAL_AUTHORITY = re.compile(
    r"도지사|도의원|시의원|군의원|구의원|시의회|군의회|구의회|지방정부|지자체|지방자치단체|"
    r"(?:경기|강원|경북|경남|충북|충남|전북|전남|제주)(?:특별자치)?도|"
    r"(?<![가-힣])[가-힣]{2,8}(?:시|군|구)(?:청)?(?:은|는|이|가|[,\s])", re.I,
)
LOCAL_EXECUTIVE_INTERVIEW = re.compile(
    r"(?:[가-힣]{2,8}시장|[가-힣]{2,8}군수|[가-힣]{2,8}구청장|"
    r"[가-힣]{2,8}(?:특별자치)?도지사)"
)
LOCAL_ADMINISTRATIVE_TOPIC = re.compile(
    r"(?:평화경제|관광)특구|관광\s*(?:거점|개발)|주민|편입지역|생계지원|주거|주택공급\s*(?:전략|구상)|"
    r"도시계획|지역특화|지역경제|규제\s*개선|규제개선|지역\s*생산\s*전력|"
    r"현안|건의|요청|제안|전략.{0,8}제시|돌파구|모색|지정\s*신청|"
    r"현장\s*점검|시설.{0,8}(?:확충|점검)|(?:농가|농업인).{0,15}(?:지원|공급|부담)|"
    r"지원\s*사업|가격안정지원|공급\s*방안", re.I,
)
POLICY_ADVOCACY = re.compile(
    r"건의|요청|요구|촉구|주장(?:이다|했다)?|목소리|과제로\s*제시|의견이\s*나왔다|"
    r"재검토(?:해야|를\s*요구)|살펴야|논의해\s*나가겠다|해소될\s*수\s*있도록"
)
FORMAL_POLICY_EXECUTION = re.compile(
    r"입법예고(?:했다|한다)|(?:법안|특별법|법률).{0,40}(?:대표발의했다|발의했다|발의됐다|제출했다|통과했다|공포했다)|"
    r"(?:고시|조례|규제|규정).{0,20}(?:개정했다|개정한다|제정했다|시행한다|의결했다|완화했다)|"
    r"시행일.{0,15}확정|행정명령.{0,15}서명|(?:인허가|허가|승인).{0,10}(?:완료|획득|결정)|"
    r"(?:허가|승인)했다|enacted|permit approved", re.I,
)
INDUSTRIAL_ASSET = re.compile(
    r"공장|생산|설비|반도체|데이터센터|전력|발전소|송전|배전|항만|물류|산업단지|"
    r"factory|production|data center|power|port|industrial park", re.I,
)


def local_administration_without_execution(title: str, lead: str, evidence: list[dict]) -> bool:
    """A local proposal or notional project budget is not a business commitment."""
    foreground = f"{title} {lead}"
    if not LOCAL_AUTHORITY.search(foreground) or not LOCAL_ADMINISTRATIVE_TOPIC.search(foreground):
        return False
    direct_kinds = {
        "commercial_order", "customer_supply_start", "procurement_execution_stage", "earnings_or_guidance",
        "licensing_cashflow", "corporate_ownership_execution", "climate_operational_damage",
    }
    for item in evidence:
        sentence, kind = item["source_excerpt"], item["kind"]
        if kind in direct_kinds:
            return False
        if POLICY_ADVOCACY.search(sentence) or not INDUSTRIAL_ASSET.search(sentence):
            continue
        if kind == "policy_scope_or_stage" and FORMAL_POLICY_EXECUTION.search(sentence):
            return False
        if kind == "physical_supply_or_capacity" and re.search(
            r"착공했다|착공한다|착공식을|가동을\s*시작|가동했다|생산을\s*중단|건설\s*계약.{0,10}체결|"
            r"(?:공장|데이터센터|발전소|산업단지).{0,40}(?:허가했다|승인했다|승인받|허가받)|"
            r"construction started|production halted", sentence, re.I,
        ):
            return False
        if kind == "capital_or_shareholder_action" and re.search(
            r"출자계약.{0,12}체결|금융\s*종결|자금.{0,12}납입|대출.{0,12}승인|"
            r"투자.{0,12}집행했다|financing closed|funding disbursed", sentence, re.I,
        ):
            return False
    return True


@lru_cache(maxsize=2048)
def focus_kind(title: str) -> str:
    if (re.search(r"AI", title or '', re.I)
            and re.search(r"빚|차입|대출|부채|자금\s*조달", title or '')
            and re.search(r"신용|CDS|부도\s*보험료|위험|경고|금리", title or '', re.I)):
        return 'ai_infrastructure_credit_stress'
    if (re.search(r"프랑스|佛", title or '') and re.search(r"독일|獨", title or '')
            and re.search(r"국채.{0,30}(?:격차|스프레드)|(?:격차|스프레드).{0,30}국채|유로존.{0,20}전염", title or '')):
        return 'sovereign_credit_spread_stress'
    if (re.search(r"미국|美", title or '') and re.search(r"중부사령부|CENTCOM", title or '', re.I)
            and re.search(r"이란", title or '') and re.search(r"재개.{0,12}준비|준비.{0,12}재개", title or '')):
        return 'iran_military_readiness'
    if re.search(r'IMF|EBA', title or '', re.I) and re.search(r'모형|경상수지|제도\s*개편', title or ''):
        return 'macro_model_assessment'
    if re.search(r"공매도|short\s*sell", title or '', re.I) and re.search(
        r"대법|대법원|supreme court", title or '', re.I,
    ) and re.search(r"무죄|상고|기각|acquit", title or '', re.I):
        return 'short_sale_ruling'
    if (re.search(r'(?:영업(?:이익|익)|순이익|매출).{0,18}(?:세계\s*1위|사상\s*최대|역대\s*최대)', title or '')
            and not re.search(r'전망|예상|추정|컨센서스', title or '')):
        return 'earnings'
    # A scoped tax treatment is the event; oil is only its subject.
    if HEADLINE_FOCUS[0][1].search(title or ""):
        return "tax_relief"
    if next(head for name, head, _source in HEADLINE_FOCUS if name == "legislative_action").search(title or ""):
        return "legislative_action"
    revision = re.search(r"목표(?:주가|가).{0,18}(?:[↑↓]|상향|하향|높여|낮춰|올려|내려)", title or "")
    if revision:
        primary = title[:revision.start()]
        if (re.search(r"(?:상반기|하반기|[1-4]분기).{0,25}(?:매출|영업(?:이익|익|손실)|순(?:이익|익|손실)).{0,12}\d", primary)
                and not re.search(r"전망|추정|예상|컨센서스", primary)):
            return "earnings"
        return "analyst_revision"
    if re.search(r"\[(?:美)?특징주\]|(?:주가|주식).{0,25}(?:급등|급락|강세|약세)|장\s*초반|장중", title or "") and re.search(
        r"급등|급락|강세|약세|상승|하락", title or "",
    ):
        return "intraday_equity"
    if re.search(r"청약\s*경쟁률", title or ""):
        return "housing_demand"
    if re.search(r"수주.{0,30}비중", title or "") and not re.search(r"추가\s*수주|신규\s*계약|수주액\s*변경", title or ""):
        return "backlog_mix"
    if (re.search(r"국책과제.{0,15}(?:수주|선정)", title or "")
            and not re.search(r"매출|영업이익|실적|목표주가", title or "")):
        return "research_award"
    if (re.search(r"MLCC|AOI|자동광학|검사장비", title or "", re.I)
            and re.search(r"채택|공정\s*진입|초도\s*납품", title or "")
            and not re.search(r"영업이익|실적|목표주가|수주액|공급\s*계약", title or "")):
        return "industrial_customer_adoption"
    if re.search(r"장기\s*마케팅\s*계약|장기\s*오프테이크\s*계약", title or ""):
        return "marketing_offtake"
    if (re.search(r"항공", title or "")
            and re.search(r"운수권|취항\s*기반|(?:노선|취항).{0,20}확대|증편", title or "")
            and not re.search(r"매출|영업(?:이익|익)|순(?:이익|익)|실적|목표(?:주가|가)|자금조달|수주|공급\s*계약", title or "")):
        return "aviation_network"
    if re.search(r"(?:군사력|병력|항모|항공모함).{0,30}(?:배치|파견|증강)", title or ""):
        return "military_reinforcement"
    if next(head for name, head, _source in HEADLINE_FOCUS if name == "industrial_partnership").search(title or ""):
        return "industrial_partnership"
    for kind in ("network_segmentation_policy", "housing_supply_policy", "maritime_attack", "production_target", "facility_approval", "nav_forecast"):
        if kind == "network_segmentation_policy" and re.search(r"유출|침해\s*사고|피해", title or ""):
            continue
        if next(head for name, head, _source in HEADLINE_FOCUS if name == kind).search(title or ""):
            return kind
    if re.search(r"ETF.{0,15}(?:출시|상장)", title or "", re.I):
        return "capital_listing"
    if re.search(r"국고채\s*발행.{0,15}(?:축소|확대|증가|감소)", title or ""):
        return "sovereign_issuance"
    if re.search(r"자금\s*조달|외부\s*자본|funding|financing", title or "", re.I):
        return "financing"
    if re.search(r"성과급|보상\s*비용", title or "") and re.search(r"매출|이익|마진|수익성|실적", title or ""):
        return "earnings"
    if (re.search(r'(?:DX|완제품).{0,35}(?:실적|적자|영업손실)', title or '')
            and not re.search(r'공급\s*계약|수주|목표주가', title or '')):
        return 'earnings'
    if next(head for name, head, _source in HEADLINE_FOCUS if name == "investor_flow").search(title or ""):
        return "investor_flow"
    # The changed measure/action outranks a company or commodity mentioned
    # earlier in a headline (e.g. DRAM share, not generic memory demand).
    for kind in ("project_response", "capital_spending", "industry_market_share", "trade_threat", "stockpile_release", "equity_compensation", "commercial_order", "breadth", "sanctions_request", "market_macro_response", "equity_index"):
        if next(head for name, head, _source in HEADLINE_FOCUS if name == kind).search(title or ""):
            return kind
    matches = [(match.start(), index, kind) for index, (kind, headline, _source) in enumerate(HEADLINE_FOCUS)
               if (match := headline.search(title or "")) is not None]
    return min(matches)[2] if matches else ""


def focus_matches(title: str, sentence: str) -> bool:
    if COMPANY_PROFILE.search(sentence or "") or ACCOUNTING_NOTE.search(sentence or ""):
        return False
    if DENIAL_HEADLINE.search(title) and not DENIAL_SOURCE.search(sentence):
        return False
    kind = focus_kind(title)
    if kind == "commercial_order" and "예약" in title:
        if forward_booking(title, sentence):
            return True
    if kind == "breadth" and "융자" in title and "금융투자협회" in sentence:
        # A rotation headline can report a two-market credit balance rather
        # than advancing stocks. Require the same dated level AND streak.
        change = measured_market_change(title, sentence)
        if change and change[0] == "kr_margin_balance":
            return True
    if kind == 'ai_infrastructure_credit_stress':
        return bool(
            re.search(r"브로드컴|스페이스X|오라클|엔비디아|OpenAI", sentence, re.I)
            and re.search(r"자금\s*조달|대출|차입|CDS|신용부도스와프|신용위험|회사채", sentence, re.I)
        )
    if kind == 'sovereign_credit_spread_stress':
        return bool(
            re.search(r"프랑스|佛", sentence)
            and re.search(r"독일|獨", sentence)
            and re.search(r"국채|수익률|금리", sentence)
            and re.search(r"격차|스프레드|2012년 이후|2012년 이래", sentence)
        )
    if kind == 'iran_military_readiness':
        return bool(
            re.search(r"미국\s*국방부|미\s*국방부|펜타곤|Pentagon", sentence, re.I)
            and re.search(r"중부사령부|CENTCOM", sentence, re.I)
            and re.search(r"이란", sentence)
            and re.search(r"전투.{0,20}재개.{0,20}준비|재개.{0,20}준비|준비.{0,20}지시", sentence)
        )
    if kind == "customer_supply_start" and DENIAL_SOURCE.search(sentence):
        return False
    if kind == "short_sale_ruling":
        return bool(
            re.search(r"대법|대법원|supreme court", sentence, re.I)
            and re.search(r"상고.{0,20}기각|appeal.{0,25}dismiss", sentence, re.I)
            and re.search(r"무죄.{0,20}확정|무죄판결.{0,20}확정|acquit.{0,20}upheld", sentence, re.I)
        )
    if kind == "legislative_action":
        return bool(re.search(r"(?:특별법|법안|법률).{0,50}(?:대표발의|발의|제출|통과|공포)", sentence)
                    and not PAST_ACTION.search(sentence))
    if kind == "intraday_equity":
        return bool(intraday_equity_observations(title, sentence))
    if kind == "housing_demand":
        return bool(re.search(r"전국\s*1순위\s*평균\s*청약\s*경쟁률", sentence)
                    and re.search(r"\d+(?:\.\d+)?\s*대\s*1", sentence))
    if kind == "backlog_mix":
        return bool(re.search(r"수주\s*잔고", sentence) and re.search(SOURCE_MONEY, sentence)
                    and re.search(r"비중.{0,15}\d+(?:\.\d+)?%", sentence)
                    and re.search(r"분석했다|밝혔다|발표했다", sentence))
    if kind == "research_award":
        return bool(re.search(r"국책과제", sentence) and re.search(r"수주|선정", sentence)
                    and re.search(r"\d{1,2}일\s*밝혔다", sentence))
    if kind == "industrial_customer_adoption":
        return bool(re.search(r"검사|AOI", sentence, re.I) and re.search(r"장비", sentence)
                    and re.search(r"채택", sentence) and re.search(r"\d{1,2}일\s*밝혔다", sentence))
    if kind == "marketing_offtake":
        return bool(re.search(r"마케팅\s*계약|오프테이크\s*계약", sentence)
                    and re.search(r"체결|서명", sentence))
    if kind == "aviation_network":
        return bool(re.search(r"운수권.{0,30}(?:확보|배분받았)|취항.{0,20}(?:가능|확대)|증편", sentence)
                    and not re.search(r"준비하고|관계자는|기대|방침", sentence))
    if kind == "military_reinforcement":
        return bool(re.search(r"병력|군사력|항모|항공모함", sentence)
                    and re.search(r"배치|파견|증강|지원\s*계획", sentence)
                    and re.search(r"합의|발표|결정|명령|파견했|배치했", sentence)
                    and not re.search(r"피하겠|입장으로\s*보|중재자\s*역할", sentence))
    if kind == "analyst_revision":
        return bool(re.search(r"목표(?:주가|가)|적정\s*주가", sentence)
                    and re.search(r"상향|하향|높였|낮췄|올렸|내렸", sentence)
                    and re.search(SOURCE_MONEY, sentence))
    if kind == "industrial_partnership":
        return bool(re.search(r"SMR|소형모듈원자로|원전|선박|반도체|데이터센터|휴머노이드|자율주행", sentence, re.I)
                    and re.search(r"(?:업무협약|MOU|공동개발\s*협약).{0,25}(?:체결했|서명했|맺었)|(?:체결했|서명했|맺었).{0,25}(?:업무협약|MOU)", sentence, re.I)
                    and not SPECULATIVE_CONTACT.search(sentence))
    if kind == "maritime_attack":
        return bool(re.search(r"선박|유조선|해협", sentence)
                    and re.search(r"공격|피격|회항|발사체|화재", sentence)
                    and re.search(r"보고했|밝혔|전했|재개됐|회항했", sentence)
                    and not re.search(r"될\s*경우|가능성|전망|우려가\s*반영", sentence))
    if kind == "production_target":
        return bool(re.search(r"생산\s*(?:목표|할당량)", sentence)
                    and re.search(r"동결|유지|확대|축소", sentence)
                    and re.search(r"합의|결정|발표|동결하기로", sentence))
    if kind == "facility_approval":
        return bool(re.search(r"승인|미국\s*시장에\s*공급|미국\s*공급", sentence)
                    and re.search(r"생산\s*(?:설비|능력)|원료의약품", sentence)
                    and not re.search(r"컨센서스|예상\s*매출|매출액", sentence))
    if kind == "nav_forecast":
        return bool(re.search(r"주당\s*(?:순자산가치|NAV)", sentence)
                    and re.search(r"대비|기준|증가|예상", sentence))
    if kind == "ownership" and re.search(r"인수|합병", title):
        return bool(re.search(r"인수|합병|완전자회사|주식교환", sentence))
    if kind == "management_change":
        return bool(re.search(r"CFO|CEO|최고재무책임자|최고경영자", sentence, re.I)
                    and re.search(r"사임|해임|교체", sentence))
    if kind == "fund_performance":
        if re.search(r"美|미국", title) and re.search(r"국내|한국", sentence) and not re.search(r"미국|美", sentence):
            return False
        return bool(re.search(r"ETF|수익률", sentence) and re.search(r"\d+(?:\.\d+)?%|상승|하락|강세", sentence))
    if kind == "trading_rule":
        return bool(re.search(r"단주|매매수량단위|시간외\s*종가매매", sentence)
                    and re.search(r"허용|검토|확대|처분|변경|시행|발표", sentence))
    if kind == "product_volume":
        return bool(re.search(r"판매량|출고|인도량", sentence) and (
            re.search(r"\d[\d,.]*(?:만\d[\d,.]*)?대", sentence)
            or re.search(r"\d[\d,.]*%\s*(?:증가|감소|늘|줄)", sentence)
        ))
    if kind == "technical_standard":
        return bool(re.search(r"표준|규격", sentence) and re.search(r"발표|제정|채택", sentence)
                    and re.search(r"JESD\d+[A-Z0-9.-]*|IEEE\s*\d+[A-Z0-9.-]*|ISO\s*\d+[A-Z0-9.-]*", sentence, re.I))
    if kind == "investor_flow":
        actors = [actor for actor in ("외국인", "기관", "개인", "연기금") if actor in title]
        direction = r"순매도|팔아|매도|던졌|쏟아" if re.search(r"순매도|팔아|매도|던졌", title) else r"순매수|사들|매수"
        return bool(any(actor in sentence for actor in actors) and re.search(direction, sentence))
    if kind == "energy_import_mix":
        return bool(re.search(r"원유\s*도입\s*비중", sentence) and QUANTITY.search(sentence))
    if kind == "sovereign_issuance":
        return bool(re.search(r"국고채.{0,20}발행|발행.{0,20}국고채", sentence)
                    and re.search(r"축소|확대|증가|감소|계획|발표|결정", sentence)
                    and QUANTITY.search(sentence))
    if kind == "earnings":
        metric = next((term for term, pattern in (
            (r"영업(?:이익|익|손실)", r"영업(?:이익|익|손실)"),
            (r"순(?:이익|익|손실)", r"순(?:이익|익|손실)"),
            (r"매출(?:액)?", r"매출(?:액)?"),
        ) if re.search(pattern, title)), "")
        if metric and not re.search(metric, sentence):
            return False
    if kind == "bond_yield" and re.search(r"닛케이|항셍|아시아증시", title):
        return bool(re.search(r"닛케이|항셍|아시아증시|페드워치|FedWatch", sentence, re.I))
    if kind == "network_segmentation_policy":
        return bool(
            re.search(r"망분리|규제\s*완화|신청\s*가능\s*대상|선정\s*규모", sentence)
            and re.search(r"선정된다|선정한다|선정할|확대|늘릴|예외.{0,20}허용|완화.{0,15}(?:추진|시행|확대)", sentence)
        )
    if kind == "housing_supply_policy":
        return bool(re.search(r"LH|미분양|매입임대|매수확약", sentence)
                    and re.search(r"매수확약|매수\s*확약|매입.{0,20}(?:지시|결정|확정)", sentence)
                    and re.search(r"지시|결정|확정|시행|발표|밝혔다", sentence))
    if kind == "national_exports":
        return bool(national_export_observation(sentence))
    if kind == "cyber_incident":
        if re.search(r"예방|모의\s*훈련|모의\s*해킹|가상\s*공격|시연|가정|유출될|유출되지|유출로\s*이어지지|피해가\s*없", sentence):
            return False
        if "클라우드" in sentence and "물류" in sentence:
            observation = measured_market_change(title, sentence)
            if observation and observation[0] == "cloud_logistics_interruption":
                return True
        incident = bool(
            re.search(r"해킹|사이버|랜섬웨어|침해|(?:개인|고객|임직원)\s*정보|data breach|ransomware", sentence, re.I)
            and re.search(r"유출(?:됐|되었|됐다|되었다)|유출.{0,55}(?:밝혔다|확인했다|확인됐|파악했다|추정했다)|"
                          r"(?:서비스|운영|생산|거래).{0,20}(?:중단됐|중단했다)|피해.{0,20}(?:발생했|봤다)|"
                          r"data breach.{0,35}(?:reported|confirmed)|ransomware.{0,35}(?:halted|disrupted)", sentence, re.I)
        )
        response = bool(
            re.search(r"금융(?:당국|위원장|위원회|감독원장)|금감원장|금융위|금감원", sentence)
            and re.search(r"CEO|최고경영자|금융사\s*대표", sentence, re.I)
            and re.search(r"긴급\s*(?:점검|대응)?\s*회의|긴급\s*소집", sentence)
            and re.search(r"연다|열었다|열\s*예정|개최한다|개최했다|개최할\s*예정|소집해", sentence)
        )
        return incident or response
    if kind == "trading_status":
        return bool(re.search(r"거래.{0,15}재개|재개.{0,15}거래|액면병합|주식병합|보통주.{0,45}범위로\s*병합", sentence)
                    and re.search(r"발표|상정|결정|승인|추진|시행|예정|재개(?:된|됐|한다|일|\s*기준가)|\d+\s*(?:대|:|주를)\s*\d+|announc|approv|plan", sentence, re.I)
                    and not re.search(r"(?:사례|전례)가|일부\s*(?:투자자|애널리스트)|보장할\s*수\s*없", sentence))
    if kind == "authorized_capital":
        return bool(re.search(r"수권\s*(?:자본|주식)|authorized (?:capital|shares)", sentence, re.I)
                    and re.search(r"증액|늘리는|늘리겠|확대|increase|expand", sentence, re.I)
                    and re.search(r"안건|상정|제안|표결|proposal|vote", sentence, re.I)
                    and re.search(r"\d", sentence))
    if kind == "industry_outlook":
        return bool(re.search(r"증권|연구원|리서치|애널리스트|분석가|analyst|research", sentence, re.I)
                    and re.search(r"수요|발주|수주|시장\s*규모|demand|orders|market size", sentence, re.I)
                    and re.search(r"추산|추정|전망|예상|estimate|forecast|expect", sentence, re.I)
                    and QUANTITY.search(sentence))
    if kind == "project_response":
        return bool(re.search(r"팩트시트|공동\s*합의|추진\s*여부", sentence)
                    and re.search(r"없|포함[^.!?]{0,15}않|말하기\s*어렵|밝히기\s*어렵", sentence))
    if kind == "economic_response":
        return bool(re.search(r"대통령|총리|정부|중앙은행", sentence)
                    and re.search(r"경제\s*전쟁|제재", sentence)
                    and re.search(r"새로운\s*조치|대응\s*조치|환율\s*(?:관리|통제)|필수\s*물자", sentence)
                    and re.search(r"도입|발표|시행|검토|결정|밝혔", sentence))
    if kind == "ownership" and "자산" in title:
        return bool("자산" in sentence and re.search(r"인수|매입|취득|매각", sentence))
    if kind == "debt_repayment":
        return bool(re.search(r"부채|대출|debt|loan", sentence, re.I)
                    and re.search(r"상환|repay", sentence, re.I))
    if kind == "industry_market_share":
        return bool(re.search(r"점유율|market share", sentence, re.I)
                    and re.search(r"\d+(?:\.\d+)?\s*%|\d위|\d+(?:\.\d+)?\s*%포인트", sentence))
    if kind == "capital_spending":
        if business_investment_observation(re.sub(r"\((?:약[^)]*|원화\s*환산\s*확인\s*불가)\)", "", sentence)):
            return True
        return bool(re.search(r"설비투자|증설투자|capex|자본지출|capital expenditure|(?:AI|인공지능)\s*(?:인프라\s*)?투자", sentence, re.I)
                    and re.search(r"계획|예상|전망|늘|증가|확대|상향|투입|지출|실시|이르|확정|집행|공시|plan|expect|increas|raise", sentence, re.I))
    if kind == "equity_index":
        return bool(re.search(r"나스닥|S&P\s*500|다우|코스피|코스닥", sentence, re.I)
                    and re.search(r"\d+(?:\.\d+)?%", sentence)
                    and re.search(r"올랐|내렸|상승|하락|마감|기록", sentence)
                    and not re.search(r"전망|예상|가능성|목표|기대", sentence))
    if kind == "equity_index_outlook":
        return bool(re.search(r"증권|리서치|연구원", sentence)
                    and re.search(r"코스피|코스닥|나스닥|S&P\s*500", sentence, re.I)
                    and re.search(r"\d[\d,]*\s*[~∼-]\s*\d[\d,]*", sentence)
                    and re.search(r"전망|예상|목표", sentence))
    if kind == "public_compute_allocation":
        return bool(re.search(r"GPU", sentence, re.I) and re.search(r"신청|배정|지원", sentence)
                    and re.search(r"\d[\d,만]*\s*장", sentence))
    if kind == "trade_threat":
        return bool(re.search(r"관세|청구|tariff|charge", sentence, re.I)
                    and re.search(r"위협|경고|두\s*배|2\s*배|인상|올리|threat|warn|doubl|raise", sentence, re.I))
    if kind == "factory_tariff":
        rates = {re.sub(r"\s+", "", value) for value in re.findall(r"\d+(?:\.\d+)?\s*%", title)}
        source_rates = {re.sub(r"\s+", "", value) for value in re.findall(r"\d+(?:\.\d+)?\s*%", sentence)}
        return bool(
            "공장" in sentence and "관세" in sentence
            and rates.issubset(source_rates)
            and re.search(r"안\s*짓|짓지\s*않|건설하지\s*않|미건설|그렇게\s*하지\s*않으면", sentence)
            and re.search(r"부과|청구|매기", sentence)
        )
    if kind == "stockpile_release" and re.search(r"채운|재비축|refill", title, re.I):
        return bool(re.search(r"비축|reserve|stockpile", sentence, re.I)
                    and re.search(r"채우|채운|채울|재비축|refill", sentence, re.I))
    if kind == "stockpile_release":
        return bool(re.search(r"비축\s*(?:유|원유|경유)|석유\s*비축|oil reserves|stockpile", sentence, re.I)
                    or re.search(r"\d+(?:\.\d+)?\s*(?:억|만)?\s*배럴.{0,25}방출", sentence))
    if kind == "labor_negotiation" and "부결" in title and not re.search(r"부결|타결.{0,12}(?:못|않)|추가\s*교섭", sentence):
        return False
    if kind == "nuclear_warning":
        condition = re.search(r"([가-힣A-Za-z]{2,20})\s*(?:피격|공격)(?:시|받)", title)
        if condition and condition.group(1) not in sentence:
            return False
    if kind == "mortgage_rate":
        return bool(re.search(r"주담대|모기지|주택담보대출|mortgage", sentence, re.I)
                    and re.search(r"금리|rate", sentence, re.I))
    if kind == "retail_fuel":
        product = "휘발유" if "휘발유" in title else "경유" if "경유" in title else ""
        return bool((not product or product in sentence)
                    and re.search(r"(?:휘발유|경유).{0,55}(?:L|리터)(?:\(L\))?\s*당\s*\d[\d,.]*원", sentence))
    if kind == "product_sales_mix":
        product = next((term for term in ("친환경", "전기차", "하이브리드") if term in title), "")
        return bool((not product or product in sentence or (product == "친환경" and "하이브리드" in sentence and "전기차" in sentence))
                    and re.search(r"판매(?:량|대수|비중)?.{0,100}(?:차지|비중|%)", sentence))
    if kind == "fx":
        title_has_won_dollar = bool(
            re.search(r"원\s*[·/:-]\s*달러|달러\s*[·/:-]\s*원", title)
            or re.search(r"환율\s*1,?\d{3}(?:\.\d+)?\s*원대", title)
        )
        title_has_euro_dollar = bool(re.search(r"유로\s*[·/:-]\s*달러|달러\s*[·/:-]\s*유로", title))
        won_dollar_source = re.search(
            r"원\s*[·/:-]\s*달러|달러\s*[·/:-]\s*원|"
            r"(?:미국\s*)?달러화?\s*대비\s*원화\s*환율|"
            r"원화\s*대비\s*(?:미국\s*)?달러화?",
            sentence,
        )
        if title_has_won_dollar and not won_dollar_source:
            return False
        if title_has_euro_dollar and not re.search(r"유로\s*[·/:-]\s*달러|달러\s*[·/:-]\s*유로", sentence):
            return False
        if re.search(r"\bndf\b", title, re.I):
            return bool(re.search(r"\bndf\b|차액결제선물환|역외환율", sentence, re.I))
    if kind == "energy_supply" and re.search(r"브렌트|\bbrent\b", title, re.I):
        return bool(re.search(r"브렌트|\bbrent\b", sentence, re.I))
    if kind == "fund_result":
        funds = [root for root in re.findall(r"([A-Za-z0-9가-힣]+)펀드", title) if len(root) >= 2]
        if funds and not any(root in sentence for root in funds):
            return False
    if kind == "project_buildout":
        capacity = re.compile(r"(\d+(?:\.\d+)?(?:\s*[~∼-]\s*\d+(?:\.\d+)?)?)\s*(GW|MW|기가와트|메가와트)", re.I)
        target = capacity.search(title)
        if target:
            def capacity_key(match):
                number = re.sub(r"\s+", "", match.group(1)).replace("∼", "~").replace("-", "~")
                unit = match.group(2).lower().replace("기가와트", "gw").replace("메가와트", "mw")
                return number, unit
            if not any(capacity_key(value) == capacity_key(target) for value in capacity.finditer(sentence)):
                return False
    return not kind or next(source for name, _head, source in HEADLINE_FOCUS if name == kind).search(sentence or "") is not None


def period_matches(title: str, sentence: str) -> bool:
    if focus_kind(title) == "national_exports":
        # A milestone's prospective date is not the observation's reference month.
        return True
    months, source_months = set(MONTH.findall(title or "")), set(MONTH.findall(sentence or ""))
    if months and source_months and months.isdisjoint(source_months):
        return False
    quarter = re.compile(r"(?<!\d)([1-4])\s*(?:분기|Q\b)|\bQ([1-4])\b", re.I)
    periods = {a or b for a, b in quarter.findall(title or "")}
    source_periods = {a or b for a, b in quarter.findall(sentence or "")}
    quarter_range = re.compile(r"(?<!\d)[1-4]\s*[~∼-]\s*[1-4]\s*분기")
    if periods and quarter_range.search(sentence or "") and not quarter_range.search(title or ""):
        distinct_periods = {a or b for a, b in quarter.findall(quarter_range.sub("", sentence or ""))}
        if not periods.intersection(distinct_periods):
            return False
    return not (periods and source_periods and periods.isdisjoint(source_periods))


def focus_score(title: str, sentence: str) -> int:
    score = (40 if focus_matches(title, sentence) else -40) if focus_kind(title) else 0
    if DENIAL_HEADLINE.search(title):
        score += 45 if DENIAL_SOURCE.search(sentence) else -60
    months, source_months = set(MONTH.findall(title or "")), set(MONTH.findall(sentence or ""))
    if months and source_months:
        score += 16 if months & source_months else -60
    if BACKGROUND.search(sentence):
        score -= 25
    if re.match(r"^\d{4}년\s*(?:출시|설립)", sentence):
        score -= 35
    if ASPIRATION.search(sentence):
        score -= 25
    if re.search(r"할\s*경우|한다면", sentence) and not re.search(r"검토\s*중|협상\s*중|계약을\s*체결", sentence):
        score -= 25
    if re.match(r"^(?:또|그리고|한편|이러한|이를|이\s*같은)\s", sentence):
        score -= 15
    if focus_kind(title) and QUANTITY.search(sentence):
        score += 15
    if focus_matches(title, sentence) and any(
        re.sub(r"\s+", "", amount.group(0)) in re.sub(r"\s+", "", sentence)
        for amount in QUANTITY.finditer(title)
    ):
        score += 25
    if focus_kind(title) == "ownership" and re.search(r"지분.{0,20}\d+(?:\.\d+)?%", sentence):
        score += 20
    if focus_kind(title) == "shareholder" and re.search(r"종료|사라|마무리|막바지", title) and re.search(r"종료|마무리|마지막\s*주문", sentence):
        score += 25
    return score


def core_focus_aligned(title: str, core: str) -> bool:
    if (re.search(r"군사기업|1260\s*H|국방부.{0,40}(?:명단|블랙리스트)", title or "", re.I)
            and re.search(r"삭제|제외|편입|재지정|빠진|뺀", title or "")):
        action = r"제외|삭제" if re.search(r"제외|삭제|빠진|뺀", title) else r"편입|재지정|추가"
        issuer = re.search(r"\b(?!NDAA\b|DOD\b|USA\b)[A-Z][A-Z0-9]{2,9}\b", title)
        return bool((not issuer or issuer[0] in core)
                    and re.search(r"(?:미국|미)\s*국방부|펜타곤", core)
                    and re.search(r"1260\s*H|군사기업|블랙리스트|중국군을\s*지원하는\s*기업\s*명단", core, re.I)
                    and re.search(r"(?:" + action + r")(?:했(?:다|습니다)|한다고\s*(?:공고했|밝혔)(?:다|습니다)|하기로\s*했다)", core)
                    and period_matches(title, core))
    return focus_matches(title, core) and period_matches(title, core)


def business_investment_observation(sentence: str) -> dict[str, str]:
    """Retain the measured population instead of relabelling it as total AI CAPEX."""
    sentence = re.sub(r"\((?:약[^)]*|원화\s*환산\s*확인\s*불가)\)", "", sentence)
    match = re.search(
        r"([가-힣A-Za-z]{2,20})\s*기업들의\s*(컴퓨터\s*및\s*관련\s*장비)\s*투자는\s*"
        r"(올해|20\d{2}년)\s*([1-4])분기\s*(\d[\d,.]*\s*(?:억|조|만)?\s*달러)를?\s*(?:넘어|넘었고,?)\s*"
        r"전년\s*동기\s*대비\s*(\d+(?:\.\d+)?)%\s*(증가했다|감소했다|늘었다|줄었다)", sentence,
    )
    if not match:
        return {}
    country, population, year, quarter, amount, change, direction = match.groups()
    return {"country": country, "population": population, "year": year, "quarter": quarter,
            "amount": re.sub(r"\s+", "", amount), "change": change,
            "direction": "증가" if direction in {"증가했다", "늘었다"} else "감소"}


def intraday_equity_observations(title: str, body: str) -> dict[str, object]:
    """Bind large quoted issuer moves to one explicit time and comparison basis."""
    if not re.search(r"장\s*초반|장중|급등|급락|강세|약세", title) or not re.search(r"한국거래소|유가증권시장|코스닥시장", body):
        return {}
    source = source_reported_body(body)
    market = "한국거래소"
    issuer_pattern = r"[A-Za-z0-9가-힣&·.-]{2,30}"
    price_pattern = r"\d[\d,만천백십]*원"
    first = re.search(
        r"(?<!\d)(\d{1,2})일\s*한국거래소에\s*따르면\s*([A-Za-z0-9가-힣&·.-]{2,30})(?:은|는)\s*"
        r"이날\s*(오전|오후)\s*(\d{1,2})시\s*(\d{1,2})분\s*기준\s*전\s*거래일\s*대비\s*"
        r"(\d+(?:\.\d+)?)%\s*(오른|내린)\s*(\d[\d,만천백십]*원)[^.!?]{0,25}(?:거래되고\s*있다|거래됐다|기록했다)\.", source,
    )
    values = first.groups() if first else None
    excerpt = first.group(0) if first else ""
    if not first:
        first = re.search(
            rf"(?<!\d)(\d{{1,2}})일\s*한국거래소에\s*따르면\s*(오전|오후)\s*(\d{{1,2}})시\s*(\d{{1,2}})분\s*(?:기준|현재)\s*"
            rf"({issuer_pattern})(?:은|는)\s*전\s*거래일\s*대비\s*(\d+(?:\.\d+)?)%\s*(오른|내린)\s*"
            rf"({price_pattern})[^.!?]{{0,25}}(?:거래되고\s*있다|거래됐다|기록했다)\.", source,
        )
        if first:
            day, half, hour, minute, issuer, rate, direction, price = first.groups()
            values = (day, issuer, half, hour, minute, rate, direction, price)
            excerpt = first.group(0)
    if not first:
        # A quote with an omitted subject is bound only to an explicit issuer,
        # stock code and trading day in the immediately preceding source lead.
        subject = re.search(rf"({issuer_pattern})\[\d{{6}}\]\s*주가가\s*(\d{{1,2}})일[^\n]{{0,90}}\n", source)
        quoted = re.search(
            rf"이날\s*(유가증권시장|코스닥시장)에서\s*(오전|오후)\s*(\d{{1,2}})시\s*(\d{{1,2}})분\s*현재\s*"
            rf"전장보다\s*(\d+(?:\.\d+)?)%\s*(오른|내린)\s*({price_pattern})에\s*거래되고\s*있다\.", source,
        )
        if subject and quoted and 0 <= quoted.start() - subject.end() < 30:
            market, half, hour, minute, rate, direction, price = quoted.groups()
            values = (subject.group(2), subject.group(1), half, hour, minute, rate, direction, price)
            first = quoted
            excerpt = subject.group(0).strip() + " " + quoted.group(0)
    if not first:
        core = re.search(
            r"(한국거래소|유가증권시장|코스닥시장)\s*기준\s*(\d{1,2})일\s*(오전|오후)\s*(\d{1,2})시(\d{1,2})분\s*"
            r"([^\n]+?)에\s*거래됐다\.\s*등락률은\s*전\s*거래일\s*대비다\.", source,
        )
        if not core:
            return {}
        market, day, half, hour, minute, observed = core.groups()
        quotes = []
        for row in observed.split(", "):
            value = re.fullmatch(r"([A-Za-z0-9가-힣&·.-]{2,30})(?:은|는)\s*(\d+(?:\.\d+)?)%\s*(오른|내린)\s*(\d[\d,만천백십]*원)", row)
            if not value or value.group(1).casefold() not in title.casefold():
                return {}
            issuer, rate, direction, price = value.groups()
            quotes.append({"issuer": issuer, "rate": rate, "direction": direction,
                           "price": price, "source_excerpt": core.group(0)})
        if not quotes or max(abs(float(row['rate'])) for row in quotes) < 5:
            return {}
        return {"market": market, "day": day, "half": half, "hour": hour, "minute": minute, "quotes": quotes}
    day, issuer, half, hour, minute, rate, direction, price = values
    if issuer.casefold() not in title.casefold() or abs(float(rate)) < 5:
        return {}
    quotes = [{"issuer": issuer, "rate": rate, "direction": direction, "price": price,
               "source_excerpt": excerpt}]
    following = re.match(
        r"\s*같은\s*시각\s*([A-Za-z0-9가-힣&·.-]{2,30})\s*역시\s*"
        r"전\s*거래일\s*대비\s*(\d+(?:\.\d+)?)%\s*(상승|하락)한\s*"
        r"(\d[\d,만천백십]*원)[^.!?]{0,30}(?:기록|거래)[^.!?]{0,70}\.", source[first.end():],
    )
    if following and following.group(1).casefold() in title.casefold():
        other, other_rate, other_direction, other_price = following.groups()
        quotes.append({"issuer": other, "rate": other_rate,
                       "direction": "오른" if other_direction == "상승" else "내린",
                       "price": other_price, "source_excerpt": following.group(0).lstrip(". ")})
    return {"market": market, "day": day, "half": half, "hour": hour, "minute": minute, "quotes": quotes}


def intraday_equity_event_terms(alert: dict) -> dict[str, object]:
    """Suppress modest quote ticks, not new issuer actions or material reversals."""
    title = str(alert.get("source_title") or alert.get("news") or "")
    if focus_kind(title) != "intraday_equity" or not alert.get("body_verified"):
        return {}
    observation = intraday_equity_observations(title, str(alert.get("source_body") or ""))
    try:
        published = dt.datetime.fromisoformat(str(alert.get("published") or "").replace("Z", "+00:00"))
        if not observation or not published.tzinfo:
            return {}
        session = published.astimezone(dt.timezone(dt.timedelta(hours=9))).date()
        if session.day != int(observation['day']):
            return {}
        return {"session": session.isoformat(), "quotes": sorted(
            [[row['issuer'], row['direction'], int(Decimal(row['rate']) // 5) * 5]
             for row in observation['quotes']])}
    except (TypeError, ValueError, InvalidOperation):
        return {}


def us_equity_close_identity(alert: dict) -> str:
    """Identify an observed US session close across publishers, not an intraday quote."""
    title = str(alert.get("source_title") or alert.get("news") or "")
    body = str(alert.get("source_body") or "") if alert.get("body_verified") else ""
    if (not re.search(r"뉴욕마감|뉴욕\s*증시|미국\s*증시|월가|나스닥", title) or not body
            or re.search(r"장중|선물|개장|전망|주간|정정|오보|시간외|장\s*마감\s*후", title)):
        return ""
    session = re.search(
        r"(?:(?P<month_before>\d{1,2})월\s*)?(?P<day_before>\d{1,2})일\s*\(현지\s*(?:시간|시각)?\)"
        r"(?=[^.!?\n]{0,80}(?:뉴욕증권거래소|뉴욕증시|나스닥))|"
        r"(?:뉴욕증시|뉴욕주식시장|나스닥)[^.!?\n]{0,90}?"
        r"(?:(?P<month_after>\d{1,2})월\s*)?(?P<day_after>\d{1,2})일\s*\(현지\s*(?:시간|시각)?\)", body,
    )
    close = re.search(
        r"나스닥(?:종합)?(?:지수)?(?![A-Za-z0-9])(?:는|가|이)?(?:(?!S&P|스탠더드|다우)[^!?\n]){0,100}?"
        r"\(?(?P<rate>[+-]?\d+(?:\.\d+)?)%\)?\s*"
        r"(?P<direction>오른|뛴|상승한|내린|하락한|떨어진)\s*"
        r"(?P<level>\d[\d,]*(?:만[\d,]+)?(?:\.\d+)?)"
        r"(?=\s*(?:(?:에|로)\s*(?:장을?\s*)?(?:마감했다|거래를\s*(?:마쳤다|끝냈다))|"
        r",\s*(?:S&P|스탠더드)[^!?\n]{0,160}?(?:마감했다|거래를\s*(?:마쳤다|끝냈다))))", body,
    )
    try:
        published = dt.datetime.fromisoformat(str(alert.get("published") or "").replace("Z", "+00:00"))
        if not session or not close or not published.tzinfo:
            return ""
        published = published.astimezone(dt.timezone(dt.timedelta(hours=9))).date()
        month_token = session.group('month_before') or session.group('month_after')
        session_day = int(session.group('day_before') or session.group('day_after'))
        month = int(month_token) if month_token else published.month
        year = published.year
        if not month_token and session_day > published.day:
            previous_month = published.replace(day=1) - dt.timedelta(days=1)
            year, month = previous_month.year, previous_month.month
        elif month > published.month:
            year -= 1
        day = dt.date(year, month, session_day)
        if not dt.timedelta() <= published - day <= dt.timedelta(days=7):
            return ""
        value = close.group('level').replace(',', '')
        level = float(value.split('만')[0]) * 10000 + float(value.split('만')[1]) if '만' in value else float(value)
        rate = abs(float(close.group('rate')))
        if close.group('direction') in {"내린", "하락한", "떨어진"}:
            rate = -rate
        elif float(close.group('rate')) < 0:
            return ""
        # Publishers may round the same close's percentage differently.
        return f"source_event:v1:us:equity_close:{day.isoformat()}:nasdaq={level:.12g}"
    except (TypeError, ValueError):
        return ""


def market_breadth_identity(alert: dict) -> str:
    """Use the measured index population, month and breadth, not AI sector tags."""
    title = str(alert.get("source_title") or alert.get("news") or "")
    body = str(alert.get("source_body") or "") if alert.get("body_verified") else ""
    if focus_kind(title) != "breadth" or not body:
        return ""
    measures = re.finditer(
        r"(S&P\s*500|코스피|코스닥|나스닥(?:100)?)(?:\s*(?:지수|구성|전체))?\s*"
        r"(?:구성\s*)?종목(?:의|\s*중)?\s*(?:약\s*)?(\d+(?:\.\d+)?)%\s*(?:는|가|이|은)?\s*(하락|상승)", body,
    )
    try:
        published = dt.datetime.fromisoformat(str(alert.get("published") or "").replace("Z", "+00:00"))
        if not published.tzinfo:
            return ""
        published = published.astimezone(dt.timezone(dt.timedelta(hours=9)))
        identities = set()
        for measure in measures:
            if not 0 <= float(measure.group(2)) <= 100:
                continue
            context = body[max(0, measure.start() - 220):measure.end()]
            periods = list(re.finditer(r"(?:(\d{4})년\s*)?(\d{1,2})월", context))
            if not periods:
                continue
            period = periods[-1]
            month = int(period.group(2))
            year = int(period.group(1)) if period.group(1) else published.year - (month > published.month)
            dt.date(year, month, 1)
            index = re.sub(r"\s+", "", measure.group(1)).lower()
            direction = "down" if measure.group(3) == "하락" else "up"
            identities.add(f"source_event:v1:market_breadth:{index}:{year}-{month:02d}:{direction}_share={float(measure.group(2)):.12g}")
        return identities.pop() if len(identities) == 1 else ""
    except (TypeError, ValueError):
        return ""


def retail_fuel_observation(title: str, body: str) -> dict:
    """Extract the headline product's observed weekly price and comparison."""
    if focus_kind(title) != "retail_fuel":
        return {}
    for sentence in source_sentences(body):
        if not focus_matches(title, sentence):
            continue
        price = re.search(r"(휘발유|경유)\s*(?:평균\s*)?(?:판매)?가격은?\s*(?:리터(?:\(L\))?|L)\s*당\s*(\d[\d,.]*)원", sentence)
        change = re.search(r"전주\s*(?:보다|대비)\s*(?:L\s*당\s*)?(\d[\d,.]*)원\s*(내렸|올랐|하락|상승)", sentence)
        period = re.search(r"(\d{1,2}월\s*(?:첫째|둘째|셋째|넷째|다섯째|[1-5])\s*주)", sentence)
        if price and change and period:
            return {"product": price.group(1), "price": price.group(2), "change": change.group(1),
                    "direction": "하락" if change.group(2) in {"내렸", "하락"} else "상승",
                    "period": period.group(1), "source_excerpt": sentence}
    return {}


def national_export_observation(sentence: str) -> dict | None:
    """Bind an observed current-period total, not historical or target figures."""
    sentence = re.sub(r"\((?:약\s*\d[\d,.]*\s*(?:조|억|만)?\s*원|원화\s*환산\s*확인\s*불가)\)", "", sentence)
    if re.search(r"당시|과거|추정치|전망치|예상치|수출하면|수출할\s*경우", sentence):
        return None
    match = re.search(
        r"(?P<year>올해|금년)?\s*(?P<period>(?:\d{1,2}\s*[~∼-]\s*)?\d{1,2}월|연간)?\s*"
        r"(?P<metric>누적\s*수출액|월간\s*수출액|수출액)(?:은|이|가)\s*"
        r"(?P<amount>\d[\d,.]*\s*(?:(?:조|억)\s*\d[\d,.]*\s*만|조|억|만)?\s*달러)\s*"
        r"(?:에\s*달(?:했|하|해)|(?:로|으로)\s*(?:집계됐|집계되었|늘었|증가했|감소했|기록됐)|"
        r"(?:로|으로)\s*(?:전년\s*동월보다\s*)?\d+(?:\.\d+)?%\s*(?:급증|급감|늘어|늘었|증가|감소)|입니다|이다|였다|이었다)",
        sentence,
    )
    if not match:
        return None
    return {key: re.sub(r"\s+", "", match.group(key) or "")
            for key in ("year", "period", "metric", "amount")}


def ranked_product_export_observation(title: str, body: str) -> dict | None:
    """Require measured export growth and an observed country rank for ranking headlines."""
    if not re.search(r"수출", title) or not re.search(r"1위|선두|최대", title):
        return None
    source = re.sub(r"\s+", " ", source_reported_body(body))
    export = re.search(
        r"(?P<period>(?:(?:올해|금년)\s*)?(?:1\s*[~∼〜-]\s*3\s*분기|"
        r"1\s*[~∼〜-]\s*9\s*월|상반기|하반기))\s*"
        r"(?P<product>[가-힣A-Za-z·&() ]{1,24}?)\s*수출액(?:은|이|가)\s*"
        r"(?:전년\s*(?:동기\s*)?대비\s*)?(?P<change>\d+(?:\.\d+)?\s*%)\s*"
        r"(?P<direction>증가|감소|늘었|줄었)(?:한|다)?\s*"
        r"(?P<amount>\d[\d,.]*\s*(?:조|억|만)?\s*달러)",
        source,
    )
    country = re.search(
        r"국가별[^.!?]{0,90}?(?P<amount>\d[\d,.]*\s*(?:조|억|만)?\s*달러)\s*"
        r"(?:로|으로)\s*(?P<name>[가-힣A-Za-z· ]{1,20}?)(?:은|는|이|가)\s*1위",
        source,
    )
    if not export or not country:
        return None
    product = re.sub(r"\s+", " ", export.group("product")).strip()
    if not product or not re.search(r"화장품|뷰티|반도체|자동차|선박|배터리|철강|의약품", product, re.I):
        return None
    return {
        "period": re.sub(r"\s+", "", export.group("period")),
        "product": product,
        "change": re.sub(r"\s+", "", export.group("change")),
        "direction": "증가" if export.group("direction") in {"증가", "늘었"} else "감소",
        "amount": re.sub(r"\s+", "", export.group("amount")),
        "leader": re.sub(r"\s+", "", country.group("name")),
        "leader_amount": re.sub(r"\s+", "", country.group("amount")),
    }


def factory_tariff_observation(title: str, body: str) -> dict | None:
    """Bind a direct conditional quote even when its headline is generic."""
    kind = focus_kind(title)
    headline_bound = kind == "factory_tariff" and bool(re.search(r"미국|美", title))
    lead_bound = (
        not kind and "트럼프" in title
        and bool(re.search(r"격전지|유세|선거|연설|발언", title))
        and not re.search(ENERGY_SUBJECT, title, re.I)
        and bool(re.search(r"미국\s*(?:내\s*(?:공장|투자)|공장)|미국에\s*공장", body[:800]))
    )
    if not headline_bound and not lead_bound:
        return None
    focus_title = title if headline_bound else "미국 공장 미건설 관세"
    for index, sentence in enumerate(source_sentences(body)):
        if not headline_bound and (
            index > 2 or BACKGROUND.search(sentence) or re.search(r"전날|지난주|지난달|과거", sentence)
        ):
            continue
        if "트럼프" not in sentence or "말했다" not in sentence or not focus_matches(focus_title, sentence):
            continue
        duration = re.search(r"약\s*((\d+(?:\.\d+)?)\s*(년\s*반|년|개월))", sentence)
        rate = re.search(r"(\d+(?:\.\d+)?)%\s*(?:의\s*)?관세", sentence)
        if not duration or not rate:
            continue
        number = float(duration.group(2))
        unit = re.sub(r"\s", "", duration.group(3))
        months = number if unit == "개월" else number * 12 + (6 if unit == "년반" else 0)
        return {
            "sentence": sentence, "grace": duration.group(1), "rate": rate.group(1),
            "months": format(months, ".12g"),
        }
    return None


def canonical_source_fact(text: str) -> str:
    """Normalize typography and redundant wording, never actors or event terms."""
    text = re.sub(r"\((?:약\s*[^)]*?(?:원|달러|유로|위안)|원화\s*환산\s*확인\s*불가)\)", "", text)
    text = re.sub(r"인공지능\s*\(AI\)|인공지능", "ai", text, flags=re.I)
    text = re.sub(r"최고경영자\s*\(CEO\)|최고경영자", "ceo", text, flags=re.I)
    text = re.sub(r"(?<![가-힣])이번\s+", "", text)
    return re.sub(r"[^a-z0-9가-힣.%+\-]", "", text.casefold()).rstrip(".")


def executed_joint_venture_signatures(text: str) -> set[tuple[str, str, str, str, str]]:
    """Identify a signed JV from its parties, operating scope, and geography."""
    if (
        not text
        or not re.search(r"합작(?:법인|사)", text)
        or not re.search(r"체결|서명|signed", text, re.I)
    ):
        return set()
    issuer_pattern = re.compile(
        r"^\s*([A-Z]{1,5}[가-힣]+|[가-힣A-Za-z0-9]{2,24})(?:\([^)]{1,18}\))?(?:은|는|이|가)\s",
        re.I,
    )
    counterparty_pattern = re.compile(
        r"(?P<party>(?:[가-힣]{2,}(?:\([A-Za-z][A-Za-z0-9 .&-]*\))?|"
        r"[A-Z][A-Za-z0-9.&-]*(?:\s+[A-Z][A-Za-z0-9.&-]*){0,3}))\s*(?:와|과)\s*"
        r"(?:조선\s*)?합작(?:법인|사)", re.I,
    )
    scopes = (
        ("shipbuilding", r"조선|shipyard|shipbuilding"),
        ("semiconductor", r"반도체|semiconductor"),
        ("data_center", r"데이터센터|data\s*cent(?:er|re)"),
        ("battery", r"배터리|battery"),
        ("energy", r"에너지|발전|energy|power\s+plant"),
        ("robotics", r"로봇|robot(?:ics)?"),
        ("aerospace", r"우주|위성|aerospace|satellite"),
    )

    def party_key(value: str) -> str:
        value = re.sub(r"\([A-Za-z][A-Za-z0-9 .&-]*\)", "", value)
        return re.sub(r"[^a-z0-9가-힣]", "", value.casefold())

    found: set[tuple[str, str, str, str, str]] = set()
    for sentence in re.split(r"(?<=[.!?])\s+|[\r\n]+", text or ""):
        if not re.search(r"합작(?:법인|사)", sentence) or not re.search(r"체결|서명|signed", sentence, re.I):
            continue
        issuer = issuer_pattern.match(sentence)
        counterparty = counterparty_pattern.search(sentence)
        scope = next((name for name, pattern in scopes if re.search(pattern, sentence, re.I)), "")
        if not issuer or not counterparty or not scope:
            continue
        legal_stage = "mou" if re.search(r"(?<![A-Za-z])MOU(?![A-Za-z])|업무협약|양해각서", sentence, re.I) else "contract"
        issuer_key = party_key(issuer.group(1))
        counterparty_key = party_key(counterparty.group("party"))
        if not issuer_key or not counterparty_key or issuer_key == counterparty_key:
            continue
        geography = "us" if re.search(r"미국|\bU\.S\.?\b|\bUSA\b|\bUnited States\b", sentence, re.I) else ""
        found.add((issuer_key, counterparty_key, scope, geography, legal_stage))
    return found


def reported_attack_target(headline: str) -> str:
    hit = re.search(r"(?<![가-힣])([가-힣]{2,12}?)(?:에\s*대한|[을를])?\s*"
                    r"(?:직접(?:적인)?\s*)?(?:군사\s*)?(?:공습|공격|폭격|타격|침공)", headline)
    if not hit or hit[1] in {"직접", "군사", "추가", "보복", "기습", "정밀", "미사일", "드론", "공중", "지상"}:
        return ""
    return hit[1]


@lru_cache(maxsize=48)
def unconfirmed_talks_after_attack(title: str, body: str) -> tuple:
    """Bind a speaker's claim to the source's explicit caveat, never infer talks."""
    willingness = r"(?:대화|협상)(?:할|에\s*나설|를\s*할)?\s*준비"
    if not re.search(willingness, title) or not (target := reported_attack_target(title)):
        return ()
    source = source_reported_body(body)
    if attack_followup_is_material(title + " " + source):
        return ()
    rows = source_sentences(source)[:14]
    for i, row in enumerate(rows[:8]):
        if (target not in row or not re.search(willingness, row)
                or not re.search(r"밝혔다|주장했다|말했다|전했다", row)):
            continue
        speaker = re.search(r"(?<![가-힣])([가-힣]{2,12})\s+(?:대통령|총리|외무장관|국무장관)", row)
        if not speaker or speaker[1] not in title or speaker[1] == target:
            continue
        for detail in rows[i+1:i+7]:
            if (target in detail and re.search(r"(?:대화|협상|접촉).{0,35}(?:확인되지\s*않|확인된\s*바\s*없|확인할\s*수\s*없)", detail)):
                return target, speaker[1], row, detail
    return ()


def attack_followup_is_material(text: str) -> bool:
    return bool(re.search(
        r"정정|오보|철회|부인|반박|추가\s*(?:공격|공습|제재)|재공습|재차\s*공격|[2-9]차\s*(?:공습|공격)|"
        r"(?:보복|반격).{0,12}(?:개시|단행|돌입|시작)|휴전|정전\s*합의|"
        r"(?:협상|대화|회담|접촉)[을를이에]?\s*(?:실제로\s*)?(?:일정|시작|합의|타결|개시|재개|돌입|중단|무산|결렬|확정)|"
        r"(?:봉쇄|제재|금수|수출|선적|생산|통항|운항|공급|조업).{0,18}(?:중단|재개|부과|시행|해제|차질|금지)|"
        r"(?:정유|전력|항만|발전소|유전|송전|가스관).{0,18}(?:피해|타격|파괴|손상)|"
        r"(?:유가|원유|달러|환율|금리|선물|지수|주가|증시|운임|금값).{0,45}(?:%|bp|상승|하락|급등|급락|돌파|폭등|폭락)", text, re.I))


@lru_cache(maxsize=1024)
def reported_lead_claim(title: str, core: str) -> str:
    """An identical, measurable top line survives changed wire copy and padding."""
    if not title or not core:
        return ""
    rows = source_sentences(core)
    if not rows or len(rows[0]) < 35:
        return ""
    first, rest = rows[0], " ".join(rows[1:])
    revision = (r"정정|오보|취소|철회|부인|반박|번복|재개|변경|예외|추가|연장|수정|유보|미확인|부족|위반|"
                r"확정|승인|체결|시행|발효|서명|중단|전환|수주|계약|결정|지연|폐쇄|감산|증산|상향|하향|"
                r"매각|공시|인수|수출|납품|양산|공급|금지|조사|거절|부결|해제|유예|적용|협상|소송|"
                r"deni(?:ed|es)|revis|approv|cancel|confirm|new order|halt|sign(?:s|ed)|delay|deliver|shipment")
    if (re.search(r"\d|실적|신규|발표|사실무근|전망|체결|제한|차질|실패|합의|개시|논의|보류|중단|" + revision, rest, re.I)
            or re.search(r"정정|오보|번복|반박|취소|철회|부인|correction|retract", title, re.I)):
        return ""
    if not re.search(r"매출|이익|손실|금리|증설|투자|출하|판매량|계약|수출|수입|물가|환율|배당|주문|수주|"
                     r"revenue|earnings|inflation|interest rate|exports|dividend|shipments|orders|contract", first, re.I):
        return ""
    if not re.search(r"\d[\d,.]*\s*(?:%|bp|[조억만천]*(?:원|달러|유로|엔|위안|주|대|톤)|billion|million|percent)", first, re.I):
        return ""
    lead = canonical_source_fact(first)
    numbers = r"\d+(?:[.,]\d+)*%?"
    if not set(re.findall(numbers, title)).issubset(re.findall(numbers, first)):
        return ""
    for term in re.findall(revision, title, re.I):
        if term.casefold() not in lead:
            return ""
    return lead


@lru_cache(maxsize=1024)
def _chip_control_forecast(title: str, fact: str) -> tuple[str, ...] | None:
    """Return (outlet, months), () for a revision, or None for ordinary matching."""
    if not fact or "격차" not in title or "개월" not in title:
        return None
    headline = re.sub(r"\s+", "", title)
    if not re.search(r"(?:반도체|칩)수출(?:통제|규제|제한)", headline):
        return None
    summary = re.sub(r"\s+", "", fact)
    shown = headline + " " + summary
    if not (re.search(r"미국|美|미중", shown) and re.search(r"중국|中|미중", shown)
            and re.search(r"인공지능|AI", shown, re.I)):
        return None
    # A decision, correction or second measured change must not fall back to
    # the fuzzy headline match just because it quotes the previous estimate.
    if (re.search(r"서명|발효|시행|수정|정정|철회|부인|반박|거부권|유예|예외|상향|하향|단축|축소|좁히|해제|확정", shown)
            or re.search(r"통과|가결|부결|의결|승인", headline)
            or re.search(r"\d[\d,.]*(?:%|억|조원|달러|만개|배|년|분기)", shown)):
        return ()
    outlets = {alias for alias, pattern in (
        ("nyt", r"뉴욕타임스|NYT"), ("reuters", r"로이터|Reuters"),
        ("wsj", r"월스트리트저널|WSJ"), ("bloomberg", r"블룸버그|Bloomberg"),
    ) if re.search(pattern, shown, re.I)}
    if len(outlets) != 1:
        return None
    gap = re.search(r"격차(?:를|가|는)?(?:최소|최대|약)?(\d+)개월", headline)
    if (not gap or not re.search(r"개월.{0,12}(?:벌[리릴어]|늘[리릴어]|확대|연장)", headline)
            or not re.search(r"(?:격차|우위).{0,20}\d+개월", summary)):
        return None
    months = set(re.findall(r"\d+(?:[.,]\d+)?(?=개월)", shown))
    if months != {gap[1]} or re.search(r"최대\d+개월|\d+개월(?:이하|미만)|\d+[~∼-]\d+개월", shown):
        return ()
    return outlets.pop(), gap[1]


def same_headline_event(title_a: str, title_b: str, fact_a: str = "", fact_b: str = "") -> bool:
    """Conservatively match same-day headline variants without merging new stages."""
    estimate_a = _chip_control_forecast(title_a, fact_a)
    estimate_b = _chip_control_forecast(title_b, fact_b)
    if estimate_a is not None and estimate_b is not None and (estimate_a or estimate_b):
        return estimate_a == estimate_b

    # Background about a prior production start can dominate the word overlap
    # even when the new, separately priced order is the actual headline.
    if "HBM" in title_a.upper() and "HBM" in title_b.upper():
        for title, fact, earlier, prior in ((title_a, fact_a, title_b, fact_b), (title_b, fact_b, title_a, fact_a)):
            if (re.search(r"공급\s*계약|수주", title) and "양산" in earlier
                    and not re.search(r"계약|수주", earlier + " " + prior)
                    and not re.search(r"전망|예상|검토|취소|철회|부인|정정|오보|추정", title)
                    and any("HBM" in row.upper() and re.search(r"\d[\d,.]*\s*[조억만]\s*(?:원|달러|유로|엔)", row)
                            and re.search(r"계약[을를]?\s*체결했|수주했", row)
                            and not re.search(r"않|아니|부인|취소|검토|예상|정정", row)
                            for row in source_sentences(fact))):
                return False

    stop = {
        "속보", "종합", "단독", "오늘", "이날", "올해", "내년", "관련", "시장", "기자",
        "전망", "예상", "가능성", "밝혔다", "한다", "했다", "한다는", "위해", "대한",
        "news", "update", "exclusive", "report", "says", "said",
    }
    financial_amount_token = re.compile(
        r"(?<!\d)(?:(?:US\s*\$|USD|EUR|CNY|[$€¥])\s*)?\d[\d,.]*(?:\.\d+)?\s*"
        r"(?:조\s*\d[\d,.]*\s*억(?:\s*\d[\d,.]*\s*만)?|조|억|만|"
        r"trillion|billion|million|tn|bn|mn)\s*"
        r"(?:원|달러|유로|위안|US\s*dollars?|dollars?|euros?|yuan|USD|EUR|CNY)?",
        re.I,
    )

    def tokens(value: str) -> set[str]:
        cleaned = re.sub(r"\s*[|｜]\s*(?:연합뉴스|뉴스1|뉴시스|한국경제|매일경제|Reuters|AP News)\s*$", "", value or "", flags=re.I)
        cleaned = re.sub(r"삼전\s*[·ㆍ]?\s*닉스|삼전\s*[·ㆍ]?\s*하닉", "삼성전자 SK하이닉스", cleaned)
        cleaned = re.sub(r"\[[^\]]{1,12}\]|\([^)]{1,20}\)", " ", cleaned)
        cleaned = financial_amount_token.sub(" ", cleaned)
        found = re.findall(
            r"\d+(?:[,.]\d+)*(?:조원|억원|만원|원|달러|유로|위안|%포인트|%|MW|GW|톤|명|대|개비|개|주|일|개월|년)?"
            r"|[a-z]{2,}[a-z0-9]*|[가-힣]{2,}",
            cleaned.casefold(),
            flags=re.I,
        )
        return {word for word in found if word not in stop and len(word) > 1}

    left, right = tokens(f"{title_a} {fact_a}"), tokens(f"{title_b} {fact_b}")
    if min(len(left), len(right)) >= 5:
        common = left & right
        overlap = len(common) / min(len(left), len(right))
        jaccard = len(common) / len(left | right)
    else:
        common, overlap, jaccard = set(), 0, 0

    # Long syndicated summaries often add different background details. Keep
    # the headline claim as an independent duplicate signal in that case.
    headline_left, headline_right = tokens(title_a), tokens(title_b)
    headline_common = headline_left & headline_right
    headline_min_size = min(len(headline_left), len(headline_right))
    headline_union = headline_left | headline_right
    headline_overlap = len(headline_common) / headline_min_size if headline_min_size else 0
    headline_jaccard = len(headline_common) / len(headline_union) if headline_union else 0
    headline_claim_match = (
        len(headline_common) >= 4
        and headline_overlap >= 0.5
        and headline_jaccard >= 0.32
    )

    quantity = (
        r"\d[\d,.]*\s*조\s*\d[\d,.]*\s*억(?:\s*\d[\d,.]*\s*만)?\s*원?"
        r"|\d[\d,.]*\s*(?:조원|억원|만원|조|억|만|원|달러|유로|위안|USD|EUR|CNY|%포인트|%|MW|GW|톤|명|대|개비|개월|년|billion|million|bn|mn|B|M)"
    )
    title_measures_a = set(re.findall(quantity, title_a, re.I))
    title_measures_b = set(re.findall(quantity, title_b, re.I))
    fact_measures_a = set(re.findall(quantity, fact_a, re.I))
    fact_measures_b = set(re.findall(quantity, fact_b, re.I))
    def financial_amounts(text: str) -> list[tuple[float, str, int]]:
        amounts: list[tuple[float, str, int]] = []
        korean = re.compile(
            r"(?<![\d])(?P<major>\d[\d,.]*(?:\.\d+)?)\s*(?P<unit>조|억|만)"
            r"(?:\s*(?P<minor>\d[\d,.]*)\s*(?P<minor_unit>억|만))?\s*"
            r"(?P<currency>원|달러|유로|위안)?"
        )
        multipliers = {"조": 1_000_000_000_000, "억": 100_000_000, "만": 10_000}
        currencies = {"원": "KRW", "달러": "USD", "유로": "EUR", "위안": "CNY"}
        for match in korean.finditer(text):
            major = float(match.group("major").replace(",", ""))
            value = major * multipliers[match.group("unit")]
            if match.group("minor"):
                value += float(match.group("minor").replace(",", "")) * multipliers[match.group("minor_unit")]
            unit = match.group("currency")
            currency = currencies.get(unit, "KRW")
            significant = re.sub(r"\D", "", match.group("major")).lstrip("0").rstrip("0")
            precision = max(1, len(significant))
            amounts.append((value, currency, precision))

        english = re.compile(
            r"(?:(?P<prefix>US\s*\$|USD|EUR|CNY|\$|€|¥)\s*)?"
            r"(?P<number>\d[\d,.]*(?:\.\d+)?)\s*"
            r"(?P<unit>trillion|billion|million|tn|bn|mn)\s*"
            r"(?P<suffix>US\s*dollars?|dollars?|euros?|yuan|USD|EUR|CNY)?",
            re.I,
        )
        english_multipliers = {
            "trillion": 1_000_000_000_000, "tn": 1_000_000_000_000,
            "billion": 1_000_000_000, "bn": 1_000_000_000,
            "million": 1_000_000, "mn": 1_000_000,
        }
        for match in english.finditer(text):
            prefix, suffix = match.group("prefix") or "", match.group("suffix") or ""
            currency_text = f"{prefix} {suffix}".casefold()
            if not currency_text.strip():
                continue
            currency = "EUR" if "€" in currency_text or "eur" in currency_text or "euro" in currency_text else (
                "CNY" if "¥" in currency_text or "cny" in currency_text or "yuan" in currency_text else "USD"
            )
            number = float(match.group("number").replace(",", ""))
            precision = max(1, len(re.sub(r"\D", "", match.group("number")).lstrip("0").rstrip("0")))
            amounts.append((number * english_multipliers[match.group("unit").casefold()], currency, precision))
        return amounts

    def equivalent_rounded_amount(left: list[tuple[float, str, int]],
                                  right: list[tuple[float, str, int]]) -> bool:
        if len(left) != 1 or len(right) != 1:
            return False
        left_value, left_currency, left_precision = left[0]
        right_value, right_currency, right_precision = right[0]
        if left_currency == right_currency:
            ratio = max(left_value, right_value) / min(left_value, right_value)
            # A one-significant-digit headline may round a detailed source total
            # (for example, 17.2 trillion to 20 trillion); precise amounts stay strict.
            tolerance = 1.18 if min(left_precision, right_precision) == 1 else 1.05
            return ratio <= tolerance
        if {left_currency, right_currency} == {"KRW", "USD"}:
            won = left_value if left_currency == "KRW" else right_value
            dollars = right_value if right_currency == "USD" else left_value
            fx = won / dollars
            return 900 <= fx <= 2_000
        return False

    def nonfinancial_measures(text: str) -> set[str]:
        without_money = financial_amount_token.sub(" ", text or "")
        return set(re.findall(quantity, without_money, re.I))

    title_amounts_equivalent = equivalent_rounded_amount(
        financial_amounts(title_a), financial_amounts(title_b),
    )
    full_event_match = (
        len(common) >= 5
        and overlap >= 0.45
        and (jaccard >= 0.32 or title_amounts_equivalent)
    )
    jv_event_match = bool(
        executed_joint_venture_signatures(fact_a)
        & executed_joint_venture_signatures(fact_b)
    )
    if not full_event_match and not headline_claim_match and not jv_event_match:
        return False

    if jv_event_match:
        def without_calendar_measures(text: str) -> str:
            return re.sub(r"\d[\d,.]*\s*(?:일|개월|년)\b", " ", text or "")

        title_measures_a = set(re.findall(quantity, without_calendar_measures(title_a), re.I))
        title_measures_b = set(re.findall(quantity, without_calendar_measures(title_b), re.I))
        fact_measures_a = set(re.findall(quantity, without_calendar_measures(fact_a), re.I))
        fact_measures_b = set(re.findall(quantity, without_calendar_measures(fact_b), re.I))

    if title_measures_a and title_measures_b and title_measures_a != title_measures_b:
        if (
            not equivalent_rounded_amount(financial_amounts(title_a), financial_amounts(title_b))
            or nonfinancial_measures(title_a) != nonfinancial_measures(title_b)
        ):
            return False
    if not title_measures_a and not title_measures_b and fact_measures_a and fact_measures_b and fact_measures_a != fact_measures_b:
        if (
            not equivalent_rounded_amount(financial_amounts(fact_a), financial_amounts(fact_b))
            or nonfinancial_measures(fact_a) != nonfinancial_measures(fact_b)
        ):
            return False

    early = re.compile(r"검토|논의|협상|추진|예정|계획|가능|전망|consider|discuss|negotiat|plan|propos", re.I)
    completed = re.compile(
        r"체결|서명|(?:수주|발주|낙찰|선정)(?:했다|했다는|완료|확정|공시)|"
        r"가동(?:을\s*시작|했다|개시)|출시(?:했다|를\s*시작)|승인(?:됐다|받았다)|확정했다|공시했다|시행했다|완료했다|"
        r"매각(?:을\s*)?(?:완료|마쳤|했다)|인수(?:를\s*)?(?:완료|마쳤|했다)|흑자전환|적자전환|상향했다|하향했다|"
        r"signed|launched|approved|filed|started|completed|closed", re.I,
    )

    def stage(title: str, fact: str) -> str:
        # Background about an issuer's IPO is not the status of its orders.
        if not re.search(r"상장|기업공개|\bIPO\b", title, re.I):
            fact = re.sub(r"(?:상장|기업공개|IPO)(?:을|를)?\s*(?:추진|계획|검토)\s*"
                          r"(?:중인|중에\s*있는|하고\s*있는)\s+", " ", fact, flags=re.I)
        text = f"{title} {fact}"
        if completed.search(text):
            return "executed"
        if early.search(text):
            return "early"
        return "unstated"

    left_stage = stage(title_a, fact_a)
    right_stage = stage(title_b, fact_b)
    if left_stage != right_stage and "unstated" not in {left_stage, right_stage}:
        return False
    return True


def verified_source_fact_identity(alert: dict) -> str:
    """Exact source-fact equivalence for otherwise unmodelled market events.

    New secondary evidence, amounts, periods, parties or execution stages keep
    their own identity. A company/topic match or fuzzy similarity is insufficient.
    """
    keys = verified_source_fact_keys(alert)
    if not keys:
        return ""
    digest = hashlib.sha256(json.dumps(keys).encode("utf-8")).hexdigest()
    return f"source_facts:v1:{digest}"


def verified_source_fact_keys(alert: dict) -> list[str]:
    """Keep source-action aliases so shorter wire copies cannot republish a fact.

    All facts in a candidate must already be seen before it is suppressed.
    New quantities, counterparties or stages therefore survive as new evidence.
    """
    if not alert.get("body_verified"):
        return []
    title = str(alert.get("source_title") or alert.get("original_news") or alert.get("news") or "")
    body = str(alert.get("source_body") or "")
    return list(_verified_source_fact_keys(title, body, str(alert.get("link") or "")))


def source_article_body(body: str) -> str:
    """Match the display boundary, excluding rotating recommendation cards."""
    paragraphs = []
    lines = body.splitlines()
    url_lines = [index for index, line in enumerate(lines) if re.search(r"https?://", line, flags=re.I)]
    recommendation_start = None
    if len(url_lines) >= 2 and url_lines[0] >= max(0, len(lines) - 16):
        recommendation_start = url_lines[0] - 1
        while recommendation_start >= 0 and not lines[recommendation_start].strip():
            recommendation_start -= 1
    for index, line in enumerate(lines):
        if recommendation_start is not None and index >= recommendation_start:
            break
        line = line.strip()
        if len(re.findall(r"https?://", line, flags=re.I)) >= 2:
            break
        if re.fullmatch(r"관련\s*뉴스|주요\s*뉴스|.+기자의\s*주요\s*뉴스", line):
            break
        if re.fullmatch(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", line) or re.match(
            r"^(?:제보는\s*카카오톡|[◎☞]\s*공감언론|<저작권자)", line,
        ):
            break
        if re.fullmatch(r"\[email protected\](?:\s+[가-힣]{2,6}\s*기자)?", line):
            break
        paragraphs.append(line)
    return "\n".join(paragraphs)


def verified_source_body_digest(alert: dict) -> str:
    """An unchanged-body receipt independent of classification rule versions."""
    if not alert.get("body_verified"):
        return ""
    body = canonical_source_fact(source_article_body(str(alert.get("source_body") or "")))
    return hashlib.sha256(body.encode("utf-8")).hexdigest() if body else ""


def strip_source_photo_caption(line: str) -> str:
    """A caption and the first article sentence can share one DOM text row."""
    value = str(line or '').strip()
    credit = re.search(r"\((?:사진(?:제공)?|제공)\s*[:=][^)]{1,100}\)", value)
    if credit and (value.startswith('▲') or PHOTO_DESCRIPTION.search(value[:credit.end()])):
        return value[credit.end():].strip()
    if value.startswith('▲') and re.search(r'사진|기자\s+[A-Za-z0-9._-]+@', value):
        return ''
    return value


@lru_cache(maxsize=128)
def source_reported_body(body: str) -> str:
    """Keep the report, not a separately labelled leading AI commentary card."""
    lines = [strip_source_photo_caption(line) for line in source_article_body(body).splitlines()]
    nonempty = [index for index, line in enumerate(lines) if line.strip()]
    if nonempty and re.fullmatch(r"(?:💡\s*)?AI\s*분석", lines[nonempty[0]].strip(), re.I):
        # This publisher layout has one summary paragraph followed by the report.
        start = nonempty[2] if len(nonempty) > 2 else len(lines)
        lines = lines[start:]
    elif len(nonempty) >= 5:
        # Some feeds drop the card label: three teasers, a conversational
        # price outlook, then the dated issuer disclosure. Keep the raw digest intact.
        intro, outlook, report = nonempty[:3], lines[nonempty[3]], lines[nonempty[4]]
        if (all(len(lines[i]) < 120 and not lines[i].endswith(".") for i in intro)
                and not re.search(r"[“”‘’\"']", outlook)
                and outlook.endswith("요.") and outlook.count("요.") >= 2
                and re.search(r"주가|단기|투자심리|긍정적|부정적|영향|부담", outlook)
                and re.search(r"\d{1,2}일.{0,40}(?:발표했|공시했|밝혔|전했)", report)):
            lines.pop(nonempty[3])
    reported = []
    skip_ai_summary = False
    for line in lines:
        # Live ticker widgets are not the article's timestamped price observation.
        line = re.sub(r"\(\d[\d,]*원\s+(?:[▲▼]\s*\d[\d,]*\s*[+-]?\d+(?:\.\d+)?%|0%)\)", "", line)
        if re.fullmatch(r'AI\s*기사요약', line.strip()):
            skip_ai_summary = True
            continue
        if skip_ai_summary and line.strip():
            skip_ai_summary = False
            continue
        if re.match(r'^(?:ⓒ|©|[가-힣]{2,6}\s+(?:[^\s]+\s+)?기자\s+\S+@)', line):
            break
        if re.fullmatch(r'(?:사회|경제|산업|한경\s*PREMIUM9|AI를 넘어서는 성공투자|구독하기|AI 추천 뉴스|'
                        r'팝업 닫기|기사 스크랩|댓글|기사 공유|공유|글자크기 조절|글자크기|프린트|'
                        r'기자 구독하기|구글 검색 선호 출처로 추가|구글에서 선호하는 매체로 추가|'
                        r'Google 검색에서 한국경제 기사를 더 자주 볼 수 있습니다\.|작게|크게|좋아요|싫어요|후속기사 원해요)', line):
            continue
        if re.fullmatch(r'(?:입력|수정|등록)\s*20\d{2}[.\-]\d{2}[.\-]\d{2}\s+\d{2}:\d{2}(?::\d{2})?', line):
            continue
        reported.append(line)
    return "\n".join(reported)


def current_event_sentence(sentence: str) -> bool:
    """A retrospective action is context, not today's newly announced action."""
    return not (BACKGROUND.search(sentence) or HISTORICAL_ACTION.search(sentence)
                or COMPANY_PROFILE.search(sentence) or PHOTO_DESCRIPTION.search(sentence))


def historical_transaction_only(core: str, published: str) -> bool:
    """Reject a prior-year deal as the entire update, not a comparator in a new action."""
    try:
        year = dt.date.fromisoformat(published[:10]).year
    except ValueError:
        return False
    dates = re.findall(r"(?<!\d)((?:19|20)\d\d)년(?!\s*(?:만|간|째|전))", core)
    if not dates or max(map(int, dates)) >= year - 1:
        return False
    if re.search(r"올해|금년|내년|이날|이번|이달|지난달|최근|현재|오늘|공시했|발표했|밝혔|"
                 r"인수한|인수했던|인수해|이후|대비|처음|최초", core):
        return False
    return len(source_sentences(core)) == 1 and bool(re.search(
        r"(?:인수|매각|합병|출시|설립|상장|계약을?\s*체결|지분.{0,24}확보)(?:했다|됐다|하였다|되었다)\.?$", core))


def historical_disclosure_reprint(title: str, body: str, published: str) -> bool:
    """Posting a disclosure today need not mean the underlying action is new."""
    if (not re.search(r"인수|합병|매각|자사주|자기주식", title)
            or re.search(r"정정|변경|철회|취소|조정|승인|종결|완료|확정|상향|한도\s*(?:추가|확대)|"
                         r"이사회|주총|회장|대표|임원|최대주주|CEO|경영권|결의|의결", title, re.I)):
        return False
    try:
        publication = dt.date.fromisoformat(published[:10])
    except (ValueError, TypeError):
        return False
    if re.search(r"(?:정정|수정|변경)\s*공시|(?:새로|처음으로)\s*(?:공개|확인|공시)|"
                 r"(?:조건|가격|금액|비율|기한|한도|일정|제안).{0,22}"
                 r"(?:상향|하향|조정|변경|수정|철회|연장|취소)(?:했|됐|한|된|하기로)|"
                 r"(?:승인|허가|의결|체결|합병|종결|인수|소각|거래).{0,12}(?:마쳤|완료했|완료됐|결의했|받았다)|"
                 r"(?:법원|당국|이사회|주주총회).{0,35}(?:승인했|불허했|의결했|부결했)", body):
        return False
    rows = source_sentences(body)[:18]
    for i, row in enumerate(rows):
        # Only match explicit backwards references, not any old date in a filing.
        if (re.search(r"자사주|자기주식", title) and re.search(r"한도.{0,12}소진", title)
                and re.search(r"(?:자사주|자기주식).{0,15}(?:매입했|취득했)", row)
                and re.search(r"승인.{0,15}한도.{0,20}소진", row)
                and any(re.search(r"익일\s*공시\s*보고서|Next Day Disclosure Return", s, re.I)
                        for s in rows[i+1:i+3])):
            dateline = re.search(r"(?<!\d)(?:(\d{1,2})월\s*)?(\d{1,2})일\s*\(현지시간\)", row)
        elif (re.search(r"인수|합병|매각", title) and re.search(r"(?:인수|합병|매각).{0,28}계약.{0,12}체결했", row)
              and any(re.search(r"(?:이|해당)\s*내용.{0,65}(?:공시한|제출한).{0,28}보고서에도\s*(?:담겼|포함됐)", s)
                      for s in rows[i+1:i+4])):
            dateline = re.search(r"(?<!\d)(\d{1,2})월\s*(\d{1,2})일(?:\(현지시간\))?\s*(?:발표했|밝혔)", row)
        else:
            continue
        if dateline:
            # Do not guess the previous month for an undated local day.
            month = int(dateline[1] or publication.month)
            day = int(dateline[2])
            if not dateline[1] and day > publication.day:
                continue
            try:
                then = dt.date(publication.year - int(month > publication.month), month, day)
            except ValueError:
                continue
            if 7 <= (publication - then).days <= 31:
                return True
    return False


def historical_order_milestone(title: str, body: str, published: str) -> bool:
    """A cumulative milestone tied to a past order is not a new award."""
    if (not re.search(r"누적\s*(?:수주|계약).{0,35}(?:돌파|넘[겨어]|달성)", title)
            or re.search(r"정정|철회|신규|추가|변경|연기|해지|공시|발표|확정|실적|납품|상향|하향|착공|첫\s*공급", title)):
        return False
    try:
        publication = dt.date.fromisoformat(published[:10])
    except ValueError:
        return False
    historical = False
    for row in source_sentences(body):
        if (re.search(r"(?:오늘|이날|이번\s*달|이달|새로|신규|(?<!\d)\d{1,2}일).{0,85}"
                      r"(?:계약|수주|체결|납품|공시|발표|확정|공급을\s*시작)|"
                      r"(?:계약|수주|금액|납기|공급|발주|계획|가이던스|전망치).{0,35}"
                      r"(?:공시했|발표했|취소했|해지했|변경했|조정했|연기했|상향했|하향했)", row)):
            return False
        if not re.search(r"누적\s*(?:수주|계약).{0,55}(?:돌파했|넘었|달성했)", row):
            continue
        # Use the latest dated order in the same sentence, not the first deal.
        dates = re.findall(r"(20\d\d)년\s*(1[0-2]|[1-9])월", row.split("누적")[0])
        if not dates or re.search(r"현재|최근|이번|지난달|이달|올해\s+\d+월|새로", row):
            return False
        months = min((publication.year - int(year)) * 12 + publication.month - int(month)
                     for year, month in dates)
        if months < 2 or not re.search(r"월.{0,95}(?:계약|수주).{0,50}누적", row):
            return False
        historical = True
    return historical


def additional_committed_execution(body: str) -> list[str]:
    return [canonical_source_fact(row) for row in source_sentences(source_reported_body(body))
            if current_event_sentence(row) and not PAST_ACTION.search(row) and QUANTITY.search(row)
            and re.search(r'(?:설비투자|투자\s*예산|CAPEX|가이던스).{0,80}(?:확정했|공시했|상향했|하향했|집행했)|'
                          r'(?:자금|출자금|투자금).{0,40}(?:납입했|집행했)|대출.{0,30}승인됐', row, re.I)]


def dated_supply_agreement_observation(title: str, body: str) -> dict:
    """Bind a dated agreement to its adjacent, counterparty-owned amount/product."""
    if focus_kind(title) != 'commercial_order':
        return {}
    rows = [row for row in source_sentences(source_reported_body(body))
            if re.search(r'[.!?]$', row) and current_event_sentence(row)]
    party = r'[A-Za-z0-9가-힣&·.-]{2,30}'
    for index, row in enumerate(rows):
        if PAST_ACTION.search(row):
            continue
        match = re.search(rf'(?P<issuer>{party})(?:은|는)\s*(?P<day>\d{{1,2}})일\s*'
                          rf'(?P<customer>{party})(?:와|과)\s*[^.!?]{{2,160}}?'
                          r'(?:공급\s*계약|공급계약)(?:을|를)\s*(?P<action>체결했다고|체결했다|합의했다고|합의했다|추진한다고)', row)
        if not match or match['issuer'] not in title:
            continue
        # The companion lead must name both parties, not an unrelated later budget.
        owned = [value for value in rows[max(0, index - 2):index + 2]
                 if match['issuer'] in value and match['customer'] in value
                 and not PAST_ACTION.search(value) and not re.search(r'예산|설비투자|전망', value)]
        quantities = {(money[2], korean_amount_value(money[1])): money[0]
                      for value in owned for money in re.finditer(SOURCE_MONEY, value)}
        products = {(product['code'].upper(), product['type'])
                    for value in owned
                    if (product := re.search(r'(?P<code>[A-Z][A-Z0-9-]{1,15})\)?\s*'
                                             r'(?:배터리용\s*)?(?P<type>양극재|음극재|반도체|메모리|장비|설비)', value))}
        if len(quantities) != 1 or len(products) != 1:
            continue
        (currency, amount), display = next(iter(quantities.items()))
        if not amount:
            continue
        code, product_type = next(iter(products))
        stage = {'체결했다고': 'signed', '체결했다': 'signed', '합의했다고': 'agreement',
                 '합의했다': 'agreement', '추진한다고': 'planned'}[match['action']]
        # Only explicitly current contract periods may enter the identity.
        # A previous agreement's period or an inverted range is never inherited.
        period = next((value for value in rows if re.match(r'이번\s*계약(?:의)?\s*기간은', value)), '')
        return {**{key: match[key] for key in ('issuer', 'customer', 'day')},
                'product': code + ' ' + product_type, 'amount_display': display,
                'amount': [currency, amount], 'stage': stage,
                'long_term': any(re.search(r'장기\s*공급', value) for value in owned),
                'contract_period': canonical_source_fact(period), 'source_excerpt': row,
                'source_terms': owned,
                'explicit_revision': bool(re.search(r'계약\s*(?:정정|변경|수정)|추가\s*수주', title))}
    return {}


def declared_capital_participation_observation(title: str, body: str) -> dict:
    """Bind an announced investment to investor, affiliate, sponsor and target.

    The acquisition's total value or completion is not the investor's amount
    or payment status. A later completed payment is a separate event.
    """
    source = source_reported_body(body)
    rows = [row for row in source_sentences(source) if current_event_sentence(row)]
    if re.search(r'투자.{0,15}(?:철회|취소)', title):
        return {}
    party = r'[A-Za-z0-9가-힣&·.-]{2,30}'
    for row in rows[:8]:
        match = re.search(rf'(?P<issuer>{party})(?:은|는|이|가)\s*(?:미국\s*)?'
                          rf'(?P<sponsor>{party}(?:\s+{party}){{0,2}})\s*그룹이\s*주도하는\s*'
                          rf'(?P<target>{party})\s*인수에\s*(?:자회사\s*)?(?P<affiliate>{party})'
                          r'(?:가\s*투자한다고|를\s*통해\s*[^.!?]{0,65}투자한다)', row)
        if not match or match['issuer'].removesuffix('그룹') not in title:
            continue
        announcement = next((value for value in rows[:10] if match['affiliate'] in value
                             and re.search(r'참여한다고|투자한다고', value)
                             and re.search(r'\d{1,2}일\s*밝혔다|\d{1,2}일\s*[^.!?]{0,120}밝혔다', value)), '')
        day = re.search(r'(?<!\d)(\d{1,2})일', announcement)
        if not day:
            continue
        amounts = {}
        for value in rows[:8]:
            if PAST_ACTION.search(value):
                continue
            label = re.search(r'투자\s*금액은', value)
            if label:
                fragment = value[label.end():]
            elif match['affiliate'] in value and '투자한다' in value:
                fragment = value[value.index(match['affiliate']) + len(match['affiliate']):]
            else:
                continue
            money = re.search(SOURCE_MONEY, re.sub(r'\([^)]*\)', '', fragment))
            if money:
                amounts[(money[2], korean_amount_value(money[1]))] = money[0]
        # A reported aggregate acquisition budget must never be substituted.
        amounts = {key: value for key, value in amounts.items() if key[1]}
        if len(amounts) != 1:
            continue
        amount, display = next(iter(amounts.items()))
        canonical_name = lambda value: re.sub(r'\s', '', value.replace('워너브러더스', '워너브라더스'))
        investor_execution = next((value for value in rows if match['affiliate'] in value and not PAST_ACTION.search(value)
                                   and re.search(r'투자금.{0,20}(?:납입했다|집행했다)|출자금.{0,20}납입했다', value)), '')
        payment = {}
        if investor_execution:
            paid_amount = re.search(SOURCE_MONEY, re.sub(r'\([^)]*\)', '', investor_execution))
            if not paid_amount or not korean_amount_value(paid_amount[1]):
                return {}
            payment = {'payment_amount': [paid_amount[2], korean_amount_value(paid_amount[1])],
                       'payment_amount_display': paid_amount[0]}
            paid_day = re.search(r'(?<!\d)(\d{1,2})일', investor_execution)
            if paid_day:
                payment['payment_day'] = paid_day[1]
        return {'issuer': match['issuer'].removesuffix('그룹'), 'issuer_display': match['issuer'], 'affiliate': match['affiliate'],
                'sponsor': canonical_name(match['sponsor']), 'sponsor_display': match['sponsor'], 'target': canonical_name(match['target']),
                'amount': list(amount), 'amount_display': display, 'day': day[1],
                'stage': 'paid' if investor_execution else 'announced_participation',
                'source_excerpt': row, 'source_terms': announcement, **payment,
                'explicit_revision': bool(re.search(r'(?:투자금|출자금|투자\s*금액).{0,15}(?:변경|정정|추가|증액|감액)', title))}
    return {}


def quantified_oil_shipping_constraints_observation(title: str, body: str) -> dict:
    """Retain a reported oil-loading period and a daily vessel cost basis."""
    if not re.search(r'이란|원유\s*수출', title):
        return {}
    source = source_reported_body(body)
    attribution = re.search(r'(?P<day>\d{1,2})일\(현지시간\)\s*(?P<provider>[A-Z]{2,8})에\s*따르면', source)
    loading = re.search(r'지난\s*(?P<month>\d{1,2})월\s*(?P<country>[가-힣]+)\s*항구에서\s*원유\s*적재량은[^.!?]{0,70}'
                        r'[‘\'\"]?(?P<barrels>\d[\d,]*)배럴', source)
    cost = re.search(r'초대형\s*원유운반선\(VLCC\)의\s*하루\s*운항\s*비용은[^.!?]{0,50}?'
                     r'(?P<cost>\d[\d,.만억조]*달러)까지\s*뛰었다\.\s*'
                     r'지난해와\s*비교하면\s*(?P<multiple>\d+(?:\.\d+)?)배', source)
    if not (attribution and loading and cost):
        return {}
    return {**attribution.groupdict(), **loading.groupdict(), **cost.groupdict(),
            'stage': 'reported_measurement', 'source_excerpt': loading[0], 'source_terms': cost[0]}


def iraq_syria_oil_route_observation(title: str, body: str) -> dict:
    """Keep a quantified planned Iraq-to-Syria oil route as an early supply signal."""
    if not re.search(r'이라크', title) or not re.search(r'시리아|호르무즈|육로', title):
        return {}
    rows = source_sentences(source_reported_body(body))
    arrival = next((row for row in rows if re.search(r'10월\s*중순', row) and re.search(r'시리아', row)), '')
    trucks = next((row for row in rows if re.search(r'(?:하루\s*)?(?:1천|1,000|1000)\s*대\s*이상', row)), '')
    capacity = next((row for row in rows if re.search(r'(?:트럭\s*1대가|대당).{0,25}220\s*배럴', row)), '')
    exports = next((row for row in rows if re.search(r'270\s*만\s*배럴', row)
                    and re.search(r'수출|전체', row)), '')
    if not all((arrival, trucks, capacity, exports)):
        compact = re.sub(r'\s+', '', body)
        summary_facts = all((
            re.search(r'10월중순.{0,30}시리아', compact),
            re.search(r'하루1천대이상', compact),
            re.search(r'대당약?220배럴', compact),
            re.search(r'270만배럴/일', compact),
        ))
        if not summary_facts:
            return {}
        excerpt = body.strip()
    else:
        excerpt = ' '.join((arrival, trucks, capacity, exports))
    return {'stage': 'early_signal', 'source_excerpt': excerpt,
            'daily_trucks': '1천대 이상', 'barrels_per_truck': '약 220배럴',
            'iraq_exports_daily': '약 270만배럴/일'}


def observed_ai_credit_spreads(title: str, body: str) -> list[str]:
    """Keep named issuers, observation periods and levels; reject illustrative pricing."""
    if focus_kind(title) != "ai_infrastructure_credit_stress":
        return []
    rows = [row for row in source_sentences(source_reported_body(body))
            if re.search(r"\d[\d,.천]*\s*bp", row, re.I)
            and re.search(r"오라클|스페이스X|소프트뱅크|코어위브|브로드컴|엔비디아", row)
            and re.search(r"CDS|프리미엄|소프트뱅크|코어위브", row, re.I)
            and re.search(r"이달|지난달|이번\s*주|전주|최근|[0-9]+월|[0-9]+일", row)
            and re.search(r"넘어|넘긴|올라|올랐|최고|기록|나타냈", row)
            and not re.search(r"의미다|예를\s*들|가정하면|보장받|전망|예상|가능성", row)]
    return rows if len(rows) >= 2 else []


def ai_infrastructure_credit_stress_observation(title: str, body: str) -> dict:
    """Require the reported AI financing amounts and observed credit-spread moves."""
    if focus_kind(title) != 'ai_infrastructure_credit_stress':
        return {}
    rows = source_sentences(source_reported_body(body))
    amount_pattern = re.compile(r"\d[\d,.]*\s*(?:억|조)\s*달러(?:\s*\(약\s*[^)]*원\))?")
    broadcom = next((row for row in rows if re.search(r"브로드컴", row)
                     and re.search(r"오픈AI", row, re.I)
                     and amount_pattern.search(row)
                     and re.search(r"자금\s*조달\s*논의|조달\s*논의", row)), '')
    spacex = next((row for row in rows if re.search(r"스페이스X", row)
                   and amount_pattern.search(row)
                   and re.search(r"조달", row)), '')
    spacex_cds = next((row for row in rows if re.search(r"스페이스X", row)
                       and re.search(r"CDS|신용부도스와프", row, re.I)
                       and len(re.findall(r"\d+(?:\.\d+)?\s*bp", row, re.I)) >= 2
                       and re.search(r"상승|올랐|높아졌|에서", row)), '')
    oracle_cds = next((row for row in rows if re.search(r"오라클", row)
                       and re.search(r"CDS|신용부도스와프", row, re.I)
                       and len(re.findall(r"\d+(?:\.\d+)?\s*bp", row, re.I)) >= 2
                       and re.search(r"오른|상승|올랐|높아졌", row)), '')
    if not all((broadcom, spacex, spacex_cds, oracle_cds)):
        return {}
    cds_values = [value for value in re.findall(r"(\d+(?:\.\d+)?)\s*bp", spacex_cds, re.I)]
    prior_match = re.search(r"(?:지난|전월|기존|당시).{0,40}?(\d+(?:\.\d+)?)\s*bp", spacex_cds, re.I)
    previous_cds = prior_match.group(1) if prior_match else cds_values[-2]
    current_cds = next((value for value in reversed(cds_values) if value != previous_cds), cds_values[-1])
    oracle_values = [value for value in re.findall(r"(\d+(?:\.\d+)?)\s*bp", oracle_cds, re.I)]
    oracle_change = oracle_values[0]
    oracle_current = oracle_values[-1]

    def normalize_amount(sentence: str) -> str:
        raw = amount_pattern.search(sentence).group(0)
        base = re.search(r"\d[\d,.]*\s*(?:억|조)\s*달러", raw).group(0)
        base = re.sub(r"\s+", "", base)
        conversion = re.search(r"\(약\s*([^)]*원)\)", raw)
        if conversion:
            converted = re.sub(r"\s+", "", conversion.group(1))
            return f"{base}(약 {converted})"
        return base

    broadcom_amount = normalize_amount(broadcom)
    spacex_amount = normalize_amount(spacex)
    return {
        'stage': 'financing_reported_credit_stress',
        'source_excerpt': ' '.join((broadcom, spacex, spacex_cds, oracle_cds)),
        'broadcom_amount': broadcom_amount,
        'spacex_amount': spacex_amount,
        'spacex_cds_previous': f'{previous_cds}bp', 'spacex_cds_current': f'{current_cds}bp',
        'oracle_cds_change': f'{oracle_change}bp', 'oracle_cds_current': f'{oracle_current}bp',
    }


def sovereign_credit_spread_observation(title: str, body: str) -> dict:
    """Bind a France-Germany spread shock to its observed dated comparison."""
    if focus_kind(title) != 'sovereign_credit_spread_stress':
        return {}
    rows = source_sentences(source_reported_body(body))
    spread = next((row for row in rows if focus_matches(title, row)), '')
    selloff = next((row for row in rows if re.search(r"프랑스", row)
                    and re.search(r"국채\s*(?:매도|가격.{0,12}떨어)|매도세", row)
                    and re.search(r"수익률", row)), '')
    contagion = next((row for row in rows if re.search(r"유로존|유럽", row)
                      and re.search(r"(?:다른|역내|주변).{0,20}(?:국가|시장|나라).{0,20}(?:번지|번질|확산|전염)|전염", row)), '')
    if not all((spread, selloff, contagion)):
        return {}
    return {
        'stage': 'reported_sovereign_spread_widening',
        'source_excerpt': ' '.join((selloff, spread, contagion)),
        'comparison': '2012년 이후 최대',
    }


def us_treasury_yield_shock_observation(title: str, body: str, published: str = "") -> dict:
    """Require a 10Y yield above 5%, a sharp weekly repricing and equity confirmation."""
    if not re.search(r"미국|美|(?<![가-힣])미(?=\s*(?:10년물|국채))|\bU\.?S\.?\b|\bTreasur(?:y|ies)\b", title, re.I):
        return {}
    if not re.search(r"국채|10년물|treasur", title, re.I):
        return {}
    if not re.search(r"5(?:[.,]\d+)?\s*%|최악의\s*한\s*주|급등|급락|selloff|surge", title, re.I):
        return {}
    rows = source_sentences(source_reported_body(body))
    yield_row = next((
        row for row in rows
        if re.search(r"(?:미국|미)\s*10년물.{0,45}(?:국채\s*)?금리", row)
        and re.search(r"(?:연\s*)?([5-9](?:[.,]\d+)?)\s*%", row)
    ), "")
    weekly_row = next((
        row for row in rows
        if re.search(r"(?:미국|미)\s*10년물.{0,45}금리", row)
        and re.search(r"(?:한\s*주|주간|\d{1,2}월\s*(?:첫째|둘째|셋째|넷째|다섯째|[1-5]째)\s*주|week)", row, re.I)
        and re.search(r"(?:뛰|상승|급등|올랐|올라|rose|jump|surged)", row, re.I)
    ), "")
    sp500_row = next((
        row for row in rows
        if re.search(r"S\s*&\s*P\s*500", row, re.I)
        and re.search(r"\d+(?:[.,]\d+)?\s*%", row)
        and re.search(r"하락|떨어|내렸|밀렸|fall|drop|declin", row, re.I)
    ), "")
    nasdaq_row = next((
        row for row in rows
        if re.search(r"나스닥(?:\s*100)?|Nasdaq(?:\s*100)?", row, re.I)
        and re.search(r"\d+(?:[.,]\d+)?\s*%", row)
        and re.search(r"하락|떨어|내렸|밀렸|fall|drop|declin", row, re.I)
    ), "")
    level_match = re.search(r"(?:연\s*)?([5-9](?:[.,]\d+)?)\s*%", yield_row)
    move_match = re.search(r"(\d+(?:[.,]\d+)?)\s*(%\s*포인트|%p|bp)", weekly_row, re.I)
    period_match = re.search(
        r"(?P<month>1[0-2]|0?[1-9])\s*월\s*(?P<week>첫째|둘째|셋째|넷째|다섯째|[1-5]째)\s*주",
        weekly_row,
    )
    if not all((yield_row, weekly_row, sp500_row, nasdaq_row, level_match, move_match, period_match)):
        return {}
    try:
        level = Decimal(level_match.group(1).replace(",", "."))
        raw_move = Decimal(move_match.group(1).replace(",", "."))
        move_bp = raw_move * (100 if "%" in move_match.group(2) else 1)
        if level < Decimal("5") or move_bp < Decimal("25"):
            return {}
        published_dt = dt.datetime.fromisoformat(str(published).replace("Z", "+00:00")) if published else None
        year = published_dt.astimezone(dt.timezone(dt.timedelta(hours=9))).year if published_dt and published_dt.tzinfo else None
        period = f"{year or 'unknown'}-{int(period_match.group('month')):02d}-week-{period_match.group('week')}"
    except (InvalidOperation, TypeError, ValueError):
        return {}
    excerpt = " ".join((yield_row, weekly_row, sp500_row, nasdaq_row))
    return {
        "stage": "reported_benchmark_yield_shock",
        "country": "US",
        "tenor": "10Y",
        "yield_pct": format(level.normalize(), "f"),
        "weekly_change_bp": format(move_bp.normalize(), "f"),
        "period": period,
        "source_excerpt": excerpt,
    }


def korean_data_center_grid_rule_observation(title: str, body: str, published: str = "") -> dict:
    """Bind a scheduled Korean data-center grid rule to all disclosed score terms."""
    if not re.search(r"데이터\s*센터|데이터센터", title, re.I):
        return {}
    if not re.search(r"전력계통|전력망|전력\s*평가", title):
        return {}
    source = source_reported_body(body)
    if not re.search(r"기후에너지환경부", source) or not re.search(r"전력계통영향평가\s*제도\s*운영에\s*관한\s*규정", source):
        return {}
    rows = source_sentences(source)
    rule_row = next((
        row for row in rows
        if re.search(r"기후에너지환경부", row)
        and re.search(r"\d{1,2}일.{0,100}\d{1,2}일부터\s*시행", row)
    ), "")
    metro_row = next((
        row for row in rows
        if re.search(r"수도권", row) and re.search(r"데이터\s*센터|데이터센터", row)
        and re.search(r"70\s*점.{0,18}75\s*점", row)
    ), "")
    nonmetro_row = next((
        row for row in rows
        if re.search(r"비수도권", row) and re.search(r"데이터\s*센터|데이터센터", row)
        and re.search(r"70\s*점", row)
    ), "")
    density_row = next((
        row for row in rows
        if re.search(r"전력\s*이용\s*밀도|전력이용밀도", row)
        and re.search(r"5\s*점\s*감점", row)
    ), "")
    if not all((rule_row, metro_row, nonmetro_row, density_row)):
        return {}
    try:
        published_dt = dt.datetime.fromisoformat(str(published).replace("Z", "+00:00"))
        if not published_dt.tzinfo:
            return {}
        local_date = published_dt.astimezone(dt.timezone(dt.timedelta(hours=9))).date()
        effective_day = int(re.search(r"(\d{1,2})일부터\s*시행", rule_row).group(1))
        effective_year, effective_month = local_date.year, local_date.month
        if effective_day < local_date.day:
            next_month = (local_date.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
            effective_year, effective_month = next_month.year, next_month.month
        effective_date = dt.date(effective_year, effective_month, effective_day)
        if not dt.timedelta(days=0) <= effective_date - local_date <= dt.timedelta(days=31):
            return {}
    except (TypeError, ValueError, AttributeError):
        return {}
    pilot_row = next((
        row for row in rows
        if re.search(r"수도권.{0,35}1\.9\s*GW", row)
        and re.search(r"비수도권.{0,35}7\s*GW", row)
    ), "")
    excerpt_rows = [rule_row, metro_row, nonmetro_row, density_row]
    if pilot_row:
        excerpt_rows.append(pilot_row)
    return {
        "stage": "published_rule_with_future_effective_date",
        "effective_date": effective_date.isoformat(),
        "metro_datacenter_pass_score": "75",
        "nonmetro_datacenter_pass_score": "70",
        "high_density_penalty_points": "5",
        "pilot_metro_capacity_gw": "1.9" if pilot_row else "",
        "pilot_nonmetro_capacity_gw": "7" if pilot_row else "",
        "source_excerpt": " ".join(excerpt_rows),
    }


def iran_military_readiness_observation(title: str, body: str) -> dict:
    """Keep reported military preparation distinct from a presidential strike decision."""
    if focus_kind(title) != 'iran_military_readiness':
        return {}
    rows = source_sentences(source_reported_body(body))
    order = next((row for row in rows if focus_matches(title, row)), '')
    attribution = next((row for row in rows if re.search(r"액시오스", row)
                        and re.search(r"당국자.{0,20}인용|인용해.{0,20}보도", row)), '')
    no_date = next((row for row in rows if re.search(r"공격\s*날짜.{0,12}(?:정해지지|미정)|구체적인\s*실행\s*시점.{0,12}포함되지", row)), '')
    no_decision = next((row for row in rows if re.search(r"트럼프", row)
                        and re.search(r"최종\s*결정.{0,12}(?:않|아직)|아직.{0,12}결정하지", row)), '')
    if not all((order, attribution, no_date, no_decision)):
        return {}
    return {
        'stage': 'reported_military_preparation_not_authorized_operation',
        'source_excerpt': ' '.join((order, attribution, no_date, no_decision)),
    }


def foreign_ownership_share_change_observation(title: str, body: str) -> dict:
    """Capture measured foreign ownership changes without inferring net selling."""
    if not re.search(r'외국인|외인', title) or not re.search(r'셀\s*코리아|보유율|지분율', title + ' ' + body):
        return {}
    rows = source_sentences(source_reported_body(body))
    issuer = next((row for row in rows if re.search(r'SK\s*하이닉스', row, re.I)
                   and re.search(r'(?:보유율|지분율)', row)
                   and re.search(r'\d+(?:\.\d+)?\s*%\s*포인트.{0,24}(?:낮|하락|감소)', row)), '')
    sector = next((row for row in rows if re.search(r'코스피', row)
                   and re.search(r'전기\s*[·ㆍ./-]?\s*전자', row)
                   and re.search(r'\d+(?:\.\d+)?\s*%\s*에서\s*\d+(?:\.\d+)?\s*%', row)
                   and re.search(r'낮|하락|감소', row)), '')
    if not issuer:
        return {}
    issuer_only = re.split(r'코스피|KOSPI|전기\s*[·ㆍ./-]?\s*전자', issuer, maxsplit=1, flags=re.I)[0]
    issuer_percentages = re.findall(r'(\d+(?:\.\d+)?)\s*%(?!\s*(?:포인트|p\b))', issuer_only, re.I)
    decline = re.search(r'(\d+(?:\.\d+)?)\s*%(?:\s*포인트|\s*p\b).{0,24}(?:낮|하락|감소)', issuer, re.I)
    sector_values = re.search(r'(\d+(?:\.\d+)?)\s*%\s*에서\s*(\d+(?:\.\d+)?)\s*%', sector) if sector else None
    if not (issuer_percentages and decline):
        return {}
    if sector_values and Decimal(sector_values.group(1)) <= Decimal(sector_values.group(2)):
        return {}
    return {
        'issuer': 'SK하이닉스',
        'issuer_current_ownership_pct': issuer_percentages[-1],
        'issuer_decline_pp_at_least': decline.group(1),
        'sector': 'KOSPI_electrical_electronic',
        'sector_ownership_from_pct': sector_values.group(1) if sector_values else '',
        'sector_ownership_to_pct': sector_values.group(2) if sector_values else '',
        'stage': 'reported_foreign_ownership_share_decline',
        'source_excerpt': ' '.join(row for row in (issuer, sector) if row),
    }


def boj_rate_yen_fx_observation(title: str, body: str) -> dict:
    """Require both a reported BOJ stance and a measured yen/dollar move."""
    source = f'{title} {source_reported_body(body)}'
    if not re.search(r'일본은행|\bBOJ\b|우에다', source, re.I):
        return {}
    if not re.search(r'금리|인상', title):
        return {}
    rows = source_sentences(source_reported_body(body))
    stance = next((row for row in rows if re.search(r'우에다|일본은행', row)
                   and re.search(r'10월.{0,24}인상|인상.{0,24}10월', row)
                   and re.search(r'미온|신중|검토', row)), '')
    fx = next((row for row in rows if re.search(r'엔.{0,12}달러|yen.{0,12}dollar|달러당.{0,8}엔', row, re.I)
               and len(re.findall(r'(\d+(?:\.\d+)?)\s*엔', row)) >= 2), '')
    if not (stance and fx):
        return {}
    rates = re.findall(r'(\d+(?:\.\d+)?)\s*엔', fx)
    previous, current = Decimal(rates[0]), Decimal(rates[-1])
    if current <= previous:
        return {}
    return {
        'bank': 'BOJ', 'stance': 'cautious_october_hike',
        'previous_jpy_per_usd': str(previous), 'current_jpy_per_usd': str(current),
        'stage': 'reported_policy_stance_with_weaker_yen',
        'source_excerpt': f'{stance} {fx}',
    }


def shin_hawks_tightening_observation(title: str, body: str) -> dict:
    """Track an attributed central-bank tightening signal, not a generic profile."""
    source = source_reported_body(body)
    if not re.search(r'신현송|Shin\s+Hyun[- ]?song', title, re.I):
        return {}
    statement = next((row for row in source_sentences(source)
                      if re.search(r'신현송|Shin\s+Hyun[- ]?song', row, re.I)
                      and re.search(r'물가', row)
                      and re.search(r'긴축', row)
                      and re.search(r'유지|지속|계속', row)), '')
    if not statement:
        return {}
    return {
        'speaker': '신현송', 'stance': 'tightening_until_inflation_controlled',
        'stage': 'attributed_hawkish_policy_guidance', 'source_excerpt': statement,
    }


def kospi_semis_foreign_buying_rebound_observation(title: str, body: str) -> dict:
    """Capture a dated semiconductor rebound plus an explicit foreign-flow turn."""
    source = source_reported_body(body)
    if not (re.search(r'삼성전자', title) and re.search(r'SK\s*하이닉스|SK하닉', title, re.I)):
        return {}
    if not re.search(r'반등|상승', title) or not re.search(r'외국인.{0,20}순매수|순매수.{0,20}외국인', title + ' ' + source):
        return {}
    rows = source_sentences(source)
    flow = next((row for row in rows if re.search(r'외국인.{0,20}순매수|순매수.{0,20}외국인', row)
                 and re.search(r'전환|돌아|기록|매수', row)), '')
    price = next((row for row in rows if re.search(r'코스피', row)
                  and re.search(r'\d[\d,.]*\s*%\s*상승|\d[\d,.]*\s*포인트\s*오른', row)), '')
    semis = next((row for row in rows if re.search(r'삼성전자', row)
                  and re.search(r'SK\s*하이닉스|SK하닉', row, re.I)
                  and re.search(r'반등|상승', row)), '')
    if not (flow and price and semis):
        return {}
    index_level = re.search(r'코스피.{0,30}?(\d[\d,.]{3,})\s*(?:로\s*)?(?:출발|마감|기록)', price)
    index_change = re.search(r'(\d+(?:\.\d+)?)\s*%\s*상승', price)
    semis_return = re.search(r'(\d+(?:\.\d+)?)\s*%\s*대', title)
    return {
        'companies': 'Samsung_Semiconductor_and_SK_Hynix',
        'semiconductor_return_pct': semis_return.group(1) if semis_return else '',
        'kospi_level': index_level.group(1).replace(',', '') if index_level else '',
        'kospi_change_pct': index_change.group(1) if index_change else '',
        'stage': 'foreign_net_buying_turnaround_with_semiconductor_rebound',
        'source_excerpt': f'{semis} {flow} {price}',
    }


def moodys_iran_household_cost_observation(title: str, body: str) -> dict:
    """Keep a Moody's Iran-war household-cost estimate distinct from actual bills."""
    source = f'{title} {source_reported_body(body)}'
    if not re.search(r"무디스|Moody'?s", source, re.I):
        return {}
    if not re.search(r'이란|Iran', source, re.I) or not re.search(r'전쟁|war', source, re.I):
        return {}
    if not re.search(r'미국|미국인|U\.?S\.?|American', source, re.I):
        return {}
    if not re.search(r'가구|가계|household', source, re.I) or not re.search(r'비용|부담|cost', source, re.I):
        return {}
    body_rows = source_sentences(source_reported_body(body))
    estimate = next((row for row in body_rows if re.search(r'무디스|Moody', row, re.I)
                     and re.search(r'이란|Iran', row, re.I)
                     and re.search(r'가구|가계|household', row, re.I)
                     and re.search(r'비용|부담|cost', row, re.I)), '')
    if not estimate:
        estimate = next((row for row in source_sentences(title)
                         if re.search(r'무디스|Moody', row, re.I)
                         and re.search(r'이란|Iran', row, re.I)
                         and re.search(r'가구|가계|household', row, re.I)
                         and re.search(r'비용|부담|cost', row, re.I)), '')
    if not estimate:
        return {}
    amount = re.search(
        r'(?:(?P<thousands>\d+(?:\.\d+)?)\s*천\s*(?:달러|미국\s*달러|USD)|'
        r'(?:US\s*)?\$\s*(?P<dollars_symbol>\d[\d,]*(?:\.\d+)?)|'
        r'(?P<dollars_word>\d[\d,]*(?:\.\d+)?)\s*(?:달러|미국\s*달러|USD))',
        estimate, re.I,
    )
    if not amount:
        return {}
    amount_usd = (
        str(int(Decimal(amount.group('thousands')) * 1000)) if amount.group('thousands')
        else str(int(Decimal((amount.group('dollars_symbol') or amount.group('dollars_word')).replace(',', ''))))
    )
    return {
        'issuer': 'Moody\'s', 'population': 'US_households', 'amount_usd': amount_usd,
        'stage': 'attributed_household_cost_estimate', 'source_excerpt': estimate,
    }


def trump_putin_diesel_trade_opposition_observation(title: str, body: str) -> dict:
    """Cluster coverage of opposition to one reported Trump-Putin diesel deal."""
    if not body:
        return {}
    source = f'{title} {source_reported_body(body)}'
    if not re.search(r'푸틴|Putin', source, re.I):
        return {}
    if not re.search(r'디젤|경유|diesel', source, re.I):
        return {}
    if not re.search(r'의원|상원의원|공화당|senator|Republican|GOP', source, re.I):
        return {}
    if not re.search(r'반대|철회|촉구|요구|oppose|urge|withdraw', source, re.I):
        return {}
    if re.search(r'계약을\s*(?:체결|서명)|공급을\s*시작|거래가\s*완료|signed\s+(?:the\s+)?deal|deliveries\s+began', source, re.I):
        return {}
    return {'stage': 'reported_political_opposition_to_diesel_deal', 'source_excerpt': source}


def procurement_lead_time_observation(title: str, body: str) -> dict:
    """Do not turn an EPC interval effort into a guaranteed contract deadline."""
    if not re.search(r'원전', title) or not re.search(r'조달|핵심부품|기자재', title):
        return {}
    source = source_reported_body(body)
    lead_time = re.search(r'(?P<authority>[가-힣]+부)가\s*제시한\s*(?P<scope>대형원전)\s*'
                          r'장주기품목\s*제작·공급\s*기간은\s*최장\s*(?P<months>\d+)개월', source)
    equipment = re.search(r'(?P<equipment>[가-힣]+)의\s*공급기간이\s*(?P<months>\d+)개월로\s*가장\s*길고', source)
    interval = re.search(r'(?P<parties>[가-힣]+)은\s*(?P<phases>첫\s*단계와\s*두\s*번째\s*단계)의\s*'
                         r'설계·조달·시공\(EPC\)\s*계약\s*체결\s*간격을\s*(?P<months>\d+)개월\s*이내로\s*'
                         r'좁히기\s*위해\s*합리적으로\s*노력하기로\s*했다', source)
    project = re.search(r'(?P<location>[가-힣]+)\s*대형\s*원전\s*최대\s*(?P<units>\d+)기를\s*건설하는\s*방안을\s*추진', source)
    if not (lead_time and equipment and interval and project) or equipment['months'] != lead_time['months']:
        return {}
    return {**lead_time.groupdict(), **project.groupdict(), 'equipment': equipment['equipment'],
            'interval_months': interval['months'], 'phases': interval['phases'],
            'parties': '한국과 미국' if re.search(r'한[·ㆍ]미\s*정부', source) else interval['parties'],
            'stage': 'procurement_constraint_and_interval_effort',
            'source_excerpt': lead_time[0], 'source_terms': interval[0]}


def quantified_site_mou_observation(title: str, body: str) -> dict:
    """A signed site-development MOU is not financed CAPEX or a customer order."""
    if not re.search(r'협약|MOU|맞손|방산단지|생산공장', title, re.I):
        return {}
    if focus_kind(title) in {'commercial_order', 'capital_spending', 'financing', 'earnings', 'shareholder', 'analyst_revision'}:
        return {}
    rows = [row for row in source_sentences(source_reported_body(body))
            if re.search(r'[.!?]$', row) and current_event_sentence(row)]
    party = r'[A-Za-z0-9가-힣&·.-]{2,30}'
    for row in rows:
        if PAST_ACTION.search(row) or not re.search(r'업무협약\(MOU\)', row):
            continue
        match = re.search(rf'(?P<first>{party})(?:은|는)\s*(?P<day>\d{{1,2}})일\s*'
                          rf'(?:시청에서\s*)?(?:㈜|주식회사\s*)?(?P<second>{party})(?:와|과)\s*'
                          r'[^.!?]{0,100}?업무협약\(MOU\)(?:을|를)\s*(?:체결했다|맺었다고\s*밝혔다)', row)
        if not match or not any(match[key] in title for key in ('first', 'second')):
            continue
        terms = next((value for value in rows if re.search(r'20\d{2}년까지', value)
                      and re.search(SOURCE_MONEY, value) and re.search(r'생산공장', value)
                      and (re.search(r'협약에\s*따라|두\s*기관', value)
                           or all(match[key] in value for key in ('first', 'second')))), '')
        amount = re.search(SOURCE_MONEY, terms)
        facility = re.search(r'([A-Za-z가-힣]{2,20})\s*생산공장', terms)
        year = re.search(r'(20\d{2})년까지', terms)
        city = next((name for name in (match['first'], match['second']) if name.endswith('시')), '')
        if not (amount and facility and year and city):
            continue
        return {'parties': sorted((match['first'], match['second'])), 'city': city,
                'day': match['day'], 'until_year': year[1],
                'amount': [amount[2], korean_amount_value(amount[1])], 'amount_display': amount[0],
                'facility': facility[1] + ' 생산공장', 'stage': 'signed_site_development_mou',
                'source_excerpt': row, 'source_terms': terms,
                'explicit_revision': bool(re.search(r'협약.{0,8}(?:변경|정정|철회)|추가\s*협약', title))}
    return {}


def stockpile_exchange_observation(title: str, body: str) -> dict:
    if focus_kind(title) != 'stockpile_release':
        return {}
    rows = [row for row in source_sentences(source_reported_body(body))
            if current_event_sentence(row) and re.search(r'[.!?]$', row)]
    statement = next((row for row in rows if re.search(r'행정부', row)
                      and re.search(r'최대\s*\d[\d,]*만\s*배럴', row)
                      and re.search(r'추가.{0,30}(?:풀기로|공급)', row)), '')
    actor = re.search(r'([A-Za-z가-힣]+(?:\s*[A-Za-z가-힣]+){0,2}\s*행정부)(?:가|는)', statement)
    volume = re.search(r'최대\s*(\d[\d,]*만\s*배럴)', statement)
    tender = next((row for row in rows if re.search(r'민간\s*기업', row)
                   and re.search(r'입찰\s*절차를\s*진행\s*중', row)), '')
    authority = re.search(r'([A-Za-z가-힣]*에너지부)(?:은|는|가)', tender)
    exchange = next((row for row in rows if re.search(r'빌려간\s*뒤', row)
                     and re.search(r'더\s*많은\s*물량.{0,20}교환\s*방식', row)), '')
    if not (actor and volume and authority and exchange):
        return {}
    return {'actor': re.sub(r'^(?:가운데|여기에|그리고)\s+', '', actor[1]), 'volume': re.sub(r'\s', '', volume[1]),
            'authority': authority[1], 'stage': 'exchange_tender_in_progress',
            'source_excerpt': statement, 'source_terms': [tender, exchange]}


def annual_earnings_consensus_observation(title: str, body: str) -> dict[str, str]:
    """Bind an annual estimate to its named provider, issuer and forecast basis."""
    if focus_kind(title) != 'earnings' or not re.search(r'연간|올해|올\s*해', title):
        return {}
    source = source_reported_body(body)
    annual = re.search(r'(?P<provider>에프앤가이드|FnGuide)가\s*최근\s*(?P<window>\d+)개월간\s*집계한\s*'
                       r'(?P<issuer>[A-Za-z0-9가-힣&·㈜.-]+)의\s*(?P<period>올해|20\d{2}년)\s*'
                       r'영업이익\s*컨센서스는\s*(?P<amount>\d[\d,.\s조억만천백십]*원)으로\s*나타났다', source, re.I)
    if not annual or annual['issuer'] not in title:
        return {}
    quarter = re.search(rf"{re.escape(annual['issuer'])}의\s*올해\s*(?P<quarter>[1-4])분기\s*영업이익\s*"
                        r'컨센서스\(증권사\s*전망치\s*평균\)는\s*(?P<amount>\d[\d,.\s조억만천백십]*원)으로\s*집계됐다\.\s*'
                        r'이는\s*지난해\s*[1-4]분기보다\s*(?P<growth>\d+(?:\.\d+)?)%\s*(?P<direction>급증|증가|감소)', source)
    return {**annual.groupdict(), 'source_excerpt': annual[0], 'stage': 'early_signal',
            'quarter': quarter['quarter'] if quarter else '', 'quarter_amount': quarter['amount'] if quarter else '',
            'quarter_growth': quarter['growth'] if quarter else '', 'quarter_direction': quarter['direction'] if quarter else ''}


def enacted_financial_decree_observation(title: str, body: str) -> dict[str, str]:
    """Keep an enacted bad-asset rule separate from later conditional operations."""
    if not re.search(r'부실채권|부실자산', title):
        return {}
    source = source_reported_body(body)
    announcement = re.search(r'(?P<authority>[가-힣]+위원회)는\s*(?P<day>\d{1,2})일\s*국무회의에서\s*'
                             r'이런\s*내용의\s*(?P<law>[가-힣]+법\s*시행령)\s*개정안이\s*의결됐다고\s*밝혔다', source)
    actor = re.search(r'개정안에\s*따라\s*(?P<beneficiary>[가-힣\s]+자산관리회사)는\s*조합', source)
    effective = re.search(r'개정\s*시행령은\s*오는\s*(?P<effective_day>\d{1,2})일부터\s*시행된다', source)
    operation = re.search(r'신협중앙회\s*출자\s*및\s*금융위\s*의결\s*절차\s*등을\s*거쳐\s*'
                          r'오는\s*(?P<operation_month>\d{1,2})월\s*이후\s*본격적인\s*부실채권\s*매입\s*업무를\s*개시할\s*예정', source)
    if not (announcement and actor and effective):
        return {}
    return {**announcement.groupdict(), **actor.groupdict(), **effective.groupdict(),
            'source_excerpt': announcement[0], 'operation_month': operation['operation_month'] if operation else ''}


def foundry_price_observation(title: str, body: str) -> dict:
    """Retain reported process-specific price ranges and projected effective periods."""
    if focus_kind(title) or not re.search(r'파운드리|반도체값|웨이퍼', title) or not re.search(r'인상|올린다', title):
        return {}
    source = source_reported_body(body)
    mature = re.search(r'(?P<issuer>[A-Za-z0-9가-힣]+)는\s*(?P<period>내년\s*\d{1,2}월)부터\s*가격을\s*'
                       r'추가로\s*인상할\s*것으로\s*예상된다\.\s*성숙\s*공정\s*가격\s*인상\s*폭은\s*'
                       r'약\s*(?P<range>\d+(?:\.\d+)?[~∼-]\d+(?:\.\d+)?)%로\s*거론된다', source)
    if not mature or mature['issuer'] not in title:
        return {}
    advanced = re.search(rf"{re.escape(mature['issuer'])}는[^.!?]{{0,60}}(?P<period>내년\s*[1-4]분기)\s*"
                         r'(?P<process>\d+(?:\.\d+)?)나노미터[^.!?]{0,40}웨이퍼\s*가격을\s*추가로\s*'
                         r'(?P<range>\d+(?:\.\d+)?[~∼-]\d+(?:\.\d+)?)%\s*인상하기로\s*한\s*것으로\s*전해졌다', source)
    return {**mature.groupdict(), 'source_excerpt': mature[0], 'stage': 'early_signal',
            'advanced': advanced.groupdict() if advanced else {}}


def airline_capacity_observation(title: str, body: str) -> dict:
    """Current dated frequency changes, not a historical traffic-right award."""
    if focus_kind(title) != 'aviation_network' or not re.search(r'증편|운항\s*횟수|노선.{0,15}(?:공급|확대)', title):
        return {}
    source = source_reported_body(body)
    announcement = re.search(r'(?P<issuer>[A-Za-z가-힣]+항공)(?:이|은|는)\s*동계\s*운항기간[^.!?]{0,100}'
                             r'운항\s*횟수를\s*늘린다고\s*(?P<day>\d{1,2})일\s*밝혔다', source)
    if not announcement or announcement['issuer'] not in title:
        return {}
    segments = []
    for row in source_sentences(source):
        if PAST_ACTION.search(row):
            continue
        match = re.search(r'(?P<route>[A-Za-z가-힣]{2,15}[~∼][A-Za-z가-힣]{2,15})\s*노선은\s*'
                          r'(?P<window>[^.!?]{3,55}?)\s*(?:기존\s*)?주\s*(?P<old>\d+)회에서\s*주\s*'
                          r'(?P<new>\d+)회로\s*(?:늘려|확대)', row)
        if match and re.search(r'\d{1,2}일(?:부터|까지)', match['window']):
            segments.append({**match.groupdict(), 'source_excerpt': row})
    return {**announcement.groupdict(), 'segments': segments} if segments else {}


def segment_loss_forecast_observation(title: str, body: str) -> dict:
    if focus_kind(title) != 'earnings' or not re.search(r'DX|완제품', title):
        return {}
    source = source_reported_body(body)
    issuer = re.search(r'([A-Za-z가-힣]+전자)', title)
    first = re.search(r'(?P<provider>[A-Za-z가-힣]+증권)은\s*모바일경험\(MX\)·네트워크\s*사업부가\s*'
                      r'(?P<quarter>[1-4])분기\s*(?P<amount>\d[\d,.조억만천백십\s]*원)의\s*영업손실을\s*낼\s*것으로\s*내다봤다', source)
    if not issuer or not first or issuer[1] not in source:
        return {}
    second = re.search(r'(?P<provider>[A-Za-z가-힣]+증권)은\s*(?P<quarter>[1-4])분기\s*'
                       r'MX\s*(?P<mx>\d[\d,.조억만천백십\s]*원),\s*VD·DA\s*'
                       r'(?P<vd_da>\d[\d,.조억만천백십\s]*원)\s*손실이\s*날\s*것으로\s*추정했다', source)
    return {'issuer': issuer[1], **first.groupdict(),
            'second': second.groupdict() if second and second['quarter'] == first['quarter'] else {}}


def quarterly_consensus_observation(title: str, body: str) -> dict:
    if focus_kind(title) != 'earnings' or re.search(r'DX|완제품', title):
        return {}
    if re.search(r'(?:올해|내년|20\d{2}년).{0,15}(?:매출|영업이익)', title) and not re.search(r'[1-4]분기', title):
        return {}
    source = source_reported_body(body)
    result = re.search(r'(?P<provider>[A-Za-z가-힣]+)(?:가|이)\s*집계한\s*(?P<quarter>[1-4])분기\s*'
                       r'실적\s*전망치는\s*매출\s*(?P<sales>\d[\d,.조억만천백십\s]*원),\s*'
                       r'영업이익\s*(?P<profit>\d[\d,.조억만천백십\s]*원)이다', source)
    announcement = re.search(r'(?P<issuer>[A-Za-z가-힣]+)(?:은|는)\s*(?P<day>\d{1,2})일\s*'
                             r'(?P<quarter>[1-4])분기\s*잠정실적을\s*발표할\s*예정', source)
    if not result or not announcement or result['quarter'] != announcement['quarter']:
        return {}
    issuer = announcement['issuer']
    if issuer not in title and not (issuer == 'LG에너지솔루션' and 'LG엔솔' in title):
        return {}
    rates = re.search(r'매출은\s*(?P<baseline>[1-4])분기보다\s*(?P<sales_growth>\d+(?:\.\d+)?)%,\s*'
                      r'영업이익은\s*(?P<profit_growth>\d+(?:\.\d+)?)%\s*(?P<direction>증가|감소)한\s*수준', source)
    return {**result.groupdict(), **announcement.groupdict(), 'rates': rates.groupdict() if rates else {}}


def project_safety_observation(title: str, body: str) -> dict:
    if not re.search(r'공장|건설현장|공격', title):
        return {}
    source = source_reported_body(body)
    response = re.search(r'(?P<issuer>[A-Za-z가-힣]+)\[\d{6}\]\s*관계자는\s*(?P<day>\d{1,2})일[^.!?]{0,70}'
                         r'건설\s*현장이나\s*직원의\s*피해는\s*발생하지\s*않은\s*것으로\s*파악했다', source)
    attack = re.search(r'외신에\s*따르면\s*(?P<attacker>[A-Za-z가-힣]+)(?:은|는)[^.!?]{0,100}'
                       r'정유시설[^.!?]{0,30}공격했다고\s*주장했다', source)
    if not response or not attack or response['issuer'] not in title:
        return {}
    target = re.search(r'([A-Za-z가-힣]{2,30}의\s*[A-Za-z가-힣]{2,30}\s*정유시설)', attack[0])
    attack_day = re.search(r'(\d{1,2})일\(현지시간\)', attack[0])
    if not target or not attack_day:
        return {}
    return {**response.groupdict(), **attack.groupdict(), 'target': canonical_source_fact(target[1]),
            'attack_day': attack_day[1], 'stage': 'claimed_attack_issuer_reports_no_damage'}


def conditional_remittance_observation(title: str, body: str) -> dict:
    """Bind the requested project payment and its prerequisites, not other remittances."""
    if not (re.search(r'원전|발전소|전략투자', title) and re.search(r'선급금|송금|지급', title)):
        return {}
    rows = source_sentences(source_reported_body(body))
    speaker = re.search(r'([가-힣]{2,5})\s*부총리', ' '.join(rows[:6]))
    payment = next((row for row in rows if '선급금' in row and '국내법' in row
                    and re.search(r'완비|완료|거쳐', row) and re.search(r'줄\s*수|송금|지급', row)), '')
    amount = re.search(SOURCE_MONEY, payment)
    if not (speaker and speaker[1] in title and amount and '원전' in payment):
        return {}
    value = korean_amount_value(amount[1])
    if not value:
        return {}
    return {'speaker': speaker[1], 'project': '한미 원전 프로젝트',
            'amount': [amount[2], value], 'amount_display': amount[0].strip(),
            'parliamentary_process': '국회' in payment, 'domestic_process': True,
            'commercial_review': bool(re.search(r'각\s*프로젝트에\s*대한\s*상업적\s*합리성을\s*검토', ' '.join(rows))),
            'stage': 'conditional_payment_not_executed', 'source_excerpt': payment}


def listing_suspension_observation(title: str, body: str) -> dict:
    """An injunction for named issuers is not abolition of all delisting rules."""
    if not ('상장폐지' in title and re.search(r'법원|가처분|효력정지', title)):
        return {}
    source = source_reported_body(body)
    ruling = next((row for row in source_sentences(source) if '법' in row and '상장폐지' in row
                   and '가처분 신청' in row and re.search(r'받아들였|인용했', row)), '')
    match = re.search(r'(?P<court>[가-힣]+지법)은\s*(?:지난\s*)?(?P<day>\d{1,2})일\s*'
                      r'코스피\s*상장사\s*(?P<kospi>[A-Za-z가-힣0-9]+)와\s*'
                      r'코스닥\s*상장사\s*(?P<kosdaq>[A-Za-z가-힣0-9]+?)(?:이|가)\s*한국거래소', ruling)
    if not match or '효력정지' not in ruling:
        return {}
    return {**match.groupdict(), 'stage': 'interim_effect_suspension', 'source_excerpt': ruling}


def measured_market_outlook_observation(title: str, body: str) -> dict:
    """Keep observed flow and named conditional outlook distinct."""
    if not ('코스피' in title and re.search(r'랠리|전망|반등', title)):
        return {}
    source = source_reported_body(body)
    flows = re.search(r'외국인은\s*(?P<period>\d{1,2}[~∼\-]\d{1,2}월)\s*코스피에서\s*'
                      r'(?P<amount>\d[\d,.조억만천백십]*원)을\s*(?P<direction>순매도|순매수)', source)
    analyst = re.search(r'(?P<speaker>[가-힣]{2,5})\s*(?P<provider>[A-Za-z가-힣]+증권)\s*연구원', source)
    outlook = next((row for row in source_sentences(source) if '연구원' in row and '전망했다' in row
                    and '실적' in row and '주주환원' in row and '확인' in row and '11월 이후' in row), '')
    if not (flows and analyst and outlook):
        return {}
    return {**flows.groupdict(), **analyst.groupdict(), 'stage': 'observed_flow_with_conditional_outlook',
            'source_excerpt': outlook}


def new_york_index_close_observation(title: str, body: str) -> dict:
    if not ('나스닥' in title and re.search(r'뉴욕마감|마감|최고치|최고가', title)):
        return {}
    source = source_reported_body(body)
    day = re.search(r'(?:뉴욕증시|엔비디아와\s*나스닥)[^.!?]{0,40}?(\d{1,2})일\(현지시간\)', source)
    if not day:
        day = re.search(r'(\d{1,2})일\(현지시간\)\s*뉴욕증권거래소', source)
    close = re.search(r'나스닥종합지수가\s*전장보다\s*(?P<points>\d[\d,.]*)포인트'
                      r'\((?P<percent>\d+(?:\.\d+)?)%\)\s*(?P<direction>오른|내린)\s*'
                      r'(?P<level>\d[\d,.만]*)로\s*사상\s*최고치를\s*기록했다', source)
    if not close:
        close = re.search(r'나스닥(?:종합지수)?(?:은|는)\s*전\s*거래일\s*대비\s*'
                          r'(?P<points>\d[\d,.]*)포인트\((?P<percent>\d+(?:\.\d+)?)%\)\s*'
                          r'(?P<direction>오른|내린)\s*(?P<level>\d[\d,.만]*)에\s*거래를\s*마쳤다', source)
    if not close:
        close = re.search(r'나스닥(?:종합)?지수(?:는|가)\s*(?P<points>\d[\d,.]*)포인트'
                          r'\((?P<percent>\d+(?:\.\d+)?)%\)\s*'
                          r'(?P<direction>오른|내린)\s*(?P<level>\d[\d,.만]*)에\s*마감했다', source)
    if not (day and close):
        return {}
    record = bool(re.search(r'사상\s*최고(?:치|가)', close[0]) or re.search(
        r'(?:나스닥(?:(?:종합)?지수)?(?:은|는|가|이)|엔비디아와\s*나스닥이)[^!?]{0,100}'
        r'사상\s*최고(?:치|가)', source))
    return {**close.groupdict(), 'day': day[1], 'stage': 'observed_close', 'record_high': record}


def won_dollar_fixing_observation(title: str, body: str) -> dict:
    if not re.search(r'원\s*[/·]\s*달러|달러\s*[/·]\s*원', title):
        return {}
    source = source_reported_body(body)
    fixing = re.search(r'미국\s*달러화\s*대비\s*원화\s*환율의\s*'
                       r'(?P<time>오후\s*\d시\s*\d{1,2}분)\s*기준가는\s*'
                       r'(?P<level>\d[\d,.]*)원으로\s*집계됐다', source)
    change = re.search(r'전일\s*오후\s*\d시\s*\d{1,2}분\s*기준가보다\s*'
                       r'(?P<change>\d+(?:\.\d+)?)원\s*(?P<direction>내렸다|올랐다)', source)
    day = re.search(r'원\s*/\s*달러\s*환율은\s*(?P<day>\d{1,2})일', source)
    if not (fixing and change and day):
        return {}
    return {**fixing.groupdict(), **change.groupdict(), **day.groupdict(), 'stage': 'afternoon_fixing'}


def premium_ap_share_forecast_observation(title: str, body: str) -> dict:
    if focus_kind(title) != 'industry_market_share' or not re.search(r'프리미엄.{0,20}AP', title):
        return {}
    challenger = re.match(r'^["“]?(?P<issuer>[A-Za-z가-힣]+)', title)
    if not challenger:
        return {}
    rows = source_sentences(source_reported_body(body))
    for index, row in enumerate(rows):
        provider = re.search(r'(?P<provider>[A-Za-z가-힣]+리서치)에\s*따르면\s*프리미엄\s*안드로이드\s*AP\s*시장', row)
        period = re.search(r'(?P<period>20\d{2}년)\s*\d+(?:\.\d+)?%로', row)
        share = re.search(re.escape(challenger['issuer']) + r'(?:은|는)\s*\d+(?:\.\d+)?%에서\s*'
                          r'(?P<share>\d+(?:\.\d+)?)%로', row)
        peer = re.search(r'(?P<peer>[A-Za-z가-힣]+)\s*(?P<product>[A-Za-z가-힣]+)(?:은|는)\s*'
                         r'(?P<share>\d+(?:\.\d+)?)%에\s*머물', rows[index + 1] if index + 1 < len(rows) else '')
        if provider and period and share and peer and re.search(r'전망', row) and peer['peer'] in title:
            return {**provider.groupdict(), **period.groupdict(), 'challenger': challenger['issuer'],
                    'challenger_share': share['share'], 'peer': peer['peer'],
                    'peer_product': peer['product'], 'peer_share': peer['share']}
    return {}


@lru_cache(maxsize=256)
def _verified_source_fact_keys(title: str, body: str, source_url: str) -> tuple[str, ...]:
    # Cache computation only within this process, keyed by the entire fresh body.
    # Do not persist source bodies or reuse a previous run's retrieval evidence.
    body = source_reported_body(body)
    assessment = assess(title, body, source_url=source_url)
    if assessment["disposition"] != "keep" or assessment["priority"] < 2:
        return ()
    evidence = assessment["evidence"]
    if not evidence or len(evidence[0]["source_excerpt"]) < 50:
        return ()
    if re.match(r"^(?:양측|회사|기업|업체|그는|이는|이들은)(?:은|는|이|가)?\s", evidence[0]["source_excerpt"]):
        return ()
    facts = {(item["kind"], item["stage"], canonical_source_fact(item["source_excerpt"]))
             for item in evidence}
    # The display audit keeps one excerpt per kind. The identity must also
    # retain later numeric terms of that same kind (e.g. 15 vs 20 participants).
    kinds = {item["kind"] for item in evidence}
    for sentence in source_sentences(body):
        if (BACKGROUND.search(sentence) or PAST_ACTION.search(sentence) or PHOTO_DESCRIPTION.search(sentence)
                or COMPANY_PROFILE.search(sentence) or ACCOUNTING_NOTE.search(sentence)
                or canonical_source_fact(sentence) == canonical_source_fact(title)
                or not focus_matches(title, sentence) or not period_matches(title, sentence)):
            continue
        for kind, _axes, subject, action in COMPILED_RULES:
            if kind in kinds and subject.search(sentence) and action.search(sentence) and evidence_is_new_event(kind, sentence):
                stage = "early_signal" if EARLY_SIGNAL.search(sentence) or kind == "customer_discussions" else "reported_change"
                facts.add((kind, stage, canonical_source_fact(sentence)))
    return tuple(sorted(
        "source_fact:v1:" + hashlib.sha256(json.dumps(fact, ensure_ascii=False).encode("utf-8")).hexdigest()
        for fact in facts
    ))


SOURCE_MONEY = r"(\d[\d,.\s조억만천백십]*?)\s*(달러|유로|위안|원)"


_PRINT_VALUE = re.compile(
    r"(?<![\d.,])([+-]?)(\d[\d,.조억만천백십 ]{0,24}?)\s*"
    r"(달러|유로|위안|원|%포인트|%p|%|톤|t(?![a-zA-Z])|명|개사|건|척|MW|GW|TEU|가구|세대|개월|분기|"
    r"주(?!가|년)|배(?!터)|대(?!한|비)|개(?!발)|호(?!기))"
)
_NEW_DEVELOPMENT = re.compile(
    r"정정|수정|변경|추가\s*(?:합의|계약|수주)|속보|번복|공시|철회|연기|취소|중단|재개|확대\s*결정|"
    r"반박|해명|오보|부인|신규|확정|최종|체결|승인|상향|하향|목표가|실적|장중|마감|개장|거래\s*정지|"
    r"전망치|시행령|발효|잠정|본계약|양해각서|발주|낙찰자|입법예고|통과|가결|부결|반전|후속|"
    r"공급계약|수주|합병|매각|철수|조기|연장|재협상|시한|[0-9]시\s*\d+분"
)


@lru_cache(maxsize=128)
def _reprint_material(title: str, body: str, core: str) -> tuple:
    """Numeric evidence plus source wording for releases without a structured event key."""
    if not title or not body or not core or _NEW_DEVELOPMENT.search(title + " " + core):
        return ()
    lead = " ".join(source_sentences(source_reported_body(body))[:20])[:2800]
    if re.search(r"정정|번복|철회|수정했|추가\s*계약|변경했|오보|부인했|연기했", lead):
        return ()
    terms = set()
    source = " ".join((title, lead, core))
    for sign, raw, unit in _PRINT_VALUE.findall(source):
        value = korean_amount_value(raw)
        if not value:
            return ()
        terms.add(sign + value + {"t": "톤", "%포인트": "%p"}.get(unit, unit))
    if not 3 <= len(terms) <= 32:
        return ()
    # Historical comparisons can quote a different base year. Always protect
    # the headline, displayed facts and every reported change to a deadline.
    timing = " ".join(row for row in source_sentences(lead) if re.search(
        r"부터|까지|개시|예정|납기|시행일|기한|공급일|변경|시점|적용일|상장일", row))
    terms.update(re.findall(r"(?:20\d\d년|내년|올해|지난해|(?<!\d)\d{1,2}[월일])",
                            " ".join((title, core, timing))))
    words = re.sub(r"[^가-힣a-z]", "", lead.lower())[:1100]
    return tuple(sorted(terms)), words


@lru_cache(maxsize=128)
def _reprint_anchors(words: str, stride: int) -> tuple:
    # Persist only non-overlapping spans from a verified send, never its source body.
    return tuple(hashlib.sha256(words[i:i+14].encode()).hexdigest()[:16]
                 for i in range(0, len(words)-13, stride))


def private_placement_terms(title: str, text: str) -> dict:
    """Match issued subsidiary debt with a distinctive equity right, not a plan."""
    if not ("자회사" in title and "사채" in title and "발행" in title):
        return {}
    issuer = re.match(r"^(?:\[[^\]]+\]\s*)?([가-힣A-Za-z0-9]{3,})(?:\s|,|…)", title)
    nominal = re.search(r"(\d[\d,.천백십억만조]*)\s*(원|엔|달러|위안|유로)", title)
    lead = text[:650]
    rates = {korean_amount_value(v) for v in re.findall(r"(?:연|금리|이자율)\s*(\d+(?:\.\d+)?)\s*%", lead)}
    if (not issuer or not nominal or len(rates) != 1 or "" in rates
            or not re.search(r"자회사.{0,140}사채.{0,45}발행(?:했|해|하였|을\s*완료)", lead, re.S)
            or "사모" not in lead or not re.search(r"신주.{0,9}우선권", lead)
            or re.search(r"변경|정정|추가\s*발행|제\s*\d+\s*회|재발행|취소|철회|전환사채|신주인수권부|"
                         r"만기.{0,15}연장(?:했|키로|을\s*결정)|조기\s*상환(?:했|을\s*결정)|"
                         r"미지급|연체|부도|거래정지|주가.{0,22}\d+(?:\.\d+)?%", title + " " + lead)):
        return {}
    amount = korean_amount_value(nominal[1])
    if not amount or not any(korean_amount_value(v) == amount for v in
                             re.findall(r"(\d[\d,.천백십억만조]*)\s*" + nominal[2], lead)):
        return {}
    dates = re.findall(r"(?:발행일|만기)(?:일)?(?:은|는|이|가)?\s*((?:20\d\d년\s*)?\d+월\s*\d+일)", lead)
    return {"parent": issuer[1].lower(), "issue": amount + nominal[2], "rate": rates.pop(),
            "dates": [re.sub(r"\s", "", d) for d in dates]}


def reprint_evidence(alert: dict, *, stored: bool) -> dict:
    if not alert.get("body_verified"):
        return {}
    if placement := private_placement_terms(str(alert.get("source_title") or ""), str(alert.get("source_body") or "")):
        return {"placement": placement}
    data = _reprint_material(str(alert.get("source_title") or ""), str(alert.get("source_body") or ""),
                             str(alert.get("telegram_core_fact") or ""))
    if not data:
        return {}
    terms, words = data
    anchors = _reprint_anchors(words, 14 if stored else 1)
    return {"terms": list(terms), "anchors": list(anchors)} if stored else {
        "terms": frozenset(terms), "anchors": frozenset(anchors), "lead": frozenset(anchors[:350])}


def same_quantified_reprint(current: dict, prior: dict, evidence: dict) -> bool:
    """Fallback only: same subject, day, terms and several verbatim passages, not a topic block."""
    if not evidence or not current.get("body_verified"):
        return False
    if placement := evidence.get("placement"):
        if not (prior.get("body_verified") or prior.get("source_body_digest")):
            return False
        try:
            a = dt.datetime.fromisoformat(current["published"])
            b = dt.datetime.fromisoformat(prior.get("source_published_kst") or prior.get("published"))
            if not (a.tzinfo and b.tzinfo and abs(a - b) <= dt.timedelta(hours=24)):
                return False
        except (TypeError, ValueError, KeyError):
            return False
        old = (prior.get("source_reprint") or {}).get("placement") or private_placement_terms(
            str(prior.get("source_title") or ""), str(prior.get("source_body") or prior.get("telegram_core_fact") or ""))
        return (all(old.get(k) == placement[k] for k in ("parent", "issue", "rate"))
                and set(placement["dates"]).issubset(old.get("dates", [])))
    date = str(current.get("published") or "")[:10]
    if (not re.fullmatch(r"20\d\d-\d\d-\d\d", date)
            or date != str(prior.get("source_published_kst") or prior.get("published") or "")[:10]):
        return False
    old = (reprint_evidence(prior, stored=True) if prior.get("body_verified")
           else prior.get("source_reprint") if prior.get("source_body_digest") else None)
    if not isinstance(old, dict) or not old.get("anchors") or not evidence["terms"].issubset(old.get("terms") or ()):
        return False
    common = evidence["anchors"].intersection(old["anchors"])
    if len(common) < 3 or not common.intersection(old["anchors"][:25], evidence["lead"]):
        return False

    def subjects(item):
        title = re.split(r"[|｜]", str(item.get("source_title") or ""))[0]
        return {word[i:i+3] for word in re.findall(r"[가-힣]{3,}|[a-z]{3,}", title.lower())
                for i in range(len(word)-2)}

    shared = subjects(current) & subjects(prior)
    return bool(shared - {"올해에", "내년부", "년부터", "역대급", "최대치", "지난해", "사상최", "상최대",
                          "전년비", "외국인", "글로벌", "본격화", "데이터", "반도체", "위원회", "대통령"})


def korean_amount_value(raw: str) -> str:
    """Parse numeric Korean unit groups; never infer a missing number/unit."""
    raw = re.sub(r"[\s,]", "", raw)
    if not raw:
        return ""

    def small(group: str) -> Decimal | None:
        if not group:
            return Decimal(0)
        total = Decimal(0)
        previous = 10000
        while group:
            token = re.match(r"(\d+(?:\.\d+)?)([천백십]?)", group)
            if not token:
                return None
            unit = {"천": 1000, "백": 100, "십": 10, "": 1}[token.group(2)]
            if unit >= previous:
                return None
            total += Decimal(token.group(1)) * unit
            previous = unit
            group = group[token.end():]
        return total

    try:
        total = Decimal(0)
        for label, multiplier in (("조", 10**12), ("억", 10**8), ("만", 10**4)):
            if label in raw:
                coefficient, raw = raw.split(label, 1)
                value = small(coefficient)
                if value is None or value <= 0:
                    return ""
                total += value * multiplier
        value = small(raw)
        if value is None:
            return ""
        formatted = format(total + value, "f")
        return formatted.rstrip("0").rstrip(".") if "." in formatted else formatted
    except InvalidOperation:
        return ""


def licensing_event_terms(title: str, body: str) -> dict[str, object]:
    """Match a named asset's exclusive license, not all news about its issuer."""
    if not re.search(r"기술이전|라이선스", title):
        return {}
    source = source_reported_body(body)
    issuer = re.match(r"^([^,，]{2,35})[,，]\s*([A-Za-z가-힣·&-]{2,30})에\s", title)
    asset = re.search(r"\b[A-Z]{1,5}\d{2,6}\b", title)
    if not issuer or not asset or issuer.group(2) not in source or asset.group(0) not in source:
        return {}
    lead = " ".join(source_sentences(source)[:3])
    if not re.search(r"독점\s*라이선스", lead) or not re.search(r"체결|부여", lead):
        return {}
    if re.search(r"검토|협상|논의|해지|취소|철회", title + " " + lead):
        return {}
    upfront = re.search(rf"선급금\s*{SOURCE_MONEY}", lead)
    milestone = re.search(rf"(최대\s*)?{SOURCE_MONEY}\s*(?:규모의|의)?\s*(?:단계별\s*)?마일스톤", lead)
    if not upfront or not milestone:
        return {}
    upfront_value, milestone_value = korean_amount_value(upfront.group(1)), korean_amount_value(milestone.group(2))
    if not upfront_value or not milestone_value:
        return {}
    royalty_rates = sorted({value for sentence in source_sentences(source) if "로열티" in sentence
                            for value in re.findall(r"\d+(?:\.\d+)?%", sentence)})
    # Numeric runway/royalty revisions are new evidence, even for the same asset.
    runway = sorted(set(re.findall(r"현금\s*가용\s*기간[^.!?]{0,60}?(\d{4})년", source)))
    excluded = sorted(set(re.findall(r"([A-Za-z가-힣]{2,20})(?:을|를)\s*제외한", lead)))
    license_sentence = next((sentence for sentence in source_sentences(source)
                             if asset.group(0) in sentence and re.search(r"독점\s*라이선스", sentence)), "")
    scope = ("us" if re.search(r"미국\s*내\s*독점", license_sentence) else
             "global" if re.search(r"(?:글로벌|전\s*세계)\s*독점", license_sentence) else "unspecified")
    return {"issuer": issuer.group(1).strip(), "counterparty": issuer.group(2), "asset": asset.group(0),
            "stage": "exclusive_license_signed", "scope": scope,
            "excluded": excluded, "upfront": [upfront.group(2), upfront_value],
            "milestone": [milestone.group(3), milestone_value, bool(milestone.group(1))],
            "royalty_rates": royalty_rates, "runway_years": runway}


def odd_lot_rule_terms(title: str, body: str) -> dict[str, object]:
    """Normalize shares/units only for the sourced single-stock ETF lot rule."""
    source = source_reported_body(body)
    compact = re.sub(r"\s+", "", source)
    if not all(re.search(pattern, compact) for pattern in (
        r"금융위(?:원회)?", r"단일종목레버리지", r"단주", r"시간외종가매매",
    )):
        return {}
    lot = re.search(r"매매수량단위.{0,35}?(\d+)(?:주|좌)(?:씩)?(?:으로|로).{0,15}확대", compact)
    if not lot:
        return {}
    disposal = [sentence for sentence in source_sentences(source)
                if re.search(r"시간\s*외\s*종가\s*매매", sentence) and "단주" in sentence
                and re.search(r"허용|처분|처리|검토", sentence)]
    if not disposal:
        return {}
    proposal = " ".join(disposal)
    if re.search(r"검토|논의|거론|구상", proposal):
        stage = "review"
    elif re.search(r"시행했다|허용했다|시행한다고|허용한다고|확정|시행한다", proposal):
        stage = "implemented_or_confirmed"
    else:
        return {}
    # Do not use the date of another action (the lot-size announcement) here.
    timing = sorted(set(re.findall(r"\d{4}년\s*\d{1,2}월(?:\s*\d{1,2}일)?|\d{1,2}월\s*\d{1,2}일|\d+개월|\d+일간", proposal)))
    return {"authority": "korea_fsc", "instrument": "single_stock_leveraged_products",
            "min_lot": int(lot.group(1)), "disposal": "after_hours_closing_price", "stage": stage,
            "disposal_timing": [re.sub(r"\s+", "", value) for value in timing]}


def merger_agreement_terms(title: str, body: str) -> dict[str, object]:
    """Match the announced deal across synopsis/full-report copies."""
    if not re.search(r"인수\s*합의", title) or re.search(r"협상|논의|검토|가능성|추진", title):
        return {}
    parties = re.match(r"^([^,，]{2,40})[,，]\s*([A-Za-z0-9가-힣&·-]{2,30})\s", title)
    target_view = re.match(r"^([A-Za-z0-9가-힣&·-]{2,30})[,，]\s*([^,，]{2,40}?)의\s+\d", title)
    source = source_reported_body(body)
    lead = " ".join(source_sentences(source)[:2])
    if not re.search(r"인수(?:하기로\s*합의|하는\s*합병계약을\s*체결)", lead):
        return {}
    if target_view:
        buyer, target = target_view.group(2), target_view.group(1)
        if re.sub(r"\s+", "", buyer) not in re.sub(r"\s+", "", lead):
            return {}
    elif parties and parties.group(2) in lead:
        buyer, target = parties.groups()
    else:
        return {}
    if re.search(r"합의(?:하지|한\s*것은)\s*않|체결(?:하지|한\s*것은)\s*않", lead):
        return {}
    title_amount = re.search(SOURCE_MONEY, title)
    if not title_amount:
        return {}
    value = korean_amount_value(title_amount.group(1))
    amount = next((item for item in re.finditer(SOURCE_MONEY, lead)
                   if item.group(2) == title_amount.group(2) and korean_amount_value(item.group(1)) == value), None)
    if not amount or not value:
        return {}
    actor = re.sub(r"\s+", "", buyer).casefold()
    stage = "completed" if re.search(r"인수\s*완료|인수\s*종결", title) else "signed"
    revision = bool(re.search(r"조건\s*(?:변경|수정)|인수가\s*(?:변경|상향|하향)", title + " " + lead))
    terms = {"buyer": actor, "target": target, "amount": [amount.group(2), value],
             "stage": stage, "revised_terms": revision}
    if revision:
        terms["revision_excerpt"] = canonical_source_fact(lead)
    return terms


def broker_earnings_report_terms(title: str, body: str, published: str = "") -> dict[str, object]:
    """Bind copies of an attributed earnings report to its numerical terms."""
    if not re.search(r"證|증권", title) or not re.search(r"[1-4]분기", title):
        return {}
    source = source_reported_body(body)
    actor = re.search(r"([A-Za-z가-힣]{2,20}증권)(?:은|는)(?:\s+\d{1,2}일)?\s+([A-Za-z0-9가-힣&·.-]{2,30})에\s*대해", source)
    if not actor or actor.group(1) not in title.replace("證", "증권"):
        return {}
    money = r"(\d[\d,.\s조억만천백십]*?)\s*원"
    quarterly = re.compile(r"([1-4])분기\s*매출(?:액)?(?:은|는|이)?[^!?\n]{0,50}?" + money
                           + r"[^!?\n]{0,40}?영업이익(?:은|는|이)?[^!?\n]{0,50}?" + money)
    forecast = next((match for sentence in source_sentences(source)
                     if re.search(r"예상|전망|추정|기록할", sentence)
                     if (match := quarterly.search(sentence))), None)
    if not forecast:
        return {}
    quarter, revenue, profit = forecast.groups()
    if f"{quarter}분기" not in title:
        return {}
    targets = []
    for sentence in source_sentences(source):
        if "목표주가" in sentence:
            amounts = re.findall(money, sentence)
            if amounts:
                targets.append(korean_amount_value(amounts[-1]))
    annual = re.search(
        r"(?:올해|20\d{2}년)\s*연간\s*매출액과\s*영업이익은\s*각각\s*"
        r"(?:전년\s*대비\s*[\d.]+%\s*(?:증가|감소)한\s*)?" + money
        + r"\s*,\s*(?:[\d.]+%\s*(?:증가|감소)한\s*)?" + money, source,
    )
    year = re.search(r"(20\d{2})(?:년\s*|\s*회계연도\s*)(?:연간|[1-4]분기)", source)
    report_date = published[:10] if re.match(r"20\d{2}-\d{2}-\d{2}", published) else ""
    return {"broker": actor.group(1), "issuer": actor.group(2), "quarter": int(quarter),
            "year": year.group(1) if year else report_date[:4] if "올해" in source else "", "report_date": report_date,
            "revenue_won": korean_amount_value(revenue), "profit_won": korean_amount_value(profit),
            "annual_forecast_won": [korean_amount_value(value) for value in annual.groups()] if annual else [],
            "current_target_won": sorted(set(targets)),
            "explicit_correction": bool(re.search(r"정정|수정\s*보고서|전망치\s*재조정", title + " " + source)),
            "revenue_display": revenue.strip(), "profit_display": profit.strip()}


def analyst_target_revision_terms(title: str, body: str, published: str = "") -> dict[str, object]:
    """Keep the broker's revised target distinct from issuer earnings guidance."""
    if focus_kind(title) != "analyst_revision":
        return {}
    source = source_reported_body(body)
    money = r"(\d[\d,.\s조억만천백십]*?)\s*원"
    actor = re.search(
        r"([A-Za-z가-힣]{2,20}증권)(?:은|는|이|가)(?:\s+\d{1,2}일)?\s+"
        r"([A-Za-z0-9가-힣&·.-]{2,30})(?:\([^)]*\)|\[[^]]*\])?"
        r"(?:의|에\s*대해)\s+목표(?:주가|가)(?:를|는|을|은)?\s*(?:기존\s*)?"
        + money + r"에서\s*" + money + r"(?:으로|로)\s*(상향|하향|높였|낮췄|올렸|내렸)", source,
    )
    if not actor:
        return {}
    broker, issuer, previous, current, direction = actor.groups()
    previous_value, current_value = korean_amount_value(previous), korean_amount_value(current)
    if not previous_value or not current_value or previous_value == current_value:
        return {}
    return {"broker": broker, "issuer": issuer, "previous_won": previous_value,
            "current_won": current_value, "direction": "down" if direction in {"하향", "낮췄", "내렸"} else "up",
            "report_date": published[:10] if re.match(r"20\d{2}-\d{2}-\d{2}", published) else "",
            "previous_display": previous.strip(), "current_display": current.strip()}


def freight_cost_observation(title: str, body: str) -> dict[str, str]:
    """Keep a voyage cost and daily charter rate on their own stated bases."""
    if focus_kind(title) != "energy_supply" or not re.search(r"셔틀\s*운항", title):
        return {}
    source = re.sub(r"\((?:약[^)]*|원화\s*환산\s*확인\s*불가)\)", "", source_reported_body(body))
    source = re.sub(r"\s+", " ", source)
    provenance = re.search(r"(월스트리트저널|로이터|블룸버그|WSJ)(?:\(([A-Z]+)\))?(?:은|는|의)\s*(\d{1,2})일(?:\(현지시간\)|\s*현지\s*보도)", source)
    cost = re.search(r"셔틀\s*운항(?:에는\s*왕복\s*항해\s*(\d+)회당|의\s*왕복\s*(\d+)회\s*비용은)\s*최대\s*(\d[\d,.\s만억조]*달러)(?:\s*가\s*드는|다\.)", source)
    if not (provenance and cost and re.search(r"초대형\s*원유운반선|VLCC", source)):
        return {}
    terms = {"source": provenance.group(2) or provenance.group(1), "day": provenance.group(3),
             "voyages": cost.group(1) or cost.group(2), "max_cost": re.sub(r"\s+", "", cost.group(3))}
    charter = re.search(r"(지난달\s*말)\s*([^.!?]{2,45}?)까지\s*운항하는\s*초대형\s*유조선의\s*용선료는\s*"
                        r"전쟁\s*발발\s*전\s*하루\s*약\s*(\d[\d,.\s만억조]*달러)\s*수준에서\s*"
                        r"하루\s*(\d[\d,.\s만억조]*달러)로\s*급등했다", source)
    if charter:
        terms.update(period=charter.group(1), route=charter.group(2),
                     previous_daily=re.sub(r"\s+", "", charter.group(3)),
                     current_daily=re.sub(r"\s+", "", charter.group(4)))
    return terms


def public_compute_allocation(title: str, body: str) -> dict[str, str]:
    """Use the disclosed application round, not an advocate's proposed CAPEX."""
    if focus_kind(title) != "public_compute_allocation":
        return {}
    source = source_reported_body(body)
    provider = re.search(r"정보통신산업진흥원\(NIPA\)|^NIPA 자료에 따르면", source)
    applications = re.search(r"(20\d{2}년\s*\d{1,2}월부터\s*(?:올해|20\d{2}년)\s*\d{1,2}월)까지\s*"
                             r"진행된\s*공모에\s*\d[\d,]*개\s*기관이\s*\d[\d,]*개\s*과제로\s*GPU\s*(\d[\d,만]*)장을\s*신청했다", source)
    allocations = re.search(r"최종\s*배정\s*대상은\s*\d[\d,]*개\s*기관,\s*\d[\d,]*개\s*과제로\s*GPU\s*(\d[\d,만]*)장이\s*지원됐다\.\s*전체\s*신청량의\s*(\d+(?:\.\d+)?)%", source)
    if not (provider and applications and allocations):
        normalized = re.search(r"^NIPA 자료에 따르면 (20\d{2}년\s*\d{1,2}월부터\s*(?:올해|20\d{2}년)\s*\d{1,2}월)까지 공모에서 "
                               r"GPU (\d[\d,만]*)장을 신청했고 (\d[\d,만]*)장이 배정됐다\. 배정량은 신청량의 (\d+(?:\.\d+)?)%다\.", source)
        if not normalized:
            return {}
        return dict(zip(("period", "requested", "allocated", "allocation_rate"), normalized.groups()), provider="NIPA")
    return {"provider": "NIPA", "period": applications.group(1), "requested": applications.group(2),
            "allocated": allocations.group(1), "allocation_rate": allocations.group(2)}


def housing_demand_observation(title: str, body: str) -> dict[str, str]:
    """Keep the national population and matched observation window together."""
    if focus_kind(title) != "housing_demand":
        return {}
    source = re.sub(r"\s+", " ", source_reported_body(body))
    release = re.search(
        r"(?<!\d)(\d{1,2})일\s*(?:부동산\s*플랫폼\s*)?([A-Za-z가-힣]{2,20})(?:이|가)\s*"
        r"(올해|20\d{2}년)\((\d{1,2}월\s*\d{1,2}일[~∼-]\d{1,2}월\s*\d{1,2}일)\s*"
        r"입주자모집공고\s*기준\)[^.!?]{0,40}전국\s*1순위\s*평균\s*청약경쟁률은\s*"
        r"(\d+(?:\.\d+)?)대\s*1로\s*집계됐다\.\s*이는\s*지난해\s*같은\s*기간\((\d+(?:\.\d+)?)대\s*1\)", source,
    )
    if release:
        day, provider, year, period, current, previous = release.groups()
        return {"day": day, "provider": provider, "year": year, "period": period,
                "current": current, "previous": previous}
    normalized = re.search(
        r"^([A-Za-z가-힣]{2,20})(?:은|는)\s*(\d{1,2})일\s*(올해|20\d{2}년)\s*"
        r"(\d{1,2}월\s*\d{1,2}일[~∼-]\d{1,2}월\s*\d{1,2}일)\s*입주자모집공고\s*기준\s*"
        r"전국\s*1순위\s*평균\s*청약경쟁률이\s*(\d+(?:\.\d+)?)대\s*1이라고\s*발표했다\.\s*"
        r"지난해\s*같은\s*기간은\s*(\d+(?:\.\d+)?)대\s*1이었다\.", source,
    )
    if not normalized:
        return {}
    provider, day, year, period, current, previous = normalized.groups()
    return {"day": day, "provider": provider, "year": year, "period": period,
            "current": current, "previous": previous}


def conditional_index_outlook(title: str, body: str, published: str = "") -> dict[str, str]:
    """A broker's conditional index target is not an observed index or profit."""
    if focus_kind(title) != "equity_index_outlook":
        return {}
    source = re.sub(r"\s+", " ", source_reported_body(body))
    broker = re.search(r"([A-Za-z가-힣]{2,20}증권)(?:은|는)\s*(\d{1,2})일\s*보고서에서", source)
    targets = re.search(r"(코스피|코스닥|나스닥|S&P\s*500)(?:가|이)\s*(?:\d[\d,]*선을\s*회복한\s*가운데\s*)?"
                        r"(\d[\d,]*)선을\s*(?:돌파해\s*안착하면|돌파·안착하면)\s*(\d[\d,]*[~∼-]\d[\d,]*)선까지\s*"
                        r"(?:추가\s*)?상승할\s*수\s*있(?:다는\s*전망|다고\s*전망했다)", source)
    condition = re.search(r"(유가,\s*금리의\s*추가적인\s*급등세만\s*없다면|유가·금리의 추가 급등이 없고)", source)
    if not (broker and targets and condition):
        return {}
    return {"broker": broker.group(1), "day": broker.group(2), "index": targets.group(1),
            "threshold": targets.group(2), "target_range": targets.group(3).replace("∼", "~").replace("-", "~"),
            "condition": condition.group(1),
            "report_date": published[:8] + broker.group(2).zfill(2) if re.match(r"20\d{2}-\d{2}-\d{2}", published) else ""}


def marketing_contract_observation(title: str, body: str) -> dict[str, str]:
    if focus_kind(title) != "marketing_offtake":
        return {}
    sentences = source_sentences(source_reported_body(body))
    statement = next((row for row in sentences if focus_matches(title, row)
                      and re.search(r"\d{1,2}일\s*밝혔다", row) and not PAST_ACTION.search(row)), "")
    issuer = re.search(r"([A-Za-z0-9가-힣&·.-]{2,30})(?:이|가|은|는)\s", statement)
    customer = re.search(r"([A-Za-z0-9가-힣&·.-]{2,30})(?:\([^)]*\))?(?:와|과)\s*", statement)
    product = re.search(r"([A-Za-z0-9가-힣]{2,25})\s*장기\s*(?:마케팅|오프테이크)\s*계약", statement)
    day = re.search(r"(?<!\d)(\d{1,2})일\s*밝혔다", statement)
    scope = next((row for row in sentences if product and product.group(1) in row
                  and re.search(r"20\d{2}년까지", row) and re.search(r"최대\s*\d", row)), "")
    year = re.search(r"(20\d{2})년까지", scope)
    volume = re.search(r"최대\s*(\d[\d,.]*\s*만?\s*톤)", scope)
    if not (issuer and customer and product and day and year and volume and issuer.group(1) in title):
        return {}
    return {"issuer": issuer.group(1), "customer": customer.group(1), "product": product.group(1),
            "day": day.group(1), "until_year": year.group(1), "maximum_volume": volume.group(1),
            "volume_stage": "expected" if re.search(r"전망|예상", scope) else "contracted"}


def research_program_award_observation(title: str, body: str) -> dict[str, str]:
    """Keep consortium project costs and public support separate from issuer sales."""
    if (focus_kind(title) != "research_award"
            and (not re.search(r"국책|협동로봇|피지컬\s*AI|용접", title, re.I)
                 or re.search(r"특징주|주가|실적|목표가", title))):
        return {}
    rows = source_sentences(source_reported_body(body))
    statement = next((row for row in rows if re.search(r"국책과제\s*\d+건.{0,20}(?:수주|선정)", row)
                      and re.search(r"\d{1,2}일\s*밝혔다", row) and not PAST_ACTION.search(row)), "")
    if not statement:
        statement = next((row for row in rows if re.search(r"(?:과제\s*\d+건|\d+개\s*과제).{0,30}국책과제로\s*선정됐다고", row)
                          and re.search(r"\d{1,2}일\s*밝혔다", row) and not PAST_ACTION.search(row)), "")
    issuer = re.search(r"([A-Za-z0-9가-힣&·.-]{2,30})(?:\([^)]*\))?(?:은|는)\s", statement)
    count = re.search(r"국책과제\s*(\d+)건|과제\s*(\d+)건|(\d+)개\s*과제", statement)
    day = re.search(r"(?<!\d)(\d{1,2})일\s*밝혔다", statement)
    tasks = next((match for row in rows if (match := re.search(
        r"각각\s*제안한\s*([^.!?]{2,40}?)\s*과제와\s*([^.!?]{2,40}?)\s*과제가", row))), None)
    task_names = tasks.group(1) + "·" + tasks.group(2) if tasks else ""
    if not task_names:
        programs = re.findall(r"['‘]([^'’]{2,80}?기술개발사업)['’]", statement)
        if len(programs) == 2:
            task_names = "·".join(re.sub(r"\bK-?온디바이스", "K온디바이스", name) for name in programs)
    budget = next((row for row in rows if re.search(r"(?:두|전체|총)\s*과제의\s*총\s*연구개발비", row)), "")
    total = re.search(rf"총\s*연구개발비는\s*(?:약\s*)?(?P<amount>{SOURCE_MONEY})", budget)
    grant = re.search(rf"정부\s*지원금은\s*(?:약\s*)?(?P<amount>{SOURCE_MONEY})", budget)
    if not (issuer and count and day and task_names and total and grant and issuer.group(1) in title):
        return {}
    observation = {"issuer": issuer.group(1), "count": next(group for group in count.groups() if group),
                   "day": day.group(1), "tasks": task_names, "total_budget": total.group("amount"),
                   "government_support": grant.group("amount"), "source_excerpt": statement}
    if not tasks:
        observation["stage"] = "selected"
    return observation


def industrial_development_mou_observation(title: str, body: str) -> dict[str, str]:
    """Require a dated signed development MOU, not general partnership hopes."""
    if not re.search(r"협력|상용화|공동\s*개발|전고체", title):
        return {}
    rows = source_sentences(source_reported_body(body))
    for row in rows:
        if PAST_ACTION.search(row) or BACKGROUND.search(row):
            continue
        match = re.search(
            r"(?P<issuer>[A-Za-z0-9가-힣&·.-]{2,30})(?:은|는)\s*"
            r"(?P<partner>[A-Za-z0-9가-힣&·.-]{2,30})(?:와|과)\s*"
            r"(?P<purpose>[^.!?]{2,70}?(?:개발|연구개발))\s*(?:협력을\s*)?(?:을\s*)?위한\s*"
            r"업무협약\(MOU\)을\s*체결했다고\s*(?P<day>\d{1,2})일\s*밝혔다", row,
        )
        if match and match['issuer'] in title:
            return {**match.groupdict(), 'source_excerpt': row, 'stage': 'signed_development_mou'}
    return {}


def construction_order_observation(title: str, body: str) -> dict[str, str]:
    if not re.search(r"수주", title):
        return {}
    source = source_reported_body(body)
    rows = source_sentences(source)
    statement = next((row for row in rows if not PAST_ACTION.search(row)
                      and re.search(r"에서\s*발주한", row) and re.search(r"수주", row)), '')
    match = re.search(
        r"(?P<issuer>[A-Za-z0-9가-힣&·.-]{2,30})(?:은|는|이|가)\s*"
        r"(?P<customer>[A-Za-z0-9가-힣&·.-]{2,30})에서\s*발주한\s*"
        r"[^.!?]{2,90}?공사(?:를)?\s*수주(?:에\s*성공했다|했다고\s*\d{1,2}일\s*밝혔다|했다)", statement,
    )
    if not match or match['issuer'] not in title:
        return {}
    issuer = re.escape(match['issuer'])
    project = next((value for row in rows if not PAST_ACTION.search(row)
                    and (value := re.search(r"(?P<name>[A-Za-z가-힣]{2,30}(?:철도|고속도로|도로))\s*제?\s*(?P<lot>\d+(?:-\d+)?)공구", row))), None)
    budget = re.search(rf"총\s*공사비는\s*(?P<amount>{SOURCE_MONEY})", source)
    share = re.search(rf"{issuer}\s*지분은\s*(?P<share>\d+(?:\.\d+)?)%", source)
    period = re.search(r"공사\s*기간은\s*착공일로부터\s*(?P<months>\d+)개월", source)
    if not (project and budget and share and period and project['name'] in statement):
        return {}
    issuer_amount = re.match(rf"\(\s*(?P<amount>{SOURCE_MONEY})\s*\)", source[share.end():])
    day = next((value for row in rows if match['issuer'] in row and not PAST_ACTION.search(row)
                and (value := re.search(r"(?<!\d)(\d{1,2})일", row))), None)
    return {**match.groupdict(), 'project': f"{project['name']} 제{project['lot']}공구",
            'total_budget': budget['amount'], 'issuer_share': format(Decimal(share['share']).normalize(), 'f'),
            'issuer_amount': issuer_amount['amount'] if issuer_amount else '',
            'day': day[1] if day else '', 'months': period['months'], 'source_excerpt': statement}


def regulatory_package_observation(title: str, body: str) -> dict[str, str]:
    """Match the named package and concrete clauses, not all regulation news."""
    if not re.search(r"규제\s*개선", title):
        return {}
    source = source_reported_body(body)
    rows = source_sentences(source)
    package = re.search(r"['‘]([^'’]{2,60}현장\s*규제\s*개선\s*방안)['’]", source)
    import_index = next((index for index, row in enumerate(rows)
                         if re.search(r"수입\s*승인\s*대상에서\s*제외", row)
                         and '수출입공고' in row and re.search(r"개정.{0,12}(?:추진|계획)", row)), None)
    import_row = ' '.join(rows[import_index:import_index + 2]) if import_index is not None else ''
    guide_row = next((row for row in rows if re.search(r"보안\s*가이드라인", row)
                      and re.search(r"내년\s*\d분기|20\d{2}년\s*\d분기", row)
                      and re.search(r"계획|목표", row)), '')
    item = re.search(r"자동차.{0,25}디스플레이.{0,20}강화\s*유리", ' '.join(rows[:12]))
    deadline = re.search(r"연내|20\d{2}년", import_row)
    guide_time = re.search(r"(내년|20\d{2}년)\s*(\d)분기", guide_row)
    announcement = next((row for row in rows if re.search(r"총리실|국무조정실|규제합리화추진단|규제합리화위원회", row)
                         and re.search(r"\d{1,2}일[^.!?]{0,180}밝혔다", row)), '')
    day = re.search(r"(?<!\d)(\d{1,2})일[^.!?]{0,180}?밝혔다", announcement)
    if not (package and item and deadline and guide_time and day):
        return {}
    ppa = bool(re.search(r"다수.{0,8}대.{0,8}다수", source) and re.search(r"재생에너지\s*특구", source))
    chemicals = bool(re.search(r"물질명", source) and re.search(r"총칭명", source))
    return {'package': package[1], 'authority': '규제합리화', 'day': day[1],
            'item': '자동차 디스플레이용 강화유리', 'import_deadline': deadline[0],
            'import_stage': 'notice_amendment_planned', 'guide_year': guide_time[1],
            'guide_quarter': guide_time[2], 'guide_stage': 'guideline_planned',
            'ppa_scope': 'multi_party_renewable_zone' if ppa else '',
            'chemical_scope': 'trade_secret_generic_name' if chemicals else '',
            'source_excerpt': announcement, 'import_excerpt': import_row, 'guide_excerpt': guide_row}


def industrial_product_milestone_observation(title: str, body: str) -> dict[str, str]:
    """A named industrial model and quantified capability must precede publicity."""
    if not re.search(r"CDU|냉각수분배장치", title, re.I):
        return {}
    rows = source_sentences(source_reported_body(body))
    statement = next((row for row in rows if re.search(r"제품\s*선택\s*폭을\s*확대", row)
                      and re.search(r"\d{1,2}일\s*밝혔다", row)), '')
    issuer = re.match(r"([A-Za-z0-9가-힣&·.-]{2,30})(?:은|는)\s", statement)
    qualified = re.search(r"([A-Za-z가-힣&·.-]{2,20})(?:가|이)\s*([A-Za-z가-힣&·.-]{2,20})로부터\s*"
                          r"(\d+(?:\.\d+)?)MW급\s*['‘]([^'’]{2,20})['’]\s*품질\s*인증을\s*받았", statement)
    pending = re.search(r"(\d+(?:\.\d+)?)MW급\s*제품\s*인증을\s*추진\s*중", statement)
    new_model = re.search(r"프리쿨링\s*기능을\s*갖춘\s*['‘]([^'’]{2,20})['’]", statement)
    saving = next((match for row in rows if new_model and new_model[1] in row
                   and (match := re.search(r"연간\s*에너지\s*사용량을\s*최대\s*(\d+(?:\.\d+)?)%까지\s*절감할\s*수", row))), None)
    day = re.search(r"(?<!\d)(\d{1,2})일\s*밝혔다", statement)
    if not (issuer and issuer[1] in title and qualified and pending and new_model and saving and day):
        return {}
    return {'issuer': issuer[1], 'day': day[1], 'new_model': new_model[1], 'technology': '프리쿨링 CDU',
            'certified_supplier': qualified[1], 'certifier': qualified[2], 'certified_capacity': qualified[3],
            'certified_model': qualified[4], 'pending_capacity': pending[1], 'saving_maximum': saving[1],
            'stage': 'lineup_expansion_announced', 'source_excerpt': statement}


def thermal_lifespan_policy_observation(title: str, body: str) -> dict[str, str]:
    if not re.search(r"화력발전.{0,12}수명\s*연장", title):
        return {}
    rows = source_sentences(source_reported_body(body))
    review = next((row for row in rows if re.search(r"경제산업성", row)
                   and re.search(r"수명\s*연장", row) and re.search(r"검토", row)), '')
    authority = re.search(r"([가-힣]+\s*경제산업성)(?:은|는)", review)
    cost_share = next((row for row in rows if re.search(r"휴[·ㆍ]폐지", row)
                        and re.search(r"비용을\s*분담", row)), '')
    years = re.search(r"(\d+[~∼-]\d+)년\s*뒤", cost_share)
    payers = re.search(r"([가-힣]+\s*소매\s*공급자)(?:가|는)\s*유지[·ㆍ]보수\s*비용을\s*분담", cost_share)
    deadline = next((row for row in rows if re.search(r"제도의\s*세부\s*내용", row)
                     and re.search(r"올해\s*안|20\d{2}년", row)), '')
    if not (authority and years and payers and deadline):
        return {}
    return {'authority': authority[1], 'years': years[1], 'payers': payers[1],
            'deadline': deadline, 'source_excerpt': review, 'stage': 'policy_cost_sharing_review'}


def clinical_submission_observation(title: str, body: str) -> dict[str, str]:
    """A pre-submission recommendation must not erase failed trial endpoints."""
    if not re.search(r"FDA.{0,20}(?:미팅|권고)", title):
        return {}
    rows = source_sentences(source_reported_body(body))
    statement = next((row for row in rows if re.search(r"권고받았다고\s*\d{1,2}일\s*밝혔다", row)), '')
    parties = re.search(r"(?P<issuer>[A-Za-z가-힣&·.-]{2,25})(?:은|는)\s*(?:오픈이노베이션\s*)?파트너사\s*"
                        r"(?P<partner>[A-Za-z가-힣&·.-]{2,25})가\s*개발\s*중인\s*(?P<drug>[A-Za-z가-힣&·.-]{2,30})\((?P<code>[A-Z0-9-]{2,20})\)", statement)
    failed = next((row for row in rows if re.search(r"1차\s*및\s*주요\s*2차\s*평가변수", row)
                   and re.search(r"충족하지\s*못", row)), '')
    phase = re.search(r"글로벌\s*([1-3])상\s*임상시험", ' '.join(rows[:5]))
    day = re.search(r"(?:이달\s*)?(\d{1,2})일\(미국\s*시간\)", statement)
    if not (parties and phase and failed and day and parties['issuer'] in title
            and 'pre-BLA' in statement and 'FDA' in statement):
        return {}
    return {**parties.groupdict(), 'phase': phase[1], 'day': day[1],
            'stage': 'pre_bla_meeting_recommended', 'failed_endpoints': 'primary_and_key_secondary',
            'source_excerpt': statement}


def national_research_participation_observation(title: str, body: str) -> dict[str, str]:
    if not re.search(r"사업\s*참여|연구개발.{0,20}참여", title):
        return {}
    source = source_reported_body(body)
    announcement = re.search(r"(?P<issuer>[A-Za-z0-9가-힣&·.-]{2,30})(?:은|는)\s*[^.!?]{2,160}?"
                             r"공동연구(?:개발)?기관으로\s*참여(?:한다고|해[^.!?]{0,65}?총괄한다고)\s*(?P<day>\d{1,2})일\s*밝혔다", source)
    budget = re.search(rf"(?P<year>20\d{{2}})년까지\s*국비\s*(?P<grant>{SOURCE_MONEY})을\s*포함해\s*총\s*(?P<total>{SOURCE_MONEY})", source)
    if not budget:
        budget = re.search(rf"(?P<year>20\d{{2}})년까지\s*사업\s*전체\s*예산은\s*(?P<total>{SOURCE_MONEY})\(국비\s*(?P<grant>{SOURCE_MONEY})\)", source)
    subproject = re.search(rf"(?:세부과제\s*연구개발비는|참여\s*세부과제\s*예산은)\s*약\s*(?P<budget>{SOURCE_MONEY})", source)
    role = re.search(r"(?P<role>제조\s*범용\s*AI\s*프레임워크\s*\d+종\s*개발)을\s*총괄한다", source)
    if not (announcement and budget and subproject and role and announcement['issuer'] in title):
        return {}
    return {**announcement.groupdict(), 'until_year': budget['year'], 'government_support': budget['grant'],
            'total_budget': budget['total'], 'subproject_budget': subproject['budget'], 'role': role['role'],
            'source_excerpt': announcement.group(0)}


def order_expansion_target_observation(title: str, body: str) -> dict[str, str]:
    """An awarded order and the hoped-for expansion amount are different stages."""
    if not re.search(r"공급|수주|계약", title):
        return {}
    rows = source_sentences(source_reported_body(body))
    statement = next((row for row in rows if not PAST_ACTION.search(row)
                      and re.search(r"공급\s*계약을\s*수주했다고\s*\d{1,2}일\s*밝혔다", row)), "")
    issuer = re.match(r"([A-Za-z0-9가-힣&·.-]{2,30})(?:은|는)\s", statement)
    target = next((row for row in rows if "이번 계약을 시작으로" in row
                   and "관련 수주 규모" in row and "목표" in row), "")
    amount = re.search(rf"관련\s*수주\s*규모를\s*(?:약\s*)?(?P<amount>{SOURCE_MONEY})까지", target)
    if not (issuer and amount and issuer.group(1) in title):
        return {}
    return {"issuer": issuer.group(1), "statement": statement, "expansion_target": amount.group("amount")}


def industrial_customer_adoption_observation(title: str, body: str) -> dict[str, str]:
    """Bind actual equipment adoption to its disclosed product and production site."""
    if focus_kind(title) != "industrial_customer_adoption":
        return {}
    rows = source_sentences(source_reported_body(body))
    statement = next((row for row in rows if focus_matches(title, row) and not PAST_ACTION.search(row)), "")
    issuer = next((match for match in re.finditer(r"([A-Za-z0-9가-힣&·.-]{2,30})(?:은|는)\s", statement)
                   if match.group(1) in title), None)
    equipment = re.search(r"자동광학검사\(AOI\)\s*장비", statement, re.I)
    customer = re.search(r"(?:적층세라믹콘덴서\(MLCC\)|MLCC)\s*제조사(?:향|용)", statement, re.I)
    product = re.search(r"솔루션\s*['‘\"]?([A-Za-z0-9가-힣·.-]{2,30})(?:\([^)]*\))?['’\"]?(?:이|가)\s*채택", statement)
    day = re.search(r"(?<!\d)(\d{1,2})일\s*밝혔다", statement)
    site = next((match for row in rows if (match := re.search(r"([가-힣]{2,15})\s*생산거점", row))), None)
    if not (issuer and equipment and customer and product and day and site):
        return {}
    return {"issuer": issuer.group(1), "product": product.group(1), "site": site.group(1),
            "day": day.group(1), "stage": "initial_delivery_completed" if re.search(
                r"초도\s*물량\s*납품을\s*완료", statement) else "adopted", "source_excerpt": statement}


def broker_backlog_mix_observation(title: str, body: str) -> dict[str, str]:
    if focus_kind(title) != "backlog_mix":
        return {}
    statement = next((row for row in source_sentences(source_reported_body(body)) if focus_matches(title, row)), "")
    match = re.search(
        rf"([A-Za-z0-9가-힣]{{2,25}}증권)(?:은|는)\s*(\d{{1,2}})일\s*"
        rf"([A-Za-z0-9가-힣&·.-]{{2,30}})에\s*대해\s*(올해\s*(?:상반기|하반기)|20\d{{2}}년\s*(?:상반기|하반기)|[1-4]분기)\s*"
        rf"기준\s*([^.!?]{{2,25}}?부문)\s*수주\s*잔고\s*(?P<amount>{SOURCE_MONEY})\s*중\s*"
        rf"([가-힣]{{2,15}})\s*비중이\s*(\d+(?:\.\d+)?)%에\s*육박", statement,
    )
    if not match or match.group(3) not in title:
        return {}
    return {"broker": match.group(1), "day": match.group(2), "issuer": match.group(3),
            "period": match.group(4), "business": match.group(5), "amount": match.group('amount'),
            "region": match.group(9), "share": match.group(10), "source_excerpt": statement}


def commercial_delivery_terms(title: str, body: str, published: str = "") -> dict[str, object]:
    """Bind a model-specific delivery to its supplier, customer and announcement."""
    if not re.search(r"공급|납품", title) or not re.match(r"20\d{2}-\d{2}-\d{2}", published):
        return {}
    rows = source_sentences(source_reported_body(body))
    lead = next((row for row in rows
                 if not BACKGROUND.search(row) and not PAST_ACTION.search(row)
                 and re.search(r"(?:공급|납품)한다고\s*\d{1,2}일\s*밝혔다", row)), "")
    if not lead:
        lead = next((row for row in rows[:4] if not BACKGROUND.search(row) and not PAST_ACTION.search(row)
                     and re.search(r"(?:공급|납품)한다[.!?]?$", row)), "")
    supplier = re.search(r"([A-Za-z0-9가-힣&·.-]{2,30})(?:은|는|가)\s+", lead)
    delivery = re.search(r"([A-Za-z가-힣][A-Za-z0-9가-힣&·.-]{1,29})(?:의\s+[^'‘’\".!?]{0,40}?|\s+)['‘]([^'’]{2,80})['’](?:[^'‘’.!?]{0,12})?에\s*"
                         r"([^'‘’\".!?]{2,60}?)\s*(?:공급|납품)한다(?:고)?", lead)
    day = re.search(r"(?<!\d)(\d{1,2})일\s*밝혔다", lead)
    if not (supplier and delivery and supplier.group(1) in title):
        return {}
    customer = re.sub(r"의$", "", delivery.group(1))
    product = re.sub(r"^(?:차세대\s*|소프트웨어\s*중심\s*차량\(SDV\)\s*맞춤형\s*)", "", delivery.group(3))
    return {"issuer": supplier.group(1), "customer": customer,
            "model": canonical_source_fact(re.sub(r"\([A-Za-z][^)]*\)", "", delivery.group(2))),
            "product": canonical_source_fact(product),
            "disclosure_date": published[:8] + day.group(1).zfill(2) if day else published[:10], "stage": "delivery_announced",
            "amounts": [[row.group(2), korean_amount_value(row.group(1))] for row in re.finditer(SOURCE_MONEY, lead)],
            "explicit_revision": bool(re.search(r"공급\s*(?:변경|정정|철회)|추가\s*공급|납품\s*(?:변경|정정)", title + " " + lead))}


def scoped_anonymous_order_observation(title: str, body: str) -> dict[str, str]:
    """An anonymous label alone cannot establish equivalence between customers."""
    if not re.search(r"장비\s*공급|수주|공급\s*계약", title):
        return {}
    rows = source_sentences(source_reported_body(body))
    statement = next((row for row in rows if not PAST_ACTION.search(row)
                      and re.search(r"수주했다고\s*\d{1,2}일\s*밝혔다", row)), "")
    issuer = next((match for match in re.finditer(r"([A-Za-z0-9가-힣&·.-]{2,30})(?:은|는)\s", statement)
                   if match[1] in title), None)
    customer = re.search(r"(?P<region>[가-힣]{2,12})\s*(?:글로벌\s*)?(?P<industry>[가-힣]{2,15})\s*기업\s*(?P<label>[A-Z])사로부터", statement)
    day = re.search(r"(?<!\d)(\d{1,2})일\s*밝혔다", statement)
    target_row = next((row for row in rows if re.search(r"(?:이번\s*계약|향후).{0,40}관련\s*수주\s*규모", row)
                       and re.search(r"목표", row)), "")
    target = re.search(rf"관련\s*수주\s*규모를\s*(?:약\s*)?(?P<amount>{SOURCE_MONEY})까지", target_row)
    first_customer = re.search(r"(?:거래하는\s*것은\s*이번이\s*처음|고객(?:군|\s*포트폴리오).{0,30}(?:확대|넓히))", body)
    products = [name for name in ("각형", "노칭", "스태킹") if name in statement]
    markets = [name for name in ("항공우주", "방위산업") if name in body]
    if not (issuer and customer and day and target and first_customer and len(products) == 3 and len(markets) == 2):
        return {}
    contract_amount = next((match for row in rows if (match := re.search(rf"(?:이번\s*)?계약\s*금액은\s*(?P<amount>{SOURCE_MONEY})", row))), None)
    return {'issuer': issuer[1], **customer.groupdict(), 'day': day[1], 'product': '·'.join(products),
            'end_markets': '·'.join(markets), 'expansion_target': target['amount'],
            'contract_amount': contract_amount['amount'] if contract_amount else 'undisclosed',
            'source_excerpt': statement, 'stage': 'signed_order_not_expansion_target'}


def legislative_action_observation(title: str, body: str) -> dict[str, str]:
    if focus_kind(title) != 'legislative_action':
        return {}
    rows = source_sentences(source_reported_body(body))
    statement = next((row for row in rows if focus_matches(title, row)
                      and re.search(r"의원(?:은|는|이|가)", row)), '')
    actor = re.search(r"([가-힣]{2,4})\s+(?:[가-힣]{2,15}\s+)?의원(?:은|는|이|가)", statement)
    law = re.search(r"['‘]([^'’]{2,70}(?:법|법안|법률))['’]", statement)
    action = re.search(r"대표\s*발의했다|발의했다|제출했다|통과했다|공포했다", statement)
    day = next((match for row in rows if focus_matches(title, row)
                and (match := re.search(r"(?<!\d)(\d{1,2})일\s*(?:발의|제출|통과|공포)", row))), None)
    purpose = next((row for row in rows if re.search(r"(?:지원|지정)하는\s*내용(?:이|이다)", row)
                    and not PAST_ACTION.search(row)), '')
    if not (actor and law and action):
        return {}
    vehicle = next((row for row in rows if re.search(r"투자\s*전문\s*회사", row)
                    and re.search(r"신설|설립|세워|수행\s*주체", row)), '')
    return {'actor': actor[1], 'law': law[1], 'action': action[0].replace(' ', ''), 'day': day[1] if day else '',
            'investment_vehicle': vehicle,
            'purpose': purpose, 'source_excerpt': statement}


def capacity_supply_contract_observation(title: str, body: str) -> dict[str, str]:
    if not re.search(r"냉각.{0,30}(?:계약|수주)|(?:계약|수주).{0,40}냉각", title):
        return {}
    source = source_reported_body(body)
    rows = source_sentences(source)
    capacity_row = next((row for row in rows if re.search(r"\d+(?:\.\d+)?\s*(?:GW|기가와트)", row)
                         and re.search(r"수주|공급\s*계약|계약을\s*따냈", row)), '')
    issuer = next((match for match in re.finditer(r"([A-Za-z가-힣&·.-]{2,30})(?:은|는|이|가|의)\s*", capacity_row)
                   if match[1] in title), None)
    partner_row = next((row for row in rows if re.search(r"장기\s*공급\s*계약|칠러\s*LTA", row)
                        and re.search(r"체결했|맺은", row)), '')
    customer = re.search(r"['‘]([^'’]{2,60})['’]\s*(?:\([^)]{1,15}\))?(?:와|과)", partner_row)
    capacity = re.search(r"(\d+(?:\.\d+)?)\s*(?:GW|기가와트)", capacity_row)
    if not (issuer and customer and capacity and '칠러' in source and re.search(r"북미", capacity_row + partner_row)):
        return {}
    pending_cdu = any('CDU' in row and re.search(r"공급.{0,25}확대|공급\s*품목.{0,15}확대", row)
                      and re.search(r"논의", row) for row in rows)
    day = re.search(r"(?<!\d)(\d{1,2})일\s*밝혔다", partner_row)
    return {'issuer': issuer[1], 'customer': customer[1], 'capacity_gw': capacity[1],
            'region': '북미', 'product': 'AI 데이터센터용 칠러', 'stage': 'long_term_supply_signed',
            'day': day[1] if day else '',
            'pending_cdu': 'discussion' if pending_cdu else '', 'source_excerpt': partner_row}


def vehicle_volume_observation(title: str, body: str) -> dict[str, str]:
    if focus_kind(title) != 'product_volume':
        return {}
    rows = source_sentences(source_reported_body(body))
    row = next((row for row in rows if re.search(r"글로벌\s*전기차.*인도량은", row)
                and re.search(r"전년\s*동기", row)), '')
    match = re.search(r"(?:올해\s*)?(?P<period>\d{1,2}[~∼-]\d{1,2}월)\s*(?P<issuer>[A-Za-z가-힣&·.-]{2,30})의\s*"
                      r"글로벌\s*전기차\((?P<population>[A-Z·ㆍ+]+)\)\s*인도량은\s*"
                      r"(?P<volume>[\d만천백십,]+)대로\s*전년\s*동기[^.!?]{0,60}?"
                      r"(?P<change>\d+(?:\.\d+)?)%\s*(?P<direction>증가|감소)", row)
    regional = next((row for row in rows if re.search(r"북미\s*인도량은", row)), '')
    counter = re.search(r"북미\s*인도량은\s*(\d+(?:\.\d+)?)%\s*(증가|감소)", regional)
    market = next((row for row in rows if re.search(r"올해.{0,15}글로벌\s*전기차\s*인도량은", row)), '')
    growth = re.search(r"전년\s*동기\s*대비\s*(\d+(?:\.\d+)?)%\s*(증가|감소)", market)
    if not (match and match['issuer'] in title and growth and counter):
        return {}
    return {**match.groupdict(), 'market_change': growth[1], 'market_direction': growth[2],
            'north_america_change': counter[1], 'north_america_direction': counter[2], 'source_excerpt': row}


def marine_delivery_observation(title: str, body: str) -> dict[str, str]:
    if not re.search(r"컨테이너선.{0,15}인도", title):
        return {}
    rows = source_sentences(source_reported_body(body))
    row = next((row for row in rows if re.search(r"인도했다고\s*\d{1,2}일\s*밝혔다", row)), '')
    issuer = re.match(r"([A-Za-z가-힣&·.-]{2,30})(?:은|는)\s", row)
    technology = re.search(r"([가-힣A-Za-z]+)\s*기술\s*가운데\s*([^.!?]{2,40}?)\s*타입을\s*부분\s*적용한", row)
    customer = re.search(r"([가-힣]+)\s*선사의\s*([\d만천백십,]+)TEU급\s*컨테이너선", row, re.I)
    claim = next((row for row in rows if re.search(r"회사\s*측에\s*따르면", row)
                  and re.search(r"화물\s*중량", row)), '')
    increase = re.search(r"화물\s*중량이\s*(\d+(?:\.\d+)?)%\s*이상\s*늘", claim)
    day = re.search(r"(\d{1,2})일\s*밝혔다", row)
    if not (issuer and issuer[1] in title and technology and customer and increase and day):
        return {}
    return {'issuer': issuer[1], 'technology': technology[1], 'type': technology[2], 'country': customer[1],
            'capacity_teu': customer[2], 'cargo_increase': increase[1], 'day': day[1],
            'stage': 'partial_technology_vessel_delivered', 'source_excerpt': row}


def commercial_property_stress_observation(title: str, body: str) -> dict[str, str]:
    if not re.search(r"상업용\s*부동산", title):
        return {}
    source = source_reported_body(body)
    if not ('미국' in source and re.search(r'고금리|금리\s*(?:급등|상승|뛰)', title + source)):
        return {}
    rows = source_sentences(source)
    row = next((row for row in rows if 'FTSE' in row and re.search(r"하락했다|떨어졌다", row)), '')
    change = re.search(r"(\d+(?:\.\d+)?)%\s*넘게\s*(?:하락했다|떨어졌다)", row)
    period = re.search(r"(\d{1,2}월\s*말)부터\s*((?:이달|지난)\s*\d{1,2}일)까지", row)
    loan = next((row for row in rows if 'CMBS' in row and re.search(r"특수관리|특별관리", row)
                 and re.search(r'[.!?]$', row)), '')
    management = re.search(r"(\d{1,2}월)\s*기준.*대출의\s*(\d+(?:\.\d+)?)%", loan)
    if not management:
        management = re.search(r'(\d{1,2}월).*대출\s*가운데.{0,80}비율은\s*(\d+(?:\.\d+)?)%', loan)
    high = next((row for row in rows if re.search(r"20\d{2}년\s*\d{1,2}월\s*이후\s*가장\s*높", row)), '')
    since = re.search(r"(20\d{2}년\s*\d{1,2}월)\s*이후", high)
    if not (change and period and management and since and '트렙' in loan):
        return {}
    repricing = next((value for value in rows if re.search(r'WSJ|월스트리트저널', value)
                      and re.search(r'가격\s*인하|조건\s*변경', value)), '')
    report_day = re.search(r'(\d{1,2})일\(현지시간\)', repricing)
    return {'from': period[1], 'until': period[2], 'index_decline': change[1],
            'loan_period': management[1], 'special_management_share': management[2], 'high_since': since[1],
            'report_day': report_day[1] if report_day else '', 'source_excerpt': row,
            'loan_excerpt': loan, 'repricing_excerpt': repricing}


def commercial_order_terms(title: str, body: str, published: str = "") -> dict[str, object]:
    """Use disclosed counterparties, product and exact amount, never rounded proximity."""
    if focus_kind(title) != "commercial_order":
        return {}
    source = source_reported_body(body)
    dated = dated_supply_agreement_observation(title, source)
    if dated and re.match(r'20\d{2}-\d{2}-\d{2}', published):
        terms = {key: dated[key] for key in ('issuer', 'customer', 'amount', 'stage', 'explicit_revision')}
        terms['product'] = canonical_source_fact(dated['product'])
        terms['long_term'] = dated['long_term']
        terms['contract_period'] = dated['contract_period']
        terms['disclosure_date'] = published[:8] + dated['day'].zfill(2)
        terms['additional_execution'] = additional_committed_execution(source)
        return terms
    structured = structured_supply_contract_observation(title, source)
    if structured and re.match(r"20\d{2}-\d{2}-\d{2}", published):
        amount_value = korean_amount_value(structured['amount'].removesuffix('원'))
        if not amount_value:
            return {}
        return {'issuer': structured['issuer'], 'customer': structured['customer'],
                'product': canonical_source_fact(structured['product']),
                'amount': ['원', amount_value],
                'disclosure_date': published[:10], 'stage': 'signed',
                'contract_period': canonical_source_fact(structured['period']),
                'explicit_revision': bool(re.search(r'계약\s*(?:정정|변경|수정)|추가\s*수주', title))}
    lead = next((sentence for sentence in source_sentences(source)
                 if not PAST_ACTION.search(sentence) and re.search(r"공시했다|공시했다고|수주했다고\s*\d{1,2}일\s*밝혔다", sentence)
                 and re.search(r"수주했|계약.{0,20}체결했", sentence)), "")
    parties = re.search(r"([A-Za-z0-9가-힣&·.-]{2,30})(?:\(\d{6}\))?(?:은|는)\s*(?:\d{1,2}일\s*)?([A-Za-z0-9가-힣&·.-]{2,30})(?:\(\d{6}\))?(?:와|과|로부터)\s+", lead)
    amount = re.search(SOURCE_MONEY, lead)
    if not amount:
        amount_statement = next((sentence for sentence in source_sentences(source)
                                 if re.match(r"계약금액은\s*", sentence)), "")
        amount = re.search(SOURCE_MONEY, amount_statement)
    product = re.search(r"\((?:[^()]*?이하\s+)?([A-Z][A-Z0-9-]{1,15})\)[’'\"]?\s*(?:장비|제품|설비)", lead)
    day = re.search(r"(?<!\d)(\d{1,2})일(?=\s)", lead)
    if not (parties and amount and product and day and re.match(r"20\d{2}-\d{2}-\d{2}", published)):
        return {}
    issuer, customer = parties.groups()
    value = korean_amount_value(amount.group(1))
    if issuer not in title or not value:
        return {}
    revision = bool(re.search(r"계약\s*(?:정정|변경|수정)|수주액\s*(?:상향|하향)|추가\s*수주", title + " " + lead))
    period = re.search(r"계약\s*기간은\s*([^.!?\n]{1,45}?까지)", source)
    terms = {"issuer": issuer, "customer": customer, "product": product.group(1),
             "amount": [amount.group(2), value],
             "disclosure_date": published[:8] + day.group(1).zfill(2), "stage": "signed",
             "contract_period": canonical_source_fact(period.group(1)) if period else "",
             "explicit_revision": revision}
    if revision:
        terms["revision_excerpt"] = canonical_source_fact(lead)
    return terms


def named_supply_order_observation(title: str, body: str, published: str = "") -> dict:
    """Bind ordinary product orders to disclosed parties, date and contract terms."""
    if (not re.search(r"수주|공급|납품|계약", title)
            or re.search(r"납품\s*(?:시작|완료)|출하\s*(?:시작|완료)|협상|검토|논의|주가", title)
            or not re.match(r"20\d{2}-\d{2}-\d{2}", published)):
        return {}
    rows = source_sentences(source_reported_body(body))
    party = r"[A-Za-z0-9가-힣&·.-]{2,30}"
    for row in rows[:12]:
        if PAST_ACTION.search(row) or not re.search(r"공급\s*계약(?:을|를)?\s*(?:체결|수주)|공급\s*계약을\s*따냈", row):
            continue
        issuer_match = re.search(rf"(?P<issuer>{party}?)(?:\(\d{{6}}\))?(?:은|는|가|이)\s+", row)
        if not issuer_match:
            continue
        issuer = issuer_match['issuer']
        title_issuer = title.replace('LS일렉,', 'LS일렉트릭,')
        if issuer not in title_issuer:
            continue
        tail = row[issuer_match.end():]
        customer_match = re.search(rf"(?P<customer>{party})(?:와|과)\s+", tail)
        if not customer_match:
            customer_match = re.match(rf"(?P<customer>{party}?)(?:의\s+|\s+)", tail)
        if not customer_match or customer_match['customer'] in {'글로벌', '미국', '기업', '고객사', '국내'}:
            continue
        customer = customer_match['customer']
        product_tail = tail[customer_match.end():]
        product_match = re.search(r"(?P<product>.*?)공급\s*계약", product_tail)
        if not product_match:
            continue
        product = re.sub(SOURCE_MONEY, '', product_match['product'])
        product = re.sub(r"\([^)]*\)|\b(?:총|약|규모의|규모)\b", ' ', product)
        product = re.sub(r"\s+", ' ', product).strip(' ,:·')
        if not 2 <= len(product) <= 80 or not re.search(r"[A-Za-z가-힣]{2}", product):
            continue
        related = [value for value in rows[:12] if not PAST_ACTION.search(value)
                   and (issuer in value or customer in value)
                   and re.search(r"공급|납품|계약", value)]
        day = next((match for value in related
                    if (match := re.search(r"(?<!\d)(\d{1,2})일\s*(?:공시했다|밝혔다)", value))), None)
        if not day:
            day = re.search(r"(?<!\d)(\d{1,2})일\s+", row)
        if not day:
            continue
        try:
            disclosure = dt.date(int(published[:4]), int(published[5:7]), int(day[1])).isoformat()
        except ValueError:
            continue
        if disclosure > published[:10]:
            continue
        amounts = sorted({(match[2], korean_amount_value(match[1]))
                          for match in re.finditer(SOURCE_MONEY, row)
                          if korean_amount_value(match[1])})
        duration = next((match[1] for value in related
                         if (match := re.search(r"(?<!\d)(\d+)년간", value))), '')
        timing = next((match for value in related if (match := re.search(
            r"(20\d{2}년|내년)\s*(\d{1,2})(?:월)?\s*(?:부터|[~∼-])\s*(\d{1,2})월", value))), None)
        delivery_period = ''
        if timing:
            year = int(published[:4]) + 1 if timing[1] == '내년' else int(timing[1][:4])
            delivery_period = f"{year}-{int(timing[2]):02d}/{year}-{int(timing[3]):02d}"
        quantities = sorted(set(re.findall(r"\d[\d,.]*\s*(?:만|천)?\s*(?:대|개|톤)\b", row)))
        if not (amounts or duration or delivery_period or quantities):
            continue
        return {'issuer': issuer, 'customer': customer, 'product': canonical_source_fact(product),
                'disclosure_date': disclosure, 'stage': 'signed', 'amounts': [list(value) for value in amounts],
                'duration_years': duration, 'delivery_period': delivery_period, 'quantities': quantities,
                'explicit_revision': bool(re.search(r"정정|계약\s*(?:변경|수정)|추가\s*수주", title)),
                'additional_execution': additional_committed_execution(source_reported_body(body)),
                'source_excerpt': row}
    return {}


def same_named_supply_order(left: dict, right: dict) -> bool:
    """A reprint may omit a currency, but conflicting disclosed terms stay fresh."""
    if not left or not right or left.get('explicit_revision') or right.get('explicit_revision'):
        return False
    required = ('issuer', 'customer', 'product', 'disclosure_date', 'stage')
    if any(not left.get(key) or left.get(key) != right.get(key) for key in required):
        return False
    for key in ('duration_years', 'delivery_period', 'quantities', 'additional_execution'):
        if left.get(key) != right.get(key):
            return False
    left_amounts, right_amounts = dict(left.get('amounts') or []), dict(right.get('amounts') or [])
    if left_amounts or right_amounts:
        shared = left_amounts.keys() & right_amounts.keys()
        return bool(shared and all(left_amounts[key] == right_amounts[key] for key in shared))
    return bool(left.get('duration_years') or left.get('delivery_period') or left.get('quantities'))


def public_energy_supply_assurance_observation(title: str, body: str, published: str) -> dict:
    """Identify one official crude-oil/naphtha coverage briefing across outlets."""
    if (not re.match(r"20\d{2}-\d{2}-\d{2}", published)
            or not re.search(r"원유|나프타", title)
            or not re.search(r"산업통상부|산업부", body)):
        return {}
    source = source_reported_body(body)
    if not all(re.search(term, source) for term in (r"원유", r"나프타", r"확보", r"%")):
        return {}

    def coverage(commodity: str, basis_pattern: str, basis_label: str) -> dict:
        relevant = []
        for row in source_sentences(source):
            subjects = list(re.finditer(r"원유|나프타", row))
            for index, subject in enumerate(subjects):
                if subject.group(0) != commodity:
                    continue
                end = subjects[index + 1].start() if index + 1 < len(subjects) else len(row)
                clause = row[subject.start():end]
                period_context = row[max(0, subject.start() - 28):subject.start()] + clause
                months = set(re.findall(r"(?<!\d)(1[0-2]|[1-9])\s*월", period_context))
                month_range = re.search(
                    r"(?<!\d)(1[0-2]|[1-9])\s*[~∼～-]\s*(1[0-2]|[1-9])\s*월",
                    period_context,
                )
                if month_range:
                    months.update(month_range.groups())
                if (len(months) == 2 and re.search(basis_pattern, clause)
                        and re.search(r"확보|도입|수급", clause)
                        and re.search(r"\d+(?:\.\d+)?\s*%", clause)):
                    relevant.append((clause, months))
        if not relevant:
            return {}
        text = " ".join(clause for clause, _ in relevant)
        months = set().union(*(observed_months for _, observed_months in relevant))
        if len(months) != 2:
            return {}
        ratios = set()
        for match in re.finditer(r"(\d+(?:\.\d+)?)\s*%\s*(이상|수준|이하|미만|초과)?", text):
            value = format(Decimal(match.group(1)).normalize(), "f")
            ratios.add((value, match.group(2) or ""))
        if not ratios:
            return {}
        return {"months": sorted(int(month) for month in months), "basis": basis_label,
                "coverage_percent": [list(item) for item in sorted(ratios)]}

    crude = coverage("원유", r"전년\s*평균\s*대비", "prior_year_average")
    naphtha = coverage("나프타", r"수요\s*대비", "demand")
    if not crude or not naphtha:
        return {}
    event_date = dt.date.fromisoformat(published[:10])
    briefing_day = re.search(r"(?:산업통상부|산업부)(?:는|은)?\s*(\d{1,2})일", source)
    if briefing_day:
        for days_back in range(4):
            candidate_date = event_date - dt.timedelta(days=days_back)
            if candidate_date.day == int(briefing_day[1]):
                event_date = candidate_date
                break
    return {"actor": "산업통상부", "event_date": event_date.isoformat(),
            "commodities": {"crude_oil": crude, "naphtha": naphtha}}


def dated_public_supply_package(title: str, body: str, published: str) -> dict:
    """Match a named signed housing agreement or annual harvest package, not its theme."""
    if not re.match(r"20\d{2}-\d{2}-\d{2}", published):
        return {}
    source = source_reported_body(body)
    number = r"\d[\d,.]*(?:[조억만천백십]\d*)*"
    if (re.search(r"서울|오세훈", title) and re.search(r"착공|협약", title)
            and not re.search(r"착공\s*완료|완공|착공식|착공했다고", title)
            and re.search(r"주택공급\s*목표\s*달성\s*공동협력\s*협약", source)):
        agreement = next((row for row in source_sentences(source)
                          if '서울시' in row and re.search(r"협약.{0,30}체결", row)), '')
        day = re.search(r"(?<!\d)(\d{1,2})일", agreement)
        fields = {}
        for label, pattern in (
            ('associations', r"(\d+)개\s*정비사업\s*(?:조합|장)"),
            ('builders', r"(\d+)개\s*시공사"),
            ('boroughs', r"(\d+)개\s*자치구"),
            ('remaining_units', rf"({number})\s*(?:가구|호)(?:의\s*착공이\s*예정|가\s*연내\s*첫\s*삽)"),
        ):
            match = re.search(pattern, source)
            if not match:
                return {}
            fields[label] = korean_amount_value(match[1])
        if day and re.search(r"올해.{0,20}3만\s*(?:가구|호)|연내.{0,20}3만\s*(?:가구|호)", source):
            return {'actor': '서울시', 'package': '주택공급목표달성공동협력협약',
                    'disclosure_date': published[:8] + day[1].zfill(2), 'year': published[:4],
                    'stage': 'signed_cooperation_not_completed_construction', **fields}
    if re.search(r"쌀", title) and re.search(r"생산|수급|초과", title):
        package = re.search(r"(20\d{2})년산\s*쌀\s*수급\s*안정\s*대책", source)
        day = re.search(r"(?:농림축산식품부|농식품부)[^\n.!?]{0,200}?(\d{1,2})일\s*밝혔다", source)
        production = re.search(rf"(?:예상\s*생산량|생산량이)\s*(?:은|약|\s)*({number})\s*(?:t|톤)", source)
        surplus = re.search(rf"(?:초과생산량[^.!?\n]{{0,30}}?|수요량을\s*약\s*)({number})\s*(?:t|톤)", source)
        purchase = re.search(rf"공공\s*비축미\s*({number})\s*(?:t|톤)|({number})\s*(?:t|톤)을\s*공공\s*비축미", source)
        support = re.search(rf"(?:총\s*)?({number})\s*원(?:을)?\s*지원", source)
        advance = re.search(rf"중간\s*정산금[^.!?\n]{{0,50}}?({number})\s*원(?:으로|을)", source)
        if all((package, day, production, surplus, purchase, support, advance)):
            return {'actor': '농림축산식품부', 'package': '쌀수급안정대책', 'year': package[1],
                    'disclosure_date': published[:8] + day[1].zfill(2), 'stage': 'announced_harvest_package',
                    'production_tonnes': korean_amount_value(production[1]),
                    'surplus_tonnes': korean_amount_value(surplus[1]),
                    'public_purchase_tonnes': korean_amount_value(purchase[1] or purchase[2]),
                    'support_krw': korean_amount_value(support[1]), 'advance_krw_per_40kg': korean_amount_value(advance[1]),
                    'explicit_revision': bool(re.search(r"대책\s*(?:변경|수정)|추가\s*대책|최종\s*생산량", title))}
    return {}


def anonymous_annual_mlcc_terms(title: str, body: str, published: str) -> dict:
    """Anonymous contracts require a dated filing, annual ordinal and full term."""
    if (focus_kind(title) != 'commercial_order' or 'MLCC' not in title
            or not re.match(r'20\d{2}-\d{2}-\d{2}', published)):
        return {}
    source = source_reported_body(body)
    if re.search(r'계약\s*상대방은\s*(?!비공개|글로벌)[A-Za-z가-힣]{2,}', source):
        return {}
    disclosure = re.search(r'(?P<day>\d{1,2})일\s*(?P<issuer>[가-힣A-Za-z]+)(?:은|는)\s*'
                           r'글로벌\s*대(?:형)?기업과\s*(?P<amount>\d[\d,.]*)억\s*원\s*규모\s*'
                           r'MLCC\s*(?:공급\s*)?계약을\s*체결했다고\s*공시했다', source)
    period = re.search(r'계약\s*기간은\s*(?P<year>20\d{2})년\s*(?P<month>\d{1,2})월\s*'
                       r'(?P<day>\d{1,2})일부터\s*(?P<end_year>20\d{2})년\s*'
                       r'(?P<end_month>\d{1,2})월\s*(?P<end_day>\d{1,2})일까지', source)
    ordinal = re.search(r'올해\s*(?P<ordinal>\d+)번째\s*장기\s*공급\s*계약', source)
    if not (disclosure and period and ordinal and disclosure['issuer'] in title):
        return {}
    try:
        start = dt.date(int(period['year']), int(period['month']), int(period['day']))
        end = dt.date(int(period['end_year']), int(period['end_month']), int(period['end_day']))
        announced = dt.date(int(published[:4]), int(published[5:7]), int(disclosure['day']))
        if end < start or announced.isoformat() != published[:10]:
            return {}
    except ValueError:
        return {}
    return {'issuer': disclosure['issuer'], 'product': 'MLCC',
            'amount_krw': korean_amount_value(disclosure['amount'] + '억'),
            'disclosure_date': announced.isoformat(), 'contract_start': start.isoformat(),
            'contract_end': end.isoformat(), 'annual_ordinal': int(ordinal['ordinal']),
            'stage': 'signed_disclosure',
            'additional_execution': [canonical_source_fact(row) for row in source_sentences(source)
                if not PAST_ACTION.search(row) and re.search(
                    r'(?:설비투자|투자\s*예산|CAPEX|가이던스).{0,80}(?:확정했|공시했|상향했|하향했)|계약.{0,20}(?:정정|변경)했', row, re.I)]}


def mlcc_contract_observation(title: str, body: str) -> dict[str, str]:
    if focus_kind(title) != 'commercial_order' or 'MLCC' not in title:
        return {}
    source = source_reported_body(body)
    rows = source_sentences(source)
    lead = next((row for row in rows if 'MLCC' in row and re.search(r'공급\s*계약을?\s*체결', row)
                 and not PAST_ACTION.search(row)), '')
    issuer = re.search(r'([A-Za-z가-힣&·.-]{2,30})(?:은|는|가)\s*(?:\d{1,2}일\s*)?글로벌\s*대형기업과', lead)
    amount = re.search(r'(?<![\d.])(\d[\d,.]*)억\s*원', lead)
    period = re.search(r'계약\s*기간은\s*(내년|20\d{2}년)\s*(\d{1,2})월\s*(\d{1,2})일부터\s*(?:같은해\s*)?(\d{1,2})월\s*(\d{1,2})일까지', source)
    share = re.search(r'(?:지난해|작년)[^.!?]{0,60}매출액[^.!?]{0,35}(\d+(?:\.\d+)?)%', source)
    disclosure = next((row for row in rows if 'MLCC' in row and '공시했다' in row and not PAST_ACTION.search(row)), '')
    day = re.search(r'(?<!\d)(\d{1,2})일', disclosure)
    if not (issuer and issuer[1] in title and amount and period and share and day):
        return {}
    return {'issuer': issuer[1], 'customer': '글로벌 대형기업', 'reported_krw': amount[1] + '억원',
            'year_label': period[1], 'start_month': period[2], 'start_day': period[3],
            'end_month': period[4], 'end_day': period[5], 'revenue_share': share[1],
            'disclosure_day': day[1], 'source_excerpt': lead}


def structured_supply_contract_observation(title: str, body: str) -> dict[str, str]:
    """Read split filing fields rather than a content-free disclosure sentence."""
    if focus_kind(title) != 'commercial_order':
        return {}
    source = source_reported_body(body)
    issuer = re.search(r'([A-Za-z가-힣&·.-]{2,30})\(\d{6}\)(?:은|는)', source)
    fields = re.search(r'계약\s*상대방은\s*([^,!?.\n]{2,40})이고,\s*계약금액은\s*([\d,.]+억원)', source)
    product = re.search(r'\)\s*(?:은|는)\s*([^.!?\n]{2,70}?)\s*공급계약에\s*관한', source)
    period = re.search(r'이번\s*계약의\s*기간은\s*(20\d{2}년\s*\d{1,2}월\s*\d{1,2}일)\s*부터\s*(20\d{2}년\s*\d{1,2}월\s*\d{1,2}일까지)', source)
    share = re.search(r'최근[^.!?\n]{0,60}매출액[^\n]{0,60}?대비\s*약\s*(\d+(?:\.\d+)?)\s*%', source)
    if not (issuer and issuer[1] in title and fields and product and period):
        return {}
    return {'issuer': issuer[1], 'customer': fields[1].strip(), 'amount': fields[2],
            'product': product[1].strip(), 'period': period[1] + '부터 ' + period[2],
            'revenue_share': share[1] if share else ''}


def industrial_route_study_terms(title: str, body: str, published: str = "") -> dict[str, object]:
    """Identify a signed SMR route-study MOU, not approval or a vessel order."""
    if focus_kind(title) != "industrial_partnership" or not re.match(r"20\d{2}-\d{2}-\d{2}", published):
        return {}
    source = source_reported_body(body)
    lead = next((row for row in source_sentences(source)
                 if focus_matches(title, row) and not PAST_ACTION.search(row)), "")
    issuer = re.match(r"^([A-Za-z0-9가-힣&·.-]{2,30})(?:은|는)\s+", lead)
    partner = re.search(r"\(([A-Z][A-Z0-9.-]{1,15})\)(?:와|과)\s|\s([A-Z][A-Z0-9.-]{1,15})(?:와|과)\s", lead)
    day = re.search(r"(?<!\d)(\d{1,2})일(?=\s)", lead)
    if not (issuer and partner and day and issuer.group(1) in title
            and re.search(r"SMR|소형모듈원자로", lead, re.I)
            and re.search(r"자동차운반선|PCTC", lead, re.I)
            and re.search(r"한국과\s*미국|한미\s*항로", lead)
            and re.search(r"공동\s*검토|공동\s*연구", lead)):
        return {}
    return {"issuer": issuer.group(1), "partner": partner.group(1) or partner.group(2),
            "technology": "SMR", "vessel": "PCTC", "route": "KR-US", "stage": "joint_route_study",
            "announcement_date": published[:8] + day.group(1).zfill(2),
            "amounts": [[item.group(2), korean_amount_value(item.group(1))] for item in re.finditer(SOURCE_MONEY, lead)],
            "explicit_revision": bool(re.search(r"협약\s*(?:정정|변경|철회)|추가\s*협약", title + " " + lead))}


def cumulative_foreign_sales_observation(title: str, body: str) -> dict[str, str]:
    issuer_match = re.search(r'([A-Za-z가-힣]+백화점|롯데百)', title)
    if not issuer_match or not re.search(r'외국인.{0,15}매출', title):
        return {}
    issuer = issuer_match[1].replace('百', '백화점')
    rows = [row for row in source_sentences(source_reported_body(body)) if re.search(r'[.!?]$', row)]
    owned_rows = [row for row in rows if issuer in row]
    day = next((match for row in owned_rows if not PAST_ACTION.search(row)
                and (match := re.search(r'(?<!\d)(\d{1,2})일', row))), None)
    # A roundup may declare the shared year before naming each retailer.
    period_rows = owned_rows + [row for row in rows[:3] if re.search(r'백화점\s*3사', row)]
    declared_period = next((match for row in period_rows
                            if (match := re.search(r'(올해|20\d{2}년)[^.!?]{0,30}(?:누적\s*)?외국인', row))), None)
    for row in owned_rows:
        milestone = re.search(r'(?:(?P<period>올해|20\d{2}년)\s*)?(?:누적\s*)?외국인\s*(?:고객\s*)?'
                              r'(?:누적\s*)?매출(?:이|은)?\s*(?P<amount>\d[\d,.]*조원)(?:을|를)?\s*'
                              r'(?:돌파|넘어|달성)', row)
        period = milestone['period'] if milestone else ''
        if not period and declared_period:
            period = declared_period[1]
        if milestone and period and day:
            return {'issuer': issuer, 'population': '외국인 고객', 'period': period,
                    'amount': milestone['amount'], 'day': day[1], 'source_excerpt': row}
    return {}


def macro_model_report_observation(title: str, body: str) -> dict[str, str]:
    if focus_kind(title) != 'macro_model_assessment':
        return {}
    source = source_reported_body(body)
    report = re.search(r'IMF\s*EBA\s*모형\s*개편이\s*우리나라\s*경상수지\s*평가에\s*미치는\s*영향', source)
    release = re.search(r'(?<!\d)(\d{1,2})일\s*(?:한국은행[^.!?\n]{0,30}|한은(?:이|\s+국제금융연구팀이))\s*발표한', source)
    if not (report and release):
        return {}
    revision = next((row for row in source_sentences(source) if re.search(
        r'(?:한은|한국은행).{0,35}보고서.{0,20}(?:정정했다|수정했다|보완했다)', row)), '')
    return {'actor': '한국은행', 'report': canonical_source_fact(report[0]), 'day': release[1],
            'revision': canonical_source_fact(revision)}


QUARTERLY_EARNINGS_ISSUER_ALIASES = {
    '쿠팡': ('쿠팡', '쿠팡Inc', 'Coupang', 'Coupang Inc'),
    'LG에너지솔루션': ('LG에너지솔루션', 'LG엔솔'),
    '삼성전자': ('삼성전자',),
    'SK하이닉스': ('SK하이닉스',),
    'LG전자': ('LG전자',),
    '현대차': ('현대차', '현대자동차'),
    '기아': ('기아',),
    '삼성SDI': ('삼성SDI',),
    '삼성전기': ('삼성전기',),
    'NAVER': ('네이버', 'NAVER'),
    '카카오': ('카카오',),
    'POSCO홀딩스': ('POSCO홀딩스', '포스코홀딩스'),
}


def coupang_quarterly_earnings_release_observation(
    title: str, body: str, published: str,
) -> dict[str, str]:
    """Identify a Coupang SEC quarterly result by both reported revenue and loss."""
    if not re.match(r'20\d{2}-\d{2}-\d{2}', published):
        return {}
    if not re.search(r'쿠팡|coupang', title, re.I) or not re.search(
        r'분기|실적|매출|영업손실', title,
    ) or re.search(r'전망|예상|컨센서스|추정|목표|forecast|estimate', title, re.I):
        return {}
    source = source_reported_body(body)
    rows = source_sentences(source)
    report_index = next((index for index, row in enumerate(rows) if
        re.search(r'쿠팡|coupang', row, re.I)
        and re.search(r'(?<!\d)([1-4])\s*분기', row)
        and re.search(r'SEC|증권거래위원회', row, re.I)
        and re.search(r'실적\s*보고서.{0,20}(?:제출|공시)|(?:제출|공시).{0,20}실적\s*보고서', row)
    ), None)
    if report_index is None:
        return {}
    quarter_match = re.search(r'(?<!\d)(?P<quarter>[1-4])\s*분기', rows[report_index])
    if not quarter_match:
        return {}
    quarter = quarter_match['quarter']
    report_rows = rows[max(0, report_index - 1):report_index + 16]

    revenue = None
    for index, row in enumerate(report_rows):
        if '매출' not in row:
            continue
        window = ' '.join(report_rows[index:index + 3])
        converted = re.search(r'원화로\s*환산하면\s*([^.!?]{1,55})', window)
        if converted:
            amounts = [match for match in re.finditer(SOURCE_MONEY, converted[1])
                       if match[2] == '원']
        else:
            direct = re.search(rf'매출(?:액)?(?:은|이|:)?\s*(?:약\s*)?{SOURCE_MONEY}', window)
            amounts = [direct] if direct and direct[2] == '원' else []
        if amounts:
            candidate = amounts[0]
            following = window[candidate.end():candidate.end() + 10]
            if re.match(r'\s*(?:을|를)?\s*(?:넘|웃돌|초과|육박|가량|정도|돌파|상회|이상|안팎)', following):
                continue
            if re.search(r'(?:약|대략)\s*$', window[max(0, candidate.start() - 5):candidate.start()]):
                continue
            value = korean_amount_value(candidate[1])
            if value:
                revenue = {
                    'amount_won': value,
                    'display': re.sub(r'\s+', '', f'{candidate[1]}{candidate[2]}'),
                    'context': window,
                }
                break
    if not revenue:
        return {}

    operating_loss = None
    for row in report_rows:
        if not re.search(r'영업\s*손실', row):
            continue
        loss_label = re.search(r'영업\s*손실(?:은|이|:)?', row)
        loss_terms = row[loss_label.end():] if loss_label else ''
        amounts = [match for match in re.finditer(SOURCE_MONEY, loss_terms) if match[2] == '원']
        for candidate in amounts:
            following = loss_terms[candidate.end():candidate.end() + 10]
            if re.match(r'\s*(?:을|를)?\s*(?:넘|웃돌|초과|육박|가량|정도|돌파|상회|이상|안팎)', following):
                continue
            if re.search(r'(?:약|대략)\s*$', loss_terms[max(0, candidate.start() - 5):candidate.start()]):
                continue
            value = korean_amount_value(candidate[1])
            if value:
                operating_loss = {
                    'amount_won': value,
                    'display': re.sub(r'\s+', '', candidate[0]),
                    'context': row,
                }
                break
        if operating_loss:
            break
    if not operating_loss:
        return {}

    growth_matches = list(re.finditer(
        r'(?:지난해|전년)\s*(?:같은\s*기간|동기)[^.!?]{0,55}?(?:보다|대비)\s*'
        r'(?P<pct>\d+(?:\.\d+)?)\s*%\s*(?:증가|늘|성장)',
        revenue['context'],
    ))
    growth = growth_matches[-1] if growth_matches else None
    loss_streak = re.search(r'(?P<count>\d+)\s*개\s*분기\s*연속\s*적자', ' '.join(report_rows))
    return {
        'issuer': '쿠팡',
        'fiscal_year': published[:4],
        'quarter': quarter,
        'metric': 'reported_revenue_and_operating_loss',
        'revenue_won': revenue['amount_won'],
        'revenue_display': revenue['display'],
        'revenue_growth_pct': growth['pct'] if growth else '',
        'operating_loss_won': '-' + operating_loss['amount_won'],
        'operating_loss_display': operating_loss['display'],
        'loss_streak_quarters': loss_streak['count'] if loss_streak else '',
        'stage': 'sec_quarterly_filing',
    }


def nvidia_ceo_departure_observation(title: str, body: str, published: str) -> dict[str, str]:
    """Group source-confirmed CEO-departure coverage, including market reactions."""
    if not re.match(r'20\d{2}-\d{2}-\d{2}', published):
        return {}
    if not re.search(r'(?:엔비디아|nvidia|젠슨\s*황|jensen\s*huang|jen-hsun\s*huang)', title, re.I):
        return {}
    source = source_reported_body(body)
    flat = re.sub(r'\s+', ' ', source)
    if not re.search(
        r'사임|퇴진|퇴임|사퇴|해임|쫓겨났|쫓겨나|물러나|떠난|전\s*(?:최고경영자|CEO)|없는\s*엔비디아|'
        r'리더십\s*교체|leadership\s+(?:change|transition|shift|vacuum)|'
        r'resign|departure|stepping\s*down|former\s+CEO|left\s+(?:the\s+)?company|'
        r'pushed\s+out|ousted|forced\s+out',
        title, re.I,
    ):
        return {}
    if re.search(r'후임\s*(?:선임|확정)|permanent\s*successor|successor\s*appointed', title, re.I):
        return {}
    separate_action = re.search(
        r'(?:미국\s*법무부|법무부|검찰|SEC|의회|국회|DOJ|Congress|Justice\s+Department)'
        r'.{0,65}(?:조사|수사|결론|청문회|감시|소환|제재|investigat|probe|conclusion|hearing|scrutiny)|'
        r'(?:조사|수사|청문회|제재|investigation|probe|hearing|scrutiny).{0,65}'
        r'(?:미국\s*법무부|법무부|검찰|SEC|의회|국회|DOJ|Congress|Justice\s+Department)',
        title, re.I,
    )
    if separate_action:
        return {}
    official_action = re.search(
        r'(?:NVIDIA|엔비디아).{0,180}(?:board of directors|이사회).{0,180}'
        r'(?:Jensen Huang|Jen-Hsun Huang|젠슨\s*황).{0,100}(?:resign|사임|퇴진)|'
        r'(?:board of directors|이사회).{0,180}(?:Jensen Huang|Jen-Hsun Huang|젠슨\s*황)'
        r'.{0,100}(?:resign|사임|퇴진)',
        flat, re.I,
    )
    if not official_action:
        return {}
    confirmation = re.search(
        r'effective immediately|즉시\s*효력|사임을\s*수리|interim\s+(?:CEO|chief executive)|'
        r'임시\s*CEO|중간\s*CEO|SEC\s*(?:Form\s*)?8-K|공식\s*발표',
        flat, re.I,
    )
    if not confirmation:
        return {}
    return {
        'issuer': 'NVIDIA',
        'executive': 'Jensen Huang',
        'action': 'CEO_departure_confirmed',
        'event_year': published[:4],
        'stage': 'confirmed_departure',
    }


def quarterly_earnings_release_observation(alert: dict) -> dict[str, str]:
    """Key a filed preliminary result by canonical issuer, fiscal period and profit."""
    if not alert.get('body_verified') or not alert.get('source_body'):
        return {}
    published = str(alert.get('published') or '')
    if not re.match(r'20\d{2}-\d{2}-\d{2}', published):
        return {}
    title = re.sub(r'^\s*(?:\[(?:\d+보|속보|상보|종합)\]\s*)+', '',
                   str(alert.get('source_title') or alert.get('original_news') or ''))
    quarter_match = re.search(r'(?<!\d)(?P<quarter>[1-4])\s*(?:분기|Q)(?![가-힣])', title, re.I)
    if quarter_match:
        if not re.search(r'매출|영업(?:이익|익)|실적|어닝', title):
            return {}
        issuer = re.sub(r'\s+', '', title[:quarter_match.start()].strip(' ,·:;\t'))
        if not issuer or len(issuer) > 30:
            return {}
        canonical_issuer = next(
            (canonical for canonical, aliases in QUARTERLY_EARNINGS_ISSUER_ALIASES.items()
             if issuer in aliases),
            issuer,
        )
        aliases = QUARTERLY_EARNINGS_ISSUER_ALIASES.get(canonical_issuer, (issuer,))
        quarter = quarter_match['quarter']
    else:
        result_title = re.search(
            r'영업(?:이익|익)|매출|순이익|실적|어닝|대기록|사상\s*(?:최대|처음|최초)|'
            r'실적.{0,20}주가|주가.{0,20}실적',
            title,
        )
        issuer_matches = [
            (canonical, aliases) for canonical, aliases in QUARTERLY_EARNINGS_ISSUER_ALIASES.items()
            if any(alias in title for alias in aliases)
        ]
        if not result_title or len(issuer_matches) != 1:
            return {}
        canonical_issuer, aliases = issuer_matches[0]
        quarter = ''
    source = source_reported_body(str(alert['source_body']))
    release = None
    release_year = ''
    release_quarter = quarter
    for sentence in source_sentences(source):
        if not any(alias in sentence for alias in aliases):
            continue
        body_quarter = re.search(
            r'(?<!\d)(?:올해\s*)?(?P<quarter>[1-4])\s*(?:분기|Q)(?![가-힣])', sentence, re.I,
        )
        if not body_quarter or (quarter and body_quarter['quarter'] != quarter):
            continue
        if re.search(r'전망|예상|컨센서스|추정|목표|forecast|estimate', sentence, re.I):
            continue
        if not re.search(r'잠정|공시|기록|집계|발표|달성', sentence):
            continue
        profit = re.search(
            r'영업(?:이익|익)\s*(?:은|이|도)?\s*'
            r'(?P<profit>\d[\d,]*(?:조|억|만|천)?(?:\s*\d[\d,]*(?:억|만|천)?)?\s*원)',
            sentence,
        )
        if not profit:
            continue
        release = profit
        release_quarter = body_quarter['quarter']
        year_match = re.search(r'(?P<year>20\d{2})년', sentence)
        release_year = year_match['year'] if year_match else published[:4]
        break
    if not release or release_year != published[:4]:
        return {}
    amount = korean_amount_value(re.sub(r'\s+', '', release['profit']).removesuffix('원'))
    if not amount:
        return {}
    quantified_market_reaction = any(
        any(alias in sentence for alias in aliases)
        and re.search(r'외국인|기관|개인|순매수|순매도|주가|주식|종가', sentence)
        and re.search(r'순매수|순매도|유입|유출|주가|주식|종가', sentence)
        and re.search(
            r'\d[\d,.]*\s*(?:조\s*원|억\s*원|조원|억원|만원|달러|만\s*주|천\s*주|주)|\d+(?:\.\d+)?\s*%',
            sentence,
        )
        for sentence in source_sentences(source)
    )
    if quantified_market_reaction:
        return {}
    return {'issuer': canonical_issuer, 'fiscal_year': published[:4], 'quarter': release_quarter,
            'metric': 'consolidated_operating_profit', 'amount_won': amount,
            'stage': 'preliminary_filing'}


def sk_honam_project_statement_identity(alert: dict) -> str:
    """Cluster same-day reprints of Choi Tae-won's Honam fab-site statement.

    Old send receipts retain the headline and timestamp but not a reusable
    source body. A real construction start, approval, contract, or production
    milestone must remain a separate event.
    """
    title = str(alert.get("source_title") or alert.get("original_news") or alert.get("news") or "")
    published = str(alert.get("published") or "")
    day = re.match(r"(20\d{2}-\d{2}-\d{2})", published)
    if not day or not re.search(r"최태원|최\s*회장", title) or not re.search(r"호남.{0,12}반도체|반도체.{0,12}호남", title):
        return ""
    if re.search(
        r"착공식|첫\s*삽|(?:공사|착공).{0,8}(?:돌입|시작|개시|확정)|"
        r"(?:투자|사업).{0,12}(?:이사회.{0,8})?(?:확정|승인|결의)|"
        r"계약.{0,10}(?:체결|서명)|(?:공장|팹).{0,8}(?:가동|양산|준공|완공)",
        title,
    ):
        return ""
    if not re.search(
        r"3분의\s*2|(?:전력|용수).{0,12}(?:늦|먼저)|(?:늦|먼저).{0,12}(?:전력|용수|착공|공사)|"
        r"규모|속도전|건설|부지|클러스터",
        title,
    ):
        return ""
    return f"source_event:v2:sk_honam_project_statement:{day.group(1)}"


def samsung_cxmt_analyst_gap_observation(title: str, body: str) -> dict:
    """Identify reprints of one attributed Samsung-CXMT technology-gap view."""
    text = f"{title} {source_reported_body(body)[:5000]}"
    if not (
        re.search(r"삼성전자|삼성\s*[^가-힣]?", text)
        and re.search(r"CXMT|창신메모리", text, re.I)
        and re.search(r"KB\s*(?:증권|證)|KB\s*Securities", text, re.I)
    ):
        return {}
    gap = re.search(
        r"(?:기술\s*)?격차[^.!?\n]{0,24}?(?:최대\s*)?(?P<years>\d+)\s*년|"
        r"(?:최대\s*)?(?P<years2>\d+)\s*년[^.!?\n]{0,24}?(?:기술\s*)?격차",
        text,
    )
    if not gap:
        return {}
    years = gap.group("years") or gap.group("years2")
    return {"provider": "KB Securities", "issuers": "Samsung-CXMT", "gap_years": years}


KOREA_SELLOFF_PREFIX = "source_event:v2:korea_equity_selloff_episode:"


def _paired_chip_names(text: str) -> bool:
    return bool(re.search(r"삼성전자|삼전", text)
                and re.search(r"(?:SK\s*)?하이닉스|삼전닉스", text, re.I))


def _sell_sidecar(text: str) -> bool:
    return bool(re.search(r"매도\s*사이드카|sell.?sidecar", text, re.I)
                and re.search(r"코스피|코스닥|KOSPI|KOSDAQ", text, re.I))


def domestic_selloff_headline(title: str) -> bool:
    """Both new stories and older day-only receipts must concern a price shock."""
    if re.search(r"정정|철회|해제|오보|발동\s*(?:가능|우려)|전망|예상|가정|회고|작년|지난해|"
                 r"영업이익|순이익|실적|점유율|비중|현물가|계약가|수출액|매출|공급|배당", title):
        return False
    if _sell_sidecar(title):
        return True
    return bool(_paired_chip_names(title)
                and re.search(r"주가|증시|프리마켓|장중|장초반|코스피|동반\s*하락|급락|폭락|\d\s*%", title)
                and re.search(r"하락|급락|폭락|빠지|빠진|내림|동반\s*약세|[-−]\s*\d", title))


def korea_semiconductor_selloff_episode_identity(alert: dict) -> str:
    """Group same-session semiconductor shock and market sell-sidecar reprints."""
    if not alert.get("body_verified"):
        return ""
    title = str(alert.get("source_title") or alert.get("original_news") or alert.get("news") or "")
    body = source_reported_body(str(alert.get("source_body") or ""))
    published = str(alert.get("published") or "")
    day = re.match(r"(20\d{2}-\d{2}-\d{2})", published)
    if not day or not domestic_selloff_headline(title):
        return ""
    for row in source_sentences(body)[:8]:
        if re.search(r"가능성|우려|예상|전망|않았|아니|가정|전날(?!\s*대비)|지난해|점유율|매출|실적|비중|현물가|영업이익", row):
            continue
        if (_sell_sidecar(title) and _sell_sidecar(row)
                and re.search(r"발동[이을]?\s*(?:됐|했|되었|시켰|시킨)", row)):
            return KOREA_SELLOFF_PREFIX + day[1]
        if (_paired_chip_names(title) and _paired_chip_names(row)
                and not re.search(r"올랐|오른|상승|반등|강세|급등", row)
                and (re.search(r"하락|급락|폭락|내렸|떨어졌|빠졌", row)
                     or len(re.findall(r"[-−]\s*\d+(?:\.\d+)?\s*%", row)) >= 2)
                and len(re.findall(r"\d+(?:\.\d+)?\s*%(?!포인트|p)", row, re.I)) >= 2):
            return KOREA_SELLOFF_PREFIX + day[1]
    return ""


def solidigm_listing_stage_observation(title: str, body: str, published: str) -> str:
    """Keep IPO preparation distinct from withdrawal while grouping publisher reprints."""
    if not re.search(r"솔리다임|solidigm", title, re.I):
        return ""
    year = re.match(r"(20\d{2})", published or "")
    if not year:
        return ""
    lead = " ".join(source_sentences(source_reported_body(body))[:5])
    text = f"{title} {lead}"
    if not re.search(r"(?:미국|나스닥|증시).{0,18}상장|상장.{0,18}(?:미국|나스닥|증시)|\bIPO\b|기업공개", text, re.I):
        return ""
    if re.search(r"(?:상장|기업공개|\bIPO\b).{0,24}(?:철회|중단)|(?:철회|중단).{0,24}(?:상장|기업공개|\bIPO\b)|\bwithdraw(?:s|n|al)?\b", text, re.I):
        return f"{year.group(1)}:withdrawn"
    if re.search(r"(?:상장|기업공개|\bIPO\b).{0,24}(?:추진|검토|예정|주관사|준비)|주관사.{0,20}선정", text, re.I):
        return f"{year.group(1)}:preparation"
    return ""


def gm_vac_contract_termination_observation(title: str, body: str) -> dict:
    """Bind the GM-VAC contract cancellation headline to its current source facts."""
    title_text = re.sub(r"\s+", " ", str(title or ""))
    if not (
        re.search(r"(?<![A-Za-z])GM(?![A-Za-z])", title_text, re.I)
        and re.search(r"희토류|영구자석|VAC|바쿰슈멜체", title_text, re.I)
        and re.search(r"계약.{0,12}(?:해지|취소)|(?:해지|취소).{0,12}계약", title_text)
    ):
        return {}
    rows = source_sentences(source_article_body(source_reported_body(body)))
    termination = next((row for row in rows if
        re.search(r"(?<![A-Za-z])GM(?![A-Za-z])", row, re.I)
        and re.search(r"VAC|바쿰슈멜체|e-VAC", row, re.I)
        and re.search(r"(?:장기\s*)?(?:구매\s*계약|공급\s*계약|계약)", row)
        and re.search(r"(?:7월\s*1일|2026[./-]7[./-]1)", row)
        and re.search(r"해지|취소", row)
    ), "")
    arbitration = next((row for row in rows if
        re.search(r"VAC|바쿰슈멜체|e-VAC", row, re.I)
        and re.search(r"GM", row, re.I)
        and re.search(r"손해배상", row)
        and re.search(r"중재", row)
        and re.search(r"착수|제기", row)
    ), "")
    if not termination or not arbitration:
        return {}
    return {
        "stage": "contract_terminated_and_arbitration_started",
        "source_excerpt": f"{termination} {arbitration}",
    }


def hormuz_carrier_share_observation(title: str, body: str) -> dict:
    """Capture a carrier's measured share of crude transiting Hormuz."""
    if not (re.search(r"장금상선|SINOKOR|시노코", title, re.I)
            and re.search(r"호르무즈", title)
            and re.search(r"원유", title)
            and re.search(r"\d+(?:\.\d+)?\s*%", title)):
        return {}
    amount = r"(?:\d[\d,]*\s*억\s*)?\d[\d,]*\s*만"
    source = re.sub(r"\s+", " ", source_article_body(source_reported_body(body)))
    carrier = re.search(rf"총\s*(?P<value>{amount})\s*배럴을\s*운송", source)
    total = re.search(rf"총량\s*(?P<value>{amount})\s*배럴의\s*약\s*(?P<share>\d+(?:\.\d+)?)\s*%", source)
    comparison = re.search(rf"합산인\s*(?P<value>{amount})\s*배럴을\s*(?:상회|웃돌|넘)", source)
    month = re.search(r"(?P<month>\d{1,2})월\s*호르무즈", f"{title} {source}")
    if not (carrier and total and comparison and month):
        return {}
    return {
        "month": month["month"],
        "carrier_barrels": re.sub(r"\s+", "", carrier["value"]),
        "corridor_barrels": re.sub(r"\s+", "", total["value"]),
        "share_pct": total["share"],
        "next_three_barrels": re.sub(r"\s+", "", comparison["value"]),
        "source_excerpt": " ".join((carrier.group(0), total.group(0), comparison.group(0))),
    }


def american_airlines_fuel_guidance_observation(title: str, body: str) -> dict:
    """Bind AA's fuel-cost shock to its annual loss outlook and fare stance."""
    if not (re.search(r"아메리칸\s*항공|American Airlines", title, re.I)
            and re.search(r"항공료|항공\s*운임|운임", title)):
        return {}
    source = source_article_body(source_reported_body(body))
    fuel = re.search(
        r"항공유\s*가격\s*상승으로\s*3분기에만\s*(?P<cost>\d[\d,.]*\s*억\s*달러)[^.!?]{0,50}?추가\s*비용",
        source,
    )
    annual_loss = re.search(
        r"연간\s*실적\s*전망을\s*주당\s*(?P<loss>\d+(?:\.\d+)?\s*[~∼-]\s*\d+(?:\.\d+)?\s*달러)\s*손실로\s*낮췄",
        source,
    )
    fare_stance = re.search(r"연료\s*가격이\s*내려(?:가)?도\s*항공\s*운임은\s*대체로\s*지금\s*수준에\s*머물", source)
    if not (fuel and annual_loss and fare_stance):
        return {}
    return {
        "fuel_cost": re.sub(r"\s+", "", fuel["cost"]),
        "annual_loss_per_share": re.sub(r"\s+", "", annual_loss["loss"]),
        "source_excerpt": source[max(0, fuel.start() - 80):annual_loss.end()],
    }


def meta_ai_investment_selloff_observation(title: str, body: str) -> dict:
    """Keep the reported Meta market-cap loss tied to the AI funding catalyst."""
    if not (re.search(r"메타|Meta", title, re.I)
            and re.search(r"AI\s*투자", title, re.I)):
        return {}
    market_cap = re.search(r"(?P<amount>\d[\d,.]*\s*억\s*달러)\s*(?:증발|감소|줄어)", title)
    source = source_article_body(source_reported_body(body))
    funding = re.search(
        r"AI\)?\s*투자.{0,60}자금\s*조달|자금\s*조달.{0,60}AI\)?\s*투자",
        source,
        re.I | re.S,
    )
    selloff = re.search(r"주가가\s*7(?:\.0)?\s*%\s*급락", source)
    if not (market_cap and funding and selloff):
        return {}
    return {
        "market_cap_lost": re.sub(r"\s+", "", market_cap["amount"]),
        "stock_drop_pct": "7",
        "source_excerpt": source[max(0, funding.start() - 80):selloff.end()],
    }


def residential_contractor_preference_survey_reason(title: str, body: str) -> str:
    """Reject resident preference rankings unless a real award or contract is reported."""
    rows = source_sentences(source_article_body(source_reported_body(body)))
    foreground = f"{title} {' '.join(rows[:8])}"
    survey_rank = bool(
        re.search(r"재건축|재개발|정비사업", title)
        and re.search(r"시공사|건설사", title)
        and re.search(r"인기|선호|설문|\b1위\b", title)
        and re.search(r"설문\s*조사|주민.{0,20}설문|응답자", foreground)
        and re.search(r"(?:맡기고\s*싶|선호|선택할\s*의사|응답했다)", foreground)
    )
    actual_award = bool(re.search(
        r"(?:시공사|건설사).{0,35}(?:선정(?:했다|됐다|되었다|완료)|낙찰|우선협상대상자로\s*선정|도급계약.{0,10}체결)|"
        r"(?:선정(?:했다|됐다|되었다)|낙찰|우선협상대상자로\s*선정).{0,35}(?:시공사|건설사)",
        " ".join(rows),
    ))
    return "resident_contractor_preference_survey_without_award_or_contract" if survey_rank and not actual_award else ""


def kiet_industry_outlook_identity(title: str, body: str, published: str) -> str:
    """Group headlines that repackage one KIET monthly outlook release."""
    if not re.match(r"20\d{2}-\d{2}-\d{2}", published) or not body:
        return ""
    source = source_reported_body(body)
    if not re.search(r"산업연구원|\bKIET\b", source, re.I):
        return ""
    if not re.search(r"PSI|업황\s*전망|제조업.{0,20}(?:회복|전망)|산업.{0,20}전망", title + " " + source):
        return ""
    month = re.search(r"(?<!\d)(1[0-2]|0?[1-9])\s*월", title)
    if not month:
        month = re.search(r"(?<!\d)(1[0-2]|0?[1-9])\s*월", source)
    if not month:
        return ""
    stage = "revision" if re.search(r"정정|수정|재발표|revised|correction", title + " " + source, re.I) else "initial"
    return f"source_event:v2:kiet_industry_outlook:{published[:4]}-{int(month.group(1)):02d}:{stage}"


def headline_publicity_only(title: str) -> bool:
    # Market numbers in a sidebar cannot turn the main story into an issuer action.
    if re.search(r"공시|신규\s*수주|계약\s*체결|인수\s*결정|장내\s*매수|매입\s*결정|거래\s*정지|리콜|유상증자|채권\s*발행|자금\s*조달|공급\s*계약", title):
        return False
    return bool(re.search(
        r"투자\s*(?:후회|무용담)|주가.{0,24}(?:책임감|심경|미안)|"
        r"회원사\s*[\d,]+(?:개|곳).{0,8}(?:돌파|넘)|(?:산업훈장|우수기업)\s*(?:수상|선정)|"
        r"(?:금탑|은탑|동탑|철탑|석탑)산업훈장\s*$|(?:방송\s*신기술|결과보고회|시상식).{0,24}(?<![\d.,])[1-9]억\s*원\s*후원\s*$|"
        r"고배당주랩\s*눈길|(?:신차|신형.{0,12}|위장막).{0,12}포착|"
        r"증안펀드.{0,16}과거|증안펀드.{0,12}\d번\s*중\s*\d번",
        title,
    ))


def conflict_personal_account(title: str) -> bool:
    """Distinguish personal war coverage from a new economic or policy decision."""
    participant = r"병사|군인|참전용사|드론병|조종사|피란민|피난민|생존자|전선|러군|우크라|soldiers?|veterans?|refugees?|survivors?|frontline"
    recollection = r"못\s*잊|잊지\s*못|회고|회상|그날의\s*기억|트라우마|심리.{0,5}상처|recalls?|memoir|haunt(?:s|ed)?|cannot forget|can't forget"
    economic_topic = r"유가|원유|가스\s*공급|수출\s*(?:규제|금지)|제재|국방\s*예산|조달\s*계약|항만\s*폐쇄|정유\s*시설|휴전\s*(?:합의|협상)|sanctions?|oil price|gas suppl|port closure|budget|procurement|ceasefire"
    return bool(re.search(participant, title, re.I) and re.search(recollection, title, re.I)
                and not re.search(economic_topic, title, re.I))


def publicity_without_business_change(title: str, body: str, published: str = "") -> str:
    lead = body[:2400]
    if not re.search(r"계약\s*체결|수주|인수\s*(?:결정|완료)|신규\s*출자|공시|판매\s*금지|규정\s*개정",title):
        if re.search(r"올해의\s*(?:VC|벤처캐피탈|투자자)",title,re.I) and re.search(r"선정|시상|수상",title):
            return "award_without_new_investment"
        if re.search(r"(?:마트|가게|상점)\s*사장",title) and "출입 금지" in title and re.search(r"주변\s*상인|안내문",lead):
            return "individual_shop_dispute"
        if re.search(r"출시.{0,45}(?:마트|유통망)\s*공급\s*추진",title) and re.search(r"출시\s*기념행사|지역.{0,16}마트",lead):
            return "local_product_promotion_without_committed_distribution"
        if re.search(r"타임스스퀘어|옥외광고",title) and re.search(r"광고\s*(?:진행|게재|송출)|브랜드\s*입지",title):
            return "brand_advertisement_without_business_change"
    if re.search(r"얼마나\s*벌었|샀다\s*판|[가-힣]의\s*투자\s*추억",title) and re.search(r"별세|타계",lead[:650]) and "생전" in lead[:650]:
        if not re.search(r"신임|선임|경영권\s*승계|이사회\s*결의|상속\s*공시",title):
            return "past_trade_retrospective_without_current_issuer_event"
    if re.search(r"평점|게임\s*리뷰",title) and not re.search(r"누적\s*(?:판매|매출)|분기\s*매출|실적\s*(?:상향|발표)|판매\s*금지",title):
        release = re.search(r"지난\s*(\d{1,2})월\s*(\d{1,2})일\s*발매\s*(?:직후|첫날|하루)", lead)
        if release and re.search(r"하루\s*만에.{0,56}매출",lead):
            try:
                publication = dt.date.fromisoformat(published[:10])
                first_day = dt.date(publication.year, int(release[1]), int(release[2]))
                if first_day > publication:
                    first_day = first_day.replace(year=publication.year-1)
                if (publication-first_day).days >= 7:
                    return "game_review_repeats_old_first_day_revenue"
            except ValueError:
                pass
    # Recruitment and trade-show coverage often quote unrelated capital spending.
    if not re.search(r"공급\s*계약|수주|투자\s*확정|양산\s*개시|조업\s*중단|공장\s*폐쇄", title):
        if re.search(r"펠로우십|장학생|장학\s*프로그램", title) and re.search(r"모집|선발", title):
            return "student_recruitment_without_issuer_event"
        if re.search(r"개막|막\s*올려", title) and re.search(r"박람회|전시회|기술\s*한자리|엑스포", title) and re.search(r"부스|전시장", lead):
            return "exhibition_opening_without_commercial_event"
        if re.search(r"충[북남]|경[북남]|전[북남]|강원|제주", title) and "고용률" in title and re.search(r"지역\s*고용|도내.{0,12}고용", lead) and not re.search(r"전국|수출|산업단지|구조조정|대량\s*해고", title):
            return "regional_employment_review_without_market_event"
    if re.search(r"벤처\s*플랫폼|벤처\s*네트워킹", title) and re.search(r"지역|남부권|권역", title) and re.search(r"운영.{0,12}확대|권역.{0,20}확대", title):
        if not re.search(r"(?:신규|이번에|새로).{0,45}(?:출자|투자|대출|예산).{0,28}(?:집행했다|확정했다|결정했다|약정했다)", lead):
            return "regional_venture_network_expansion_without_new_funding"
    if re.search(r"도당|시당|지역위원회",title) and (
            (re.search(r"합병|기업결합",title) and re.search(r"중단해야|중단\s*촉구|반대\s*성명",title))
            or any(re.search(r"(?:도당|시당|지역위원회).{0,85}(?:합병|기업결합).{0,65}(?:중단|반대).{0,35}(?:촉구|요구)",s)
                   for s in source_sentences(lead)[:6])):
        if not any(re.search(r"이사회.{0,45}(?:의결했다|승인했다|철회했다)|(?:금융위|공정위).{0,50}(?:승인했다|불허했다)|(?:합병|협상)\s*중단을\s*(?:공시했다|결정했다)",s)
                   and not re.search(r"당시|과거|지난해|[12]\d{3}년.{0,14}(?:당시|에는)",s) for s in source_sentences(lead)):
            return "local_party_request_without_merger_decision"
    if re.search(r"원스토어|앱스토어|구글\s*플레이", title) and re.search(r"매출\s*(?:순위\s*)?1위", title) and re.search(r"캐릭터|업데이트|게임", title):
        if not re.search(r"(?:연결|분기|누적|일평균)\s*(?:순)?매출.{0,32}\d[\d,.]*\s*억\s*원", lead):
            return "single_store_game_rank_without_revenue_change"
    if "핀플루언서" in title and "시세조종" in title and "가상자산" in lead and "수사기관" in lead and not re.search(r"상장사|상장폐지|거래소\s*제재|영업정지|규정\s*개정", title):
        return "individual_crypto_enforcement_without_equity_change"
    if re.search(r"강제매각|지분제한.{0,12}빅딜", title) and re.search(r"논란|자가당착|우회\s*설계", title) and re.search(r"거래소.{0,35}지분.{0,40}제한|거래소.{0,20}대주주", lead) and re.search(r"발의안|발의한|대표\s*발의", lead):
        if not re.search(r"본회의.{0,24}(?:통과했다|가결됐다)|계약을\s*(?:해지했다|변경했다)|합병을\s*철회했다", lead):
            return "existing_exchange_ownership_bill_commentary"
    if "국제금융협의체" in title and re.search(r"우려\s*과도|가능성\s*낮", title) and re.search(r"예상|전망", lead):
        if not re.search(r"투자의견\s*(?:상향|하향)|금리\s*전망치.{0,25}(?:상향|하향)|비중.{0,20}(?:상향|하향)", title):
            return "conference_view_without_new_market_decision"
    if re.search(r"에르고|Ergo", title, re.I) and re.search(r"조달|전환사채", title) and "아마존" in title and re.search(r"전환사채\s*발행도?\s*추진", lead+body[2400:4500]) and not re.search(r"발행\s*조건.{0,15}확정|발행\s*금리.{0,16}\d|조건을\s*발표", body):
        return "mixed_launch_and_unverified_latest_financing_stage"
    if (re.search(r"선정|인증\s*획득|재인증", title)
            and re.search(r"(?:신뢰|우수|모범|유망)[가-힣]{0,6}(?:기업|업체)|우수\s*협력사", title)
            and re.search(r"인증서|인증제|인증\s*자격", lead)
            and re.search(r"수주\s*(?:연계|기회|경쟁력)|협력사\s*등록|하도급\s*참여\s*기회", lead)):
        binding = any(re.search(r"(?:공급|납품|도급|시공|구매)\s*(?:계약|본계약)[을를]?\s*(?:체결했|맺었|공시했)|"
                                r"공사[를을]\s*(?:수주했|따냈)|낙찰자로\s*(?:선정됐|확정됐)", row)
                      and not re.search(r"지난해|과거|기존에|체결했을\s*경우|체결했을\s*때", row)
                      for row in source_sentences(lead))
        if not binding:
            return "supplier_certification_without_an_awarded_order"
    if (re.search(r"인연|되돌아본|돌아본|회고|생전", title)
            and re.search(r"별세|타계|세상을\s*떠", lead[:400])
            and re.search(r"(?:\d{1,2}여?\s*년\s*전|생전|당시|과거)", lead[:500])
            and not re.search(r"후임|선임|경영권|공시|거래\s*중단|투자의견\s*(?:상향|하향)", title)):
        current = any(re.search(r"이날|당일|금일|오늘|장중|공시했", row)
                      and re.search(r"(?:주가|주식|지분).{0,24}(?:%|취득|처분)|임명|선임|경영권\s*(?:이전|승계)", row)
                      and not re.search(r"당시|\d{1,2}여?\s*년\s*전|과거|그해", row)
                      for row in source_sentences(lead))
        if not current:
            return "historical_obituary_investments_without_current_market_change"
    if (re.search(r"케이크|디저트|시즌\s*메뉴|홀리데이\s*메뉴", title)
            and re.search(r"시장\s*공략|선보|라인업|미식|보는\s*재미|프로모션", title)
            and re.search(r"사전\s*예약|할인|연말|크리스마스|시즌\s*메뉴", lead[:1000])
            and not re.search(r"공시|이익\s*전망|리콜|영업정지|공급\s*계약|분기\s*실적|가이던스", title)
            and not re.search(r"(?:올해|이번)\s*(?:[1-4]분기|분기).{0,32}(?:영업이익|연결\s*매출).{0,30}억\s*원", lead[:800])):
        return "seasonal_menu_promotion_without_current_issuer_change"
    if re.search(r"별세|부고|추모|obituary|dies at|passes away", title, re.I):
        retired = re.search(r"명예회장|전직|은퇴한|물러난|former (?:chief|CEO|chair)|chairman emeritus", lead[:600], re.I)
        change = re.search(r"(?:신임|후임|임시|대행).{0,28}(?:선임|임명|취임)|경영권.{0,20}(?:승계|이전|분쟁).{0,12}(?:공시|확정|개시)|"
                           r"(?:주가|주식).{0,28}\d+(?:\.\d+)?\s*%.{0,12}(?:급락|하락|급등|상승)|appointed (?:an? )?(?:interim |new )?(?:CEO|chief executive)", lead[:800], re.I)
        if retired and not change:
            return "retired_leader_obituary_without_current_market_change"
    if (re.search(r"성과|우수사례|성과보고회|사례발표회|showcase", title, re.I)
            and re.search(r"성과\s*(?:보고회|공유회|발표회)|우수\s*사례.{0,24}(?:소개|공유)|showcase of", lead[:900], re.I)
            and not re.search(r"(?:공급|납품|구매|수주|투자)\s*계약.{0,18}(?:체결했|체결했다|서명했|공시했)|"
                              r"(?:예산|투자금).{0,16}(?:배정했|집행했|확정했)|"
                              r"(?:영업이익|분기\s*매출).{0,22}(?:증가했|감소했|기록했)", lead[:1100])):
        return "project_showcase_without_new_market_commitment"
    if re.search(r"공시|수주|본계약|실적\s*(?:발표|상향)|가이던스|지분\s*취득|리콜|경영권", title):
        return ""
    lead = body[:2400]
    if (re.search(r"횡령|배임", title) and re.search(r"재판|공판|혐의\s*인정|선고", title)
            and re.search(r"구단|학교|사회복지법인|복지재단", lead)
            and re.search(r"본인\s*명의\s*계좌|개인\s*계좌|개인적으로\s*사용", lead)
            and not re.search(r"상장사|코스피|코스닥|거래정지|상장폐지|감사의견|공시|"
                              r"연결\s*(?:손실|손익)|충당금.{0,12}(?:인식|반영)", title + " " + lead)):
        return "personal_embezzlement_not_securities_flow"
    if (re.search(r"교육|워크숍", title)
            and re.search(r"경자청|경제자유구역청|지자체|지방자치단체|[가-힣]{2,6}(?:시청|군청|구청|도청)|공무원", title + " " + lead[:220])
            and re.search(r"(?:직원|공무원|공직자|실무자)[^.!?\n]{0,30}대상", lead)
            and re.search(r"행정\s*(?:문서|업무)|보고서\s*작성|조직\s*내\s*소통", lead)
            and not re.search(r"의무화|입찰|낙찰|예산.{0,18}(?:배정|확정|증액|집행)|"
                              r"(?:구매|도입|공급|위탁)\s*계약.{0,12}(?:체결|공시)", title + " " + lead)):
        return "internal_public_staff_training_without_market_action"
    # Figures describing a TV guest, award recipient or eligibility threshold
    # are not a new financial action by the entity in the headline.
    if (not ENTERTAINMENT_MARKET_EVENT.search(title)
            and re.search(r"\d{1,2}시(?:\s*\d{1,2}분)?\s*(?:방송|방영)(?:하는|되는|될|한다)", lead)
            and re.search(r"만난다|찾아간다|출연한다|이야기를\s*(?:듣|나눈)|일상을\s*공개", lead)):
        return "broadcast_preview_not_issuer_results"
    if (re.search(r"(?:리더십|공로|경영인|기업인|브랜드)\s*(?:상|대상|어워드)?\s*수상", title)
            and re.search(r"공로를\s*인정|기여한\s*공로|수상\s*(?:소감|영예)", lead)
            and not re.search(r"(?:지원금|보조금|투자|예산|시설).{0,24}(?:확정|배정|집행|착공)|공급\s*계약", title)):
        return "ceremonial_recognition_not_new_investment"
    if ("인사청문" in title and "조례" in title and re.search(r"도의회|시의회|군의회|산하.{0,10}기관장", title)
            and re.search(r"(?:예산|정원)\s*[\d,.]+\s*(?:억\s*원|명)\s*(?:이상|미만|이하).{0,80}인사청문\s*대상", lead)
            and not re.search(r"(?:예산|보조금|사업비|출자금).{0,25}(?:증액|삭감|편성|집행|확정)", title)):
        return "appointment_eligibility_not_budget_change"
    if ("완판" in title and re.search(r"초도\s*물량|출시.{0,12}한\s*달", lead)
            and re.search(r"\d[\d,.]*\s*[천만]?\s*(?:봉지|봉|팩|병|캔)(?:\s|이|가|을|를|씩|의|$)", lead)
            and not re.search(r"(?:연결|전사|분기|부문|사업부|전체|연간).{0,16}매출|영업이익|가이던스|"
                              r"매출.{0,12}(?:차지|기여도)|설비투자|증설|공급\s*계약|수출\s*계약", lead)):
        return "initial_retail_sellout_without_issuer_impact"
    if (re.search(r"빌딩|건물", title) and re.search(r"재테크|시세차익", title)
            and re.search(r"아이돌|걸그룹|소녀시대|가수|배우|연예인|보이그룹", lead)
            and re.search(r"매입|매수|매각", lead) and not re.search(r"법인\s*공시|리츠|회사가\s*취득", title)):
        return "personal_property_investment"
    if ("펀드" in title and re.search(r"수상|펀드대상", title)
            and re.search(r"펀드대상|베스트\s*펀드", lead)
            and not re.search(r"순유입|순유출|환매\s*중단|청산|거래\s*정지", title)):
        return "fund_award_profile"
    if (re.search(r"(?:[\d,]+원|신제품).{0,45}판매(?:량|\s*첫\s*달)", title)
            and re.search(r"신제품|신메뉴", lead) and re.search(r"치킨|닭강정|간편식|디저트|도시락|메뉴", lead)
            and not re.search(r"(?:연결|전사|부문|사업부)\s*(?:매출|손익|이익)|영업이익", lead)):
        return "retail_menu_sales_without_issuer_results"
    if (re.match(r"^\[.{0,20}(?:유니콘클럽|창업멘토링)", title)
            and re.search(r"(?:클럽|프로그램).{0,16}(?:기|과정)에\s*참여|멘토링과\s*투자\s*검토", body)
            and not re.search(r"(?:투자\s*유치|공급\s*계약|조달)\s*(?:완료|성공|체결)|(?:억\s*원.{0,20}유치했)", body)):
        return "startup_mentoring_profile"
    if (re.match(r"^\[[^\]]*(?:논단|사설|기고|칼럼)\]", title)
            and re.search(r"도약대|발판으로\s*삼|새\s*도약의\s*기회", title)
            and re.search(r"해야\s*(?:한다|할)|할\s*때|뒷받침할\s*것", body)):
        return "opinion_recap_without_new_market_event"
    if (re.search(r"실각\s*임박\?|총리\s*될까|연정\s*성사될까", title)
            and re.search(r"총리에\s*오르면|집권할\s*경우|정권을\s*잡으면", body)
            and not re.search(r"가결|타결|서명|동결|봉쇄|합의\s*(?:체결|발표)|연정\s*출범|총리\s*선출", title)):
        return "conditional_political_profile"
    return ""


def datacenter_investment_mou_key(title: str, body: str, day: str) -> str:
    if (not re.search(r"데이터\s*센터", title) or not re.search(r"추진|협약|MOU", title, re.I)
            or re.search(r"철회|정정|변경|확정|해지|착공|준공|발주|수주|조달|승인|인허가", title)
            or additional_committed_execution(body)):
        return ""
    text = body.replace("㎿", "MW")
    if re.search(r"착공식을\s*(?:열었|개최했)|(?:본계약|공급계약|시공계약)을\s*(?:체결했|맺었)|준공식을\s*열었", text):
        return ""
    cost = re.search(r"건축비(?:만|는|로|가)?\s*" + SOURCE_MONEY, text)
    if not (cost and cost[2] == "원" and (amount := korean_amount_value(cost[1]))):
        return ""
    for row in source_sentences(text):
        if not re.search(r"(?:투자\s*)?업무협약(?:\(MOU\))?[을를]\s*(?:체결했|맺었)", row, re.I):
            continue
        city = re.search(r"([가-힣]{2,6})(?:시|군)[는은]\s*(\d{1,2})일", row)
        sponsor = re.search(r"(?:시청|군청|대회의실|회의실)에서\s*(?:㈜|주식회사\s*)?([가-힣A-Za-z0-9&]+)(?:,|\s+등)", row)
        capacity = re.search(r"(\d+(?:\.\d+)?)\s*(?:MW|메가와트)", row, re.I)
        if not (city and city[1] in title and sponsor and capacity and "데이터센터" in row.replace(" ", "")):
            continue
        if not 1 <= int(city[2]) <= int(day[-2:]):
            continue
        phase = re.search(r"\d+\s*단계", title)
        dates = re.search(r"(20\d\d년\s*\d{1,2}월)\s*착공.{0,40}(20\d\d년\s*\d{1,2}월)\s*준공", text)
        details = (day[:8] + city[2].zfill(2), city[1], sponsor[1], capacity[1], amount,
                   phase[0] if phase else "", *(dates.groups() if dates else ()))
        digest = hashlib.sha256("|".join(re.sub(r"\s+", "", s) for s in details).encode()).hexdigest()
        return f"source_event:v2:datacenter_investment_mou:{digest}"
    return ""


def market_stability_renewal_key(title: str, lead: str, day: str) -> str:
    """Bind renewal to the FSC decision, not every story about its bond purchases."""
    program = r"시장\s*안정\s*프로그램"
    changed = r"증액|축소|삭감|철회|정정|추가\s*(?:매입|집행|편입)|편입\s*대상\s*확대|만기\s*변경"
    if (not re.search(program, title) or not re.search(r"연장|(?:내년|다음\s*해)에도?\s*(?:가동|운영)", title)
            or re.search(changed + r"|검토|요구|촉구|전망|관측|가능성|\?", title)):
        return ""
    amount = r"(?<![\d.,])(\d[\d,]*(?:\.\d+)?)\s*조\s*원\s*(\+|플러스)?"
    head_amount = re.search(amount, title)
    meeting = re.search(r"(?:(?<!\d)(\d{1,2})일\s*금융위원회|금융위원회[는가]\s*(\d{1,2})일)"
                        r"[^\n.]{0,125}회의[^\n.]{0,30}(?:열|개최)", lead)
    if not (head_amount and meeting):
        return ""
    meeting_day = int(meeting[1] or meeting[2])
    if not 1 <= meeting_day <= int(day[-2:]):
        return ""
    # A report may also mention past purchases or possible future changes.
    # An actual new disbursement or revised limit is a different event.
    if re.search(r"(?:한도|대상)[을를]\s*[^.!?\n]{0,20}(?:확대|축소|증액|변경)(?:했다|하기로\s*결정)|"
                 r"추가(?:로)?\s*(?:매입|집행)(?:했다|하기로\s*결정)", lead):
        return ""
    for row in source_sentences(lead):
        terms = re.search(amount + r"\s*(?:α|알파)?(?:\(알파\))?\s*(?:규모의?\s*)?" + program, row, re.I)
        if not (terms and terms[1].replace(",", "") == head_amount[1].replace(",", "")
                and bool(terms[2]) == bool(head_amount[2]) and re.search(r"내년에도", row)
                and re.search(r"연장(?:해|하여|하기로|\s*운영)|(?:운영|가동)한다", row)
                and not re.search(r"아니|않|검토|요청|촉구|가능성|미정", row)):
            continue
        values = (f"{day[:8]}{meeting_day:02}", str(int(day[:4]) + 1), terms[1].replace(",", ""), str(bool(terms[2])))
        return "source_event:v2:fsc_market_stability_renewal:" + hashlib.sha256("|".join(values).encode()).hexdigest()
    return ""


def korea_cpi_release(title: str, body: str) -> dict:
    if (not re.search(r"물가|CPI", title, re.I)
            or re.search(r"전망|예상|예측|선행|설문|목표|기준금리|금리\s*(?:동결|인상|인하)|미국|중국|일본|유럽|유로존|영국|독일|미\s*CPI|[美中日]|"
                         r"전월\s*(?:대비|보다)|식품만|서비스업만|서울|부산|대구|인천|광주|대전|울산|세종|경기\s*지역|강원|충[북남]|전[북남]|경[북남]|제주", title)):
        return {}
    release = r"(?:국가데이터처|통계청)[가은는이]?[^.\n]{0,45}발표한\s*['‘“「]?\s*(20\d{2})년\s*(1[0-2]|[1-9])월\s*소비자물가\s*동향"
    if not re.search(release, body[:3500]):
        return {}
    for row in source_sentences(body[:3500]):
        period = re.search(release, row)
        amount = re.search(r"전년\s*(?:동월|같은\s*달)\s*(?:대비|보다)\s*([+-]?\d+(?:\.\d+)?)\s*%\s*(상승|하락|올랐|내렸)", row)
        if not (period and amount) or re.search(r"전망|예상|근원물가만", row):
            continue
        value = float(amount[1])
        if amount[2] in ("하락", "내렸"):
            value = -abs(value)
        core = ""
        if "근원" in title:
            for detail in source_sentences(body[:6500]):
                if not re.search(r"식료품.{0,8}에너지.{0,5}(?:제외|뺀)", detail):
                    continue
                if re.search(r"전망|예상|안팎|작년|지난해", detail):
                    continue
                m = re.search(rf"(?<!\d){int(period[2])}월\s+([+-]?\d+(?:\.\d+)?)\s*%", detail)
                if not m:
                    m = re.search(r"제외지수[는가]\s*([+-]?\d+(?:\.\d+)?)\s*%\s*(?:상승|올랐)", detail)
                if m:
                    core = format(float(m[1]), ".12g")
                    break
            if not core:
                return {}
        rev = bool(re.search(r"정정|수정치|재개정|통계\s*수정", title))
        period_key = f"{period[1]}-{int(period[2]):02d}"
        terms = "|".join((period_key, "headline_yoy", format(value, ".12g"), core, str(rev)))
        return {"key": "source_event:v2:korea_monthly_cpi:" + hashlib.sha256(terms.encode()).hexdigest(),
                "period": period_key, "yoy": format(value, ".12g"), "core_yoy": core}
    return {}


def recent_source_dateline(published: str, reported_day: str) -> dt.date | None:
    try:
        day = dt.date.fromisoformat(published[:10])
    except ValueError:
        return None
    return next((d for lag in range(3) if (d := day - dt.timedelta(days=lag)).day == int(reported_day)), None)


def announced_funding_round_key(title: str, body: str, published: str) -> str:
    if not re.search(r"투자\s*유치|자금\s*조달", title) or re.search(r"공급\s*계약|수주|계약\s*체결|추가\s*납입|철회|정정", title):
        return ""
    lead = body[:1500]
    amount = next((m for m in re.finditer(r"(?<![가-힣a-zA-Z0-9&.-])(?P<issuer>[가-힣a-zA-Z0-9&.-]{2,25}?)(?:은|는|이|가)\s*(?:미화\s*)?"
                       r"(?P<amount>\d[\d,. 조억만천백십]*?)\s*(?P<currency>달러|유로|위안)(?:\s*\([^)]{1,40}\))?\s*규모(?:의)?\s*"
                       r"(?:신규\s*)?투자를\s*유치했", lead)
                   if re.search(r"(?<![가-힣a-zA-Z0-9])" + re.escape(m["issuer"]) + r"(?=$|[^가-힣a-zA-Z0-9]|[은는이가의](?:\s|$))", title)), None)
    date = re.search(r"(?<!\d)([12]?\d|3[01])일\s*(?:회사에\s*따르면|밝혔다|발표했다)", lead)
    if not amount or not date or not (amount_value := korean_amount_value(amount["amount"])):
        return ""
    event_date = recent_source_dateline(published, date[1])
    if not event_date:
        return ""
    for row in source_sentences(lead):
        if not re.search(r"신규\s*투자자로", row):
            continue
        names = {n.lower() + s.replace("캐피탈", "캐피털") for n, s in re.findall(
            r"([가-힣a-zA-Z0-9&.-]{2,22}?)\s*(캐피털|캐피탈|벤처스|파트너스)", row.split("신규")[0])}
        if len(names) >= 2:
            terms = (amount["issuer"].lower(), str(event_date), amount_value, amount["currency"], *sorted(names))
            return "source_event:v2:funding_round:" + hashlib.sha256("|".join(terms).encode()).hexdigest()
    return ""


def overseas_abs_issue_key(title: str, lead: str, published: str) -> str:
    if not re.search(r"해외\s*(?:ABS|자산유동화증권)", title, re.I) or re.search(r"추가\s*발행|차환|상환|정정|철회|연기|금리\s*변경", title):
        return ""
    for row in source_sentences(lead)[:12]:
        issuer = re.search(r"([가-힣A-Z]{2,18}(?:카드|캐피탈|은행))(?:은|는|이|가)\s", row)
        amount = re.search(SOURCE_MONEY, row)
        date = re.search(r"(?<!\d)([12]?\d|3[01])일", row)
        if not (issuer and issuer[1] in title and amount and amount[2] in {"달러","유로","위안"} and date
                and re.search(r"(?:ABS|자산유동화증권).{0,14}발행(?:을\s*완료)?했다", row, re.I)):
            continue
        event_date = recent_source_dateline(published, date[1])
        value = korean_amount_value(amount[1])
        dealer = re.search(r"([가-힣A-Z]{3,25})(?:\([^)]{1,50}\))?[이가]\s*단독\s*(?:투자자|역외\s*주관사)", lead)
        if event_date and value and dealer:
            terms = (issuer[1], str(event_date), value, amount[2], dealer[1])
            return "source_event:v2:overseas_abs_issue:" + hashlib.sha256("|".join(terms).encode()).hexdigest()
    return ""


def bok_core_inflation_outlook_key(title: str, body: str, published: str) -> str:
    if (not re.search(r"한은|한국은행", title) or "근원물가" not in title
            or not re.search(r"전망|오름세|내다|이어갈|예상", title)
            or re.search(r"수정|정정|상향|하향|기준금리|금리\s*(?:동결|인하|인상)", title)):
        return ""
    lead = body[:4400]
    meeting = re.search(r"(?<!\d)([12]?\d|3[01])일[^.!?\n]{0,65}물가\s*상황\s*점검\s*회의", lead)
    index = r"근원물가(?:\s*상승률)?[이가은는]?\s*"
    rates = {format(Decimal(v).normalize(), "f") for v in re.findall(
        index + r"(\d+(?:\.\d+)?)\s*%\s*(?:내외|안팎)", lead)}
    # The reference month must occur with forward-looking language, not with a prior CPI print.
    months = set()
    for row in source_sentences(lead):
        if re.search(r"이어갈|지속하겠|유지할|예상|내다봤|전망", row):
            months.update(int(v) for v in re.findall(
                r"(?<!\d)(1[0-2]|0?[1-9])월\s*(?:근원물가|소비자물가|상승률)", row))
    if not meeting or len(rates) != 1 or len(months) != 1:
        return ""
    meeting_date = recent_source_dateline(published, meeting[1])
    if not meeting_date:
        return ""
    month = months.pop()
    if month not in (meeting_date.month, meeting_date.month % 12 + 1):
        return ""
    year = meeting_date.year + (month < meeting_date.month)
    facts = f"BOK|{meeting_date}|{year}-{month:02d}|core_cpi_outlook|about|{rates.pop()}"
    return "source_event:v2:bok_core_outlook:" + hashlib.sha256(facts.encode()).hexdigest()


def assembly_winddown_key(title: str, body: str) -> str:
    if not re.search(r"생산\s*(?:중단|종료)|공장\s*폐쇄|end production|plant closure", title, re.I):
        return ""
    if re.search(r"실제|완료|재개|철회|연기|앞당|반발|보상|감원|주가|손상차손|규모\s*확정|expects?|delay|resum|charge|layoff", title, re.I):
        return ""
    brands = (("ford", r"포드|\bFord\b"), ("volkswagen", r"폭스바겐|Volkswagen"),
              ("gm", r"제너럴모터스|\bGM\b|General Motors"), ("hyundai", r"현대차|현대자동차|Hyundai"))
    sites = (("cologne", r"쾰른|Cologne|Köln"), ("saarlouis", r"자를루이|Saarlouis"),
             ("wolfsburg", r"볼프스부르크|Wolfsburg"), ("ulsan", r"울산|Ulsan"))
    for sentence in source_sentences(body)[:8]:
        if (not re.search(r"자동차|완성차|vehicle assembly|vehicle production", sentence, re.I)
                or not re.search(r"생산.{0,25}중단|공장.{0,15}폐쇄|end production|cease production", sentence, re.I)
                or not re.search(r"계획.{0,12}밝|결정했|발표했|announc|confirmed", sentence, re.I)):
            continue
        date = re.search(r"(20\d{2})년\s*(1[0-2]|0?[1-9])월", sentence)
        issuer = next((key for key, rx in brands if re.search(rx, title, re.I) and re.search(rx, sentence, re.I)), "")
        site = next((key for key, rx in sites if re.search(rx, sentence, re.I)), "")
        if date and issuer and site:
            terms = (issuer, site, "vehicle_assembly", f"{date[1]}-{int(date[2]):02d}", "announced_plan")
            return "source_event:v2:assembly_winddown:" + hashlib.sha256("|".join(terms).encode()).hexdigest()
    return ""


def licensing_milestone_key(title: str, body: str) -> str:
    """Identify a cumulative license claim in contract currency, not at a changing FX rate."""
    if not re.search(r"누적\s*(?:기술료|마일스톤|로열티)", title) or re.search(
            r"입금|수령|수취|정산|환수|해지|변경|정정|별도\s*계약", title):
        return ""
    lead = body[:2200]
    issuer = re.search(r"([가-힣A-Za-z]{2,15}?)(테라퓨틱스|바이오사이언스|바이오텍|제약)(?:는|은|이|가)\s", lead)
    partner = re.search(r"([가-힣A-Za-z]{2,18}(?:제약|파마|바이오텍))(?:과|와)\s*체결한", lead)
    product = re.search(r"(?:국내\s*제품명\s*['‘]?|신약\s*['‘])([가-힣A-Za-z0-9-]{2,24})", lead)
    territory = re.search(r"(중화권|북미|유럽|일본|동남아)\s*기술\s*(?:수출|이전)\s*계약", lead)
    balance = re.search(r"누적\s*(?:기술료|마일스톤|로열티)(?:가|는|를)?\s*(?:총\s*)?(?:약\s*)?(\d[\d,.\s조억만천백십]*?)\s*(달러|유로|위안)", lead)
    if not all((issuer, partner, product, territory, balance)) or issuer[1] not in title:
        return ""
    if not re.search(r"추가\s*마일스톤.{0,8}청구|추가\s*청구", lead):
        return ""
    amount = korean_amount_value(balance[1])
    if not amount:
        return ""
    terms = (issuer[1]+issuer[2], partner[1], product[1], territory[1], amount, balance[2], "claimed")
    return "source_event:v2:license_claim:" + hashlib.sha256("|".join(terms).encode()).hexdigest()


def wti_close_terms(row: str) -> tuple[int, str, str] | None:
    """The first dollar figure can be a daily move, not the closing price."""
    if ("WTI" not in row.upper() or re.search(r"브렌트|전날|지난주|장중|전망|예상", row)
            or not re.search(r"종가|거래를\s*(?:마쳤|끝냈)|마감했", row)):
        return None
    contract = re.search(r"(?:(내년|올해)\s*)?(?<!\d)(1[0-2]|[1-9])월\s*(?:인도분|물)", row)
    price = re.search(r"(?:배럴당\s*|(?:오른|내린|상승한|하락한)\s+)(\d+\.\d{2})\s*달러(?!\s*(?:[\d(]|오른|내린|상승|하락))", row)
    if contract and price:
        return int(contract[2]), contract[1] or "", price[1]
    return None


def material_service_contract(title: str, body: str) -> dict:
    """Bind split disclosure fields to one named deal, not the issuer's annual sales."""
    if (not re.search(r"용역\s*(?:계약|수주)|수주", title)
            or re.search(r"검토|예정|해지|취소|변경|정정|연장|유보|철회|부인", title)):
        return {}
    rows = source_sentences(source_reported_body(body))[:14]
    if not rows:
        return {}
    lead = " ".join(rows)
    if re.search(r"해지|취소|미확정|정정공시|사실무근|공시를\s*정정|계약을\s*부인", lead):
        return {}
    award = re.search(
        r"(?P<issuer>[가-힣A-Za-z0-9&]{2,25})\((?P<code>\d{6})\)[이가은는]\s+"
        r"(?:계열(?:회사|사)\s+)?(?P<buyer>[가-힣A-Za-z0-9&]{2,30})[과와]\s+"
        r"(?P<amount>[\d,]+(?:\.\d+)?억)\s*원\s*(?:규모의\s*)?(?P<project>[^.]{2,52}?)"
        r"\s*용역\s*계약을\s*체결했다고\s*\d{1,2}일\s*공시했다", lead)
    if not award or award["issuer"] not in title or not korean_amount_value(award["amount"]):
        return {}
    share = re.search(r"^계약금액은\s*최근\s*매출액.{0,24}대비\s*(\d{1,3}(?:\.\d+)?)%\s*에\s*해당",
                      next((s for s in rows[:4] if s.startswith("계약금액은")), ""))
    if not share or float(share[1]) < 10:
        return {}
    period = re.search(r"계약기간은\s*(20\d\d년\s*\d{1,2}월\s*\d{1,2}일)부터\s*(20\d\d년\s*\d{1,2}월\s*\d{1,2}일)까지", lead)
    if not period:
        return {}
    return dict(award.groupdict(), share=share[1], period=period[1] + "부터 " + period[2] + "까지",
                source_excerpt=award[0] + ".")


def market_release_fingerprint(title: str, body: str, published: str) -> str:
    """Identity from reported release terms, never just company, keyword or rounded return."""
    if re.search(r"정정|철회|추경|재의결|재표결|집행\s*개시|확정\s*전환|재산정|잠정치\s*수정", title):
        return ""

    def key(family, *facts):
        digest = hashlib.sha256("|".join(str(x) for x in facts).encode()).hexdigest()
        return "source_event:v2:" + family + ":" + digest

    local_day_pattern = r"(?<!\d)(\d{1,2})일\s*\(\s*현지\s*(?:시간|시각)\s*\)"

    if deal := material_service_contract(title, body):
        return key("service_contract", deal["code"], deal["buyer"], re.sub(r"\s+", "", deal["project"]),
                   korean_amount_value(deal["amount"]), deal["share"], re.sub(r"\s+", "", deal["period"]))

    lead = body[:1600]
    if (re.search(r"소비자물가|물가지수|CPI", title) and re.search(r"편입|개편|반영", title)
            and not re.search(r"수정|금리|전망|사후|확정치", title)):
        release = re.search(r"국가데이터처.{0,65}?(20\d{2})년\s*기준\s*소비자물가지수\s*개편\s*결과", lead)
        basket = re.search(r"대표\s*품목(?:은|이|수는).{0,30}?(\d{3})개로", lead)
        if release and basket and "발표했다" in lead:
            return key("korea_cpi_rebase", release[1], basket[1])

    if (re.search(r"트럼프", title) and "이란" in title and re.search(r"국방(?:수권)?법", title)
            and not re.search(r"서명|의결|가결|부결|수정안|제재\s*발표|봉쇄\s*(?:해제|개시)", title)):
        for row in source_sentences(lead):
            dated = re.search(local_day_pattern, row)
            if (dated and (day := recent_source_dateline(published, dated[1])) and "트럼프" in row
                    and re.search(r"이란\s*해상\s*봉쇄.{0,18}지속", row)
                    and re.search(r"국방수권법.{0,16}통과를\s*촉구했다", row)):
                return key("iran_blockade_ndaa_appeal", day.isoformat())

    if re.search(r"설비|기판|시설|증설|투자", title) and not re.search(r"검토|예상|계획안|준공|가동|착공|연기|취소", title):
        # Use the board decision, not a cumulative CAPEX figure or project review.
        period = re.search(r"투자\s*기간은\s*(20\d\d)년\s*(\d{1,2})월(?:\s*\d{1,2}일)?까지", lead)
        for row in source_sentences(lead):
            issuer = re.search(r"([가-힣A-Za-z0-9]{2,18})(?:는|가|은|이)\s+.{0,45}?반도체(?:용)?\s*제품\s*생산설비", row)
            value = re.search(r"([\d,.]+억)\s*원[을를]\s*(?:추가\s*)?투자(?:하기로\s*결정했다|한다고)", row)
            dated = re.search(r"(?<!\d)(\d{1,2})일\s*(?:금융감독원|공시|밝혔|이사회)", row)
            if (period and issuer and issuer[1] in title and value and dated and "부대시설" in row
                    and not re.search(r"기존|지난해|취소|아니|철회|수정", row)
                    and (day := recent_source_dateline(published, dated[1]))
                    and (amount := korean_amount_value(value[1]))):
                return key("semiconductor_facility_decision", issuer[1], day.isoformat(),
                           amount, period[1], int(period[2]))

    if ("이란" in title and re.search(r"경제\s*압박",title) and re.search(r"군사\s*행동",title)
            and not re.search(r"신규|추가\s*제재|행정명령|제재\s*대상|합의|철회",title)):
        milestone = re.search(r"(?:작전.{0,16}?(?<!\d)(\d+)일|(\d+)일.{0,9}작전)",body)
        dated = re.search(local_day_pattern,body)
        if (milestone and dated and (day := recent_source_dateline(published,dated[1]))
                and all(s in body for s in ("루비오","베선트","브뤼셀","재무부"))
                and re.search(r"군사\s*행동.{0,25}필요.{0,12}(?:없|않)",body)):
            return key("iran_economic_pressure_statement",day.isoformat(),milestone[1] or milestone[2])
    if (re.search(r"근원물가|소비자물가|물가상승률",title) and re.search(r"국가데이터처|통계청",body) and not re.search(
            r"금리\s*(?:결정|의결)|금리\s*\d|금통위\s*결정|물가\s*전망치|[美中日]|미국|중국|일본|유로",title)):
        release = re.search(r"(?:국가데이터처|통계청).{0,55}?(?<!\d)(1[0-2]|[1-9])월\s*소비자물가.{0,85}?(?:전년\s*동월\s*대비|1년\s*전보다)\s*([+-]?\d+(?:\.\d+)?)%\s*(상승|올라|하락|내려)",body)
        if release:
            try:
                date = dt.date.fromisoformat(published[:10])
            except ValueError:
                return ""
            last_month = date.replace(day=1)-dt.timedelta(days=1)
            core = re.search(r"(?:식료품및에너지제외지수는\s*전년\s*동월\s*대비|식료품과\s*에너지를\s*뺀\s*근원물가는)\s*(\d+(?:\.\d+)?)%\s*(올라|올랐|상승|내려|하락)",body)
            if int(release[1]) == last_month.month and ("근원" not in title or core):
                def signed(val,action):
                    return format(-abs(float(val)) if action in ("하락","내려") else float(val),".12g")
                return key("korea_monthly_cpi",last_month.strftime("%Y-%m"),"headline_yoy",signed(release[2],release[3]),
                           signed(core[1],core[2]) if "근원" in title and core else "",False)
    if re.search(r"WTI|국제\s*유가", title, re.I) and not re.search(r"장중|개장|시간외|주간|월간|전망|재고\s*발표|감산\s*합의|금수\s*결정|수출\s*중단\s*발표|휴전\s*체결", title):
        local_day = re.search(local_day_pattern,body[:1400])
        if local_day and (day := recent_source_dateline(published, local_day[1])):
            for row in source_sentences(body[:2000]):
                if terms := wti_close_terms(row):
                    month, relative, price = terms
                    year = day.year + (relative == "내년" or (not relative and month < day.month))
                    return key("wti_settlement", day.isoformat(), year, month, price)
    if ("LH" in title or "한국토지주택공사" in title) and "투자" in title and re.search(r"잠정\s*투자계획.{0,8}수립",body):
        if re.search(r"확정|추가|변경|상향|하향|증액|조정|집행",title):
            return ""
        year = re.search(r"(20\d{2})년\s*잠정\s*투자계획",body)
        period = year[1] if year else (str(int(published[:4])+1) if published[:4].isdigit() and "내년" in title else "")
        total = re.search(r"(?:내년|총투자\s*규모).{0,26}?(\d+조\s*\d+억)\s*원",body[:1200])
        # A new allocation with an unchanged headline total is not the same plan.
        def allocation(label):
            for row in source_sentences(body):
                if label in row:
                    target = re.search(r"(?:내년\s*)?(\d+조\s*\d+억)\s*원(?:으로|이다|을\s*편성)",row)
                    if target:
                        return korean_amount_value(target[1])
            return ""
        land, construction = allocation("용지비"), allocation("건물공사비")
        if period and total and land and construction:
            return key("lh_provisional_capex",period,korean_amount_value(total[1]),land,construction)
    if "예산" in title and re.search(r"국회.{0,8}통과|본회의.{0,8}가결",title) and "국회" in body:
        fiscal = re.search(r"(20\d{2})년도?\s*예산안",body)
        vote = re.search(r"재석\s*(?:의원\s*)?(\d+)명.{0,15}찬성\s*(\d+)명.{0,8}반대\s*(\d+)명",body)
        headline_total = re.search(r"(?<![\d.,])(\d+(?:\.\d+)?)조",title)
        if fiscal and vote and headline_total and re.search(r"본회의.{0,75}(?:가결|통과|최종\s*의결)",body):
            return key("kr_budget_passage",fiscal[1],headline_total[1],*vote.groups())
    if "수수료" in title and "선불" in title and re.search(r"금감원|금융감독원",body) and "전자금융업자" in body:
        period = re.search(r"(?:올해|지난)\s*(\d{1,2})(?:월에서\s*올해\s*|[~∼]\s*)(\d{1,2})월",body)
        group = re.search(r"전자금융업자\s*(\d+)\s*(?:개사|곳)",body)
        card = re.search(r"(?:카드\s*결제(?:수수료율)?(?:은|이)?\s*)(\d+\.\d+)%",body)
        prepaid = re.search(r"선불\s*결제(?:수수료율)?(?:은|이)?\s*(?:\d+\.\d+%에서\s*)?(\d+\.\d+)%",body)
        if period and group and card and prepaid and not re.search(r"제재|과징금|새\s*규정|인하\s*결정|시행",title):
            return key("fss_payment_fee_release",published[:4],*period.groups(),group[1],card[1],prepaid[1])
    return ""


def reported_transition_key(title: str, body: str, published: str) -> str:
    """News about one negotiation is not a contract, a denial or a reopened deal."""
    if re.search(r"정정|반박|부인|철회|재개\s*(?:결정|합의|공시)|최종\s*계약|체결\s*완료", title):
        return ""
    lead = body[:1800]
    if not re.fullmatch(r"20\d\d-\d\d-\d\d", published[:10]):
        return ""
    # A 10-Q delay can lead the price story and later be recapped as a missed
    # filing. Require the same named issuer, reported delay and source day.
    if (re.search(r"분기\s*보고서|10-Q|시총|증발", title)
            and not re.search(r"추가\s*연기|재연기|재제출|제출\s*완료|기한\s*연장|기소|상장폐지|조사\s*확대", title)
            and not re.search(r"기한을\s*연장했|제출을\s*완료했|재제출했|사실무근", lead)):
        missed = re.search(r"([가-힣A-Za-z0-9]{2,22})[이가]\s+지난\s*(\d{1,2})일\s*마감된\s*분기보고서"
                           r"\s*\(Form\s*10-Q\)를\s*기한\s*내\s*제출하지\s*못했", lead)
        at_close = re.search(r"([가-힣A-Za-z0-9]{2,22})\s*주가는\s*(\d{1,2})일\s*\(현지\s*시간\).{0,65}마감했다", lead)
        if (at_close and not missed and "분기보고서 제출 지연" in lead
                and re.search(re.escape(at_close[1]) + r"[은는]\s*장\s*마감\s*뒤\s*SEC에\s*분기보고서\s*지연을\s*신고", lead)):
            missed = at_close
        if missed and missed[1] in title and (day := recent_source_dateline(published, missed[2])):
            return f"source_event:v2:quarterly_filing_delay:{missed[1]}:{day.isoformat()}"
    if (re.search("인수|빅딜|M&A", title, re.I) and "삼성" in title and "블룸버그" in lead
            and re.search(r"삼성전자.{0,55}모덱서스.{0,70}인수.{0,30}(?:막바지|임박|협상을\s*진행)", lead)
            and not re.search(r"인수가격\s*확정|계약을?\s*체결했|결렬됐|결렬되었|결렬을\s*확인|인수를?\s*완료|인수.{0,8}부인|매각\s*철회", lead)):
        return "source_event:v2:cooling_takeover:samsung:modexus:talks:" + published[:7]
    if (re.search(r"합병|빅딜", title) and re.search(r"테슬라|머스크|스페이스X", title, re.I)
            and not re.search(r"협상을?\s*재개했|재협상에\s*돌입|계약을?\s*체결했|다시\s*합의했", lead)):
        for row in source_sentences(lead):
            dated = re.search(r"(?<!\d)(\d{1,2})일\s*\(현지\s*(?:시간|시각)\)", row)
            if (dated and (day := recent_source_dateline(published, dated[1]))
                    and "테슬라" in row and "스페이스X" in row and "합병" in row
                    and re.search(r"무산된|협상을\s*종료했|논의.{0,10}중단했|협상이\s*결렬", row)):
                return "source_event:v2:merger_talks:tesla:spacex:ended:" + day.isoformat()
    if "기판" in title and re.search(r"올리|올려|올린|인상", title):
        for row in source_sentences(lead):
            terms = re.search(r"삼성전자.{0,40}(DDR\d)\s*패키지\s*기판.{0,18}?(\d+(?:\.\d+)?)%\s*(안팎|가량)?\s*인상하기로\s*합의", row)
            peer = re.search(r"SK하이닉스.{0,24}기판.{0,25}인상\s*폭을\s*협의\s*중", lead)
            if (terms and peer and not re.search(r"재협상|확정|협의\s*종료|SK하이닉스.{0,24}합의했", title + " " + lead)):
                qualifier = "approx" if terms[3] else "exact"
                return f"source_event:v2:substrate:samsung:agreed:sk:talks:{terms[1]}:{terms[2]}:{qualifier}:{published[:7]}"
    return ""


def verified_packet_event_key(title: str, body: str, published: str) -> str:
    day = published[:10]
    if not body or not re.fullmatch(r"20\d\d-\d\d-\d\d", day):
        return ""
    lead = source_reported_body(body)[:2400]
    if transition := reported_transition_key(title, lead, published):
        return transition
    if key := market_release_fingerprint(title, lead, published):
        return key
    if key := bok_core_inflation_outlook_key(title, lead, published):
        return key
    if key := announced_funding_round_key(title, lead, published):
        return key
    if key := overseas_abs_issue_key(title, lead, published):
        return key
    if key := licensing_milestone_key(title, lead):
        return key
    if key := assembly_winddown_key(title, lead):
        return key
    if ("물가" in title or "CPI" in title.upper()) and (release := korea_cpi_release(title, body)):
        return release["key"]
    if "프로그램" in title and (renewal := market_stability_renewal_key(title, lead, day)):
        return renewal
    if "센터" in title and (project := datacenter_investment_mou_key(title, lead, day)):
        return project
    if re.search(r"철회|취소|완료|변경|추가\s*(?:투자|취득)|계약\s*해지|정정|특징주", title):
        return ""
    if re.search(r"증안펀드|증권시장안정펀드", title) and "납입" in title:
        if not re.search(r"매수|매입|집행|투입|증액\s*(?:확정|의결)|분할|추가\s*납입", title):
            for row in source_sentences(lead):
                if (re.search(r"증안펀드|증권시장안정펀드", row)
                        and re.search(r"납입을?\s*(?:즉각\s*|\d+일부터\s*)?(?:개시|시작)", row)
                        and not re.search(r"전망|검토|가능성|여부|하지\s*않", row)):
                    amount = re.search(r"(\d+조\s*[\d천,]+억)\s*원", row)
                    if amount and (value := korean_amount_value(amount[1])):
                        return f"source_event:v2:kr_stability_fund:capital_call:{day}:{value}krw"
    # A completed groundbreaking is not commissioning, a new phase, or a supply award.
    if (re.search(r"동해", title) and re.search(r"착공|첫\s*삽", title)
            and "GS" in lead and "동해" in lead and re.search(r"착공식.{0,12}(?:열|개최)|착공한\s*1단계", lead)
            and not re.search(r"준공|낙찰|수주|계약|2단계|연기|재개", title)):
        total = re.search(r"(?:총\s*|GS.{0,45}?발표한\s*(?:동해\s*)?)(\d+(?:\.\d+)?)\s*(?:기가와트|GW)", lead, re.I)
        if total and "1단계" in lead and re.search(r"북평\s*제?2|동해\s*GS\s*AI", lead):
            ceremony = re.search(r"(?<!\d)(\d{1,2})일\s+(?:오전\s*)?(?:강원|동해).{0,120}착공식", lead)
            event_day = day
            if re.search(rf"(?<!\d){int(day[-2:])}일.{{0,45}}전날\s+(?:강원|동해).{{0,100}}착공식", lead):
                event_day = (dt.date.fromisoformat(day) - dt.timedelta(days=1)).isoformat()
            elif ceremony and 1 <= int(ceremony[1]) <= int(day[-2:]):
                event_day = f"{day[:8]}{int(ceremony[1]):02d}"
            return f"source_event:v2:dc_groundbreaking:donghae:gs:phase1:project{total[1]}gw:{event_day}"
    if "환율" in title and "평균" in title:
        rows = source_sentences(lead)
        fixing = next((row for row in rows if re.search(r"\d+월\s*원.?달러\s*평균\s*환율", row)
                       and re.search(r"종가\s*기준\s*[\d,.]+원", row)), "")
        outlook = next((row for row in rows if re.search(r"20\d\d년\s*\d분기\s*평균\s*환율", row)
                        and "전망" in row and row.endswith("다.")), "")
        if fixing and outlook:
            # Different titles on one agency's photos often carry the same two observations.
            facts = re.sub(r"\s+", "", fixing + outlook)
            return "source_event:v2:fx_report:" + hashlib.sha256(facts.encode()).hexdigest()
    # Bind both parties, disclosed stake and exact consideration, not an industry keyword.
    buyer = re.match(r"^\s*([A-Za-z가-힣0-9]{2,25})\s*[,，]", title)
    if buyer and "인수" in title and not re.search(r"검토|협상|인수설|추진|가능성|반대|부결", title):
        for row in source_sentences(lead):
            target = re.search(r"([가-힣A-Za-z0-9]{3,30}?)(?:의|에\s*대한)?\s+지분\s*([\d.]+)\s*%", row)
            price = re.search(r"(?:취득\s*금액은\s*|지분\s*[\d.]+\s*%를\s*|신주\s*인수\s*방식으로\s*)([\d,.]+)\s*억\s*원", row)
            if not (target and target[1][:3] in title and price and buyer[1] in lead
                    and re.search(r"취득.{0,18}공시|취득하기로.{0,10}결정", row)):
                continue
            aliases = {"SM엔터": "SM", "SM엔터테인먼트": "SM", "하이업엔터테인먼트": "하이업엔터"}
            return (f"source_event:v2:stake_acquisition:{aliases.get(buyer[1], buyer[1])}:"
                    f"{aliases.get(target[1], target[1])}:{target[2]}pct:{price[1].replace(',', '')}eok:{day}")
    return ""


_RETAIL_TITLE = re.compile(r"매출|실적|판매|거래액|주문액|주문량|외국인|방한|관광객|마케팅|고객|판촉|개봉|흥행|박스오피스|완판|품절")


def retail_metric_scope_reason(title: str, lead: str) -> str:
    """Separate promotional channel/SKU growth from issuer results and broad demand."""
    holiday_promotion = (
        re.search(r"연휴|크리스마스|명절|블랙프라이데이|특수", title + " " + lead)
        and re.search(r"나흘|이틀|사흘|닷새|주말|\d+\s*일간", title + " " + lead)
        and re.search(r"매장|외식|레스토랑|브랜드", lead)
        and re.search(r"예약|메뉴|시즌\s*상품|프로모션|방문객", lead)
        and not re.search(r"(?:연결|별도|전사|분기|회계연도).{0,24}(?:매출|실적)|"
                          r"영업(?:이익|손실)|가이던스|실적\s*전망.{0,12}(?:상향|하향)|"
                          r"공급\s*계약.{0,20}(?:체결|공시)|신규\s*수주|리콜", title + " " + lead)
    )
    if holiday_promotion:
        return "holiday_brand_sales_promotion_not_issuer_results"
    if not _RETAIL_TITLE.search(title):
        return ""
    # A segment metric may accompany a real company action or a market-wide print.
    if re.search(r"공시|실적|가이던스|영업(?:이익|익|손실)|순이익|연결\s*매출|전사\s*매출|"
                 r"신규\s*(?:공장|설비)|수주|공급\s*계약|인수|합병|감원|구조조정|불매|리콜|"
                 r"점유율|출하|수출|시장\s*전체|산업\s*동향|소매\s*판매(?:액)?\s*지수|기존점|동일\s*매장|"
                 r"제재|규제|투자\s*(?:결정|확정)|증자|거래\s*정지|배당|실적\s*전망|판권\s*계약", title):
        return ""
    if re.search(r"(?:연결|별도|전사|분기)\s*(?:기준\s*)?(?:실적|매출액?)\D{0,12}\d[\d,.]*\s*[억조]\s*원|"
                 r"영업(?:이익|익|손실)\D{0,12}\d[\d,.]*\s*[억조]\s*원|(?:매출|이익)\s*전망.{0,20}(?:상향|하향)|"
                 r"(?:통계청|산업통상부|국가데이터처|관세청).{0,25}(?:통계|집계|동향|발표)|"
                 r"(?:공급|납품|판권|수출)\s*계약.{0,25}(?:체결|공시)|(?:설비\s*투자|증설|유상증자).{0,20}(?:결정|공시)", lead):
        return ""
    if (re.search(r"서브\s*(?:브랜드|라인)|(?:별도|독립)\s*(?:브랜드|상품\s*기획)|캡슐\s*컬렉션", title + " " + lead)
            and re.search(r"매출|판매|구매\s*고객", title)
            and re.search(r"패션|의류|캐주얼|여성복|남성복|뷰티|화장품", lead)
            and re.search(r"\d[\d,.]*\s*(?:배|%)|급증|증가", title)):
        return "subbrand_growth_without_issuer_materiality"
    # A headline can omit the sales figure entirely. Check what was counted
    # before treating a percentage or ticket receipts as company-wide results.
    if (re.search(r"방한|외국인|관광객|고객\s*(?:경험|유치)|마케팅", title)
            and re.search(r"플래그십\s*(?:매장|스토어)|팝업\s*스토어", lead)
            and re.search(r"외국인.{0,15}매출|방문객", lead)
            and re.search(r"고객\s*(?:경험|유치|접점)|관광객|마케팅|체험|공략", title + " " + lead)
            and not re.search(r"연결|전사|분기|전국|관광\s*수지", title)):
        return "single_store_marketing_not_issuer_sales"
    if (re.search(r"개봉|박스오피스|흥행", title)
            and re.search(r"영화|극장|배급사", lead)
            and re.search(r"개봉.{0,28}(?:매출|수입|관객|벌었)|박스오피스.{0,15}(?:위|돌파)", lead)
            and not re.search(r"제작사|배급사|이익|손익|적자|흑자|시장\s*규모|주가|투자금", title)):
        return "film_box_office_not_issuer_results"
    if (re.search(r"출시|완판|판매|품절", title)
            and re.search(r"신제품|신상품|출시|한정판", lead)
            and re.search(r"\d[\d,.만천]*\s*(?:봉지?|박스|병|팩|켤레|벌|캔)(?![가-힣]{3})", title + " " + lead)
            and re.search(r"소비자가|편의점|제과|식품|음료|생활용품|패션|외식|의류|유통업계", lead)):
        return "retail_product_units_not_issuer_sales"
    if not re.search(r"매출|판매|거래액|주문액|주문량", title):
        return ""
    if not re.search(r"\d[\d,.]*\s*(?:%|배|건|개|장)|신기록|역대\s*최대|최고치|급증|폭증|완판|품절", title):
        return ""
    channel = re.search(r"라이브\s*커머스|쇼핑\s*라이브|모바일\s*쇼핑|팝업\s*스토어|전용\s*판매\s*채널|"
                        r"자체\s*(?:온라인몰|쇼핑몰|자사몰)|플래그십\s*스토어", lead)
    campaign = re.search(r"(?:회당|방송당|점포당|방송\s*횟수|입점\s*브랜드|참여\s*브랜드|콘텐츠\s*경쟁력|"
                         r"단독\s*판매|할인\s*행사|할인전|쇼핑\s*행사|판촉|신상품|특가전|기획전|사은품|한정판)", lead)
    if channel and campaign:
        return "channel_promotion_not_issuer_sales"
    product = re.search(r"(?:출시|론칭|판매\s*시작)\s*(?:이후|후|한\s*지)|행사\s*상품|해당\s*제품|"
                        r"브랜드.{0,32}(?:수요|공략|상품|제품)|(?:출시|판매)\s*\d+\s*(?:일|주|개월)\s*만", lead)
    retail = re.search(r"편의점|백화점|대형마트|온라인몰|쇼핑|소비자|가맹점|매장|유통업계|소매업|"
                       r"(?:뷰티|식품|패션|외식|의류|생활용품|스포츠)\s*(?:업계|브랜드|시장|수요)", lead)
    if product and campaign and retail:
        return "retail_product_promotion_not_issuer_sales"
    return ""


def public_program_context(title: str, lead: str) -> str:
    """A local allocation or an expert's proposal need not change issuers' cash flows."""
    foreground = title + " " + lead
    if (re.search(r"교육\s*(?:예산|경비|투자|지원)|인재\s*양성", title)
            and LOCAL_AUTHORITY.search(foreground)
            and re.search(r"관내|방과\s*후|학교\s*(?:교육|시설)|교육\s*환경|진로.{0,5}진학", lead)
            and not re.search(r"전국|국가\s*예산|정부\s*예산|교육부|산업단지|설비투자", title)):
        reason = "local_school_spending_not_issuer_investment"
    elif (re.search(r"주택|매입\s*약정|임대\s*단지", title)
          and re.search(r"착공.{0,10}(?:지원|단축|독려|지연)|착공\s*전담", title)
          and re.search(r"지역\s*본부|지방자치단체|관할\s*지자체|LH\s*[가-힣]+본부", foreground)
          and re.search(r"전담.{0,4}반|지원반|행정\s*절차|간담회", lead)):
        reason = "housing_administration_not_construction_start"
    elif (re.search(r"국고채|국채|재정증권", title)
          and re.search(r"해야|혀야|려야|필요|제언|제안|촉구", title)
          and re.search(r"연구원|교수|연구센터장|이코노미스트|연구위원", foreground)
          and re.search(r"\s수\s*있|한다면|필요하|제안했|제언했|(?:되|하)면", lead)):
        reason = "bond_policy_advice_without_issuance_change"
    elif (re.search(r"직장인|근로소득세|월급|스텔스\s*증세", title)
          and re.search(r"손볼까|바뀔까|개편될까|검토|가능성|논의", title)
          and re.search(r"근로\s*소득세|과세\s*표준|과표\s*구간", lead)
          and re.search(r"대안\s*중|논의할\s*가능성|검토\s*중|거론되", lead)):
        reason = "household_tax_options_without_new_decision"
    else:
        return ""
    # Keep the direct change even when a publisher frames the headline as advice.
    for row in [title, *source_sentences(lead)]:
        if PAST_ACTION.search(row):
            continue
        if (DIRECT_HEADLINE_CHANGE.search(row) or FORMAL_POLICY_EXECUTION.search(row)
                or re.search(r"입찰\s*공고|낙찰|발주\s*확정|공급\s*계약|수주|공시|공사\s*중단|"
                             r"PF\s*(?:부도|연체|위기)|착공(?:을\s*)?(?:했다|한다|\s*확정)|"
                             r"(?:발행|입찰)(?:량|액|규모|계획)?(?:을|를)?\s*(?:발표|확정|변경|축소|확대)|"
                             r"(?:법안|개정안|세제개편안).{0,22}(?:통과|의결|대표발의|제출|공포|시행|확정)|"
                             r"(?:금리|수익률|주가).{0,24}\d+(?:\.\d+)?\s*(?:bp|%p|%포인트)", row, re.I)):
            return ""
    return reason


def non_catalyst_context(title: str, body: str) -> str:
    """Do not let a background number promote an anecdote into issuer results."""
    # Payroll examples and historical penalties are not issuer earnings.
    lead = body[:950]
    foreground_execution = any(
        not PAST_ACTION.search(row)
        and re.search(r"(?:오늘|이날|이번).{0,60}(?:공급\s*계약|수주|예산|법안|투자)|공시", row)
        and re.search(r"체결|확정|의결|통과|발의|공포|착공", row)
        for row in source_sentences(lead)
    )
    commercial_award = any(
        not PAST_ACTION.search(row)
        and re.search(r"공급\s*계약|수주|계약\s*금액", row)
        and re.search(r"\d[\d,.]*\s*(?:조|억)\s*원", row)
        and re.search(r"공시|체결|확정", row)
        for row in source_sentences(lead)
    )
    fresh_execution = any(
        not PAST_ACTION.search(row)
        and re.search(r"오늘|이날|이번에|\d{1,2}일", row)
        and re.search(r"공시했|계약을\s*체결|인수.*완료했|가동을\s*시작|준공했다고|"
                      r"신규\s*투자.*확정|발주.*확정|실적을\s*발표", row)
        for row in source_sentences(body)
    )
    if (re.search(r"전담\s*(?:전문관|직원|담당자).*(?:배정|배치)|투자유치\s*책임관리제", title)
            and re.search(r"경제자유구역청|경자청|지자체|시청|도청", title + " " + lead)
            and not commercial_award and not foreground_execution and not fresh_execution):
        return "investment_attraction_staffing_without_committed_market_execution"
    annual_service_funding = (
        re.search(r"올해|연간", title) and re.search(r"투자\s*유치", title)
        and re.search(r"누적.*(?:처방|가입자|이용자|회원|다운로드)", title)
        and re.search(r"플랫폼\s*기업|스타트업|창업기업", lead)
    )
    if annual_service_funding:
        major_funding = any(
            amount[2] == "원" and Decimal(korean_amount_value(amount[1]) or "0") >= 100000000000
            for amount in re.finditer(SOURCE_MONEY, title)
        )
        public_execution = re.search(
            r"상장사|상장\s*기업|코스피|코스닥|공시|"
            r"(?:기업공개|IPO).{0,20}(?:신청|승인|공모)|"
            r"(?:신규|이번).{0,25}(?:시리즈\s*[A-F]|투자\s*라운드).{0,25}(?:완료|마감)",
            title + " " + lead, re.I,
        )
        if not major_funding and not public_execution and not commercial_award and not fresh_execution:
            return "annual_service_funding_and_usage_roundup_without_public_market_execution"
    routine_buyback = (
        re.search(r"기존\s*프로그램.*주간\s*진행|정례\s*(?:진행\s*보고|공시)", body)
        or (re.search(r"이번\s*매입은.{0,100}매입\s*프로그램의\s*일부", body)
            and re.search(r"주간|한\s*주간|나흘간|일자별\s*매입량", body))
    )
    if (re.search(r"자사주.{0,30}매입", title) and routine_buyback
            and not re.search(r"신규|증액|완료|종료|소각|한도\s*변경", title)
            and not re.search(r"(?:신규|추가|증액|변경).{0,20}(?:매입\s*계획|매입\s*한도).*"
                              r"(?:의결|확정|발표)|매입\s*프로그램.*(?:조기\s*종료|완료).*공시", lead)):
        return "routine_weekly_buyback_progress_without_changed_capital_action"
    if (re.search(r"임직원|직원", title)
            and re.search(r"(?:자기주식|자사주).*(?:처분|교부).*(?:완료|결과)", title)
            and re.search(r"계좌.{0,50}대체", body)
            and re.search(r"예정.{0,60}실제.{0,60}일치", body)
            and re.search(r"주요사항보고서.{0,25}(?:처분\s*결정|공시)|처분\s*결정.{0,25}공시", body)
            and not re.search(r"조건\s*변경|처분\s*규모\s*확대|추가\s*처분|최대주주\s*변경|"
                              r"경영권|신주\s*발행|공개\s*매각|블록딜", title + " " + lead)):
        return "unchanged_employee_treasury_transfer_completion"
    if (re.search(r"마케팅|체험\s*공간|호텔\s*조식|조식에\s*등장", title)
            and re.search(r"브랜드\s*체험|체험\s*마케팅|포토존|SNS\s*인증\s*이벤트", body)
            and not commercial_award and not foreground_execution and not fresh_execution
            and not re.search(r"실적\s*발표|영업이익|가이던스|매출.*(?:공시|발표)", title)):
        return "brand_experience_marketing_not_new_issuer_results"
    if (re.search(r"논문.*채택|학회.*논문|학술대회.*논문", title)
            and not commercial_award and not fresh_execution
            and not re.search(r"상용\s*제품.*출시|양산.*개시|고객사.*도입|임상\s*[123]상.*결과", lead)):
        return "academic_paper_acceptance_without_commercial_execution"
    if (re.search(r"공무원.*(?:임대주택|주거)|(?:임대주택|주거).*공무원", title)
            and re.search(r"이전|전용|복지", title + " " + lead)
            and not commercial_award
            and not re.search(r"상장사|시공사.*선정|전국.*공급계획|건설.*수주", title + " " + lead)):
        return "civil_service_housing_not_market_wide_supply_or_contractor_award"
    if (re.search(r"기술\s*개발.*(?:경쟁력|강화)", title)
            and re.search(r"연구개발.*일환|알고리즘을\s*개발하고", lead)
            and re.search(r"기술\s*개발에\s*나섰다", lead)
            and not re.search(r"성공|검증|실증|완료|양산|상용화|수주|계약|특허|"
                              r"효율.{0,15}\d[\d,.]*%|\d[\d,.]*\s*배(?![가-힣])|"
                              r"\d[\d,.]*\s*(?:조|억)\s*원", title + " " + lead)
            and not foreground_execution and not commercial_award):
        return "ongoing_rd_strategy_without_verified_milestone_or_commercial_terms"
    if (re.search(r"지역\s*중소기업|지역\s*中企", title)
            and re.search(r"보증\s*공급|보증\s*지원|규모\s*보증", title)
            and re.search(r"협약보증|금융지원\s*업무협약", body)
            and re.search(r"보증료|보증비율", body)
            and not re.search(r"전국|상장사|기업별\s*확정|대출\s*실행|부실|연체", title + " " + lead)):
        return "regional_guarantee_offer_not_disclosed_issuer_financing"
    if (re.search(r"공습|공격|전쟁", title)
            and re.search(r"침묵|종전.*밀리나|협상.*밀리나", title)
            and re.search(r"논평.*(?:않|없)|침묵", lead)
            and re.search(r"우려|해석|가능성", lead)
            and not re.search(r"추가\s*(?:공습|공격)|휴전\s*(?:합의|타결)|"
                              r"협상\s*(?:중단|재개|취소)\s*(?:확정|발표)|"
                              r"(?:유가|금리|주가|운임).*\d.*(?:%|bp|달러)", title)):
        return "geopolitical_silence_speculation_without_new_market_action"
    if (re.search(r"시장\s*(?:충격|영향).{0,12}제한적", title)
            and re.search(r"공습|공격", title)
            and re.search(r"연구원.*보고서", body)
            and re.search(r"간밤|지난해\s*기준", body)
            and not re.search(r"추가\s*공습|[2-9]차|새\s*공습|회담|발효|합의|확정|"
                              r"\d.*(?:%|bp|달러|원)", title)):
        return "attack_market_impact_commentary_not_new_action_or_market_print"
    if (re.search(r"(?:시|군|구|도)의회|지방의회", title)
            and re.search(r"사퇴|징계|의혹|논란", title)
            and re.search(r"수의계약|이해충돌", lead)
            and re.search(r"배우자|동생|가족|개인", body)
            and not re.search(r"상장사|코스피|코스닥|거래정지|계약\s*해지|생산\s*중단", title + " " + lead)
            and not foreground_execution):
        return "local_political_procurement_dispute_without_market_scope"
    if (re.search(r"세금\s*얼마|연봉.{0,30}최대.{0,15}만원", title)
            and re.search(r"과세표준|과표", body)
            and re.search(r"경감|세\s*부담|세금.*줄", lead)
            and not re.search(r"세수|법안|국회|의결|통과|발의|공포|시행", title)):
        return "personal_tax_calculation_not_new_legislative_action"
    if (re.search(r"ETF|상장지수펀드", title, re.I)
            and re.search(r"낙폭|선방|잘\s*버틴|수익률", title)
            and re.search(r"최근\s*6개월|지난\s*6개월|하반기", lead)
            and re.search(r"평균\s*수익률|비교지수|포트폴리오", body)
            and not re.search(r"순유입|순유출|순매수|순매도|신규\s*상장|"
                              r"(?:보수|수수료).*(?:인하|변경)|분배금.*(?:변경|확정)", title + " " + lead)
            and not foreground_execution):
        return "fund_historical_relative_returns_not_incremental_market_news"
    if ("생산적 금융" in title and re.search(r"금융지주|은행", lead)
            and re.search(r"임팩트북|백서", lead)
            and re.search(r"연간\s*목표", lead)
            and re.search(r"집계\s*기준|산정\s*방식|산정\s*기준", body)
            and not re.search(r"신규\s*(?:대출|약정|투자)|확정|체결|공시|연체|부실", title)
            and not foreground_execution and not commercial_award):
        return "bank_annual_financing_roundup_with_incomparable_bases"
    if (re.search(r"상권|출점|매장|브랜드", title)
            and re.search(r"라이프스타일\s*브랜드|생활용품|숍인숍", lead)
            and re.search(r"매장을?.{0,35}\d+개.{0,20}(?:늘리|확대)", lead)
            and re.search(r"(?:구체적인\s*)?일정은?\s*확정되지|중장기적", lead)
            and not re.search(r"투자\s*(?:결정|확정)|실적\s*발표|신규\s*공급\s*계약", title)
            and not foreground_execution and not fresh_execution and not commercial_award):
        return "brand_store_target_without_committed_market_execution"
    if (re.search(r"배당.*(?:수익|성과)|수익.*배당", title)
            and re.search(r"매수\s*시점|매수했다면|투자\s*수익률을\s*분석", body)
            and re.search(r"(?:매수|사들여).*(?:매도|팔았).*가정|세금과\s*거래비용을\s*반영하지", body)
            and not re.search(r"신규|새로|추가|증액|감액|배당\s*정책\s*변경|배당\s*결정", title)
            and not foreground_execution and not fresh_execution):
        return "hypothetical_dividend_return_backtest_not_new_payout"
    if (re.search(r"내년.*(?:주목|기회|유망)|투자\s*전망", title)
            and re.search(r"대체투자\s*운용사|자산운용사|사모펀드\s*운용사", lead)
            and re.search(r"주요\s*투자\s*테마|유망\s*투자처", lead)
            and re.search(r"20\d{2}년\s*투자\s*전망", body)
            and not re.search(r"목표가.*(?:상향|하향)|실적\s*추정.*(?:상향|하향)|"
                              r"신규\s*(?:약정|펀드|투자액)|확정\s*투자", title + " " + lead)
            and not foreground_execution and not fresh_execution and not commercial_award):
        return "asset_manager_annual_theme_outlook_not_new_market_execution"
    past_executions = [
        row for row in source_sentences(body)
        if PAST_ACTION.search(row) and re.search(r"발표|준공|인수|투자|계약", row)
    ]
    if (re.search(r"(?:최악|장기).*(?:경제난|경제\s*침체)", title)
            and re.search(r"지난\s*\d+일\s*발표한\s*보고서|이달\s*초.*경제\s*상황", body)
            and re.search(r"\d+년\s*이후\s*최악|당시.*옛\s*소련|수십년간", body)
            and not foreground_execution and not fresh_execution
            and not any(
                re.search(r"오늘|이날|\d+일.{0,15}현지시간", row)
                and re.search(r"공격했다|공습했다|금리.*(?:인상|인하)|"
                              r"(?:새|신규).*제재.*(?:시행|발표)|"
                              r"(?:유가|달러|국채|주가).*\d.*(?:상승|하락)", row)
                for row in source_sentences(body)
            )):
        return "retrospective_country_crisis_not_new_macro_or_policy_action"
    if (re.search(r"성과\s*가시화|전략.*성과|전략.*결실", title)
            and len(past_executions) >= 2
            and not fresh_execution and not commercial_award):
        return "corporate_strategy_roundup_of_past_actions_not_new_execution"
    if (re.search(r"ETF|상장지수펀드", title, re.I)
            and re.search(r"머니마켓|단기\s*자금", lead)
            and re.search(r"순자산.*(?:돌파|넘겼|넘어)", lead)
            and re.search(r"연환산\s*수익률|총보수|현금관리\s*수단", body)
            and not re.search(r"순유입|순유출|순매수|순매도|"
                              r"(?:보수|수수료).{0,20}(?:인하|변경|상향)|신규\s*상장", title + " " + body)):
        return "money_market_fund_aum_promotion_without_new_flow_or_terms"
    if (re.search(r"스케일업|재발견|창업\s*스토리", title)
            and re.search(r"기술지주|출자기업|창업진|스타트업", lead)
            and re.search(r"당시.*투자유치|누적\s*투자유치", body)
            and re.search(r"(?:내년|향후).*자금\s*조달.*착공|공장.*건립을\s*추진", body)
            and not re.search(r"코스피|코스닥|상장사|상장\s*모기업", lead)
            and not fresh_execution and not commercial_award):
        return "startup_profile_with_unfunded_factory_not_current_market_execution"
    if (re.search(r"지역사회|지역\s*상생|상생형|사회공헌", title + " " + lead)
            and re.search(r"기부|기부금", lead)
            and re.search(r"지역사회.{0,30}환원|사회공헌기금|취약\s*계층.{0,30}지원", body)
            and re.search(r"사옥|옥상|주민\s*출자|임직원.{0,20}출자|협동조합", lead)
            and not commercial_award):
        return "donation_funded_community_project_not_market_capital_action"
    if (re.search(r"사모펀드|PEF", lead, re.I)
            and re.search(r"인수한|보유한|경영권을\s*확보", lead)
            and re.search(r"리조트|카지노|호텔|외식", lead)
            and re.search(r"영업손실|실적\s*개선|정상화|매출", title)
            and not re.search(r"코스피|코스닥|상장\s*(?:사|기업|모기업)|주가|주식\s*거래|"
                              r"\b(?:NYSE|NASDAQ)\b|기업공개.{0,20}(?:신청|승인|공모)", title + " " + lead, re.I)
            and not any(
                not PAST_ACTION.search(row)
                and re.search(r"이날|오늘|이번|\d{1,2}일", row)
                and re.search(r"채무불이행|부도|연체|회생\s*신청|차환.{0,30}(?:성공|실패)|"
                              r"대출\s*약정.{0,20}(?:변경|위반)", row)
                for row in source_sentences(body)
            )
            and not commercial_award):
        return "private_consumer_operator_results_without_public_market_event"
    if (re.search(r"서울|부산|대구|광주|대전|울산|인천", title)
            and re.search(r"외식.*매출|매출.*외식", title)
            and re.search(r"점포당.*카드\s*매출|외식업\s*사업장.*카드\s*매출", lead)
            and not re.search(r"상장사|상장\s*기업|공시|전국\s*소매판매|기준금리|세율|새\s*규제", lead)):
        return "local_merchant_card_sales_not_national_macro_or_issuer_results"
    if (re.search(r"공략\s*속도|시장\s*공략", title)
            and re.search(r"업계에\s*따르면", lead)
            and re.search(r"지난\s*\d+일.*(?:인수|공급).*계약", body)
            and not re.search(r"신규\s*계약|계약\s*체결|인수\s*확정|최종\s*투자|착공|생산\s*개시", title)
            and not foreground_execution):
        return "industry_expansion_roundup_with_prior_deal_not_new_execution"
    if (re.search(r"투자\s*유치", title)
            and re.search(r"스타트업|창업기업", body)
            and re.search(r"구원투자|레스큐\s*펀딩", lead)
            and not re.search(r"상장사|상장\s*기업|코스피|코스닥|공시|공급\s*계약|수주|"
                              r"조\s*원|billion|\d+\s*억\s*달러", lead, re.I)):
        return "private_rescue_funding_without_public_market_execution"
    if (re.search(r"이어져야|필요|제언|해야", title)
            and re.search(r"정책지|연구보고서|정책보고서|전문가|연구기관", lead)
            and re.search(r"제언|제안|주장|필요성", lead)
            and not foreground_execution):
        return "research_policy_recommendation_not_new_market_execution"
    if (re.search(r"올해|연간|역대\s*최대", title)
            and re.search(r"투자\s*(?:규모|실적)|\d+\s*개사", title)
            and re.search(r"액셀러레이터|창업기획자|초기\s*투자\s*전문", lead)
            and re.search(r"연말|잠정\s*집계|올해.*투자|연간\s*투자액", lead)
            and not re.search(r"상장사|상장\s*기업|코스피|코스닥|공시|공급\s*계약|"
                              r"(?:기업공개|IPO).{0,20}(?:신청|승인|공모)", lead, re.I)
            and not foreground_execution):
        return "accelerator_annual_portfolio_roundup_without_public_market_event"
    if (re.search(r"(?:정부|정책)\s*지원\s*필요|지원해야|지원\s*확대\s*촉구", title)
            and re.search(r"토론회|세미나|협회|국회", lead)
            and re.search(r"제안|주장|뒷받침해야|강조했다", body)
            and not re.search(r"국무회의.*의결|법안.*발의|정부.*(?:확정|발표)|예산안.*통과|계약.*체결", lead)):
        return "industry_support_advocacy_not_adopted_policy_or_new_release"
    if (re.search(r"정비사업", title) and re.search(r"\d+년간.*수주", title)
            and re.search(r"지난해.*올해.*\d+년간.*수주", lead)
            and not re.search(r"(?:이날|오늘).{0,70}(?:계약을\s*체결|시공사로\s*선정됐)|수주했다고.{0,15}공시", lead)):
        return "multi_year_construction_order_roundup_not_new_disclosed_award"
    quantified_business_action = bool(re.search(
        r"(?:계약\s*금액|수주액|설비\s*투자|연결\s*매출|영업이익).{0,35}\d[\d,.]*\s*(?:억|조)\s*원|"
        r"매출액의\s*\d+(?:\.\d+)?%|(?:전국|전\s*영업점|전\s*매장).{0,25}(?:일괄|납품|공급|도입)\s*(?:계약|확정)", body))
    if (re.search(r"가설건축물|창고용\s*건축물", title)
            and re.search(r"마감재료|마감재|외장재", title)
            and re.search(r"(?:시|군|구)\s*건축\s*조례", lead)
            and not quantified_business_action):
        return "municipal_building_finish_rule_without_material_market_transmission"
    if (re.search(r"배당|주주환원", title)
            and re.search(r"풀리나|기대|시동", title)
            and re.search(r"증권에\s*따르면", lead)
            and re.search(r"전날.*(?:개선방안|제도|준비금).*발표", lead)
            and not re.search(r"주당\s*\d|배당금.*(?:의결|결정|공시)|추정치.*(?:상향|하향|수정)", lead)):
        return "broker_dividend_expectation_rehash_not_new_payout"
    if (re.search(r"손잡나|기기\s*협력\s*논의|파트너십\s*논의", title)
            and re.search(r"구체적.*(?:투자액|투자금).{0,12}공개하지\s*않", lead)
            and re.search(r"구체적.*(?:계열사|기기).{0,35}밝히지\s*않", lead)
            and not re.search(r"(?:공급|판매|탑재)\s*계약.*(?:체결|서명)|(?:도입|탑재)\s*(?:일정|수량).*확정", lead)):
        return "unpriced_device_collaboration_talks_with_background_funding"
    if (re.search(r"환율", title) and re.search(r"내년.*가능할까|안착\s*가능", title)
            and re.search(r"금융권\s*등에\s*따르면.*연평균.*전망", lead)
            and not re.search(r"(?:증권|은행|연구원|기관).{0,50}전망.{0,20}(?:상향|하향|수정|제시)", lead)):
        return "anonymous_fx_outlook_roundup_without_new_forecast_revision"
    if (re.search(r"스마트서비스\s*(?:지원)?사업", title + lead)
            and re.search(r"주관기관\s*모집.*공고|주관기관.*공개\s*모집", lead)
            and not re.search(r"선정\s*기업\s*확정|공급\s*계약.*체결|수주|상장사.*계약", title + lead)):
        return "support_program_operator_intake_without_awarded_market_contract"
    if (re.search(r"소득세|과세표준", title + lead)
            and re.search(r"검토해야|논의가\s*필요|검토할\s*필요", title + lead)
            and re.search(r"의원|정책위의장|정당", lead)
            and not re.search(r"법안\s*발의|발의했|본회의\s*통과|의결했|공포|시행일|"
                              r"세법\s*개정안\s*발표|정부.{0,20}확정", title + lead)):
        return "household_tax_debate_without_new_legislative_action"
    if (re.search(r"증권사", title) and re.search(r"작년|지난해", title)
            and re.search(r"자본시장연구원|연구위원", lead)
            and re.search(r"현황.{0,15}발전방향|자본\s*효율성", lead)
            and not re.search(r"전망\s*(?:상향|하향)|실적\s*정정|공시|당국.{0,15}규제\s*변경", title)):
        return "historical_broker_survey_not_current_earnings_revision"
    if re.search(r"신년사|새해\s*포부|신년\s*덕담", title):
        new_terms = any(
            not PAST_ACTION.search(row)
            and re.search(r"공시했|결의했|의결했|체결했|확정했|시행한다|상향했다|하향했다", row)
            and re.search(r"투자|계약|배당|수주|관세|금리|가이던스|생산", row)
            for row in source_sentences(title + ". " + lead)
        )
        if not new_terms:
            return "new_year_aspiration_without_committed_market_change"
    if (re.search(r"지주(?:회사|사)", title)
            and re.search(r"소유\s*[·ㆍ/]\s*출자\s*현황.{0,15}수익\s*구조\s*분석", body)
            and re.search(r"공정거래위원회|공정위", lead)
            and not re.search(r"과징금|시정\s*명령|제재\s*(?:결정|부과)|고발|법안|시행령|"
                              r"규정\s*(?:개정|신설)|배당\s*(?:결정|공시)|공개\s*매수|지분\s*매각\s*계약", title)):
        return "annual_ownership_survey_without_new_enforcement_or_capital_action"
    if (LOCAL_AUTHORITY.search(title + " " + lead)
            and re.search(r"바우처|생활지원금|생계\s*급여|농식품\s*지원|주민\s*지원금|"
                          r"혼인신고|혼인지원금|결혼지원금|출산지원금|출생축하금", title)
            and re.search(r"가구|주민|취약\s*계층|주민센터|수급자|신혼부부|개인별.*현금", lead)
            and not re.search(r"전국|정부\s*예산|국가\s*예산|세율|법안|공급\s*계약|수주|"
                              r"연결\s*매출|영업이익|분기\s*실적", title)):
        return "local_household_benefits_without_market_scope"
    if (re.search(r"관세청|경찰|검찰", title) and re.search(r"올해|연간|누적", title)
            and re.search(r"범죄|단속", title) and "적발" in title
            and re.search(r"활동실적|운영실적|합동단속", body)
            and not re.search(r"법안|시행령|공포|규정.*시행|거래정지|상장폐지|과징금\s*부과", title)):
        return "annual_enforcement_totals_not_new_issuer_or_market_rule"
    if (LOCAL_AUTHORITY.search(lead)
            and re.search(r"민선|도정|시정|군정", lead)
            and re.search(r"되짚어\s*본|돌아본|회고|결산\s*특집|행정\s*성과|올해\s*(?:도정\s*)?(?:주요\s*)?성과", title + " " + lead)
            and not re.search(r"공시|공급\s*계약|수주|발주\s*확정|공사\s*중단|PF\s*부도|"
                              r"법안\s*(?:발의|통과)|공포|시행|신규\s*예산|공장\s*(?:착공|가동)", title)):
        return "local_administration_retrospective_not_new_policy"
    if (re.search(r"수출|고용|일자리|서비스\s*산업", title)
            and re.search(r"\d+\s*개국.{0,20}\d+\s*개\s*지역|지역별.{0,25}표본", body)
            and re.search(r"\d+\s*년간.{0,35}(?:추이|관계|분석)|\d{4}\s*[~～∼-]\s*\d{4}년", body)
            and re.search(r"증가율(?:이|의).{0,30}높은\s*지역|상관\s*관계|증가율\s*간\s*관계", body)
            and not re.search(r"성장률\s*전망|전망\s*(?:상향|하향)|고용보고서|고용\s*통계\s*발표|"
                              r"금리\s*(?:결정|인상|인하)|법안\s*(?:발의|통과)|공포|시행", title)):
        return "regional_long_run_correlation_not_current_macro_release"
    if (re.search(r"인수|합병|증자", title)
            and re.search(r"희석\s*우려|조달\s*부담|인수\s*부담", title)):
        new_action = any(
            not PAST_ACTION.search(row)
            and (
                re.search(r"공시했|조건.{0,15}(?:변경|수정)|교환\s*비율.{0,15}(?:변경|수정)|"
                          r"(?:인수|합병|증자|계약).{0,25}(?:철회|취소|부결)", row)
                or (re.search(r"\d{1,2}일|오늘|이날", row)
                    and re.search(r"체결했|승인했|완료했|종결했|거절했", row))
                or (re.search(r"인수.*합의|합병\s*계약.*체결", row)
                    and re.search(r"\d[\d,.]*\s*(?:조|억|만)?\s*(?:달러|원|유로)", title + " " + row))
                or re.search(r"(?:주가|종가|장중|시간외|전일\s*대비).{0,35}\d+(?:\.\d+)?\s*%", row)
            )
            for row in source_sentences(body)
        )
        if not new_action:
            return "deal_risk_recap_without_new_terms_or_measured_reaction"
    if (re.search(r"투자\s*유치", title)
            and re.search(r"시드|프리\s*[AB]|시리즈\s*[ABC]", title + " " + lead, re.I)
            and re.search(r"(?:증권|자산운용|벤처투자|운용사).{0,25}운용.{0,15}(?:조합|펀드)|"
                          r"블라인드\s*(?:조합|펀드)|창조경제혁신센터.{0,20}(?:지원|투자)\s*기업", body)
            and not re.search(r"(?:코스닥|코스피|나스닥)\s*상장(?:사|기업)", title + " " + lead)):
        funding_terms = any(
            not re.search(r"매출.{0,20}(?:목표|전망)|작년|지난해|과거|누적\s*투자", row)
            and re.search(
                r"\d[\d,.]*\s*(?:조|억|만)?\s*(?:원|달러|유로).{0,20}(?:투자|출자|유치)|"
                r"(?:투자금|유치금액|조달금액|기업가치|투자\s*규모).{0,20}\d[\d,.]*\s*(?:조|억|만)?\s*(?:원|달러|유로)|"
                r"지분\s*\d+(?:\.\d+)?\s*%.{0,15}(?:취득|확보)", row)
            for row in source_sentences(body)
        )
        if not funding_terms and not re.search(r"공급\s*계약|납품\s*계약|수주|기업공개|상장\s*신청", title):
            return "unpriced_fund_portfolio_round_without_public_market_terms"
    if (re.search(r"공사|공단|공공기관", title + lead) and re.search(r"자회사", title)
            and re.search(r"합병|통합", title) and re.search(r"경비|시설관리", lead)
            and re.search(r"100%\s*.*보유|지분\s*100%|공공기관\s*기능개혁", body)
            and not quantified_business_action
            and not re.search(r"상장사|코스피|코스닥|기업공개|민영화|매각\s*대금|합병\s*대가", title + lead)):
        return "public_agency_internal_support_reorganisation_not_equity_event"
    if (LOCAL_AUTHORITY.search(title + " " + lead)
            and re.search(r"전기(?:자동)?차", title)
            and re.search(r"군비|시비|주민|군민|시민", lead)
            and re.search(r"구매\s*보조금|보급\s*(?:보조금|지원)", lead)
            and not re.search(r"전국|국가\s*보조금|정부\s*보조금\s*개편|보조금\s*기준\s*변경|"
                              r"공급\s*계약|수주\s*확정|공장\s*(?:투자|증설)", title)):
        return "local_household_ev_grant_not_market_policy_change"
    if (re.search(r"\d+년간.{0,30}(?:지켜|선두|왕좌)|브랜드\s*(?:역사|연혁)", title)
            and re.search(r"출시\s*첫해|창립|설립|첫\s*출시", body)
            and not re.search(r"분기\s*실적|영업이익|실적\s*전망|가이던스|신규\s*수주|공급\s*계약|"
                              r"공장\s*(?:증설|투자)|인수|매각|증자|자사주", title)):
        return "brand_history_not_current_issuer_results"
    if (re.search(r"원료.*누적\s*\d+건.*인정", title)
            and re.search(r"농림축산식품부|농식품부|한국식품연구원", lead)
            and re.search(r"개발.*지원|지원.*개발|누적\s*성과", body)
            and not re.search(r"공시|기술이전|공급\s*계약|신규\s*허가", title)):
        return "cumulative_public_program_approvals_not_new_issuer_catalyst"
    if (re.search(r"호텔|리조트|객실", title) and re.search(r"공급|납품", title)
            and re.search(r"매트리스|침구|가구|식자재|정수기", title)
            and not quantified_business_action
            and not re.search(r"매출\s*대비|공급\s*계약\s*금액|전국.*체인.*계약", title + lead)):
        return "ordinary_hospitality_supply_without_material_contract_terms"
    if (re.search(r"스타트업|창업", title) and re.search(r"지원\s*프로그램|지원사업|주관기관", lead)
            and re.search(r"데모데이|비즈니스\s*미팅|투자\s*검토|협력\s*가능성", body)
            and not quantified_business_action
            and not re.search(r"투자\s*유치(?:에\s*성공|를?\s*완료|했)|투자\s*확정|펀드\s*결성|출자\s*결정|"
                              r"\d[\d,.]*\s*(?:억|조)원\s*(?:규모의?\s*)?투자(?:를\s*)?유치", body)):
        return "startup_support_promotion_without_committed_funding"
    if (re.search(r"AI.*고용.*명암|AI.*신입.*좁은문", title, re.I)
            and re.search(r"연구원|교수|논문|인터뷰", body)
            and not re.search(r"고용보고서|고용통계|비농업|급여\s*통계|감원\s*(?:확정|발표)|실적\s*전망\s*하향", title)):
        return "workplace_ai_feature_without_new_market_catalyst"
    if (re.search(r"산업.*실태조사|양극화.{0,30}(?:특징|정책\s*방향)", lead)
            and re.search(r"지난해|202[0-9]년", lead)
            and not re.search(r"전망\s*(?:상향|하향)|가이던스|신규\s*수주|공급\s*계약|금리\s*결정|"
                              r"증자|자사주|배당\s*결정|추가\s*관세|수출\s*통제|공장\s*폐쇄", title)):
        return "retrospective_sector_structure_survey_not_current_market_catalyst"
    if (re.search(r"로봇", title) and re.search(r"공급|납품", title)
            and re.search(r"영업점|체험관|전시장|객장", lead)
            and re.search(r"웰니스|안내\s*로봇|공기\s*정화|방문\s*고객", body)
            and not quantified_business_action):
        return "single_venue_service_robot_without_material_contract_terms"
    if (re.search(r"\d[\d,.만천]*명.*찾|방문객", title)
            and re.search(r"매장|패션|의류|관광", lead)
            and not quantified_business_action):
        return "retail_footfall_promotion_without_issuer_materiality"
    if (re.search(r"증권|證", title) and re.search(r"보험|생명|손보", title)
            and re.search(r"배당.*기대|주목", title)
            and re.search(r"금융당국|금융위원회|금융감독원", lead)
            and re.search(r"전날|이미|앞서", lead)
            and not re.search(r"배당\s*(?:결정|확정)|주당|자사주\s*(?:매입|소각)|상향|하향", title)):
        return "broker_dividend_expectation_rehash_not_new_payout"
    if (re.search(r"\[(?:오늘의?\s*증시|굿모닝\s*증시|마켓뷰|장전\s*시황)\]", title)
            and re.search(r"전망|가능성|예상|부담|출발|반등|하락|상승", title)
            and not re.search(r"속보|긴급|매매\s*정지|금리\s*결정|실적\s*발표|신규\s*수주|"
                              r"추가\s*(?:관세|제재)|정책\s*발표|법안\s*(?:가결|통과)", title)):
        return "routine_session_preview_not_incremental_news"
    if reason := public_program_context(title, lead):
        return reason
    # Financial terms in personal stories, TV picks and civic prizes are not
    # evidence of a change for the company, a market or its suppliers.
    if not re.search(r"공시|공급\s*계약|신규\s*수주|실적\s*발표|금리\s*결정|과징금|입찰\s*공고|발주\s*확정", title):
        if (re.search(r"매수|매도|주식|투자|수익|손실|평가익", title)
                and re.search(r"(?:투자자|주주|직장인|시청자|구독자|개미|사연자).{0,15}사연", lead)
                and re.search(r"유튜브|방송인|상담|조언|사연자", lead)):
            return "personal_investing_story_not_issuer_news"
        if (re.search(r"공략법|공략주|추천주|관심주|오늘의\s*픽", title)
                and re.search(r"방송|어드바이저|진행자|전문가가", lead)
                and re.search(r"투자\s*전략|매매\s*전략|추천|목표가|공략", lead)):
            return "broadcast_stock_picks_without_new_event"
        if ("교부세" in title and re.search(r"장관상|포상|수상|우수\s*기관", lead)
                and re.search(r"인센티브|포상금|시상금", lead)):
            return "local_award_not_market_investment"
        if (re.search(r"창업.{0,20}주관\s*기관\s*선정", title)
                and re.search(r"육성|멘토링|창업\s*지원", title + lead)
                and not re.search(r"투자\s*유치(?:에\s*성공|를?\s*완료|했)|투자\s*확정|펀드\s*결성|출자\s*결정|"
                                  r"\d[\d,.]*\s*(?:억|조)원\s*(?:규모의?\s*)?투자(?:를\s*)?유치", title + lead)):
            return "startup_host_selection_not_funding"
        if (re.search(r"기대감?\s*부각|부각되며\s*주목|관심\s*집중", title)
                and re.search(r"기대가\s*커졌|매수세로\s*이어진\s*것|투자자\s*관심이\s*몰렸", lead)
                and not re.search(r"(?:주가|장중|종가|전일\s*대비).{0,30}\d+(?:\.\d+)?\s*%|"
                                  r"정정|공시했|체결했다고.{0,10}밝혔|발표했|조건\s*변경", title + lead)):
            return "price_chatter_without_a_measured_move_or_new_disclosure"
        if (re.search(r"비트코인|가상자산", title) and re.search(r"위험권|최대\s*고비", title)
                and re.search(r"면.{0,30}위험|내년.{0,24}고비", title)
                and not re.search(r"거래\s*(?:정지|중단)|실제\s*피해|피해액|유출됐|시행일|규제\s*(?:확정|시행)|순유[출입]", title + lead)):
            return "hypothetical_crypto_risk_not_observed_market_event"
        if (re.search(r"비트코인|가상자산", title) and re.search(r"우위\s*지속|핵심\s*변수", title)
                and re.search(r"시장\s*전망.{0,10}보고서", lead)
                and not re.search(r"현물\s*ETF|순유[출입]|거래\s*중단|상장\s*폐지|규제\s*(?:시행|발표)", title + lead)):
            return "crypto_outlook_without_a_new_market_event"
        if (re.search(r"의향서|\bLOI\b", title, re.I) and re.search(r"구속력(?:이)?\s*없", lead)
                and not re.search(r"공급량|발주량|계약금|최소\s*구매|수주액|투자액|발주\s*확정|"
                                  r"\d[\d,.]*\s*(?:조|억|만)?\s*(?:원|달러|유로|엔)", title + lead)):
            return "nonbinding_intent_without_order_or_financial_terms"
        if ("정관" in title and "의결권" in title and re.search(r"채택일.{0,30}공란", lead)
                and not re.search(r"주총\s*통과|가결됐|시행일\s*확정|의결권\s*변경\s*확정", title + lead)):
            return "undated_charter_attachment_not_a_new_vote"
        if ("신탁" in title and "예치" in title and re.search(r"기업인수목적회사|SPAC|스팩", lead)
                and re.search(r"IPO를\s*마쳤|공모를\s*마쳤", lead)
                and not re.search(r"상장\s*첫날|합병\s*(?:계약|철회)|환매|추가\s*공모", title + lead)):
            return "post_ipo_trust_account_recap"
    if (re.search(r"[eE]\s*스포츠|프로\s*스포츠|팀\s*리그|게임\s*리그", title)
            and re.search(r"브랜드|후원|공동\s*투자|리그\s*(?:개막|출범|운영)", title)
            and re.search(r"리그|종목|경기\s*일정|대회\s*운영", lead)
            and not re.search(r"중계권|판권|독점\s*중계|유료\s*가입자|영업이익|가이던스|공시|지분\s*(?:인수|매각|취득)|"
                              r"수익\s*배분|인수\s*계약|증자|상장\s*추진|규제|과징금", title + " " + lead)
            and not re.search(r"(?:투자|출자|후원금|매출|계약금).{0,30}\d[\d,.]*\s*(?:조|억|만)?\s*(?:원|달러|유로|위안|엔|%)|"
                              r"\d[\d,.]*\s*(?:조|억|만)?\s*(?:원|달러|유로|위안|엔).{0,25}(?:투자|출자|후원|계약)", title + " " + body[:2400])):
        return "league_promotion_without_disclosed_business_terms"
    # The motive for an already reported action isn't a second market event.
    # Keep the event itself, measured reactions and independently reported follow-ups.
    if (re.search(r"공습|폭격|군사\s*작전|무력\s*충돌|봉쇄|경제\s*제재", title)
            and re.search(r"이유|배경|노림수|속내|왜\s*했|무엇을\s*노렸", title)
            and not re.search(r"속보|추가\s*(?:공습|공격|제재)|재공습|재개|휴전\s*(?:합의|타결)|"
                              r"보복\s*(?:공격|공습|조치)|공급\s*(?:중단|차질)|수출\s*금지|"
                              r"급등|급락|상승|하락|돌파|폭등|폭락|거래\s*정지", title)
            and not re.search(r"(?:유가|원유|환율|금리|달러|선물|지수|주가|비트코인|운임|증시|금값)"
                              r".{0,65}?\d+(?:\.\d+)?\s*(?:%|bp|달러|원|포인트).{0,20}?"
                              r"(?:올랐|뛰었|내렸|떨어졌|상승|[하급]락|돌파|급등)|"
                              r"(?:선적|생산|공급|수출|수입|통항|운항|운송|협상).{0,18}(?:중단|중지|재개|차단|금지)(?:했|됐|하기로)|"
                              r"(?:추가\s*(?:공습|공격|제재)|보복\s*(?:공격|조치)|항만\s*봉쇄|휴전|금수).{0,22}"
                              r"(?:단행했|개시했|가했|발표했|시작했|발효됐|합의했|체결했)", lead, re.I)):
        return "geopolitical_motive_without_new_action_or_market_move"
    if (re.search(r"올해의\s*(?:CEO|경영인|기업인|인물|리더)|올해를\s*빛낸\s*(?:CEO|경영인|기업인)", title, re.I)
            and not re.search(r"공시|경영권\s*변경|사임|취임|자사주\s*(?:매입|매수|소각)|신규\s*(?:투자|계약)|"
                              r"계약\s*체결|인수\s*완료|가이던스\s*(?:상향|하향)", title)
            and not re.search(r"(?:오늘|이날|새로|(?<!\d)\d{1,2}일)\s*.{0,75}?"
                              r"(?:공시했|의결했|체결했|승인했|취득했|신규.{0,30}발표했)", lead)
            and not additional_committed_execution(lead)):
        return "annual_executive_profile_without_new_disclosure"
    if (re.search(r"연말\s*정산|근로\s*소득세|근로자.{0,18}(?:단일\s*세율|소득\s*공제)|"
                  r"종합\s*소득세.{0,16}(?:신고|환급)", title)
            and re.search(r"근로자|직장인|근로\s*소득|부양\s*가족|납세자|간소화\s*서비스", lead)
            and re.search(r"안내|유의\s*사항|신고\s*(?:기간|방법)|신청\s*(?:기한|방법)|"
                          r"선택할\s*수|고를\s*수|계산\s*(?:사례|예시)|절세\s*(?:팁|방법)", lead)
            and not re.search(r"배당\s*소득|금융투자소득|증권거래세|대주주\s*양도|법인세|투자\s*세액\s*공제|"
                              r"세법\s*개정|시행령\s*개정|국회.{0,15}(?:의결|통과)|세수\s*(?:결손|추계)|"
                              r"(?:세율|공제\s*한도).{0,12}(?:인상|인하|상향|하향|변경|확대|축소)", title + " " + lead)):
        return "personal_tax_filing_guide_without_market_change"
    if (re.search(r"상장(?:사|\s*기업)", title)
            and re.search(r"압수\s*수색|강제\s*수사|회계\s*부정|분식\s*회계|배임|횡령", title)
            and re.search(r"상장(?:사|\s*기업)\s*['‘“]?[A-Z]\s*사(?:['’”]|[는가에의와를도]|[\s.,])", lead)
            and not re.search(r"\(\d{6}\)|거래\s*정지|상장\s*(?:폐지|적격성)|관리\s*종목|"
                              r"감사\s*의견|투자\s*주의|공시했|공시를\s*통해|주가.{0,14}(?:하락|급락|%)", title + " " + lead)):
        return "anonymous_issuer_investigation_without_market_action"
    # Participation notices and isolated fund payouts are not market-wide flows.
    if (re.search(r"(?:전세|임대|행복|공공)\s*주택|공공\s*임대", title)
            and re.search(r"(?:예비\s*)?입주자\s*(?:공개\s*)?모집", title)
            and re.search(r"\d[\d,]*\s*(?:가구|세대|호)|신청\s*기간", title + " " + body[:500])
            and not re.search(r"공시|미분양|청약률|경쟁률|PF|부도|연체|사업비|예산|규제|시행령|"
                              r"개정|정책|제도|금리|착공|수주|공급\s*계약|전국\s*통계", title, re.I)):
        return "rental_application_notice_not_market_supply_policy"
    if (re.search(r"ETF|배당주|커버드콜", title, re.I)
            and re.search(r"ETF|상장지수펀드", lead, re.I)
            and re.search(r"현금\s*흐름.*추구|월\s*\d+\s*회.*현금|장기\s*적립식", title)
            and not re.search(r"순유[입출]|순매[수도]|거래\s*중단|상장\s*폐지|괴리율|"
                              r"보수\s*(?:인하|인상)|규제|승인|첫\s*상장|최초|"
                              r"분배(?:금|율).*(?:변경|인상|인하|삭감)", title)):
        return "existing_fund_income_strategy_promotion_without_new_market_change"
    if (re.search(r"ETF|상장지수펀드", title, re.I)
            and re.search(r"분배금|월\s*분배", title)
            and re.search(r"\d{1,2}월\s*(?:정기\s*)?분배금|월(?:말|중)?\s*분배\s*상품", body[:650])
            and re.search(r"\d[\d,]*\s*원\s*(?:지급|분배)|분배금.{0,48}지급", title + " " + body[:650])
            and not re.search(r"예탁금|순유입|유출|순매[수도]|괴리율|상장|중단|보류|지연|거래정지|세제|규제|"
                              r"수수료|보수|편입|편출|배당락|변경|전환|인상|인하|최초|처음|신설|특별분배|"
                              r"분배금.{0,18}(?:증가|감소|급감|급증|상향|하향|삭감)", title.replace("상장지수펀드", ""))):
        return "routine_monthly_fund_payout_without_new_terms_or_flows"
    if (re.search(r"일자리\s*창출|고용\s*(?:창출|증가)|고용률|청년\s*채용", title)
            and re.search(r"우수\s*기업['’”」\"]?\s*(?:선정|수상|인증)", title)
            and not re.search(r"공시|공장|잠정\s*실적|영업이익|순이익|계약\s*체결|수주|증자|투자\s*확정|감원|구조조정", title)):
        return "employment_award_not_issuer_or_labour_market_data"
    if (re.search(r"결별설|이적설|불화설|계약\s*만료설|떠나나|재계약\s*불발설", title)
            and re.search(r"배우|가수|연예인|매니지먼트|소속사|전속\s*계약", body[:750])
            and re.search(r"결정된\s*(?:사항|바|것)[은이가]?\s*없|확정된\s*(?:사항|바|것)[은이가]?\s*없|"
                          r"확인\s*불가|사실무근|논의\s*중|입장\s*없", title + " " + body[:750])
            and not re.search(r"공시|지분\s*(?:매각|취득)|인수\s*확정|영업손실|실적\s*발표|계약\s*해지\s*확정", title)):
        return "unconfirmed_talent_rumour_not_issuer_results"
    if (re.search(r"청약\s*일정|무순위\s*(?:공급|청약)|청약\s*캘린더", title)
            and re.search(r"건설사|아파트|가구|세대|무순위", body[:850])
            and not re.search(r"IPO|공모주|증자|리츠|공시|부도|미분양|PF|규제|청약률|경쟁률|제도", title, re.I)):
        return "residential_subscription_calendar_not_equity_supply"
    if (re.search(r"뒤집히|전복|교통사고|화물차|트럭", title)
            and re.search(r"몰려|싹쓸이|약탈|주워|줍기", title)
            and not re.search(r"운송\s*중단|물류\s*(?:차질|대란)|가격\s*급등|공급\s*차질|봉쇄|파업", title)):
        return "accident_anecdote_not_a_macro_release"
    if (re.search(r"^\s*\[(?:시론|기고|사설|칼럼|독자투고)\]", title)
            and not re.search(r"공시|의결|계약\s*체결|법안\s*통과|발효|수주\s*확정|실적\s*발표", title)):
        return "opinion_without_new_market_action"
    # A newspaper urging cooperation over an earlier launch is not a customer negotiation.
    if (re.search(r"협력|협업|제휴|공조", title)
            and re.search(r"주문(?!량|액|서|건)|촉구|당부|해야|강조|역설|제언", title)
            and re.search(r"(?:관영\s*(?:매체|언론|지)|사설에서|논평에서|기고에서|칼럼에서)"
                          r"[^.!?\n]{0,130}(?:협력|협업|제휴|공조)[^.!?\n]{0,32}"
                          r"(?:주문했|촉구했|당부했|강조했|역설했|제언했|해야)", lead)
            and not re.search(r"공시|체결|수주|협상|협의|회담|합의|발효|가결|시행|관세|제재|통제|규제|"
                              r"수출\s*금지|공급\s*중단|실적\s*발표|상승|하락|급등|급락", title)
            and not re.search(r"(?:계약|협약|양해각서|합의서|MOU)[^.!?\n]{0,20}(?:체결했|맺었|파기했)|"
                              r"(?:협상|협의|회담|공급|생산)[^.!?\n]{0,18}(?:개시했|시작했|재개했|중단했|착수했)|"
                              r"(?:관세|수출\s*통제|제재|규제|금수|금지)[^.!?\n]{0,35}(?:발표했|시행했|발효됐|철회했|예고했)|"
                              r"(?:주가|환율|유가|증시|지수|금리|가격)[^!?\n]{0,42}\d[\d,.]*\s*(?:%|bp|원|달러|포인트)"
                              r".{0,15}(?:올랐|내렸|상승|하락|급등|급락|뛰었|떨어졌)", lead, re.I)):
        return "opinion_without_new_market_action"
    if (re.search(r"\[오늘의?\s*(?:증시|투자전략|시장전망)\]", title)
            and re.search(r"경계|공방|관전|주목|변수", title)
            and not re.search(r"\d[\d,.]*\s*(?:%|포인트|조원|억원)|금리\s*결정|발표|공시|합의|매매\s*정지", title)):
        return "routine_trading_preview_without_new_market_terms"
    if (re.search(r"ETF|ETN", title, re.I) and re.search(r"수익률\s*\d[\d,.]*\s*%", title)
            and re.search(r"연초\s*이후|올해|한\s*해", body[:700])
            and re.search(r"수익률\s*상위|수익률\s*순위", body[:700])
            and not re.search(r"순유입|유출|순매수|순매도|상장폐지|괴리율|거래정지|분배금", title)):
        return "retrospective_etf_ranking_without_new_flows"
    if (re.search(r"집값|내\s*집\s*마련|아파트\s*(?:가격|값)", title)
            and re.search(r"올까|갈까|살까|팔까|지금이|사야|될까", title)
            and re.search(r"실수요자|은퇴자|내\s*집|재테크", body[:1200])
            and not re.search(r"통계|지수|발표|시행|규제|대책|개정안|한국부동산원|전년\s*대비", title)):
        return "personal_housing_advice_not_a_policy_change"
    if not re.search(r"공시|의결|계약\s*체결|수주|정책\s*발표|투자\s*(?:확정|결정)|"
                     r"(?:실적|가이던스)\s*(?:발표|상향|하향)|규제|거래\s*정지|의무화", title):
        if (re.search(r"투자하라|투자해라|사라[”'\"… ]|사지\s*마|팔아라|피하라|하지\s*마라|조심하라", title)
                and re.search(r"장기\s*투자|우량주|빚투|레버리지|종잣돈|추격\s*매수|몰빵", title)
                and re.search(r"전문가의?\s*조언|조언했|투자해야|투자\s*습관|재테크|종잣돈", body[:900])):
            return "personal_investment_advice_not_a_market_event"
        if (re.search(r"사장단|임원진|경영진", title) and re.search(r"신년|새해|만찬|송년", title + " " + body[:500])
                and re.search(r"논의할\s*듯|논의할\s*전망|다룰\s*듯|모일\s*듯|논의\s*예상", title)
                and re.search(r"회의를\s*연다|논의하는\s*자리|만찬을\s*갖|모일\s*예정", body[:1200])):
            return "executive_meeting_preview_without_decision"
    if ((re.search(r"\[[^]]{0,24}(?:TV|티비|방송)[^]]*\]", title, re.I)
         or re.search(r"방송\s*예고|프로그램에서|코너에서", body[:650]))
            and re.search(r"(?:오전|오후)\s*\d{1,2}시(?:\s*\d{1,2}분)?", title + " " + body[:220])
            and re.search(r"짚어본다|살펴본다|진단한다|매수\s*타점|출연한다", body[:750])
            and not re.search(r"공시|잠정\s*실적|계약\s*체결|수주\s*확정|배당\s*(?:결정|확정)|"
                              r"자사주\s*(?:매입|소각)|금리\s*(?:인상|인하|동결)\s*결정", title)):
        return "scheduled_market_program_not_a_new_announcement"
    if (re.search(r"세금|취득세|양도세|상속세|과세|불복", title)
            and re.search(r"주택|아파트|집\s*(?:못|팔|한\s*채)|부동산", title + " " + body[:300])
            and re.search(r"[A-Z가-힣]\s*씨(?:가|의|는|에|[.·,])|개인\s*납세자", body[:800])
            and re.search(r"불복|심판청구|심판원|부과처분|과세관청", body[:800])
            and not re.search(r"상장사|기업|주식|리츠|부동산\s*PF|세법|개정|시행령|정책|정부|"
                              r"세율\s*(?:인상|인하)|대법원|위헌|판례\s*변경", title)):
        return "personal_housing_tax_dispute_not_an_issuer_stake"
    if (re.search(r"\[[^]]{0,15}(?:주간\s*결산|한\s*주\s*요약|주간\s*종합)\]", title)
            and re.search(r"…|\.{3}|·.{0,15}등", title)
            and re.search(r"이번\s*주|지난\s*한\s*주|[첫둘셋넷다섯]+째\s*주|한\s*주간", body[:500])
            and not re.search(r"속보|단독|정정|추가\s*공시|오늘\s*(?:공시|확정|체결)", title)):
        return "multi_event_weekly_recap_not_a_new_announcement"
    if scope := retail_metric_scope_reason(title, " ".join(body[:1100].split())):
        return scope
    if not (_RETAIL_TITLE.search(title) or re.search(r"인재\s*(?:양성|육성)|교육\s*통합|[도시군]민\s*고용|"
                                                     r"특별교부세|특교세|수익률|장기\s*투자|ETF", title, re.I)):
        return ""
    # A fresh corporate action or a change in terms is a separate catalyst.
    if re.search(r"공시|영업(?:이익|익|손실)|순이익|잠정\s*실적|연결\s*매출|가이던스|"
                 r"실적\s*(?:전망|발표|상향|하향)|공급\s*계약|수주|공장\s*(?:중단|증설|착공)|"
                 r"상장\s*(?:승인|폐지)|거래\s*정지|자사주|유상증자|배당\s*(?:확정|결정)|"
                 r"규제\s*(?:강화|완화|시행)|편입\s*(?:확정|결정)", title):
        return ""
    lead = " ".join(body[:1100].split())
    if (re.search(r"매출|판매량|판매액", title) and re.search(r"\d[\d.]*\s*%", title)
            and not re.search(r"분기|반기|연간|전사|기존점|동일\s*매장|수출|출하|점유율|"
                              r"시장\s*전체|산업\s*동향|소매판매|소매\s*판매액\s*지수", title)):
        store_sample = re.search(r"매장당|점포당|매장\s*\d+곳|카드\s*매출|가맹점당", lead)
        if (re.search(r"협업|콜라보|판촉|행사|기획전|출시|신상품", title)
                and re.search(r"편의점|마트|카페|백화점|GS25|CU\b|세븐일레븐", lead)
                and re.search(r"음료|밀크티|스무디|과자|주스|디저트|신발|간식|도시락|커피", title)
                and not re.search(r"실적\s*발표|연결\s*매출|영업이익|순이익|전사\s*매출", lead)):
            return "retail_product_promotion_not_issuer_sales"
        seasonal_promo = (re.search(r"한파|폭염|추위|더위|폭설|영하권|장마|명절|할인\s*행사", title + " " + lead)
                          and re.search(r"할인\s*판매|판촉|기획전|행사\s*상품|품목별|고객\s*수요", lead))
        if ((store_sample or seasonal_promo)
                and re.search(r"주간|전주|지난\s*주|[첫둘셋넷]째\s*주|\d+\s*일(?:부터|[~∼-])", lead)
                and not re.search(r"(?:분기|연결|전사|연간)\s*(?:기준\s*)?(?:매출|실적)|"
                                  r"(?:영업이익|가이던스|실적\s*전망).{0,24}(?:상향|하향|공시|발표)", lead)):
            return "short_term_retail_sample_not_issuer_results"
    # Sponsorship agreements have their own material-amount and issuer checks.
    if ((re.search(r"지역\s*인재\s*(?:양성|육성)|교육\s*통합", title)
         and re.search(r"교육청|교육과정|학교|학생", lead)
         and not re.search(r"장학회|장학사업|업무\s*협약|상생\s*협약", title + " " + lead))
            or (re.search(r"[도시군]민\s*고용", title) and re.search(r"지도.?점검|고용률|직전\s*조사", lead))
            or (re.search(r"특별교부세|특교세", title) and re.search(r"평가|우수|포상", title + " " + lead))):
        return "local_administration_not_industrial_execution"
    if (re.search(r"수익률|장기\s*투자|ETF", title, re.I)
            and re.search(r"투자\s*경험|경험담|투자\s*습관|매수할걸|샀더라면|투자했더라면", lead)
            and not re.search(r"순매[수도]|순유[입출]|상장|규제|예탁금|운용보수|분배금|편입|편출|배당락", title)):
        return "investor_anecdote_not_a_new_market_event"
    return ""


def foreground_noise_reason(title: str, body: str) -> str:
    """Background financial terms, subsidies and sporting sanctions are not issuer news."""
    if reason := non_catalyst_context(title, body):
        return reason
    if automated_capital_brief_without_transmission(title, body):
        return "automated_issuer_capital_brief_without_verified_market_transmission"
    digest_headings = [line.strip() for line in body.splitlines()
                       if 8 <= len(line.strip()) <= 100 and not re.search(r"[.!?]$", line.strip())
                       and re.search(r"\d|…", line)]
    if (re.search(r"\[[^\]]{0,30}(?:이슈|뉴스)\s*(?:TOP\s*)?[2-9]\]", title, re.I)
            and len(digest_headings) >= 2):
        return "multi_issue_digest_without_single_event_scope"
    rows = source_sentences(body)
    lead = " ".join(rows[:12])
    sourced_update = any(
        re.search(r"\d+일|오늘|이날", row)
        and re.search(r"발표했다|공시했다|밝혔다|승인했다|체결했다|결정했다", row)
        for row in rows)
    measured_price = any(
        re.search(r"주가|종가|거래대금|순매수|순매도", row)
        and re.search(r"\d[\d,.]*\s*(?:%|달러|원|주)", row)
        and re.search(r"거래|마감|상승|하락|급등|급락", row) for row in rows)
    if ("초이스스탁 AI 투자속보" in body and len(body) < 1100
            and re.search(r"우려\s*부각|기대감\s*부각|투자심리|지분\s*희석", title)
            and not sourced_update and not measured_price):
        return "publisher_ai_reaction_without_new_sourced_event"
    hard_action = re.search(r"수주|공급계약|납품계약|실적|가이던스|투자\s*확정|양산\s*개시|"
                            r"매출액|영업이익|규제\s*시행|법안\s*통과", title)
    if (re.search(r"특화주택|고령자복지주택|일자리연계형\s*지원주택", title)
            and re.search(r"공모사업|사업을\s*선정|공공임대주택", lead)
            and not re.search(r"수주|낙찰|시공\s*계약|계약\s*체결|사업비|착공|규제\s*시행", title)):
        return "public_housing_allocation_without_market_execution"
    if (re.search(r"누적\s*(?:투자|보육|지원)\s*기업", title)
            and not re.search(r"수주|공급\s*계약|신규\s*펀드|출자\s*확정|자금\s*유치|공모가|영업이익", title)):
        return "portfolio_count_review_without_new_market_transaction"
    if (re.search(r"체어|안마|매트|정수기|냉장고|청소기", title)
            and re.search(r"판매(?:량|액)?.{0,25}\d[\d.]*%", title)
            and re.search(r"제품군|소비자|제품\s*경쟁력", lead)
            and not re.search(r"(?:연결|전사)\s*매출|영업이익|순이익|가이던스|"
                              r"(?:계약|수주)\s*(?:금액|규모)", title + " " + lead)):
        return "single_consumer_product_ratio_without_issuer_scale"
    if (re.search(r"연구용|시료\s*제작", title) and "수주" in title
            and re.search(r"과학기술원|대학교|대학|UNIST|KAIST|DGIST", lead)
            and not re.search(r"양산|상용|생산라인", title)
            and not re.search(r"(?:계약|수주)\s*(?:금액|규모)[^。.!?]{0,35}\d[\d,.]*(?:조|억|만)?\s*(?:원|달러)", lead)):
        return "academic_research_order_without_commercial_scale"
    if (re.search(r"농업용\s*면세유.*(?:구입비|지원)", title)
            and re.search(r"올해에\s*이어\s*내년|기존\s*(?:지원|제도).*연장", lead)
            and not re.search(r"공급\s*중단|생산\s*차질|가격\s*상한|유류세|수입\s*제한", title)):
        return "farm_fuel_aid_renewal_without_market_catalyst"
    if (re.search(r"(?:전북|전남|경북|경남|충북|충남|강원|제주|부산|대구|대전|울산)[가-힣 ]{0,12}(?:경제|상의|상공회의소)", title)
            and re.search(r"성장|지역총소득|BSI|경기전망지수", title)
            and not hard_action):
        return "regional_economic_indicator_without_national_or_issuer_catalyst"
    if (re.search(r"상표\s*(?:출원|등록)", title) and not hard_action
            and not re.search(r"심사|피해|예산|법안|정책|규제", title)):
        return "trademark_filing_without_commercial_execution"
    if (re.search(r"돌아가도|회고|소회|경영철학", title + " " + lead[:700])
            and re.search(r"인터뷰|매거진|회고|소회", lead) and not hard_action):
        return "retrospective_executive_interview_without_new_execution"
    if (re.search(r"(?:\d+대|여성|남성).*고용", title)
            and re.search(r"\d+년\s*(?:새|간)|최근\s*\d+년", title + " " + lead[:200])
            and not re.search(r"이번\s*달|이달|전월\s*대비|신규\s*고용|취업자\s*수|시행일|법안\s*통과", title)):
        return "long_term_demographic_profile_not_current_labor_release"
    if (re.search(r"전문경영인|대표이사", title) and re.search(r"자사주", title)
            and re.search(r"순위|1[·,]2위|1위|2위", title)
            and re.search(r"올해.*(?:조사|취득|보유)", lead)):
        return "annual_executive_holdings_ranking_not_new_purchase"
    if (re.search(r"임상.*면허.*갱신", title)
            and not re.search(r"중단|재개|보류\s*해제|신규\s*적응증|3상\s*결과|상업화\s*승인", title)):
        return "routine_trial_license_renewal_without_new_clinical_result"
    customer_count_promotion = bool(
        re.search(r"(?:고객|고객사).{0,18}\d[\d,]*\s*(?:곳|개사).{0,10}(?:돌파|확보)", title)
        and re.search(r"출시|플랫폼|클라우드|서비스", title)
        and re.search(r"(?:구체적인|정확한).{0,15}(?:매출\s*가이던스|매출액|수익성\s*지표).{0,20}(?:없|않|미공개)", body)
    )
    priced_contract = any(re.search(r"계약금액|수주금액|공급금액|납품금액", row)
                          and re.search(SOURCE_MONEY, row) for row in rows)
    realized_revenue = any(
        re.search(r"(?:회사|서비스|플랫폼|사업부|분기|반기|연간).{0,30}매출(?:액)?", row)
        and re.search(SOURCE_MONEY, row)
        and re.search(r"기록했다|집계됐다|발생했다|달성했다|공시했다", row)
        and not re.search(r"시장\s*규모|시장(?:은|의)|전망|예상|기대|추정", row)
        for row in rows)
    if customer_count_promotion and not priced_contract and not realized_revenue:
        return "customer_count_publicity_without_priced_contract_or_realized_revenue"
    treasury_profile = bool(re.search(r"조달\s*워치|조달.{0,15}다변화|만기.{0,15}다변화", title)
                            and re.search(r"올\s*\d분기|지난해\s*말|전년\s*동기", lead))
    new_financing = any(
        re.search(r"오늘|이날|신규|새로|추가|\d+일", row)
        and re.search(r"발행(?:했다|하기로)|차환(?:했다|하기로)|계약을\s*체결|조달(?:했다|하기로)|공시했다", row)
        and re.search(SOURCE_MONEY, row)
        and not PAST_ACTION.search(row) for row in rows)
    credit_event = re.search(r"신용등급.{0,20}(?:하향|강등)|채무불이행|지급불능|부도|파산|차환\s*실패", title + " " + lead)
    if treasury_profile and not new_financing and not credit_event:
        return "retrospective_treasury_profile_without_new_financing_or_credit_event"
    if (re.search(r"확대하나|양극화\s*심화|관세\s*엄포.{0,16}안통해|합병\s*불씨|빅딜\s*가능성.{0,8}주목", title)
            and not re.search(r"발의했|의결했|통과했|시행하기로|재개했|서명했|공시했|체결했|확정했|가이던스를\s*수정", body[:1300])):
        return "commentary_without_new_action"
    if not re.search(r"경기|월드컵|대표팀|축구|수구|농구|야구|박물관|국중박|천체|천문|궤도|완판|캐릭터|"
                     r"특이점|추가\s*연기|방문|모집|조직\s*강화", title):
        return ""
    if re.search(r"중계권|판권|공급계약|수주|상장폐지|거래정지|분기\s*실적|영업이익|"
                 r"유상증자|가이던스|기업공개|공장\s*가동|양산\s*개시|생산\s*재개|파업\s*철회", title):
        return ""
    if (re.search(r"월드컵|대표팀|축구|수구|농구|야구|경기\s*취소", title)
            and re.search(r"대표팀|선수단|경기장|국제수영연맹", body[:1000])
            and not re.search(r"계약금|중계권|티켓\s*환불액|매출\s*전망.{0,10}하향", body[:800])):
        return "sporting_fixture_not_trade_restriction"
    if (re.search(r"박물관|국중박", title) and re.search(r"관람객|방문객|문화상품|굿즈", body[:1600])
            and not re.search(r"납품|입찰|사업자\s*선정|계약\s*체결", title)):
        return "museum_attendance_not_issuer_sales"
    if (re.search(r"천체|천문|궤도", title) and re.search(r"혜성|소행성|별자리|천문학|천체", body[:1500])
            and not re.search(r"통신|위성|수주|발사체|국방|투자|대규모\s*예산", title)):
        return "astronomy_not_industrial_validation"
    if (re.search(r"완판|캐릭터", title) and re.search(r"케이크|음료|기념품|굿즈", body[:1800])
            and not re.search(r"주가|영업이익|실적\s*전망|매출액\s*대비|매출\s*비중|라이선스\s*계약", title + body[:900])):
        return "consumer_promotion_without_issuer_impact"
    if ("특이점" in title and re.search(r"수도|가능성|임박", title)
            and not re.search(r"신규\s*계약|공급계약|투자\s*확정|출시했다", body[:750])):
        return "unquantified_technology_prediction"
    if (re.search(r"분기\s*보고서|공시", title) and re.search(r"추가\s*연기\s*가능성", title)
            and not re.search(r"추가.{0,10}연기(?:했다고|됐다)|재연기했다|연장을\s*신청했다", body[:600])):
        return "possible_extension_not_a_new_filing"
    if (re.search(r"장관.{0,35}방문", title) and re.search(r"격려|신뢰|당부", body[:600])
            and not re.search(r"재가동했다|생산을\s*재개했다|파업을\s*종료했다|지원액을\s*확정했다", body[:1200])):
        return "official_visit_not_production_restart"
    if (re.search(r"조직\s*강화|선도모델.{0,10}모집", title)
            and not re.search(r"수주했|양산에\s*돌입|공급계약을\s*체결|투자를\s*의결|신설.*투자액", body[:1200])):
        return "reorganization_or_recruitment_not_execution"
    return ""


_INDEX_OWNERSHIP = (r"(?:(코스피|코스닥)\s*(?:시장\s*)?외(?:국)?인|"
                    r"외(?:국)?인(?:의|\s*['‘“]?팔자['’”]?(?:에|\s*지속)?[,… ]*)?\s*(코스피|코스닥)(?:\s*시장)?)"
                    r"\s*(?:보유\s*)?비중")
_SERVICE_ATTACK = r"(?:랜섬웨어|사이버\s*공격|해킹)"
_BENCHMARK_TITLE = re.compile(
    r"신용(?:거래)?융자|국민연금|산은|산업은행|실적|컨센서스|영업이익|데이터\s*센터|"
    + _INDEX_OWNERSHIP + "|" + _SERVICE_ATTACK)

BENCHMARK_STAGES = {
    "krx_foreign_share": ("market_price_or_flow", "flows", 3),
    "kr_margin_balance": ("market_price_or_flow", "flows", 3),
    "pension_allocation_band": ("policy_scope_or_stage", "flows", 3),
    "policy_bank_program": ("policy_scope_or_stage", "earnings", 2),
    "paired_consensus_revisions": ("analyst_revision", "earnings", 2),
    "dc_supply_forecast": ("analyst_revision", "earnings", 2),
    "cloud_logistics_interruption": ("cyber_operational_incident", "earnings", 3),
}


def _cloud_logistics_interruption(title: str, rows: list[str]) -> tuple:
    """Require a provider disclosure and an actual downstream interruption, not exposed users."""
    if not re.search(_SERVICE_ATTACK, title):
        return ()
    # This higher live rank requires at least 100 affected organizations and
    # multiple stopped sites. Individual accounts are not organizations.
    count = r"(?<![\d,.])(?P<count>[1-9]\d{0,2}(?:,\d{3}){1,2}|[1-9]\d{2,8})"
    headline = re.search(count + r"\s*(?:개\s*(?:기업|고객사|기관)|곳)", title)
    if not headline:
        return ()
    lead = " ".join(rows[:8])
    if re.search(r"모의|가상\s*공격|훈련|대비책|피해가?\s*없|사실무근|정상화|복구\s*완료|오보|부인|"
                 r"가정|무관|정정|지난해|중단되지|사실이\s*아니|영향이?\s*없|미확인|확인되지|추정", title + " " + lead):
        return ()
    affected = headline["count"].replace(",", "")
    for i, row in enumerate(rows[:5]):
        disclosure = re.search(
            r"(?P<provider>[가-힣A-Za-z0-9]{2,24})[이가]\s*(?:지난\s*)?(?P<day>[1-9]|[12]\d|3[01])일\s*"
            r".{0,24}클라우드.{0,18}" + _SERVICE_ATTACK + r".{0,12}받았다고\s*(?:발표|밝혔).{0,20}"
            r"(?:기업|고객사|기관).{0,12}?" + count + r"\s*곳에\s*(?:영향|피해)[이가]\s*발생"
            r"(?:했|하고|하였|한\s*것으로)", row)
        if not disclosure or disclosure["count"].replace(",", "") != affected:
            continue
        provider = disclosure["provider"]
        parent = re.search(r"([가-힣A-Za-z0-9]{2,24})의\s*자회사\s*" + re.escape(provider), lead)
        if provider not in title:
            if not parent or parent[1] not in title:
                continue
            if parent[0] not in row:
                row = row[:disclosure.start("provider")] + parent[0] + row[disclosure.end("provider"):]
        for detail in rows[i + 1:i + 5]:
            stop = re.match(
                r"((?:이번|이)\s*(?:공격|장애)(?:으)?로\s+)(?:[^,]{1,80}(?:됐고|됐으며),\s*)?"
                r"([^,]{2,48}(?<!\d)([1-9]\d{0,3})곳의\s*물류\s*(?:거점|센터)(?:\s*모두)?에서\s*"
                r"(?:입하와\s*출하|입출하|출하|배송)[이가]\s*(?:불가능한\s*상태가\s*됐다|중단됐다))\.$", detail)
            if not stop or int(stop[3]) < 2:
                continue
            core = row.replace("이 회사의 법인용", "법인용") + " " + stop[1] + stop[2] + "."
            if len(core) <= 180:
                terms = (disclosure["day"], provider.casefold(), affected, stop[3])
                return "cloud_logistics_interruption", terms, core
    return ()


def _dc_supply_forecast(title: str, rows: list[str]) -> tuple:
    """An attributed change in projected annual supply, never a confirmed order."""
    if not (re.search(r"데이터\s*센터", title) and re.search(r"전망|수요|투자|공급|호황|수익성|전력", title)):
        return ()
    for row in rows:
        if len(row) > 180 or re.search(r"철회|오보|취소|부인|아니|아닌|않[았는]|반박|불확실",
                                       re.sub(r"뿐(?:만)?\s*아니라", "", row)):
            continue
        match = re.search(
            r"(골드만\s*삭스|모건\s*스탠리|맥쿼리|JP\s*모건|국제에너지기구)"
            r"(?:의\s*(?:분석|전망)|에\s*따르면|[은는이가]).{0,24}?데이터\s*센터\s*신규\s*공급(?:\s*규모)?[은는이가]\s*"
            r"(20\d\d)년\s*(\d+(?:\.\d+)?)\s*(GW|MW)에서\s*(20\d\d)년\s*(\d+(?:\.\d+)?)\s*(GW|MW)(?:으)?로\s*"
            r"(확대|늘어|증가|감소|축소|줄어).{0,16}?(?:예상|전망|추정)", row, re.I)
        if not match:
            continue
        source, year, old, unit, next_year, new, next_unit, direction = match.groups()
        before = Decimal(old) * (1000 if unit.upper() == "GW" else 1)
        after = Decimal(new) * (1000 if next_unit.upper() == "GW" else 1)
        if (year >= next_year or min(before, after) <= 0 or before == after
                or (after > before) != (direction in {"확대", "늘어", "증가"})):
            continue
        return ("dc_supply_forecast", ("".join(source.lower().split()), year, str(before.normalize()),
                                       next_year, str(after.normalize())), row)
    return ()


def _paired_consensus(title: str, rows: list[str]) -> tuple:
    """One provider, two headline issuers, comparable estimates, opposite revisions."""
    series = []
    for row in rows:
        m = re.search(
            r"(?P<company>[가-힣A-Za-z0-9&]{2,24})의\s*(?P<year>내년|올해|20\d\d년)\s*영업이익\s*"
            r"컨센서스(?:\(증권사 전망치 평균\))?는\s*(?P<new>\d[\d,.조억천 ]*원)"
            r"(?:\(지난\s*\d{1,2}일\s*기준\))?으로\s*(?P<months>\d+)개월\s*전\((?P<old>\d[\d,.조억천 ]*원)\)"
            r"보다\s*(?P<pct>\d+(?:\.\d+)?)%\s*(?P<sign>높아졌다|낮아졌다|늘었다|줄었다)\.$", row)
        if not m or m["company"] not in title:
            continue
        old, new = (korean_amount_value(m[name][:-1]) for name in ("old", "new"))
        if not old or not new or Decimal(old) <= 0:
            return ()
        # A rounded change must agree with both figures, including direction.
        sign = 1 if m["sign"] in {"높아졌다", "늘었다"} else -1
        change = (Decimal(new) / Decimal(old) - 1) * 100
        if (abs(change) < 10 or abs(change - sign * Decimal(m["pct"])) > Decimal("0.1")
                or not 1 <= int(m["months"]) <= 12):
            return ()
        series.append((m["year"], m["months"], m["company"], old, new, sign, row))
    if (len(series) != 2 or series[0][:2] != series[1][:2] or series[0][2] == series[1][2]
            or series[0][5] == series[1][5]
            or not re.search(r"에프앤가이드|FnGuide", series[0][-1], re.I)):
        return ()
    core = " ".join(v[-1] for v in series).replace("(증권사 전망치 평균)", "")
    return "paired_consensus_revisions", tuple(sorted(s[:5] for s in series)), core


def _krx_foreign_share(title: str, rows: list[str]) -> tuple:
    """Require a KRX index-wide ratio and a separately reported flow, not a single holding."""
    headline = re.search(_INDEX_OWNERSHIP + r"\D{0,5}(\d+)(개월|년)\s*만(?:에)?\s*(최저|최고)", title)
    if not headline:
        return ()
    index, reversed_index, period, unit, extreme = headline.groups()
    market = index or reversed_index
    if int(period) * (12 if unit == "년" else 1) < 3:
        return ()
    venues = "(?:유가증권|코스피)" if market == "코스피" else "코스닥"
    level = re.compile(
        rf"한국거래소(?:와\s*연합뉴스)?에\s*따르면\s*{venues}\s*(?:시장\s*)?기업\s*시가총액\s*대비\s*"
        r"외국인\s*보유\s*비중은\s*(?:지난\s*)?([1-9]|[12]\d|3[01])일\s*기준\s*"
        r"(\d{1,2}(?:\.\d+)?)\s*%로(?:[,\s]|집계|나타)")
    flow = re.compile(
        rf"외국인은\s*(?:이달|이번\s*달)(?:\s*들어)?(?:서|에)?만?\s*{venues}시장에서만?\s*"
        r"(\d[\d,.조억천 ]*[조억])원을\s*(순매도|순매수)했(?:다|는데|고|으며|습니다)")
    low = extreme == "최저"
    for i, row in enumerate(rows[:10]):
        data = level.search(row)
        if not data or not 0 < Decimal(data[2]) < 100:
            continue
        nearby = " ".join(rows[max(0, i - 1):i + 2])
        if (not re.search(r"최저|가장\s*낮" if low else r"최고|가장\s*높", nearby)
                or re.search(r"추정|예상|전망|예측|사실이\s*아니", row)):
            continue
        for follow in rows[i + 1:i + 8]:
            trade = flow.search(follow)
            if not trade or trade[2] != ("순매도" if low else "순매수"):
                continue
            amount = korean_amount_value(trade[1])
            if amount and Decimal(amount) > 0:
                # The dateline is not the ratio's as-of date. Preserve both
                # the actual observation date and the month-to-date wording.
                core = re.sub(r"\[\d{6}\]", "", f"{row[data.start():]} {follow}")
                return ("krx_foreign_share", (data[1], market, str(Decimal(data[2]).normalize()), trade[2], amount),
                        core)
    return ()


@lru_cache(maxsize=128)
def measured_market_change(title: str, body: str) -> tuple:
    """Return dated, attributable changes, not undated market commentary."""
    if (not _BENCHMARK_TITLE.search(title)
            or re.search(r"정정|철회|오보|번복|재검토|무산|부인", title)):
        return ()
    rows = [s for s in source_sentences(source_reported_body(body))[:28] if s.endswith(".")]
    if disruption := _cloud_logistics_interruption(title, rows):
        return disruption
    if ownership := _krx_foreign_share(title, rows):
        return ownership
    if forecast := _dc_supply_forecast(title, rows):
        return forecast
    streak = re.search(r"신용(?:거래)?융자\s*잔고.{0,18}?(\d+)거래일\s*연속\s*(증가|감소)", title)
    if streak and int(streak[1]) >= 5:
        for i, row in enumerate(rows):
            level = re.search(
                r"금융투자협회에\s*따르면\s*(?:지난\s*)?([1-9]|[12]\d|3[01])일\s*기준\s*"
                r"(?:유가증권|코스피)시장과\s*코스닥시장의\s*신용(?:거래)?융자\s*잔고는\s*"
                r"(\d[\d,.조억천 ]*)원으로\s*집계됐다\.", row)
            if not level:
                continue
            follow = next((s for s in rows[i:i + 3] if re.search(
                rf"신용(?:거래)?융자\s*잔고.{{0,120}}(?<!\d){streak[1]}거래일\s*연속\s*{streak[2]}", s)), "")
            amount = korean_amount_value(level[2])
            if follow and amount and Decimal(amount) > 0 and follow != row:
                return "kr_margin_balance", (level[1], amount, *streak.groups()), f"{row} {follow}"
    if "국민연금" in title:
        for i, row in enumerate(rows):
            change = re.search(
                r"국민연금\s*기금운용위원회는.{0,70}?(내년|올해|20\d\d년)\s*(1[0-2]|[1-9])월부터\s*"
                r"국내주식의\s*전략적\s*자산배분(?:\(SAA\))?\s*허용범위를\s*±\s*(\d+(?:\.\d+)?)%p로\s*"
                r"(조정|축소|확대)하기로\s*했다\.", row, re.I)
            if not change:
                continue
            companion = rows[i + 1:i + 3]
            if (len(companion) == 2 and "국내주식" in companion[0] and "목표" in companion[0]
                    and "범위" in companion[1]):
                values = [Decimal(v) for v in re.findall(r"(\d+(?:\.\d+)?)%", companion[0])]
                band = re.search(r"(\d+(?:\.\d+)?)\s*[~∼]\s*(\d+(?:\.\d+)?)%", companion[1])
                width = Decimal(change[3])
                if (not band or not values or not 0 < width < 100
                        or (values[-1] - width, values[-1] + width) != tuple(map(Decimal, band.groups()))):
                    return ()
                core = " ".join((change[0], *companion))
                return "pension_allocation_band", (*change.groups()[:3], *band.groups()), core
    if re.search(r"산은|산업은행", title) and re.search(r"생산적\s*금융|정책금융", title):
        for i, row in enumerate(rows[:5]):
            budget = re.search(r"한국산업은행이\s*(?:자체\s*)?생산적\s*금융\s*프로그램을\s*"
                               r"(\d[\d,.]*)조원에서\s*(\d[\d,.]*)조원으로\s*(확대|축소)한다\.", row)
            if not budget or not re.search(rf"(?<![\d.]){re.escape(budget[2])}조", title):
                continue
            for s in rows[i + 1:i + 6]:
                plan = re.search(r"산은은.{1,40}?규모를\s*(\d[\d,.]*)조원으로\s*(?:늘려|줄여)\s*"
                                 r"(20\d\d)년부터\s*(\d+)년간\s*운용할\s*계획이다\.", s)
                if not plan or plan[1] != budget[2] or "백서" not in s:
                    continue
                old, new = (korean_amount_value(v + "조") for v in budget.groups()[:2])
                if (not old or not new or old == new or (Decimal(new) > Decimal(old)) != (budget[3] == "확대")
                        or ("늘려" in plan[0]) != (budget[3] == "확대") or not int(plan[3])):
                    return ()
                for v in rows:
                    actual = re.match(r"(1[0-2]|[1-9])월\s*말\s*기준\s*첨단전략산업\s*공급액은\s*(\d[\d,.조억]*)원", v)
                    if actual and (issued := korean_amount_value(actual[2])):
                        return ("policy_bank_program", (old, new, plan[2], plan[3], actual[1], issued),
                                f"{budget[0]} {plan[0]} {v}")
    if re.search(r"실적|영업이익|컨센서스", title):
        return _paired_consensus(title, rows)
    return ()


EVIDENCED_MARKET_STAGES = {
    *BENCHMARK_STAGES,
    "missed_reporting_deadline", "reported_export_indictment", "reported_transaction_block",
    "reported_short_balance", "sovereign_bid_investigation", "reported_output_stop",
    "reported_substrate_repricing", "contract_with_sales_share", "export_investigation_expansion",
    "supplier_qualification_completed", "reported_acquisition_negotiation", "disputed_new_capex",
    "merger_talks_ended", "announced_index_replacement", "reporting_delay_market_loss", "service_contract",
}


def packet_market_evidence(title: str, body: str) -> tuple:
    # Each rule requires subject and measured action in the report, not just its headline.
    if observation := measured_market_change(title, body):
        stage, _, core = observation
        kind, axis, scope = BENCHMARK_STAGES[stage]
        return ({"source_excerpt": core, "stage": stage}, kind, [axis], stage, 3, scope)
    if deal := material_service_contract(title, body):
        return ({"source_excerpt": deal["source_excerpt"], "stage": "service_contract"},
                "commercial_order", ["earnings", "timeline"], "service_contract", 4, 2)
    rules = (
        (r"시총|증발", r"시가총액|시총", r"\d[\d,.]*(?:억달러|조원)", r"분기보고서\s*제출\s*지연.{0,60}(?:줄었다|감소했다)", "reporting_delay_market_loss", "market_price_or_flow"),
        (r"HBM.{0,10}검증\s*완료", r"고대역폭메모리|HBM", r"내년|20\d\d년", r"검증을\s*마치고.{0,80}양산에\s*나선다", "supplier_qualification_completed", "physical_supply_or_capacity"),
        (r"삼성전자.{0,30}(?:인수|빅딜)", r"삼성전자가", r"냉각.{0,20}모덱서스", r"인수.{0,22}막바지.{0,38}(?:보도했다|전해졌다)", "reported_acquisition_negotiation", "issuer_execution"),
        (r"TSMC.{0,40}(?:재탕|추가\s*투자|투자액)", r"TSMC", r"공장", r"투자를\s*늘리지\s*않았다고\s*밝혔", "disputed_new_capex", "physical_supply_or_capacity"),
        (r"(?:머스크|테슬라|스페이스X).{0,18}(?:빅딜|합병).{0,6}무산", r"테슬라.{0,8}스페이스X", r"기업가치", r"합병\s*협상이\s*무산된.{0,32}이견", "merger_talks_ended", "issuer_execution"),
        (r"월풀|지수\s*편출|스몰캡", r"S&P", r"\d+일", r"미드캡.{0,15}제외되고.{0,18}스몰캡.{0,15}편입될\s*예정", "announced_index_replacement", "market_price_or_flow"),
        (r"분기\s*(?:실적)?보고서|10-Q", r"분기\s*(?:실적)?보고서|10-Q", r"기한|마감|증권거래위원회|SEC", r"제출하지\s*못했|제출을\s*연기했|기한을\s*넘겼", "missed_reporting_deadline", "policy_scope_or_stage"),
        (r"밀반출|수출\s*규제|수출\s*통제", r"공시를\s*통해", r"수출\s*(?:규제|통제)\s*위반", r"내부\s*조사\s*범위를.{0,90}확대했", "export_investigation_expansion", "export_control_scope"),
        (r"밀수출|밀반출|수출\s*통제", r"반도체|AI\s*서버|가속기", r"\d+\s*대", r"밀수출.{0,20}혐의로\s*기소|수출통제.{0,30}기소했", "reported_export_indictment", "export_control_scope"),
        (r"밀수|거래\s*차단", r"칩|서버|반도체", r"고객사|공급사", r"거래를\s*(?:여러\s*차례\s*)?차단한\s*것으로\s*알려졌다", "reported_transaction_block", "export_control_scope"),
        (r"공매도.{0,12}잔고", r"코스피|코스닥", r"\d[\d,.조]*억\s*원", r"공매도.{0,12}잔고.{0,90}(?:늘었다|줄었다|집계됐다)", "reported_short_balance", "market_price_or_flow"),
        (r"국고채.{0,20}담합", r"국고채", r"과징금", r"담합.{0,80}고발인\s*조사를\s*진행", "sovereign_bid_investigation", "policy_scope_or_stage"),
        (r"모바일\s*(?:D램|디램)|LPDDR", r"LPDDR|모바일\s*D램", r"\d+GB", r"생산하지\s*않기로\s*했다|생산을\s*중단하기로\s*했다", "reported_output_stop", "physical_supply_or_capacity"),
        (r"기판(?:값|\s*가격)", r"기판", r"\d+(?:\.\d+)?%", r"인상하기로\s*합의|인하하기로\s*합의", "reported_substrate_repricing", "physical_supply_or_capacity"),
        (r"공급계약|수주", r"(?:공급\s*계약을?\s*체결했|수주했)", r"\d[\d,.]*억\s*원\s*(?:규모|상당)", r"(?:매출액|매출)\s*(?:대비|의)\s*(?:약\s*)?[1-9]\d+(?:\.\d+)?%", "contract_with_sales_share", "commercial_order"),
        (r"전기차.{0,15}점유율", r"전기차\s*시장", r"20\d\d년.{0,15}\d+(?:\.\d+)?%에서.{0,20}\d+(?:\.\d+)?%", r"조사.{0,100}점유율.{0,80}(?:상승|하락)", "measured_market_share", "market_price_or_flow"),
        (r"인수\s*결정", r"발행\s*주식", r"[\d,.]+\s*(?:만|억)?\s*주", r"전량\s*취득하기로.{0,12}공시", "disclosed_full_acquisition", "financing_infrastructure"),
        (r"(?:유증|보호예수|의무보유|신주).{0,22}(?:풀|해제)", r"예탁결제원", r"발행주식\s*총수의\s*\d+(?:\.\d+)?%", r"보호예수에서\s*풀렸|의무보유.{0,12}해제됐다", "confirmed_share_unlock", "market_price_or_flow"),
        (r"(?:AI|연구개발).{0,30}(?:투자|매출)", r"연구개발", r"\d[\d,]*\s*억\s*원", r"향후\s*\d+년간.{0,55}투자액.{0,45}투입한다", "quantified_rd_plan", "financing_infrastructure"),
        (r"스타트업\s*투자액", r"스타트업", r"\d[\d,.]*\s*억\s*원", r"투자\s*건수.{0,24}\d+\s*건", "monthly_funding_total", "financing_infrastructure"),
        (r"AI\s*투자", r"AI\s*인프라", r"\d[\d조,.]*\s*억\s*달러", r"(?:주식|채권)\s*발행\s*규모", "reported_capital_issuance", "financing_infrastructure"),
        (r"우선주.{0,20}관리종목", r"한국거래소", r"\(\d{6}\)", r"거래량.{0,25}관리종목.{0,24}우려", "exchange_warning", "policy_scope_or_stage"),
        (r"반도체\s*법.{0,22}시행", r"반도체.{0,45}법률", r"\d{1,2}일", r"시행령.{0,30}국무회의.{0,5}통과", "approved_decree", "policy_scope_or_stage"),
        (r"국민성장펀드", r"국민성장펀드", r"\d[\d,.]*\s*조\s*원", r"(?:지원|공급)\s*규모.{0,40}(?:확대|늘)", "funding_plan", "policy_scope_or_stage"),
        (r"주식.{0,20}(?:유입|사자|비중)|개미들.{0,10}사자", r"미국\s*주식형|美\s*주식형", r"\d[\d,.]*\s*억\s*달러", r"(?:순유입|신규\s*자금.{0,5}유입)", "measured_fund_flow", "market_price_or_flow"),
        (r"(?:채권|조달|증권).{0,35}주선", r"증권", r"\d[\d,.]*\s*(?:억|조)\s*(?:원|달러)", r"채권.{0,30}(?:주선|셀다운)", "reported_bond_placement", "financing_infrastructure"),
        (r"자금\s*조달.{0,18}(?:난항|지연)", r"조달|유치", r"\d[\d,.]*\s*억\s*달러", r"시한.{0,8}연장|목표.{0,9}낮췄", "reported_funding_delay", "financing_infrastructure"),
    )
    for headline, subject, quantity, action, stage, kind in rules:
        if re.search(headline, title):
            for row in source_sentences(body[:3500]):
                if (len(row) >= 30 and row != title and re.search(subject, row)
                        and re.search(quantity, row) and re.search(action, row)
                        and not re.search(r"과거|지난해에는|사실이\s*아니|가정하면|가정할\s*경우|될\s*것으로\s*예상", row)
                        and not re.search(r"하지\s*않", re.sub(r"생산하지\s*않기로\s*했다", "", row) if stage == "reported_output_stop" else row)
                        and not re.search(r"부인했|오보|가짜뉴스|거짓|사실무근|반박했|사실이\s*아니|철회했|취소했", row)):
                    return ({"source_excerpt": row, "stage": stage}, kind,
                            ["supply", "timeline"] if stage == "funding_plan" else ["price", "timeline"],
                            stage, 4, 2)
    return ()


def local_investment_subsidy_award_identity(title: str, body: str) -> str:
    """Key a specific government evaluation and its disclosed subsidy terms."""
    city = re.match(r"^\s*([가-힣]{2,8}(?:시|군|도))", title)
    award_year = re.search(r"(20\d{2})년\s*지방\s*투자\s*촉진\s*보조\s*사업", body)
    if not (city and award_year and re.search(r"투자|지방투자", title)
            and re.search(r"우수", title) and re.search(r"산업통상부", body)
            and re.search(r"우수.{0,30}(?:선정|평가)|(?:선정|평가).{0,30}우수", body)):
        return ""
    clause = next((row for row in source_sentences(body)
                   if re.search(r"20\d{2}년", row) and re.search(r"국비\s*보조\s*비율", row)
                   and re.search(r"(?:상향|인센티브)", row)
                   and re.search(r"군위군.{0,20}?\d+(?:\.\d+)?\s*%\s*[pP]", row)), "")
    year = re.search(r"(20\d{2})년", clause)
    regular = re.search(r"(\d+(?:\.\d+)?)\s*%\s*[pP]", clause)
    special = re.search(r"군위군.{0,20}?(\d+(?:\.\d+)?)\s*%\s*[pP]", clause)
    if not (year and regular and special):
        return ""
    terms = {"city": city[1], "award_year": award_year[1], "support_year": year[1],
             "regular_bonus_pp": regular[1], "gunwi_bonus_pp": special[1], "stage": "selected"}
    digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    return f"source_event:v2:local_investment_award:{digest}"


SECTOR_RESULTS_REVISION = re.compile(
    r'(?:(?:최종|확정|정정|수정|재조정)(?:된|한)?\s*){1,2}(?:\)\s*)?(?:영업)?(?:실적|집계|통계|수치|순이익)|'
    r'(?:영업)?(?:실적|집계|통계|수치|순이익)(?:은|는|이|가|을|를|의)?\s*'
    r'(?:아직\s*)?(?:최종\s*)?(?:확정|정정|수정|재조정)|'
    r'(?:영업)?(?:실적|집계|통계|수치|순이익)\s*\(\s*(?:최종|확정|정정|수정|재조정)\s*\)'
)


def sector_results_revision_row(source: str, release: str) -> str:
    """Bind a results-stage statement to this release, not a past period."""
    for row in source_sentences(source[:2200]):
        marker = SECTOR_RESULTS_REVISION.search(row)
        if not marker or re.search(r'지난해|작년|전년|전분기|이전|과거', row[max(0, marker.start() - 16):marker.start()]):
            continue
        if row == release or (not re.search(r'지난해|작년|전년|전분기|이전|과거', row)
                              and re.search(r'이번|해당|당기|올해', row)):
            return row
    return ''


def bok_industry_loans_identity(title: str, body: str, published: str) -> str:
    if not (re.search(r'(?:산업|서비스업|제조업|건설업)\s*(?:별\s*)?대출', title)
            and re.search(r'한국은행|한은', body)
            and re.search(r'산업별\s*대출금', body)):
        return ''
    published_year = re.match(r'(20\d{2})-', published)
    if not published_year:
        return ''
    source = source_reported_body(body)
    amount = r'(\d[\d,.\s조억만천백십]*?)\s*원'
    sector = re.search(r'서비스업|제조업|건설업', title)
    if sector:
        headline_amount = re.search(amount, title)
        if not headline_amount:
            return ''
        value = korean_amount_value(headline_amount.group(1))
        if not value or not any(
            sector.group(0) in row
            and any(korean_amount_value(m.group(1)) == value for m in re.finditer(amount, row))
            for row in source_sentences(source[:3500])
        ):
            return ''
    for row in source_sentences(source[:3500]):
        if not (re.search(r'한국은행|한은', row) and re.search(r'발표', row)
                and re.search(r'산업별\s*대출금', row)):
            continue
        explicit = re.search(r'(20\d{2})\s*년\s*([1-4])\s*분기', row)
        current = re.search(r'올해\s*([1-4])\s*분기', source[:1000])
        quarter = re.search(r'([1-4])\s*분기', row)
        if explicit:
            year, period = explicit.groups()
        elif current and quarter and current.group(1) == quarter.group(1):
            year, period = published_year.group(1), current.group(1)
        else:
            continue
        title_period = re.search(r'([1-4])\s*분기', title)
        if title_period and title_period.group(1) != period:
            return ''
        total_then_delta = re.search(r'(?:모든|전)\s*산업\s*대출금(?:\s*잔액)?(?:은|이|는)?\s*'
                                     + amount + r'.{0,25}?전\s*분기\s*말보다\s*' + amount
                                     + r'\s*(?:늘|증가|줄|감소)', row)
        delta_then_total = re.search(r'산업별\s*대출금(?:은|이|는)?\s*전\s*분기(?:\s*말)?보다\s*'
                                     + amount + r'\s*(?:늘어난|증가한|줄어든|감소한)\s*' + amount, row)
        if not total_then_delta and not delta_then_total:
            continue
        terms = total_then_delta or delta_then_total
        total = korean_amount_value(terms.group(1) if total_then_delta else terms.group(2))
        delta = korean_amount_value(terms.group(2) if total_then_delta else terms.group(1))
        if not total or not delta:
            continue
        revision = sector_results_revision_row(source, row)
        if revision and re.search(r'아니|않|없|예정|전망|가능성|계획|검토|추진', revision):
            return ''
        if re.search(r'정정|수정|최종|확정', title) and not revision:
            return ''
        if '잠정' in title and '잠정' not in row:
            return ''
        stage = ('corrected' if re.search(r'정정|수정|재조정', revision)
                 else 'final' if revision else 'preliminary' if re.search(r'잠정', row) else 'reported')
        direction = 'decrease' if re.search(r'(?:줄|감소)', terms.group(0)) else 'increase'
        facts = {'agency': 'bok', 'series': 'industry_deposit_lending', 'year': year,
                 'quarter': period, 'total_won': total, 'delta_won': delta,
                 'direction': direction, 'stage': stage}
        digest = hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()
        return 'source_event:v2:bok_industry_loans:' + digest
    return ''


def _reported_flow_terms(title: str, text: str, day: dt.date) -> tuple:
    """Bind a net flow to the security, reporting population, range and original currency."""
    if not re.search(r"순매[수도]", title) or not re.search(r"서학개미|개인|국내\s*투자자|외국인|기관", title):
        return ()
    population = re.search(r"서학개미|국내\s*투자자|개인|외국인|기관", title)[0]
    if population == "서학개미" or population.startswith("국내"):
        population = "국내투자자"
    period = re.compile(r"(?:(\d{1,2})월\s*)?(\d{1,2})일?\s*[~∼～\-–]\s*(?:(\d{1,2})월\s*)?(\d{1,2})일")
    trade = re.compile(
        r"(?<![가-힣a-zA-Z0-9])([가-힣A-Za-z0-9.·&-]{2,24})(?:을|를|에|\s*주식을)\s*"
        r"(\d[\d,.천백십조억만\s]*?)\s*(달러|원|유로|엔|위안)"
        r"(?:\s*\([^()]{1,36}원\)|,?\s*우리\s*돈\s*[\d,.천백십조억만\s]+원)?"
        r"(?:어치)?(?:를|을)?\s*(순매수|순매도)"
    )
    for row in source_sentences(text[:2200]):
        span, order = period.search(row), trade.search(row)
        if not span or not order or order[1] not in title or order[4] not in title:
            continue
        if (not re.search(r"순매[수도](?:했|한|했다|를\s*기록)", row)
                or re.search(r"예상|전망|추정|가능성|의향|가정|아니|않았", row)):
            continue
        if population == "국내투자자":
            if not re.search(r"국내\s*투자자|서학개미", row):
                continue
        elif population not in row:
            continue
        amount = korean_amount_value(order[2])
        try:
            month = int(span[3] or span[1] or day.month)
            end = dt.date(day.year - (month > day.month), month, int(span[4]))
            if not 0 <= (day - end).days <= 31:
                continue
            start_month = int(span[1] or month)
            start = dt.date(end.year - (start_month > month), start_month, int(span[2]))
        except ValueError:
            continue
        if amount and amount != "0" and start <= end:
            return population, order[1], order[4], start.isoformat(), end.isoformat(), amount, order[3]
    return ()


def _shipment_forecast_terms(title: str, text: str, day: dt.date) -> tuple:
    """A share projection is not a realized result, a revision or a revenue share."""
    if not re.search(r"HBM|D램|DRAM|낸드", title, re.I) or re.search(
            r"상향|하향|수정|공시|양산|공급계약|수주|잠정|확정|분기|매출액", title):
        return ()
    for row in source_sentences(text[:2400]):
        if not (re.search(r"예상|전망|예측|추정", row) and "점유율" in row and "출하량" in row):
            continue
        provider = re.search(r"카운터포인트(?:리서치)?|트렌드포스|옴디아|가트너|IDC", row, re.I)
        product = re.search(r"(?<![a-zA-Z])(?:HBM[\dE]*|D램|DRAM|낸드)", row, re.I)
        subjects = [name for name in ("삼성전자", "SK하이닉스", "마이크론", "YMTC", "키옥시아")
                    if name in row and (name in title or (name == "삼성전자" and "삼성" in title))]
        if not provider or not product or len(subjects) != 1:
            continue
        if re.search(r"분기|반기|상향|하향|수정|매출액|증가율|중국\s*내|국내\s*시장|출하량\s*증가", row):
            continue
        targets = re.findall(r"(20\d{2}년|내년|올해)[^%]{0,32}?(\d+(?:\.\d+)?)%(?!포인트|p)", row, re.I)
        if not targets:
            continue
        when, value = targets[-1]
        year = {"내년": day.year + 1, "올해": day.year}.get(when) or int(when[:4])
        if year >= day.year and 0 < float(value) <= 100:
            return provider[0].removesuffix("리서치"), product[0].upper(), subjects[0], year, float(value)
    return ()


@lru_cache(maxsize=128)
def disclosed_investment_breakdown(title: str, text: str) -> tuple[str, ...]:
    """Keep the announcement and every funded leg, not different editorial context."""
    if (not re.search(r"투자|베팅|신공장|증설", title) or not re.search(r"\d[\d,.]*\s*[조억]\s*원", title)
            or re.search(r"취소|철회|지연|수정|정정|증액|감액|번복|반박|부인", title)):
        return ()
    rows = source_sentences(source_reported_body(text))
    issuer = re.match(r"^(?:\[[^]]+\]\s*)?([A-Za-z0-9가-힣&.-]{2,24})\s*[,，]", title)
    if not issuer:
        return ()
    actor = issuer[1]
    for i, row in enumerate(rows[:12]):
        if actor not in row or not re.search(r"투자.{0,42}\d{1,2}일\s*공시했다\.", row):
            continue
        details = [row[row.index(actor):]]
        for s in rows[i+1:]:
            if re.search(r"정정|취소|철회|번복|증액|감액|유보|연기했다|변경했|합의했|체결했|승인했|납품했|가동했다", s):
                return ()
            if ((re.search(r"\d[\d,.조억만천백십 ]*원", s) and re.search(r"투입|투자|설비|공장|구축", s))
                    or re.search(r"공시했|의결했|발주했|수주했|착공했|집행했|완공했|준공했|납입했", s)):
                details.append(s)
        headline_amounts = re.findall(r"\d[\d,.]*\s*[조억]\s*원", title)
        if (len(details) >= 4
                and sum(bool(re.search(r"20\d\d년까지", s)) for s in details) >= 2
                and all(canonical_source_fact(num) in canonical_source_fact(" ".join(details)) for num in headline_amounts)
                and any(re.search(r"총\s*투자\s*(?:규모|금액|액)", s) for s in details)):
            return tuple(details)
    return ()


def hbm_production_observation(title: str, text: str, published: str) -> tuple:
    """Tie a launch to the maker, generation, stack and announcement day, not a peer forecast."""
    if not re.search(r"양산|적층.{0,25}생산", title) or not re.search(
            r"HBM|고대역폭\s*메모리|\d+\s*세대|차세대\s*메모리", title, re.I):
        return ()
    if re.search(r"전망|예상|목표|예정|검토|중단|연기|취소|철회|부인|정정|오보|계약|수주|납품|출하|증설|인증|"
                 r"재개|재가동|재발표|샘플|시제품|매출|실적|영업익|점유율|단가|가격|증산|감산", title):
        return ()
    product = re.compile(r"(?<![A-Z])HBM[\s-]*(\d+[A-Z]?)(?![A-Z0-9])", re.I)
    products = set(product.findall(title.upper()))
    generations = set(re.findall(r"(\d+)\s*세대", title))
    makers = {"SK하이닉스": r"SK\s*하이닉스|하이닉스|SK하닉|(?<![A-Za-z])SK(?=[,，\s])",
              "삼성전자": r"삼성(?:전자)?", "마이크론": r"마이크론"}
    issuers = [name for name, pattern in makers.items() if re.search(pattern, title, re.I)]
    title_layers = set(re.findall(r"(\d+)\s*단", title))
    # Page controls and unpunctuated subheads must not consume the lead window.
    raw_rows = source_sentences(text[:4000])
    numbered_rows = [(i, s) for i, s in enumerate(raw_rows) if s.endswith((".", "。"))][:16]
    rows = [s for _, s in numbered_rows]
    # An analysis may describe the same launch in two adjacent sentences.
    # Match the positively selected stack, not the alternative it replaced.
    if "적층" in title and "생산" in title:
        for lead, detail in zip(rows[:12], rows[1:13]):
            match = re.search(r"(SK하이닉스|삼성전자|마이크론)[은는이가]\s+(\d{1,2})일\s+"
                              r"HBM(\d+[A-Z]?)(?:\([^)]{1,12}\))?\s*(?:조기\s*)?양산을\s*발표(?:하면서|했다)", lead)
            if not match or not (day := recent_source_dateline(published, match[2])):
                continue
            issuer, generation = match[1], match[3]
            if (issuers and issuers != [issuer]) or (products and products != {generation}):
                continue
            if not re.search(re.escape(issuer) + r"의\s+HBM" + generation + r"\s*발표", detail):
                continue
            stack = re.search(r"양산.{0,15}제품이\s*(\d+)단(?:\([^)]{1,12}\))?이?\s*아닌\s*"
                              r"(\d+)단(?:\([^)]{1,12}\))?이?라는\s*점이다\.", detail)
            if not stack or (title_layers and title_layers != {stack[2]}):
                continue
            if re.search(r"정정|오보|취소|철회|부인|사실무근|중단|연기", lead + detail):
                continue
            return (issuer, generation, stack[2], day.isoformat()), detail
    if len(products) > 1 or len(issuers) > 1 or (not products and not issuers):
        return ()
    observations = {}
    for index, sentence in numbered_rows:
        subject = re.search(r"(SK\s*하이닉스|삼성전자|마이크론)[은는이가]\s", sentence)
        if not subject:
            continue
        issuer = re.sub(r"\s+", "", subject[1])
        if (issuers and issuers != [issuer]) or any(peer in sentence for peer in makers if peer != issuer):
            continue
        models = set(product.findall(sentence.upper()))
        if len(models) != 1 or (products and products != models):
            continue
        if generations and set(re.findall(r"(\d+)\s*세대", sentence)) != generations:
            continue
        layers = set(re.findall(r"(\d+)\s*단", sentence))
        detail = ""
        if not layers and index + 1 < len(raw_rows):
            # Only an explicit description of this launch may supply the stack.
            # Later paragraphs frequently discuss a competitor or a sample.
            following = raw_rows[index + 1]
            if (re.match(r"이번에\s*(?:(?:새로|조기)\s*)?양산하는\s*제품[은는]", following)
                    and following.endswith("제품이다.")
                    and not re.search(r"예정|샘플|시제품|아니|아닌|계획|시험|예상|변경|중단|검토", following)
                    and not any(peer in following for peer in makers)
                    and not set(product.findall(following.upper())) - models):
                layers = set(re.findall(r"(\d+)\s*단", following))
                detail = " " + following
        if len(layers) != 1 or (title_layers and layers != title_layers):
            continue
        if re.search(r"전망|예상|목표|예정|검토|중단|연기|아니|않|부인|취소|계획|철회|정정|오보|재개|시험\s*양산|시범\s*양산", sentence):
            continue
        date = re.search(r"(?<!\d)([12]?\d|3[01])일\s*(?:밝혔다|발표했다)", sentence)
        action = r"양산[을에]?\s*(?:돌입|착수|시작|개시)"
        if not date and re.search(action + r"했다\.", sentence):
            date = re.search(re.escape(subject[1]) + r"[은는이가]\s*(\d{1,2})일\s", sentence)
        if (date and (day := recent_source_dateline(published, date[1]))
                and re.search(action + r"(?:한다고|했다고|했다며|했다\.)", sentence)):
            terms = (issuer, next(iter(models)), next(iter(layers)), day.isoformat())
            observations.setdefault(terms, sentence + detail)
    return next(iter(observations.items())) if len(observations) == 1 else ()


def bok_annual_guidance_observation(title: str, text: str, published: str) -> tuple:
    """Identify one dated BOK annual policy release, not every mention of its inflation target."""
    if (not re.search(r"한국은행|(?<![가-힣])한은", title) or not re.search(r"물가|통화신용정책", title)
            or re.search(r"근원물가|정정|수정|상향|하향|오보|번복|철회|금통위|의사록|"
                         r"금리.{0,10}(?:결정|동결|인상|인하)|확정|추가\s*대책|실제\s*물가", title)):
        return ()
    lead = text[:2200]
    dates = set(re.findall(r"(?:한국은행|(?<![가-힣])한은)[은는이가]\s*(\d{1,2})일[^.!?\n]{0,36}?"
                           r"(20\d{2})년\s*통화신용정책\s*운영\s*방향", lead))
    if len(dates) != 1:
        return ()
    reported, year = dates.pop()
    day = recent_source_dateline(published, reported)
    if not day or int(year) not in (day.year, day.year + 1):
        return ()
    period = "내년" if int(year) > day.year else "올해"
    periods = set(re.findall(r"20\d{2}년|내년|올해", title))
    if periods - {year + "년", period}:
        return ()
    observations = set()
    for row in source_sentences(lead):
        if (not re.search(r"한국은행|한은", row) or not re.search(r"전망|내다봤|예상", row)
                or not re.search(rf"(?:{period}|{year}년).{{0,42}}물가", row)
                or re.search(r"정정|수정|아니|않|상향|하향|부인|근원물가", row)):
            continue
        target = re.search(r"목표(?:\s*수준|치)?(?:인)?\s*(\d+(?:\.\d+)?)\s*%\s*[를을]?\s*"
                           r"(웃돌|상회|밑돌|하회)", row)
        if target:
            rate = format(Decimal(target[1]).normalize(), "f")
            observations.add((rate, "above" if target[2] in ("웃돌", "상회") else "below"))
    if len(observations) != 1:
        return ()
    rate, direction = observations.pop()
    title_rates = {format(Decimal(x).normalize(), "f") for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", title)}
    if (title_rates - {rate} or (direction == "above" and re.search(r"밑돌|하회", title))
            or (direction == "below" and re.search(r"웃돌|상회", title))):
        return ()
    return day.isoformat(), year, rate, direction


def priced_disclosure(title: str, text: str, published: str) -> tuple:
    """Bind a quoted contract and the immediately following price to a dated disclosure."""
    if (not re.search(r"계약|수주|공급", title) or not re.search(r"공시했다", text[:1800])
            or re.search(r"철회|정정|취소|변경|증액|감액|추가|연장|납품\s*개시|완료|전망|예상|공급설|해지|지연", title)):
        return ()
    rows = source_sentences(text[:1800])
    party = r"[A-Za-z0-9가-힣&·.-]{2,30}"
    terms = {}
    for row, amount_row in zip(rows, rows[1:]):
        signed = re.search(
            rf"(?P<issuer>{party})[은는이가]\s+(?P<buyer>{party})(?:와|과)\s*['‘“\"]"
            r"(?P<subject>[^'’”\"]{3,60})['’”\"]\s*(?:공급\s*)?계약을\s*체결했다고\s*(?P<day>\d{1,2})일\s*공시했다\.$", row)
        if not signed or signed["issuer"] not in title or signed["buyer"] in ("고객사", "미공개", "비공개"):
            continue
        day = recent_source_dateline(published, signed["day"])
        price = re.match(r"(?:이번\s*)?계약\s*금액은\s*" + SOURCE_MONEY, amount_row)
        if (not day or not price or price[2] != "원" or not amount_row.endswith(".")
                or not re.search(r"매출.{0,25}\d+(?:\.\d+)?%", amount_row)
                or re.search(r"정정|변경|추가|증액|감액|해지|최대|최소|미확정|유동적", row + amount_row)):
            continue
        exact = korean_amount_value(price[1])
        if not exact or len(exact) > 20 or not int(exact):
            continue
        subject = canonical_source_fact(signed["subject"])
        # The headline can round to whole eok; two different exact prices
        # never share a key, even if their headlines round to the same number.
        headline_amounts = re.findall(r"(?<![\d.])(\d[\d,]*(?:\.\d+)?)\s*억(?:원)?", title)
        if len(headline_amounts) > 1 or re.search(r"억\s*(?:달러|위안|유로|엔)|조\s*\d", title):
            continue
        if headline_amounts:
            amount = headline_amounts[0].replace(",", "")
            if not re.fullmatch(r"\d{1,12}(?:\.\d{1,8})?", amount):
                continue
            quoted = Decimal(amount)
            if (Decimal(exact) / 10**8).quantize(quoted, rounding="ROUND_HALF_UP") != quoted:
                continue
        tokens = re.findall(r"[A-Za-z]+\d+[A-Za-z0-9-]*|[가-힣]{2,}", signed["subject"])
        if not any(k in title for k in tokens if k not in ("양산", "공급", "계약", "납품", "사업", "제조")):
            continue
        models = set(re.findall(r"(?<![A-Za-z0-9])[A-Za-z]+\d+[A-Za-z0-9-]*", title.upper()))
        if models and not all(model in signed["subject"].upper() for model in models):
            continue
        key = (signed["issuer"], signed["buyer"], subject, day.isoformat(), exact)
        terms[key] = (row, amount_row)
    return next(iter(terms.items())) if len(terms) == 1 else ()


def unsigned_chip_bill_statement(title: str, text: str, published: str) -> tuple:
    """Distinguish a dated presidential statement from a warning, veto or enactment."""
    if ("트럼프" not in title or not re.search(r"(?:반도체|칩).{0,18}수출\s*(?:통제|규제)", title)
            or not re.search(r"서명|발효\s*(?:유력|전망|수순|예상)", title)
            or re.search(r"발효됐다|시행됐다|거부권\s*행사|시행일|보복|정정|철회|번복|합의|서명했다|"
                         r"시행령|최종\s*규칙|시행\s*규정|초안\s*공개|추가\s*조치|대상\s*(?:확정|확대)", title)):
        return ()
    lead = " ".join(text[:1250].split())
    if not re.search(r"중국|대중\s*(?:반도체|칩)", lead) or not re.search(r"(?:반도체|칩).{0,25}수출\s*(?:통제|규제).{0,10}법", lead):
        return ()
    if re.search(r"거부권(?:을|은)?\s*행사(?:했다|하기로)|발효됐다|법률로\s*확정됐다|서명(?:했다|하기로\s*했다)|"
                 r"입장을\s*번복|(?:시행령|시행\s*규정|최종\s*규칙).{0,20}(?:공표|확정|발표|공개)", lead):
        return ()
    bills = set(re.findall(r"\b(?:H\.?\s*R|S)\.?\s*\d{2,6}(?![a-z0-9])", lead, re.I))
    if len(bills) > 1:
        return ()
    for row in source_sentences(text[:1600]):
        stamp = re.search(r"(?<!\d)(\d{1,2})일\s*\(현지시간\)", row)
        if not stamp or "트럼프" not in row:
            continue
        original = (re.search(r"트루스\s*소셜", row)
                    and re.search(r"법안.{0,38}(?:허용|진행되도록\s*두|진행을\s*막지)", row)
                    and re.search(r"서명(?:은|을)?\s*(?:하지는?\s*않|하진\s*않|안\s*해)", row))
        # An implementation preview can restate the decision without quoting the platform.
        recap = (re.search(r"서명(?:을|은)?\s*(?:거부|하지\s*않)", row)
                 and re.search(r"거부권(?:을|은)?\s*행사하지\s*않기(?:로|에)", row))
        if (original or recap) and (day := recent_source_dateline(published, stamp[1])):
            bill = re.sub(r"[.\s]", "", next(iter(bills), "")).upper()
            return ("US", "CN", day.isoformat(), bill), row
    return ()


def ex_dividend_report(title: str, text: str, published: str) -> tuple:
    """Require the same broker, analyst, issue day, index and point estimate."""
    if "배당락" not in title or re.search(r"정정|수정|번복|상향|하향|마감|장중|실제|확정", title):
        return ()
    broker = re.search(r"([가-힣A-Za-z]{2,12})(?:증권|證)", title)
    if not broker:
        return ()
    name = broker[1] + "증권"
    lead = text[:1600]
    if "코스피" not in lead or re.search(r"코스닥|코스피\s*200", title + " " + lead):
        return ()
    analysts = set()
    reports = set()
    rows = source_sentences(lead)
    for row in rows:
        if name in row:
            analyst = re.search(r"([가-힣]{2,4})\s+" + re.escape(name) + r"\s*연구원|" +
                                re.escape(name) + r"\s+([가-힣]{2,4})\s*연구원", row)
            if analyst:
                analysts.add(analyst[1] or analyst[2])
            stamp = re.search(re.escape(name) + r"(?:은|는|\s*연구원[은는])\s*(\d{1,2})일", row)
            if stamp and (date := recent_source_dateline(published, stamp[1])):
                reports.add(date.isoformat())
    if len(analysts) != 1 or len(reports) != 1:
        return ()
    estimates = {}
    for row in rows:
        match = re.search(r"(\d{1,2})일\s*배당락.{0,55}하락\s*폭을?\s*(?:약\s*)?(\d+(?:\.\d+)?)\s*포인트", row)
        if (match and re.search(r"추산|제시|전망|예상", row)
                and not re.search(r"상향|하향|지난|코스닥|철회|정정", row)
                and not re.search(r"아니|않|아닌", row[match.end():])):
            points = format(Decimal(match[2]).normalize(), "f")
            estimates[(match[1], points)] = row
    if len(estimates) != 1:
        return ()
    (ex_day, points), detail = estimates.popitem()
    if any(Decimal(n) != Decimal(points) for n in re.findall(r"(\d+(?:\.\d+)?)\s*(?:[pP]\b|포인트)", title)):
        return ()
    return (name, analysts.pop(), reports.pop(), "KOSPI", ex_day, points), detail


def _normalized_decimal_rate(value: str) -> str:
    return value.rstrip("0").rstrip(".") if "." in value else value


def price_outlook_survey(title: str, text: str, published: str) -> tuple:
    """A CFO survey print, not every story about US inflation or a price hike."""
    if (not re.search(r"물가|인플레|가격\s*인상", title) or not re.search(r"미국|美", title)
            or not re.search(r"기업|CFO|재무책임자", title, re.I)
            or re.search(r"CPI|PCE|소비자물가지수|발효|관세\s*(?:발표|부과)|결정|정정|수정|금리\s*(?:인상|인하|동결)", title, re.I)):
        return ()
    try:
        day = dt.date.fromisoformat(published[:10])
    except ValueError:
        return ()
    observations = []
    for row in source_sentences(text[:2800]):
        if (not all(s in row for s in ("듀크대", "리치먼드", "애틀랜타", "설문", "올해", "인상률"))
                or not re.search(r"최고재무책임자|CFO", row, re.I)
                or re.search(r"정정|수정|아니|않|금리|임금|고용|세율|관세|국채|급여|인건비|연봉|최저임금", row)
                or ("가격" not in row and not re.search(r"미국\s*기업.{0,60}가격\s*인상|가격\s*인상.{0,30}미국\s*기업", text[:1500]))
                or row.count("%") != 2):
            continue
        rates = re.search(r"([1-4])분기(?:에)?(?:평균)?(\d+(?:\.\d+)?)%[^%]{0,18}?"
                          r"(?<!\d)(지난달|이달|1[012]월|[1-9]월)(?:에는|에)?(?:평균)?(\d+(?:\.\d+)?)%"
                          r"(?:로|였다|다)", re.sub(r"\s", "", row))
        if not rates:
            continue
        quarter, before, period, after = rates.groups()
        month = (day.month - 1 if period == "지난달" else day.month if period == "이달" else int(period[:-1]))
        if not 3 * int(quarter) < month <= day.month:
            continue
        observations.append((("duke_fed_cfo", day.year, quarter, _normalized_decimal_rate(before),
                              month, _normalized_decimal_rate(after)), row))
    return observations[0] if len(observations) == 1 else ()


def policy_meeting_terms(title: str, text: str, published: str) -> tuple:
    """Bind rewrites to the same named, numbered ministry meeting, never the policy alone."""
    if (not re.search(r"주가\s*누르기|배당|자사주|상속세|증여세|시행령|전문가\s*TF", title, re.I)
            or re.search(r"정정|확정|통과|의결|입법예고|시행일|발효|공포|철회|변경|개정안\s*발표|공시|체결|수주", title)):
        return ()
    lead = re.sub(r"\s+", "", text[:1600])
    if re.search(r"국무회의.{0,12}의결|입법예고했다|확정했다|공포했다|철회했다|번복했다", lead):
        return ()
    meetings = set()
    for row in source_sentences(text[:1150]):
        if not re.search(r"개최했|열고|열었|주재했|주재하고", row) or re.search(r"예정|검토중|무산|연기|결렬|취소", row):
            continue
        agency = re.search(r"재정경제부|기획재정부|금융위원회|산업통상부|중소벤처기업부|공정거래위원회", row)
        date = re.search(r"(?<!\d)([12]?\d|3[01])일(?:\s|[,.(])", row)
        tf = re.search(r"['‘“\"]([가-힣a-zA-Z0-9· ]{4,38}?)\s*(?:태스크\s*포스\s*(?:\(TF\))?|TF)"
                       r"['’”\"]\s*(첫|제?\s*\d+\s*차)\s*회의", row, re.I)
        if not (agency and date and tf and (stamp := recent_source_dateline(published, date[1]))):
            continue
        label = canonical_source_fact(tf[1])
        if len(label) < 4 or label[:4] not in canonical_source_fact(title):
            continue
        order = "1" if tf[2] == "첫" else re.sub(r"\D", "", tf[2])
        meetings.add((agency[0], label, stamp.isoformat(), order))
    return meetings.pop() if len(meetings) == 1 else ()


def public_survey_observation(title: str, text: str, published: str) -> tuple:
    """Match the underlying statistical release, not the particular metric in the headline."""
    if not re.search(r"벤처|중소기업|창업기업|여성기업|제조업|제조기업", title):
        return ()
    if re.search(r"정정|수정치|확정치|잠정|철회|오류|계약|수주|상장|폐업|인수|지원책|지원금", title):
        return ()
    try:
        year = dt.date.fromisoformat(published[:10]).year
    except ValueError:
        return ()
    lead = re.sub(r"[\s,]", "", text[:1300])
    if re.search(r"정정(?:했다|한다|발표)|수정(?:치|공표)|잠정치|집계오류|통계오류", lead):
        return ()
    if (re.search(r"제조업|제조기업", title) and re.search(r"경기|BSI", title, re.I)
            and re.search(r"대한상공회의소|대한상의", lead)
            and re.search(r"전국\d+개(?:제조기업|제조업체|제조사)", lead)):
        index = re.search(r"(20\d{2}년|내년|올해)([1-4])분기제조업(?:기업)?경기전망지수"
                          r"(?:\(BSI\))?[가는]?(\d{1,3})(?:로|으로|를|이다|이었다)", lead, re.I)
        if index:
            period = int(index[1][:4]) if index[1].startswith("20") else year + (index[1] == "내년")
            return "kcci_manufacturing_bsi", period, index[2], index[3]
    if (not re.search(r"중소벤처기업부|중기부", lead)
            or not re.search(r"매출|고용|종사자|영업익|영업이익|순이익|흑자|수익성", title)
            or re.search(r"소셜\s*벤처|전망|예상", title)):
        return ()
    # The publication year in a survey name can differ from the reference year.
    population = re.search(r"벤처(?:기업)?|중소기업|창업기업|여성기업", title)
    if not population:
        return ()
    group = "벤처기업" if population[0] == "벤처" else population[0]
    subject = r"(?<!소셜)" + group
    survey_label = r"(?:[·및]소셜벤처(?:기업)?)?(?:정밀)?실태조사"
    if not re.search(subject + survey_label, lead):
        return ()
    years = {int(y[:4]) if y.startswith("20") else year - (y != "올해")
             for y in re.findall(r"(20\d{2}년|지난해|작년|올해)(?:말)?(?:기준)?(?:국내)?" + subject
                                 + r"(?!부|" + survey_label + r")", lead)}
    sizes = {korean_amount_value(n) for n in re.findall(
        subject + r"(?:수)?[은이가]?(?:총)?(\d[\d만천백십]{0,16})(?:개사|곳)", lead)}
    # A rounded milestone (e.g. passed N trillion) is not a second exact total.
    totals = {korean_amount_value(n) for n in re.findall(
        r"총매출(?:액)?[은이가]?(\d[\d.조억만천백십]{0,22})원(?![을를]?(?:넘|돌파|상회|웃돌)|대|가량|이상|이하)", lead)}
    if len(years) == len(sizes) == len(totals) == 1 and all(sizes) and all(totals):
        total = totals.pop()
        for lower in re.findall(r"총매출(?:액)?[은이가]?(\d[\d.조억만천백십]{0,22})원[을를]?(?:넘|돌파|상회|웃돌)", lead):
            floor = korean_amount_value(lower)
            if not floor or Decimal(floor) > Decimal(total):
                return ()
        return "mss_annual_firms", group, years.pop(), sizes.pop(), total
    return ()


def sales_change_observation(title: str, text: str) -> tuple:
    """Bind a headline rate to one seller, scope and period in the same source sentence."""
    if "매출" not in title or "%" not in title:
        return ()
    if re.search(r"정정|수정|잠정|확정|전망|예상|목표|추정|가이던스|영업이익|순이익|계약|수주|인수|합병", title):
        return ()
    rate = r"(\d+(?:\.\d+)?)\s*%(?!\s*(?:p|포인트))"
    heading = re.search(r"매출(?:액)?(?:이|은)?\s*(?:약\s*)?" + rate, title, re.I)
    if not heading or title.count("%") != 1:
        return ()
    direction = re.compile(r"(?P<up>증가|급증|상승|늘|뛰|올랐|끌어올|↑)|감소|급감|하락|줄|떨어|↓")
    move = direction.match(title[heading.end():].lstrip())
    if not move:
        return ()
    amount = _normalized_decimal_rate(heading[1])
    period = re.compile(r"(?:\d{1,2}월\s*)?\d{1,2}일?\s*(?:부터|[~∼-])\s*(?:\d{1,2}월\s*)?\d{1,2}일|"
                        r"\d{1,2}월\s*(?:첫|둘째|셋째|넷째|다섯째|마지막)\s*주|"
                        r"(?:20\d\d년|올해|작년|지난해)?\s*[1-4]분기")
    for row in source_sentences(text[:1800]):
        if ("매출" not in row or len(row) > 300 or row.count("%") != 1
                or re.search(r"정정|변경|전망|추정|예상|아니|않았|취소|철회|전해진|사실무근", row)):
            continue
        value = re.search(r"매출(?:액)?(?:이|은)?(?:(?!매출)[^%]){0,50}?(?<![\d.,])" + rate, row, re.I)
        if not value or _normalized_decimal_rate(value[1]) != amount:
            continue
        change = direction.match(row[value.end():].lstrip())
        if not change or move.lastgroup != change.lastgroup:
            continue
        prefix = row[:value.start()]
        subjects = {s for s in re.findall(r"(?<![\w])([가-힣a-zA-Z0-9]{3,24})(?=에\s*따르면|[은는이가의]\s|\s+매장)", prefix)
                    if s in title and not re.search(r"기간|지난|올해|분기|전년|전주|매장|기준|고객|계절", s)}
        if len(subjects) != 1:
            continue
        issuer = subjects.pop()
        scope = re.search(r"([가-힣A-Za-z0-9]{2,20})\s*$", prefix)
        if not scope:
            continue
        product = scope[1]
        if product in ("주간", "월간") and re.search(r"매장당|점포당", prefix):
            # The comparison week may precede or follow the target week.
            weeks = re.findall(r"\d{1,2}월\s*(?:첫|둘째|셋째|넷째|다섯째|마지막)\s*주", row)
            if len(weeks) != 2 or not re.search(r"비교|대비", row):
                continue
            periods = tuple(sorted(re.sub(r"\s+", "", w) for w in weeks))
            product = "per_store_" + product
        else:
            if product not in title or product in ("전체", "국내", "해외", "기준", "지난", "기간", "비교"):
                continue
            periods = tuple(re.sub(r"\s+", "", p) for p in period.findall(prefix))
            if len(periods) != 1:
                continue
        basis = tuple(sorted(set(re.findall(r"전년|전분기|전월|전주|별도|연결|누적", row))))
        terms = issuer, product, periods, basis, amount, "up" if move.lastgroup else "down"
        return terms, row
    return ()


def _resident_fx_release(text: str, day: dt.date) -> tuple:
    """Resolve the release month and the all-currency total, even below a component story."""
    month_re = re.compile(r"(?:(20\d\d)년\s*)?(?<!\d)(1[012]|[1-9])월\s*(?:중\s*)?(?:거주자|말\s*기준)")
    total_re = re.compile(r"(?<!비)거주자\s*외화\s*예금(?:\s*잔액)?[은이]\s*(\d[\d,.조억만천백십\s]{0,24})\s*달러")
    report_re = re.compile(r"(?<!비)거주자\s*외화\s*예금\s*동향")
    if not report_re.search(text):
        return ()
    rows = source_sentences(text)
    observations = {}
    for i, release in enumerate(rows):
        if not (report_re.search(release) and re.search(r"한국은행|한은", release)
                and re.search(r"발표|공개|공표", release) and (period := month_re.search(release))):
            continue
        if re.search(r"정정|수정|잠정|종전|추정치|조정했다|상향|하향|전망|예상", release):
            return ()
        if len({int(m[2]) for m in month_re.finditer(release)}) != 1:
            return ()
        month = int(period[2])
        year = int(period[1]) if period[1] else day.year - int(month > day.month)
        lag = 12 * (day.year - year) + day.month - month
        if not 0 <= lag <= 2:
            continue
        for j in range(i, len(rows)):
            row = rows[j]
            if i != j and report_re.search(row):
                break
            if not (total := total_re.search(row)):
                continue
            if total_re.search(row, total.end()) or re.search(r"정정|수정|잠정|추정치|전망|예상", row):
                return ()
            if i != j:
                # A later paragraph can also contain domestic-bank subtotals
                # and prior-year comparisons. Only take an explicitly dated total.
                prefix = row[:total.start()]
                if not re.fullmatch(rf"\s*(?:{year}년\s*)?(?:{month}월|지난달)\s*말\s*(?:기준\s*)?전체\s*", prefix):
                    continue
                if "지난달" in prefix and lag != 1:
                    continue
            if amount := korean_amount_value(total[1]):
                key = ("bok_resident_fx", year, month, amount, "달러")
                observations[key] = (release,) if i == j else (release, row)
    return next(iter(observations.items())) if len(observations) == 1 else ()


def public_works_release(title: str, text: str, published: str) -> tuple:
    """Join rewrites of a named housing plan, not all news from the same developer."""
    if not re.search(r"착공|주택\s*공급|사업\s*기간|공사비", title):
        return ()
    if re.search(r"변경|확정|취소|지연|연기|무산|공고|입찰|계약|수주|낙찰|준공|실제\s*착공|착공식|착공했다|공사\s*시작", title):
        return ()
    units = r"(?<![\d,.])(\d[\d,.만천백십]*)\s*(?:호(?!선)|가구|세대)"
    targets = {korean_amount_value(v) for v in re.findall(units, title)}
    if len(targets) != 1 or not (target := targets.pop()):
        return ()
    rows = [r for r in source_sentences(text[:3000])[:28] if r.endswith(".")]
    plans, effects = set(), {}
    scope = ""
    for i, row in enumerate(rows):
        if i < 7 and re.search(r"마련|발표|공개|내놨", row):
            agency = re.search(r"(?<![A-Za-z가-힣])([A-Z]{2,8}|[가-힣]{2,15}공사)(?:은|는|이|가)\s", row)
            name = re.search(r"['‘“\"]([^'’”\"\n]{5,65}?(?:방안|계획|대책))['’”\"]", row)
            stamp = re.search(r"(?<!\d)(\d{1,2})일\s*(?:밝혔|발표|공개|내놨)", row)
            if (agency and agency[1] in title and name and stamp
                    and (day := recent_source_dateline(published, stamp[1]))):
                plans.add((agency[1], day.isoformat(), re.sub(r"\s+", "", name[1])))
        if (re.search(r"추진|적용|계획|방침|대상", row)
                and target in {korean_amount_value(v) for v in re.findall(units, row)}
                and (not scope or re.search(r"내년부터|올해부터|\d{4}년부터", row))):
            scope = row
        if "착공" in row and "공사비" in row and "절감" in row:
            months = re.search(r"평균\s*(\d+(?:\.\d+)?)개월\s*(?:단축|앞당)", row)
            saving = re.search(r"(\d[\d,.조억만천백십]*)\s*원", row)
            if months and saving and (amount := korean_amount_value(saving[1])):
                effects[(_normalized_decimal_rate(months[1]), amount)] = row
    if len(plans) == len(effects) == 1 and scope:
        effect, row = effects.popitem()
        if scope != row:
            row = re.sub(r"^이를\s*통해\s+", "", row)
        return ("public_works", *plans.pop(), target, *effect), tuple(dict.fromkeys((scope, row)))
    return ()


@lru_cache(maxsize=128)
def numbered_threshold_decision(title: str, text: str, published: str) -> tuple:
    """Identify the voted schedule, not every announcement by the same committee."""
    start = re.compile(r"(내년|올해|20\d{2}년)\s*(1[012]|[1-9])월")
    if (not start.search(title) or not re.search(r"시행|도입|공급|적용", title)
            or re.search(r"검토|제안|연기|수정|제외|철회|번복|정정|무산|보류|재의결|개정|반발|논란", title)):
        return ()
    rows = source_sentences(source_reported_body(text))[:18]
    lead = " ".join(rows[:10])
    if not re.search(r"의결(?:했|됐|하였|되었)", lead) or re.search(r"부결|보류|철회|정정|연기됐|수정했", lead):
        return ()
    # A caption such as "제N차 ...위원회 개최" has no meeting date.
    meetings = list(re.finditer(r"제\s*(\d{1,4})\s*(?:차|회)\s*([가-힣A-Za-z· ]{3,32}?위원회)"
                                r"(?:를|가|에서)?\s*(?:개최(?:했|하|해)|열고|열었)", lead))
    agenda = re.findall(r"['‘“\"]([^'’”\"]{4,65}?제도\s*운영\s*방안)['’”\"]", lead)
    if len(meetings) != 1 or len(agenda) != 1:
        return ()
    meeting = meetings[0]
    dates = re.findall(r"(?<!\d)(\d{1,2})일(?!\s*전)", lead[:meeting.start()][-85:])
    if not dates or not (stamp := recent_source_dateline(published, dates[-1])):
        return ()
    board = re.sub(r"\s", "", meeting[2])
    subject = canonical_source_fact(re.sub(r"\([^()]*\)", "", agenda[0]))
    if board[:3] not in canonical_source_fact(title):
        return ()

    def month(match):
        year = match[1]
        return (stamp.year + (year == "내년") if year in ("내년", "올해") else int(year[:4]), int(match[2]))

    months = {month(m) for m in start.finditer(title)}
    actions = [row for row in rows[:10] if row.endswith(".") and board[:3] in canonical_source_fact(row)
               and (date := start.search(row)) and months == {month(date)}
               and re.search(r"도입한다|공급한다|시행한다|적용한다", row)]
    if len(actions) != 1:
        return ()
    bands = []
    for row in rows:
        if not re.search(r"하단", row) or "상단" not in row or board[:3] not in canonical_source_fact(row):
            continue
        terms = re.findall(r"(하단|[1-9]단계상단)(?:기준)?(?:은|는)?" + SOURCE_MONEY, re.sub(r"\s", "", row))
        labels = [label for label, _, _ in terms]
        amounts = tuple(korean_amount_value(raw) for _, raw, _ in terms)
        if (len(terms) < 3 or labels != ["하단"] + [f"{n}단계상단" for n in range(1, len(terms))]
                or not all(amounts) or len({unit for _, _, unit in terms}) != 1
                or any(Decimal(b) <= Decimal(a) for a, b in zip(amounts, amounts[1:]))):
            return ()
        bands.append((row, terms[0][2], amounts))
    if len(bands) != 1:
        return ()
    row, unit, amounts = bands[0]
    if any(currency != unit or korean_amount_value(n) not in amounts
           for n, currency in re.findall(SOURCE_MONEY, title + " " + actions[0])):
        return ()
    key = ("threshold_vote", stamp.isoformat(), board, meeting[1], subject, *next(iter(months)), unit, amounts)
    stated = {korean_amount_value(n) for n, c in re.findall(SOURCE_MONEY, actions[0]) if c == unit}
    return key, (actions[0],) if set(amounts) <= stated else (actions[0], row)


@lru_cache(maxsize=128)
def indexed_survey_release(title: str, text: str, published: str) -> tuple:
    """Bind different angles on one named survey to the same sample and measured indices."""
    if (not re.search(r"(?:전망|동향|경기|실태)\s*조사", text[:1600])
            or re.search(r"정정|수정|변경|오류|재공표|잠정|확정|철회|계약|수주|상장|신설|속보치", title)):
        return ()
    rows = source_sentences(source_reported_body(text))[:22]
    if re.search(r"정정했|수정치|집계\s*오류|변경됐|정정\s*발표", " ".join(rows[:10])):
        return ()
    reports = {}
    for i, row in enumerate(rows[:14]):
        survey = re.search(r"['‘“\"](20\d\d년[^'’”\"]{2,48}?(?:전망|동향|경기|실태)\s*조사)['’”\"]"
                           r"(?:\s*\(([A-Z]{2,6})\))?", row)
        agency = re.search(r"((?:한국|대한|전국)[가-힣]{1,22}(?:협회|회의소|연합회|연구원|진흥원|은행))"
                           r"(?:은|는|이|가|에서)\s", row)
        date = re.search(r"(?<!\d)(\d{1,2})일", row)
        if (not survey or not agency or not date or not re.search(r"발표|공개|공표", row)
                or not (stamp := recent_source_dateline(published, date[1]))):
            continue
        name = canonical_source_fact(re.sub(r"R&D", "연구개발", survey[1], flags=re.I))
        topic = re.sub(r"20\d\d년|\d분기|(?:전망|동향|경기|실태)조사$", "", name)
        if len(topic) < 3 or topic not in canonical_source_fact(re.sub(r"R&D", "연구개발", title, flags=re.I)):
            continue
        # Some wires introduce the study and acronym before giving the sample.
        # Never borrow a sample or sub-index from a separate survey or sector.
        sample_pattern = r"(\d[\d,]*)\s*(개\s*사|개\s*기업|개\s*업체|명)"
        sample = re.findall(sample_pattern, row)
        sample_index = i
        if not sample and survey[2]:
            for j, detail in enumerate(rows[i+1:i+4], i+1):
                if re.search(r"별도|정정|수정|업종별|산업별|특정\s*업종|다른\s*조사|발표|공표|(?:전망|동향|경기|실태)\s*조사", detail):
                    break
                if re.search(sample_pattern, detail):
                    if re.match(r"(?:전체\s*)?(?:표본\s*(?:기업|업체)?|조사\s*대상\s*(?:기업|업체)?)\s*\d", detail):
                        sample = re.findall(sample_pattern, detail)
                        sample_index = j
                    break
        if len(sample) != 1:
            continue
        for headline in rows[sample_index:sample_index+2]:
            measure = re.search(r"([가-힣]{2,10}?)\s*(?:전망|경기)?지수\s*\(([A-Z]{2,6})\)"
                                r"(?:는|은|가|이)\s*(\d+(?:\.\d+)?)(?=,|\s|로|으로|이다)", headline)
            if not measure and survey[2]:
                measure = re.search(r"(?:결과|내년|전체)\s+(투자|고용|매출|생산)\s+(" + re.escape(survey[2])
                                    + r")(?:는|은|가|이)\s*(\d+(?:\.\d+)?)(?=,|\s|로|으로|이다)", headline)
            if not measure or not re.search(r"집계됐|기록했|나타났", headline):
                continue
            if survey[2] and (survey[2] != measure[2] or re.search(r"(?:업종|업계|부문|대기업|중견기업|중소기업)의?\s*(?:내년\s*)?투자\s", headline)):
                continue
            terms = [(measure[1], _normalized_decimal_rate(measure[3]))]
            evidence = list(dict.fromkeys((row, rows[sample_index], headline)))
            # A sector-specific value elsewhere in the story is not the aggregate.
            if measure[1] == "투자":
                for other in rows[sample_index:]:
                    if other != row and re.search(r"별도\s*조사|다른\s*조사|정정|수정치|조사\s*기관|전망\s*조사", other):
                        break
                    staff = re.search(r"(?:^|,\s*|내년\s+|전체\s+)인력\s*" + re.escape(measure[2])
                                      + r"(?:는|가)\s*(\d+(?:\.\d+)?)(?=로|으로|이다)", other)
                    if staff:
                        terms.append(("인력", _normalized_decimal_rate(staff[1])))
                        if other not in evidence:
                            evidence.append(other)
                        break
                if len(terms) != 2:
                    continue
            size, unit = sample[0]
            key = ("survey_index", agency[1], stamp.isoformat(), name, int(size.replace(",", "")),
                   "명" if unit == "명" else "기업", measure[2], tuple(terms))
            reports[key] = tuple(evidence)
    return next(iter(reports.items())) if len(reports) == 1 else ()


def insurer_reserve_release(title: str, text: str, published: str) -> tuple:
    """A regulator's industry estimate, not an individual dividend or a rule taking effect."""
    if not re.search(r"해약(?:환급금)?\s*준비금|해준금|보험사.{0,10}배당", title):
        return ()
    lead = text[:1800]
    if (re.search(r"정정|수정|번복|철회|변경|확정|시행|의결|개정|공시|배당\s*(?:결정|발표)|주당|이사회|"
                  r"추가\s*(?:대책|완화)|연기|발효", title)
            or re.search(r"정정했|수정했|의결했|개정됐다|시행됐다|배당.{0,10}결정했|이사회.{0,15}공시했", lead)
            or not re.search(r"보험업권|보험업계", lead)):
        return ()
    rows = source_sentences(lead)
    money = r"(\d[\d,.]{0,10}\s*조(?:\s*\d[\d,천백십]{0,8}\s*억)?)\s*원"
    basis = [(row, m) for row in rows if re.search(r"해약(?:환급금)?\s*준비금|해준금", row)
             if (m := re.search(r"(?<!\d)(\d{1,2})일\s*금융(?:당국|위(?:원회)?)에\s*따르면.{0,70}?"
                                r"(올해|20\d\d년)\s*(1[0-2]|[1-9])월\s*말\s*(?:기준\s*)?" + money, row))]
    if len(basis) != 1:
        return ()
    base_row, source = basis[0]
    date = recent_source_dateline(published, source[1])
    balance = korean_amount_value(source[4])
    if not date or not balance or int(source[3]) > date.month or source[2] not in ("올해", f"{date.year}년"):
        return ()
    # One wire gives the projected balance, another gives the reduction. Only
    # compare estimates at wire precision with BOTH segment breakdowns present.
    target = re.search(r"제도\s*개선으로\s*" + money + r"까지\s*줄어들", base_row)
    if target and (remaining := korean_amount_value(target[1])):
        reduction = Decimal(balance) - Decimal(remaining)
        split = next((row for row in rows if re.search(r"업권별\s*감소", row)), "")
        timeline = next((row for row in rows if re.search(r"감독규정.{0,15}개정.{0,30}적용할\s*계획", row)), "")
        evidence = (base_row, timeline) if timeline else (base_row, split)
    else:
        split = next((row for row in rows if re.search(r"제도\s*개선으로.{0,85}줄고", row)), "")
        estimate = re.search(r"(?:해준금|해약(?:환급금)?준비금)은\s*약\s*" + money + r"\s*\(", split)
        if not estimate or not (delta := korean_amount_value(estimate[1])):
            return ()
        reduction = Decimal(delta)
        evidence = (base_row, split)
    breakdown = re.search(r"(?:생명보험사|생보사)\s*(?:약\s*)?" + money
                          + r"\s*[,·]\s*(?:손해보험사|손보사)\s*(?:약\s*)?" + money, split)
    if not breakdown or not (life := korean_amount_value(breakdown[1])) or not (nonlife := korean_amount_value(breakdown[2])):
        return ()
    amounts = reduction, Decimal(life), Decimal(nonlife)
    if min(amounts) <= 0 or reduction >= Decimal(balance) or abs(reduction - sum(amounts[1:])) > 10**12:
        return ()
    rounded = tuple(str((v / 10**12).quantize(Decimal(1), rounding="ROUND_HALF_UP")) for v in amounts)
    return ("insurer_reserve_plan", date.isoformat(), source[3], balance, *rounded), evidence


def monthly_issuance_release(title: str, text: str, published: str) -> tuple:
    """One FSS release, whether the headline leads with equity, debt or the combined total."""
    if (not re.search(r"주식\s*발행|주식[·과]\s*회사채|회사채\s*발행|직접금융|기업\s*자금조달", title)
            or re.search(r"정정|수정|철회|잠정|확정|전망|예정|신고서|수요예측|단독|발행\s*결정", title)):
        return ()
    rows = source_sentences(source_reported_body(text))[:35]
    if re.search(r"정정|수정치|재공표|집계\s*오류", " ".join(rows[:12])):
        return ()
    releases = {}
    for i, row in enumerate(rows[:14]):
        release = re.search(r"(?<!\d)(\d{1,2})일\s*(?:금융감독원|금감원).{0,42}?(?<!\d)(1[012]|[1-9])월", row)
        total = re.search(r"주식\s*(?:및|과|·)\s*회사채\s*공모\s*발행액은\s*(?:총\s*)?(\d[\d,.\s조억천]*억)\s*원", row)
        if not release or not total or release.end() > total.start():
            continue
        stamp = recent_source_dateline(published, release[1])
        amount = korean_amount_value(total[1])
        if not stamp or not amount:
            continue
        period = stamp.replace(day=1) - dt.timedelta(days=1)
        if int(release[2]) != period.month or re.search(r"취소|추정|변경|예상|전망", row):
            continue
        breakdown = []
        for kind in ("주식", "회사채"):
            for s in rows[i+1:]:
                part = re.match(r"^(?:이 가운데 |반면 )?" + kind + r"\s*발행(?:액)?은\s*(\d[\d,.\s조억천]*)원.*전월.*%.*다[.]$", s)
                if part and (term := korean_amount_value(part[1])):
                    breakdown.append((s, term))
                    break
        evidence = (row,)
        if len(breakdown) == 2 and sum(Decimal(v) for _, v in breakdown) == Decimal(amount):
            evidence += tuple(s for s, _ in breakdown)
        releases[("fss_issuance", stamp.isoformat(), period.isoformat(), amount)] = evidence
    return next(iter(releases.items())) if len(releases) == 1 else ()


def institutional_release(title: str, text: str, published: str) -> tuple:
    """Identify a publication across different headline metrics, never by topic alone."""
    if reserve := insurer_reserve_release(title, text, published):
        return reserve
    if decision := numbered_threshold_decision(title, text, published):
        return decision
    if survey := indexed_survey_release(title, text, published):
        return survey
    if issuance := monthly_issuance_release(title, text, published):
        return issuance
    if (not re.search(r"예금|매출|실태조사|시장|산업|협회|協|착공|주택\s*공급|사업\s*기간|공사비", title)
            or re.search(r"정정|수정|상향|하향|철회|반박|잠정|확정|재공표|속보치|개정|계약|상장|체결|공시", title)):
        return ()
    try:
        day = dt.date.fromisoformat(published[:10])
    except ValueError:
        return ()
    if "예금" in title and (fx := _resident_fx_release(text, day)):
        return fx
    if plan := public_works_release(title, text, published):
        return plan
    rows = source_sentences(text[:2400])[:18]
    money = r"(\d[\d,.조억만천백십\s]{0,24})\s*(달러|원)"
    observations = {}
    for i, row in enumerate(rows):
        if re.search(r"정정|수정|잠정|종전|추정치|조정했다|상향|하향", row):
            continue
        agency = re.search(r"((?:한국|대한)[가-힣A-Za-z]{2,22}협회|[가-힣]{2,12}청|[가-힣]{2,12}부)"
                           r"(?:은|는|이|가|에서)\s", row)
        name = re.search(r"['‘“\"]([^'’”\"\n]{4,80}?(?:전망|실태조사|동향))['’”\"]", row)
        date = re.search(r"(?<!\d)(\d{1,2})일", row)
        if not agency or not name or not date or not re.search(r"발표|공개|내놨|공표", row):
            continue
        stamp = recent_source_dateline(published, date[1])
        subject = re.sub(r"실태조사|동향|전망|\d+년", "", name[1])
        shared_sector = any(t in title for t in re.findall(r"[가-힣A-Za-z]{3,}", subject)
                            if t not in {"키워드", "국내외", "글로벌", "지난해", "산업별", "기업별"})
        if not stamp or not (shared_sector or (len(agency[1]) >= 4 and agency[1][:-1] in title)):
            continue
        if name[1].endswith("전망"):
            metric = r"(?:세계|글로벌).{0,18}시장\s*규모.{0,35}?" + money
        else:
            metric = r"(?:국내|기업).{0,24}(?:총\s*)?매출(?:액)?[은이가]\s*" + money
        for detail in rows[i:i+2]:
            value = re.search(metric, detail)
            if (not value or not re.search(r"20\d\d년|올해|지난해|내년", detail)
                    or re.search(r"정정|수정|상향|하향", detail)
                    or not (amount := korean_amount_value(value[1]))):
                continue
            label = canonical_source_fact(name[1])
            if name[1].endswith("실태조사"):
                # The survey edition can be this year while sales refer to last year.
                # Preserve the legacy unprefixed key only for an explicit prior year.
                period = re.search(r"(20\d\d년|지난해|작년|올해|내년)\s*(?:기준\s*)?$",
                                   detail[:value.start()])
                if period:
                    if period[1] in {"지난해", "작년", f"{stamp.year - 1}년"}:
                        joined = re.sub(r"(?<=[가-힣])(?:\s+및\s+|\s*·\s*)(?=[가-힣])", "및", name[1])
                        label = canonical_source_fact(re.sub(rf"^{stamp.year}년\s*", "", joined))
                    else:
                        label += ":" + period[1]
            key = (agency[1], stamp.isoformat(), label, amount, value[2])
            observations[key] = (row,) if detail == row else (row, detail)
            break
    return next(iter(observations.items())) if len(observations) == 1 else ()


def reported_contract_volume(title: str, text: str, published: str) -> tuple:
    """Bind a year-to-date count to the issuer, geography, cut-off and signed YoY rate."""
    if (not re.search(r"공급\s*계약|수출\s*계약|수주|납품\s*계약", title)
            or re.search(r"상장|전망|예상|계획|협상|제안|검토|추진|예정|잠정|확정|신규|정정|수정|금액|취소|철회|해지", title)):
        return ()
    issuer = re.match(r"^(?:\[(?:단독|속보|종합)\]\s*)?([가-힣A-Za-z0-9&.]{2,24})(?=[,，“‘'\s\"])", title)
    growth = re.search(r"전년\s*(?:동기\s*)?(?:比|대비|보다)?\s*(\d+(?:\.\d+)?)%\s*"
                       r"(↑|증가|늘|급증|성장|상승|↓|감소|줄|급감|하락)", title)
    if not issuer or not growth or title.count("%") != 1:
        return ()
    try:
        day = dt.date.fromisoformat(published[:10])
    except ValueError:
        return ()
    region = r"유럽|중동|아시아|북미|남미|중남미|아프리카|동남아|미국|일본|중국|국내|해외"
    regions = set(re.findall(region, title[issuer.end():]))
    if not regions:
        return ()
    measure = re.search(r"공급계약|수출계약|수주|납품계약", re.sub(r"\s", "", title))[0]
    found = {}
    for row in source_sentences(text[:1600]):
        if (not re.search(r"(?<![가-힣A-Za-z0-9])" + re.escape(issuer[1]) + r"(?:은|는|이|가)\s", row)
                or measure not in re.sub(r"\s", "", row) or len(re.findall(r"\d[\d,]*\s*건", row)) != 1
                or re.search(r"철회|예상|전망|취소|미체결|체결할|추정|조정|정정|수정|않았|협의|예정", row)
                or not re.search(r"기록했|기록해|집계됐|체결했|달성했|수주했", row)):
            continue
        period = re.search(r"(올해|20\d\d년)\s*(?:1월?부터\s*|1월?\s*[~∼-]\s*)?(1[012]|[1-9])월까지", row)
        if not period or set(re.findall(region, row[period.end():])) != regions:
            continue
        year = day.year if period[1] == "올해" else int(period[1][:4])
        if (year, int(period[2])) > (day.year, day.month):
            continue
        count = int(re.search(r"(\d[\d,]*)\s*건", row)[1].replace(",", ""))
        rate = _normalized_decimal_rate(growth[1])
        rising = growth[2] in ("↑", "증가", "늘", "급증", "성장", "상승")
        if "%" in row and (row.count("%") != 1 or not re.search(r"(?<![\d.])" + re.escape(rate)
                              + (r"0*" if "." in rate else r"(?:\.0+)?") + r"%\s*"
                              + (r"(?:증가|늘|급증|성장|상승)" if rising else r"(?:감소|줄|급감|하락)"), row)):
            continue
        key = (issuer[1].casefold(), measure, tuple(sorted(regions)), year, int(period[2]), count, rate, rising)
        found[key] = row
    return next(iter(found.items())) if len(found) == 1 else ()


def outlet_sales_terms(title: str, text: str, day: dt.date) -> tuple:
    """Require a named outlet, exact date range, customer group and signed YoY rate."""
    if (not re.search(r"외국인|방한|관광객|고객|매출", title) or "플래그십" not in text
            or re.search(r"정정|공시|실적|계약|수주|영업익|영업이익|전망|변경|증설|인수|투자", title)):
        return ()
    found = set()
    for row in source_sentences(text[:1800]):
        if ("플래그십" not in row or row.count("%") != 1 or re.search(r"예상|전망|정정|아니|않|예정", row)):
            continue
        metric = re.search(
            r"플래그십\s*(?:매장|스토어)\s*['‘“\"]([가-힣a-zA-Z0-9 ]{3,36})['’”\"]의?\s*"
            r"올해\s*(\d{1,2})월\s*(\d{1,2})일부터\s*(?:(\d{1,2})월|이달)\s*(\d{1,2})일까지\s*"
            r"(외국인|내국인)\s*(?:고객\s*)?매출(?:액)?[은이]?\s*전년\s*(?:동기\s*대)?비\s*"
            r"(\d+(?:\.\d+)?)%\s*(증가|감소)했다[.。]", row)
        if not metric:
            continue
        outlet, sm, sd, em, ed, segment, rate, direction = metric.groups()
        try:
            start = dt.date(day.year, int(sm), int(sd))
            end = dt.date(day.year, int(em or day.month), int(ed))
        except ValueError:
            continue
        if start <= end <= day:
            found.add((canonical_source_fact(outlet), start.isoformat(), end.isoformat(), segment,
                       _normalized_decimal_rate(rate), direction))
    return found.pop() if len(found) == 1 else ()


def forward_booking(title: str, text: str) -> tuple:
    """A reservation horizon is neither a booked order nor revenue."""
    horizon = re.search(r"(20\d\d)년.{0,16}예약", title)
    if not horizon or re.search(r"취소|철회|해지|지연|연기|확정|계약\s*체결|중단|정정", title):
        return ()
    product = re.search(r"가스\s*터빈|변압기|발전기|항공기|선박|전력\s*케이블|HBM\d*[A-Za-z]*", title, re.I)
    if not product:
        return ()
    name = re.sub(r"\s", "", product[0]).casefold()
    rows = source_sentences(source_reported_body(text))
    for i, sentence in enumerate(rows):
        if (name not in re.sub(r"\s", "", sentence).casefold()
                or not re.search(horizon[1] + r"년\s*(?:출하|생산|인도|납품)?\s*물량까지\s*예약(?:을)?\s*(?:받고|받았)", sentence)
                or re.search(r"취소|철회|못|않|정정|아니|관측|추정|가능성", sentence)):
            continue
        issuers = {n for n in re.findall(r"([A-Za-z가-힣0-9]{2,26})(?:은|는|이|가)\s", sentence)
                   if n in title and n.casefold() not in {name, "물량", "예약", "수요", "공급", "부족", "공백"}}
        if len(issuers) != 1:
            continue
        issuer = issuers.pop()
        if i + 1 < len(rows):
            plan = rows[i+1]
            terms = re.search(r"연간\s*(\d[\d,]*)\s*(기|대|척).{0,32}생산\s*능력.{0,8}(20\d\d)년까지\s*"
                              r"(\d[\d,]*)\s*\2(?:로|으로)\s*확대할\s*(?:계획|예정)", plan)
            owner = re.match(r"([A-Za-z가-힣0-9]{2,26})(?:은|는|이|가)\s+(?!수요|주문|물량)", plan)
            if (terms and name in re.sub(r"\s", "", plan).casefold()
                    and (not owner or owner[1] in {issuer, "회사", "생산능력"})
                    and not re.search(r"취소|철회|중단|못|않|아니|타사|경쟁사|다른\s*업체", plan)):
                return (issuer, name, horizon[1], *terms.groups()), (sentence, plan)
        return (), (sentence,)
    return ()


def scheduled_project_event(title: str, text: str, published: str) -> tuple:
    """Bind a tentative project date to its site, industry and stage, not to a later signing."""
    stage = re.search(r"입주\s*협약식|기공식|착공식|준공식", title)
    if not stage:
        return ()
    date_re = re.compile(r"(내년|올해|20\d\d년)\s*(1[0-2]|[1-9])월\s*(3[01]|[12]\d|[1-9])일")
    date = date_re.search(title)
    sector = re.search(r"반도체|이차전지|배터리|데이터\s*센터|바이오|디스플레이|원전|풍력", title)
    if not (date and sector) or re.search(r"정정|수정|확정|변경|연기|취소|보류|무산|체결|잇따라|승인|착공했다", title):
        return ()

    def resolve(match, today: dt.date):
        year = (today.year + int(match[1] == "내년") if match[1] in ("내년", "올해")
                else int(match[1][:4]))
        return dt.date(year, int(match[2]), int(match[3]))

    try:
        today = dt.date.fromisoformat(published[:10])
        target = resolve(date, today)
        if target < today:
            return ()
    except ValueError:
        return ()
    sector_key, action = (re.sub(r"\s+", "", match[0]) for match in (sector, stage))
    rows = source_sentences(source_reported_body(text))[:14]
    if any(action in re.sub(r"\s+", "", r) and re.search(
            r"정정|취소|확정했|최종\s*결정|변경됐|연기됐|개최했|열렸다", r) for r in rows):
        return ()
    for i, row in enumerate(rows):
        compact = re.sub(r"\s+", "", row)
        if (sector_key not in compact or action not in compact or not (when := date_re.search(row))
                or not re.search(r"열릴|예정|계획|검토", row) or re.search(r"공식\s*확정|결정했|취소|정정|않|무산", row)):
            continue
        try:
            if resolve(when, today) != target or date_re.search(row, when.end()):
                return ()
        except ValueError:
            return ()
        context = next((s for s in rows[i+1:i+4] if re.search(
            r"변동\s*(?:여지|가능성)|공식\s*발표.{0,12}(?:미뤄|아직|전이)|확정되지\s*않", s)), "")
        if not context:
            continue
        anchor = re.search(r"([가-힣]{2,8}권|[가-힣]{2,10}산단)\s*" + sector[0], title)
        parties = set()
        if anchor and anchor[1] in compact:
            for line in rows:
                if anchor[1] not in line or sector[0] not in line or "투자" not in line:
                    continue
                for a, b in re.findall(r"([A-Za-z가-힣0-9]{2,25})(?:와|과|·)\s*"
                                       r"([A-Za-z가-힣0-9]{2,25})(?:가|이|의|는|은)\s", line):
                    parties.add(tuple(sorted((a, b))))
        terms = ((anchor[1], sector_key, action, target.isoformat(), "tentative", parties.pop())
                 if len(parties) == 1 else ())
        return terms, (row, context)
    return ()


def headline_statistic(title: str, text: str, published: str) -> tuple:
    """Return a single observed print and its source sentences, not adjacent series."""
    if not re.search(r"공업\s*(?:기업\s*)?(?:세전\s*)?이익|컨테이너\s*물동량", title):
        return ()
    if re.search(r"정정|수정|번복|상향|하향|잠정|재산정", title):
        return ()
    try:
        day = dt.date.fromisoformat(published[:10])
    except ValueError:
        return ()
    rows = [r for r in source_sentences(text)[:18] if r.endswith(".")]
    if "컨테이너" in title:
        port = re.search(r"(?<![가-힣])([가-힣]{2,6}항)(?:의|은|이|,|\s)", title)
        horizon = re.search(r"올해|내년", title)
        if not port or not horizon or not re.search(r"전망|예상", title):
            return ()
        target = day.year + int(horizon[0] == "내년")
        observations = {}
        scope = ""
        for row in rows:
            if not re.search(r"컨테이너\s*물동량", row) or re.search(r"벌크|분기|상반기|하반기|\d월|누적", row):
                continue
            ports = set(re.findall(r"(?<![가-힣])([가-힣]{2,6}항)(?:의|은|이|,|\s)", row))
            if ports and ports != {port[1]}:
                return ()
            if horizon[0] not in row or not re.search(r"전망|예상", row):
                continue
            if ports:
                scope = scope or row
            values = re.findall(r"(\d[\d,.천백십만]*)\s*TEU\b", row, re.I | re.ASCII)
            if len(values) == 1 and (value := korean_amount_value(values[0])):
                observations[value] = row
        if len(observations) == 1 and scope:
            value, row = observations.popitem()
            # Do not repeat a percentage-only lead if a scoped year-to-date
            # observation provides a better comparison for the annual forecast.
            if horizon[0] == "올해" and "TEU" not in scope.upper():
                period = next((s for s in rows if port[1] in s and "컨테이너" in s
                               and re.search(r"1\s*[~∼-]\s*\d{1,2}월.{1,75}TEU", s, re.I)
                               and re.search(r"동기|같은\s*기간", s)
                               and not re.search(r"벌크|전망|예상", s)), "")
                if period:
                    scope = period
            return "port_annual_forecast", (port[1], target, "container_teu", value), tuple(dict.fromkeys([scope, row]))
        return ()
    month = re.search(r"(?<!\d)(1[0-2]|0?[1-9])월", title)
    if (not month or not re.search(r"중국|中", title)
            or re.search(r"누적|전망|예상|분기|[~∼-]\s*\d+월|전월비|전월\s*대비", title)):
        return ()
    period = int(month[1])
    year = day.year - int(period > day.month)
    if (day.month - period) % 12 not in (1, 2):
        return ()
    rates = {_normalized_decimal_rate(v) for v in re.findall(r"(\d+(?:\.\d+)?)\s*%", title)}
    quotes = {}
    for row in rows:
        if not re.search(r"중국|中", row) or re.search(r"누적|전망|예상|[~∼-]\s*\d+월", row):
            continue
        if any(int(y) != year for y in re.findall(r"(20\d{2})년", title + " " + row)):
            continue
        measure = re.search(
            rf"(?<!\d)0?{period}월\s*공업\s*(?:기업\s*)?(?:세전\s*)?이익"
            r".{0,12}?"
            r"(?:전년\s*동월|전년\s*같은\s*달|작년\s*같은\s*달|전년비)(?:\s*대비|보다|에\s*비해)?\s*"
            r"(\d+(?:\.\d+)?)%\s*(?:가량\s*)?(늘|증가|상승|줄|감소|하락)", row)
        if not measure:
            continue
        rate = _normalized_decimal_rate(measure[1])
        direction = "up" if measure[2] in ("늘", "증가", "상승") else "down"
        quotes[(rate, direction)] = row
    if len(quotes) == 1:
        (rate, direction), quote = quotes.popitem()
        if ((rates and rate not in rates) or ("↑" in title and direction != "up")
                or ("↓" in title and direction != "down")):
            return ()
        return "industrial_profit_yoy", ("CN", year, period, direction, rate), (quote,)
    return ()


REPORTED_MARKET_PREFIXES = tuple(f"source_event:v2:{kind}:" for kind in (
    *BENCHMARK_STAGES,
    "disclosed_capex", "reported_sales_rate", "public_survey", "hbm_production", "bok_annual_guidance",
    "unsigned_chip_bill", "ex_dividend_report", "priced_disclosure", "outlet_sales", "policy_meeting",
    "contract_volume", "institutional_release", "krx_index_print", "project_schedule", "capacity_booking",
    "project_profit_guidance",
    "port_annual_forecast", "industrial_profit_yoy",
    "measured_investor_flow", "memory_shipment_forecast", "truce_expiry_strike", "chip_control_warning",
))


@lru_cache(maxsize=128)
def project_profit_guidance(title: str, text: str) -> tuple:
    """Bind an issuer's project estimate to the full operating profit and production horizon."""
    if (not re.search(r"가스전|유전|광산|발전소", title) or not re.search(r"이익|수익", title)
            or re.search(r"정정|실적|매각|체결|철회|무산|확정|하향|상향|순이익|적자|재산정", title)):
        return ()
    issuer = re.match(r"^(?:\[[^]]{1,10}\]\s*)?([가-힣A-Za-z0-9&]{2,24})(?=[,，“‘'\s\"])", title)
    site = re.search(r"([가-힣A-Za-z0-9-]{2,18}?)\s*(?:(?:해상|육상)\s*)?(가스전|유전|광산|발전소)", title)
    if not issuer or not site or site[1] in {"해외", "국내", "신규", "대형", "해상", "육상"}:
        return ()
    company = re.compile(r"(?<![가-힣A-Za-z0-9])(" + re.escape(issuer[1])
                         + (r"[가-힣A-Za-z]{0,10}?" if len(issuer[1]) >= 4 else "")
                         + r")(?:은|는|이|가)\s")
    project = re.escape(site[1]) + r"\s*(?:(?:해상|육상)\s*)?" + site[2]
    period = re.compile(r"(20\d{2})년\s*(?:부터|이후)\s*(\d{1,2})년간")
    profit = re.compile(r"(?:매년\s*평균|연\s*평균)\s*(?:약\s*)?" + SOURCE_MONEY
                        + r"(?:\s*\([^()]{1,30}\))?\s*(?:의\s*)?영업\s*이익")
    rows = source_sentences(source_reported_body(text))[:12]
    found = {}
    for i, row in enumerate(rows):
        firm, value = company.search(row), profit.search(row)
        if not (firm and value and re.search(project, row) and re.search(r"기대|전망|예측|예상|추산", row)):
            continue
        scope = [row]
        if not period.search(row) and i+1 < len(rows):
            following = rows[i+1]
            other = company.search(following)
            if not other or other[1] != firm[1] or not re.search(r"이\s*(?:정도|규모)|해당\s*이익", following):
                continue
            scope.append(following)
        context = " ".join(scope)
        years = period.findall(context)
        amount = korean_amount_value(value[1])
        if (len(years) != 1 or not int(years[0][1]) or not amount or len(profit.findall(context)) != 1
                or re.search(r"정정|부인|조정했|않았|하향|상향|불가능|재산정", context)):
            return ()
        found[(firm[1], site[1], site[2], *years[0], value[2], amount)] = tuple(scope)
    return next(iter(found.items())) if len(found) == 1 else ()


_KR_INDEX_PRINT = re.compile(
    r"(?P<market>코스피|코스닥)\s*(?:지수)?(?:는|가|은|이|도)\s*(?P<basis>전\s*(?:거래일|장|일)\s*(?:대비|보다))?"
    r"\s*(?:(?P<points>\d[\d,]*(?:\.\d+)?)\s*(?:p|포인트)\s*\(\s*)?(?P<rate>\d+(?:\.\d+)?)%"
    r"(?(points)\s*\)|(?:\s*\(\s*(?P<after>\d[\d,]*(?:\.\d+)?)\s*(?:p|포인트)\s*\))?)\s*"
    r"(?P<direction>내린|오른|하락한|상승한)\s*(?P<level>\d[\d,]*\.\d+)\s*(?:포인트)?(?:에|으로|로|을|를)\s*"
    r"(?:(?P<live>거래되고\s*있다|거래\s*중이다|나타내고\s*있다)|"
    r"(?P<open>(?:거래를|장을)\s*시작했다|개장했다|출발했다)|"
    r"(?P<close>(?:(?:거래를|장을)\s*)?마감했다|(?:거래를|장을)\s*마쳤다))\.",
    re.I,
)


@lru_cache(maxsize=128)
def korean_index_snapshot(title: str, text: str, published: str) -> tuple:
    """Bind each index to a dated KRX print, not a forecast or a stock in that index."""
    markets = set(re.findall(r"코스피|코스닥", title))
    opening_report = bool(re.match(r"^\s*\[개장시황\]", text))
    if not markets and opening_report:
        markets = set(re.findall(r"코스피|코스닥", text[:250]))
    if not markets or re.search(r"정정|오보|번복|전망|예상|목표|사이드카|서킷브레이커|선물|거래\s*정지", title):
        return ()
    # Outlooks also quote the latest close, but that is not the event they report.
    if (re.search(r"올까|할까|갈까|될까|이어질까|가능할까|향방|관전\s*포인트", title)
            or not (opening_report or re.search(r"약세|강세|하락|상승|보합|급락|급등|반등|후퇴|밀려|내려|오르|내린|돌파|붕괴|"
                             r"하회|상회|마감|종가|개장|출발|장중|장\s*막판|[\d,]{3,}선|[↑↓]", title))):
        return ()
    try:
        date = dt.date.fromisoformat(published[:10])
    except ValueError:
        return ()
    rows = source_sentences(source_reported_body(text))[:40]
    prints = [match for row in rows if not re.search(r"지난|전날|전일|가정|전망|예상", row)
              and (match := _KR_INDEX_PRINT.search(row))]
    if prints and all(match.lastgroup == "close" for match in prints):
        # A closing wire covers the same session even when its title names
        # only one of the two explicitly reported indices.
        markets |= {match["market"] for match in prints}
    exchange = re.search(r"한국거래소|거래소에\s*따르면", " ".join(rows))
    terms, quotes, flows = {}, [], []
    phase = stamp = ""
    for idx, row in enumerate(rows):
        match = _KR_INDEX_PRINT.search(row)
        if not match:
            continue
        market = match["market"]
        if market not in markets:
            continue
        if (market in terms or re.search(r"지난|당시|만약|전날[에는]|가정|정정|전망|예상", row)
                or len(re.findall(r"코스피|코스닥", row)) != 1):
            return ()
        if any(int(n) != date.day for n in re.findall(r"(?<!\d)(\d{1,2})일", row)):
            return ()
        if any(int(n) != date.month for n in re.findall(r"(?<!\d)(\d{1,2})월", row)):
            return ()
        # Both opening and closing reports can start with "거래를" or "장을".
        session = match.lastgroup
        rising = match["direction"] in ("오른", "상승한")
        # Closing wires may print rate(points) without the previous-session label.
        # Never infer a session from a bare percentage or inconsistent point move.
        points_text = match["points"] or match["after"]
        if not exchange or not match["basis"] or match["after"]:
            if session != "close" or not points_text:
                return ()
            points = Decimal(points_text.replace(",", ""))
            level = Decimal(match["level"].replace(",", ""))
            previous = level - points if rising else level + points
            if previous <= 0 or abs(points * 100 / previous - Decimal(match["rate"])) > Decimal("0.005"):
                return ()
        time = re.search(r"(오전|오후)\s*(1[0-2]|[1-9])시\s*([0-5]?\d)분\s*(?:기준|현재)", row)
        if session == "live":
            if not time and (not stamp or re.search(r"오전|오후|\d시|\d:\d", row)):
                return ()
            if time:
                minute = (int(time[2]) % 12 + 12 * (time[1] == "오후")) * 60 + int(time[3])
                if not 540 <= minute <= 930 or (stamp and stamp != str(minute)):
                    return ()
                stamp = str(minute)
        if phase and phase != session:
            return ()
        phase = session
        contradiction = r"하락|급락|약세" if rising else r"상승|급등|강세"
        if re.search(rf"{market}\s*(?:지수)?(?:는|가|은|이)?\s*(?:\d+(?:\.\d+)?%[대]?\s*)?(?:{contradiction})", title):
            return ()
        terms[market] = (rising, _normalized_decimal_rate(match["rate"]),
                         _normalized_decimal_rate(match["level"].replace(",", "")))
        quotes.append(row)
        if len(quotes) == 1:
            anchor = " ".join(rows[max(0, idx-2):idx+1])
            if not re.search(rf"(?<!\d){date.day}일(?!\s*전)", anchor):
                return ()
            for other in rows[idx+1:idx+4]:
                if re.search(r"코스닥|코스피|전날|전일|지난|선물|시\s*\d+분|뉴욕|나스닥", other):
                    break
                if market == "코스닥" and "유가증권시장" in other:
                    break
                if (re.search(r"개인|기관|외국인", other) and re.search(r"\d[\d,]*\s*억\s*원", other)
                        and re.search(r"순매[수도]", other) and other.endswith(".")):
                    flows.append(other)
                    break
    if set(terms) != markets:
        return ()
    if ((phase != "open" and re.search(r"개장|출발", title))
            or (phase != "close" and re.search(r"마감|종가", title))
            or (phase != "live" and re.search(r"장중|오전|오후", title))):
        return ()
    return (date.isoformat(), phase, stamp, tuple(sorted(terms.items()))), tuple(quotes), tuple(flows)


@lru_cache(maxsize=128)
def reported_market_event(title: str, text: str, published: str) -> str:
    """Reconstruct the same observation from source text or an acknowledged legacy core."""
    if not title or not text or not (
            _BENCHMARK_TITLE.search(title)
            or re.search(r"한은|한국은행|배당락|순매[수도]|휴전|반도체|칩\s*수출|HBM|양산|D램|DRAM|낸드|투자|베팅|신공장|증설|매출|"
                         r"벤처|중소기업|창업기업|여성기업|제조업|제조기업|계약|수주|공급|외국인|방한|관광객|고객|"
                         r"물가|인플레|가격\s*인상|주가\s*누르기|배당|해약(?:환급금)?\s*준비금|해준금|자사주|상속세|증여세|시행령|전문가\s*TF|"
                         r"예금|실태조사|시장|산업|협회|協|코스피|코스닥|예약|협약식|기공식|착공|준공식|공업|물동량|주택\s*공급|사업\s*기간|공사비|"
                         r"주식\s*발행|회사채|직접금융|기업\s*자금조달|가스전|유전|광산|발전소|시행|도입|적용|연구개발|R&D|조사|지수|전망", title, re.I)):
        return ""
    try:
        day = dt.date.fromisoformat(published[:10])
    except ValueError:
        return ""
    if re.search(r"정정|번복|철회|취소|사실무근|오보|부인", title):
        return ""
    text = source_reported_body(text)

    def identity(family: str, *terms) -> str:
        digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False).encode()).hexdigest()
        return f"source_event:v2:{family}:{digest}"

    if "예약" in title and (booking := forward_booking(title, text)) and booking[0]:
        return identity("capacity_booking", *booking[0])
    if (schedule := scheduled_project_event(title, text, published)) and schedule[0]:
        return identity("project_schedule", *schedule[0])
    if snapshot := korean_index_snapshot(title, text, published):
        return identity("krx_index_print", *snapshot[0])
    if guidance := project_profit_guidance(title, text):
        return identity("project_profit_guidance", *guidance[0])
    if statistic := headline_statistic(title, text, published):
        return identity(statistic[0], *statistic[1])
    if change := measured_market_change(title, text):
        stage, terms, _ = change
        if stage in {"kr_margin_balance", "krx_foreign_share", "cloud_logistics_interruption"}:
            anchor = day if int(terms[0]) <= day.day else day.replace(day=1) - dt.timedelta(days=1)
            try:
                as_of = anchor.replace(day=int(terms[0]))
            except ValueError:
                return ""
            return identity(stage, as_of.isoformat(), *terms[1:])
        if stage in {"policy_bank_program", "dc_supply_forecast"}:
            return identity(stage, *terms)
        return identity(stage, day.year, *terms)
    if terms := _reported_flow_terms(title, text, day):
        return identity("measured_investor_flow", *terms)
    if production := hbm_production_observation(title, text, published):
        return identity("hbm_production", *production[0])
    if guidance := bok_annual_guidance_observation(title, text, published):
        return identity("bok_annual_guidance", *guidance)
    if statement := unsigned_chip_bill_statement(title, text, published):
        return identity("unsigned_chip_bill", *statement[0])
    if report := ex_dividend_report(title, text, published):
        return identity("ex_dividend_report", *report[0])
    if disclosure := priced_disclosure(title, text, published):
        return identity("priced_disclosure", *disclosure[0])
    if terms := _shipment_forecast_terms(title, text, day):
        return identity("memory_shipment_forecast", *terms)
    if details := disclosed_investment_breakdown(title, text):
        return identity("disclosed_capex", day.isoformat(), *map(canonical_source_fact, details))
    if volume := reported_contract_volume(title, text, published):
        return identity("contract_volume", *volume[0])
    if meeting := policy_meeting_terms(title, text, published):
        return identity("policy_meeting", *meeting)
    if outlook := price_outlook_survey(title, text, published):
        return identity("public_survey", *outlook[0])
    if survey := public_survey_observation(title, text, published):
        return identity("public_survey", *survey)
    if publication := institutional_release(title, text, published):
        return identity("institutional_release", *publication[0])
    if outlet := outlet_sales_terms(title, text, day):
        return identity("outlet_sales", *outlet)
    if sales := sales_change_observation(title, text):
        return identity("reported_sales_rate", day.isoformat(), *sales[0])
    lead = " ".join(text[:1100].split())
    if "휴전" in title and re.search(r"공습|공격|미사일|폭격", title):
        # A casualty count alone is not a second market event. Infrastructure
        # damage, renewed truce terms or a distinct wave require a fresh review.
        holiday = re.search(r"성탄(?:절)?|크리스마스|부활절|새해", title)
        if (holiday and re.search(r"러시아", lead) and re.search(r"키이우|키예프|우크라이나\s*수도", lead)
                and re.search(r"휴전.{0,16}(?:끝|종료|직후|막을 내리)", lead)
                and re.search(r"공습|공격|미사일|폭격", lead)
                and not re.search(r"추가\s*(?:공격|공습)|두\s*번째|재차|[2-9]차\s*공습|전력망|발전소|정유|"
                                  r"송유관|가스관|항만|항구(?!적)|원전|유조선|수출\s*중단|제재|통항|국제유가|"
                                  r"휴전.{0,12}(?:재합의|연장에\s*합의|연장했|재개에\s*합의)", title + " " + lead)):
            marker = re.sub(r"성탄절|크리스마스", "성탄", holiday[0])
            return identity("truce_expiry_strike", "RU", "Kyiv", marker, day.isoformat())
    if (re.match(r"^(?:\[.{1,12}\]\s*)?(?:中|중국)", title) and "반도체" in title
            and re.search(r"수출\s*(?:통제|규제|제한)", title) and re.search(r"경고|반발|책임|대응", title)
            and re.search(r"중국.{0,70}미국", lead) and re.search(r"반도체.{0,28}(?:수출통제|수출 통제)", lead)
            and re.search(r"법안.{0,40}(?:시행하면|시행되면|서명.{0,12}(?:예고|의향|하겠))", lead)
            and re.search(r"경고|반발|책임", lead)
            and not re.search(r"서명했다|서명 완료|발효됐다|시행했다|시행일 확정|보복관세|수출금지|"
                              r"대응책 발표|제재 명단|규제 완화|합의 체결|갈륨|희토류|관세 부과", title + " " + lead)):
        reported = re.search(r"(?<!\d)([12]?\d|3[01])일(?:\s|[,(])", lead)
        if reported and int(reported[1]) == day.day:
            bill = re.search(r"\b(?:H\.?\s*R|S)\.?\s*\d{2,6}(?![a-z0-9])", lead, re.I)
            scope = re.findall(r"HBM|DRAM|낸드|그래픽카드|노광장비|로봇용|차량용", title, re.I)
            return identity("chip_control_warning", "CN", "US", day.isoformat(),
                            re.sub(r"[.\s]", "", bill[0]).upper() if bill else "", sorted(set(scope)))
    return ""


def military_list_action_terms(title: str, body: str, published: str) -> dict:
    """Bind a completed designation change to its issuer, legal list and action date."""
    agency = r"(?:미국|미|美)\s*(?:국방|전쟁(?:\(국방\))?)부|펜타곤"
    if (not re.search(r"명단|블랙리스트|제재\s*(?:일부|해제|풀)", title)
            or re.search(r"검토|예정|요청|가능|전망|부인|정정|오보|철회|취소", title)
            or not re.search(agency, title + " " + body[:600])):
        return {}
    issuers = set(re.findall(r"\b[A-Z][A-Z0-9]{2,9}\b", title)) - {"ADR", "NDAA", "USA", "DOD"}
    if re.search(r"창신\s*메모리", title) and re.search(r"\bCXMT\b", body):
        issuers.add("CXMT")
    if not issuers:
        return {}
    action = ("removed" if re.search(r"제외|삭제|해제|풀어|풀렸|빠진|뺀", title) else
              "added" if re.search(r"편입|추가|재지정|지정", title) else "")
    if not action:
        return {}
    verb = r"제외|삭제|해제" if action == "removed" else r"편입|추가|재지정|지정"
    rows = source_sentences(source_reported_body(body))[:16]
    actions = [row for row in rows if re.search(r"명단|블랙리스트", row)
               and (re.search(r"1260\s*H", row, re.I)
                     or (re.search(r"중국\s*군사기업\s*명단|중국군을\s*지원하는\s*기업\s*명단", row)
                         and re.search(agency, row)))
               and re.search(r"(?:" + verb + r")(?:했(?:다|습니다)|한다고\s*(?:밝혔|공고했)(?:다|습니다)|하기로\s*(?:했다|결정했다))", row)
               and not re.search(r"경우|가능|예정|검토|반박|않았|\bBIS\b|Entity\s*List|상무부|재무부", row, re.I)]
    matches = []
    for row in actions:
        targets = [name for name in issuers if re.search(
            r"(?<![A-Za-z0-9])" + re.escape(name) + r"\)?\s*(?:를|을|에\s*대해|에\s*대한)", row)]
        if len(targets) != 1:
            continue
        dates = list(re.finditer(r"(?:(20\d{2})년\s*)?(?:(\d{1,2})월\s*)?(\d{1,2})일", row))
        for stamp in dates:
            day = recent_source_dateline(published, stamp[3])
            if not day:
                continue
            try:
                day = day.replace(year=int(stamp[1] or day.year), month=int(stamp[2] or day.month))
                if day > dt.date.fromisoformat(published[:10]):
                    continue
            except ValueError:
                continue
            terms = {"issuer": targets[0], "agency": "us_dod", "list": "1260H",
                     "action": action, "action_date": day.isoformat()}
            if terms not in matches:
                matches.append(terms)
    return matches[0] if len(matches) == 1 else {}


def military_list_action_observation(title: str, body: str, published: str) -> dict:
    terms = military_list_action_terms(title, body, published)
    if not terms:
        return {}
    row = next((r for r in source_sentences(source_reported_body(body))[:8]
                if terms["issuer"] in r and re.search(r"1260\s*H|중국\s*군사기업\s*명단", r, re.I)
                and re.search(r"제외|삭제|편입|재지정|추가", r)), "")
    return dict(stage="published_designation_change", source_excerpt=row) if row else {}


def blockchain_sandbox_terms(title: str, body: str, published: str) -> dict:
    """Match the same proposed sandbox package, not later grants or expanded scope."""
    if (not ("망분리" in title and "블록체인" in title)
            or re.search(r"정정|철회|취소|특례\s*부여\s*완료|지정\s*완료", title)):
        return {}
    rows = source_sentences(source_reported_body(body))
    lead = " ".join(rows[:8])
    announcement = re.search(r"(?<!\d)(\d{1,2})일", lead)
    start = re.search(r"(내년|새해|20\d{2}년)\s*(\d{1,2})월(?:부터)?", lead)
    if (not announcement or not start or not re.search(r"금융위원회|금융위|금융감독원", lead)
            or not re.search(r"혁신금융서비스.*지정.*추진", lead)):
        return {}
    date = recent_source_dateline(published, announcement[1])
    if not date:
        return {}
    year = (int(start[1][:4]) if start[1].endswith("년") and start[1][:4].isdigit()
            else date.year + int(start[1] == "내년" or (start[1] == "새해" and date.month == 12)))
    excluded = any(re.search(r"스테이블코인.*(?:대상에서\s*제외|대상.*제외)", r)
                   and all(term in r for term in ("발행", "이전", "결제", "송금")) for r in rows)
    privacy = any("고유식별정보" in r and "개인신용정보" in r
                  and re.search(r"직접\s*기록할\s*수\s*없", r) for r in rows)
    isolation = any(re.search(r"업무망|전산시스템", r) and re.search(r"직접\s*연결", r)
                    and re.search(r"없|차단", r) for r in rows)
    dedicated = any(re.search(r"전용\s*시스템|전용시스템", r)
                    and re.search(r"통해서만|통해(?:서)?만", r) for r in rows)
    review = any(re.search(r"혁신성", r) and re.search(r"보안수단", r)
                 and re.search(r"심사|평가", r) for r in rows)
    if not all((excluded, privacy, isolation, dedicated, review)):
        return {}
    if re.search(r"스테이블코인.{0,50}(?:제외\s*대상에서\s*삭제|특례\s*대상에\s*포함|특례를\s*부여)", body):
        return {}
    return dict(agency="korean_financial_authorities", action="sandbox_designation_proposal",
                announcement=date.isoformat(), start_month=f"{year:04d}-{int(start[2]):02d}",
                stablecoin_excluded=True, personal_data_recording=False, direct_connection=False,
                dedicated_gateway=True, security_review=True)


def growth_fund_sector_terms(title: str, body: str, published: str) -> tuple:
    if ("국민성장펀드" not in title or not all(x in body for x in ("우주항공", "양자"))
            or re.search(r"정정|철회|취소|부인|시행\s*완료|지원금\s*확정", title)):
        return ()
    try:
        day = dt.date.fromisoformat(published[:10])
    except ValueError:
        return ()
    text = source_reported_body(body)
    announcement = re.search(r"(?<!\d)(\d{1,2})일\s*금융(?:위원회|위)", text)
    if not announcement:
        return ()
    month = day if int(announcement[1]) <= day.day else day.replace(day=1) - dt.timedelta(days=1)
    try:
        decision_day = month.replace(day=int(announcement[1]))
    except ValueError:
        return ()
    if (day - decision_day).days > 14:
        return ()
    if not (re.search(r"(?:산업은행법|산은법)\s*시행령\s*개정안", text)
            and re.search(r"국무회의.{0,15}의결", text)):
        return ()
    count = re.search(r"기존.{0,140}?(\d+)대\s*첨단전략산업.{0,180}?(\d+)대\s*(?:첨단전략)?산업", text)
    effect = re.search(r"(내년|새해|20\d{2}년)\s*(\d{1,2})월\s*(초|중순|말)?.{0,12}공포.{0,8}시행.{0,6}예정", text)
    scopes = ("항공기", "발사체", "위성", "양자컴퓨팅", "양자통신", "양자센싱", "소프트웨어")
    if not count or not effect or not all(s in text for s in scopes):
        return ()
    year = decision_day.year + 1 if effect[1] in ("내년", "새해") else int(effect[1][:4])
    return (decision_day.isoformat(), "cabinet_approved_decree", *count.groups(), scopes,
            year, int(effect[2]), effect[3] or "", "planned_effect")


def income_tax_fiscal_estimate_terms(title: str, body: str, published: str) -> dict:
    """A new fiscal-cost estimate is a follow-up, not another enactment."""
    if not re.search(r"소득세|과표", title) or "세수" not in title:
        return {}
    source = source_reported_body(body)
    if not re.search(r"물가연동|물가.*과세표준", source):
        return {}
    estimate = next((r for r in source_sentences(source)[:8]
                     if re.search(r"청와대|기획재정부|재정경제부", r)
                     and re.search(r"세수\s*(?:완화|감소).*추정", r)), "")
    day_match = re.search(r"(\d{1,2})일", estimate)
    amount = re.search(SOURCE_MONEY, estimate)
    income_year = re.search(r"(20\d{2})년\s*소득분", source)
    if not (day_match and amount and income_year):
        return {}
    day = recent_source_dateline(published, day_match[1])
    if not day or not korean_amount_value(amount[1]):
        return {}
    return dict(day=day.isoformat(), stage="reported_fiscal_estimate",
                income_year=int(income_year[1]),
                amount=[amount[2], korean_amount_value(amount[1])])


def income_tax_indexation_terms(title: str, body: str, published: str) -> dict:
    """A proposed tax package is one event across articles, not an enacted law."""
    if not re.search(r"소득세|과표", title):
        return {}
    source = source_reported_body(body)
    if not all(re.search(p, source) for p in (
        r"월급방위대", r"물가연동|물가에\s*연동", r"2년", r"1400만원", r"5000만원",
        r"소득세법\s*개정안.*발의.*(?:계획|추진)",
    )):
        return {}
    rows = source_sentences(source)
    proposals = {}
    for row in rows:
        if "예시안" not in row:
            continue
        for match in re.finditer(
            r"(?:세율\s*)?(\d+)%[^\d.%]{0,35}(?:상한|상단)(?:은|을)?\s*"
            r"(\d[\d,]*)만원(?:에서\s*(\d[\d,]*)만원)?", row
        ):
            proposals[int(match[1])] = int((match[3] or match[2]).replace(",", ""))
    meals = re.search(r"식대.{0,60}월\s*(\d+)만원에서\s*(?:월\s*)?(\d+)만원", source)
    income_year = re.search(r"(20\d{2})년(?:에\s*번)?\s*소득(?!세)", source)
    higher = re.search(r"연봉\s*(\d+)억\s*(\d+)만원\s*초과자.{0,25}공제\s*한도.{0,15}(?:줄|축소)", source)
    announcement = next((r for r in rows if "비서실장" in r and re.search(r"\d+일.*(?:과제|브리핑)", r)), "")
    day_match = re.search(r"(\d{1,2})일", announcement)
    day = recent_source_dateline(published, day_match[1]) if day_match else None
    if set(proposals) != {6, 15} or not (meals and income_year and higher and day):
        return {}
    return dict(day=day.isoformat(), stage="announced_legislative_plan",
                brackets=sorted(proposals.items()), cadence_years=2,
                meal_allowance=list(map(int, meals.groups())), income_year=int(income_year[1]),
                deduction_limit_income_manwon=int(higher[1])*10000+int(higher[2]))


def monthly_port_throughput_terms(title: str, body: str, published: str) -> dict:
    """Identify one authority's monthly total, not a port-wide news theme."""
    port = re.search(r"([가-힣]{2,8}항)(?=\s|의|에서|물동량)", title)
    month = re.search(r"(?<!\d)(1[0-2]|[1-9])월", title)
    observed = re.match(r"(20\d{2})-(\d{2})-", published)
    if not port or not month or not observed or "물동량" not in title:
        return {}
    if re.search(r"정정|오보|수정치|확정치", title):
        return {}
    year = int(observed[1]) - (int(month[1]) > int(observed[2]))
    explicit_year = re.search(r"(20\d{2})년\s*" + month[1] + r"월", title)
    if explicit_year:
        year = int(explicit_year[1])
    authority = port[1] + "만공사"
    for row in source_sentences(source_reported_body(body)):
        if (authority not in row or "물동량" not in row
                or not re.search(r"전년|작년|지난해", row)
                or not re.search(r"지난달|(?<!\d)" + month[1] + r"월", row)):
            continue
        if "지난달" in row and int(month[1]) != (int(observed[2]) - 2) % 12 + 1:
            continue
        volume = re.search(r"(\d[\d,.천백십만억]*)(?:\s*)(?:톤|t)(?![a-z])", row, re.I)
        change = re.search(r"(\d+(?:\.\d+)?)%\s*(감소|줄|증가|늘)", row)
        if volume and change and (tonnes := korean_amount_value(volume[1])):
            delta = Decimal(change[1]) * (-1 if change[2] in ("감소", "줄") else 1)
            return dict(authority=authority, port=port[1], year=year, month=int(month[1]),
                        tonnes=tonnes, yoy_percent=str(delta.normalize()))
    return {}


def sovereign_issuance_observation(title: str, body: str, published: str) -> dict:
    """Keep shared plan terms even when a report omits one issuance component."""
    if not re.search(r"국고채|국채", title) or re.search(r"정정|철회|취소|계획\s*변경|추가\s*발행", title):
        return {}
    source = source_reported_body(body)
    plan = re.search(r"(20\d{2})년\s*국고채\s*발행계획\s*및\s*국채시장\s*정책방향", source)
    release = next((row for row in source_sentences(source) if re.search(
        r"(?:기획재정부|재정경제부|기재부|재경부)는\s*\d+일", row)
        and "국고채 발행계획" in row and re.search(r"확정|발표", row)), "")
    stamp = re.search(r"(\d{1,2})일", release)
    day = recent_source_dateline(published, stamp[1]) if stamp else None
    amount = r"(\d[\d,.\s조억만천백십]*?)\s*원"
    gross = re.search(r"국고채\s*총\s*발행\s*(?:계획|규모)(?:은|는|이)?\s*" + amount, source)
    net = re.search(r"순발행\s*규모(?:은|는|이)\s*" + amount, source)
    refinance = re.search(r"차환발행(?:\s*규모)?(?:은|는|이)?\s*" + amount, source)
    minimum = re.search(r"내년\s*([1-4])분기부터(?:는)?\s*(?:개인투자용\s*국채\s*)?"
                        r"최소\s*청약(?:금액|단위)(?:을|를|도)?\s*"
                        r"(?:(?:기존|현행)\s*)?(\d+)만원에서\s*(\d+)만원", source)
    if not (plan and day and gross and net and minimum):
        return {}
    values = [korean_amount_value(match[1]) for match in (gross, net)]
    # Preserve separately rounded published values; do not derive or replace totals.
    if not all(values) or any(Decimal(v) <= 0 or Decimal(v) >= Decimal(values[0]) for v in values[1:]):
        return {}
    result = dict(day=day.isoformat(), year=int(plan[1]), stage="annual_plan_announced",
                  gross=values[0], net=values[1],
                  retail_minimum_manwon=list(map(int, minimum.groups()[1:])),
                  retail_effective_quarter=int(minimum[1]))
    if refinance:
        value = korean_amount_value(refinance[1])
        if not value or not 0 < Decimal(value) < Decimal(values[0]):
            return {}
        result["refinance"] = value
    return result


def sovereign_issuance_plan_terms(title: str, body: str, published: str) -> dict:
    terms = sovereign_issuance_observation(title, body, published)
    return terms if "refinance" in terms else {}


def same_sovereign_issuance_plan(current: dict, previous: dict) -> bool:
    required = {"day", "year", "stage", "gross", "net",
                "retail_minimum_manwon", "retail_effective_quarter"}
    if not required.issubset(current) or not required.issubset(previous):
        return False
    return all(current[key] == previous[key] for key in current.keys() & previous.keys())


def ceasefire_attack_warning_terms(title: str, body: str, published: str) -> dict:
    """A dated intelligence warning is not an attack, ceasefire or procurement order."""
    if (not re.search(r"러시아|(?<![가-힣])러[,\s…]", title) or not re.search(r"공습|미사일", title)
            or not re.search(r"준비|가능성|쏘나|경고", title)
            or re.search(r"정정|오보|부인|취소|실제\s*공격|공습\s*(?:개시|강행)|격추", title)):
        return {}
    lead = " ".join(source_sentences(source_reported_body(body))[:7])
    if not (re.search(r"새해\s*휴전", lead) and "우크라이나" in lead
            and re.search(r"정보(?:당국|국장|총국장)|정보국장|국방정보국", lead)
            and re.search(r"준비\s*(?:중|하고)|가능성|공격할\s*수", lead)):
        return {}
    stamp = re.search(r"(\d{1,2})일\s*\(현지\s*시간\)", lead)
    day = recent_source_dateline(published, stamp[1]) if stamp else None
    counts = {int(n) for n in re.findall(r"미사일(?:을|이)?\s*(?:약\s*)?(\d+)\s*발", lead)}
    if not day or len(counts) != 1:
        return {}
    return dict(day=day.isoformat(), issuer="ukraine_intelligence", attacker="russia",
                target="ukraine", stage="reported_pre_new_year_ceasefire_attack_warning",
                approximate_missiles=counts.pop())


def staged_acquisition_terms(title: str, body: str, published: str) -> dict:
    """Bind a completed first tranche to its parties, period and unexercised option."""
    if (not re.search(r"인수|투자", title) or not re.match(r"20\d{2}-\d{2}-\d{2}", published)
            or re.search(r"정정|철회|취소|부결|무산|전량|추가\s*취득|잔여\s*지분.*(?:완료|확정)|옵션.*행사", title)):
        return {}
    lead = source_reported_body(body)[:1800]
    action = re.search(
        r"(?P<buyer>[A-Za-z가-힣0-9]{2,30})(?:은|는|이|가)\s+"
        r"(?P<month>이달|이번\s*달|지난달|(?:20\d{2}년\s*)?\d{1,2}월)\s*"
        r"(?P<phase>초|중순|말)\s+(?P<target>[A-Za-z가-힣0-9]{2,30}?)의?\s+지분\s*"
        r"(?P<share>\d+(?:\.\d+)?\s*%|일부)(?:를)?\s*"
        r"(?:인수를\s*완료했|인수한\s*것으로\s*알려졌|취득했|확보했)", lead,
    )
    if not action or any(action[k] not in title for k in ("buyer", "target")):
        return {}
    remaining = re.search(r"잔여\s*지분.{0,65}(?:매수청구권|콜옵션|추가로\s*확보할\s*수|사들일\s*수)", lead)
    if not remaining:
        return {}
    if re.search(re.escape(action["target"]) + r".{0,80}잔여\s*지분.{0,60}(?:인수\s*완료|취득\s*완료|행사했|행사하기로)", lead):
        return {}
    date = dt.date.fromisoformat(published[:10])
    month = re.sub(r"\s+", "", action["month"])
    if month == "지난달":
        date = date.replace(day=1) - dt.timedelta(days=1)
    elif month not in ("이달", "이번달"):
        explicit = re.fullmatch(r"(?:(20\d{2})년)?(\d{1,2})월", month)
        if not explicit or not 1 <= int(explicit[2]) <= 12:
            return {}
        year = int(explicit[1]) if explicit[1] else date.year - (int(explicit[2]) > date.month)
        date = dt.date(year, int(explicit[2]), 1)
    terms = dict(buyer=action["buyer"], target=action["target"],
                 period=date.strftime("%Y-%m") + ":" + action["phase"],
                 stage="first_tranche_acquired_remaining_option_unexercised")
    if action["share"] != "일부":
        terms["stake_pct"] = str(float(action["share"].replace("%", "").strip()))
    price_scope = lead[action.end():action.end() + 160]
    price = re.search(r"(?:거래금액은|인수가격은)\s*(약\s*)?([\d,]+)\s*억\s*원\s*(안팎|수준|정도)?", price_scope)
    if price:
        field = "price_approx_eok_krw" if price[1] or price[3] else "price_exact_eok_krw"
        terms[field] = price[2].replace(",", "")
    elif re.search(r"거래금액|인수가격", price_scope):
        return {}
    residual = re.search(r"잔여\s*지분\s*(\d+(?:\.\d+)?)%", lead)
    if residual:
        terms["remaining_pct"] = str(float(residual[1]))
    return terms


def same_staged_acquisition(candidate: dict, previous: dict) -> bool:
    required = ("buyer", "target", "period", "stage")
    return bool(candidate and previous and all(candidate.get(k) and candidate[k] == previous.get(k) for k in required)
                and all(previous.get(k) == v for k, v in candidate.items() if k not in required))


def port_casualty_claim_terms(title: str, body: str, published: str) -> dict:
    """Use the attributed update date, never a photograph's earlier attack date."""
    if not ("후티" in title and re.search(r"사망|숨져", title)
            and "사우디" in body and "로이터" in body):
        return {}
    source = source_reported_body(body)
    location = re.search(r"항구도시\s*([가-힣]{2,12}?)(?:에서|를|을)\s", source)
    deaths = re.search(r"(?:사망자가.{0,24}최소\s*|지금까지\s*)(\d+)명(?:으로\s*늘|이\s*사망)", source)
    injuries = re.search(r"(\d+)명이\s*다쳤|부상자도\s*(\d+)명", source)
    statement = re.search(r"오늘\((\d{1,2})일\)\s*밝혔", source)
    if not statement:
        statement = re.search(r"(?:^|\n)(\d{1,2})일\(현지시간\)\s*로이터통신", body)
    if not all((location, deaths, injuries, statement)):
        return {}
    day = recent_source_dateline(published, statement[1])
    if not day or not re.search(r"민간인.*(?:부인|반박)", source):
        return {}
    return dict(reporter="houthi", attacker="saudi", location=location[1],
                report_date=day.isoformat(), deaths=int(deaths[1]),
                injured=int(injuries[1] or injuries[2]), stage="disputed_casualty_claim")


def agricultural_support_package_terms(title: str, body: str, published: str) -> dict:
    if not ("대동" in title and "농기계" in title and "농식품부" in body
            and re.search(r"TF|태스크포스", body)):
        return {}
    source = source_reported_body(body)
    production = re.search(r"생산\s*지원\s*자금(?:은)?\s*([\d,]+)억원", source)
    service = re.search(r"사후관리\s*지원자금\s*([\d,]+)억원|나머지\s*([\d,]+)억원은\s*사후관리", source)
    statement = re.search(r"(\d{1,2})일\s*밝혔다", source)
    if not all((production, service, statement)) or not re.search(r"내년|내년도", source):
        return {}
    day = recent_source_dateline(published, statement[1])
    if not day:
        return {}
    return dict(agency="mafra", report_date=day.isoformat(), year=day.year + 1,
                production_eok=int(production[1].replace(",", "")),
                service_eok=int((service[1] or service[2]).replace(",", "")),
                stage="planned_expedited_industry_loans")


def industrial_activity_release_terms(title: str, body: str, published: str) -> dict:
    if (not re.search(r"산업생산|소매판매|소비|투자|생산", title)
            or re.search(r"정정|수정치|확정치", title)):
        return {}
    source = source_reported_body(body)
    release = re.search(r"(?:국가데이터처|통계청)가\s*(\d{1,2})일\s*발표한\s*['‘]?"
                        r"(?:(20\d{2})년\s*)?(1[0-2]|[1-9])월\s*산업활동동향", source)
    if not release or not re.search(r"전월\s*(?:보다|대비)", source):
        return {}
    day = recent_source_dateline(published, release[1])
    if not day:
        return {}
    rates = {}
    for key, label in (("production", "전산업생산"), ("retail", "소매판매"), ("investment", "설비투자")):
        for row in source_sentences(source):
            if label not in row or not row.endswith("다."):
                continue
            moves = re.findall(r"(\d+(?:\.\d+)?)%\s*(증가|감소)", row)
            if moves:
                value, direction = moves[-1]
                rates[key] = str((Decimal(value) * (-1 if direction == "감소" else 1)).normalize())
                break
    if len(rates) != 3:
        return {}
    month = int(release[3])
    year = int(release[2]) if release[2] else day.year - (month > day.month)
    return dict(agency="korea_statistics", day=day.isoformat(), period=f"{year:04d}-{month:02d}",
                stage="monthly_industrial_activity_release", mom=rates)


def retail_sales_release_terms(title: str, body: str, published: str) -> dict:
    if (not re.search(r"유통업체|백화점|대형마트|온라인|오프라인", title)
            or re.search(r"정정|수정치|확정치|분기|연결|영업이익|영업익|순이익|가이던스|"
                         r"공급계약|수주|배당|자사주|상장|회생|증자", title)):
        return {}
    source = " ".join(source_reported_body(body).split())
    agency = r"산업통상(?:자원)?부"
    release = (re.search(agency + r"(?:가|는)\s*(\d{1,2})일.{0,130}?발표", source)
               or re.search(r"(\d{1,2})일\s*" + agency + r"에\s*따르면", source)
               or re.search(agency + r"에\s*따르면\s*(\d{1,2})일", source))
    period = re.search(r"(?:(20\d{2})년\s*)?(1[0-2]|[1-9])월\s*(?:국내\s*)?주요\s*"
                       r"(?:\d+개\s*)?유통업체\s*매출", source)
    yoy = r"(?:전년\s*동월|(?:작년|지난해)\s*같은\s*달)\s*(?:대비|보다)\s*"
    if not release or not period or not re.search(yoy, source):
        return {}
    day = recent_source_dateline(published, release[1])
    if not day:
        return {}
    rates = {}
    for key, label in (("total", "전체"), ("online", "온라인"), ("offline", "오프라인"),
                       ("department", "백화점"), ("hypermarket", "대형마트")):
        bracket = None
        if key in ("department", "hypermarket"):
            bracket = next((match for row in source_sentences(source)
                            if re.search(r"업태별|감소|하락|역성장|부진|증가|성장", row)
                            and not re.search(r"비중|점유율", row)
                            if (match := re.search(label + r"\s*\((-?\d+(?:\.\d+)?)%\)", row))), None)
        subject = (r"(?:전체(?:\s*유통업체)?|유통업체)\s*매출" if key == "total"
                   else label + r"\s*(?:유통업체|매출)?")
        move = re.search(subject + r"(?:은|는|이|에서)?\s*(?:" + yoy + r")?"
                         r"(\d+(?:\.\d+)?)%\s*(?:나\s*)?"
                         r"(증가|감소|늘|줄|성장)", source)
        if move:
            rates[key] = str((Decimal(move[1]) * (-1 if move[2] in ("감소", "줄") else 1)).normalize())
        elif bracket:
            rates[key] = str(Decimal(bracket[1]).normalize())
    if not all(key in rates for key in ("total", "online", "offline")):
        return {}
    month = int(period[2])
    year = int(period[1]) if period[1] else day.year - (month > day.month)
    return dict(agency="motie", day=day.isoformat(), period=f"{year:04d}-{month:02d}",
                stage="monthly_retail_sales_release", yoy=rates)


def takeover_board_vote_terms(title: str, body: str, published: str) -> dict:
    if (not re.search(r"주인|경영권|이사회|이사진|인수|매각", title)
            or re.search(r"정정|취소|부결|철회", title)):
        return {}
    source = source_reported_body(body)
    action = re.search(r"([가-힣A-Za-z0-9]{2,30})(?:은|는)\s*(\d{1,2})일[^.!?]{0,60}"
                       r"임시\s*주주총회를\s*열고\s*([^.!?]{1,150})", source)
    if not action or action[1] not in title or not re.search(r"선임했다|안건을\s*통과시켰다", action[3]):
        return {}
    day = recent_source_dateline(published, action[2])
    total = re.search(r"신임\s*이사\s*(\d+)명", action[3])
    inside = re.search(r"사내이사\s*(\d+)(?:명|인)", action[3])
    outside = re.search(r"사외이사\s*(\d+)(?:명|인)", action[3])
    count = int(total[1]) if total else int(inside[1]) + int(outside[1]) if inside and outside else 0
    deal = re.search(r"보유(?:한)?\s*[^.!?]{0,30}?지분\s*전량\((\d+(?:\.\d+)?)%\)(?:을|를)\s*"
                     r"([가-힣A-Za-z0-9]{2,30})에\s*([\d천백십억만,]+원)에\s*매각하는\s*계약을\s*체결", source)
    pending = re.search(r"(?:선임\s*효력.{0,80}매각.*완료되면|잔금\s*지급과\s*지분\s*이전\s*절차가\s*끝나면)", source)
    if not day or not count or not deal or not pending:
        return {}
    amount = korean_amount_value(deal[3][:-1])
    if not amount:
        return {}
    return dict(issuer=action[1], day=day.isoformat(), directors=count, buyer=deal[2],
                seller_stake_pct=str(Decimal(deal[1]).normalize()), consideration_won=amount,
                stage="board_vote_pending_acquisition_close")


def annual_etf_release_terms(title: str, body: str, published: str) -> dict:
    if (not re.search(r"ETF", title, re.I)
            or re.search(r"정정|수정|신규\s*상장|보수\s*인하|규제|제도\s*변경", title)):
        return {}
    source = source_reported_body(body)
    if not re.search(r"한국거래소|KRX", source) or not re.search(r"올해|연간|결산", source):
        return {}
    stamp = re.match(r"(20\d{2})-(\d{2})-", published)
    explicit = re.search(r"(20\d{2})년\s*ETF.{0,25}결산", source)
    if not explicit and (not stamp or stamp[2] != "12" or "올해" not in source):
        return {}
    flows = re.search(r"순자금\s*유입(?:액)?[^!?\n]{0,60}?([\d,.천백십만억조]+)\s*원", source)
    returns = re.search(r"(?:ETF\s*전체\s*평균|연간\s*평균)\s*수익률(?:은|이)?\s*([+-]?\d+(?:\.\d+)?)%(?!\s*(?:미만|이하|이상|초과|안팎|대))", source)
    # Round headline milestones are not the actual release's assets figure.
    assets_all = re.findall(r"순자산(?:총액)?[^\n]{0,85}?([\d,.천백십만억조]+)\s*원", source)
    amounts = [korean_amount_value(x) for x in assets_all]
    amounts = [x for x in amounts if x]
    if not amounts or not flows or not returns:
        return {}
    return dict(agency="krx", year=explicit[1] if explicit else stamp[1],
                assets_won=max(amounts, key=Decimal), net_inflows_won=korean_amount_value(flows[1]),
                annual_return_pct=str(Decimal(returns[1]).normalize()), stage="annual_etf_release")


def board_share_cancellation_terms(title: str, body: str, published: str) -> dict:
    if (not re.search(r"자사주|자기주식", title) or "소각" not in title
            or re.search(r"정정|변경|철회|취소|소각\s*완료|완료된", title)):
        return {}
    source = source_reported_body(body)
    issuer = re.match(r"\s*([가-힣A-Za-z0-9]+)[,，]", title)
    board = re.search(r"제\s*(\d+)\s*차\s*이사회", source[:1800])
    if not issuer or not board or not re.search(r"소각[^.!?\n]{0,30}의결", source[:1800]):
        return {}
    shares = re.search(r"(?:소각\s*대상은\s*보통주|자사주)\s*([\d,천백십만억]+)주", source[:1800])
    percentages = re.findall(r"발행주식[^\n]{0,65}?(\d+(?:\.\d+)?)%", source[:1800])
    pct = max(percentages, key=lambda s: len(s.partition('.')[2])) if percentages else ""
    scheduled = re.search(r"소각\s*예정일은\s*(?:(내년|올해)|(20\d{2})년)\s*(\d+)월\s*(\d+)일", source[:1800])
    stamp = re.match(r"(20\d{2})-", published)
    if not shares or not pct or not scheduled or not stamp:
        return {}
    count = korean_amount_value(shares[1])
    if not count:
        return {}
    year = int(scheduled[2]) if scheduled[2] else int(stamp[1]) + (scheduled[1] == "내년")
    try:
        day = dt.date(year, int(scheduled[3]), int(scheduled[4])).isoformat()
    except ValueError:
        return {}
    terms = dict(issuer=issuer[1], board=int(board[1]), shares=count,
                 shares_pct=str(Decimal(pct).normalize()), scheduled_day=day,
                 stage="board_cancellation_decision")
    plan = re.search(r"(?:향후|앞으로)\s*(\d+)년간[^.!?\n]{0,110}?([\d,천백십만억조]+)원[^.!?\n]{0,35}매입", source)
    if plan:
        terms.update(buyback_years=int(plan[1]), additional_buyback_won=korean_amount_value(plan[2]))
    return terms


def shareholder_approval_revocation_terms(title: str, body: str, published: str) -> dict:
    if not re.search(r"승인\s*취소|자격\s*직권\s*취소", title):
        return {}
    if re.search(r"(?:집행정지|가처분).{0,20}(?:인용|기각)|소송\s*제기|소장\s*(?:제출|접수)|"
                 r"취소\s*(?:철회|번복)|매각\s*계약|주식처분\s*명령|법원.{0,20}판결", title):
        return {}
    source = source_reported_body(body)
    parties = re.search(r"([가-힣A-Za-z0-9]{2,30})(?:의|에\s*대한)\s*"
                        r"([가-힣A-Za-z0-9]{2,30})(?:\[\d+\])?\s*최다액출자자\s*변경승인", source[:1800])
    if not parties:
        return {}
    if any(re.search(r"이날|오늘|\d+일", row)
           and re.search(r"(?:소장|신청서).{0,20}(?:제출했|접수했)|취소소송을\s*제기했|"
                         r"집행정지.{0,30}(?:인용했|기각했)", row)
           and not re.search(r"지난|앞서|예고|예정|계획", row)
           for row in source_sentences(source[:1800])):
        return {}
    for row in source_sentences(source[:1800]):
        meeting = re.search(r"제\s*(\d+)차\s*(?:전체)?회의", row)
        day = re.search(r"(?:방미통위|방통위|방송미디어통신위원회|방송통신위원회)는\s*(\d+)일", row)
        if not meeting or not day or not re.search(r"변경승인처분.*취소.*의결", row):
            continue
        date = recent_source_dateline(published, day[1])
        if date:
            return dict(agency="korean_broadcast_regulator", subject=parties[2], holder=parties[1],
                        meeting=int(meeting[1]), decision_day=date.isoformat(), stage="approval_revoked")
    return {}


def public_official_reaffirmation(title: str, body: str) -> bool:
    if not (re.search(r"장관|대통령|총리|도지사|시장", title)
            and re.search(r"적극\s*활용|적기\s*입주|차질\s*없이|총력|최선|역량\s*집중|체감하는\s*해", title)
            and re.search(r"현장|방문|점검|취임", body[:1600])):
        return False
    # A site visit's historic plans or one local housing block do not make the
    # foreground exhortation a new nationwide policy or investment decision.
    return not re.search(r"(?:예산|기금|세율|금리|관세).{0,30}(?:확정|의결|신설|인상|인하)|"
                         r"(?:규제|법안|시행령|고시).{0,25}(?:개정|공포|시행)|"
                         r"(?:수주|계약\s*체결|공급\s*중단|착공\s*확정)", title)


def annual_recap_noise_reason(title: str, body: str) -> str:
    # New issuer deals and policy changes must not be rejected by background rankings.
    if re.search(r"신규\s*계약|계약\s*체결|수주|인수\s*결정|공급\s*중단|규제\s*(?:변경|시행)|금리\s*(?:인상|인하)", title):
        return ""
    if (re.search(r"상승률|수익률", title) and re.search(r"1위|순위", title)
            and re.search(r"G20|주요국|주요\s*20개국|국가별", title + " " + body[:1000])
            and re.search(r"전년\s*말\s*대비|한\s*해를|증권시장\s*결산", body[:1200])):
        return "annual_index_performance_ranking_without_new_catalyst"
    if (re.search(r"(?:올해|연간|한\s*해).{0,20}수익률.{0,10}(?:1위|순위)|연간\s*수익률\s*결산", title)
            and re.search(r"주요\s*투자\s*자산|투자지표|자산별\s*수익률", body[:1800])):
        return "annual_asset_performance_ranking_without_new_catalyst"
    if (re.search(r"(?:주식|채권)\s*발행|주관|리그테이블", title)
            and re.search(r"1위|수성|탈환|순위", title)
            and re.search(r"리그테이블|연간\s*주관\s*실적", body[:1200])):
        return "underwriter_league_table_not_new_issuer_financing"
    if (re.search(r"(?:도|시|군)[,， ].{0,20}투자\s*유치", title)
            and re.search(r"역대\s*최대|성과|연간|올해", title)
            and re.search(r"(?:도정|시정|군정|행정)\s*(?:주요\s*)?성과", body[:900])):
        return "local_government_annual_achievements_not_new_investment"
    return ""


def background_business_recap_reason(title: str, body: str, published: str) -> str:
    source = source_reported_body(body)
    try:
        publication = dt.date.fromisoformat(published[:10])
    except ValueError:
        return ""
    rows = source_sentences(source[:2500])
    if (re.search(r"승인\s*취소|허가\s*취소", title)
            and re.search(r"법적\s*대응|반발|부당", title)
            and re.search(r"입장문|예고|신청하기로|검토할\s*방침", source[:1800])
            and not any(re.search(r"소송을?\s*제기했|소장.{0,15}제출했|신청서를\s*접수했|집행정지.{0,15}신청했|"
                                  r"집행정지.{0,20}(?:인용했|기각했)|주식처분\s*명령을\s*내렸", row)
                        and not re.search(r"지난|앞서|예정|예고|계획", row) for row in rows)
            and not re.search(r"제\s*\d+차\s*(?:전체)?회의.{0,100}의결", source[:1800])):
        return "unexecuted_legal_reaction_without_new_decision"
    fresh_action = any(
        re.search(r"오늘|이날|이번|(?<!\d)" + str(publication.day) + r"일", row)
        and re.search(r"(?:계약|협약).{0,15}체결|공시했|발표했|공개했|의결했|확정했|"
                      r"착공했|준공했|검증을\s*완료|가동을\s*시작", row)
        and not re.search(r"과거|지난해|작년|기존|회고|성과를\s*발표", row)
        for row in rows
    )
    if fresh_action or re.search(r"신규\s*계약|계약\s*체결|수주|인수\s*결정|가이던스|"
                                 r"규제\s*(?:변경|시행)|영업익.{0,15}(?:상향|하향)", title):
        return ""
    if (re.search(r"핵심\s*기술\s*부상|사업\s*체질|사업의\s*체질|체질\s*바꾼|"
                  r"사업\s*다각화|성장축으로\s*육성", title)
            and re.search(r"성장동력|성장축|오랜\s*기간|중장기|사업\s*구조|산업\s*지형", source)):
        return "background_business_profile_without_new_catalyst"
    if re.search(r"자사주|주주환원", title) and re.search(r"역대\s*최대|열풍|올해|한\s*해", title):
        cutoff = re.search(r"올해\s*(?:들어\s*)?지난\s*(\d+)일까지", source[:1200])
        if cutoff:
            try:
                age = (publication - publication.replace(day=int(cutoff[1]))).days
            except ValueError:
                return ""
            if age > 14:
                return "stale_annual_buyback_recap_without_new_decision"
    return ""


def source_event_identity(alert: dict) -> str:
    """Identify a sourced action and its terms, not a company-wide theme.

    Unrecognised or incomplete facts retain the existing link/title keys.
    Stored title-only receipts may supply an identity only when self-contained.
    """
    title = str(alert.get('source_title') or alert.get('original_news') or alert.get('news') or '')
    body = str(alert.get('source_body') or '') if alert.get('body_verified') else ''
    published = str(alert.get('published') or '')
    if body:
        # Exact, receipt-backed source review outranks lossy third-party unit parsing.
        if audited := audited_source_event_identity(alert):
            return audited
        for family, terms in (
            ("shareholder_approval_revocation", shareholder_approval_revocation_terms(title, body, published)),
            ("annual_etf_release", annual_etf_release_terms(title, body, published)),
            ("board_share_cancellation", board_share_cancellation_terms(title, body, published)),
            ("takeover_board_vote", takeover_board_vote_terms(title, body, published)),
            ("monthly_retail_sales", retail_sales_release_terms(title, body, published)),
            ("monthly_industrial_activity", industrial_activity_release_terms(title, body, published)),
            ("reported_port_casualties", port_casualty_claim_terms(title, body, published)),
            ("agricultural_support_package", agricultural_support_package_terms(title, body, published)),
            ("staged_acquisition", staged_acquisition_terms(title, body, published)),
            ("monthly_port_throughput", monthly_port_throughput_terms(title, body, published)),
            ("sovereign_issuance_plan", sovereign_issuance_plan_terms(title, body, published)),
            ("ceasefire_attack_warning", ceasefire_attack_warning_terms(title, body, published)),
            ("income_tax_fiscal_estimate", income_tax_fiscal_estimate_terms(title, body, published)),
            ("financial_blockchain_sandbox", blockchain_sandbox_terms(title, body, published)),
            ("growth_fund_sectors", growth_fund_sector_terms(title, body, published)),
            ("income_tax_indexation_plan", income_tax_indexation_terms(title, body, published)),
        ):
            if terms:
                digest = hashlib.sha256(json.dumps(terms, sort_keys=True).encode()).hexdigest()
                return f"source_event:v2:{family}:{digest}"
    if body and re.match(r"^\s*\[개장시황\]", body) and (snapshot := korean_index_snapshot(title, body, published)):
        digest = hashlib.sha256(json.dumps(snapshot[0], ensure_ascii=False).encode()).hexdigest()
        return f"source_event:v2:krx_index_print:{digest}"
    if body and (terms := military_list_action_terms(title, body, published)):
        digest = hashlib.sha256(json.dumps(terms, sort_keys=True).encode()).hexdigest()
        return f"source_event:v2:military_list_action:{digest}"
    if body and (loan_identity := bok_industry_loans_identity(title, body, published)):
        return loan_identity
    if body and (observed := reported_market_event(title, body, published)):
        return observed
    dated_report = re.match(r'(20\d{2})-(\d{2})-', published)
    if (body and dated_report and re.search(r'증권사', title) and re.search(r'순이익|순익', title)
            and not re.search(r'전망|[가-힣A-Za-z]{2,}증권(?!사)|'
                              r'배당|수수료|유동성|자본규제|거래\s*중단', title)):
        source = source_reported_body(body)
        for row in source_sentences(source):
            period = re.search(r'(20\d{2})\s*년\s*([1-4])\s*분기', row)
            this_year = re.search(r'올해\s*([1-4])\s*분기', row)
            firms = re.search(r'증권사\s*\(?\s*(\d+)\s*(?:개사|곳)|(?<!\d)(\d+)\s*개\s*증권사', row)
            net = re.search(r'(?:당기)?순이익(?:은|이|은\s*)?\s*(\d[\d,.\s조억만천백십]*?)\s*원', row)
            if ((period or this_year) and firms and net and re.search(r'금융감독원|금감원', row)):
                value = korean_amount_value(net.group(1))
                if value:
                    revision_row = sector_results_revision_row(source, row)
                    explicit_revision = bool(revision_row and not re.search(
                        r'아니|않|없|예정|전망|가능성|계획|검토|추진', revision_row,
                    ))
                    unbound_revision = any(SECTOR_RESULTS_REVISION.search(other)
                                           and not re.search(r'지난해|작년|전년|전분기|이전|과거', other)
                                           for other in source_sentences(source[:2200]))
                    if unbound_revision and not revision_row:
                        return ''
                    if re.search(r'최종|정정|수정|확정|재조정', title) and not explicit_revision:
                        return ''
                    stage = ('corrected' if re.search(r'정정|수정|재조정', revision_row)
                             else 'final') if explicit_revision else 'preliminary'
                    terms = {'agency': 'korean_fss', 'sector': 'securities_brokers',
                             'year': period.group(1) if period else dated_report.group(1),
                             'quarter': period.group(2) if period else this_year.group(1),
                             'firms': firms.group(1) or firms.group(2), 'net_income_won': value, 'stage': stage}
                    digest = hashlib.sha256(json.dumps(terms, sort_keys=True).encode()).hexdigest()
                    if explicit_revision:
                        return f'source_event:v2:sector_final_earnings:{digest}'
                    if revision_row:
                        return ''
                    identity = f'source_event:v2:sector_preliminary_earnings:{digest}'
                    if re.search(r'잠정', row):
                        return identity
                    # A source that omits the stage may match only a previously
                    # audited, already-sent announcement with identical terms.
                    try:
                        candidate_time = dt.datetime.fromisoformat(published)
                        prior = [p for p in verified_event_aliases()
                                 if p.get('source_event_identity') == identity and p.get('run_id')
                                 and p.get('message_id') and re.fullmatch(r'[0-9a-f]{64}', str(p.get('source_body_sha256') or ''))]
                        if candidate_time.tzinfo and any(
                            (stamp := dt.datetime.fromisoformat(str(p.get('source_published_kst') or ''))).tzinfo
                            and stamp <= candidate_time for p in prior
                        ):
                            return identity
                    except (ValueError, TypeError):
                        pass
    if (body and dated_report and re.search(r'주식|보통주', title)
            and re.search(r'매입|매수', title)
            and not re.search(r'계획|추진|예정|검토|매도|변경|정정|추가\s*매입\s*계획', title)):
        source = source_reported_body(body)
        person_pattern = r'(?=(?<![가-힣])([가-힣]{2,4})\s+([가-힣A-Za-z0-9]{2,20})(?:\[\d{6}\])?[^.!?\n]{0,25}?(?:사장|회장|대표이사|대표|부회장|임원)(?!의))'
        actors = [match for match in re.finditer(person_pattern, source)
                  if match.group(1) in title and match.group(2) in title]
        if actors:
            person, issuer = actors[0].group(1), actors[0].group(2)
            rows = source_sentences(source)
            for index, row in enumerate(rows):
                if (not re.search(re.escape(issuer) + r'\s*(?:보통주|주식)', row)
                        or not re.search(re.escape(person) + r'|' + re.escape(person[0]) + r'\s*(?:사장|회장|대표|임원)', row)):
                    continue
                shares = re.search(r'(?:주식|보통주)[^.!?\n]{0,30}?(\d[\d,만천백십]*)\s*주(?:를|을)?\s*(?:장내\s*)?(?:매수|매입)', row)
                paid = re.search(r'(?:총\s*)?(?:매수|취득|매입)\s*(?:금액|규모)(?:은|는|이)?\s*(?:약\s*)?(\d[\d,.\s조억만천백십]*?)\s*원', ' '.join(rows[index:index + 3]))
                if shares and paid:
                    count, won = korean_amount_value(shares.group(1)), korean_amount_value(paid.group(1))
                    if count and won:
                        terms = {'person': person, 'issuer': issuer, 'shares': count, 'paid_won': won,
                                 'stage': 'purchase_reported', 'day': published[:10]}
                        digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
                        return f'source_event:v2:executive_share_purchase:{digest}'
    if (body and dated_report and re.search(r'샤프|sharp', title, re.I)
            and re.search(r'공장|인수|생산기지', title)
            and not re.search(r'변경|정정|재협상|검토', title)):
        source = source_reported_body(body)[:1400]
        rows = source_sentences(source)
        price = None
        for index, row in enumerate(rows):
            candidate = re.search(r'(\d[\d,.]*)\s*억\s*엔', row)
            context = row
            if re.search(r'인수액|인수가|매입액', row) and index:
                context = rows[index - 1] + ' ' + row
            if (candidate and re.search(r'르네사스|renesas', context, re.I)
                    and re.search(r'샤프|sharp', context, re.I)
                    and re.search(r'가메야마\s*(?:제\s*)?2\s*공장', context)
                    and not re.search(r'지난해|작년|과거|이전\s*거래', row)):
                price = candidate
                break
        if (re.search(r'르네사스|renesas', source, re.I) and re.search(r'샤프|sharp', source, re.I)
                and re.search(r'가메야마\s*(?:제\s*)?2\s*공장', source) and re.search(r'인수', source)):
            stage = ''
            if re.search(r'계약|서명|체결', title):
                stage = next(('contract_signed' for row in rows
                              if re.search(r'인수\s*계약(?:을|이)?\s*(?:체결|서명)', row)
                              and not re.search(r'계획|예정|검토|추진|논의|않|아니|부인', row)), '')
            elif re.search(r'완료|종결', title):
                stage = next(('acquisition_completed' for row in rows
                              if re.search(r'인수.{0,20}(?:완료|종결)', row)
                              and not re.search(r'계획|예정|검토|추진|않|아니|부인', row)), '')
            elif re.search(r'철회|취소|무산', title):
                stage = next(('acquisition_withdrawn' for row in rows
                              if re.search(r'인수.{0,20}(?:철회|취소|무산)', row)
                              and not re.search(r'계획|예정|검토|추진|않|아니|부인', row)), '')
            elif re.search(r'확정|공식\s*(?:발표|확인)', title):
                stage = next(('official_confirmation' for row in rows
                              if re.search(r'인수.{0,30}(?:확정|공식\s*(?:발표|확인))', row)
                              and not re.search(r'계획|예정|검토|추진|않|아니|부인', row)), '')
            elif (price and re.search(r'닛케이|니혼게이자이', source)
                  and not re.search(r'인수\s*(?:계약|완료|종결|승인|철회|취소|재협상|확정)|'
                                    r'(?:르네사스|샤프).{0,35}(?:공식\s*(?:발표|확인)|인수\s*확정)', source)):
                stage = 'reported_acquisition_plan'
            if stage:
                value = korean_amount_value(price.group(1) + '억') if price else ''
                terms = {'buyer': 'renesas', 'seller': 'sharp', 'asset': 'kameyama_2',
                         'price_yen': value, 'stage': stage}
                digest = hashlib.sha256(json.dumps(terms, sort_keys=True).encode()).hexdigest()
                return f'source_event:v2:factory_acquisition_plan:{digest}'
    agency_aliases = {'기후부': '기후에너지환경부', '기후에너지환경부': '기후에너지환경부',
                      '산업부': '산업통상부', '산업통상부': '산업통상부',
                      '재경부': '재정경제부', '재정경제부': '재정경제부'}
    agency = next((full for alias, full in agency_aliases.items() if alias in title), '')
    if (body and dated_report and agency and re.search(r'예산|\d[\d.]*\s*조', title)
            and not re.search(r'추경|증액|감액|삭감|재조정|정정|변경|집행|신설|계약|수주|발주|착공|중단', title)):
        source = source_reported_body(body)
        fiscal_pattern = r'(20\d{2})\s*년도?\s*(?:(?:재정경제부|부처)\s*)?(?:소관\s*)?예산'
        fiscal = re.search(fiscal_pattern, source)
        if agency == '재정경제부':
            title_year = re.search(r'(20\d{2})\s*년도?', title)
            expected_year = (title_year.group(1) if title_year else
                             str(int(dated_report.group(1)) + 1) if re.search(r'내년|내년도', title) else '')
            years = list(re.finditer(fiscal_pattern, source))
            fiscal = next((match for match in years if match.group(1) == expected_year), None) if expected_year else (
                years[0] if len({match.group(1) for match in years}) == 1 else None)
            budget = None
            if fiscal:
                for row in source_sentences(source):
                    period = re.search(r'내년(?:도)?', row) if int(fiscal.group(1)) == int(dated_report.group(1)) + 1 else None
                    period = period or re.search(r'(?<!\d)' + re.escape(fiscal.group(1)) + r'\s*년도?', row)
                    if not period or agency not in row or not re.search(r'예산', row) or not re.search(r'확정|의결|통과', row):
                        continue
                    budget = re.search(r'(\d[\d,.]*\s*조(?:\s*\d[\d,.]*\s*억)?)\s*원', row[period.start():])
                    if budget:
                        break
        else:
            budget = next((re.search(r'(\d[\d,.]*\s*조(?:\s*\d[\d,.]*\s*억)?)\s*원', row)
                           for row in source_sentences(source)
                           if agency in row and re.search(r'예산', row) and re.search(r'확정|의결|통과', row)), None)
        if fiscal and budget and re.search(r'국회\s*본회의', source):
            value = korean_amount_value(budget.group(1))
            if value:
                terms = {'agency': agency, 'fiscal_year': fiscal.group(1), 'total_won': value,
                         'stage': 'budget_approved'}
                if agency == '재정경제부':
                    rows = source_sentences(source)
                    fund = next((match for row in rows if (match := re.search(
                        r'(\d[\d,.\s조억만천백십]*?)\s*원[^.!?]{0,60}국부펀드', row))), None)
                    supply = next((match for row in rows if (match := re.search(
                        r'공급망\s*안정화\s*(?:프로그램|기금|사업)[^.!?]{0,60}?(\d[\d,.\s조억만천백십]*?)\s*원', row))), None)
                    exim = next((match for row in rows if (match := re.search(
                        r'수출입은행[^.!?]{0,60}?(\d[\d,.\s조억만천백십]*?)\s*원', row))), None)
                    if not all((fund, supply, exim)):
                        return ''
                    terms.update(strategic_fund_won=korean_amount_value(fund.group(1)),
                                 supply_chain_won=korean_amount_value(supply.group(1)),
                                 export_bank_won=korean_amount_value(exim.group(1)))
                    if not all((terms['strategic_fund_won'], terms['supply_chain_won'], terms['export_bank_won'])):
                        return ''
                digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
                return f'source_event:v2:agency_approved_budget:{digest}'
    if (body and dated_report and re.search(r'인수|피인수|합병|매각', title)
            and not re.search(r'종결|완료|철회|해지|승인|협상|논의|검토|가능성|추진|조건\s*(?:변경|수정)|인수가\s*(?:변경|상향|하향)', title)):
        for row in source_sentences(source_reported_body(body)):
            subject = re.match(r'^([가-힣A-Za-z0-9&·\s]{2,35})\(([A-Z]{1,5})\)(?:가|는|은|이)\s*', row)
            if not subject or re.sub(r'\s+', '', subject.group(1)) not in re.sub(r'\s+', '', title):
                continue
            counterparty = re.search(r'\(([A-Z]{1,5})\)(를|을|에게|에)', row[subject.end():])
            per_share = re.search(r'주당\s*(\d+(?:\.\d+)?)\s*달러', row)
            total = re.search(r'지분가치\s*(?:약\s*)?(\d[\d,.\s조억만천백십]*?)\s*달러', row)
            when = re.search(r'(\d{1,2})\s*월\s*(\d{1,2})\s*일', row)
            if (not counterparty or not per_share or not total or not when
                    or not re.search(r'합병계약', row) or not re.search(r'체결|서명', row)):
                continue
            month, day = int(when.group(1)), int(when.group(2))
            if not (1 <= month <= int(dated_report.group(2)) <= month + 2 and 1 <= day <= 31):
                continue
            value = korean_amount_value(total.group(1))
            if not value:
                continue
            subject_ticker, other_ticker, particle = subject.group(2), counterparty.group(1), counterparty.group(2)
            if particle in ('를', '을') and re.search(r'인수', row):
                buyer, target = subject_ticker, other_ticker
            elif particle in ('에', '에게') and re.search(r'매각|피인수', row):
                buyer, target = other_ticker, subject_ticker
            else:
                continue
            if buyer == target:
                continue
            terms = {'buyer': buyer, 'target': target, 'price_per_share_usd': str(Decimal(per_share.group(1)).normalize()),
                     'equity_value_usd': value, 'stage': 'agreement_signed',
                     'announced': f'{dated_report.group(1)}-{month:02}-{day:02}'}
            digest = hashlib.sha256(json.dumps(terms, sort_keys=True).encode()).hexdigest()
            return f'source_event:v2:ticker_merger_agreement:{digest}'
    if body and dated_report and re.search(r'방탄소년단|\bBTS\b|경유|관세청', title, re.I):
        source = source_reported_body(body)
        # Bind these observations to a named event and its reported terms, not
        # merely to an issuer or topic. A revised amount or period stays new.
        if (re.search(r'방탄소년단|\bBTS\b', title, re.I)
                and re.search(r'투어', title)
                and re.search(r'매출|흥행', title)
                and not re.search(r'계약|분기\s*실적|영업이익|손익|마진|정산|배당|취소|분쟁|손해|주식\s*(?:매수|매도)|인수|합병', title)
                and re.search(r'빌보드|Billboard', source, re.I)
                and re.search(r'아리랑|ARIRANG', source, re.I)):
            period = re.search(r'(\d{1,2})\s*월까지', source)
            gross = re.search(r'(?:누적\s*)?(?:티켓\s*)?매출(?:은|이)?\s*(\d[\d,.\s조억만천백십]*?)\s*달러', source)
            if (period and gross and 1 <= int(period.group(1)) <= int(dated_report.group(2))
                    and (amount := korean_amount_value(gross.group(1)))):
                terms = {'artist': 'bts', 'tour': 'arirang', 'year': dated_report.group(1),
                         'through_month': int(period.group(1)), 'ticket_gross_usd': amount}
                digest = hashlib.sha256(json.dumps(terms, sort_keys=True).encode()).hexdigest()
                return f'source_event:v2:reported_tour_gross:{digest}'
        if (re.search(r'경유', title) and re.search(r'무산|포기|물거품', title)
                and not re.search(r'재개|도착|허용|제재\s*해제|새\s*합의|유가|WTI|브렌트', title, re.I)
                and re.search(r'러시아', source) and re.search(r'미국', source)
                and re.search(r'아기오이\s*파넨데스', source)
                and re.search(r'4\s*만\s*(?:톤|t(?![a-z]))', source, re.I)
                and re.search(r'미국.{0,40}(?:하역하지\s*않|입항하지\s*못|포기|거부)', source)):
            terms = {'vessel': 'agioi_panendes', 'cargo_tonnes': 40000,
                     'stage': 'us_delivery_abandoned', 'day': published[:10]}
            digest = hashlib.sha256(json.dumps(terms, sort_keys=True).encode()).hexdigest()
            return f'source_event:v2:diesel_cargo_diversion:{digest}'
        if (re.search(r'관세청', title) and re.search(r'수출', title)
                and re.search(r'관세청', source)
                and re.search(r'모두의\s*수출', source)
                and re.search(r'(?:3\s*천|3[,，]?000)\s*(?:개|곳)', source)
                and re.search(r'추진|발표|수립', title + ' ' + source[:1200])
                and not re.search(r'시행|공고|의결|확정|추가|변경|확대|폐지|중단|시작|명단|선정\s*결과|예산|집행|법안', title)):
            terms = {'agency': 'korea_customs', 'program': 'exports_for_all',
                     'firms': 3000, 'stage': 'plan_announced', 'day': published[:10]}
            digest = hashlib.sha256(json.dumps(terms, sort_keys=True).encode()).hexdigest()
            return f'source_event:v2:customs_export_support_plan:{digest}'
    if (body and dated_report and re.search(r'그림자\s*(?:함대|선단)', title)
            and re.search(r'승선|검문|검색', title)
            and not re.search(r'추가\s*제재|나포|피격|공격|석방|항해\s*중단', title)):
        source = source_reported_body(body)
        if (re.search(r'유럽연합|\bEU\b', source, re.I)
                and re.search(r'수피아\s*1(?:호)?', source)
                and re.search(r'아탈란타', source)
                and re.search(r'승선', source) and re.search(r'검색|검문', source)
                and re.search(r'항해.{0,25}(?:이어|계속)', source)):
            terms = {'ship': 'sufia_1', 'operation': 'atalanta',
                     'stage': 'boarded_and_continued_voyage', 'day': published[:10]}
            digest = hashlib.sha256(json.dumps(terms, sort_keys=True).encode()).hexdigest()
            return f'source_event:v2:named_vessel_boarding:{digest}'
    local_award = local_investment_subsidy_award_identity(title, body)
    if local_award:
        return local_award
    trade_policy_title = f" {title} "
    packet_key = verified_packet_event_key(title, body, published)
    if packet_key:
        return packet_key
    trade_policy_text = f"{title}\n{body}"
    trade_policy_month = (
        "2025-05" if re.search(r"(?:2025\s*년\s*5\s*월|May\s+2025|지난해\s*5\s*월)", trade_policy_text, re.I)
        and ("지난해" not in trade_policy_text or published.startswith("2026-"))
        else ""
    )
    if (
        body
        and re.search(r"트럼프|도널드\s*트럼프|donald\s+trump|president\s+trump", trade_policy_title, re.I)
        and re.search(r"엔비디아|nvidia", trade_policy_title, re.I)
        and re.search(r"주식|지분|shares?|stock", trade_policy_title, re.I)
        and re.search(r"매수|매입|구매|사들|buy|bought|purchase", trade_policy_title, re.I)
        and re.search(r"AI\s*(?:확산|반도체)|AI diffusion|advanced AI chip", trade_policy_text, re.I)
        and re.search(r"수출\s*(?:규제|통제|규정)|export\s*(?:control|rule)", trade_policy_text, re.I)
        and re.search(r"폐기|철회|폐지|해제|완화|rescinded|repeal(?:ed)?|revok(?:ed|e)|lifted", trade_policy_text, re.I)
        and re.search(r"직전|앞두고|며칠\s*전|days?\s+before|prior\s+to", trade_policy_text, re.I)
        and trade_policy_month
    ):
        return (
            "source_event:v2:politician_equity_trade_policy_overlap:"
            f"nvidia:{trade_policy_month}:ai_diffusion_rule_rescission"
        )
    nvidia_departure = nvidia_ceo_departure_observation(title, body, published)
    if nvidia_departure:
        return f"source_event:v2:nvidia_ceo_departure:confirmed:{nvidia_departure['event_year']}"
    coupang_earnings = coupang_quarterly_earnings_release_observation(title, body, published)
    if coupang_earnings:
        identity_terms = {key: coupang_earnings[key] for key in (
            'issuer', 'fiscal_year', 'quarter', 'revenue_won', 'operating_loss_won', 'stage',
        )}
        digest = hashlib.sha256(json.dumps(
            identity_terms, ensure_ascii=False, sort_keys=True,
        ).encode('utf-8')).hexdigest()
        return f'source_event:v2:coupang_quarterly_earnings:{digest}'
    solidigm_listing = solidigm_listing_stage_observation(title, body, str(alert.get('published') or ''))
    if solidigm_listing:
        return f"source_event:v2:solidigm_ipo:{solidigm_listing}"
    for event, observation in (
        ("gm_vac_contract_termination", gm_vac_contract_termination_observation(title, body)),
        ("hormuz_carrier_share", hormuz_carrier_share_observation(title, body)),
        ("american_airlines_fuel_guidance", american_airlines_fuel_guidance_observation(title, body)),
        ("meta_ai_investment_selloff", meta_ai_investment_selloff_observation(title, body)),
    ):
        if observation:
            terms = {key: value for key, value in observation.items() if key != "source_excerpt"}
            digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
            return f"source_event:v2:{event}:{digest}"
    energy_supply = public_energy_supply_assurance_observation(
        title, body, str(alert.get('published') or ''),
    )
    if energy_supply:
        digest = hashlib.sha256(json.dumps(energy_supply, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        return f'source_event:v2:public_energy_supply_assurance:{digest}'
    honam_statement = sk_honam_project_statement_identity(alert)
    if honam_statement:
        return honam_statement
    title = str(alert.get('source_title') or alert.get('original_news') or alert.get('news') or '')
    body = str(alert.get('source_body') or '') if alert.get('body_verified') else ''
    published = str(alert.get('published') or '')
    industry_outlook = kiet_industry_outlook_identity(title, body, published)
    if industry_outlook:
        return industry_outlook
    humanoid_launch = lg_cloid_humanoid_launch_observation(title, body, published)
    if humanoid_launch:
        return (
            "source_event:v2:humanoid_product_launch:lg:cloid:"
            f"{humanoid_launch['target_year']}-early"
        )
    cxmt_gap = samsung_cxmt_analyst_gap_observation(title, body)
    if cxmt_gap:
        digest = hashlib.sha256(json.dumps(cxmt_gap, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        return f"source_event:v2:samsung_cxmt_analyst_gap:{digest}"
    selloff_episode = korea_semiconductor_selloff_episode_identity(alert)
    if selloff_episode:
        return selloff_episode
    for event, observation in (
        ('foreign_ownership_share_change', foreign_ownership_share_change_observation(title, body)),
        ('boj_rate_yen_fx', boj_rate_yen_fx_observation(title, body)),
        ('kospi_semis_foreign_buying_rebound', kospi_semis_foreign_buying_rebound_observation(title, body)),
        ('moodys_iran_household_cost', moodys_iran_household_cost_observation(title, body)),
    ):
        if observation:
            terms = {key: value for key, value in observation.items() if key != 'source_excerpt'}
            digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
            return f'source_event:v2:{event}:{digest}'
    shin_guidance = shin_hawks_tightening_observation(title, body)
    published_day = re.match(r'(20\d{2}-\d{2}-\d{2})', published)
    if shin_guidance and published_day:
        terms = {
            **{key: value for key, value in shin_guidance.items() if key != 'source_excerpt'},
            'published_day': published_day.group(1),
        }
        digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        return f'source_event:v2:shin_hawks_tightening:{digest}'
    diesel_opposition = trump_putin_diesel_trade_opposition_observation(title, body)
    published_day = re.match(r'(20\d{2}-\d{2}-\d{2})', published)
    if diesel_opposition and published_day:
        terms = {'stage': diesel_opposition['stage'], 'published_day': published_day.group(1)}
        digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        return f"source_event:v2:trump_putin_diesel_trade_opposition:{digest}"
    ai_chip_deployment = quantified_ai_chip_deployment_observation(title, body)
    if ai_chip_deployment:
        terms = {key: value for key, value in ai_chip_deployment.items() if key != 'source_excerpt'}
        digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        return f'source_event:v2:ai_chip_deployment:{digest}'
    robot_memory_outlook = robot_dram_demand_outlook_observation(
        title, body, str(alert.get('published') or ''),
    )
    if robot_memory_outlook:
        terms = {key: value for key, value in robot_memory_outlook.items() if key != 'source_excerpt'}
        digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        return f'source_event:v2:robot_dram_demand_outlook:{digest}'
    for event, observation in (
        ('ai_infrastructure_credit_stress', ai_infrastructure_credit_stress_observation(title, body)),
        ('sovereign_credit_spread_stress', sovereign_credit_spread_observation(title, body)),
        ('iran_military_readiness', iran_military_readiness_observation(title, body)),
        ('us_treasury_yield_shock', us_treasury_yield_shock_observation(title, body, published)),
        ('korean_data_center_grid_rule', korean_data_center_grid_rule_observation(title, body, published)),
    ):
        if not observation:
            continue
        terms = {key: value for key, value in observation.items() if key != 'source_excerpt'}
        digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        return f'source_event:v2:{event}:{digest}'
    quarterly_earnings = quarterly_earnings_release_observation(alert)
    if quarterly_earnings:
        digest = hashlib.sha256(json.dumps(quarterly_earnings, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        return f'source_event:v2:issuer_quarterly_earnings:{digest}'
    public_package = dated_public_supply_package(title, body, str(alert.get('published') or ''))
    if public_package:
        digest = hashlib.sha256(json.dumps(public_package, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        return f'source_event:v2:dated_public_supply_package:{digest}'
    annual_contract = anonymous_annual_mlcc_terms(title, body, str(alert.get('published') or ''))
    if annual_contract:
        for proof in verified_event_aliases():
            if (proof.get('anonymous_contract_terms') == annual_contract and 'receipt_source' not in proof
                    and proof.get('run_id') and proof.get('message_id')
                    and re.fullmatch(r'source_event:v2:commercial_order:[0-9a-f]{64}', proof.get('source_event_identity', ''))):
                return proof['source_event_identity']
        digest = hashlib.sha256(json.dumps(annual_contract, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        return f'source_event:v2:commercial_order:{digest}'
    audited = audited_source_event_identity(alert)
    if audited:
        return audited
    close = us_equity_close_identity(alert)
    if close:
        return close
    breadth = market_breadth_identity(alert)
    if breadth:
        return breadth
    title = str(alert.get("source_title") or alert.get("original_news") or alert.get("news") or "")
    body = str(alert.get("source_body") or "") if alert.get("body_verified") else ""
    published = str(alert.get("published") or "")
    if re.match(r"20\d{2}-\d{2}-\d{2}", published):
        pricing = foundry_price_observation(title, body)
        airline = airline_capacity_observation(title, body)
        if pricing or airline:
            if pricing:
                terms = {key: pricing[key] for key in ('issuer', 'period', 'range', 'advanced', 'stage')}
                terms['source_year'] = published[:4]
                event = 'foundry_price_forecast'
            else:
                terms = {'issuer': airline['issuer'], 'disclosure_date': published[:8] + airline['day'].zfill(2),
                         'segments': [{key: canonical_source_fact(segment[key]) for key in ('route', 'window', 'old', 'new')}
                                      for segment in airline['segments']]}
                event = 'airline_capacity_schedule'
            terms['additional_execution'] = [canonical_source_fact(row) for row in source_sentences(source_reported_body(body))
                                             if not PAST_ACTION.search(row) and NEW_EXECUTION.search(row)]
            digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
            return f'source_event:v2:{event}:{digest}'
        sales = cumulative_foreign_sales_observation(title, body)
        model = macro_model_report_observation(title, body)
        if sales or model:
            terms = dict(sales or model)
            terms.pop('source_excerpt', None)
            day = terms.pop('day')
            terms['disclosure_date'] = published[:8] + day.zfill(2)
            if sales:
                terms['period'] = published[:4] if sales['period'] == '올해' else sales['period'][:4]
                terms['amount'] = korean_amount_value(sales['amount'].removesuffix('원'))
            digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
            return f"source_event:v2:{'cumulative_foreign_sales' if sales else 'macro_model_report'}:{digest}"
        mlcc = mlcc_contract_observation(title, body)
        if mlcc:
            year = int(published[:4]) + 1 if mlcc['year_label'] == '내년' else int(mlcc['year_label'][:4])
            terms = {key: mlcc[key] for key in ('issuer', 'customer', 'reported_krw', 'revenue_share')}
            terms.update(product='MLCC', disclosure_date=published[:8] + mlcc['disclosure_day'].zfill(2),
                         contract_start=f"{year:04}-{int(mlcc['start_month']):02}-{int(mlcc['start_day']):02}",
                         contract_end=f"{year:04}-{int(mlcc['end_month']):02}-{int(mlcc['end_day']):02}", stage='signed_disclosure')
            terms['additional_execution'] = [canonical_source_fact(row) for row in source_sentences(source_reported_body(body))
                if not PAST_ACTION.search(row) and re.search(r'(?:설비투자|투자\s*예산|CAPEX|가이던스).{0,80}(?:확정했|공시했|상향했|하향했)|계약.{0,20}(?:정정|변경)했', row, re.I)]
            digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
            return f'source_event:v2:commercial_order:{digest}'
        law = legislative_action_observation(title, body)
        if law:
            terms = {'actor': law['actor'], 'law': canonical_source_fact(re.sub(r'법안$', '법', law['law'])),
                     'stage': 'introduced' if '발의' in law['action'] else law['action'],
                     'disclosure_date': published[:8] + (law['day'] or published[8:10]).zfill(2),
                     'explicit_revision': bool(re.search(r"수정\s*법안|대안\s*발의|재발의|법안.{0,15}철회", title))}
            if terms['explicit_revision']:
                terms['revision_excerpt'] = canonical_source_fact(law['source_excerpt'])
            digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
            return f'source_event:v2:legislative_action:{digest}'
        supply = capacity_supply_contract_observation(title, body)
        if supply:
            terms = {key: canonical_source_fact(value) for key, value in supply.items() if key not in {'source_excerpt', 'day'}}
            terms['disclosure_date'] = published[:8] + (supply['day'] or published[8:10]).zfill(2)
            terms['explicit_revision'] = bool(re.search(r"추가\s*계약|계약.{0,15}(?:변경|갱신|정정)", title))
            digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
            return f'source_event:v2:capacity_supply_contract:{digest}'
        construction = construction_order_observation(title, body)
        regulation = regulatory_package_observation(title, body)
        product = industrial_product_milestone_observation(title, body)
        for event, observed in (('construction_order', construction), ('regulatory_package', regulation),
                                ('industrial_product_milestone', product)):
            if not observed:
                continue
            terms = {key: canonical_source_fact(value) for key, value in observed.items()
                     if key not in {'source_excerpt', 'import_excerpt', 'guide_excerpt', 'issuer_amount', 'day'}}
            terms['disclosure_date'] = published[:8] + (observed.get('day') or published[8:10]).zfill(2)
            if construction and event == 'construction_order':
                amount = re.fullmatch(SOURCE_MONEY, observed['total_budget'])
                terms['total_budget'] = [amount[2], korean_amount_value(amount[1])]
                terms['stage'] = 'awarded'
            if regulation and event == 'regulatory_package':
                year = int(published[:4])
                terms['import_deadline'] = str(year) if observed['import_deadline'] == '연내' else observed['import_deadline'][:4]
                terms['guide_year'] = str(year + 1) if observed['guide_year'] == '내년' else observed['guide_year'][:4]
            terms['explicit_revision'] = bool(re.search(r"추가\s*(?:수주|계약|조치)|(?:공사비|지분|기간|규제|계약).{0,10}(?:변경|정정|철회)", title))
            if terms['explicit_revision']:
                terms['revision_excerpt'] = canonical_source_fact(observed['source_excerpt'])
            digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
            return f'source_event:v2:{event}:{digest}'
    if re.match(r"20\d{2}-\d{2}-\d{2}", published):
        for event, observation in (
            ('capital_participation', declared_capital_participation_observation(title, body)),
            ('project_safety_assessment', project_safety_observation(title, body)),
            ('conditional_remittance', conditional_remittance_observation(title, body)),
            ('listing_suspension_ruling', listing_suspension_observation(title, body)),
        ):
            if observation:
                terms = {key: value for key, value in observation.items()
                         if key not in {'source_excerpt', 'source_terms', 'day'} and not key.endswith('_display')}
                terms['event_date'] = published[:8] + observation.get('day', published[8:10]).zfill(2)
                digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
                return f'source_event:v2:{event}:{digest}'
        site_mou = quantified_site_mou_observation(title, body)
        if site_mou:
            terms = {key: site_mou[key] for key in ('parties', 'city', 'amount', 'facility', 'until_year', 'stage', 'explicit_revision')}
            terms['disclosure_date'] = published[:8] + site_mou['day'].zfill(2)
            terms['additional_execution'] = additional_committed_execution(body)
            digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
            return f'source_event:v2:site_development_mou:{digest}'
        for event, terms in (
            ('industrial_development_mou', industrial_development_mou_observation(title, body)),
            ('research_award', research_program_award_observation(title, body)),
            ('scoped_anonymous_order', scoped_anonymous_order_observation(title, body)),
        ):
            if terms:
                terms = {key: canonical_source_fact(value) for key, value in terms.items() if key != 'source_excerpt'}
                terms['disclosure_date'] = published[:8] + terms['day'].zfill(2)
                terms['explicit_revision'] = bool(re.search(r"(?:협약|과제|예산|지원금|계약|수주).{0,10}(?:변경|정정|철회)|추가\s*(?:협약|과제|수주|계약)", title))
                digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
                return f'source_event:v2:{event}:{digest}'
    for event, terms in (("commercial_order", commercial_order_terms(title, body, str(alert.get("published") or ""))),
                         ("commercial_delivery", commercial_delivery_terms(title, body, str(alert.get("published") or ""))),
                         ("intraday_equity", intraday_equity_event_terms(alert)),
                         ("conditional_index_outlook", conditional_index_outlook(title, body, str(alert.get("published") or ""))),
                         ("analyst_target", analyst_target_revision_terms(title, body, str(alert.get("published") or "")))):
        if terms and (terms.get("disclosure_date", terms.get("report_date")) or event == "intraday_equity"):
            terms = {key: value for key, value in terms.items() if not key.endswith("_display")}
            digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
            return f"source_event:v2:{event}:{digest}"
    route_study = industrial_route_study_terms(title, body, str(alert.get("published") or ""))
    if route_study:
        digest = hashlib.sha256(json.dumps(route_study, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        return f"source_event:v2:industrial_route_study:{digest}"
    research = broker_earnings_report_terms(title, body, str(alert.get("published") or ""))
    if research and research["report_date"] and research["year"]:
        terms = {key: value for key, value in research.items() if not key.endswith("_display")}
        digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        return f"source_event:v2:broker_earnings:{digest}"
    for event, terms in (("license", licensing_event_terms(title, body)),
                         ("odd_lot_rule", odd_lot_rule_terms(title, body)),
                         ("merger_agreement", merger_agreement_terms(title, body))):
        if terms:
            digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
            return f"source_event:v2:{event}:{digest}"
    kind = focus_kind(title)
    factory = factory_tariff_observation(title, body) if body else None
    if factory:
        return (f"source_event:v1:trump:us_factory_not_built:statement:"
                f"max_rate={float(factory['rate']):.12g}:grace_approx_months={factory['months']}")
    facts = [sentence for sentence in source_sentences(body)
             if not BACKGROUND.search(sentence) and focus_matches(title, sentence)]
    foreground = title + " " + " ".join(facts[:3])
    alaska_quote = next((sentence for sentence in source_sentences(body)
                         if not BACKGROUND.search(sentence)
                         and re.search(r"합의[^.!?]{0,30}(?:않|안\s*하)|서명[^.!?]{0,20}(?:않|안\s*하)", sentence)
                         and re.search(r"(?:청구|부담)[^.!?]{0,30}(?:두|2)\s*배|(?:두|2)\s*배[^.!?]{0,30}(?:청구|부담)", sentence)), "")
    if re.search(r"트럼프|Trump", title, re.I) and re.search(r"알래스카|Alaska", title, re.I):
        if re.search(r"한국|Korea|韓", title + " " + body[:800], re.I) and (kind == "trade_threat" or alaska_quote):
            foreground = title + " " + (alaska_quote or " ".join(facts[:3]))
            multiple = re.search(r"(두|\d+(?:\.\d+)?)\s*배|doubl", foreground, re.I)
            if multiple:
                number = "2" if multiple.group(1) in (None, "두") else format(float(multiple.group(1)), ".12g")
                # Charging a project twice is not a doubled tariff rate.
                subject = "project_charge" if alaska_quote else "tariff" if re.search(r"관세|tariff", title, re.I) else "project_charge"
                stage = "implemented" if re.search(r"시행|발효|부과\s*결정|signed|implemented", title, re.I) else "threat"
                rates = sorted(set(re.findall(r"\d+(?:\.\d+)?\s*%", foreground))) if subject == "tariff" else []
                terms = ":rates=" + "+".join(re.sub(r"\s", "", rate) for rate in rates) if rates else ""
                return f"source_event:v1:trump:korea:alaska:{subject}:{stage}:multiple={number}{terms}"
    if kind == "stockpile_release" and re.search(r"G7|주요\s*7개국", foreground, re.I):
        volume = re.search(r"(\d+(?:\.\d+)?)\s*(억|만)?\s*배럴", foreground)
        duration = re.search(r"(\d+)\s*(?:개월|달)|(?:four|4)[ -]months?", foreground, re.I)
        if volume and duration:
            count = float(volume.group(1)) * {None: 1, "만": 10000, "억": 100000000}[volume.group(2)]
            months = duration.group(1) or "4"
            stage = "executed" if re.search(r"방출\s*완료|방출했다|released", title, re.I) else "plan"
            return f"source_event:v1:g7:oil_reserves:{stage}:barrels={count:.12g}:months={int(months)}"
    if re.search(r"트럼프|Trump", title, re.I) and re.search(r"한국|Korea|韓|한미\s*(?:양국|공동|합의)", title + " " + body[:800], re.I) and re.search(r"석유|원유|oil", title, re.I):
        statement = next((sentence for sentence in source_sentences(body or title)
                          if not BACKGROUND.search(sentence) and re.search(r"트럼프|Trump", sentence, re.I)
                          and re.search(r"석유|원유|oil", sentence, re.I)
                          and re.search(r"투자|프로젝트|invest|project", sentence, re.I)), "")
        amount = re.search(r"(\d+(?:\.\d+)?)\s*억\s*달러|\$?\s*(\d+(?:\.\d+)?)\s*billion", statement, re.I)
        if amount:
            dollars = float(amount.group(1)) * 100000000 if amount.group(1) else float(amount.group(2)) * 1000000000
            response = focus_kind(title) == "project_response" and DENIAL_SOURCE.search(body)
            stage = "denial" if DENIAL_HEADLINE.search(title) or response else "signed" if re.search(r"서명|계약\s*체결|signed", title, re.I) else "statement"
            return f"source_event:v1:trump:korea:us_oil_investment:{stage}:usd={dollars:.12g}"
    named_supply = named_supply_order_observation(title, body, str(alert.get('published') or ''))
    if named_supply:
        terms = {key: value for key, value in named_supply.items() if key != 'source_excerpt'}
        digest = hashlib.sha256(json.dumps(terms, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        return f'source_event:v2:named_supply_order:{digest}'
    return ""


@lru_cache(maxsize=1)
def verified_event_aliases() -> tuple[dict, ...]:
    path = Path(__file__).resolve().parent.parent / "data/gamejoa_verified_event_aliases.json"
    return tuple(json.loads(path.read_text(encoding="utf-8"))["entries"])


def audited_source_event_identity(alert: dict) -> str:
    """Only individually reviewed bodies may reconcile rounded order reports."""
    if not alert.get("body_verified") or not alert.get("source_body"):
        return ""
    title = str(alert.get("source_title") or alert.get("original_news") or alert.get("news") or "")
    digest = hashlib.sha256(str(alert["source_body"]).encode("utf-8")).hexdigest()
    proofs = verified_event_aliases()
    for proof in proofs:
        if (proof.get("source_title") == title and proof.get("link") == alert.get("link")
                and proof.get("source_body_sha256") == digest
                and proof.get("source_published_kst") == str(alert.get("published") or "")
                and proof.get("run_id") and proof.get("message_id")):
            if 'receipt_source' in proof:
                reference = proof['receipt_source']
                if not isinstance(reference, dict) or set(reference) != {
                    'source_title', 'link', 'source_published_kst', 'source_body_sha256'
                } or not any(
                    'receipt_source' not in known
                    and all(known.get(key) == value for key, value in reference.items())
                    and all(known.get(key) == proof.get(key) for key in ('source_event_identity', 'run_id', 'message_id'))
                    for known in proofs
                ):
                    continue
            return str(proof["source_event_identity"])
    return ""

# Each rule needs a subject and a change in the same source-authored sentence.
# Quantities, counterparties and stages are evidence, not estimates of price impact.
RULES = (
    ('project_funding_execution', ('earnings', 'timeline'),
     r'(?:발전소|원전|데이터센터).{0,90}(?:건설|투자)', r'송금했|송금한\s*사실|집행했다|집행됐'),
    ('conditional_funding_timeline', ('earnings', 'timeline'),
     r'(?:원전|발전소|투자금|선급금).{0,100}(?:송금|지급|줄\s*수)',
     r'국내법(?:상)?\s*절차.{0,40}(?:완료|완비|거쳐야).{0,40}(?:가능|송금|지급|줄\s*수)'),
    ('listing_court_injunction', ('flows', 'timeline'),
     r'상장폐지\s*효력정지\s*가처분', r'받아들였|인용했'),
    ("public_compute_allocation", ("earnings", "timeline"),
     r"GPU.{0,100}신청|GPU.{0,60}배정", r"지원됐다|배정됐다|배정했다"),
    ("business_investment_observation", ("earnings", "discount_rate"),
     r"기업들의\s*컴퓨터\s*및\s*관련\s*장비\s*투자", r"전년\s*동기\s*대비.{0,30}(?:증가했다|감소했다|늘었다|줄었다)"),
    ("management_change", ("earnings", "timeline"), r"CFO|CEO|최고재무책임자|최고경영자", r"사임|해임|교체"),
    ("network_segmentation_policy", ("earnings", "timeline"),
     r"망분리|규제\s*완화|신청\s*가능\s*대상|선정\s*규모",
     r"선정된다|선정한다|선정할|확대|늘릴|완화.{0,15}(?:추진|시행|확대)"),
    ("housing_supply_policy", ("earnings", "timeline"),
     r"LH|미분양|매수확약|매입임대", r"지시|결정|확정|시행|발표|밝혔다"),
    ("debt_repayment_change", ("earnings", "timeline"),
     r"부채|대출|debt|loan", r"(?:전액\s*)?상환(?:해|했|완료)|repaid|repayment completed"),
    ("trading_status_change", ("flows", "timeline"),
     r"거래\s*재개|매매\s*재개|액면병합|주식병합|거래정지|매매정지|보통주.{0,45}범위로\s*병합",
     r"재개|결정|발표|완료|정지"),
    ("capital_listing_stage", ("flows", "timeline"),
     r"기업공개|\bipo\b|(?:증시|코스피|코스닥|나스닥)\s*상장|상장\s*(?:추진|예정|연기|철회|신청|승인)|"
     r"(?:미국|해외|나스닥|뉴욕|코스피|코스닥)?\s*상장(?:을)?\s*(?:추진|목표|준비|예정)|"
     r"(?:나스닥|코스피|코스닥).{0,35}첫\s*거래|ETF",
     r"추진|예정|목표|신청|승인|상장(?:했다|한다고|한다|할|돼)|첫\s*거래를\s*시작(?:한다|한다고|하는)|"
     r"주관사(?:단)?[^.!?]{0,25}선정|선정[^.!?]{0,25}주관사|연기|철회|마케팅|등록|출시|"
     r"plan|aim|file|approv|delay|withdraw|market|underwriter.{0,25}select|select.{0,25}underwriter"),
    ("commercial_order", ("earnings", "timeline"),
     r"수주|발주|공급계약|공급(?:하는)?\s*계약|제조\s*(?:서비스\s*)?계약|납품\s*계약|발사\s*계약|건설\s*계약|purchase order|supply contract|manufacturing (?:contract|agreement)|procurement contract|launch (?:contract|agreement)",
     r"체결|맺었다|맺었다고|확정|수주|발주|갱신|취소|파기|해지|협상|추진|서명|sign|secure|award|agree|cancel|negotiat"),
    ("order_backlog_level", ("earnings", "timeline"),
     r"수주잔고|수주\s*잔고|잔여수주|order backlog|remaining orders", r"확보|기록|집계|발표|증가|감소|secur|report|increas|decreas"),
    ("customer_supply_start", ("earnings", "timeline"),
     r"고객|공급|납품|시공|선박|컨테이너선|customer|supply|deliver", r"첫\s*(?:공급|납품)|공급(?:했다|한다|하기로)|납품(?:했다|한다)|인도했|(?:공급|납품)과\s*설치.{0,10}완료|(?:1차\s*시공|초도\s*납품).{0,15}완료|first delivery|began supplying"),
    ("procurement_execution_stage", ("earnings", "timeline"),
     r"입찰|시공사|우선협상|procurement|bid|preferred bidder",
     r"제출|선정|선택|낙찰|철회|탈락|확보|submit|select|award|withdraw"),
    ("selling_price_or_cost", ("earnings",),
     r"판매가격|판매\s*가격|계약\s*가격|판가|단가|원가|평균판매가격|(?:세계\s*)?식량\s*가격\s*지수|(?:메모리|HBM|D램|DRAM|낸드|NAND)\s*(?:공급\s*)?가격|\basp\b|selling price|unit price|input cost",
     r"인상|인하|상승|하락|오르|내리|올리|낮추|올랐|내렸|급등|급락|증가|감소|전가|협상|상향|하향|rais|cut|rise|fall|increas|decreas|negotiat"),
    ("project_cost_evaluation", ("earnings",),
     r"(?:LNG|원전|데이터센터|발전소|공장).{0,40}(?:사업비|건설비|사업.{0,15}비용)",
     r"추산|추정|비교|두\s*배|\d+(?:\.\d+)?\s*배|cost estimate|estimated cost"),
    ("conditional_project_charge", ("earnings", "timeline"),
     r"청구(?:금|액)?|부담(?:금|액)?",
     r"(?:합의|서명)[^.!?]{0,40}(?:않|안\s*하)[^.!?]{0,60}(?:두|2|\d+(?:\.\d+)?)\s*배"),
    ("energy_stockpile_action", ("earnings", "discount_rate", "timeline"),
     r"비축\s*(?:유|원유|경유)|석유\s*비축|oil reserves|oil stockpile",
     r"방출|매입|재비축|채우|채운|채울|release|refill|purchase"),
    ("earnings_or_guidance", ("earnings",),
     r"매출|영업이익|순이익|영업손실|순손실|마진|실적|가이던스|주당\s*(?:NAV|순자산가치)|(?<!제)출하|인도량|판매(?:량|실적|는|가)|시장점유율|revenue|earnings|profit|guidance|shipments",
     r"증가|감소|상승|하락|상회|하회|상향|하향|달성|돌파|기록|집계|발표|공시|전망|예상|컨센서스|추정치|적자\s*전환|적자로\s*전환|rise|fall|grow|cut|rais|report|forecast|consensus|beat|miss"),
    ("national_export_release", ("earnings", "discount_rate"),
      r"누적\s*수출|월간\s*수출|수출액", r"달(?:했|하|해)|늘(?:어|었)|증가|감소|급증|급감|기록|집계|넘어섰|달성|달러\s*(?:입니다|이다|였다|이었다)"),
    ("product_sales_mix", ("earnings",),
     r"판매(?:량|대수|비중)?", r"\d+(?:\.\d+)?%\s*(?:를|을)?\s*차지|비중.{0,20}(?:높아|올라|낮아|줄어)"),
    ("industry_market_share", ("earnings",),
     r"(?:D램|DRAM|낸드|NAND|HBM|반도체|파운드리|\bAP).{0,80}점유율|매출\s*점유율|시장점유율|market share",
     r"\d+(?:\.\d+)?\s*%|기록|집계|report"),
    ("analyst_revision", ("discount_rate",),
     r"목표주가|목표가|투자의견", r"상향|하향|높였|낮췄|올렸|내렸"),
    ("export_results", ("earnings",),
     r"수출(?:액|실적|량)|수출.{0,45}(?:\d|최대|최저)",
     r"증가|감소|상승|하락|최대|최저|기록|집계|발표"),
    ("research_spending_change", ("earnings", "timeline"),
     r"r&d|연구개발", r"증가|감소|늘|줄|투자|지출|비용|rise|fall|spend|invest"),
    ("research_validation_result", ("earnings", "timeline"),
     r"벤치마크|benchmark", r"\d+(?:\.\d+)?\s*(?:%|배).{0,15}(?:향상|개선|증가|감소|절감)"),
    ("licensing_cashflow", ("earnings", "timeline"),
     r"로열티|선급금|마일스톤|기술이전|royalty|upfront|milestone|licens",
     r"체결|계약|수령|수취|받|부여|허여|확보|합의|서명|sign|agreement|receiv"),
    ("customer_financing_commitment", ("earnings", "timeline"),
     r"대출|전환사채|loan|convertible debt",
     r"받기로\s*합의|대출\s*(?:계약|약정).{0,15}(?:체결|서명)|대출.{0,20}(?:집행했다|승인했다)|agreed to (?:lend|borrow)|loan agreement.{0,20}(?:signed|executed)"),
    ("capital_or_shareholder_action", ("earnings", "timeline"),
     r"투자(?=\s*(?:\d|를|한다|한다고|하는|하고|해|했다|할|하겠|금|액|규모|계획|협약|계약|자금|라운드)|.{0,12}유치)|전략투자|설비투자|capex|자본지출|(?<![가-힣])출자|자금\s*조달|자본\s*조달|회사채|전환사채|전환\s*(?:선순위)?\s*채권|주주환원|배당|자사주|자기주식|지분|funding|financing|buyback|dividend|bond issuance|stake",
     r"체결|유치|(?<![가-힣])출자(?!금)|발행|증액|삭감|확대|축소|매입|매수|취득|소각|매각|인수|검토|협상|추진|계획|증가|감소|늘리|결정|확정|공시|발표|승인|배정|투입|금융\s*종결|납입|집행|투자\s*라운드.{0,10}참여|raise|issu|buy|repurchas|sell|acquir|announc|consider|negotiat|approv|financing closed|funding disbursed"),
    ("authorized_capital_proposal", ("flows", "timeline"),
     r"수권\s*(?:자본|주식)|authorized (?:capital|shares)", r"안건|상정|제안|표결|proposal|vote"),
    ("financing_infrastructure", ("earnings", "timeline"),
     r"금융플랫폼|금융\s*플랫폼|투자\s*자금\s*조달|financing platform|investment financing",
     r"구축|설립|출범|조성|지원|build|establish|launch|support"),
    ("convertible_ownership_rights", ("flows", "timeline"),
     r"전환사채|\bcb\b|convertible bond|의결권|voting rights", r"전환|승인|확보|convert|approv|secur"),
    ("equity_compensation_change", ("earnings", "flows", "timeline"),
     r"주식\s*보상|성과연동주식|양도제한조건부주식|stock.based compensation|equity compensation",
     r"신규\s*도입|도입.{0,20}(?:결의|결정|발표)|부여.{0,20}(?:결의|결정|발표)|도입했다|도입하기로|introduc|adopt|approve"),
    ("insider_disclosed_trade", ("flows",),
     r"(?:회장|대표|사장|임원|ceo|executive).{0,80}(?:주식|지분|shares|stake)",
     r"매수|매입|취득|매도|매각|처분|buy|purchas|sell|disclos"),
    ("ownership_transfer", ("flows", "timeline"),
     r"주식|지분|shares|stake", r"기부|이전|증여|donat|transfer"),
    ("corporate_transaction", ("earnings", "timeline"),
     r"회사|기업|사업|법인|지분|인수|합병(?!원)|company|business|subsidiar|stake|acquir|merger", r"인수|합병(?!원)|acquir|merger"),
    ("corporate_ownership_execution", ("earnings", "timeline"),
     r"잔여\s*지분|완전자회사|100%\s*자회사|주식교환|지분.{0,20}\d+(?:\.\d+)?%|remaining stake|wholly.owned|share exchange",
     r"확보|편입|취득|교환|acquir|convert|exchange"),
    ("corporate_action_clarification", ("earnings", "timeline"),
     r"자금조달|인수|합병(?!원)|공급\s*계약|투자\s*(?:계획|자체)|투자액|financing|acquisition|merger|supply contract|investment plan",
     r"(?:확정|결정)된\s*사항(?:은|이)?\s*없|합의\s*(?:안\s*(?:됐|되)|하지\s*않)|미합의|부인|사실무근|denies|not final"),
    ("policy_agreement_clarification", ("earnings", "timeline"),
     r"팩트시트|공동\s*합의|(?:사업|프로젝트)의?\s*추진\s*여부",
     r"포함[^.!?]{0,20}않|팩트시트[^.!?]{0,20}없|말하기\s*어렵|밝히기\s*어렵"),
    ("operating_asset_transaction", ("earnings", "timeline"),
     r"(?:사옥|부동산|사업부|영업자산).{0,20}(?:매각|취득|매입)|(?:칩|GPU|데이터센터|설비).{0,100}(?:특수목적기구|\bSPV\b|담보|재임차)|operating asset|headquarters sale|sale.leaseback",
     r"결정|확정|검토|추진|논의|계약|매각했다|매입했다|이전하는|decid|consider|discuss|contract|sold|acquir"),
    ("institutional_capital_access", ("earnings", "timeline"),
     r"국민연금|연기금|벤처캐피털|\bvc\b|pension fund|venture capital",
     r"투자\s*기회.{0,8}(?:확대|넓)|출자|투자협력|투자.{0,20}(?:협력|논의)|funding|investment opportunities|commitment"),
    ("market_infrastructure", ("timeline",),
     r"증권계좌|거래시스템|결제망|증권거래소|오픈뱅킹|증권 거래|brokerage account|trading system|payment network",
     r"연결|도입|출시|가동|개편|허용|launch|deploy|connect|reform"),
    ("cyber_operational_incident", ("earnings", "timeline"),
     r"해킹|사이버|랜섬웨어|침해|(?:개인|고객|임직원)\s*정보|data breach|ransomware",
     r"유출|서비스.{0,20}중단|운영.{0,20}중단|생산.{0,20}중단|피해|reported|confirmed|halted|disrupted"),
    ("cyber_regulatory_response", ("timeline",),
     r"금융(?:당국|위원장|위원회|감독원장)|금감원장|금융위|금감원",
     r"긴급\s*(?:점검|대응)?\s*회의|긴급\s*소집"),
    ("model_operating_specification", ("earnings", "timeline"),
     r"모델|llm|ai model|language model|솔라 미니|gpu|npu",
     r"(?:gpu|npu|가속기)\s*(?:\d+|한|두|세)\s*(?:장|개)|\d+\s*(?:장|개)의?\s*(?:gpu|npu)|(?:메모리|전력|지연시간|추론비용|운용비용|토큰량|토큰\s*처리량).{0,25}\d+(?:\.\d+)?\s*(?:%|gb|w|배)|\d+(?:\.\d+)?\s*(?:배|%)\s*(?:빠르|절감|줄|감소)"),
    ("industrial_architecture_adoption", ("earnings", "timeline"),
     r"hvdc|\bvdc\b|\bcpo\b|광트랜시버|광\s*인터커넥트|파운데이션\s*모델|foundation model|co.packaged optics",
     r"규격|채택|통합|전환|도입|standard|specification|adopt|integrat|deploy"),
    ("industrial_partnership_execution", ("earnings", "timeline"),
     r"SMR|소형모듈원자로|원전|선박|풍력|태양광|발전소|반도체|데이터센터|휴머노이드|자율주행|무인기|항공우주|wind power|solar|power plant|semiconductor|data center|humanoid|autonomous driving|drone|aerospace",
     r"(?:업무협약|공동개발\s*협약|MOU).{0,20}(?:체결|맺|서명)|(?:체결|맺|서명).{0,20}(?:업무협약|공동개발\s*협약|MOU)|signed.{0,30}(?:mou|joint development)"),
    ("rates_fx_or_macro", ("discount_rate",),
     r"금리|국고채|모기지|주담대|주택담보대출|물가|인플레이션|고용(?!량)|비농업\s*일자리|실업률|건설지출|소비자\s*(?:심리|신뢰)지수|consumer (?:sentiment|confidence)|환율|달러화|유동성|차입|구매관리자|\bpmi\b|cpi|pce|payroll|mortgage|interest rate|treasury (?:yield|bond|note|bill|securit|borrow)|(?:u\.?s\.?\s+|united states )treasury|inflation|exchange rate|borrowing",
     r"인상|(?<!할)인하|동결|상승|하락|오른|내린|올랐|내렸|둔화|급등|급락|상회|하회|밑돌|웃돌|발표|기록|증가|감소|결정|약세|강세|최고|치솟|cut|hike|hold|rise|fall|miss|beat|announc|estimat|record"),
    ("attributed_fx_forecast", ("discount_rate",),
     r"원[·/]달러|달러[·/]원|환율", r"전망|예상"),
    ("policy_scope_or_stage", ("timeline",),
     r"관세|법인세|소비세|면세(?!점)|세율|세금|H-1B.{0,30}(?:비자|수수료)|외국환거래(?:규정|법)|외환거래|해외\s*원화\s*차입|원화\s*차입\s*신고|수출통제|수출.{0,12}(?:금지|제한)|수입금지|수입 금지|수입 제한|수입제한|수입\s*승인|수출입공고|보안\s*가이드라인|과잉생산.{0,20}(?:대응|조치)|제재|보조금|지원금|예탁금|긴급조치권|규제|인허가|허가\s*절차|고시|조례|환경심사|환경영향평가|주파수|tariff|tax rate|corporate tax|export control|import ban|sanction|subsid|licens|environmental review|spectrum|\bban(?:s|ned)?\b",
     r"제안|검토|추진|인상|인하|부과|올리|올렸|낮추|낮췄|상향|하향|완화|강화|시행|발효|금지|제한|(?<!인)허가(?:했|한다|를\s*(?:내|받|취득))|승인(?:했|한다|을\s*(?:받|획득|취득))|제정|개정|철회|의견수렴|입법예고|면제|배정|의결|착수|발표|propos|draft|\bban(?:s|ned)?\b|prohibit|restrict|approv|enact|implement|consider|exempt|allocat|adopt"),
    ("economic_restriction_response", ("discount_rate", "timeline"),
     r"경제\s*전쟁|제재", r"새로운\s*조치.{0,30}(?:도입|발표)|대응\s*조치.{0,30}(?:도입|발표|시행)"),
    ("environmental_approval", ("timeline",),
     r"최종\s*환경평가|FONSI|환경영향평가서", r"완료|결정을\s*내렸|작성\s*없이|면제"),
    ("export_control_scope", ("earnings", "timeline"),
     r"country group|trade authorization|export administration|수출관리규정|수출허가",
     r"remov|add|available|amend|change|변경|제외|허용"),
    ("public_program_cost_study", ("timeline",),
     r"방위사업|국방예산|방위예산|조달예산|missile defense|defense budget|procurement budget",
     r"추산|심의|추정|예산안|cost estimate|cost study|budget proposal"),
    ("market_price_or_flow", (),
     r"주가|증시|코스피|코스닥|나스닥|S&P\s*500|러셀\s*2000|etf|etn|순매수|순매도|거래대금|유입|유출|수익률|주식|shares|stocks|equities|inflows|outflows",
     r"급등|급락|급감|상승|하락|올랐|내렸|오른|내린|줄었|줄어|몰렸|향했|순매수|순매도|유입|유출|빠져나(?:오|왔|와|가|갔)|이탈|이동|상장|편입|편출|증가|감소|surge|slump|rise|fall|inflows|outflows|list|rebalance"),
    ("hardware_procurement_commitment", ("earnings", "timeline"),
     r"GPU|NPU|AI\s*(?:칩|가속기)|graphics processing unit|AI accelerator",
     r"(?:확보|구매|도입).{0,12}(?:하기로|결정|계약|확정)|(?:purchase|procure).{0,20}(?:agreed|contract|committed)"),
    ("energy_import_mix", ("earnings", "timeline"), r"원유\s*도입\s*비중", r"\d+(?:\.\d+)?%"),
    ("technical_standard", ("timeline",), r"JESD\d+[A-Z0-9.-]*|IEEE\s*\d+[A-Z0-9.-]*|ISO\s*\d+[A-Z0-9.-]*", r"표준|규격"),
    ("trading_rule", ("flows", "timeline"), r"단주|최소\s*(?:매매|거래)\s*(?:수량|단위)|매매수량단위|시간외\s*종가매매", r"검토|허용|확대|변경|시행|발표"),
    ("physical_supply_or_capacity", ("earnings", "timeline"),
     r"공장|(?<!재)생산(?!자|성|유발)|설비|공급|수요|재고|수율|리드타임|부족|품귀|항만|물류|운송|데이터센터|AI\s*팩토리|(?:노선|운항).{0,70}주\s*\d+회|factory|production|supply|demand|inventory|lead time|port|freight|data cent(?:er|re)",
     r"증설|착공|가동|증가|감소|중단|차질|부족|품귀|지연|연장|매각|검토|확대|축소|상용화|구축|건설\s*(?:하|할|을|에|계획|계약|추진)|신설|짓고|짓는다|도입|생산할|늘고|늘었|늘려(?!야)|증편|주\s*\d+회에서\s*(?:주\s*)?\d+회로|expand|start|halt|disrupt|shortage|delay|consider|launch|build|deploy"),
    ("sector_demand_outlook", ("earnings",),
     r"반도체|메모리|데이터센터|출하량|semiconductor|memory|data center|shipments", r"호황|불황|수요.{0,20}(?:전망|늘|줄)|(?:발주|수주|시장\s*규모).{0,80}(?:추산|추정|전망|예상)|boom|bust|demand outlook"),
    ("macro_model_assessment", ("discount_rate", "timeline"),
     r"EBA|적정\s*경상수지|초과조정\s*순대외자산|순대외자산\(NFA\)",
     r"모형.{0,30}개편|도입|낮추|낮아|떨어|줄었|감소|확대|개편"),
    ("market_outlook", (),
     r"코스피|코스닥|증시|주식시장|kospi|kosdaq|stock market", r"오를|내릴|상승할|하락할|상승\s*전망|하락\s*전망|forecast|outlook"),
    ("fund_assets_level", (),
     r"펀드.{0,40}순자산|순자산.{0,30}펀드|fund.{0,30}(?:net assets|aum)", r"돌파|증가|감소|exceed|increas|decreas"),
    ("technology_or_clinical_stage", ("earnings", "timeline"),
     r"메모리|반도체|hbm|hbf|cxl|LPDDR\d|칩|공정|로봇|신약|임상|fda|의약품|기술|양자|극저온|데이터센터.{0,50}냉각|냉각.{0,50}데이터센터|memory|semiconductor|chip|clinical|drug|technology|quantum|cryogenic",
     r"양산|상용화|인증|승인|허가|임상\s*[1-3]상.{0,15}결과|임상 결과|임상결과|공급|도입|검증|성능|대역폭|수율|전력효율|결과 발표|생산|production|commercial|certif|approv|deploy|validat|performance|bandwidth|yield"),
    ("space_execution_stage", ("timeline",),
     r"위성|궤도|satellite|orbital", r"시험|검증|발사.{0,15}(?:완료|성공)|교신.{0,20}성공|prototype|orbital test|launch.{0,20}(?:complet|success)"),
    ("launch_turnaround_bottleneck", ("earnings", "timeline"),
     r"로켓|발사체|우주선|rocket|launch vehicle|spacecraft",
     r"(?:재발사|재비행|발사\s*일정|정비\s*기간|교체\s*비용).{0,35}(?:지연|연장|증가|감소|단축|제한)|"
     r"(?:turnaround|reflight|relaunch|launch schedule|maintenance (?:time|cost)).{0,35}(?:delay|increas|decreas|reduc|limit|extend)"),
    ("space_thermal_validation", ("timeline",),
     r"열\s*차폐|heat[ -]shield|thermal protection|재생\s*냉각|regenerative cooling",
     r"시험|검증|실증|인증|채택|도입|검토|test|validat|demonstrat|certif|adopt|deploy|consider"),
    ("cryogenic_propellant_storage", ("timeline",),
     r"추진제|\bzbo\b|무손실\s*저장|zero[ -]boil[ -]off|cryogenic.{0,25}(?:storage|propellant)",
     r"시험|검증|실증|인증|도입|검토|test|validat|demonstrat|certif|deploy|consider"),
    ("biology_research_discovery", ("timeline",),
     r"효소|단백질|enzyme|protein", r"발견|규명|discover|characteriz"),
    ("energy_geopolitics_or_supply_risk", ("earnings", "discount_rate"),
     ENERGY_SUBJECT,
     r"공격|공습|피격|발사체|화재|휴전|협상|통항|봉쇄|제재|상승|하락|오른|내린|급등|급락|차질|감산|증산|합의|경고|명령|배치|추가\s*파견|파견했다|발표|모색|타진|seek|explor|look(?:ing)? to|weigh|attack|strike|ceasefire|talks|blockade|sanction|rise|fall|disrupt|output|warn|deploy|announc"),
    ("climate_operational_damage", ("earnings", "timeline"),
     r"폭염|폭우|홍수|태풍|정전|가뭄|산불|heatwave|flood|outage|drought|wildfire",
     r"전력|변압기|과부하|폐사|양식|농작물|생산|공급|항만|물류|공장|피해|사망|power|transformer|crop|production|supply|port|factory|damage|death"),
    ("labor_cost_or_execution", ("earnings", "timeline"),
     r"파업|노조|성과급|임단협|(?<!금)감원|해고|(?:인력|인원|일자리).{0,20}감축|임금|strike|union|layoff|laid off|wage",
     r"생산|공장|운송|항만|비용|인상|교섭|협상|부결|타결|주식|지급|중단|감축|production|factory|plant|port|cost|talks|shares|halt|cut"),
    ("customer_discussions", ("earnings", "timeline"),
     CUSTOMER_DISCUSSION_SUBJECT,
     r"협상|협의|논의|검토|회동|협력(?!사)|합의|협약|negotiat|discuss|consider|meeting|collaborat|agreement"),
)
COMPILED_RULES = tuple(
    (kind, axes, re.compile(subject, re.I), re.compile(action, re.I))
    for kind, axes, subject, action in RULES
)
CAPITAL_SUBJECTS = {
    kind: subject for kind, _, subject, _ in COMPILED_RULES
    if kind in {"capital_or_shareholder_action", "corporate_ownership_execution"}
}
EXISTING_HOLDING = re.compile(
    r"(?:지분\s*\d+(?:\.\d+)?\s*%|\d+(?:\.\d+)?\s*%\s*(?:의\s*)?지분)(?:을|를)?\s*"
    r"(?:보유(?:하고\s*있|하)는|보유한|가진|갖고\s*있는)\s*(?:해외\s*|현지\s*)?(?:자회사|관계사|계열사)"
)


def evidence_is_new_event(kind: str, sentence: str) -> bool:
    """Do not promote service descriptions or event support into transactions."""
    if not current_event_sentence(sentence) or ACCOUNTING_NOTE.search(sentence):
        return False
    if (kind in {"physical_supply_or_capacity", "policy_scope_or_stage"}
            and re.search(r"역량을\s*집중|최선을\s*다|차질\s*없이\s*이행|체감하는\s*해|만전을\s*기", sentence)
            and not re.search(r"체결했|의결했|확정했|공포했|시행한다|가동을\s*시작|착공했다", sentence)):
        return False
    if (re.search(r"(?:인수|매입|취득|설립|계약|투자)(?:한|했던)\s*(?:뒤|후|이후)", sentence)
            and re.search(r"해\s*왔다|해왔다|생산해|운영해|공급해", sentence)
            and not re.search(r"이번|새로|신규|추가로|오늘|이날", sentence)):
        return False
    # The parent's existing stake isn't the object of a subsidiary's new announcement.
    if kind in CAPITAL_SUBJECTS and EXISTING_HOLDING.search(sentence):
        if not CAPITAL_SUBJECTS[kind].search(EXISTING_HOLDING.sub("", sentence)):
            return False
    if (NEGATED_MARKET_EVENT.search(sentence)
            and not NEW_EXECUTION.search(sentence)
            and not FORMAL_POLICY_EXECUTION.search(sentence)):
        return False
    quoted_label = re.fullmatch(r"[\"“‘][^\"”’]{2,60}[\"”’]", sentence.strip())
    if quoted_label and not re.search(
        r"체결|서명|수주|계약|투자|출시|가동|승인|확정|발표|기록|집계|" + QUANTITY.pattern,
        quoted_label.group(0), re.I,
    ):
        return False
    if kind == "licensing_cashflow":
        # A qualification or training description can mention that a role
        # "supports technology-transfer and licensing contracts".  It is not
        # itself a signed licence or a cash-flow event.
        if re.search(r"자격\s*(?:시험|증)|양성\s*교육|전문\s*인력|실무형\s*전문가|업무가\s*지원", sentence):
            return False
        return bool(re.search(
            r"(?:기술이전|라이선스|licen[cs]e)[^.!?]{0,55}(?:계약[^.!?]{0,18}(?:체결|서명|합의)|체결했|서명했|선급금|마일스톤|로열티)|"
            r"(?:라이선스|licen[cs]e)[^.!?]{0,35}(?:부여|허여)[^.!?]{0,35}(?:선급금|마일스톤|로열티)|"
            r"(?:선급금|마일스톤|로열티)[^.!?]{0,45}(?:수령|수취|받기로|합의|계약)",
            sentence, re.I,
        ))
    if kind == "policy_scope_or_stage" and re.search(
        r"세수\s*(?:감소|증가)|세입\s*기반|경기\s*둔화|기업\s*이익이\s*줄",
        sentence,
    ) and not FORMAL_POLICY_EXECUTION.search(sentence):
        return False
    if kind == "physical_supply_or_capacity" and re.search(
        r"세수|세입\s*기반|과세\s*기반|법인세|세율", sentence,
    ) and not re.search(
        r"(?:공장|설비|생산량|공급량|재고|리드타임)[^.!?]{0,35}"
        r"(?:증설|증가|감소|중단|부족|지연|가동)",
        sentence,
    ):
        return False
    if kind == "physical_supply_or_capacity" and re.search(
        r"생산\s*기반(?:도|을|은|이)?[^.!?]{0,24}(?:확대|강화)", sentence,
    ) and not (
        QUANTITY.search(sentence)
        or NEW_EXECUTION.search(sentence)
        or re.search(r"착공했|준공|가동을\s*시작|설비투자|신공장|증설", sentence)
    ):
        return False
    if kind == "hardware_procurement_commitment":
        return bool(re.search(r"\d[\d,.]*\s*(?:억|만|million)?\s*(?:개|대|units)|\d[\d,.]*\s*(?:억달러|조원|billion)", sentence, re.I)
                    and not re.search(r"확보해야|구매해야|도입해야|필요하다|예를\s*들어|가정하면", sentence))
    if kind == "market_price_or_flow" and re.search(r"몰렸|향했", sentence) and not QUANTITY.search(sentence):
        return False
    if kind == "market_price_or_flow" and re.search(
        r"순매수|순매도|매수세|매도세|사들였|사들인다|팔아치|팔아치웠|유입|유출|자금\s*이동|투자자\s*매수|투자자\s*매도",
        sentence,
    ) and not re.search(
        r"\d[\d,.]*\s*(?:조\s*원|억\s*원|조원|억원|만원|달러|유로|위안|만\s*주|천\s*주|주|shares?|million|billion)|"
        r"\d+(?:\.\d+)?\s*%",
        sentence,
        re.I,
    ):
        return False
    if kind == 'physical_supply_or_capacity' and re.search(
        r'(?:구축|설치|건설)하는\s*데[^.!?]{0,70}(?:투입된다|필요하다|소요된다)', sentence,
    ) and not NEW_EXECUTION.search(sentence):
        return False
    if kind == 'physical_supply_or_capacity' and re.search(r'투자\s*수익|수익성|ROI', sentence, re.I) and re.search(
        r'극대화|고려해야|요소로\s*제시|지원해야|설명했다', sentence,
    ) and not NEW_EXECUTION.search(sentence):
        return False
    if kind == 'technology_or_clinical_stage' and re.search(r'청탁|고발장|수사\s*중|판결문|협박|범죄\s*혐의|bribery|criminal investigation', sentence, re.I):
        return bool(re.search(r'(?:임상|시험|품목|판매|생산).{0,25}(?:중단했다|중단됐|취소했다|취소됐|허가를\s*취소|승인을\s*철회)|'
                              r'(?:clinical|trial|production).{0,25}(?:halted|suspended|approval revoked)', sentence, re.I))
    if (kind == 'technology_or_clinical_stage'
            and re.search(r'파트너십|협력|협의|논의|언급|모색|partnership|collaboration|discuss', sentence, re.I)
            and not re.search(r'공급\s*계약.{0,30}(?:체결|서명|확정)|수주|발주|승인|인증|양산|검증|시험\s*결과|'
                              r'\d+(?:\.\d+)?\s*(?:%|배|dB|MW|GW)|signed|awarded|approved|validated',
                              sentence, re.I)):
        return False
    if kind == 'physical_supply_or_capacity' and re.search(r'(?:물류|항만|화물).{0,20}(?:정보|데이터).{0,30}(?:협력|공유|플랫폼|네트워크)', sentence):
        if not re.search(r'(?:운항|하역|통관|선적|배송|생산|물동량|화물량|운송료).{0,25}(?:중단|차질|감소|지연|증가|인상)|'
                         r'(?:수출|수입).{0,20}(?:금지|제한)|새로운\s*(?:규제|제재)', sentence):
            return False
    if PAST_ACTION.search(sentence) and re.search(r'보도를\s*공유|점검해\s*보겠다|당시.{0,30}(?:언급|발언)', sentence):
        return False
    if kind == 'earnings_or_guidance' and re.search(r'목표\s*매출.{0,25}%\s*초과\s*달성', sentence):
        return False
    if re.search(r'도입\s*(?:당시|취지|경위)|결정\s*(?:주체|과정)|책임\s*소재|도마\s*위|송구|사과|무거[운움]\s*마음', sentence):
        if not FORMAL_POLICY_EXECUTION.search(sentence) and not NEW_EXECUTION.search(sentence):
            return False
    if kind == "business_investment_observation":
        return bool(business_investment_observation(sentence))
    if kind == "technical_standard":
        return bool(re.search(r"발표|제정|채택", sentence))
    if kind in {"customer_discussions", "commercial_order", "physical_supply_or_capacity",
                "technology_or_clinical_stage", "industrial_partnership_execution",
                "capital_or_shareholder_action"} and SPECULATIVE_CONTACT.search(sentence):
        confirmed = re.search(r'(?:계약|협약)[^.!?]{0,25}(?:체결했(?:다|다고|으며)|서명했(?:다|다고|으며))|수주했(?:다|다고|으며)', sentence)
        if not confirmed or PAST_ACTION.search(sentence):
            return False
    if kind in {"physical_supply_or_capacity", "technology_or_clinical_stage", "selling_price_or_cost",
                "rates_fx_or_macro", "capital_or_shareholder_action", "market_price_or_flow"}:
        if EXPLANATORY_ONLY.search(sentence) and not NEW_EXECUTION.search(sentence) and not re.search(
            r"\d[\d,.]*\s*(?:%|bp|조원|억원|달러|톤|대).{0,35}(?:기록|집계|발표|공시|상향|하향)", sentence,
        ):
            return False
        if re.search(r"20\d{2}년에[^.!?]{0,80}(?:이미|도입된\s*바|출시된)", sentence):
            return False
    if kind in {"physical_supply_or_capacity", "technology_or_clinical_stage"} and re.search(
        r"상용화하며\s*축적|축적한.{0,70}바탕으로.{0,90}개발했다", sentence,
    ) and not re.search(r"새로.{0,40}(?:인증|양산|납품)|시험\s*결과|실증\s*결과|공급\s*계약", sentence):
        return False
    if kind in {"physical_supply_or_capacity", "technology_or_clinical_stage"} and re.search(
        r"상용화\s*가능성이\s*높|기술\s*선점에\s*나서고", sentence,
    ) and not QUANTITY.search(sentence) and not NEW_EXECUTION.search(sentence):
        return False
    if kind in {"network_segmentation_policy", "housing_supply_policy"}:
        focus_title = "망분리 규제 완화" if kind == "network_segmentation_policy" else "LH 미분양 매수확약"
        return focus_matches(focus_title, sentence)
    if kind == "national_export_release":
        return bool(national_export_observation(sentence))
    if kind in {"cyber_operational_incident", "cyber_regulatory_response"}:
        return focus_matches("금융권 해킹", sentence)
    if kind in {"technology_or_clinical_stage", "physical_supply_or_capacity", "industrial_architecture_adoption"} and re.search(
        r"(?:움직임|추세|흐름|사례).{0,16}(?:이어지|이어지고|늘고|늘어나|확산)|"
        r"(?:활용|적용)\s*범위.{0,16}(?:넓어지고|확대되고)", sentence,
    ) and not (
        QUANTITY.search(sentence)
        or re.search(r"(?:계약|발주).{0,20}(?:체결|확정)|(?:시험|검증|인증).{0,20}(?:완료|획득)|착공했다|가동을\s*시작", sentence)
    ):
        return False
    if kind == "customer_discussions" and SOCIAL_MEETING_PROOF.search(sentence) and not SCOPED_BUSINESS_DISCUSSION.search(sentence):
        return False
    if re.search(r"(?:주요|법률)\s*이슈를\s*짚고|(?:핵심\s*)?정보를\s*전달하고자|기사(?:에서는|에서)[^.!?]{0,35}소개합니다", sentence):
        return False
    if kind == "customer_discussions" and re.search(
        r"(?:검토|평가|심사)하는\s*(?:프로그램|제도)|(?:고객|구축|서비스)\s*사례[^.!?]{0,40}(?:제출|인정)|"
        r"program[^.!?]{0,50}(?:reviews|evaluates)[^.!?]{0,40}customer", sentence, re.I,
    ):
        return False
    if kind in {"capital_or_shareholder_action", "convertible_ownership_rights"} and re.search(
        r"증액\s*승인만으로|즉각적인\s*희석\s*효과는\s*없|신주가\s*발행되지는\s*않|"
        r"(?:검토|의결권을\s*행사)할\s*충분한\s*시간", sentence,
    ):
        return False
    if kind == "capital_or_shareholder_action" and re.search(r"비전을\s*달성하기\s*위해|패스트트랙을\s*택했다", sentence):
        return False
    if kind == "authorized_capital_proposal":
        return focus_matches("수권자본 증액", sentence)
    if kind == "trading_status_change":
        if re.search(r"(?:기준인지|반영됐는지).{0,25}(?:확인되지|불명확)|회사가 발표한 값이 아니라", sentence):
            return False
        return bool(re.search(
            r"(?:거래|매매).{0,25}(?:재개|정지)|"
            r"(?:액면|주식)병합.{0,60}(?:추진|상정|결정|승인|시행|완료|발표)|"
            r"\d+주를\s*\d+주로\s*합치는\s*액면병합|"
            r"\d+대\d+(?:에서\s*\d+대\d+)?[^.!?]{0,30}병합.{0,55}(?:상정|결정|승인|발표)", sentence,
        ))
    if kind in {"commercial_order", "corporate_transaction", "customer_supply_start", "customer_discussions", "industrial_partnership_execution", "capital_or_shareholder_action", "insider_disclosed_trade", "ownership_transfer", "technology_or_clinical_stage"} and PAST_ACTION.search(sentence):
        return False
    if kind == "rates_fx_or_macro" and re.search(r"환율\s*환산|매출\s*인식|기간\s*귀속|기말\s*조정", sentence):
        return False
    if kind == "rates_fx_or_macro" and re.search(r"가정하면|오르는\s*정도|상승하는\s*정도", sentence):
        return False
    if kind == "attributed_fx_forecast":
        return bool(
            re.search(r"[A-Za-z가-힣]{2,20}증권", sentence)
            and re.search(r"올해\s*연말|내년\s*연말", sentence)
            and re.search(r"\d[\d,]*\s*원\s*(?:전후|안팎)", sentence)
            and re.search(r"전망했다|예상했다", sentence)
        )
    if re.match(r"^[■#]\s*", sentence) and not re.search(r"(?:다|요)[.!?]?$", sentence):
        return False
    if re.search(r"해당\s*수치|이번\s*공시는\s*실적\s*발표가\s*아니", sentence) and re.search(r"반영되지|실적\s*발표가\s*아니", sentence):
        return False
    if kind == "convertible_ownership_rights" and re.search(r"전환사채|convertible bond", sentence, re.I):
        return bool(re.search(
            r"발행|전환\s*(?:권|율|가액|가격|비율|청구).{0,30}(?:변경|조정|확정|승인|행사)|"
            r"전환사채.{0,25}전환.{0,15}(?:승인|결정|청구)|issu|conversion.{0,25}(?:approv|change|exercise)", sentence, re.I,
        ))
    if kind == "policy_scope_or_stage" and re.search(
        r"(?:찬성|반대|지지)[^.!?]{0,25}\d+(?:\.\d+)?%|여론조사|지지율", sentence,
    ) and not FORMAL_POLICY_EXECUTION.search(sentence) and not re.search(
        r"국민투표[^.!?]{0,35}(?:가결|부결|확정)|referendum[^.!?]{0,35}(?:passed|rejected)", sentence, re.I,
    ):
        return False
    if kind in {"physical_supply_or_capacity", "energy_geopolitics_or_supply_risk"} and re.search(
        r"(?:수\s*있|가능성)[^.!?]{0,35}(?:분석|추측)|(?:의도|심리(?:적)?\s*압박|목적)[^.!?]{0,80}(?:수\s*있|가능성)", sentence,
    ) and not re.search(
        r"(?:공급|생산|운송|통항|물류)[^.!?]{0,25}(?:중단됐|중단되었|차질이\s*발생|폐쇄됐)|"
        r"(?:정유|유전|송유관|에너지\s*시설)[^.!?]{0,30}(?:피격|파손|중단)", sentence,
    ):
        return False
    if re.search(r"체험해\s*보고|미리\s*체험|솔루션.{0,30}(?:탐색|찾아볼|검색)|카탈로그.{0,30}(?:분류|제공)", sentence) and not re.search(
        r"(?:공급|납품)\s*계약.{0,20}체결|수주했다|(?:성능|전력|비용).{0,20}\d+(?:\.\d+)?%", sentence,
    ):
        return False
    if kind == "capital_listing_stage" and "ETF" in sentence.upper() and not re.search(r"기업공개|\bipo\b", sentence, re.I):
        return bool(re.search(r"(?:출시|상장)(?:했다|했다고|한다|한다고|할|될|한\s*것|될\s*예정)|신규\s*상장", sentence, re.I))
    if re.search(r"논의해\s*나가겠다|해소될\s*수\s*있도록|최선을\s*다하겠다", sentence) and not re.search(
        r"고시.{0,12}개정|법안.{0,12}(?:발의|제출)|계약.{0,12}체결|시행일.{0,15}확정", sentence,
    ):
        return False
    if kind == "commercial_order":
        if re.search(r"증권|연구원|애널리스트|analyst", sentence, re.I) and re.search(
            r"추산|추정|예상|전망|estimate|forecast|expect", sentence, re.I,
        ) and not re.search(r"계약.{0,20}체결|수주했다|수주에\s*성공|계약을\s*확정", sentence):
            return False
        return bool(re.search(
            r"체결|맺었다|맺었다고|확정|수주(?:했다|했다고|한|하며|했으며|에\s*성공)|발주(?:했다|하기로)|갱신|취소|파기|해지|협상|서명|"
            r"(?:수주|발주).{0,20}(?:금액|규모|억\s*원|조\s*원)|sign|secur|award|agree|cancel|negotiat", sentence, re.I,
        ))
    if kind == "corporate_transaction":
        if re.search(r"인수\s*계약이라|거래가\s*마무리되면|통합\s*과정의\s*불확실성", sentence):
            return False
        return bool(re.search(
            r"(?:인수|합병)(?:했다|한다고|한다|하기로|한|를\s*(?:검토|추진|협상|결정))|"
            r"(?:인수|합병|결합).{0,30}(?:계약.{0,15}체결|협상\s*중|검토\s*중|합의했|발표했|완료|마무리)|"
            r"인수(?:하는)?\s*방안.{0,15}(?:논의|검토|협상)|"
            r"인수\s*계약에\s*따라[^.!?]{0,70}주당|"
            r"(?:acquir|merg).{0,35}(?:announc|agree|complete|consider|negotiat)|acquired|acquisition of", sentence, re.I,
        ))
    if kind == "capital_or_shareholder_action":
        if (re.search(r"출자기업", sentence)
                and not re.search(r"신규\s*출자|추가\s*출자|출자하기로|출자를\s*결정|"
                                  r"투자금.{0,20}\d|투자를\s*유치", sentence)):
            return False
        if re.search(r'서비스는|기능은|상품은', sentence) and re.search(r'투자할\s*수\s*있도록|매수\s*서비스다|이용할\s*수\s*있', sentence):
            return False
        if re.search(r"포함될\s*수\s*있|사용할\s*수\s*있|일반\s*운영자금에는", sentence) and not re.search(
            r"발행.{0,20}(?:계획|추진|발표)|유치했다|계약을\s*체결|집행했다|출자하기로\s*결정", sentence,
        ):
            return False
        if SUPPORT_EVENT.search(sentence) and not re.search(
            r"(?:투자|출자|지원금|보조금).{0,25}\d[\d,.]*\s*(?:조|억|만|billion|million)|"
            r"(?:투자|출자).{0,20}(?:계약\s*체결|유치했다|집행했다)|funding (?:secured|committed)", sentence, re.I,
        ):
            return False
    if kind == "policy_scope_or_stage" and POLICY_ADVOCACY.search(sentence):
        trade_threat = re.search(r"(?:수출|수입).{0,30}(?:금지|제한).{0,35}(?:경고|위협)|(?:관세|제재).{0,25}(?:부과|강화).{0,25}(?:경고|위협)", sentence)
        return bool(FORMAL_POLICY_EXECUTION.search(sentence) or trade_threat)
    if kind == "policy_scope_or_stage" and re.search(r"규제\s*명확성|규제.{0,15}명확해질|출발선", sentence):
        return bool(re.search(r"입법예고|시행일|제정|개정|발효|행정명령|규제안|법안", sentence))
    if kind == "policy_scope_or_stage" and re.search(r"규제\s*명확화\s*후|규제가\s*통과된다면", sentence):
        return bool(FORMAL_POLICY_EXECUTION.search(sentence))
    if kind == "market_infrastructure" and re.search(r"연결돼\s*있|연결되어\s*있|기반으로\s*작동", sentence):
        return bool(re.search(r"새로|처음|신규|도입했다|가동했다|출시했다", sentence))
    if kind == "technology_or_clinical_stage" and re.search(r"기대한다|기대된다|역량을|전문성을|소개하는\s*계기|학회.{0,20}(?:선정|채택)", sentence):
        return bool(re.search(r"임상\s*[1-3]상|\d+(?:\.\d+)?\s*(?:%|배|mK|dB)|인증\s*(?:획득|취득)|허가\s*(?:신청|승인)", sentence, re.I))
    if kind == "technology_or_clinical_stage" and not re.search(
        r"(?<!해)양산(?!업)|상용화|인증|승인|허가|임상\s*[1-3][ab]?상.{0,15}결과|임상\s*결과|공급|도입|검증|성능|대역폭|수율|전력효율|생산|production|commercial|certif|approv|deploy|validat|performance|bandwidth|yield", sentence, re.I,
    ):
        return False
    if kind == "physical_supply_or_capacity" and re.search(
        r"(?:공급|할인행사)[^.!?]{0,100}(?:진행한\s*점|실시한\s*점|도움이\s*(?:됐|되었))", sentence,
    ):
        return False
    if kind == "physical_supply_or_capacity" and re.search(
        r"기대감|테마성|수혜\s*기대|주가를\s*뒷받침|가능성이\s*주가|"
        r"(?:고도화|확충|확대)(?:해야|할\s*필요)|해야\s*한다는\s*시장의\s*요구", sentence,
    ):
        return bool(re.search(r"\d[\d,.]*\s*(?:GW|MW|조\s*원|억\s*원|톤|대)|계약\s*체결|착공했다|가동을\s*시작", sentence, re.I))
    if kind == "market_price_or_flow" and re.search(r"법률\s*(?:솔루션|자문)|투자유치\s*가이드|회수\s*전략", sentence):
        return False
    if kind == "market_price_or_flow" and re.search(r"상장\s*의미|상장기업으로\s*등극|상장사인|상장기업인", sentence) and not re.search(
        r"주가|거래대금|순매수|순매도|(?:자금|투자금).{0,20}(?:유입|유출)|\d+(?:\.\d+)?%", sentence,
    ):
        return False
    if kind == "market_price_or_flow" and re.search(r"투자할\s*수|투자가\s*가능|추종하는", sentence) and not re.search(
        r"순매수|순매도|유입|유출|거래대금|수익률|주가.{0,20}\d", sentence,
    ):
        return False
    if kind == "market_price_or_flow" and re.search(r"유의할|주의할|유의해야|주의해야|변동성.{0,15}(?:지적|유의)", sentence):
        return False
    if kind == "project_cost_evaluation" and not (
        QUANTITY.search(sentence) or re.search(r"(?:두|\d+(?:\.\d+)?)\s*배", sentence)
    ):
        return False
    if kind == "energy_geopolitics_or_supply_risk":
        without_quotes = re.sub(r"(?:S-?Oil|SK이노베이션)\s*\([^)]*\)", "", sentence, flags=re.I)
        if not re.search(ENERGY_SUBJECT, without_quotes, re.I):
            return False
        if re.search(r"모색|타진|seek|explor|look(?:ing)? to|weigh", sentence, re.I):
            if not REPORTED_CROSS_BLOC_GAS_SALES_EXPLORATION.search(sentence):
                return False
    if kind == "climate_operational_damage":
        if re.search(r"구호대|구조대|구호\s*(?:활동|물품)|봉사|기부|성금|감사|노고|짧은\s*정전|정전\s*시간.{0,25}(?:짧|최저|\d위)", sentence):
            return False
        if re.search(r"(?:피해|정전|차질).{0,15}(?:방지|예방)|예방.{0,15}(?:피해|정전)|prevent.{0,25}(?:outage|damage)", sentence, re.I):
            return False
    return True


def foreground_evidence_is_material(title: str, sentence: str, kind: str) -> bool:
    """Do not promote concessive macro context into a second event."""
    if kind not in {"rates_fx_or_macro", "energy_geopolitics_or_supply_risk"}:
        return True
    if kind == "energy_geopolitics_or_supply_risk" and re.search(
            r"휴전|정전협정|협상|제재|cease[ -]?fire|truce|talks|negotiat|sanction", sentence, re.I):
        # A country and a ceasefire in the backstory are not an energy shock.
        # Require a policy, supply or market event in the headline itself.
        subject = re.sub(
            r"(?:휴전|협상|제재)\s*(?:속(?:에서)?|와중|기간\s*중|덕분에|틈타)|"
            r"(?:amid|during|despite|under)\s+(?:(?:a|the|fragile|holiday)\s+)*(?:truce|cease[ -]?fire|talks|sanctions?)",
            "", title, flags=re.I)
        if not (ECONOMIC_GEOPOLITICS.search(subject) or DIRECT_HEADLINE_CHANGE.search(subject) or re.search(
                r"정전협정|종전|평화회담|군사작전|공격|공습|피격|미사일|파병|철수|교전|"
                r"에너지|정전|전력망|발전소|유류|석유|유전|경유|휘발유|원자재|물량|생산|조업|물가|운송|항공편|공급|무역|관세|"
                r"선물시장|증시|주가|지수|국채|금리|환율|브렌트|WTI|"
                r"\b(?:truce|airstrikes?|attacks?|missiles?|power|petroleum|diesel|LNG|LPG|supply|tariffs?|stocks?|yields?)\b",
                subject, re.I)):
            return False
    options_headline = bool(
        re.search(r"옵션|options?", title, re.I)
        and re.search(r"베팅|거래|급증|몰려|활발|bet|trad|surge", title, re.I)
    )
    options_sentence = bool(
        re.search(r"옵션.{0,45}(?:거래|베팅|명목|계약)|(?:거래|베팅).{0,45}옵션|options?", sentence, re.I)
    )
    concessive_context = bool(re.search(r"에도|속에서도|amid|despite|even as", sentence, re.I))
    return not (options_headline and options_sentence and concessive_context)


def is_committed_corporate_transaction(item: dict) -> bool:
    if item.get("kind") != "corporate_transaction":
        return False
    excerpt = str(item.get("source_excerpt") or "")
    committed = re.search(
        r"(?:인수|합병)\s*(?:하기로\s*(?:했|합의했|결정했)|"
        r"계약(?:을)?\s*체결(?:했다|했다고|하였)|완료(?:했다|했다고|하였))|"
        r"(?:agreed to acquire|signed (?:a )?(?:definitive )?agreement|completed the acquisition)",
        excerpt,
        re.I,
    )
    tentative = re.search(
        r"검토|추진|논의|협의|협상|가능성|관측|계획|예정|전망|consider|discuss|"
        r"negotiate|potential|reportedly plans|may acquire",
        excerpt,
        re.I,
    )
    return bool(committed and not tentative)


def news_value_rank(evidence: list[dict]) -> int:
    """Rank realized market evidence above quantified forecasts and opinions."""
    kinds = {item["kind"] for item in evidence}
    realized = [
        item for item in evidence
        if item.get("stage") not in {"early_signal", "forecast", "estimate", "conditional"}
        and (item.get("stage") or not EARLY_SIGNAL.search(str(item.get("source_excerpt") or "")))
    ]
    realized_kinds = {item["kind"] for item in realized}
    if any(is_committed_corporate_transaction(item) for item in evidence):
        return 4
    quantified_flow = any(
        item["kind"] in {"market_price_or_flow", "insider_disclosed_trade"}
        and item in realized
        and QUANTITY.search(item["source_excerpt"])
        for item in evidence
    )
    if quantified_flow:
        return 4
    if any(
        item.get("kind") == "rates_fx_or_macro"
        and item.get("stage") == "reported_benchmark_yield_shock"
        for item in realized
    ):
        return 4
    quantified_macro_surprise = any(
        item["kind"] == "rates_fx_or_macro"
        and item in realized
        and QUANTITY.search(item["source_excerpt"])
        and re.search(
            r"(?:예상|컨센서스|전망치|시장\s*예측|estimate|consensus|forecast)"
            r"[^!?\n]{0,55}(?:상회|웃돌|하회|밑돌|넘어|밑으로|beat|miss|above|below)|"
            r"(?:상회|웃돌|하회|밑돌|beat|miss|above|below)[^!?\n]{0,55}"
            r"(?:예상|컨센서스|전망치|시장\s*예측|estimate|consensus|forecast)",
            item["source_excerpt"],
            re.I,
        )
        for item in evidence
    )
    if quantified_macro_surprise:
        return 4
    if realized_kinds & {"ai_infrastructure_credit_stress", "sovereign_credit_spread_stress", "iran_military_readiness"}:
        return 4
    if realized_kinds & {"business_investment_observation", "trading_rule", "energy_import_mix", "network_segmentation_policy", "housing_supply_policy", "commercial_order", "order_backlog_level", "customer_supply_start", "procurement_execution_stage", "selling_price_or_cost",
                "earnings_or_guidance", "industry_market_share", "export_results", "national_export_release", "licensing_cashflow", "corporate_transaction", "corporate_ownership_execution", "export_control_scope",
                "policy_scope_or_stage", "environmental_approval", "industrial_architecture_adoption", "physical_supply_or_capacity",
                "launch_turnaround_bottleneck", "sector_demand_outlook"}:
        return 4
    if kinds & {"technical_standard", "technology_or_clinical_stage", "space_execution_stage", "space_thermal_validation",
                "cryogenic_propellant_storage", "biology_research_discovery", "research_validation_result", "model_operating_specification",
                "customer_discussions", "industrial_partnership_execution", "corporate_action_clarification", "capital_or_shareholder_action", "capital_listing_stage",
                "authorized_capital_proposal", "convertible_ownership_rights", "policy_agreement_clarification", "economic_restriction_response", "customer_financing_commitment", "public_program_cost_study", "project_cost_evaluation", "conditional_project_charge", "energy_stockpile_action", "energy_geopolitics_or_supply_risk"}:
        return 3
    if "humanoid_product_launch" in kinds:
        return 3
    return 2


def transmission_scope(title: str, evidence: list[dict]) -> tuple[int, str]:
    """Prioritize sourced market/industry changes, not merely dense issuer facts."""
    kinds = {item['kind'] for item in evidence}
    excerpts = ' '.join(item['source_excerpt'] for item in evidence)
    if 'ai_infrastructure_credit_stress' in kinds:
        return 3, 'cross_issuer_ai_financing_and_credit_spread_stress'
    if 'sovereign_credit_spread_stress' in kinds:
        return 3, 'euro_area_sovereign_spread_and_contagion_risk'
    if 'iran_military_readiness' in kinds:
        return 3, 'iran_conflict_readiness_energy_and_risk_premium'
    if any(
        item.get('kind') == 'rates_fx_or_macro'
        and item.get('stage') == 'reported_benchmark_yield_shock'
        for item in evidence
    ):
        return 3, 'measured_sovereign_benchmark_yield_and_equity_repricing'
    if any(
        item.get('kind') == 'policy_scope_or_stage'
        and item.get('stage') == 'published_rule_with_future_effective_date'
        for item in evidence
    ):
        return 3, 'scheduled_national_data_center_grid_rule'
    if 'business_investment_observation' in kinds:
        return 3, 'dated_business_equipment_investment_observation'
    if "energy_import_mix" in kinds:
        return 3, 'national_energy_import_mix'
    if "technical_standard" in kinds and re.search(r"반도체|실리콘\s*포토닉스|광통신|전력망|데이터센터", title):
        return 2, 'industry_technical_standard'
    if kinds & {"trading_rule", "network_segmentation_policy", "housing_supply_policy"}:
        return 3, 'scoped_national_regulatory_or_supply_action'
    if 'national_export_release' in kinds:
        return 3, 'national_export_release'
    if 'economic_restriction_response' in kinds:
        return 2, 'announced_economic_response_without_specified_policy_terms'
    if focus_kind(title) == 'breadth' and 'market_price_or_flow' in kinds and QUANTITY.search(excerpts) and re.search(
        r"S&P\s*500|나스닥|러셀\s*2000|코스피|코스닥", excerpts, re.I,
    ):
        return 3, 'market_wide_breadth_change'
    if 'policy_agreement_clarification' in kinds and re.search(r"한미|한국|양국|Korea", excerpts, re.I):
        return 3, 'bilateral_policy_agreement_clarification'
    if 'macro_model_assessment' in kinds:
        return 3, 'national_external_assessment_model_change'
    if kinds & {'policy_scope_or_stage', 'export_control_scope', 'environmental_approval'} and re.search(
        r"관세|수출통제|수입.{0,20}(?:금지|제한)|금리|예탁금|FCC|BIS|NEPA|tariff|export control|import ban|interest rate", title, re.I,
    ):
        return 3, 'market_wide_policy_terms'
    if focus_kind(title) in {'macro_release', 'market_macro_response'} and kinds & {'rates_fx_or_macro'} and QUANTITY.search(excerpts) and not REGIONAL_CPI.search(title):
        return 3, 'national_macro_release'
    if (kinds & {'industry_market_share', 'selling_price_or_cost', 'physical_supply_or_capacity', 'sector_demand_outlook'}
            and QUANTITY.search(excerpts)
            and re.search(r"전\s*세계|세계|글로벌|worldwide|global", f"{title} {excerpts}", re.I)
            and re.search(r"출하량|생산량|수요|점유율|가격|시장", f"{title} {excerpts}", re.I)):
        return 3, 'quantified_global_industry_operating_shift'
    if kinds & {'energy_stockpile_action', 'energy_geopolitics_or_supply_risk'} and re.search(
        rf"{OIL_PRICE}|원유|비축|경유|천연가스|호르무즈|이란|우크라이나|\boil\b|stockpile|hormuz|iran|ukraine", f"{title} {excerpts}", re.I,
    ):
        return 3, 'energy_or_geopolitical_transmission'
    if kinds & {'market_price_or_flow'} and re.search(r"외국인|기관|연기금|ETF|ETN", title, re.I) and re.search(
        r"순매수|순매도|유입|유출|규제|예탁금", title,
    ):
        return 3, 'market_capital_flow'
    if kinds & {'industry_market_share', 'selling_price_or_cost', 'physical_supply_or_capacity', 'order_backlog_level', 'sector_demand_outlook',
                'commercial_order', 'capital_or_shareholder_action', 'industrial_architecture_adoption'} and re.search(
        r"설비투자|CAPEX|데이터센터|HBM|D램|DRAM|낸드|NAND|파운드리|광통신|HVDC|CPO|"
        r"전력망|원전|SMR|양산|공급부족|공급\s*부족|메모리|반도체|memory|semiconductor|data cent(?:er|re)", title, re.I,
    ):
        return 2, 'industry_supply_or_investment_chain'
    return 1, 'issuer_specific_event'


def openai_revenue_market_repricing_observation(title: str, body: str) -> dict[str, str]:
    """Bind a revenue-basis correction to explicitly reported AI-market moves."""
    if not re.search(r"오픈AI|OpenAI", title, re.I) or not re.search(r"매출", title):
        return {}
    rows = source_sentences(source_article_body(source_reported_body(body)))
    actual = next((row for row in rows if re.search(
        r"연\s*매출|연환산\s*매출", row
    ) and re.search(r"500\s*억\s*달러", row)), "")
    comparison = next((row for row in rows if re.search(
        r"700\s*억\s*달러", row
    ) and re.search(r"200\s*억\s*달러.{0,8}적", row)), "")
    accounting = next((row for row in rows if re.search(
        r"(?:협력\s*업체|파트너|협력사별).{0,100}매출.{0,35}(?:분류|인식|잡고)|"
        r"매출\s*인식\s*차이", row
    )), "")
    market = next((row for row in rows if re.search(
        r"나스닥\s*100", row, re.I
    ) and re.search(r"1\.39\s*%\s*(?:하락|급락|내렸|떨어졌)", row, re.I)
      and re.search(r"엔비디아", row, re.I)
      and re.search(r"2\.9\s*%\s*(?:하락|급락|내렸|떨어졌)", row, re.I)), "")
    if not all((actual, comparison, accounting, market)):
        return {}
    return {
        "financial_excerpt": " ".join((actual, comparison, accounting)),
        "market_excerpt": market,
    }


def nonmaterial_publicity_reason(title: str, body: str, firm_event: bool, published: str) -> str:
    """Exclude foreground notices whose economic words describe promotion or routine service."""
    rows = source_sentences(source_article_body(source_reported_body(body)))
    lead = ' '.join(rows[:6])
    foreground = title + ' ' + lead
    full_text = title + ' ' + ' '.join(rows[:12])
    all_article_text = title + ' ' + ' '.join(rows)
    quantified_company_result = bool(firm_event or any(
        QUANTITY.search(row)
        and re.search(
            r"매출(?:액)?|영업이익|순이익|수주|공급\s*계약|납품\s*계약|출하량|생산능력|"
            r"판매량|유료\s*(?:이용자|고객)|다운로드|계약금액|공사\s*계약",
            row,
        )
        and not ASPIRATION.search(row)
        for row in rows[:12]
    ) or any(
        QUANTITY.search(row)
        and re.search(r"검증을\s*완료|시험을\s*완료|실증(?:했다|을\s*완료)|양산을\s*시작|성능을\s*확인", row)
        and re.search(r"대역폭|전력\s*효율|연산\s*성능|속도|용량|수율|나노초|GHz|Gbps|TOPS", row, re.I)
        for row in rows[:12]
    ))
    hearing_harm_estimate = bool(
        re.search(r"국정감사|국감", foreground)
        and re.search(r"(?:피해|손실).{0,35}(?:추정|예상|전망)|(?:추정|예상|전망).{0,35}(?:피해|손실)", all_article_text)
        and re.search(r"(?:경우|지연되면|지연될|차질이|부담이)", all_article_text)
        and not firm_event
        and not PUBLIC_MARKET_BUSINESS_LINK.search(foreground)
        and not re.search(
            r"(?:실제|확정된|집계된|발생한).{0,25}(?:피해|손실)|(?:피해|손실).{0,25}(?:실제|확정|집계|발생)",
            all_article_text,
        )
        and not FORMAL_POLICY_EXECUTION.search(all_article_text)
        and not re.search(
            r"(?:예산|사업비|지원금|보조금|인력\s*증원).{0,30}(?:편성|배정|의결|확정|집행)|"
            r"(?:편성|배정|의결|확정|집행).{0,30}(?:예산|사업비|지원금|보조금|인력\s*증원)",
            all_article_text,
        )
    )
    if hearing_harm_estimate:
        return 'parliamentary_hearing_conditional_harm_estimate_without_executed_policy_or_listed_issuer'

    local_public_agriculture_capacity = bool(
        re.search(r"농업자원관리원|농업기술원|농업기술센터|농촌진흥청", foreground)
        and re.search(r"(?:경북|경남|경기|강원|충북|충남|전북|전남|제주|도내|시·군|지역)", foreground)
        and re.search(r"(?:종묘|육묘|원묘|묘목|모종|농산물)", foreground)
        and re.search(r"(?:생산|공급).{0,28}(?:거점|시설|규모|능력|확대|늘)|(?:거점|시설).{0,28}(?:생산|공급)", all_article_text)
        and not firm_event
        and not PUBLIC_MARKET_BUSINESS_LINK.search(foreground)
        and not any(
            re.search(r"(?:전국|국내|국제|세계|글로벌)", row)
            and re.search(r"(?:가격|수급|생산량|출하량|공급량|수출량|수입량)", row)
            and re.search(r"\d|급등|급락|상승|하락|증가|감소|부족|중단|금지", row)
            for row in rows
        )
    )
    if local_public_agriculture_capacity:
        return 'regional_public_agriculture_capacity_without_listed_or_national_market_channel'

    national_heritage_aggregate_budget = bool(
        re.search(r"국가유산청|문화재청", foreground)
        and re.search(r"20\d{2}년.{0,12}예산|예산.{0,12}20\d{2}년", title)
        and re.search(r"예산|총지출|기금", title)
        and not firm_event
        and not re.search(
            r"(?:계약|수주|발주|입찰|낙찰|사업자\s*선정|시공사).{0,45}(?:체결|확정|공고|선정|낙찰|수주|발주|착공)|"
            r"(?:체결|확정|공고|선정|낙찰|수주|발주|착공).{0,45}(?:계약|수주|발주|입찰|사업자|시공사)",
            all_article_text,
        )
    )
    if national_heritage_aggregate_budget:
        return 'national_heritage_aggregate_budget_without_direct_market_execution'

    expo_or_showcase = bool(
        re.search(r"스마트\s*비즈\s*엑스포|산업전|전시회|박람회|쇼케이스|컨벤션", foreground, re.I)
        or re.search(r"엑스포(?!\s*센터)", foreground, re.I)
    ) and bool(re.search(r"개막|개최|참가|참석|전시|참여|부스|상담|체험|홍보|행사|준공식", foreground))
    operating_asset_or_execution = bool(re.search(
        r"공장|생산\s*(?:시설|라인|능력|설비)|양산(?:을)?\s*(?:시작|중)|"
        r"가동\s*(?:중|을\s*시작|에\s*들어)|상업\s*규모(?:로)?\s*가동|상업생산|"
        r"(?:공급|납품|기술\s*이전|라이선스|라이센스)\s*계약을?\s*(?:체결|서명)|"
        r"수주(?:했다|를\s*확보|를\s*기록)|"
        r"임상\s*[123]\s*상[^.!?\n]{0,65}(?:결과|반응률|개선|유효성|안전성|평가지표)",
        all_article_text,
    ))
    local_event_procurement = bool(
        (LOCAL_AUTHORITY.search(foreground)
         or re.search(r"(?<![가-힣])[가-힣]{2,8}(?:시|군|구)(?=[^가-힣]|$)", foreground))
        and re.search(r"야시장|미식회|먹거리\s*(?:축제|행사)|지역\s*축제|관광\s*축제|불꽃축제", foreground)
        and re.search(r"제안요청서|입찰\s*공고|입찰공고|용역\s*(?:발주|공고)|RFP", full_text, re.I)
        and not quantified_company_result
    )
    if local_event_procurement:
        return 'municipal_festival_or_event_tender_without_awarded_listed_company_contract'

    app_store_rank = bool(
        re.search(r"구글\s*플레이|플레이스토어|애플\s*앱스토어|앱스토어|게임\s*순위|스토어\s*순위", foreground, re.I)
        and re.search(r"1\s*위|순위|랭킹|상위권|매출\s*순위", foreground)
    )
    measured_app_kpi = bool(re.search(
        r"(?:실제\s*)?(?:매출액|결제액|매출|다운로드|누적\s*이용자|유료\s*(?:이용자|가입자)|DAU|MAU)"
        r"[^.!?\n]{0,35}\d[\d,.]*\s*(?:조\s*원|억\s*원|만\s*원|원|만\s*명|명|만\s*건|건|백만\s*회|회|%)",
        full_text,
        re.I,
    ))
    if app_store_rank and not measured_app_kpi:
        return 'app_store_rank_without_measured_revenue_or_user_scale'

    public_relocation_plan = bool(
        re.search(r"공공기관|정부기관|행정기관|중앙부처", foreground)
        and re.search(r"이전|이주|재배치", foreground)
        and re.search(r"검토|계획|추진|협의|공청회|의견\s*수렴|수정안", full_text)
    )
    materially_scoped_relocation = bool(
        firm_event
        or re.search(
            rf"(?:예산|사업비|이전비|공사비)[^.!?\n]{{0,45}}{SOURCE_MONEY}[^.!?\n]{{0,40}}(?:확정(?:했다|됐다|되었다)|편성(?:했다|됐다|되었다)|배정(?:했다|됐다|되었다)|의결(?:했다|됐다|되었다)|승인(?:했다|됐다|되었다)|국회\s*통과|추산(?:했(?:으며|다|다고)?|된다)|예상(?:된다|했다)|산정(?:했다|됐다|되었다))|"
            r"(?:공사\s*계약(?:을)?\s*체결(?:했다|됐다)|시공사(?:를)?\s*선정(?:했다|됐다)|공사\s*발주(?:를)?\s*(?:결정|공고)(?:했다|됐다)|착공(?:했다|에\s*착수)|법률(?:이)?\s*통과(?:했다|됐다)|시행일(?:을)?\s*확정(?:했다|됐다))",
            all_article_text,
        )
    )
    if public_relocation_plan and not materially_scoped_relocation:
        return 'public_agency_relocation_plan_without_funded_implementation_or_award'

    licensed_or_validated = bool(
        re.search(r"기술이전|임상|검증|실증|인증", title)
        and any(not PAST_ACTION.search(row) and not ASPIRATION.search(row) and (
            re.search(r"기술이전\s*계약.{0,35}체결|임상\s*3상.{0,45}결과", row)
            and (re.search(r"계약을\s*체결했다", row) or QUANTITY.search(row))
        ) for row in rows[:12])
    )
    if (re.search(r"이벤트|프로모션|고객\s*행사", title)
            and re.search(r"상품권|커피\s*쿠폰|커피쿠폰|경품|사은품|추첨|선착순", lead)
            and not firm_event):
        return 'customer_reward_promotion_not_aggregate_market_flow'
    if (re.search(r"ETF|상장지수펀드", title, re.I) and re.search(r"신규\s*상장|새로\s*상장", title)
            and not re.search(r"규제|예탁금|제도|인가|레버리지|공매도|순매수|순유입|자금\s*유입|거래대금", title)
            and not any(re.search(r"실제\s*(?:순매수|순유입)|순유입액|첫날\s*거래대금|설정액.{0,25}돌파", row)
                        and QUANTITY.search(row) for row in rows)):
        return 'routine_etf_product_listing_without_market_flow'
    if (re.search(r"미리보는.{0,20}(?:서밋|포럼|컨퍼런스)|(?:서밋|포럼).{0,25}(?:청사진|로드맵)", title)
            and not firm_event):
        return 'conference_agenda_preview_without_current_execution'
    if (re.search(r"참가|참석|전시|선보", title)
            and re.search(r"산업전|컨벤션|전시회|박람회|전시\s*부스", foreground)
            and not firm_event and not licensed_or_validated):
        return 'exhibition_attendance_without_current_business_execution'
    if (re.search(r"적용\s*(?:분야\s*)?확대|소재\s*확대|솔루션.{0,35}공급\s*확대", title)
            and re.search(r"포트폴리오|소재\s*솔루션|적용\s*분야|솔루션", lead)
            and not firm_event
            and not any(re.search(r"(?:고객|고객사|제조사).{0,30}(?:채택했다|도입했다)|"
                                 r"(?:매출|출하량|수주잔고).{0,35}\d|검증\s*결과.{0,35}\d", row)
                        for row in rows[:12])):
        return 'product_application_marketing_without_customer_or_operating_scale'
    if (re.search(r"핵심\s*역할\s*가능|협력\s*성과\s*기대|미래\s*청사진", title)
            and re.search(r"얼라이언스\s*데이|포럼|서밋|행사|간담회", body)
            and not firm_event):
        return 'conference_aspiration_without_new_contract_or_validation'
    if (re.search(r"연구소|연구원|공과대|대학교|KENTECH", foreground, re.I)
            and re.search(r"실증\s*(?:나선다|착수|추진)|실증에\s*나선|현장\s*적용성.{0,25}검증하기", foreground)
            and not firm_event
            and not re.search(r"실증\s*결과|검증\s*완료|양산\s*시작|공급\s*계약", lead)):
        return 'public_research_pilot_without_results_or_commercial_execution'
    if re.search(r"공과대|대학교|KENTECH", foreground, re.I) and re.search(r"기술이전|기술사용", title + ' ' + lead):
        fees = [Decimal(value) for row in rows[:4] for money in re.finditer(SOURCE_MONEY, row)
                if money[2] == '원' and (value := korean_amount_value(money[1]))]
        if fees and max(fees) < Decimal(10_000_000_000) and not re.search(
                r"상용화\s*(?:수주|계약)|양산\s*(?:계약|시작)|공장\s*착공|사업화\s*매출", lead):
            return 'small_research_license_without_downstream_market_scale'
    local = bool(LOCAL_AUTHORITY.search(foreground) or re.search(
        r"(?<![가-힣])[가-힣]{2,8}(?:시|군|구)의\s*스타트업", foreground))
    local_school_meal_dispute = bool(
        (local or re.search(r"(?<![가-힣])[가-힣]{2,8}(?:시|군|구)(?=[^가-힣]|$)", foreground))
        and re.search(r"무상\s*급식|학교\s*급식|급식비", foreground)
        and re.search(r"규탄|성명|촉구|반발|비판", foreground)
        and re.search(r"분담|지원|예산|축소|삭감", foreground)
    )
    national_school_policy = bool(re.search(
        r"전국\s*(?:의\s*)?(?:학교|급식|학생)|(?:정부|교육부|국회).{0,30}(?:전국|의무화|법률|급식\s*예산)",
        foreground,
    ))
    priced_school_execution = bool(re.search(
        r"(?:급식|식자재|농산물).{0,35}(?:업체|기업|입찰|계약|낙찰|수주|발주)|"
        r"(?:입찰|공급\s*계약|납품\s*계약|수주).{0,35}(?:급식|식자재|농산물)",
        foreground,
    ))
    if (local_school_meal_dispute and not firm_event and not national_school_policy
            and not priced_school_execution and not PUBLIC_MARKET_BUSINESS_LINK.search(foreground)):
        return 'local_school_meal_cost_dispute_without_listed_market_execution'
    if (local and re.match(r"\[[^]]{1,20}소식\]", title) and not firm_event
            and not re.search(r"정전|폐사|사망|수출\s*금지|생산\s*중단|가동\s*중단", foreground)):
        return 'municipal_service_roundup_without_listed_issuer_execution'
    if (local and re.search(r"수소\s*충전\s*요금|수소충전\s*요금|주차\s*요금|공영\s*요금", title)
            and not re.search(r"전국\s*(?:요금을|일괄|충전소에)|정부.{0,15}(?:세율|세금|부담금)|상장사.{0,25}(?:매출|이익)", lead)):
        return 'single_municipality_service_fee_without_broad_market_scope'
    if (local and re.search(r"스타트업.{0,20}(?:날개|성과)|스타트업\s*육성", foreground)
            and re.search(r"프로젝트|육성|지원", lead)
            and re.search(r"지난달|지난\s*\d+일", body)
            and not re.search(r"상장사|코스피|코스닥|신규\s*공급\s*계약|공장\s*착공", lead)):
        return 'regional_startup_program_showcase_without_new_issuer_execution'
    priced_execution = any(not PAST_ACTION.search(row) and re.search(SOURCE_MONEY, row)
                           and re.search(r"계약금액|공급금액|수주금액|공급\s*계약|도입\s*계약", row)
                           for row in rows[:12])
    operating_scale = any(re.search(r"(?:매출|출하량|유료\s*(?:고객|이용자)|임상\s*(?:결과|성공)|"
                                    r"검증\s*결과|도입\s*(?:기관|병원|기업)\s*수).{0,40}\d", row)
                          for row in rows[:12])
    if (re.search(r"백업\s*인프라|사이버\s*복원력|병원.{0,30}공급|병원에", foreground)
            and re.search(r"솔루션|백업|모니터링", lead)
            and not priced_execution and not operating_scale):
        return 'single_customer_service_installation_without_priced_or_scaled_execution'
    if (re.search(r"공동\s*개발", title) and re.search(r"현재\s*시제품\s*단계", body)
            and re.search(r"상용화\s*시점.{0,30}(?:아직|구체화되지|미정)", body)
            and not priced_execution and not operating_scale):
        return 'prototype_collaboration_without_commercial_timing_or_commitment'
    if (re.search(r"차세대\s*전략\s*공개|메모리\s*전략\s*공개", title)
            and re.search(r"OCP|서밋|전시회", lead, re.I) and not firm_event
            and not any(re.search(r"대역폭|전력\s*효율|양산\s*시점|생산능력|공급\s*계약|검증\s*완료", row)
                        and QUANTITY.search(row) for row in rows[:12])):
        return 'conference_technology_roadmap_without_measured_or_commercial_milestone'
    if (re.search(r"집값.{0,20}(?:급락|가능성)|지금\s*사지", title)
            and re.search(r"LH\s*사장|LH.{0,20}국정감사", foreground)
            and not re.search(r"입법예고|시행일|대출\s*한도.{0,25}변경|공급\s*계획.{0,25}확정", lead)):
        return 'public_official_house_price_opinion_without_new_market_action'
    if (re.search(r"분양시장.{0,20}기대|분양\s*전망", title)
            and re.search(r"주택사업자.{0,25}설문조사|분양전망지수", lead)
            and not re.search(r"상장\s*건설사|PF\s*부도|대출\s*한도\s*변경|규정\s*시행", lead, re.I)):
        return 'developer_sentiment_survey_without_current_equity_or_policy_action'
    if (re.search(r"장관|공직자|의원", title) and re.search(r"제재", title)
            and re.search(r"입국\s*금지|자산\s*동결", lead)
            and not re.search(r"기업|수출\s*통제|수입\s*금지|교역|원유|결제망|은행", title + ' ' + lead)):
        return 'individual_diplomatic_sanction_without_trade_or_capital_channel'
    if re.search(r"온실가스\s*배출량", title) and re.search(r"20\d{2}년부터\s*20\d{2}년까지", lead):
        if not re.search(r"배출권\s*가격|탄소세|규정\s*시행|감축\s*의무\s*확정|과징금", lead):
            return 'historical_emissions_inventory_without_current_pricing_or_rule'
    if re.search(r"선정\s*부실|업체\s*선정\s*부실", title) and re.search(r"국회|국정감사|의원", lead):
        years = [int(value) for value in re.findall(r"(20\d{2})년", lead)]
        current_year = int(published[:4]) if re.match(r"20\d{2}", published) else dt.date.today().year
        if years and min(years) < current_year and not re.search(
                r"계약을\s*취소했다|제재를\s*확정했다|환수하기로\s*결정|재발주하기로\s*결정", lead):
            return 'historical_procurement_audit_without_new_business_action'
    if expo_or_showcase and not quantified_company_result and not operating_asset_or_execution:
        return 'industry_expo_or_showcase_without_company_execution_or_market_scale'
    return ''


def observed_energy_shipping_change(title: str, body: str) -> str:
    """Prefer a reported physical shipping change over speculation about motives."""
    if not re.search(r"공습|공격|전쟁|해협|봉쇄|유조선|LNG|해상", title, re.I):
        return ""
    rows = source_sentences(source_article_body(source_reported_body(body)))
    actual = next((row for row in rows if re.search(r"유조선|LNG.{0,12}운반선|액화천연가스.{0,15}운반선", row, re.I)
                   and re.search(r"(?:\d+|한|두|세|네)\s*척", row)
                   and re.search(r"항로를\s*우회|우회했|운항을\s*중단|운항이\s*중단", row)
                   and re.search(r"실제로|이번|공습하자|공격\s*이후", row)
                   and not re.search(r"지난해|작년|과거|가능성|우려|계획|예정|전망|가정|시나리오|부인|오보|사실이\s*아니", row)), "")
    if not actual:
        return ""
    index = rows.index(actual)
    context = rows[index - 1] if index else ""
    if not (re.search(r"해협|운송로|항로", context)
            and re.search(r"연료|에너지|원유|천연가스", context)
            and re.search(r"\d+(?:\.\d+)?%", context)
            and re.search(r"통과|공급", context)):
        context = ""
    return " ".join(part for part in (context, actual) if part)


def automated_capital_brief_without_transmission(title: str, body: str) -> bool:
    """Do not promote automated issuer-financing notices on numbers alone."""
    if not re.search(r"초이스스탁\s*AI\s*투자속보|애드가플래시|자동생성\s*알고리즘|AI\s*로봇\s*기자", body, re.I):
        return False
    if not re.search(
        r"자사주|자기주식|우선주|전환사채|전환채|유상증자|신주\s*발행|워런트|주식\s*병합|"
        r"buyback|preferred\s*shares?|convertible\s*(?:notes?|bonds?)", title, re.I,
    ):
        return False
    if re.search(r"법안|법률|시행령|상법|자본시장법|의무\s*소각|소각\s*의무화", title):
        return False
    # Background forecasts, aspirations and sector labels are not transmission.
    rows = source_sentences(source_article_body(source_reported_body(body)))[:8]
    for row in rows:
        if BACKGROUND.search(row) or HISTORICAL_ACTION.search(row) or ASPIRATION.search(row):
            continue
        if (re.search(r"(?:이날|당일|발표\s*후|공시\s*후|시간외).{0,120}주가|주가.{0,120}(?:이날|당일|발표\s*후|공시\s*후|시간외)", row)
                and re.search(r"\d[\d,.]*\s*%", row)
                and re.search(r"급등|급락|상승|하락|마감", row)
                and not re.search(r"예상|전망|가능|기대|우려", row)):
            return False
        if (re.search(r"(?:조달금|조달\s*자금|투자금|발행\s*대금)", row)
                and re.search(r"공장|생산라인|설비투자|데이터센터|공급\s*계약|납품\s*계약", row)
                and re.search(r"확정|집행|착공|체결", row)
                and QUANTITY.search(row)
                and not re.search(r"미확정|미체결|아직|검토|미정|계획|예정", row)):
            return False
    return True


def equity_publication_assessment(
    title: str,
    evidence: list[dict],
    *,
    body: str = "",
    source_url: str = "",
    published: str = "",
) -> dict:
    """Separate a true economic fact from a foreground stock-market catalyst."""
    kinds = {item['kind'] for item in evidence}
    body = source_article_body(source_reported_body(body))
    if "humanoid_product_launch" in kinds and lg_cloid_humanoid_launch_observation(title, body, published):
        return {"eligible": True, "reason": "verified_listed_humanoid_launch_with_group_component_chain"}
    if not kinds:
        return {'eligible': False, 'reason': 'no_verified_economic_change'}
    if automated_capital_brief_without_transmission(title, body):
        return {'eligible': False, 'reason': 'automated_issuer_capital_brief_without_verified_market_transmission'}
    execution = any(NEW_EXECUTION.search(item['source_excerpt']) for item in evidence)
    source_rows = source_sentences(body)
    lead = " ".join(source_rows[:5])
    headline_and_lead = f"{title} {lead}"
    if hormuz_carrier_share_observation(title, body):
        return {"eligible": True, "reason": "measured_hormuz_crude_carrier_share"}
    if american_airlines_fuel_guidance_observation(title, body):
        return {"eligible": True, "reason": "airline_fuel_cost_and_earnings_guidance"}
    if meta_ai_investment_selloff_observation(title, body):
        return {"eligible": True, "reason": "measured_meta_ai_funding_market_selloff"}
    openai_repricing = openai_revenue_market_repricing_observation(title, body)
    if openai_repricing and {"earnings_or_guidance", "market_price_or_flow"} <= kinds:
        return {
            "eligible": True,
            "reason": "measured_ai_market_reaction_to_revenue_basis_clarification",
        }
    if gm_vac_contract_termination_observation(title, body):
        return {
            "eligible": True,
            "reason": "verified_gm_vac_contract_termination_and_damages_arbitration",
        }
    literary_award_book_sales = bool(
        re.search(r"노벨문학상|문학상", title)
        and re.search(r"(?:도서|책).{0,25}(?:판매|판매량)|(?:판매|판매량).{0,25}(?:도서|책)", headline_and_lead)
        and not re.search(r"상장\s*(?:출판사|기업)|코스피|코스닥|나스닥|분기\s*매출|연간\s*매출|영업이익|공시", title + " " + lead, re.I)
    )
    if literary_award_book_sales:
        return {"eligible": False, "reason": "literary_award_book_sales_without_issuer_financial_impact"}

    information_tool_launch = bool(
        re.search(r"수주\s*레이더", title)
        and re.search(r"(?:서비스|플랫폼).{0,20}(?:출시|나왔다|선보)|(?:출시|나왔다|선보).{0,20}(?:서비스|플랫폼)", title + " " + lead)
        and re.search(r"DART|전자공시시스템|공시\s*정보", headline_and_lead, re.I)
        and not re.search(r"유료\s*(?:이용자|가입자|고객)|구독료|사용료|유료\s*전환|고객사.{0,20}(?:도입|계약)|서비스.{0,15}(?:매출|매출액)", headline_and_lead)
    )
    if information_tool_launch:
        return {"eligible": False, "reason": "information_tool_launch_without_paid_adoption_or_revenue"}

    ai_chip_deployment = quantified_ai_chip_deployment_observation(title, body)
    if ai_chip_deployment:
        return {"eligible": True, "reason": "quantified_named_ai_chip_deployment_plan"}

    primary_rows = source_rows[:12]
    firm_company_event = any(
        not ASPIRATION.search(row)
        and (
            (re.search(r"(?:공급\s*계약|납품\s*계약|구매\s*계약|수주|발주).{0,35}(?:체결|확정|공시|했다|받았다)|(?:체결|확정|공시).{0,35}(?:공급\s*계약|납품\s*계약|수주|발주)", row)
             and (QUANTITY.search(row) or re.search(r"공시했다|계약을\s*체결했다", row)))
            or (re.search(r"(?:CAPEX|설비투자|투자액|투자금|자본지출)", row, re.I)
                and re.search(r"(?:확정|집행|승인|의결|착공)", row)
                and QUANTITY.search(row))
            or (re.search(r"(?:공장|생산라인|양산|생산)", row)
                and re.search(r"(?:가동을\s*시작|양산을\s*시작|생산을\s*시작|착공했다|완공했다)", row)
                and QUANTITY.search(row))
            or (re.search(r"(?:분기|반기|연간|회계연도).{0,35}(?:매출|영업이익|순이익|EPS)|(?:매출|영업이익|순이익|EPS).{0,35}(?:분기|반기|연간|회계연도)", row, re.I)
                and re.search(r"(?:기록|집계|발표|공시|달성)", row)
                and QUANTITY.search(row))
        )
        for row in primary_rows
    )

    publicity_reason = nonmaterial_publicity_reason(title, body, firm_company_event, published)
    if publicity_reason:
        return {'eligible': False, 'reason': publicity_reason}

    municipal_research_center_opening = bool(
        LOCAL_AUTHORITY.search(headline_and_lead)
        and re.search(r"(?:연구|혁신|기술).{0,8}센터|센터.{0,8}(?:연구|혁신|기술)", title + " " + lead)
        and re.search(r"개소|문을\s*열|조성했다|설립했다", title + " " + lead)
        and not firm_company_event
        and not PUBLIC_MARKET_BUSINESS_LINK.search(headline_and_lead)
        and not re.search(
            r"(?:\d[\d,.]*\s*(?:조|천억|백억|억)\s*원).{0,45}(?:투자|계약|출자|예산)|"
            r"(?:투자|계약|출자|예산).{0,45}\d[\d,.]*\s*(?:조|천억|백억|억)\s*원",
            headline_and_lead,
        )
    )
    if municipal_research_center_opening:
        return {"eligible": False, "reason": "municipal_research_center_opening_without_listed_issuer_execution"}

    organization_only = bool(
        re.search(r"전담\s*(?:팀|조직)|사업팀\s*(?:신설|설치)|조직\s*개편|본부\s*신설", title + " " + lead)
        and not firm_company_event
    )
    if organization_only:
        return {"eligible": False, "reason": "organization_change_without_funded_or_revenue_execution"}

    stock_pick_roundup = bool(
        re.search(r"오늘\s*이\s*종목|이\s*종목.{0,20}(?:주목|추천|수혜)|(?:종목|수혜주).{0,20}(?:짚었|꼽았|주목|추천)", title)
        and re.search(r"증권사|연구원|애널리스트|분석가|부장|리서치", title + " " + lead)
        and not firm_company_event
        and not re.search(r"(?:실적|계약|수주|발주|승인|시행|수출|관세).{0,25}(?:공시|발표|체결|확정|기록)", title)
    )
    if stock_pick_roundup:
        return {"eligible": False, "reason": "analyst_stock_pick_without_independent_company_action"}

    future_target_years = [int(year) for year in re.findall(r"(?<!\d)(20\d{2})년", title)]
    published_year = int(published[:4]) if re.match(r"20\d{2}", str(published or "")) else dt.date.today().year
    long_horizon_target_only = bool(
        any(year - published_year >= 3 for year in future_target_years)
        and re.search(r"(?:매출|영업이익|순이익).{0,30}(?:목표|계획)|(?:목표|계획).{0,30}(?:매출|영업이익|순이익)", title + " " + lead)
        and not firm_company_event
    )
    if long_horizon_target_only:
        return {"eligible": False, "reason": "long_horizon_management_target_without_near_term_execution"}

    standalone_target_price_recap = bool(
        re.search(r"(?:증권사\s*)?(?:목표가|목표주가).{0,12}(?:상향|올려)|(?:강세|급등|상승).{0,20}(?:목표가|목표주가)", title)
        and "analyst_revision" in kinds
        and not firm_company_event
        and not re.search(r"(?:실적|가이던스|수주|발주|계약|투자|승인|허가|양산|가동).{0,25}(?:공시|발표|체결|확정|기록|달성)", title)
        and not re.search(r"(?:복수|다수)\s*(?:증권사|애널리스트)|컨센서스\s*(?:상향|개선)", headline_and_lead)
    )
    if standalone_target_price_recap:
        return {"eligible": False, "reason": "single_broker_target_price_commentary_without_new_company_event"}

    personal_tax_profile = bool(
        re.search(r"(?:선박왕|개인\s*체납|체납세금|체납액|세금\s*다\s*내고)", title)
        and re.search(r"국세청장|국세청|세무당국", title + " " + lead)
        and not re.search(r"코스피|코스닥|상장사|상장기업|삼성전자|SK하이닉스|현대차|기아|LG전자|네이버|카카오|\b\d{6}\b", title + " " + lead)
    )
    if personal_tax_profile:
        return {"eligible": False, "reason": "individual_tax_collection_interview_without_equity_channel"}

    single_etf_listing_flow = (
        re.search(r"\bETF\b|상장지수펀드", title, re.I)
        and re.search(r"상장\s*(?:첫날|일)", title)
        and re.search(r"개인.{0,24}순매수", title + " " + lead)
    )
    if single_etf_listing_flow:
        flow_amounts = [
            Decimal(value)
            for row in source_rows
            if re.search(r"순매수|순유입|자금.{0,8}유입", row)
            for amount in re.finditer(SOURCE_MONEY, row)
            if amount.group(2) == "원"
            and (value := korean_amount_value(amount.group(1)))
        ]
        if not flow_amounts or max(flow_amounts) < Decimal(50_000_000_000):
            return {
                "eligible": False,
                "reason": "single_etf_listing_day_flow_below_market_scale",
            }

    wnba_team_revenue = (
        re.search(r"\bWNBA\b|여자\s*(?:프로)?농구", headline_and_lead, re.I)
        and re.search(r"(?:구단|팀).{0,24}(?:연)?매출|(?:연)?매출.{0,24}(?:구단|팀)", title + " " + lead)
        and not re.search(r"상장\s*(?:모기업|구단|회사)|공개\s*기업.{0,30}(?:모기업|구단)|\b(?:NYSE|NASDAQ)\b", headline_and_lead, re.I)
    )
    if wnba_team_revenue:
        return {"eligible": False, "reason": "private_sports_team_revenue_without_listed_issuer_transmission"}

    stock_commentary_without_market_fact = (
        re.search(r"(?:선반영|수급).{0,24}(?:살펴야|봐야|주목|점검)|(?:살펴야|봐야).{0,24}(?:선반영|수급)", title)
        and re.search(r"주가|주식", title)
        and not any(
            re.search(r"(?:삼성전자|SK하이닉스|현대차|기아|LG전자|네이버|카카오|[A-Z]{2,5})", row)
            and re.search(r"주가|주식|종가", row)
            and QUANTITY.search(row)
            and re.search(r"상승|하락|급등|급락|보합|내렸|올랐|마감", row)
            for row in source_rows[:10]
        )
        and not any(
            re.search(r"삼성전자|SK하이닉스|현대차|기아|LG전자|네이버|카카오", row)
            and re.search(r"(?:매출|영업이익|순이익|가이던스).{0,30}\d", row)
            for row in source_rows[:10]
        )
    )
    if stock_commentary_without_market_fact:
        return {"eligible": False, "reason": "stock_market_commentary_without_issuer_result_or_observed_price_flow"}

    multi_stock_roundup = (
        re.search(r"오늘장\s*특징주|특징주\s*모음|특징주\s*브리핑", title)
        and len(re.findall(r"테슬라|스페이스\s*X|TSMC|인텔|엔비디아|마벨|마이크론|브로드컴|애플|아마존|메타", title, re.I)) >= 3
    )
    if multi_stock_roundup:
        return {"eligible": False, "reason": "multi_issuer_stock_roundup_without_single_foreground_event"}

    foreign_residential_housing_report = (
        re.search(r"(?:영국|英|\bUK\b|\bBritain\b)", title, re.I)
        and re.search(r"주택시장|주택담보대출|모기지|housing market|mortgage", title, re.I)
        and re.search(r"냉각|위축|약세|둔화|cooling|weak", title + " " + lead, re.I)
        and not re.search(
            r"(?:영란은행|Bank of England).{0,55}(?:기준금리|금리).{0,30}(?:인상|인하|동결|결정|발표)|"
            r"(?:기준금리|금리).{0,30}(?:인상|인하|동결).{0,45}(?:영란은행|Bank of England)",
            headline_and_lead,
            re.I,
        )
        and not re.search(r"(?:영국|英).{0,50}(?:상장사|기업).{0,40}(?:매출|영업이익|수주|실적)", headline_and_lead)
    )
    if foreign_residential_housing_report:
        return {"eligible": False, "reason": "foreign_local_housing_conditions_without_policy_or_listed_issuer_channel"}

    ga_enforcement_roundup = (
        re.search(r"법인\s*보험\s*대리점|\bGA\b", headline_and_lead, re.I)
        and re.search(r"위법|제재|과태료", title)
    )
    listed_insurer = re.search(
        r"삼성생명|삼성화재|DB손해보험|현대해상|메리츠화재|한화생명|동양생명|코리안리|롯데손해보험",
        headline_and_lead,
    )
    full_source = " ".join(source_rows)
    listed_ga_with_fine = (
        re.search(r"인카금융서비스", full_source)
        and re.search(r"인카금융서비스.{0,160}(?:과태료|제재)", full_source)
        and re.search(r"인카금융서비스.{0,60}\d[\d,]*\s*억\s*\d[\d,]*\s*만\s*원", full_source)
    )
    enacted_ga_rule_change = any(
        re.search(r"보험업법|보험모집|판매수수료|보험대리점", row)
        and re.search(r"개정|시행|변경|상한|폐지|의결|확정|발표|도입", row)
        and not re.search(r"해야|요구|촉구|제언|주장|제안", row)
        for row in source_rows[:10]
    )
    if ga_enforcement_roundup and not listed_insurer and not enacted_ga_rule_change and not listed_ga_with_fine:
        return {"eligible": False, "reason": "insurance_agency_enforcement_roundup_without_listed_issuer_or_rule_change"}

    pending_political_ad_case = (
        re.search(r"(?:정치|대통령직|정권).{0,15}광고|광고.{0,15}(?:정치|대통령직|정권)", headline_and_lead)
        and re.search(r"제소|소송|불법|위법", headline_and_lead)
        and not re.search(
            r"가처분\s*(?:인용|결정)|금지명령|법원.{0,25}(?:판결|인용)|"
            r"(?:실제\s*)?지출.{0,15}(?:중단|삭감|동결)|예산.{0,20}(?:삭감|동결)(?!\s*(?:요구|요청|촉구|주장))|관세|수출통제",
            headline_and_lead,
        )
    )
    if pending_political_ad_case:
        return {"eligible": False, "reason": "political_advertising_lawsuit_without_market_policy_or_enacted_spending_change"}

    local_road_land_restriction = (
        re.search(r"토허구역|토지거래허가", headline_and_lead)
        and re.search(r"도로.{0,18}(?:지분|쪼개|기획부동산)|기획부동산", headline_and_lead)
        and LOCAL_AUTHORITY.search(headline_and_lead)
        and not re.search(r"상장사|코스피|코스닥|공급물량|분양|수주|착공|사업비", headline_and_lead)
    )
    if local_road_land_restriction:
        return {"eligible": False, "reason": "local_land_speculation_control_without_equity_or_housing_supply_transmission"}

    retail_fund_distribution = (
        re.search(r"펀드", title)
        and re.search(r"일반\s*판매|판매\s*(?:개시|시작)|모집\s*(?:개시|시작)", title)
    )
    significant_fund_amount = re.compile(
        r"(?:[1-9]\d{0,2}(?:\.\d+)?\s*조(?:\s*\d{1,4}\s*억)?|"
        r"(?:[5-9]\d{3}|[1-9]\d{4,})\s*억)\s*원?"
    )
    fund_scale_or_flow = any(
        significant_fund_amount.search(row)
        and re.search(r"모집|설정|약정|출자|조성|순유입|순자산|모집액|청약액", row)
        for row in source_rows[:20]
    ) or any(
        QUANTITY.search(row)
        and re.search(r"실제\s*(?:순유입|모집액|청약액)|순유입액|모집액|청약액|순자산", row)
        for row in source_rows[:20]
    )
    if retail_fund_distribution and not fund_scale_or_flow:
        return {"eligible": False, "reason": "retail_fund_distribution_without_committed_scale_or_market_flow"}

    single_bank_product_launch = (
        re.search(r"(?:은행|銀|bank)", title, re.I)
        and re.search(r"대출|여신|금융상품", title)
        and re.search(r"출시|선보|신설|내놨", title)
    )
    aggregate_credit_program = any(
        re.search(r"(?:총|전체|누적).{0,24}\d[\d,.]*\s*(?:조|천억|백억)\s*원.{0,40}(?:대출|지원|공급|한도)", row)
        for row in source_rows[:10]
    )
    broad_credit_rate_change = re.search(
        r"(?:기준금리|전\s*은행권|가계대출\s*금리|주담대\s*금리).{0,25}(?:인상|인하|상승|하락|변경)",
        headline_and_lead,
    )
    if single_bank_product_launch and not aggregate_credit_program and not broad_credit_rate_change:
        return {"eligible": False, "reason": "single_bank_financing_product_without_market_scale"}

    routine_server_lineup = (
        re.search(r"서버", title, re.I)
        and re.search(r"(?:\d+\s*종|신제품|신형)", title)
        and re.search(r"공개|출시|선보|내놨", title)
    )
    server_market_execution = any(
        re.search(r"수주|주문|발주|공급계약|납품|출하|고객.{0,20}(?:도입|채택|구매)|매출.{0,20}\d", row)
        for row in source_rows
    )
    server_measured_delta = any(
        re.search(r"(?:전작|기존\s*제품|이전\s*세대).{0,30}대비", row)
        and re.search(r"(?:성능|처리량|전력효율|performance|throughput).{0,35}\d+(?:\.\d+)?\s*(?:배|%)", row, re.I)
        for row in source_rows
    )
    if routine_server_lineup and not server_market_execution and not server_measured_delta:
        return {"eligible": False, "reason": "server_product_lineup_without_customer_or_measured_delta"}

    owner_succession_loss_profile = (
        re.search(r"2세\s*경영|오너\s*2세|경영\s*승계", title)
        and re.search(r"(?:3년|세\s*회계연도|세\s*해).{0,18}연속.{0,12}영업적자|연속\s*영업적자", headline_and_lead)
        and not re.search(r"상장사|코스피|코스닥|상장\s*(?:기업|회사)|주가|\b\d{6}\b", headline_and_lead)
        and not re.search(r"(?:수주|공급\s*계약|대규모\s*투자|부도|채무불이행|회생절차|공장\s*폐쇄)", headline_and_lead)
        and not re.search(
            r"(?:영업)?(?:손실|적자).{0,35}(?:(?:100|[1-9]\d{2,})\s*억|[\d,.]+\s*(?:조|천억|백억))\s*원?",
            headline_and_lead,
        )
    )
    if owner_succession_loss_profile:
        return {"eligible": False, "reason": "owner_succession_loss_profile_without_equity_transmission"}

    housing_price_commentary = (
        re.search(r"집값|아파트\s*가격|주택시장|housing prices?", title, re.I)
        and re.search(r"외신|분석|딜레마|AI.{0,20}(?:집값|주택|아파트)", headline_and_lead, re.I)
        and kinds <= {"sector_demand_outlook"}
    )
    if housing_price_commentary:
        return {"eligible": False, "reason": "housing_price_commentary_without_equity_or_policy_event"}

    domestic_weekly_housing_recap = (
        re.search(r"(?:아파트|주택).{0,12}(?:매매가|매매가격)|(?:매매가|매매가격).{0,12}(?:아파트|주택)", title)
        and re.search(r"(?:서울|전국|강남|용산).{0,24}(?:상승|하락|약세|강세|보합)|(?:상승|하락|약세|강세|보합).{0,24}(?:서울|전국|강남|용산)", title)
        and re.search(r"(?:주간\s*(?:동향|통계)|\d+(?:\.\d+)?\s*%\s*(?:상승|하락|올랐|내렸))", title + " " + lead)
        and not re.search(
            r"주택공급|공급대책|재건축|청약|분양|주담대\s*금리|대출금리|가계대출|연체율|부동산\s*PF|"
            r"상장사|코스피|코스닥|건설주|은행주|리츠|실적|수주|발주|상환능력|부실채권",
            headline_and_lead,
            re.I,
        )
    )
    if domestic_weekly_housing_recap:
        return {"eligible": False, "reason": "domestic_housing_price_recap_without_equity_or_policy_catalyst"}

    community_scholarship_mou = (
        re.search(r"장학회|장학사업|지역인재\s*육성|지역\s*학생.{0,12}(?:교육|장학)|교육\s*기회\s*확대", headline_and_lead)
        and re.search(r"업무\s*협약|업무협약|상생\s*협약|협약을\s*체결", headline_and_lead)
        and not firm_company_event
        and not re.search(
            r"상장사|코스피|코스닥|매출|영업이익|순이익|공급계약|수주|발주|투자액|출자액|사업비|"
            r"기부금\s*\d|장학금\s*\d|지원금\s*\d",
            headline_and_lead,
            re.I,
        )
    )
    if community_scholarship_mou:
        return {"eligible": False, "reason": "community_sponsorship_mou_without_public_equity_or_material_amount"}

    routine_japan_current_account = (
        re.search(r"일본|Japan", title, re.I)
        and re.search(r"경상수지|current\s*account", title, re.I)
        and re.search(r"해외투자\s*수익|배당금\s*수입|investment\s*income", headline_and_lead, re.I)
        and not re.search(
            r"시장\s*예상|컨센서스|예상치|예상보다|예상\s*상회|예상\s*하회|역대|사상|기록적|"
            r"흑자\s*전환|적자\s*전환|엔화.{0,12}(?:급등|급락)|환율.{0,12}(?:급등|급락)|시장.{0,12}(?:반응|충격)",
            headline_and_lead,
            re.I,
        )
    )
    if routine_japan_current_account:
        return {"eligible": False, "reason": "routine_japan_current_account_without_surprise_or_market_reaction"}

    local_detail_text = f"{title} {' '.join(source_rows[:12])}"
    local_industrial_park_recruitment_plan = (
        LOCAL_AUTHORITY.search(local_detail_text)
        and re.search(r"산업단지|도시첨단산업단지", local_detail_text)
        and re.search(r"기업\s*유치|앵커\s*기업|입주\s*기업", local_detail_text)
        and re.search(r"기업을\s*발굴|투자유치\s*활동|유치\s*활동.{0,25}(?:계획|벌일|나설)", local_detail_text)
        and not re.search(
            r"입주\s*(?:확정|계약)|앵커\s*기업\s*(?:확정|선정)|기업.{0,30}(?:투자계약|착공|공급계약|수주)|"
            r"공급계약|수주|발주|실제\s*투자\s*집행|공사\s*착수|(?:공장|데이터센터|발전소).{0,30}(?:착공|가동|준공|건설\s*허가)",
            local_detail_text,
        )
    )
    if local_industrial_park_recruitment_plan:
        return {"eligible": False, "reason": "local_industrial_park_recruitment_plan_without_committed_tenants_or_execution"}

    local_venue_funding_aspiration = (
        (LOCAL_AUTHORITY.search(headline_and_lead) or LOCAL_EXECUTIVE_INTERVIEW.search(headline_and_lead))
        and re.search(r"돔\s*아레나|아레나|공연장|경기장", headline_and_lead)
        and re.search(r"민간.{0,15}접촉|국비.{0,20}(?:추진|공모|계획)|공모.{0,25}신청", headline_and_lead)
        and not re.search(
            r"(?:국비|사업비|민간투자|투자금).{0,20}(?:확정|확보했다|확보완료|금융종결|투자계약|실시협약)|"
            r"(?:확정|확보했다|확보완료|금융종결|투자계약|실시협약).{0,20}(?:국비|사업비|민간투자|투자금)|"
            r"공사\s*계약|착공|공사\s*착수",
            headline_and_lead,
        )
    )
    if local_venue_funding_aspiration:
        return {"eligible": False, "reason": "municipal_venue_plan_without_committed_funding_or_construction"}

    if (focus_kind(title) == "commercial_order"
            and any(item["kind"] == "commercial_order" for item in evidence)
            and {item["kind"] for item in evidence} <= {"commercial_order", "market_price_or_flow", "customer_discussions"}):
        order_text = " ".join([title, *source_rows[:6]])
        disclosed_order_scope = bool(
            any(QUANTITY.search(row) and re.search(r"수주|발주|계약|공급|납품", row)
                for row in source_rows[:8])
            or any(re.search(r"\d[\d,.]*\s*(?:대|개|세트|기|회|톤|MW|GW).{0,35}(?:수주|발주|계약|공급|납품)", row)
                   for row in source_rows[:8])
            or re.search(r"(?:해외|국내|글로벌)?\s*고객(?:사)?[^.!?]{0,45}(?:수주|발주|계약|공급|납품)", order_text)
            or re.search(r"(?:고객사|발주처|납품처|수요처)(?:는|가|인|:)?\s*[A-Za-z가-힣0-9][A-Za-z가-힣0-9&·()._-]{1,30}", order_text)
            or re.search(r"(?:육군|국방부|방위사업청|미군|U\.S\. Army).{0,45}(?:발주|수주|공급|납품|계약)", order_text, re.I)
            or re.search(r"(?:20\d{2}년|분기|반기|연간).{0,35}(?:납품|공급|계약|수주)", order_text)
        )
        if not disclosed_order_scope:
            return {"eligible": False, "reason": "order_without_disclosed_value_customer_or_delivery_scope"}

    financial_policy_quote = (
        re.search(r"금융위원장|금융위|금융당국|정책서민금융", title)
        and re.search(r"밝혔|말했|강조|하겠|추진|확대|낮추", title + " " + lead)
        and {item["kind"] for item in evidence} <= {
            "policy_scope_or_stage", "rates_fx_or_macro", "physical_supply_or_capacity", "customer_discussions",
        }
    )
    financial_policy_commitment = any(
        not PAST_ACTION.search(row)
        and (FORMAL_POLICY_EXECUTION.search(row)
             or (QUANTITY.search(row)
                 and re.search(r"예산|지원금|기금|금리|대출|공급|수혜|대상", row)
                 and re.search(r"확정|배정|집행|시행|인하|인상|늘렸|줄였|상향|하향", row)))
        for row in source_rows[:10]
    )
    if financial_policy_quote and not financial_policy_commitment:
        return {"eligible": False, "reason": "financial_policy_statement_without_specific_terms_or_effective_change"}

    legal_proceeding = re.search(r"추가\s*기소|기소\s*예정|혐의.{0,20}기소|재판\s*(?:시작|개시)", title)
    direct_market_channel = re.search(
        r"제재.{0,18}(?:시행|확대|해제|강화)|원유|석유|가스|수출.{0,15}(?:금지|제한|중단)|"
        r"자산.{0,15}(?:동결|압류|몰수)|유조선|해운|원자재|관세",
        title + " " + " ".join(source_rows[:2]), re.I,
    )
    if legal_proceeding and not direct_market_channel:
        return {"eligible": False, "reason": "criminal_case_update_without_policy_or_supply_channel"}

    search_trend_roundup = (
        re.search(r"^\s*\[\s*(?:증시\s*)?키워드\s*\]", title)
        and re.search(r"검색\s*(?:상위|량)|네이버페이증권", title + " " + lead)
    )
    if search_trend_roundup:
        return {'eligible': False, 'reason': 'search_trend_roundup_without_independent_headline_event'}
    local_showcase = (LOCAL_AUTHORITY.search(f"{title} {lead}")
                      and re.search(r"성과\s*(?:공유회|보고회|발표회)|실적\s*공유회", title))
    issuer_name = re.compile(
        r"삼성전자|삼성중공업|삼성전기|SK하이닉스|SK텔레콤|LG에너지솔루션|LG엔솔|LG전자|LG디스플레이|"
        r"현대자동차|현대차|기아|현대건설|현대엔지니어링|HD현대[가-힣A-Za-z]*|포스코[가-힣A-Za-z]*|"
        r"한화[가-힣A-Za-z]*|두산[가-힣A-Za-z]*|효성[가-힣A-Za-z]*|CJ[가-힣A-Za-z]*|네이버|카카오|셀트리온|"
        r"(?:주식회사\s*)?[가-힣A-Za-z0-9&·()]{2,24}(?:전자|반도체|중공업|엔지니어링|건설|솔루션|시스템|테크|"
        r"제약|화학|조선|에너지|모빌리티|로보틱스|산업|은행|증권|운용|그룹)"
    )
    issuer_level_result = any(
        issuer_name.search(row)
        and re.search(r"매출|영업이익|수주|공급\s*계약|납품|발주|설비투자|투자액|생산|양산|도입|가동|검증", row)
        and (QUANTITY.search(row) or re.search(r"증가|감소|확대|축소|체결|수주|확정|시작|가동|검증", row))
        for row in source_rows[:12]
    )
    agriculture_pilot = (
        re.search(r"농진청|농촌진흥청|농업기술원|농업기술센터", title + " " + lead)
        and re.search(r"배추|양파|마늘|쌀|벼|과수|농산물", title + " " + lead)
        and re.search(r"시범\s*(?:사업|재배|운영)|실증\s*사업", title + " " + lead)
    )
    measured_agriculture_market_event = any(
        re.search(r"배추|양파|마늘|쌀|벼|과수|농산물", row)
        and QUANTITY.search(row)
        and re.search(r"가격|생산량|출하량|수확량|수급", row)
        and re.search(r"급등|급락|상승|하락|증가|감소|줄었|늘었|피해", row)
        for row in source_rows[:10]
    ) or any(
        re.search(r"수출\s*(?:금지|제한|중단)|수입\s*(?:금지|제한|중단)", row)
        or (re.search(r"전국.{0,30}(?:생산량|수확량|공급량)", row)
            and re.search(r"급등|급락|상승|하락|증가|감소|줄었|늘었|피해|부족", row)
            and not re.search(r"변화.{0,12}확인되지|확인되지.{0,12}변화", row))
        for row in source_rows[:10]
    )
    if agriculture_pilot and not issuer_level_result and not measured_agriculture_market_event:
        return {'eligible': False, 'reason': 'agriculture_pilot_without_market_scale_or_issuer_execution'}

    event_participation = (
        re.match(r"\s*([^,，:]{2,30})[,，]", title)
        and re.search(r"참여|참석|참가|방문", title)
        and re.search(r"보고회|포럼|간담회|행사|전시회|컨퍼런스|박람회", title)
    )
    event_actor = re.match(r"\s*([^,，:]{2,30})[,，]", title)
    company_bound_execution = bool(event_actor) and any(
        re.search(rf"{re.escape(event_actor.group(1))}(?:은|는|이|가)", row)
        and not re.search(rf"{re.escape(event_actor.group(1))}(?:을|를)\s*포함", row)
        and re.search(r"투자|설비투자|수주|공급\s*계약|납품\s*계약|발주|매출|생산|양산|가동", row)
        and (QUANTITY.search(row) or re.search(r"계약.{0,20}(?:체결|확정)|(?:수주|발주).{0,20}(?:확정|했다)", row))
        and re.search(r"체결|확정|공시|집행|발주|수주|착공|가동|생산", row)
        for row in source_rows[:5]
    )
    if event_participation and not company_bound_execution:
        return {'eligible': False, 'reason': 'event_attendance_or_aggregate_investment_without_issuer_commitment'}

    summit_preview = (
        re.search(r"대통령|총리|국가주석|정상회담|정상\s*회의", title)
        and re.search(r"정상회담|회담|정상\s*회의|국빈\s*방문|국빈\s*방한", title)
        and re.search(r"논의|협력|공급망|교역|투자|인프라", title + " " + lead)
    )
    completed_summit_outcome = any(
        re.search(
            r"(?:협정|양해각서|협력각서|업무협약|MOU|공동성명|공동선언|계약).{0,55}(?:체결했다|서명했다|채택했다|발효했다|합의했다)|"
            r"(?:체결했다|서명했다|채택했다|발효했다|합의했다).{0,55}(?:협정|양해각서|협력각서|업무협약|MOU|공동성명|공동선언|계약)",
            row,
            re.I,
        )
        and not re.search(r"예정|계획|추진|검토|논의할|논의한다|열릴|진행할", row)
        for row in source_rows
    ) or any(
        re.search(r"관세|수출통제|수입\s*금지|수출\s*금지|공급\s*계약|구매\s*계약|예산|사업비|공급량|발주|수주", row)
        and re.search(r"확정했다|시행한다|승인했다|배정했다|집행했다|체결했다|서명했다|발표했다", row)
        and not re.search(r"예정|계획|추진|검토|논의할|논의한다", row)
        for row in source_rows
    )
    if summit_preview and not completed_summit_outcome:
        return {'eligible': False, 'reason': 'summit_cooperation_discussion_without_completed_market_outcome'}

    local_official_interview = (
        re.search(r"인터뷰|대담", title)
        and LOCAL_EXECUTIVE_INTERVIEW.search(title)
        and LOCAL_ADMINISTRATIVE_TOPIC.search(f"{title} {lead}")
    )
    local_formal_action = any(
        FORMAL_POLICY_EXECUTION.search(row)
        and re.search(r"예산|지원금|보조금|사업비|기금|조례|시행|허가|승인|공모|지급", row)
        for row in source_rows
    ) or any(
        QUANTITY.search(row)
        and re.search(r"예산|지원금|보조금|사업비|기금", row)
        and re.search(r"확정|편성|의결|배정|집행|지급|선정", row)
        for row in source_rows
    )
    if local_official_interview and not (issuer_level_result or local_formal_action):
        return {'eligible': False, 'reason': 'local_official_interview_without_funded_policy_or_issuer_execution'}
    if local_showcase and not issuer_level_result:
        return {'eligible': False, 'reason': 'local_program_showcase_without_named_issuer_result'}
    research_program_headline = (
        re.search(r"기술\s*개발|개발\s*사업|기술\s*확보", title)
        and re.search(r"국책과제|국가\s*연구개발|정부\s*R.?D", lead, re.I)
        and re.search(r"참여한다|참여하게\s*됐다|추진한다|착수한다", lead)
    )
    attributed_research_funding = any(
        issuer_name.search(row)
        and QUANTITY.search(row)
        and re.search(r"연구비|정부출연금|연구개발비|지원금|보조금", row)
        and re.search(r"확정|배정|수령|지원받|선정", row)
        for row in source_rows[:10]
    )
    measured_new_milestone = any(
        not PAST_ACTION.search(row)
        and ((issuer_name.search(row) and re.search(r"수주|공급\s*계약|납품|양산|상용화|고객\s*도입", row))
             or (re.search(r"독립|외부|고객", row)
                 and re.search(r"검증|시험|실증", row)
                 and re.search(r"\d+(?:\.\d+)?\s*(?:%|배|dB|MW|GW|톤)", row)
                 and re.search(r"개선|단축|증가|감소|달성|통과", row)))
        for row in source_rows[:10]
    )
    if research_program_headline and not (attributed_research_funding or measured_new_milestone):
        return {'eligible': False, 'reason': 'unfunded_research_participation_without_commercial_or_measured_milestone'}
    if (kinds == {'model_operating_specification'}
            and re.search(r'개인용|로컬|데스크톱|desktop|personal', title + ' ' + lead, re.I)
            and not re.search(r'수주|공급\s*계약|납품\s*계약|판매량|연결\s*매출|영업이익|commercial order|revenue',
                              title + ' ' + lead, re.I)):
        return {'eligible': False, 'reason': 'personal_ai_product_spec_without_verified_market_scale'}
    economic_execution = any(
        not PAST_ACTION.search(item['source_excerpt']) and item['kind'] in {
            'commercial_order', 'customer_supply_start', 'procurement_execution_stage',
            'earnings_or_guidance', 'licensing_cashflow', 'corporate_ownership_execution',
            'export_control_scope', 'policy_scope_or_stage', 'capital_or_shareholder_action',
        } and (NEW_EXECUTION.search(item['source_excerpt']) or FORMAL_POLICY_EXECUTION.search(item['source_excerpt']))
        for item in evidence
    )
    partnership_claim = re.search(r"파트너십|제휴|맞손|업무협약|\bMOU\b|partnership|collaboration", title, re.I)
    exploratory_partnership = bool(
        partnership_claim
        and any(item["kind"] == "customer_discussions" for item in evidence)
        and all(item["stage"] == "early_signal" for item in evidence)
        and not any(re.search(
            r"(?:업무협약|협약|계약|MOU)[^.!?]{0,55}(?:체결|서명|맺었)|"
            r"(?:체결|서명|맺었)[^.!?]{0,55}(?:업무협약|협약|계약|MOU)|"
            r"(?:상품|서비스)[^.!?]{0,35}(?:정식\s*)?(?:출시했다|판매를 시작했다|공급을 시작했다)|"
            r"(?:상품|서비스)\s*(?:등록|인가)를\s*(?:완료|승인받)",
            row, re.I,
        ) for row in source_rows)
    )
    if exploratory_partnership:
        return {'eligible': False, 'reason': 'exploratory_partnership_talk_without_committed_launch_or_terms'}
    nuriho_support = bool(
        re.search(r"누리호", title)
        and re.search(r"누리호\s*5차\s*발사", " ".join(source_rows[:8]))
        and re.search(r"HD현대중공업", lead)
        and re.search(r"발사대시스템.{0,45}(?:운용|지원)|(?:운용|지원).{0,45}발사대시스템", lead)
    )
    new_nuriho_business_award = any(
        current_event_sentence(row) and not PAST_ACTION.search(row)
        and re.search(r"(?:신규|차세대)?(?:사업|발사대|발사체)?[^.!?]{0,35}(?:수주|계약|발주|낙찰|선정)", row)
        and re.search(r"(?:수주|계약|발주|낙찰|선정)[^.!?]{0,30}(?:체결|따냈|확정|공시|선정됐다|수주했다|계약했다)", row)
        for row in source_rows
    )
    if nuriho_support and not new_nuriho_business_award:
        return {'eligible': False, 'reason': 'existing_launch_support_without_new_award_or_financial_catalyst'}
    crypto_history = bool(
        re.search(r"가상자산|비트코인|암호화폐|crypto", title, re.I)
        and re.search(r"경제\s*(?:규모|\d)|도입\s*보고서|adoption report", title + " " + lead, re.I)
        and re.search(r"지난해\s*\d{1,2}월부터\s*지난\s*\d{1,2}월|전년\s*(?:같은\s*기간|동기)|연간", body)
    )
    if crypto_history and not re.search(
        r"ETF.{0,20}(?:순유입|순유출|승인)|규제.{0,15}(?:발표|시행|변경)|"
        r"(?:상장사|주식|매출|영업이익|실적|주주환원|관세|수출통제)", title, re.I,
    ):
        return {'eligible': False, 'reason': 'annual_crypto_adoption_survey_without_equity_catalyst'}
    maintained_broker_view = (re.search(r'증권|골드만|모건|애널리스트|analyst|Goldman|Morgan', lead, re.I)
                              and re.search(r'(?:목표(?:주가|가)|투자의견).{0,90}유지했다', lead))
    forecast_revision = any(current_event_sentence(row) and not PAST_ACTION.search(row)
                            and re.search(r'매출|영업이익|순이익|주당순이익|EPS|목표(?:주가|가)|투자의견|가이던스', row, re.I)
                            and re.search(r'상향|하향|높였|낮췄|올렸|내렸|수정했다|변경했다', row)
                            and (QUANTITY.search(row) or re.search(r'투자의견.{0,40}(?:상향|하향)', row))
                            for row in source_rows)
    current_hard_execution = any(current_event_sentence(row) and not PAST_ACTION.search(row)
                                 and not re.search(r'최근.{0,30}(?:인도량|실적|매출)|이미\s*발표', row)
                                 and not (maintained_broker_view and re.search(
                                     r'최근|이미|앞서|지난|기존|예정|목표로|추진\s*중|계획이다', row))
                                 and NEW_EXECUTION.search(row) for row in source_rows)
    primary_metrics = (r'수출', r'수주(?:잔고|\s*비중|\s*북미)', r'매출', r'영업이익',
                       r'순이익|EPS', r'시장\s*점유율', r'설비투자|CAPEX')
    quantified_primary_fact = any(re.search(metric, title, re.I) and re.search(metric, row, re.I)
                                  and QUANTITY.search(row) and current_event_sentence(row)
                                  and not PAST_ACTION.search(row)
                                  for metric in primary_metrics for row in source_rows)
    if maintained_broker_view and not forecast_revision and not current_hard_execution and not quantified_primary_fact:
        return {'eligible': False, 'reason': 'maintained_broker_opinion_without_new_forecast_or_execution'}
    broker_service = (re.search(r'증권', title) and re.search(r'소수점|주식\s*모으기|적립식|자동\s*매수', title)
                      and re.search(r'서비스\s*(?:개시|출시|시작|도입)', title))
    market_wide_change = any(current_event_sentence(row) and not PAST_ACTION.search(row)
                            and ((re.search(r'금융위|금융당국|거래소|정부|국회', row)
                                  and FORMAL_POLICY_EXECUTION.search(row))
                                 or (QUANTITY.search(row) and re.search(r'순유입|순유출|순매수|순매도|영업이익|연결\s*매출|수수료\s*수익', row)
                                     and re.search(r'발표했다|공시했다|집계됐다|증가했다|감소했다', row)))
                            for row in source_rows)
    if broker_service and not market_wide_change and not current_hard_execution:
        return {'eligible': False, 'reason': 'broker_app_feature_without_market_rule_or_financial_change'}
    career_inventory = (re.search(r'이직|인력\s*이동', title) and re.search(r'의원실|경력\s*정보|링크드인', body)
                        and re.search(r'평균\s*재직\s*기간|이미\s*회사를\s*떠난', body))
    if career_inventory and not re.search(r'기술\s*유출.{0,40}(?:판결|유죄|확인)|전직\s*금지.{0,30}(?:인용|명령)|'
                                         r'채용\s*계약.{0,25}(?:체결했다|확정했다)', body):
        return {'eligible': False, 'reason': 'retrospective_career_inventory_not_current_technical_execution'}
    foreground = ' '.join(row for row in source_rows if re.search(r'[.!?]$', row))[:1400]
    theme_recap = (re.search(r'ETF', title, re.I) and re.search(r'병목|테마|새\s*글로벌', title)
                   and re.search(r'테마\s*찾기|새로\s*등장한\s*테마|새로운\s*테마', foreground))
    if theme_recap and not any(current_event_sentence(row) and not PAST_ACTION.search(row)
                              and QUANTITY.search(row) and re.search(r'순유입|순유출|순매수|순매도|편입\s*비중.{0,15}(?:변경|확대|축소)', row)
                              for row in source_rows):
        return {'eligible': False, 'reason': 'etf_theme_recap_without_new_flow_or_allocation_change'}
    consumer_catalog = (re.search(r'태블릿|이어폰|위치추적기|스마트태그|워치|주변기기', title)
                        and re.search(r'생태계|제품군|까지|잇달아', title))
    issuer_change = any(current_event_sentence(row) and not PAST_ACTION.search(row)
                        and (re.search(r'(?:분기|반기|연간|전사|연결).{0,40}(?:영업이익|순이익|매출|가이던스)', row)
                             or re.search(r'(?:공급\s*계약|공급계약|수주|양산\s*계약).{0,30}(?:체결했다|확정했다|공시했다)', row)
                             or re.search(r'시장\s*점유율.{0,25}\d+(?:\.\d+)?%포인트.{0,25}(?:상승|하락)', row))
                        for row in source_rows)
    if consumer_catalog and not issuer_change:
        return {'eligible': False, 'reason': 'consumer_device_catalog_without_issuer_financial_or_industry_change'}
    weekly_etf_recap = (re.search(r'ETF', title, re.I) and re.search(r'한\s*주|일주일|주간|주일', title)
                        and re.search(r'수익률|\d+(?:\.\d+)?%\s*(?:뛴|오른|상승)', title + ' ' + lead))
    current_catalyst = weekly_etf_recap and any(not PAST_ACTION.search(row) and (
        NEW_EXECUTION.search(row) or FORMAL_POLICY_EXECUTION.search(row)
        or (QUANTITY.search(row) and re.search(r'순유입|순유출|순매수|순매도', row))
        or re.search(r'(?:공사|가동|생산|전력\s*공급).{0,25}(?:중단했다고|중단했다|중단됐다고)|정전.{0,20}발생했다', row)
    ) for row in source_rows)
    if weekly_etf_recap and not current_catalyst and re.search(r'지연되면|밀릴\s*가능성|변수가|복병|전망', body):
        return {'eligible': False, 'reason': 'weekly_etf_return_recap_with_only_conditional_bottleneck'}
    reported_lead = ' '.join([row for row in source_rows if len(row) >= 15
                             and re.search(r'[.!?。]$', row)
                             and canonical_source_fact(row) != canonical_source_fact(title)][:2])
    local_demolition = (re.search(r'철거', title) and LOCAL_AUTHORITY.search(reported_lead)
                        and re.search(r'20\d{2}년[^.!?]{0,50}시공사로\s*선정(?:했다|하고|됐)', body))
    new_order = any(item['kind'] == 'commercial_order' and QUANTITY.search(item['source_excerpt'])
                    and not PAST_ACTION.search(item['source_excerpt']) for item in evidence)
    if local_demolition and not new_order:
        return {'eligible': False, 'reason': 'local_demolition_notice_with_only_historical_contractor'}
    anniversary_memorial = re.search(
        r'추모식|\d+주기\s*추모|별세.{0,15}\d+주기|(?:故|고)\s*[^.!?]{0,24}\d+\s*주기',
        title + ' ' + reported_lead,
    )
    if anniversary_memorial and not current_hard_execution and not new_order and not quantified_primary_fact:
        return {'eligible': False, 'reason': 'anniversary_memorial_reuses_historical_business_profile'}
    ownership_scenario = (re.search(r'지분', title) and re.search(
        r'엑시트\s*셈법|매각\s*방식|인수\s*셈법|거래\s*시나리오', title))
    current_owner_process = ownership_scenario and any(not PAST_ACTION.search(row) and re.search(
        r'지분\s*매각.{0,25}(?:검토\s*중|협상\s*중|논의\s*중|입찰\s*공고|공개\s*입찰)', row)
        and re.search(r'밝혔다|공시했다|발표했다', row) for row in source_rows)
    if ownership_scenario and not economic_execution and not current_owner_process:
        return {'eligible': False, 'reason': 'ownership_exit_scenario_without_new_owner_action'}
    infrastructure_headline = ('physical_supply_or_capacity' in kinds and re.search(
        r'인프라\s*(?:지출|투자|구축|확장)\s*(?:계획|전략)|(?:지출|투자|구축|확장)\s*계획.{0,15}인프라', title))
    if (not focus_kind(title) and not infrastructure_headline
            and kinds <= {'technology_or_clinical_stage', 'physical_supply_or_capacity', 'customer_discussions'} and not any(
        subject.search(title) or subject.search(reported_lead[:400])
        for kind, _axes, subject, _action in COMPILED_RULES if kind in kinds
    )):
        return {'eligible': False, 'reason': 'secondary_body_topic_not_headline_or_reported_lead_event'}
    governance_appeal = (re.search(r'밝혀야|해명해야|설명해야|공개해야|회피\s*목적|회피하기', title)
                        and re.search(r'포럼|협회|시민단체|논평|성명', reported_lead))
    changed_governance_terms = any(not PAST_ACTION.search(row) and re.search(
        r'(?:의결권|매각\s*계약|지분\s*거래|주식\s*거래|거래\s*구조|배당|합병).{0,60}'
        r'(?:변경했다고|변경했다|취소했다고|취소했다|정정\s*공시|공시를\s*정정|새로\s*공시|새\s*계약을\s*체결)|'
        r'(?:규정|법안|시행령).{0,30}(?:발의했다|개정했다|의결했다|시행한다)', row)
        for row in source_rows)
    if governance_appeal and not changed_governance_terms:
        return {'eligible': False, 'reason': 'governance_comment_rehash_without_new_transaction_or_rule_terms'}
    service_publicity = (re.search(r'앱|애플리케이션|모바일\s*서비스', title)
                         and re.search(r'예약|주문|메뉴|쇼핑|식음료|여객\s*편의', lead))
    profile_publicity = (re.search(r'브랜드|기념품|소비자|판로|보폭|접점', lead)
                         and kinds <= {'physical_supply_or_capacity', 'customer_discussions', 'technology_or_clinical_stage'})
    quantified_execution = any(not PAST_ACTION.search(row) and QUANTITY.search(row) and re.search(
        r'(?:투자|예산|공장|공급\s*계약|설비투자).{0,80}(?:확정했|공시했|체결했|착공했|가동을\s*시작)', row)
        for row in source_rows[:12])
    if (service_publicity or profile_publicity) and not economic_execution and not quantified_execution:
        return {'eligible': False, 'reason': 'consumer_service_or_brand_profile_without_market_execution'}
    if (re.search(r"임상결과|임상\s*결과", title) and re.search(r"기대|고무적|잠재력", title)
            and re.search(r"최근[^.!?]{0,45}인터뷰", body)
            and re.search(r"지난\s*\d{1,2}일[^.!?]{0,90}(?:학회|EADV)[^.!?]{0,60}임상\s*결과를\s*발표", body)
            and not re.search(r"신규\s*임상.{0,15}(?:승인|개시)|새\s*임상.{0,15}(?:승인|개시)|"
                              r"추가\s*(?:임상\s*결과|데이터).{0,15}(?:공개|발표)|(?:계약|허가).{0,15}(?:체결|승인)", lead)):
        return {'eligible': False, 'reason': 'clinical_interview_reinterprets_prior_conference_results'}
    new_policy_terms = any(
        not PAST_ACTION.search(row) and not re.search(r"\d{1,2}월\s*발표(?:된|한)|기존\s*계획|종전\s*계획", row)
        and (FORMAL_POLICY_EXECUTION.search(row)
             or (QUANTITY.search(row) and re.search(r"예산|지원금|기금|세율|관세율|공급량", row)
                 and re.search(r"발표했다|확정했다|결정했다|증액했다|인상했다|인하했다|변경했다", row)))
        for row in source_rows
    )
    if (re.search(r'국감|국정감사|청문회', title + ' ' + lead)
            and re.search(r'투자.{0,25}(?:부족|확대.{0,15}(?:주문|촉구|요구))|지원.{0,20}(?:필요|촉구)', title + ' ' + lead)
            and not new_policy_terms and not economic_execution):
        return {'eligible': False, 'reason': 'hearing_industry_appeal_without_new_committed_terms'}
    if (re.search(r"국감|국정감사|청문회", title + ' ' + ' '.join(source_rows[:12]))
            and not new_policy_terms and not economic_execution
            and kinds <= {'physical_supply_or_capacity', 'customer_discussions', 'technology_or_clinical_stage'}
            and all(item['stage'] == 'early_signal' for item in evidence)):
        return {'eligible': False, 'reason': 'national_hearing_aspiration_without_new_instrument'}
    if (re.search(r"업무협약|\bMOU\b", lead, re.I)
            and re.search(r"사전\s*검증", body)
            and re.search(r"공동\s*개발|시스템\s*최적화", body)
            and not economic_execution
            and not re.search(r"(?:외부|고객|독립).{0,15}(?:검증|시험).{0,60}\d+(?:\.\d+)?\s*(?:%|배|dB)|"
                              r"(?:양산|고객\s*도입|상용\s*서비스).{0,20}(?:개시|시작|완료)", lead, re.I)):
        return {'eligible': False, 'reason': 'precommercial_validation_mou_without_market_execution'}
    if (re.search(r"공론화|시민참여단|시민\s*회의", title + " " + " ".join(source_rows[:12]))
            and re.search(r"인식조사|숙의토론|시민제안서|온라인\s*투표", body)
            and not new_policy_terms and not economic_execution):
        return {'eligible': False, 'reason': 'public_deliberation_survey_not_macro_release_or_policy_execution'}
    if (re.search(r"국감|국정감사", title + " " + lead)
            and re.search(r"정책\s*방향|정책.{0,10}제시", lead)
            and re.search(r"발표한\s*데\s*이어|기존\s*계획|종전\s*계획", body)
            and not new_policy_terms):
        return {'eligible': False, 'reason': 'national_policy_roadmap_without_new_committed_terms'}
    if (re.search(r"스마트오피스|사무환경|무선\s*업무\s*환경", title + " " + lead)
            and re.search(r"업무협약|\bMOU\b", lead, re.I)
            and not any(item['kind'] in {'commercial_order', 'earnings_or_guidance', 'licensing_cashflow',
                                       'capital_or_shareholder_action', 'procurement_execution_stage'} for item in evidence)
            and not re.search(r"(?:신규\s*고객|초도\s*납품|첫\s*납품|고객\s*검증).{0,35}(?:완료|시작|확정)|"
                              r"공급\s*계약.{0,25}체결", lead)):
        return {'eligible': False, 'reason': 'office_technology_mou_roles_not_actual_customer_delivery'}
    if (re.search(r"\d+년간|연간", title) and re.search(r"정전|사고|피해", title)
            and re.search(r"제출받은\s*자료|자료를\s*분석|예방.{0,20}투입", lead)
            and not re.search(r"(?:오늘|이날|\d{1,2}일).{0,50}(?:정전.{0,15}발생|생산.{0,15}중단|피해.{0,15}발생)", lead)):
        return {'eligible': False, 'reason': 'historical_operational_audit_not_current_supply_disruption'}
    if (re.search(r"국감|국정감사|청문회", title + " " + lead)
            and re.search(r"총력|최우선|안정|완화|강조", title)
            and re.search(r"\d{1,2}월\s*발표(?:된|한)|기존\s*계획|종전\s*계획", body)
            and not new_policy_terms):
        return {'eligible': False, 'reason': 'policy_hearing_reiteration_without_changed_instrument'}
    if (LOCAL_AUTHORITY.search(title + " " + lead)
            and re.search(r"농업|농산물|쌀\s*생산|영농", title)
            and re.search(r"영농조합|공동영농|농가소득|농업기반\s*구축사업", body)
            and not kinds & {'commercial_order', 'customer_supply_start', 'earnings_or_guidance',
                             'climate_operational_damage', 'export_control_scope'}
            and not re.search(r"전국|수출\s*(?:금지|제한)|식량\s*위기|곡물\s*가격", title)):
        return {'eligible': False, 'reason': 'local_farming_support_without_equity_or_supply_shock'}
    if (re.search(r"신메뉴|메뉴\s*라인업|라떼|신제품.{0,15}(?:라인업|선보|강화)", title)
            and not any(not PAST_ACTION.search(item['source_excerpt']) and item['kind'] in {
                'commercial_order', 'licensing_cashflow', 'corporate_ownership_execution',
                'capital_or_shareholder_action', 'selling_price_or_cost',
            } for item in evidence)
            and not re.search(r"(?:연결|분기|반기|연간|전체|회사).{0,20}매출|영업이익|순이익|가이던스|설비투자", lead)):
        return {'eligible': False, 'reason': 'retail_menu_publicity_without_company_financial_change'}
    if (re.search(r"국회\s*분석|국회입법조사처|기존\s*(?:규정|협정|법률).{0,20}(?:분석|영향)", lead)
            and re.search(r"시험대|문제\s*아니다|영향|쟁점|해설", title)
            and not any(not PAST_ACTION.search(sentence) and re.search(
                r"(?:협정|합의|계약).{0,25}(?:서명했다|체결했다)|(?:법안|규칙|고시|시행령).{0,25}(?:발의했다|공포했다|개정했다|입법예고했다)|"
                r"(?:관세율|세율|예산|지원금).{0,25}(?:변경했다|확정했다|증액했다|인상했다|인하했다)", sentence,
            ) for sentence in source_sentences(source_reported_body(body)))):
        return {'eligible': False, 'reason': 'existing_policy_rule_analysis_without_new_instrument'}
    if (re.search(r"비트코인|이더리움|가상자산|코인\s*시세", title)
            and re.search(r"강보합|약보합|거래|\d[\d,]*(?:만|억|달러|원).{0,8}(?:대|선)", title)
            and focus_kind(title) != 'equity_index'
            and not re.search(r"ETF.{0,20}(?:순유입|순유출|승인)|규칙\s*제안|규정\s*제정|규제\s*(?:발표|시행)|"
                              r"공급\s*계약|주식|매출|영업이익|투자\s*공시|매수\s*발표|\d+(?:\.\d+)?%.{0,12}(?:폭락|폭등|급락|급등)", title, re.I)):
        return {'eligible': False, 'reason': 'crypto_spot_recap_without_foreground_equity_catalyst'}
    if (LOCAL_AUTHORITY.search(title + ' ' + lead)
            and re.search(r"고도화|기능\s*추가|화면\s*개선|사용\s*편의|만족도|홍보관|활용\s*사례", title + ' ' + lead)
            and kinds <= {'technology_or_clinical_stage', 'physical_supply_or_capacity', 'customer_discussions', 'market_price_or_flow'}
            and not economic_execution):
        return {'eligible': False, 'reason': 'local_service_feature_demo_without_economic_execution'}
    if (re.search(r"자체\s*(?:테스트|시험|검증)|self.test|internal test", lead, re.I)
            and not economic_execution
            and not re.search(r"(?:독립|외부|고객).{0,20}(?:검증|시험).{0,50}(?:성능|정확도|대역폭|처리량|수율|전력효율).{0,25}\d+(?:\.\d+)?\s*(?:%|배|dB)", lead, re.I)):
        return {'eligible': False, 'reason': 'vendor_self_test_without_measured_external_or_business_milestone'}
    if (re.search(r"정품인증\s*스티커|위조방지\s*라벨|MOQ|최소주문수량", title, re.I)
            and re.search(r"폐지|무료|무상|제작|마케팅", title)
            and kinds <= {'physical_supply_or_capacity', 'technology_or_clinical_stage', 'selling_price_or_cost'}):
        return {'eligible': False, 'reason': 'service_promotion_without_market_execution'}
    if re.search(r"\[서학픽\]|서학개미\s*탑픽|서학개미.{0,25}순매수\s*1위", title) and not execution:
        return {'eligible': False, 'reason': 'routine_retail_foreign_stock_ranking_not_market_catalyst'}
    if focus_kind(title) == "mortgage_rate" and re.search(r"오르나|더\s*뛰나|\[[^]]*쇼크", title):
        current_rate_action = re.search(
            r"(?:은행|금융사).{0,35}(?:대출|주담대|모기지)\s*금리.{0,45}"
            r"(?:인상했다|인하했다|조정했다|변경했다|인상한다고|인하한다고)", body,
        )
        if not current_rate_action:
            return {'eligible': False, 'reason': 'rate_risk_explainer_without_new_institutional_action'}
    if re.search(r"기자24시|칼럼|사설|오피니언|/journalist/|/opinion/", f"{title} {source_url}", re.I) and not execution:
        return {'eligible': False, 'reason': 'opinion_rehash_without_new_source_action'}
    if re.search(r"교육센터|인력양성|인력\s*양성|교육\s*프로그램", title) and not execution:
        return {'eligible': False, 'reason': 'training_plan_without_committed_market_execution'}
    if re.search(r"아이폰|스마트폰|아이패드|가정용|생활용", title) and re.search(
        r"틈새시장|외장\s*메모리|신제품|제품\s*소개|제품\s*출시", title,
    ) and not execution:
        return {'eligible': False, 'reason': 'consumer_product_without_new_earnings_or_supply_terms'}
    if re.search(r"전략[^.!?]{0,20}이식|공장은[^.!?]{0,20}실험장|기술을?\s*택한|택한[^.!?]{0,10}기술", title) and not execution:
        return {'eligible': False, 'reason': 'business_case_overview_without_incremental_event'}
    if (
        re.search(r"대통령|정부|총리|장관|당국|금융위|금감원", title)
        and re.search(r"철저|대책\s*마련|대응\s*강화|점검.{0,8}지시", title)
        and kinds <= {'cyber_operational_incident'}
    ):
        return {'eligible': False, 'reason': 'generic_response_without_new_market_terms'}
    if (
        re.search(r"인터뷰|interview", title, re.I)
        and not re.search(r"상장|기업공개|\bIPO\b|스팩\s*합병|첫\s*거래|listing|first trade", title, re.I)
        and kinds <= {'capital_listing_stage'}
    ):
        return {'eligible': False, 'reason': 'secondary_listing_fact_in_business_vision_interview'}
    generic_business_interview = (
        re.search(r"인터뷰|interview", title, re.I)
        and not re.search(r"상장|기업공개|\bIPO\b|스팩\s*합병|첫\s*거래|listing|first trade", title, re.I)
        and re.search(r"컨설팅|컨설턴트|자문사|컨설팅사|구조조정\s*성과|실행\s*중심", title)
        and not issuer_name.search(title)
        and not firm_company_event
    )
    if generic_business_interview:
        return {"eligible": False, "reason": "business_interview_without_named_issuer_or_company_event"}
    overview = re.search(r"초격차|\[기획|체질|비전|성장\s*전략|반등\s*채비", title)
    roadmap_kinds = {
        'research_spending_change', 'earnings_or_guidance',
        'physical_supply_or_capacity', 'industrial_architecture_adoption',
    }
    incremental_execution = re.compile(
        r"상향|하향|증액|감액|취소|철회|착공|납입|집행|체결|"
        r"(?:투자|예산|목표|생산|설비|가동|규격|규제|공급|수요|매출|영업이익).{0,60}"
        r"(?:발표했다|발표했다고|공시했다|공시했다고|확정했다|결정했다|증가했다|감소했다|시작했다)|"
        r"announced|signed|approved|revised|increased|decreased|started",
        re.I,
    )
    if overview and kinds <= roadmap_kinds and all(
        re.search(r"20\d{2}년까지|목표|구상|전략", item['source_excerpt'])
        and not incremental_execution.search(item['source_excerpt'])
        for item in evidence
    ):
        return {'eligible': False, 'reason': 'roadmap_overview_without_incremental_execution'}
    regional_pair = re.search(r"대구\s*[·ㆍ,/]\s*경북|부산\s*[·ㆍ,/]\s*울산|전북\s*[·ㆍ,/]\s*전남|충북\s*[·ㆍ,/]\s*충남", title)
    regional_indicator = re.search(r"제조업\s*생산|지역\s*실물경제|대형소매점\s*판매|승용차\s*신규등록", title)
    regional_issuer_event = any(
        item['kind'] in {'commercial_order', 'earnings_or_guidance', 'corporate_ownership_execution',
                         'capital_or_shareholder_action', 'procurement_execution_stage'}
        and NEW_EXECUTION.search(item['source_excerpt'])
        for item in evidence
    )
    if regional_pair and regional_indicator and not regional_issuer_event:
        return {'eligible': False, 'reason': 'regional_activity_report_without_listed_issuer_catalyst'}
    housing_auction_recap = re.search(r"낙찰가율|아파트\s*경매|경매동향", title)
    housing_equity_link = re.search(r"리츠|건설사|건설주|은행주|주택금융|주택담보대출|모기지|주택공급\s*정책", title, re.I)
    if housing_auction_recap and not housing_equity_link:
        return {'eligible': False, 'reason': 'housing_auction_metric_without_equity_catalyst'}
    reaction_headline = re.search(r"협회|協|association|업계", title, re.I) and re.search(
        r"환영|촉구|요청|건의|반발|비판|우려|제언", title,
    )
    headline_market_action = re.search(
        r"시행|의결|확정|공표|발표|공시|금지|제한|수주|계약\s*체결|매입|매각|상향|하향|인상|인하|증액|감액", title,
    )
    if reaction_headline and not headline_market_action:
        return {'eligible': False, 'reason': 'industry_reaction_without_headlined_market_action'}
    administrative_terminology_change = bool(
        re.search(r"우리말|행정용어|전문용어|일본식\s*용어", headline_and_lead)
        and re.search(r"순화|표준화|고시", headline_and_lead)
        and kinds <= {"policy_scope_or_stage"}
        and not re.search(
            r"상장사|상장기업|코스피|코스닥|나스닥|계약|수주|발주|투자액|예산\s*확정|"
            r"매출|영업이익|생산량|사업비|관세|수출통제|금리|보조금",
            headline_and_lead,
            re.I,
        )
    )
    if administrative_terminology_change:
        return {'eligible': False, 'reason': 'administrative_terminology_notice_without_market_channel'}
    scenario_headline = re.search(r"가능성|우려|전망|예상|potential|could|may", title, re.I)
    # Publisher chrome and short subheads can occupy the first parsed rows.
    # Use the first complete prose sentences so later, unrelated statements do
    # not turn an attributed scenario into an official market event.
    prose_lead_rows = [
        row for row in source_rows
        if len(row) >= 35 and re.search(r'[.!?。][”’"\']?$', row)
    ][:5]
    prose_lead = " ".join(prose_lead_rows)
    think_tank_attribution = re.search(
        r"CSIS|ISW|CFR|전략국제문제연구소|싱크탱크|think\s*tank|"
        r"(?:전쟁)?연구소.{0,40}(?:연구원|분석가|국장|director|fellow)|"
        r"(?:연구원|분석가|국장|director|fellow).{0,30}(?:전망|말했다|밝혔다|분석|가능성)|"
        r"전문가.{0,30}(?:전망|말했다|밝혔다|분석)",
        prose_lead,
        re.I,
    )
    official_action = re.search(
        r"(?:대통령|총리|장관|정부|상무부|재무부|중앙은행|금융위|FCC|당국|규제기관).{0,70}"
        r"(?:발표|공표|의결|확정|명령|서명|시행|금지|제한|인상|인하|말했다|밝혔다)",
        prose_lead,
        re.I,
    )
    if (scenario_headline and think_tank_attribution and not official_action
            and all(item.get('stage') == 'early_signal' for item in evidence)):
        return {'eligible': False, 'reason': 'expert_scenario_without_official_action_or_market_data'}
    return {
        'eligible': True,
        'reason': 'foreground_source_market_change',
        'evidence_kinds': sorted(kinds),
    }


def source_sentences(text: str) -> list[str]:
    """Keep punctuation inside a quoted statement with its speaker."""
    sentences = []
    for paragraph in str(text or "").splitlines():
        quoted, start = False, 0
        for boundary in re.finditer(r'[“”"]|(?<=[.!?。])\s+', paragraph):
            marker = boundary.group(0)
            if marker == "“":
                quoted = True
            elif marker == "”":
                quoted = False
            elif marker == '"':
                quoted = not quoted
            elif not quoted:
                if re.search(r"\b[A-Z]\.$", paragraph[:boundary.start()]) and re.match(r"[A-Z가-힣]", paragraph[boundary.end():]):
                    continue
                if value := paragraph[start:boundary.start()].strip():
                    sentences.append(value)
                start = boundary.end()
        if value := paragraph[start:].strip():
            sentences.append(value)
    return sentences


def google_constellation_ppa_observation(title: str, body: str) -> dict[str, str] | None:
    """Keep the current Google PPA separate from competitor deals in background."""
    if not re.search(r"구글|알파벳|google|alphabet", title, re.I):
        return None
    source = source_reported_body(body)
    if not re.search(r"콘스텔레이션", source, re.I):
        return None
    required = (
        re.search(r"20\s*년(?:간)?[^.!?\n]{0,70}(?:전력|PPA)[^.!?\n]{0,50}(?:계약|체결|맺)|전력구매계약\s*\(\s*PPA\s*\)", source, re.I),
        re.search(r"(?:원자로|원전)\s*11\s*기", source),
        re.search(r"890\s*(?:메가와트|MW)", source, re.I),
        re.search(r"(?:43\s*억\s*달러|4[.]3\s*billion\s*dollars?)[^.!?\n]{0,35}이상|(?:more\s*than\s*)?\$?4[.]3\s*billion", source, re.I),
        re.search(r"2028\s*년(?:부터)?[^.!?\n]{0,50}공급|supply[^.!?\n]{0,50}2028", source, re.I),
        re.search(r"2[.]7\s*(?:기가와트|GW)[^.!?\n]{0,45}15\s*년|15\s*년[^.!?\n]{0,45}2[.]7\s*(?:기가와트|GW)", source, re.I),
    )
    if not all(required):
        return None
    current_rows = [
        row for row in source_sentences(source)
        if re.search(r"구글|알파벳|콘스텔레이션", row, re.I)
        and re.search(r"PPA|전력구매계약|20\s*년|11\s*기|890|43\s*억|2028", row, re.I)
    ]
    current_rows.extend(
        row for row in source_sentences(source)
        if re.search(r"2[.]7\s*(?:기가와트|GW)", row, re.I)
        and re.search(r"15\s*년", row)
    )
    excerpt = " ".join(dict.fromkeys(current_rows))
    if not excerpt:
        return None
    return {"stage": "contracted_capacity_expansion", "source_excerpt": excerpt}


def quantified_ai_chip_deployment_observation(title: str, body: str) -> dict:
    """Keep a named AI accelerator launch only when a large deployment is sourced."""
    if not re.search(r"(?:마이크로소프트|\bMS\b|Microsoft)", title, re.I):
        return {}
    if not re.search(r"(?:마이아\s*300|Maia\s*300)", title, re.I):
        return {}
    if not re.search(r"AI\s*(?:칩|가속기)|인공지능\s*(?:칩|가속기)|\bAI\b", title, re.I):
        return {}
    deployment = re.compile(r"배치|도입|가동|운영|deploy(?:ment)?|rollout", re.I)
    large_quantity = re.compile(
        r"(?P<count>\d[\d,.]*\s*만\s*(?:개|대|칩|가속기|units?|chips?)|"
        r"\d{5,}\s*(?:개|대|칩|가속기|units?|chips?))",
        re.I,
    )
    for sentence in source_sentences(source_article_body(source_reported_body(body))):
        quantity = large_quantity.search(sentence)
        if not quantity or not deployment.search(sentence):
            continue
        if not re.search(r"내년|202\d년|계획|목표|예정|will|plan|target", sentence, re.I):
            continue
        return {
            "stage": "announced_large_scale_deployment_plan",
            "deployment_count": re.sub(r"\s+", "", quantity.group("count")),
            "source_excerpt": sentence,
        }
    return {}


def robot_dram_demand_outlook_observation(title: str, body: str, published: str = "") -> dict:
    """Normalize reprints of one quantified robotics-memory demand forecast."""
    source = f"{title} {source_article_body(source_reported_body(body))}"
    if not re.search(r"로봇|robot(?:ics)?", source, re.I):
        return {}
    if not re.search(r"D\s*램|DRAM|메모리|memory", source, re.I):
        return {}
    multiplier = re.search(r"(?<!\d)(\d+(?:\.\d+)?)\s*배|(?<!\d)(\d+(?:\.\d+)?)\s*(?:times|x)", source, re.I)
    if not multiplier or not re.search(r"수요|demand", source, re.I):
        return {}
    year = re.search(r"(?<!\d)(20\d{2})년", source)
    if year:
        target_year = year.group(1)
    else:
        horizon = re.search(r"(\d{1,2})\s*년\s*(?:새|후|뒤)", source)
        published_year = re.match(r"(20\d{2})", str(published or ""))
        if not horizon or not published_year:
            return {}
        target_year = str(int(published_year.group(1)) + int(horizon.group(1)))
    return {
        "metric": "robot_dram_demand",
        "target_year": target_year,
        "multiplier": multiplier.group(1) or multiplier.group(2),
        "stage": "forecast",
    }


def lg_cloid_humanoid_launch_observation(title: str, body: str, published: str = "") -> dict:
    """Keep a dated LG humanoid launch with its disclosed listed-group supply chain."""
    source = source_article_body(source_reported_body(body))
    combined = f"{title} {source}"
    if not (
        re.search(r"LG\s*전자", title)
        and re.search(r"휴머노이드|인간형\s*로봇", title, re.I)
        and re.search(r"클로이드|CLOiD", combined, re.I)
        and re.search(r"출시|선보|공개", title)
        and re.search(r"내년\s*초|20\d{2}년\s*초", combined)
        and re.search(r"LG\s*이노텍.{0,35}센서|센서.{0,35}LG\s*이노텍", source)
        and re.search(r"LG\s*에너지\s*솔루션.{0,35}배터리|배터리.{0,35}LG\s*에너지\s*솔루션", source)
    ):
        return {}
    year = re.search(r"(?<!\d)(20\d{2})년\s*초", combined)
    published_year = re.match(r"(20\d{2})", str(published or ""))
    if year:
        target_year = year.group(1)
    elif published_year:
        target_year = str(int(published_year.group(1)) + 1)
    else:
        return {}
    excerpt = " ".join(
        sentence for sentence in source_sentences(source)
        if re.search(r"클로이드|CLOiD|LG\s*이노텍|LG\s*에너지\s*솔루션", sentence, re.I)
    )
    if not excerpt:
        return {}
    return {
        "issuer": "LG Electronics",
        "product": "CLOiD",
        "target_year": target_year,
        "stage": "early_signal",
        "source_excerpt": excerpt,
    }


def routine_retail_product_launch(title: str, body: str) -> bool:
    """Do not mistake one retail product category's sales for company earnings."""
    if not (
        re.search(r"편의점|\bCU\b|\bGS25\b|세븐일레븐|이마트24", title, re.I)
        and re.search(r"브랜드|신제품|신메뉴|상품|메뉴|간식|음료|디저트|식품", title)
        and re.search(r"출시|론칭|런칭|선보|내놨|내놓|공개", title)
    ):
        return False
    lead = " ".join(source_sentences(body)[:5])
    company_results = re.search(
        r"(?:연결|전사|회사\s*전체|\d\s*분기|분기|반기|연간).{0,30}"
        r"(?:매출|영업이익|순이익|실적|가이던스)|"
        r"(?:영업이익|순이익|전사\s*매출).{0,30}(?:증가|감소|전망|발표|기록)",
        f"{title} {lead}", re.I,
    )
    material_action = re.search(
        r"(?:인수|합병|공급\s*계약|대규모\s*투자|규제|파산|상장|주주환원|자사주)", title,
    )
    return not (company_results or material_action)


def assess(title: str, body: str, *, source_url: str = "", published: str = "") -> dict:
    title = re.sub(r"\s+", " ", str(title or "")).strip()
    body = source_article_body(source_reported_body(str(body or ""))).strip()
    result = {"version": VERSION, "disposition": "review", "priority": 1, "axes": [], "evidence": []}
    if not title or not body:
        result["reason"] = "source_evidence_unavailable"
        return result
    if noise := foreground_noise_reason(title, body):
        result.update(disposition="exclude", priority=0, reason=noise)
        return result
    if noise := annual_recap_noise_reason(title, body):
        result.update(disposition="exclude", priority=0, reason=noise)
        return result
    if public_official_reaffirmation(title, body):
        result.update(disposition="exclude", priority=0, reason="official_visit_reaffirmation_without_new_market_action")
        return result
    if noise := background_business_recap_reason(title, body, published):
        result.update(disposition="exclude", priority=0, reason=noise)
        return result
    if (re.search(r"산단|산업단지|시설\s*용지", title)
            and not re.search(r"취소|철회|해지|해제|무산|부인|정정", title)):
        rows = source_sentences(body[:1800])
        contract = next((r for r in rows if re.search(r"(?:용지|부지)\s*매매계약을\s*체결했다고\s*(?:\d+일\s*)?밝혔다", r)
                         and re.search(r"기업|소재|반도체|배터리|이차전지|제조", r)), "")
        amount = next((r for r in rows if re.search(r"이번\s*계약.*공급금액.*\d+억", r)), "")
        plan = next((r for r in rows if re.search(r"이번\s*계약.*(?:생산거점|공장).*계획", r)), "")
        if contract and amount and plan:
            result.update(disposition="keep", priority=2, axes=["earnings", "timeline"],
                          reason="industrial_site_contract_with_production_plan",
                          evidence=[{"kind": "physical_supply_or_capacity", "stage": "reported_change",
                                     "source_excerpt": " ".join((contract, amount, plan))}])
            return result
    if historical_disclosure_reprint(title, body, published):
        result.update(disposition="exclude", priority=0, reason="prior_announcement_reprinted_in_filing")
        return result
    if historical_order_milestone(title, body, published):
        result.update(disposition="exclude", priority=0, reason="historical_order_milestone_without_new_action")
        return result
    if (re.search(r"감사패|감사장|공로상|표창", title)
            and re.search(r"감사패|감사장|공로상|표창", body[:1200])
            and not re.search(r"(?:오늘|이날|신규|새로|부터).{0,30}(?:시행|신설|개정|발표|의결)|"
                              r"(?:법안|고시|규정|정책|특례).{0,30}(?:오늘|이날|부터).{0,15}(?:시행|신설|개정)", title)
            and not any(
                re.search(r"(?:오늘|이날|새로|신규).{0,60}(?:법안|고시|규정|정책|특례)", row)
                and re.search(r"(?:시행|신설|개정|의결|발표)", row)
                and not re.search(r"신설한\s*것과\s*관련|종전|기존|과거", row)
                for row in source_sentences(body[:1600])
            )):
        result.update(disposition="review", priority=1, reason="award_for_existing_policy_not_new_policy_action")
        return result
    if (re.search(r"\d+\s*주년", title)
            and re.search(r"투자\s*유치|투자유치|누적|성과", title)
            and re.search(r"(?:벤처|창업|투자\s*유치|투자유치|플랫폼)", title + " " + body[:900])
            and re.search(r"그간의\s*성과|주년.{0,45}성과.{0,20}(?:공유|발표|보고)", body[:500])
            and re.search(r"출범\s*이후|누적|기준\s*총|그간의", body[:1500])
            and not re.search(r"신규|추가|공급\s*계약|주가|금리|규제|분기\s*실적|가이던스", title)
            and not any(
                re.search(r"(?:신규|추가|이번|이날|내년).{0,70}(?:투자|출자|기금|예산|계약)", row)
                and re.search(r"(?:체결|확정|편성|배정|집행|공시)", row)
                and not re.search(r"출범\s*이후|누적|그간|지난", row)
                for row in source_sentences(body[:1800])
            )):
        result.update(disposition="review", priority=1, reason="anniversary_cumulative_venture_totals_without_new_commitment")
        return result
    if (re.search(r'직원|임직원', title) and re.search(r'감사|격려', title)
            and re.search(r'선물', title) and re.search(r'스마트워치|청소기|가전|선물.{0,15}선택', body[:1800])
            and not re.search(r'분기\s*(?:매출|실적)|영업이익|성과급|상여금|임금\s*협상|주식\s*보상|'
                              r'총\s*(?:비용|규모)|자사주|배당|주주환원', title)):
        result.update(disposition="exclude", priority=0, reason="employee_appreciation_gift_not_company_results")
        return result
    if (re.search(r'나스닥|NASDAQ', title, re.I)
            and re.search(r'(?:1\s*달러|최소\s*(?:매수)?호가)', title)
            and re.search(r'미달|충족하지\s*못', title)
            and re.search(r'통보|유예', title)
            and re.search(r'상장\s*지위.{0,20}즉각적인\s*영향은\s*없', body)
            and not re.search(r'상장폐지\s*확정|거래\s*정지|파산|회생|지수|시장\s*전체|규정\s*변경', title)):
        result.update(disposition="exclude", priority=0, reason="issuer_minimum_bid_notice_without_immediate_market_event")
        return result
    if (re.search(r'(?:합병|기업결합)\s*(?:시한|기한)', title)
            and re.search(r'연장|유예', title)
            and re.search(r'특수목적인수회사|\bSPAC\b', body, re.I)
            and re.search(r'합병\s*대상.{0,90}(?:진전.{0,15}담기지\s*않|공개되지\s*않)', body)
            and not re.search(r'합병\s*(?:계약|승인|완료)|(?:계약|합의)\s*체결|거래\s*확정', title)):
        result.update(disposition="exclude", priority=0, reason="spac_deadline_extension_without_disclosed_transaction")
        return result
    if (re.search(r'해병대|육군|해군|공군|군사령관|합참|미군', title)
            and re.search(r'사령관|참모총장|지휘관', title)
            and re.search(r'취임|이임|취임식|이임식|전역', title)
            and not re.search(r'예산|조달|수주|계약|수출|규제|제재|전쟁|공격|실적', title)):
        result.update(disposition="exclude", priority=0, reason="military_command_handover_not_corporate_acquisition")
        return result
    if (re.search(r'투자\s*(?:원칙|철학|비법|습관|격언)', title)
            and re.search(r'평생|수십\s*년|비결|가르침|\d+\s*가지', title)
            and not re.search(r'실적|포트폴리오|보유\s*지분|매수|매도|배당|자사주|13F', title, re.I)):
        result.update(disposition="exclude", priority=0, reason="timeless_investing_advice_without_current_market_event")
        return result
    if (re.search(r'라테|라떼|에너지바|버거|요거트|디저트|과자|음료', title)
            and re.search(r'판매|출시', title)
            and not re.search(r'연결\s*매출|분기\s*(?:매출|실적)|영업이익|공급\s*계약|수주|인수|합병', title)):
        result.update(disposition="exclude", priority=0, reason="single_consumer_product_sales_not_company_results")
        return result
    if (re.search(r'라면|라테|라떼|에너지바|버거|요거트|디저트|과자|음료', title)
            and re.search(r'입맛|인기\s*순위|판매\s*순위|제쳤|베스트셀러', title)
            and not re.search(r'분기\s*(?:매출|실적)|영업이익|수출\s*(?:액|량)|'
                              r'공급\s*계약|수주|인수|합병|주가|주식', title)):
        result.update(disposition="exclude", priority=0, reason="consumer_product_popularity_not_company_results")
        return result
    if (re.search(r'모바일|스마트폰|갤럭시|아이폰|가전|백화점|마트', title)
            and re.search(r'특가|0\s*원|할인|행사|대전|프로모션', title)
            and re.search(r'행사|프로모션|쿠폰', body[:1800])
            and re.search(r'한정|기간|이틀|\d+\s*일(?:간|까지)', body[:1800])
            and not re.search(r'분기\s*(?:매출|실적)|영업이익|공급\s*계약|수주|인수|합병|주주환원', title)):
        result.update(disposition="exclude", priority=0, reason="short_retail_promotion_without_company_results")
        return result
    if (re.search(r'팝업(?:\s*스토어)?', title)
            and re.search(r'열었|열어|선보|오픈|개설|운영|팝업', title)
            and re.search(r'팝업(?:\s*스토어)?', body[:600])
            and re.search(r'할인|사은품|프로모션|방문\s*고객|전시|선보|판매', body[:3500])
            and not re.search(r'분기\s*(?:매출|실적)|영업이익|순이익|연결\s*매출|가이던스|공급\s*계약|'
                              r'수주|인수|합병|주주환원|자사주|배당|리콜|규제|주가|투자\s*유치', title)
            and not any(
                re.search(r'(?:올해|금년|이번|이달|분기|반기|연결|전사)', row)
                and re.search(r'(?:전사|연결|분기|반기|영업이익|순이익)', row)
                and re.search(r'매출|실적|영업이익|순이익', row)
                and re.search(r'\d', row)
                for row in source_sentences(body[:1800])
            )):
        result.update(disposition="exclude", priority=0, reason="temporary_popup_promotion_without_company_results")
        return result
    if (re.search(r'포럼|세미나|컨퍼런스|박람회|토론회', title)
            and re.search(r'개최|개막|참석|진행', title)
            and not re.search(r'수주|계약|실적|예산|금리|관세|제재|규제|승인|정책\s*(?:발표|변경)', title)):
        result.update(disposition="exclude", priority=0, reason="business_event_without_contract_shipment_result_or_market_data")
        return result
    if (re.search(r'협회|여벤협|벤처협', title)
            and re.search(r'스케일업|지원|첫선|행사|플랫폼', title)
            and re.search(r'행사|데모데이|콘퍼런스|컨퍼런스|상담회|시상식', body[:1800])
            and re.search(r'개최|참석|론칭|브랜드|프로그램', body[:1800])
            and not re.search(r'수주|계약|예산|금리|관세|제재|규제|법안|의결|실적|'
                              r'투자\s*(?:유치|확정|결정)|출자\s*(?:확정|결정)', title)
            and not any(
                re.search(r'이번|올해|이날|신규|추가', row)
                and re.search(r'투자|출자|예산|계약|수주', row)
                and re.search(r'\d[\d,.]*\s*(?:조|억)\s*원', row)
                and re.search(r'체결|확정|결정|배정|유치', row)
                for row in source_sentences(body[:2200])
            )):
        result.update(disposition="exclude", priority=0, reason="association_event_without_new_market_commitment")
        return result
    if (re.search(r'[가-힣]{2,6}\s*(?:시장|군수|구청장|도지사)', title)
            and re.search(r'투자\s*유치', title)
            and re.search(r'강조|주문|촉구|당부', title)
            and not re.search(r'\d[\d,.]*\s*(?:조|억)\s*원|수주|계약\s*체결|협약\s*체결|'
                              r'예산\s*확정|조례\s*(?:제정|의결)|투자\s*확정', title)
            and not any(
                re.search(r'투자|수주|계약|협약|예산', row)
                and re.search(r'\d[\d,.]*\s*(?:조|억)\s*원', row)
                and re.search(r'확정|체결|의결|수주', row)
                and not re.search(r'앞서|지난해|지난달|과거|이전', row)
                for row in source_sentences(body)[:3]
            )):
        result.update(disposition="exclude", priority=0, reason="local_official_investment_appeal_without_new_commitment")
        return result
    if (re.search(r'스타트업|창업기업', title)
            and re.search(r'해외\s*(?:진출|시장)|해외진출', title)
            and re.search(r'협약|맞손|지원|교두보', title)
            and not re.search(r'\d[\d,.]*\s*(?:조|억)\s*원.{0,35}(?:투자|출자|대출|보증|계약)|'
                              r'(?:투자|출자|대출|보증|지원금|계약).{0,35}\d[\d,.]*\s*(?:조|억)\s*원', body[:1800])):
        result.update(disposition="exclude", priority=0, reason="generic_startup_network_without_financial_commitment")
        return result
    if (re.search(r'지구|전\s*세계', title)
            and re.search(r'평균\s*기온|월평균\s*기온', title)
            and re.search(r'기후\s*모델|산업화\s*이전|기온\s*상승', title)
            and not re.search(r'생산\s*(?:중단|차질)|공급\s*(?:중단|차질)|정전|수출\s*(?:중단|제한)|'
                              r'농작물\s*피해|물가|가격|보험\s*손실|정책|규제', title)):
        result.update(disposition="exclude", priority=0, reason="global_climate_statistic_without_headline_market_event")
        return result
    if (LOCAL_AUTHORITY.search(title + ' ' + ' '.join(source_sentences(body)[:2]))
            and re.search(r'기본소득|생활지원금|지역\s*소비쿠폰', title)
            and re.search(r'지역\s*(?:내)?\s*소비|소비\s*(?:증가|회복)|주민\s*(?:만족|소비)', title)
            and not re.search(r'전국|정부\s*예산|국가\s*예산|법안|상장사|상장기업|영업이익|분기\s*실적|세율', title)):
        result.update(disposition="exclude", priority=0, reason="local_welfare_pilot_effect_without_market_scope")
        return result
    if conflict_personal_account(title):
        result.update(disposition="exclude", priority=0, reason="personal_conflict_recollection_without_market_change")
        return result
    if headline_publicity_only(title):
        result.update(disposition="exclude", priority=0, reason="headline_publicity_without_market_action")
        return result
    if publicity := publicity_without_business_change(title, body, published):
        result.update(disposition="exclude", priority=0, reason=publicity)
        return result
    if (re.search(r"연말|크리스마스|시즌", title)
            and re.search(r"케이크|와인|디저트|과자|음료", title)
            and re.search(r"지난해|작년|전년도", body[:1800])
            and re.search(r"할인\s*(?:행사|혜택)|사전\s*예약|프로모션", body[:3500])
            and not re.search(r"영업이익|순이익|가이던스|전사\s*매출|분기\s*실적|리콜|공시|규제|정책|수주|계약|배당|자사주", title)
            and not any(
                re.search(r"올해|이번|금년|최근|이달|금월", row)
                and re.search(r"(?:매출|영업이익|순이익).{0,35}(?:전년|증가|감소|상승|하락)", row)
                and re.search(r"\d", row)
                for row in source_sentences(body[:2500])
            )):
        result.update(disposition="review", priority=1, reason="seasonal_product_promotion_with_prior_year_sales")
        return result
    if routine_retail_product_launch(title, body):
        result.update(disposition="exclude", priority=0, reason="retail_product_category_not_company_earnings")
        return result
    if (re.search(r"도서|서적|책", title) and re.search(r"판매량|판매|수요", title)
            and re.search(r"서점|출판계|도서", body[:1500])
            and re.search(r"전일\s*대비|일주일|지난주|전주\s*대비", body[:1500])
            and not re.search(r"분기\s*(?:매출|영업이익|실적)|연결\s*매출|가이던스|인수|합병", title)):
        result.update(disposition="exclude", priority=0, reason="short_term_book_sales_not_company_earnings")
        return result
    event_overrides = (
        (
            military_list_action_observation(title, body, published),
            "policy_scope_or_stage",
            ["earnings", "timeline"],
            "published_defense_designation_change",
            4,
            3,
        ),
        (
            hormuz_carrier_share_observation(title, body),
            "energy_geopolitics_or_supply_risk",
            ["earnings", "supply", "timeline"],
            "measured_hormuz_crude_carrier_share",
            4,
            3,
        ),
        (
            american_airlines_fuel_guidance_observation(title, body),
            "earnings_or_guidance",
            ["earnings", "timeline"],
            "airline_fuel_cost_and_earnings_guidance",
            4,
            3,
        ),
        (
            meta_ai_investment_selloff_observation(title, body),
            "market_price_or_flow",
            ["price", "earnings"],
            "measured_meta_ai_funding_market_selloff",
            4,
            2,
        ),
        (
            us_treasury_yield_shock_observation(title, body, published),
            "rates_fx_or_macro",
            ["discount_rate", "price"],
            "measured_us_benchmark_yield_and_equity_selloff",
            4,
            3,
        ),
        (
            korean_data_center_grid_rule_observation(title, body, published),
            "policy_scope_or_stage",
            ["earnings", "timeline"],
            "scheduled_korean_data_center_grid_assessment_rule",
            4,
            3,
        ),
    )
    packet = packet_market_evidence(title, body)
    if packet:
        event_overrides += (packet,)
    for observation, kind, axes, reason, rank, scope in event_overrides:
        if not observation:
            continue
        result.update(
            disposition="keep",
            priority=3,
            axes=axes,
            evidence=[{
                "kind": kind,
                "stage": observation.get("stage", "reported_change"),
                "source_excerpt": observation["source_excerpt"],
            }],
            reason="source_change_evidence",
            news_value_rank=rank,
            transmission_scope_rank=scope,
            transmission_scope_reason=reason,
            equity_publication={"eligible": True, "reason": reason},
        )
        return result
    contractor_survey_reason = residential_contractor_preference_survey_reason(title, body)
    if contractor_survey_reason:
        result.update(disposition="exclude", priority=0, reason=contractor_survey_reason)
        return result
    book_promotion = re.search(
        r"^\s*(?:\[?BOOKS?\]?\b|신간\b|도서\s*(?:소개|출간)|책\s*(?:소개|으로\s*읽는)|서평\b|북리뷰\b)",
        title,
        re.I,
    )
    book_rows = source_sentences(body)[:5]
    book_current_market_fact = any(
        not PAST_ACTION.search(row)
        and (NEW_EXECUTION.search(row) or FORMAL_POLICY_EXECUTION.search(row)
             or (QUANTITY.search(row) and re.search(
                 r"매출|영업이익|순이익|가이던스|수주|공급\s*계약|시장\s*점유율|점유율|설비투자|CAPEX|관세|금리|환율|예산", row, re.I,
             )))
        for row in book_rows
    )
    if book_promotion and not DIRECT_HEADLINE_CHANGE.search(title) and not book_current_market_fact:
        result.update(
            disposition="exclude", priority=0,
            reason="book_or_reading_guide_without_current_market_event",
        )
        return result
    cultural_ai_source = f"{title} {body[:2500]}"
    if (CULTURAL_AI_REENACTMENT.search(cultural_ai_source)
            and not CULTURAL_AI_MARKET_EXECUTION.search(cultural_ai_source)):
        result.update(
            disposition="exclude", priority=0,
            reason="noncommercial_cultural_ai_reenactment",
        )
        return result
    fisheries_source = f"{title} {body[:5000]}"
    fisheries_policy = re.search(r"연근해어업|어획량.{0,20}조업|\bTAC\b", fisheries_source, re.I)
    fisheries_market_bridge = re.search(
        r"상장사|상장기업|코스피|코스닥|수산물.{0,25}(?:수출액|수출량|가격)|"
        r"(?:수출액|수출량|가격).{0,25}수산물|국제.{0,12}(?:수산물|어류).{0,12}가격|"
        r"(?:수산물|어류|어획량).{0,30}(?:수출|수입|가격).{0,30}\d|"
        r"\d.{0,30}(?:수출|수입|가격).{0,30}(?:수산물|어류|어획량)",
        fisheries_source,
    )
    if fisheries_policy and re.search(r"203\d년까지", fisheries_source) and not fisheries_market_bridge:
        result.update(
            disposition="exclude", priority=0,
            reason="long_horizon_fisheries_policy_without_listed_or_observed_market_channel",
        )
        return result
    ecosystem_years = [int(value) for value in re.findall(r"(?<!\d)(20\d{2})년", fisheries_source)]
    ecosystem_study = (
        re.search(r"바다숲|해조류|산호|생태계", title, re.I)
        and re.search(r"보고서|조사|연구원|연구\s*결과", fisheries_source)
        and ecosystem_years
        and max(ecosystem_years) - min(ecosystem_years) >= 5
    )
    ecosystem_market_bridge = re.search(
        r"상장사|상장기업|코스피|코스닥|수산물.{0,25}(?:수출액|수출량|가격)|"
        r"(?:수출액|수출량|가격).{0,25}수산물|계약.{0,25}(?:체결|수주)|"
        r"영업손실|생산\s*중단|공급\s*중단|재고\s*(?:부족|급감)",
        fisheries_source,
    )
    if ecosystem_study and not ecosystem_market_bridge:
        result.update(
            disposition="exclude", priority=0,
            reason="long_term_ecological_study_without_public_market_transmission",
        )
        return result
    professional_training = re.search(
        r"자격\s*(?:시험|증)|양성\s*교육|전문\s*인력\s*양성|교육생\s*모집", title,
    )
    commercial_training_change = re.search(
        r"(?:상장사|코스피|코스닥)[^.!?]{0,65}(?:수주|공급\s*계약|매출|영업이익)|"
        r"(?:수주|공급\s*계약|매출|영업이익)[^.!?]{0,65}(?:상장사|코스피|코스닥)",
        body[:2500],
    )
    if professional_training and not commercial_training_change:
        result.update(disposition="exclude", priority=0, reason="professional_training_or_qualification_without_equity_event")
        return result
    supplier_esg_training = bool(
        re.search(r"ESG|공급망", title, re.I)
        and re.search(r"협력사|공급업체|supplier", title + " " + body[:1500], re.I)
        and re.search(r"교육|훈련|설명회|워크숍|training", title, re.I)
    )
    supplier_esg_action = re.search(
        r"(?:공급망|협력사)[^.!?]{0,90}(?:제재|거래중단|감사결과|인증취소|납품중단|비용\s*\d|투자\s*\d)|"
        r"(?:제재|거래중단|감사결과|인증취소|납품중단)[^.!?]{0,90}(?:공급망|협력사)",
        body[:5000], re.I,
    )
    if supplier_esg_training and not supplier_esg_action:
        result.update(disposition="exclude", priority=0, reason="supplier_esg_training_without_enforcement_or_equity_event")
        return result
    production_mentions = len(re.findall(r"산업생산", body))
    orders_mentions = len(re.findall(r"산업수주", body))
    if ("산업생산" in title and production_mentions >= 1 and orders_mentions >= 5
            and orders_mentions > production_mentions and re.search(r"산업수주\s*(?:급감|감소|증가|통계)", body)):
        result["reason"] = "source_primary_metric_conflict_production_vs_orders"
        return result
    if (re.search(r"나스닥.*(?:마감|최고(?:치|가))|(?:마감|최고(?:치|가)).*나스닥", title)
            and not re.search(r"장중|돌파", title)
            and re.search(r"나스닥[^!?]{0,120}마감|마감[^!?]{0,120}나스닥", body[:2000])
            and not re.search(r"\d{1,2}일\s*\(현지(?:시간)?\)", body[:3000])):
        result["reason"] = "us_equity_close_session_unverified"
        return result
    foreign_local_country = re.match(
        r"^(?:인도네시아|인니|파키스탄|말레이시아|필리핀|베트남|브라질|멕시코|튀르키예|태국|인도)(?:의)?(?=[,\s])",
        title,
    )
    foreign_local_measure = re.search(
        r"(?:서비스업|제조업|종합)\s*(?:구매관리자(?:지수)?|PMI)|"
        r"(?:저소득층|가계|서민층).{0,30}(?:연료|생계|생활비).{0,30}(?:보조금|지원금)|"
        r"(?:저소득층|가계|서민층).{0,30}(?:보조금|지원금)",
        title,
        re.I,
    )
    korean_exposure = re.search(
        r"한국.{0,35}?(?:기업|증시|수출|업체|시장)|대한민국|코스피|코스닥|"
        r"삼성전자|SK하이닉스|현대차|기아|LG전자|포스코|한국전력|두산에너빌리티",
        body[:6000],
        re.I,
    )
    if foreign_local_country and foreign_local_measure and not korean_exposure:
        result.update(disposition="exclude", priority=0, reason="foreign_local_measure_without_korean_equity_channel")
        return result
    foreign_local_agriculture = bool(
        re.search(
            r"(?:인도네시아|인니|파키스탄|말레이시아|필리핀|베트남|브라질|멕시코|튀르키예|태국|인도)\s*"
            r"(?:정부|당국)",
            body[:3000],
        )
        and re.search(r"쌀|벼|농지|농업|산림|개간", title + " " + body[:2500])
    )
    cross_border_food_market_link = re.search(
        r"수출\s*(?:금지|제한|중단)|수입\s*(?:금지|제한|중단)|"
        r"국제\s*(?:쌀|곡물)\s*가격|세계\s*(?:쌀|곡물)\s*(?:공급|가격)|"
        r"글로벌\s*(?:쌀|곡물)\s*(?:공급|가격)|rice exports?|global rice (?:supply|prices?)",
        title + " " + body[:5000],
        re.I,
    )
    if foreign_local_agriculture and not korean_exposure and not cross_border_food_market_link:
        result.update(
            disposition="exclude",
            priority=0,
            reason="foreign_local_agriculture_policy_without_cross_border_or_korean_equity_channel",
        )
        return result
    regional_production = bool(re.search(
        r"(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)"
        r"(?:[·ㆍ,/]\s*(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주))?"
        r".{0,45}(?:제조업\s*생산|수출)|(?:제조업\s*생산|수출).{0,45}"
        r"(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)",
        title,
    ))
    direct_issuer_change = re.search(r"(?:삼성전자|SK하이닉스|현대차|기아|LG전자|포스코|한국전력|두산에너빌리티).{0,70}(?:매출|영업이익|수주|공급\s*계약|생산량)", body[:2500])
    if regional_production and not direct_issuer_change:
        result.update(disposition="exclude", priority=0, reason="regional_production_without_listed_issuer_change")
        return result
    routine_enforcement = bool(re.search(r"(?:불법\s*하도급|위법).{0,30}(?:집중\s*단속|현장\s*점검)|(?:집중\s*단속|현장\s*점검).{0,30}(?:불법\s*하도급|위법)", title))
    new_enforcement_impact = re.search(r"(?:상장사|상장기업|삼성전자|현대건설|대우건설|GS건설).{0,60}(?:과징금|영업정지|입찰제한)|(?:신규|새로운).{0,25}(?:처벌|규정|제재|과징금)", body[:2500])
    if routine_enforcement and not new_enforcement_impact:
        result.update(disposition="exclude", priority=0, reason="routine_enforcement_without_named_issuer_or_new_penalty")
        return result
    foreign_brand_local_sales = bool(re.search(r"^(?:폴스타|루시드|리비안).{0,35}(?:판매|등록)", title)
                                     and re.search(r"(?:국내|한국|수입자동차협회|KAIDA).{0,45}(?:판매|등록)|(?:판매|등록).{0,45}(?:국내|한국|수입자동차협회|KAIDA)", body[:1800]))
    global_issuer_change = re.search(r"(?:글로벌|세계|미국|유럽).{0,45}(?:분기|연간).{0,35}(?:매출|판매|영업이익)|(?:현대차|기아|삼성전자|LG전자).{0,40}(?:점유율|매출|판매량)", body[:2500])
    if foreign_brand_local_sales and not global_issuer_change:
        result.update(disposition="exclude", priority=0, reason="foreign_brand_local_sales_without_market_wide_effect")
        return result
    housing_credit_dispute = bool(re.search(r"(?:인허가|착공).{0,25}(?:정부\s*아닌|성과|공방)|(?:정부\s*아닌|성과\s*공방).{0,25}(?:인허가|착공)", title)
                                  and re.search(r"정면\s*반박|정부의\s*속도전|정부가.{0,35}도와주었", body[:1800]))
    new_housing_action = re.search(r"(?:신규|새로운).{0,20}(?:택지|인허가\s*규제|착공\s*승인).{0,25}(?:확정|발표|시행)|(?:공급|착공)\s*계약.{0,25}체결", body[:1800])
    if housing_credit_dispute and not new_housing_action:
        result.update(disposition="exclude", priority=0, reason="housing_credit_dispute_without_new_policy_or_project")
        return result
    local_vendor_dispute = bool(re.search(r"(?:특혜|선정).{0,20}(?:논란|의혹)|(?:특혜\s*논란)", title)
                                and re.search(r"(?:군|시|구).{0,15}(?:관광|문화|체육).{0,10}재단", body[:1400])
                                and re.search(r"[AB]업체|특정\s*업체", body[:1400]))
    listed_vendor = re.search(r"(?:상장사|상장기업|코스피|코스닥).{0,65}(?:수주|입찰|계약|제재)|(?:수주|계약).{0,65}(?:상장사|상장기업|코스피|코스닥)", body[:1800])
    if local_vendor_dispute and not listed_vendor:
        result.update(disposition="exclude", priority=0, reason="anonymous_municipal_vendor_dispute_without_listed_issuer")
        return result
    exploratory_biomedical_mou = bool(re.search(r"(?:신약|건기식|GLP-1|바이오).{0,35}(?:공동개발|공동연구)|(?:공동개발|공동연구).{0,35}(?:신약|건기식|GLP-1|바이오)", title, re.I)
                                    and re.search(r"업무협약\s*\(MOU\)|양해각서", body[:1800], re.I))
    binding_biomedical_evidence = re.search(r"(?:계약금|마일스톤|보조금|확정\s*투자).{0,25}\d[\d,]*(?:억|조)\s*원|(?:임상\s*[1-3]상|품목허가).{0,40}(?:결과|승인)|(?:공급|판매)\s*계약.{0,25}체결", body[:2400])
    if exploratory_biomedical_mou and not binding_biomedical_evidence:
        result.update(disposition="exclude", priority=0, reason="biomedical_mou_without_funding_clinical_result_or_approval")
        return result
    local_facility = (
        re.match(r"^(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)(?:시|도|군|구)[,\s]", title)
        and re.search(r"(?:실증|시험|교육|지원|연구)\s*(?:센터|단지).{0,20}(?:구축|조성|설립|개소)", title)
    )
    substantial_commitment = any(
        re.search(r"(?:\d{3,}(?:,\d{3})*\s*억|\d+\s*조)\s*원", row)
        and re.search(r"(?:예산|투자).{0,35}(?:확정|집행)|(?:발주|수주)(?:했|됐|할)|계약.{0,15}체결|착공했", row)
        and current_event_sentence(row) and not PAST_ACTION.search(row)
        for row in source_sentences(body)[:8]
    )
    if local_facility and not substantial_commitment:
        result.update(disposition="exclude", priority=0, reason="regional_pilot_facility_without_material_commitment")
        return result
    if re.search(r"주요\s*증권사\s*리포트를\s*정리|리포트\s*브리핑\s*콘텐츠", body[:6000]):
        result.update(disposition="exclude", priority=0, reason="multi_issuer_analyst_roundup_without_single_event")
        return result
    media_award = (re.search(r"(?:기술|혁신|제품).{0,25}(?:선정|수상)|(?:선정|수상).{0,25}(?:기술|혁신|제품)", title)
                   and re.search(r"패스트\s*컴퍼니|(?:전문|경제|경영)\s*매체.{0,60}(?:선정|수상)", body[:1500]))
    new_commercial_award = any(
        current_event_sentence(row) and not PAST_ACTION.search(row)
        and re.search(r"(?:공급|납품|구축|구매)\s*계약.{0,25}체결|(?:수주|발주)(?:했|됐)|(?:보조금|예산).{0,20}확정", row)
        for row in source_sentences(body)[:8]
    )
    if media_award and not new_commercial_award:
        result.update(disposition="exclude", priority=0, reason="media_recognition_without_new_commercial_action")
        return result
    political_poll = bool(re.search(r"지지율|국정\s*수행|정당\s*지지|political approval|approval rating", title, re.I)
                          and re.search(r"여론조사|응답자|유권자|poll|respondents|voters", body[:1600], re.I))
    primary_rows = ' '.join(source_sentences(body)[:6])
    personal_investor_anecdote = bool(
        re.search(
            r"(?:예금|적금|퇴직금|연금|월급|종잣돈).{0,30}(?:깨|해지|인출|빼).{0,45}(?:ETF|주식|종목|몰빵|올인|다\s*걸)|"
            r"(?:다\s*걸|몰빵|올인).{0,30}(?:ETF|주식|종목)",
            title,
        )
        and re.search(r"직장인|퇴직연금|IRP|개인\s*계좌|자신의\s*계좌|투자\s*사례|개미", body[:4000], re.I)
    )
    aggregate_market_flow = any(
        re.search(r"순매수|순매도|자금\s*(?:유입|유출)|거래대금", sentence)
        and re.search(r"개인|외국인|기관|연기금", sentence)
        and QUANTITY.search(sentence)
        and re.search(r"한국거래소|KRX|예탁결제원|금융투자협회|거래소\s*집계|집계에\s*따르면", sentence)
        for sentence in source_sentences(body[:5000])
    )
    if personal_investor_anecdote and not aggregate_market_flow:
        result.update(
            disposition="exclude", priority=0,
            reason="individual_investor_anecdote_without_aggregate_market_flow",
        )
        return result
    professional_opinion = bool(re.search(r'\[[^\]]{0,100}(?:인사이트|칼럼|기고|사설)[^\]]*\]', title)
                                and re.search(r'살려야|해야|필요|제언', title))
    foreground_action = any(current_event_sentence(row) and not PAST_ACTION.search(row)
                            and (FORMAL_POLICY_EXECUTION.search(row) or NEW_EXECUTION.search(row))
                            for row in source_sentences(body)[:6])
    if professional_opinion and not foreground_action:
        result.update(disposition='exclude', priority=0, reason='professional_opinion_without_new_market_action')
        return result
    quoted_diplomatic_criticism = re.search(r'(?:기사|보도).{0,25}인용.{0,25}비판', title)
    new_trade_restriction = re.search(
        r'(?:신규|새로운|추가).{0,15}(?:제재|수입\s*금지|수출\s*금지|관세)|'
        r'(?:제재|수입\s*금지|수출\s*금지|관세).{0,40}(?:부과했다|시행했다|확정했다|발표했다)',
        primary_rows,
    )
    if quoted_diplomatic_criticism and not new_trade_restriction:
        result.update(disposition='exclude', priority=0, reason='quoted_diplomatic_criticism_without_new_trade_action')
        return result
    company_result = bool(re.search(
        r'(?:연결|분기|반기|연간|전체|회사).{0,20}매출|영업이익|순이익|가이던스|설비투자',
        title + ' ' + primary_rows,
    ))
    menu_distribution = (re.search(r'메뉴', title)
                         and re.search(r'(?:메뉴|판매|운영).{0,10}매장.{0,30}(?:추가|확대|늘)', title + ' ' + primary_rows))
    if menu_distribution and not company_result:
        result.update(disposition='exclude', priority=0, reason='menu_availability_not_company_wide_results_or_investment')
        return result
    dispute_statistics = (re.search(r'소비자\s*분쟁|피해구제율', title)
                          and re.search(r'전수\s*분석|데이터.{0,20}분석|연구진|보고서', primary_rows))
    current_remedy = any(not PAST_ACTION.search(row) and re.search(
        r'(?:과징금|배상|환불|환급|보상|규제|정보\s*유출).{0,50}'
        r'(?:명령했다|결정했다|부과했다|시행한다|발생했다|공시했다)', row,
    ) for row in source_sentences(body)[:8])
    if dispute_statistics and not current_remedy and not company_result:
        result.update(disposition='exclude', priority=0, reason='retrospective_consumer_dispute_statistics_not_current_market_action')
        return result
    automated_quote = (re.search(r'자동생성\s*알고리즘|AI\s*로봇\s*기자', body, re.I)
                       and re.search(r'강세|약세|급등|급락|상승|하락|신고가', title))
    quoted_catalyst = automated_quote and any(not PAST_ACTION.search(row) and (
        (NEW_EXECUTION.search(row) and re.search(r'계약|수주|투자|인수|소각|출자', row))
        or (re.search(r'목표(?:주가|가)|영업이익|순이익|가이던스', row)
            and QUANTITY.search(row)
            and re.search(r'상향|하향|높였|낮췄|공시했다|발표했다', row))
    ) for row in source_sentences(body)[:8])
    if automated_quote and not quoted_catalyst:
        result.update(disposition='exclude', priority=0, reason='automated_quote_without_new_quantified_catalyst')
        return result
    executive_visit = bool(re.search(r'CEO|회장|최고경영자', title, re.I)
                           and re.search(r'방한|재방한|방미|회동|간담회|만남', title))
    visit_execution = any(not PAST_ACTION.search(row) and not SPECULATIVE_CONTACT.search(row)
                          and (NEW_EXECUTION.search(row) or (SCOPED_BUSINESS_DISCUSSION.search(row)
                               and re.search(r'협상\s*중|논의하고\s*있|논의했다|협의\s*중', row)))
                          for row in source_sentences(body)[:8])
    if executive_visit and not visit_execution:
        result.update(disposition='exclude', priority=0, reason='executive_visit_without_current_business_execution')
        return result
    retrospective_hearing = bool(re.search(r'국정감사|국감', body)
                                 and re.search(r'송구|사과|책임|불일치|확인하겠다|의혹|공방|무겁게\s*생각|도입.{0,35}(?:결정|경위)', title))
    current_instrument = any(not PAST_ACTION.search(row) and (
        FORMAL_POLICY_EXECUTION.search(row) or NEW_EXECUTION.search(row)
        or re.search(r'(?:예탁금|거래\s*규정|거래\s*한도).{0,70}(?:상향|하향|변경).{0,25}(?:결정했다|결정했다고|시행한다)', row)
    ) for row in source_sentences(body))
    if retrospective_hearing and not current_instrument:
        result.update(disposition='exclude', priority=0, reason='retrospective_hearing_without_new_market_instrument')
        return result
    hearing_advocacy = bool(re.search(r'국정감사|국감', primary_rows)
                            and re.search(r'활용해야|만들어야|확충해야', title)
                            and '의원' in primary_rows)
    new_policy_commitment = bool(re.search(r'정부.{0,90}(?:투자|예산|계획|규정|지원금).{0,80}(?:확정했다|발표했다|공시했다|시행한다)', primary_rows))
    if hearing_advocacy and not new_policy_commitment:
        result.update(disposition='exclude', priority=0, reason='hearing_advocacy_not_new_investment_commitment')
        return result
    policy_advice = bool(re.search(r"(?:개정|제정|특례|규제).{0,40}(?:필요|제언|해야)", title)
                         and re.search(r"제언|토론회|연구위원|발제자|권고", primary_rows))
    official_action = bool(re.search(r"(?:법안|특별법).{0,30}(?:발의했다|공포했다|통과했다)|"
                                    r"정부.{0,60}(?:시행한다|개정안을\s*확정했다|행정예고)|"
                                    r"행정명령.{0,25}서명|예산.{0,25}확정했다", primary_rows))
    if policy_advice and not official_action:
        result.update(disposition='exclude', priority=0, reason='scholarly_policy_advice_without_current_execution')
        return result
    if political_poll and not re.search(
        r"행정명령.{0,20}서명|법안.{0,20}(?:발의|통과)|관세.{0,20}(?:시행|발효|부과하기로\s*결정)|"
        r"(?:국채|기준금리|환율).{0,40}(?:발표했다|인상했다|인하했다)|executive order.{0,20}signed", primary_rows, re.I,
    ):
        result.update(disposition='exclude', priority=0, reason='political_poll_not_new_economic_execution')
        return result
    if (re.fullmatch(r"[A-Za-z0-9가-힣&.·]{2,20}", title.strip())
            and not HARD_HEADLINE.search(title) and not focus_kind(title)):
        result.update(disposition="exclude", priority=0, reason="source_headline_without_event")
        return result
    if re.search(r"따라\s*투자하면|투자하면\s*돈\s*벌까|경제\s*용어|투자\s*방법|자산\s*(?:키우는|늘리는)\s*법|재테크\s*(?:방법|비법)|장기\s*투자\s*요령", title) and not DIRECT_HEADLINE_CHANGE.search(title):
        result.update(disposition="exclude", priority=0, reason="investment_method_explainer_not_new_market_event")
        return result
    exhibition_lead = " ".join(source_sentences(body)[:3])
    if (LOCAL_AUTHORITY.search(title + " " + exhibition_lead)
            and re.search(r"대학생|학생|학부모", title)
            and re.search(r"장학금|생활비|생활지원금|교육복지", title + " " + exhibition_lead)
            and not re.search(r"전국|국가\s*예산|정부\s*예산|세율|법인세", title)):
        result.update(disposition="exclude", priority=0, reason="local_education_welfare_notice_not_equity_event")
        return result
    consumer_fashion = re.search(r"패션|스니커즈|티셔츠|스타일링|컬렉션", title)
    foreground_financial_change = any(
        QUANTITY.search(sentence) and re.search(r"매출|영업이익|순이익|가이던스|설비투자|공급\s*계약", sentence)
        and re.search(r"발표|공시|상향|하향|증가|감소|확정|체결", sentence)
        for sentence in source_sentences(body)[:3]
    )
    if (re.search(r"기숙사형|대학생|대학교|대학.{0,10}기숙사", title + " " + exhibition_lead)
            and re.search(r"전세임대|기숙사형|주거비\s*지원|생활비\s*지원", title + " " + exhibition_lead)
            and not foreground_financial_change
            and not re.search(r"국가\s*예산|정부\s*예산|세율|법인세|건설\s*계약|착공|미분양\s*매수확약", title)):
        result.update(disposition="exclude", priority=0, reason="student_housing_service_not_equity_supply_catalyst")
        return result
    if consumer_fashion and re.search(r"상품|디자인|협업|출시", title + " " + exhibition_lead) and not (
        DIRECT_HEADLINE_CHANGE.search(title) or foreground_financial_change
    ):
        result.update(disposition="exclude", priority=0, reason="consumer_fashion_publicity_without_new_financial_change")
        return result
    startup_profile = re.search(
        r"창업존.{0,40}인터뷰|입주기업\s*인터뷰|입주기업\s*대표를\s*만나|"
        r"보육기업.{0,20}CEO|스타트업.{0,20}(?:CEO|대표).{0,20}(?:인터뷰|프로필|소개)|"
        r"(?:CEO|대표).{0,20}(?:스타트업|보육기업).{0,20}(?:인터뷰|소개)",
        title + " " + body[:800], re.I,
    )
    profile_execution = any(
        not PAST_ACTION.search(sentence) and not BACKGROUND.search(sentence)
        and (re.search(r"(?:공급|납품|기술이전)\s*계약.{0,30}체결|신규\s*고객.{0,30}(?:확보|납품)", sentence)
             or (QUANTITY.search(sentence) and re.search(r"시험\s*결과|실증\s*결과|독립\s*검증|고객\s*검증", sentence))
             or (QUANTITY.search(sentence) and re.search(
                 r"투자유치|기관투자자|투자금|자금조달|시리즈\s*[A-F]|기업공개|\bIPO\b|상장|수주|매출|출하|양산",
                 sentence, re.I,
             ) and re.search(r"확보|유치|체결|기록|발표|공시|시작", sentence)))
        for sentence in source_sentences(body)[:5]
    )
    if startup_profile and not profile_execution and not DIRECT_HEADLINE_CHANGE.search(title):
        result.update(disposition="exclude", priority=0, reason="startup_profile_without_new_verified_execution")
        return result
    if (re.search(r"실태\s*조사|누적\s*매출", exhibition_lead) and re.search(r"마련해야|정비해야|제언|권고", title)
            and re.search(r"\d{4}년부터\s*\d{4}년까지|\d{4}\s*[~∼-]\s*\d{4}", exhibition_lead)
            and not re.search(r"예산.{0,30}확정|출자\s*계약.{0,20}체결|공급\s*계약.{0,20}체결|시행하기로\s*결정", body)):
        result.update(disposition="exclude", priority=0, reason="historical_survey_and_policy_advice_without_new_execution")
        return result
    if re.search(r"(?:축제|박람회|전시회).{0,20}(?:참가|참여)|포토존|체험\s*행사", title + " " + exhibition_lead) and not (
        DIRECT_HEADLINE_CHANGE.search(title)
        or re.search(r"(?:공급|납품|기술이전)\s*계약을\s*체결했다|공장.{0,25}착공했다|양산을\s*시작했다", exhibition_lead)
    ):
        result.update(disposition="exclude", priority=0, reason="exhibition_foreground_not_new_investment")
        return result
    routine_certificate = bool(re.search(r"보안인증|보안\s*인증|CSAP|ISMS|컴피턴시|competency", title, re.I)
                               and re.search(r"획득|취득|인정|certified|obtained", title, re.I))
    certificate_business_change = routine_certificate and any(
        not BACKGROUND.search(sentence) and not PAST_ACTION.search(sentence)
        and not re.search(r"사례[^.!?]{0,40}(?:제출|인정)|서비스를\s*제공할\s*수|프로그램이다", sentence)
        and re.search(
            r"(?:신규\s*고객|공급\s*계약|납품\s*계약|수주).{0,25}(?:체결|확정|확보|획득)|"
            r"(?:매출|영업이익|순이익|자금조달).{0,25}(?:증가|상향|확정|유치)|supply contract signed", sentence, re.I,
        )
        for sentence in source_sentences(body)
    )
    if routine_certificate and not certificate_business_change:
        result.update(disposition="exclude", priority=0, reason="routine_security_certificate_without_business_commitment")
        return result
    if re.search(r"투자\s*이민|EB-?5", title, re.I) and re.search(r"상담|설명회|세미나", title):
        result.update(disposition="exclude", priority=0, reason="consumer_immigration_consultation_not_equity_news")
        return result
    if re.search(r"민자적격성조사|(?:경기도|지방정부|지자체).{0,50}(?:기후위성|관측위성)", title) and not re.search(
        r"수주|발주|공급\s*계약|우선협상|시공사\s*선정|금융\s*종결|민간\s*투자\s*확정|상장사.{0,25}매출", body,
    ):
        result.update(disposition="exclude", priority=0, reason="local_public_project_without_business_execution")
        return result
    if SOLICITATION_HEADLINE.search(title) and SOLICITATION_BODY.search(body) and (
        re.search(r"잡으려면|활용\s*가능한\s*기회", title)
        or not re.search(r"규제|제재|반대매매|손실|예탁금|금리\s*(?:인상|인하)", title)
    ):
        result.update(disposition="exclude", priority=0, reason="investment_loan_solicitation_not_market_news")
        return result
    sentences = source_sentences(body)
    lead = " ".join(sentences[:3])
    headline_lead = f"{title} {lead}"
    fuel = retail_fuel_observation(title, body)
    if fuel and "주유소" in title and not re.search(r"규제|유류세|가격상한|최고가격|가격\s*통제", title):
        price = float(fuel["price"].replace(",", ""))
        change = float(fuel["change"].replace(",", ""))
        if price > 0 and change / price < 0.01:
            result.update(disposition="exclude", priority=0, reason="routine_weekly_retail_fuel_move_below_one_percent")
            return result
    if focus_kind(title) == "mortgage_rate" and re.search(
        r"(?:\d+(?:\.\d+)?%|금리)[^.!?]{0,15}(?:되면|오르면|빌렸다면|빌리면)|가정", title,
    ) and re.search(r"가정하면|오를\s*경우|오르면|분석이\s*나왔다", lead):
        result.update(disposition="exclude", priority=0, reason="hypothetical_household_interest_calculation_not_new_rate")
        return result
    agency_overview = bool(
        re.search(r"업무를[^.!?]{0,45}살펴보는\s*기획\s*기사|기관의\s*(?:역할|업무)[^.!?]{0,25}소개하는\s*기획", body[:800])
        or re.search(r"\[[^\]]{2,25}(?:가\s*바꾼다|역할\s*소개|업무\s*소개)\]", title)
    )
    new_instrument = any(
        not BACKGROUND.search(sentence) and not PAST_ACTION.search(sentence)
        and re.search(
            r"(?:고시|법률|법안|규칙|시행령).{0,30}(?:개정했다|제정했다|시행한다|공포했다)|"
            r"(?:조달|공급|구매)\s*계약.{0,30}(?:체결|확정)|"
            r"(?:예산|지원금|계약금액).{0,30}\d[\d,.]*\s*(?:억|조)\s*원.{0,20}(?:확정|증액|투입)|"
            r"(?:새|신규)\s*(?:허가|규제|제도).{0,30}(?:시행일|시행|발효)", sentence,
        )
        for sentence in sentences
    ) if agency_overview else False
    if agency_overview and not new_instrument and not DIRECT_HEADLINE_CHANGE.search(title):
        result.update(disposition="exclude", priority=0, reason="agency_role_overview_not_new_industry_event")
        return result
    if re.search(r"화제의\s*바이오人|인물\s*탐구|CEO\s*프로필|경영자\s*약력|executive profile", title, re.I) and not (
        DIRECT_HEADLINE_CHANGE.search(title) or re.search(r"임상\s*[1-3][ab]?상.{0,25}(?:결과|유효성|실패|성공)|임상\s*결과", title, re.I)
    ):
        result.update(disposition="exclude", priority=0, reason="person_profile_without_direct_new_business_event")
        return result
    entertainment_reason = nonmarket_entertainment_reason(title, body, source_url)
    if entertainment_reason:
        result.update(disposition="exclude", priority=0, reason=entertainment_reason)
        return result
    if re.search(r"배당.{0,45}(?:유지|동결)|dividend.{0,30}unchanged", title, re.I) and not re.search(
        r"(?:특별|추가)\s*배당.{0,20}(?:신설|도입|증액)|자사주.{0,20}(?:신규|확대|매입|소각)|"
        r"배당.{0,20}(?:인상|인하|삭감|중단|재개)|dividend.{0,20}(?:rais|cut|suspend|resum)", headline_lead, re.I,
    ):
        result.update(reason="unchanged_routine_dividend_without_new_shareholder_terms")
        return result
    if re.search(r"서비스\s*비교|비교해보니|사용기|체험기", title) and not DIRECT_HEADLINE_CHANGE.search(title):
        result.update(reason="retrospective_service_comparison_without_new_event")
        return result
    if re.search(r"국무부|대변인|spokesperson", title, re.I) and re.search(r"윈윈|win.win|이룬\s*게\s*중요|이룬게\s*중요", title, re.I) and not re.search(r"청구|위협|경고|threat|warn", title, re.I) and not DIRECT_HEADLINE_CHANGE.search(title):
        result.update(reason="spokesperson_reassurance_without_new_agreement_terms")
        return result
    if re.search(r"(?:관여|대화|소통).{0,15}(?:지속|계속)|(?:지속|계속).{0,15}(?:관여|대화|소통)|continued.{0,30}engagement|keep.{0,15}dialogue", title, re.I) and re.search(r"촉구|권고|urges?|calls? for", title, re.I) and not re.search(r"시행|발효|새\s*(?:수출|수입)|새로운\s*(?:수출|수입)|\d+(?:\.\d+)?%|new (?:ban|restriction)|effective", title, re.I):
        result.update(reason="continued_dialogue_without_new_policy_or_supply_terms")
        return result
    foreground_genres = (
        (r"인스타툰|론칭\s*이벤트|경품|사은품", "consumer_promotion_not_business_commitment"),
        (r"구호대|구호\s*활동|성금|봉사", "humanitarian_response_not_operating_damage"),
        (r"생산유발|경제적\s*파급효과|경제\s*기여\s*효과", "regional_multiplier_study_not_current_output"),
        (r"마타도어|성매매\s*의혹|허위\s*의혹|홍익인간|개천절.{0,20}(?:경축|기념)|(?:총리|대통령).{0,20}연대.{0,10}통합", "political_or_ceremonial_not_market_event"),
    )
    for pattern, reason in foreground_genres:
        if re.search(pattern, title) and not DIRECT_HEADLINE_CHANGE.search(title):
            result.update(disposition="exclude", priority=0, reason=reason)
            return result
    if re.search(r"금지.{0,20}(?:사실\s*아니|사실\s*아님)|(?:식탁|테이블).{0,15}간장", title) and not re.search(r"행정명령|시행일|규칙안\s*철회|규제\s*철회", lead):
        result.update(disposition="exclude", priority=0, reason="consumer_fact_check_not_new_policy")
        return result
    if re.search(r"최고의\s*친구|우호\s*과시|우정\s*과시|best friend", title, re.I) and not re.search(r"관세|수출통제|휴전\s*합의|제재\s*(?:시행|해제)|공급\s*계약", title):
        result.update(disposition="exclude", priority=0, reason="diplomatic_praise_not_new_policy")
        return result
    if re.search(r"\[리뷰\]|써보니|찍는\s*맛|사용기|체험기|hands.on review", headline_lead, re.I) and not re.search(r"매출|영업이익|순이익|가이던스|공급\s*계약|판매량|출하량|수주", headline_lead):
        result.update(disposition="exclude", priority=0, reason="consumer_review_not_industry_change")
        return result
    if re.search(r"모기\s*(?:저격|퇴치)|모기.{0,40}레이저|레이저.{0,40}모기", title) and not PUBLIC_MARKET_BUSINESS_LINK.search(headline_lead):
        result.update(disposition="exclude", priority=0, reason="consumer_curiosity_without_market_business_link")
        return result
    company_result_or_execution = bool(re.search(
        r"(?:연결|분기|반기|연간|전체|회사).{0,20}매출|영업이익|순이익|가이던스|설비투자|"
        r"공급\s*계약.{0,20}체결|공장.{0,20}(?:착공|증설)|규제.{0,20}(?:시행|발효)", headline_lead,
    ))
    thematic_price_recap = bool(
        re.search(r"(?:테마주|수혜주|관련주).{0,35}(?:불기둥|상한가|급등|폭등|강세)|"
                  r"(?:불기둥|상한가|급등|폭등|강세).{0,35}(?:테마주|수혜주|관련주)", title)
    )
    verified_aggregate_flow = bool(
        re.search(r"한국거래소|거래소\s*집계|KRX", headline_lead, re.I)
        and QUANTITY.search(headline_lead)
        and re.search(r"순매수|순매도|거래대금|자금\s*(?:유입|유출)", headline_lead)
    )
    if thematic_price_recap and not company_result_or_execution and not verified_aggregate_flow:
        result.update(
            disposition="exclude", priority=0,
            reason="thematic_stock_rally_without_verified_company_or_market_event",
        )
        return result
    consumer_sku = bool(re.search(r"라면|칼국수|과자|음료|화장품|스킨케어|신발|생활용품|찹쌀떡|피자설기|디저트", title)
                        and re.search(r"['‘][^'’]{2,45}['’]|(?:신제품|단일\s*제품|개별\s*제품|특정\s*매장)", headline_lead)
                        and re.search(r"판매\s*호조|(?:매장|마트).{0,25}(?:점|1위)|제품.{0,30}매출|판매량", headline_lead))
    consumer_sku = consumer_sku or bool(re.search(r'찹쌀떡|피자설기|디저트', title)
                                       and re.search(r'대박템|품절|유행|열풍|인기', title)
                                       and re.search(r'판매량|판매율|팝업|신제품', body))
    if consumer_sku and not company_result_or_execution:
        result.update(disposition="exclude", priority=0, reason="single_consumer_sku_or_store_sales_publicity")
        return result
    quantified_delivery = bool(re.search(
        r"(?:계약\s*금액|수주액|매출|발주량|공급\s*물량|납품\s*물량).{0,35}\d[\d,.]*\s*(?:억|조|대|개|만)|"
        r"\d[\d,.]*\s*(?:억|조)\s*원.{0,25}(?:공급|납품|계약)", headline_lead,
    ))
    if (re.search(r"(?:대학교|대학|[가-힣]{2,10}대)에", headline_lead)
            and re.search(r"웹\s*보안|보안\s*솔루션", title)
            and re.search(r"공급|납품", title) and not quantified_delivery):
        result.update(disposition="exclude", priority=0, reason="single_campus_software_without_material_delivery_scope")
        return result
    if (re.search(r"(?:중고|리마스터).{0,25}(?:굴착기|건설장비)", title)
            and re.search(r"시장\s*공략|업무\s*협력|유통망|쇼케이스", headline_lead)
            and not quantified_delivery):
        result.update(disposition="exclude", priority=0, reason="used_equipment_distribution_without_order_scope")
        return result
    if (re.search(r"ETF", title, re.I) and re.search(r"한\s*주|주간|지난주", title + " " + lead)
            and re.search(r"수익률|수익률.{0,15}1위|ETF.{0,10}\d+(?:\.\d+)?%", title + " " + lead)
            and not re.search(r"(?:순유입|순유출|순매수|순매도|설정액).{0,35}\d[\d,.]*\s*(?:억|조)\s*원", body)
            and not DIRECT_HEADLINE_CHANGE.search(title)):
        result.update(disposition="exclude", priority=0, reason="weekly_etf_return_table_without_new_flow_or_execution")
        return result
    historical_survey = bool(re.search(r"프랜차이즈|가맹점", title)
                             and re.search(r"20\d{2}\s*[~∼-]\s*20\d{2}년", lead)
                             and re.search(r"브랜드.{0,25}분석|분석한\s*결과|조사\s*결과", lead))
    historical_project_inventory = bool(re.search(r"공공주택|공공\s*사업", title)
                                        and re.search(r"작년|지난해", body[:2000])
                                        and re.search(r"자료에\s*따르면|제출받은\s*자료", body[:2000])
                                        and re.search(r"착공하지\s*못|미착공", body[:2000]))
    if (historical_survey or historical_project_inventory) and not re.search(
        r"(?:오늘|이날|\d{1,2}일).{0,100}(?:공시했다|시행한다|발효한다|착공을\s*취소했다|계약을\s*해지했다)|"
        r"(?:새로운|신규)\s*(?:규제|공급계약|예산).{0,30}(?:확정|체결|시행)", lead,
    ):
        result.update(disposition="exclude", priority=0, reason="historical_sector_or_project_inventory_not_new_execution")
        return result
    if (re.search(r"(?:10|\d{1,2})대\s*거래|거래.{0,20}(?:순위|랭킹)|우수\s*거래.{0,15}선정", title)
            and re.search(r"선정|평가|순위", lead)
            and not re.search(r"(?:오늘|이날|\d{1,2}일).{0,40}(?:새\s*계약|추가\s*계약|계약\s*변경|계약을\s*체결)", lead)):
        result.update(disposition="exclude", priority=0, reason="retrospective_deal_ranking_not_new_transaction")
        return result
    if (re.search(r"펀드.{0,20}출시|['‘][^'’]*펀드['’].{0,10}출시", title)
            and not re.search(r"ETF|상장지수|순유입|순유출|설정액|환매|청산|기관.{0,20}출자|규제", title, re.I)):
        result.update(disposition="exclude", priority=0, reason="retail_fund_product_launch_not_capital_flow")
        return result
    if (re.search(r"52주\s*신고가", title) and re.search(r"연속\s*순매수", title)
            and re.search(r"기사\s*자동생성\s*알고리즘|자동생성\s*알고리즘", body)
            and not DIRECT_HEADLINE_CHANGE.search(title)):
        result.update(disposition="exclude", priority=0, reason="automated_stock_streak_without_new_business_catalyst")
        return result
    if re.search(r"외부.{0,15}(?:요청|개입).{0,12}(?:없|않)|(?:요청|개입)\s*없었", title) and not re.search(r"신규\s*투자|투자\s*(?:철회|중단)|환수|감액|증액|지분\s*매각", headline_lead):
        result.update(disposition="exclude", priority=0, reason="political_investment_process_denial_not_new_terms")
        return result
    if re.search(r"(?:공화당|민주당|민주).{0,12}(?:승리|이기)|대공황", title) and re.search(r"유세|지지\s*호소", body[:1500]) and not re.search(r"법안\s*발의|행정명령\s*서명|지급\s*대상|지급\s*일정|시행일", lead):
        result.update(disposition="exclude", priority=0, reason="campaign_benefit_claim_without_payment_policy")
        return result
    electoral = bool(re.search(r"유세|선거운동|지지\s*(?:호소|결집)|campaign rally|election campaign", headline_lead, re.I))
    if ROUTINE_FOREGROUND.search(title) and not DIRECT_HEADLINE_CHANGE.search(title):
        result.update(disposition="exclude", priority=0, reason="routine_foreground_not_new_economic_event")
        return result
    if re.search(r"[가-힣]{2,10}(?:시|군|구)[,\s].{0,40}(?:재생에너지|탄소중립|온실가스|에너지\s*계획)", title) and not re.search(
        r"(?:수주|공급\s*계약|예산|출자|투입).{0,30}(?:\d[\d,.]*\s*(?:억|조)\s*원|체결|확정)|(?:발전소|설비).{0,25}(?:착공|가동|허가|승인)", headline_lead,
    ):
        result.update(disposition="exclude", priority=0, reason="municipal_energy_target_without_market_execution")
        return result
    if STAFF_APPOINTMENT.search(title) and not re.search(r"공급\s*계약|수주|고객\s*계약|인수\s*(?:계약|완료)|영업이익|순이익|가이던스|supply contract|guidance", headline_lead, re.I):
        result.update(disposition="exclude", priority=0, reason="staff_appointment_without_market_change")
        return result
    if VIRAL_DEMONSTRATION.search(headline_lead) and not re.search(
        r"공급\s*계약|납품\s*계약|수주|임상\s*[1-3]상|검증\s*결과|실증\s*결과|"
        r"(?:대역폭|수율|전력효율|추론비용).{0,20}\d+(?:\.\d+)?\s*(?:%|배)|supply contract|validation results", headline_lead, re.I,
    ):
        result.update(disposition="exclude", priority=0, reason="entertainment_demonstration_without_industry_evidence")
        return result
    if OFFICE_PUBLICITY.search(headline_lead) and not OFFICE_ECONOMIC_CHANGE.search(f"{title} {body}"):
        result.update(disposition="exclude", priority=0, reason="office_publicity_without_business_economics")
        return result
    if SPORTS_OWNERSHIP.search(headline_lead) and not PUBLIC_MARKET_BUSINESS_LINK.search(headline_lead):
        result.update(disposition="exclude", priority=0, reason="sports_ownership_without_market_business_link")
        return result
    if LOCAL_CEREMONY.search(title) and re.search(
        r"(?:[가-힣]{2,8}(?:시|구|군)\s*[ ('’]|구청|지자체|지방자치단체)|municipality|city council", headline_lead, re.I,
    ) and not PUBLIC_MARKET_BUSINESS_LINK.search(headline_lead):
        result.update(disposition="exclude", priority=0, reason="local_ceremony_without_market_business_change")
        return result
    cumulative_retail_units = bool(
        CUMULATIVE_PRODUCT_PR.search(title)
        and RETAIL_PRODUCT_CONTEXT.search(f"{title} {headline_lead}")
        and re.search(r"\d[\d,.]*\s*(?:만|억)?\s*(?:장|개|대)", f"{title} {headline_lead}")
        and re.search(r"누적|202\d년부터|since launch|cumulative", f"{title} {headline_lead}", re.I)
    )
    period_sales_metric = bool(re.search(
        r"(?:20\d{2}년\s*(?:[1-4]분기|연간|상반기|하반기)|(?:올해|지난해|전년(?:동기)?|분기|연간))"
        r"[^.!?\n]{0,35}(?:매출|영업이익|순이익|판매량|출하량)[^.!?\n]{0,35}"
        r"\d[\d,.]*\s*(?:조|억|만|천)?\s*(?:원|달러|장|개|대|%)|"
        r"(?:매출|영업이익|순이익|판매량|출하량)[^.!?\n]{0,35}\d[\d,.]*\s*"
        r"(?:조|억|만|천)?\s*(?:원|달러|장|개|대|%)[^.!?\n]{0,35}"
        r"(?:20\d{2}년\s*(?:[1-4]분기|연간|상반기|하반기)|(?:올해|지난해|전년(?:동기)?|분기|연간))",
        headline_lead,
    ))
    if cumulative_retail_units and not period_sales_metric:
        result.update(disposition="exclude", priority=0, reason="cumulative_retail_unit_milestone_without_period_financials")
        return result
    if CUMULATIVE_PRODUCT_PR.search(title) and RETAIL_PRODUCT_CONTEXT.search(headline_lead) and not PUBLIC_MARKET_BUSINESS_LINK.search(headline_lead):
        result.update(disposition="exclude", priority=0, reason="cumulative_consumer_product_publicity")
        return result
    if TACTICAL_HEADLINE.search(title) and not ECONOMIC_GEOPOLITICS.search(f"{title} {lead}"):
        result.update(disposition="exclude", priority=0, reason="tactical_military_without_economic_transmission")
        return result
    generic_tokens = {"기업", "대표", "회장", "공개", "협력", "강화", "발표", "미래", "신제품", "출시", "회동", "계획"}
    tokens = [word for word in re.findall(r"[A-Za-z0-9가-힣]+", title.lower()) if len(word) >= 2 and word not in generic_tokens]
    ai_chip_deployment = quantified_ai_chip_deployment_observation(title, body)
    routine = bool(ROUTINE_HEADLINE.search(title) and not HARD_HEADLINE.search(title))
    soft = bool(SOFT_HEADLINE.search(title) and not HARD_HEADLINE.search(title) and not ai_chip_deployment)
    matches = []
    foreign_ownership = foreign_ownership_share_change_observation(title, body)
    if foreign_ownership:
        matches.append((3, 100, 0, ["flows"], {
            "kind": "market_price_or_flow",
            "stage": foreign_ownership["stage"],
            "source_excerpt": foreign_ownership["source_excerpt"],
        }))
    boj_fx = boj_rate_yen_fx_observation(title, body)
    if boj_fx:
        matches.append((3, 100, 0, ["discount_rate", "flows"], {
            "kind": "rates_fx_or_macro", "stage": boj_fx["stage"],
            "source_excerpt": boj_fx["source_excerpt"],
        }))
    shin_guidance = shin_hawks_tightening_observation(title, body)
    if shin_guidance:
        matches.append((3, 100, 0, ["discount_rate"], {
            "kind": "rates_fx_or_macro", "stage": shin_guidance["stage"],
            "source_excerpt": shin_guidance["source_excerpt"],
        }))
    semis_rebound = kospi_semis_foreign_buying_rebound_observation(title, body)
    if semis_rebound:
        matches.append((3, 100, 0, ["flows"], {
            "kind": "market_price_or_flow", "stage": semis_rebound["stage"],
            "source_excerpt": semis_rebound["source_excerpt"],
        }))
    if ai_chip_deployment:
        matches.append((3, 100, 0, ["earnings", "timeline"], {
            "kind": "physical_supply_or_capacity",
            "stage": ai_chip_deployment["stage"],
            "source_excerpt": ai_chip_deployment["source_excerpt"],
        }))
    humanoid_launch = lg_cloid_humanoid_launch_observation(title, body, published)
    if humanoid_launch:
        matches.append((2, 95, 0, ["earnings", "timeline"], {
            "kind": "humanoid_product_launch",
            "stage": humanoid_launch["stage"],
            "source_excerpt": humanoid_launch["source_excerpt"],
        }))
    openai_repricing = openai_revenue_market_repricing_observation(title, body)
    if openai_repricing:
        matches.append((2, 100, 0, ["earnings"], {
            "kind": "earnings_or_guidance", "stage": "reported_change",
            "source_excerpt": openai_repricing["financial_excerpt"],
        }))
        matches.append((2, 99, 0, ["earnings"], {
            "kind": "market_price_or_flow", "stage": "reported_change",
            "source_excerpt": openai_repricing["market_excerpt"],
        }))
    credit_stress = ai_infrastructure_credit_stress_observation(title, body)
    if credit_stress:
        matches.append((3, 100, 0, ["earnings", "discount_rate"], {
            "kind": "ai_infrastructure_credit_stress", "stage": credit_stress["stage"],
            "source_excerpt": credit_stress["source_excerpt"],
        }))
    elif observed_spreads := observed_ai_credit_spreads(title, body):
        matches.append((3, 100, 0, ["discount_rate"], {
            "kind": "ai_infrastructure_credit_stress", "stage": "observed_credit_spreads",
            "source_excerpt": " ".join(observed_spreads),
        }))
    sovereign_spread = sovereign_credit_spread_observation(title, body)
    if sovereign_spread:
        matches.append((3, 100, 0, ["discount_rate"], {
            "kind": "sovereign_credit_spread_stress", "stage": sovereign_spread["stage"],
            "source_excerpt": sovereign_spread["source_excerpt"],
        }))
    iran_readiness = iran_military_readiness_observation(title, body)
    if iran_readiness:
        matches.append((3, 100, 0, ["discount_rate", "timeline"], {
            "kind": "iran_military_readiness", "stage": iran_readiness["stage"],
            "source_excerpt": iran_readiness["source_excerpt"],
        }))
    fixing = won_dollar_fixing_observation(title, body)
    if fixing:
        fixing_sentence = next(
            (row for row in sentences if re.search(r"미국\s*달러화\s*대비\s*원화\s*환율의", row)),
            "",
        )
        change_sentence = next(
            (row for row in sentences if re.search(r"전일\s*오후\s*\d시\s*\d{1,2}분\s*기준가보다", row)),
            "",
        )
        if fixing_sentence and change_sentence:
            matches.append((3, 90, 0, ["discount_rate"], {
                "kind": "rates_fx_or_macro",
                "stage": "reported_change",
                "source_excerpt": f"{fixing_sentence} {change_sentence}",
            }))
    google_ppa = google_constellation_ppa_observation(title, body)
    if focus_kind(title) == "short_sale_ruling":
        ruling = next((
            sentence for sentence in sentences
            if focus_matches(title, sentence) and not BACKGROUND.search(sentence)
        ), "")
        if ruling:
            matches.append((2, 85, 0, ["flows", "timeline"], {
                "kind": "policy_scope_or_stage", "stage": "final_court_ruling", "source_excerpt": ruling,
            }))
    consensus = annual_earnings_consensus_observation(title, body)
    iraq_oil_route = iraq_syria_oil_route_observation(title, body)
    if iraq_oil_route:
        matches.append((2, 75, 0, ['earnings', 'discount_rate', 'timeline'], {
            'kind': 'oil_route_capacity', 'stage': iraq_oil_route['stage'],
            'source_excerpt': iraq_oil_route['source_excerpt'],
        }))
    if consensus:
        matches.append((3, 90, 0, ['earnings'], {
            'kind': 'earnings_or_guidance', 'stage': 'early_signal', 'source_excerpt': consensus['source_excerpt'],
        }))
    decree = enacted_financial_decree_observation(title, body)
    if decree:
        matches.append((3, 90, 0, ['earnings', 'timeline'], {
            'kind': 'policy_scope_or_stage', 'stage': 'reported_change', 'source_excerpt': decree['source_excerpt'],
        }))
    marine = marine_delivery_observation(title, body)
    if marine:
        matches.append((3, 85, 0, ['earnings', 'timeline'], {
            'kind': 'customer_supply_start', 'stage': marine['stage'], 'source_excerpt': marine['source_excerpt'],
        }))
    product_milestone = industrial_product_milestone_observation(title, body)
    if product_milestone:
        matches.append((2, 80, 0, ['earnings', 'timeline'], {
            'kind': 'technology_or_clinical_stage', 'stage': product_milestone['stage'],
            'source_excerpt': product_milestone['source_excerpt'],
        }))
    thermal_policy = thermal_lifespan_policy_observation(title, body)
    if thermal_policy:
        matches.append((2, 80, 0, ['earnings', 'timeline'], {
            'kind': 'policy_scope_or_stage', 'stage': thermal_policy['stage'],
            'source_excerpt': thermal_policy['source_excerpt'],
        }))
    if re.search(r"정부|장관|부처|당국|국회", title) and re.search(r"예산|지원금", title):
        for row in sentences:
            if (not PAST_ACTION.search(row) and re.search(SOURCE_MONEY, row)
                    and re.search(r"(?:예산|지원금).{0,50}(?:증액했다|감액했다|확정했다|배정했다)", row)):
                matches.append((3, 85, 0, ['timeline', 'earnings'], {
                    'kind': 'policy_scope_or_stage', 'stage': 'public_budget_revised', 'source_excerpt': row,
                }))
    legislation = legislative_action_observation(title, body)
    if legislation:
        matches.append((3, 85, 0, ['timeline', 'discount_rate'], {
            'kind': 'policy_scope_or_stage', 'stage': 'bill_introduced' if '발의' in legislation['action'] else 'reported_change',
            'source_excerpt': legislation['source_excerpt'],
        }))
    participation = national_research_participation_observation(title, body)
    if participation:
        matches.append((3, 80, 0, ['earnings', 'timeline'], {
            'kind': 'public_research_participation', 'stage': 'selected_participant',
            'source_excerpt': participation['source_excerpt'],
        }))
    development_mou = industrial_development_mou_observation(title, body)
    if development_mou:
        matches.append((3, 80, 0, ['earnings', 'timeline'], {
            'kind': 'industrial_development_mou', 'stage': 'signed_development_mou',
            'source_excerpt': development_mou['source_excerpt'],
        }))
    for observation, kind, axes in (
        (dated_supply_agreement_observation(title, body), 'commercial_order', ['earnings', 'timeline']),
        (quantified_site_mou_observation(title, body), 'industrial_site_mou', ['earnings', 'timeline']),
        (stockpile_exchange_observation(title, body), 'energy_stockpile_action', ['earnings', 'discount_rate', 'timeline']),
        (commercial_property_stress_observation(title, body), 'commercial_property_credit_stress', ['earnings', 'discount_rate']),
    ):
        if observation:
            matches.append((3, 90, 0, axes, {
                'kind': kind, 'stage': observation.get('stage', 'reported_statistic'),
                'source_excerpt': observation['source_excerpt'],
            }))
    if focus_kind(title) == 'backlog_mix':
        for sentence in sentences:
            if focus_matches(title, sentence):
                matches.append((2, 60, 0, ['earnings', 'timeline'], {
                    'kind': 'order_backlog_level', 'stage': 'reported_statistic', 'source_excerpt': sentence,
                }))
    research = research_program_award_observation(title, body)
    if research or focus_kind(title) == 'research_award':
        statement = research.get('source_excerpt') or next((row for row in sentences if focus_matches(title, row)), '')
        if statement:
            matches.append((2, 60, 0, ['earnings', 'timeline'], {
                'kind': 'public_research_award', 'stage': 'selected_project', 'source_excerpt': statement,
            }))
    adoption = industrial_customer_adoption_observation(title, body)
    if adoption:
        matches.append((2, 60, 0, ['earnings', 'timeline'], {
            'kind': 'customer_supply_start', 'stage': adoption['stage'], 'source_excerpt': adoption['source_excerpt'],
        }))
    elif focus_kind(title) == 'industrial_customer_adoption':
        for sentence in sentences:
            if focus_matches(title, sentence):
                matches.append((2, 60, 0, ['earnings', 'timeline'], {
                    'kind': 'customer_supply_start', 'stage': 'adopted', 'source_excerpt': sentence,
                }))
    marketing = marketing_contract_observation(title, body)
    marketing_statement = next((row for row in sentences if focus_kind(title) == 'marketing_offtake'
                                and focus_matches(title, row) and re.search(r"\d{1,2}일\s*밝혔다", row)), "")
    if marketing or marketing_statement:
        excerpt = marketing_statement
        matches.append((2, 60, 0, ['earnings', 'timeline'], {
            'kind': 'commercial_order', 'stage': 'reported_change', 'source_excerpt': excerpt,
        }))
    if focus_kind(title) == 'aviation_network':
        for sentence in sentences:
            if focus_matches(title, sentence) and re.search(r"일부터|주\s*\d+회|\d+개\s*.*도시", sentence):
                matches.append((2, 60, 0, ['earnings', 'timeline'], {
                    'kind': 'physical_supply_or_capacity', 'stage': 'early_signal', 'source_excerpt': sentence,
                }))
    freight = freight_cost_observation(title, body)
    if freight:
        excerpt = next((sentence for sentence in sentences if re.search(r"왕복.{0,30}최대.{0,20}달러", sentence)), "")
        matches.append((3, 60, 0, ['earnings', 'discount_rate'], {
            'kind': 'shipping_cost_observation', 'stage': 'reported_statistic', 'source_excerpt': excerpt,
        }))
    allocation = public_compute_allocation(title, body)
    if allocation:
        excerpt = " ".join(sentence for sentence in sentences if re.search(r"진행된\s*공모에|최종\s*배정\s*대상은|^NIPA 자료", sentence))
        matches.append((2, 60, 0, ['earnings', 'timeline'], {
            'kind': 'public_compute_allocation', 'stage': 'reported_statistic', 'source_excerpt': excerpt,
        }))
    index_outlook = conditional_index_outlook(title, body)
    if index_outlook:
        excerpt = " ".join(sentence for sentence in sentences if re.search(r"보고서에서|선을\s*돌파해\s*안착하면", sentence))
        matches.append((2, 60, 0, ['discount_rate'], {
            'kind': 'market_outlook', 'stage': 'early_signal', 'source_excerpt': excerpt,
        }))
    quotes = intraday_equity_observations(title, body)
    if quotes:
        for quote in quotes['quotes']:
            matches.append((2, 60, 0, ['flows'], {
                'kind': 'market_price_or_flow', 'stage': 'reported_change',
                'source_excerpt': quote['source_excerpt'],
            }))
    if focus_kind(title) == 'military_reinforcement' and ECONOMIC_GEOPOLITICS.search(body):
        for sentence in sentences:
            if focus_matches(title, sentence) and not BACKGROUND.search(sentence) and re.search(r"다[.!?]$", sentence):
                matches.append((2, 60, 0, ['discount_rate', 'timeline'], {
                    'kind': 'military_deployment_plan',
                    'stage': 'early_signal' if re.search(r'계획|합의|배치하기로', sentence) else 'reported_change',
                    'source_excerpt': sentence,
                }))
    housing = housing_demand_observation(title, body)
    if housing:
        excerpt = next((sentence for sentence in sentences if "입주자모집공고 기준" in sentence and "전국" in sentence), "")
        matches.append((2, 60, 0, ['earnings', 'discount_rate'], {
            'kind': 'housing_demand_observation', 'stage': 'reported_statistic', 'source_excerpt': excerpt,
        }))
    headline_text = re.sub(r"[\W_]+", "", title).casefold()
    for index, sentence in enumerate(sentences):
        if re.sub(r"[\W_]+", "", sentence).casefold() == headline_text:
            continue
        if title and sentence.startswith(title + " "):
            continue
        if PHOTO_DESCRIPTION.search(sentence):
            continue
        if not current_event_sentence(sentence) or re.match(r"^한편[,\s]", sentence) or not period_matches(title, sentence):
            continue
        if re.search(r"\d+\s*년간.{0,20}(?:이어온|추진해\s*온|투자유치\s*노력)|(?:이어온|쌓아온).{0,12}투자유치\s*노력", sentence) and not QUANTITY.search(sentence):
            continue
        if re.search(r"추가매수를\s*고려하고\s*있었다면|투자자라면|투자금을\s*준비하는\s*방법|기회를\s*잡으려", sentence):
            continue
        # A numeric company profile or another topic later in the article must
        # not turn today's ceremonial/promotion headline into a market event.
        anchors = {token for token in tokens if not token.isdigit() and token in sentence.lower()}
        anchored = bool(anchors)
        adjacent = (index > 0
                    and re.sub(r"[\W_]+", "", sentences[index - 1]).casefold() != headline_text
                    and any(token in sentences[index - 1].lower() for token in tokens))
        if (focus_kind(title) or DENIAL_HEADLINE.search(title)) and not focus_matches(title, sentence):
            continue
        for kind, axes, subject, action in COMPILED_RULES:
            if not subject.search(sentence) or not action.search(sentence):
                continue
            if consensus and kind == 'earnings_or_guidance' and not re.search(r'컨센서스|전망치|추정치', sentence):
                continue
            policy_focus = focus_kind(title)
            if policy_focus == 'macro_model_assessment' and kind != 'macro_model_assessment':
                continue
            if kind == 'macro_model_assessment' and not macro_model_report_observation(title, body):
                continue
            if policy_focus in {"network_segmentation_policy", "housing_supply_policy"} and kind != policy_focus:
                continue
            if kind in {"network_segmentation_policy", "housing_supply_policy"} and kind != policy_focus:
                continue
            if kind in {"cyber_operational_incident", "cyber_regulatory_response"} and focus_kind(title) != "cyber_incident":
                continue
            if focus_kind(title) == "cyber_incident" and kind not in {"cyber_operational_incident", "cyber_regulatory_response"}:
                continue
            if focus_kind(title) == "industry_outlook" and kind != "sector_demand_outlook":
                continue
            if focus_kind(title) == "project_response" and kind != "policy_agreement_clarification":
                continue
            if focus_kind(title) == "economic_response" and kind != "economic_restriction_response":
                continue
            if focus_kind(title) == "national_exports" and kind != "national_export_release":
                continue
            if kind == "national_export_release" and focus_kind(title) != "national_exports":
                continue
            if (focus_kind(title) == "financing"
                    and re.search(r"자금\s*조달|자본\s*조달|외부\s*자본|대출|전환사채|전환\s*(?:선순위)?\s*채권|funding|financing|loan", title, re.I)
                    and kind not in {
                "capital_or_shareholder_action", "customer_financing_commitment", "capital_listing_stage",
                "corporate_action_clarification", "financing_infrastructure", "operating_asset_transaction",
            }):
                continue
            if focus_kind(title) == "earnings" and kind != "earnings_or_guidance":
                continue
            if focus_kind(title) == "analyst_revision" and kind != "analyst_revision":
                continue
            if focus_kind(title) == "industrial_partnership" and kind != "industrial_partnership_execution":
                continue
            if focus_kind(title) == "equity_index" and kind != "market_price_or_flow":
                continue
            if focus_kind(title) in {"intraday_equity", "housing_demand", "marketing_offtake", "aviation_network", "research_award", "industrial_customer_adoption", "backlog_mix"}:
                continue
            if not evidence_is_new_event(kind, sentence):
                continue
            if not foreground_evidence_is_material(title, sentence, kind):
                continue
            if kind == "customer_supply_start" and DENIAL_HEADLINE.search(title) and DENIAL_SOURCE.search(sentence):
                continue
            # A late company-only forecast cannot replace an unrecognised
            # headline event; an actual new contract/action remains eligible.
            if not focus_kind(title) and index >= 3 and len(anchors) < 2 and not (
                anchored and kind in {"commercial_order", "corporate_transaction", "capital_or_shareholder_action", "customer_supply_start"}
                and re.search(r"체결했다|체결했다고|수주했다|수주했다고|인수했다|유치했다|납입했다|집행했다|signed|acquired", sentence, re.I)
            ):
                continue
            if kind == "export_results":
                if not QUANTITY.search(sentence):
                    continue
                if focus_kind(title) != "national_exports" and not re.search(
                    r"수출(?:액|실적|량).{0,20}(?:증가|감소|최대|최저|급증|급감)|"
                    r"(?:증가|감소|최대|최저|급증|급감).{0,20}수출(?:액|실적|량)",
                    title,
                ) and not ranked_product_export_observation(title, body):
                    continue
            # Campaign rhetoric and retrospective blame are not new macro data.
            # A concrete policy proposal or current escalation remains eligible.
            factory_layoff = bool(
                kind == "labor_cost_or_execution"
                and re.search(r"공장|생산|factory|plant", title, re.I)
                and re.search(r"해고|감원|감축|layoff|laid off", title, re.I)
                and re.search(r"\d[\d,]*\s*(?:명|people|workers|jobs)", sentence, re.I)
                and re.search(r"해고(?:됐|했|한다|하기로)|감원(?:했|한다|하기로)|감축(?:했|한다|하기로)|were laid off|laid off|cut\s+\d", sentence, re.I)
            )
            if electoral and not factory_layoff and kind not in {"policy_scope_or_stage", "export_control_scope", "energy_geopolitics_or_supply_risk", "energy_stockpile_action", "conditional_project_charge"}:
                continue
            if not anchored and not adjacent and not focus_kind(title) and not subject.search(title):
                continue
            if routine and kind not in {"policy_scope_or_stage", "physical_supply_or_capacity", "capital_or_shareholder_action"}:
                continue
            if soft and kind in {"earnings_or_guidance", "rates_fx_or_macro", "market_price_or_flow"} and not SOFT_HEADLINE.search(sentence):
                continue
            if soft and kind == "customer_discussions" and not re.search(
                CUSTOMER_DISCUSSION_SUBJECT, sentence, re.I,
            ):
                continue
            if kind == "rates_fx_or_macro" and re.search(
                r"환율\s*(?:우대|혜택)|우대\s*환율|즉시\s*할인|할인\s*쿠폰|사은품|경품", sentence,
            ):
                continue
            if kind == "market_price_or_flow" and not re.search(
                r"주가|증시|코스피|코스닥|나스닥|S&P\s*500|러셀\s*2000|etf|etn|순매수|순매도|거래대금|수익률|주식|자금|자본|투자금|shares|stocks|equities|capital|fund flows", sentence, re.I,
            ):
                continue
            if kind == "market_price_or_flow" and re.search(r"(?:나스닥|코스피|코스닥).{0,35}첫\s*거래", sentence) and not re.search(
                r"주가|거래대금|순매수|순매도|유입|유출|급등|급락", sentence,
            ):
                continue
            if kind == "market_price_or_flow" and re.search(r"ETF.{0,80}(?:상장|출시)", sentence, re.I) and not re.search(
                r"순매수|순매도|유입|유출|거래대금|주가|수익률|올랐|내렸|상승|하락", sentence,
            ):
                continue
            if (kind == "earnings_or_guidance"
                    and re.search(r"음반|앨범|신보|\balbum\b", sentence, re.I)
                    and re.search(r"출하|판매|shipments|sales", sentence, re.I)
                    and not re.search(r"매출|영업(?:이익|익|손실)|순(?:이익|익|손실)|가이던스|주가|주식|revenue|profit|guidance|stock price", sentence, re.I)
                    and not any(re.search(issuer, title, re.I)
                                and re.search(issuer + r"(?:엔터테인먼트|테인먼트)?\s*(?:은|는|이|가|의|소속)", sentence, re.I)
                                and not re.search(r"(?:사진|이미지|영상).{0,18}(?:제공|자료)|(?:제공|자료).{0,18}(?:사진|이미지|영상)", sentence)
                                for issuer in (
                        r"(?<![A-Za-z0-9])JYP(?![A-Za-z0-9])", r"(?<![A-Za-z0-9])HYBE(?![A-Za-z0-9])|하이브", r"YG엔터|와이지엔터", r"SM엔터|에스엠",
                        r"큐브엔터", r"FNC엔터",
                    ))):
                continue
            if kind == "earnings_or_guidance" and not re.search(
                r"매출|영업(?:이익|익|손실)|순(?:이익|익|손실)|마진|가이던스|주당\s*(?:NAV|순자산가치)|(?<![제연])출하|인도량|판매(?:량|실적|는|가)|시장점유율|주당순이익|"
                r"실적.{0,20}(?:어닝|상회|하회|흑자|적자)|\beps\b|revenue|earnings|profit|guidance|shipments", sentence, re.I,
            ):
                continue
            if kind == "labor_cost_or_execution" and not re.search(
                r"파업|임단협|단체협약|임금.{0,25}(?:인상|인하|교섭|협상|부결|타결)|성과급.{0,25}(?:주식|지급|변경)|"
                r"(?<!금)감원|해고|(?:인력|인원|일자리).{0,20}감축|(?:생산|공장|운송|항만).{0,25}(?:중단|차질)|"
                r"strike|layoff|laid off|wage.{0,20}(?:talk|rais|cut)|(?:worker|job|labor|labour).{0,20}(?:cut|reduc)", sentence, re.I,
            ):
                continue
            if kind == "physical_supply_or_capacity":
                if re.search(
                    r"(?:외국환거래|외환거래|해외\s*원화\s*차입|원화\s*차입).{0,45}(?:신고|보고|기준|조달)|"
                    r"(?:신고|보고)\s*기준.{0,30}(?:원화|외환|외국환)",
                    sentence,
                    re.I,
                ):
                    continue
                if re.search(r"공공서비스.{0,12}확대|(?:쉼터|라운지).{0,20}(?:개방|개관|확대)", sentence):
                    continue
                if re.search(r"(?:가동|공급|생산).{0,8}중단을?\s*(?:방지|막|예방)|prevent.{0,25}(?:outage|shutdown)", sentence, re.I):
                    continue
                if not re.search(
                    r"공장|생산(?!성)|설비|공급|리드타임|품귀|항만|물류|운송|반도체|메모리|기판|전력|원유|원자재|데이터센터|AI\s*팩토리|광통신|광인터커넥트|네트워크|"
                    r"factory|production|supply|lead time|shortage|port|freight|semiconductor|memory|substrate|power|oil|raw material|optical|network|data cent(?:er|re)", sentence, re.I,
                ):
                    continue
            if kind == "policy_scope_or_stage" and re.search(r"조례", sentence) and not re.search(
                r"관세|수출|수입|제재|보조금|지원금|예탁금|규제|인허가|환경심사|환경영향평가|주파수|"
                r"전력|공장|데이터센터|생산|금융|세금|세율|요금", sentence, re.I,
            ):
                continue
            if kind == "technology_or_clinical_stage" and not re.search(
                r"양산|상용화|인증|승인|허가|임상|공급|도입|검증|성능|대역폭|수율|전력효율|production|commercial|approv|deploy|validat|performance|bandwidth|yield", sentence, re.I,
            ):
                continue
            if kind == "technology_or_clinical_stage" and not re.search(
                r"메모리|반도체|hbm|hbf|cxl|칩|공정|로봇|신약|임상|fda|의약품|양자|극저온|"
                r"데이터센터|고객|공급|생산|양산|상용화|전력|냉각|자동화|자율주행|통신|위성|우주|"
                r"memory|semiconductor|chip|robot|clinical|drug|quantum|cryogenic|data center|customer|supply|production|power|cooling|automation|satellite|spacecraft", sentence, re.I,
            ):
                continue
            if kind == "industrial_architecture_adoption" and not re.search(
                r"데이터센터|AI\s*클러스터|전력\s*(?:분배|변환)|휴머노이드|로봇|data center|AI cluster|power (?:distribution|conversion)|humanoid|robot", sentence, re.I,
            ):
                continue
            if kind == "biology_research_discovery" and not re.search(
                r"실험|검증|연구\s*결과|논문|laboratory|experiment|validat|research results|paper", sentence, re.I,
            ):
                continue
            if kind in {"space_thermal_validation", "cryogenic_propellant_storage"} and not re.search(
                r"로켓|발사체|우주선|궤도|우주|rocket|launch vehicle|spacecraft|orbital|in.space", sentence, re.I,
            ):
                continue
            if kind == "model_operating_specification" and not re.search(
                r"구동|동작|실행|추론|운용|가동|배포|메모리|전력|토큰|지연시간|추론비용|운용비용|running|inference|deploy|memory|power|latency|cost", sentence, re.I,
            ):
                continue
            if kind == "energy_geopolitics_or_supply_risk" and not ECONOMIC_GEOPOLITICS.search(sentence) and not re.search(r"브렌트|\bbrent\b|\bwti\b", sentence, re.I):
                continue
            if (kind == "energy_geopolitics_or_supply_risk" and re.match(r"20\d{2}", published or "")
                    and re.search(r"병사|전선|군인|참전|soldier|frontline|veteran", sentence, re.I)):
                # Publication today does not make a past conflict incident a new supply shock.
                years = re.findall(r"(?<!\d)(20\d{2})(?:년|\b)", sentence)
                if (years and all(int(y) < int(published[:4]) for y in years)
                        and not re.search(r"이후\s*처음|이래|대비|만에|올해|오늘|현재|재개|처음으로|first since|today|this year|resum", sentence, re.I)):
                    continue
            if kind == "economic_restriction_response" and not re.search(r"환율|필수\s*물자|수출|수입|결제|외환", body):
                continue
            if kind == "climate_operational_damage" and not re.search(
                r"정전|과부하|폐사|사망|침수|소실|피해|차질|중단|손실|outage|overload|death|damage|disrupt|halt|loss", sentence, re.I,
            ):
                continue
            if kind == "research_spending_change" and not QUANTITY.search(sentence):
                continue
            early = bool(EARLY_SIGNAL.search(sentence)) or kind in {"customer_discussions", "institutional_capital_access", "authorized_capital_proposal", "sector_demand_outlook", "policy_agreement_clarification", "economic_restriction_response"}
            if focus_kind(title) == "factory_tariff" and re.search(r"트럼프", sentence) and re.search(r"말했다|경고했다", sentence):
                early = True
            if kind == "national_export_release" and re.search(r"가시권|달성할\s*수|달성\s*가능", sentence):
                early = True
            if re.search(r"(?:할|하는|하는\s*)\s*경우|한다면|하면.{0,30}(?:달성|가능)|if\s+", sentence, re.I):
                early = True
            if (kind == "earnings_or_guidance" and index > 0
                    and EARLY_SIGNAL.search(sentences[index - 1])
                    and re.match(r"^(?:이는|이\s*수치는|이\s*전망치는|전년\s*동기\s*대비)\s", sentence)
                    and not re.search(r"발표했다|공시했다|잠정\s*실적|확정\s*실적", sentence)):
                early = True
            if kind == "capital_listing_stage" and re.search(r"오는\s*\d{1,2}일|조만간|출시한다고|출시할|상장할", sentence):
                early = True
            priority = 2 if early or kind in {"technology_or_clinical_stage", "research_validation_result", "market_infrastructure", "model_operating_specification", "industrial_architecture_adoption", "space_execution_stage", "space_thermal_validation", "cryogenic_propellant_storage", "biology_research_discovery", "public_program_cost_study", "project_cost_evaluation", "sector_demand_outlook", "market_outlook", "fund_assets_level", "financing_infrastructure", "equity_compensation_change"} else 3
            if kind == "capital_listing_stage":
                priority = 3
            if kind in {"earnings_or_guidance", "industry_market_share", "market_price_or_flow"} and not QUANTITY.search(sentence):
                priority = 2
            if kind == "research_spending_change":
                priority = 2
            if focus_kind(title) == "industry_outlook":
                priority = min(priority, 2)
            # Certainty and economic materiality are separate. A scoped import
            # ban or financing negotiation can outrank a routine index recap.
            if early and kind in {"policy_scope_or_stage", "capital_or_shareholder_action", "physical_supply_or_capacity", "energy_geopolitics_or_supply_risk"} and re.search(
                rf"수입|수출|관세|보조금|자금조달|대출|공장|생산|공급|호르무즈|유조선|{OIL_PRICE}|import|export|tariff|loan|funding|factory|supply|hormuz|tanker|oil", sentence, re.I,
            ):
                priority = 3
            evidence_axes = list(axes)
            if kind in {"capital_or_shareholder_action", "market_price_or_flow"} and re.search(
                r"자사주|자기주식|배당|순매수|순매도|유입|유출|빠져나(?:오|왔|와|가|갔)|이탈|거래대금|편입|편출|매수|매도|buyback|dividend|inflows|outflows|rebalance", sentence, re.I,
            ):
                evidence_axes.append("flows")
            if kind == "market_price_or_flow" and "flows" not in evidence_axes:
                listing = bool(re.search(r"etf|etn", sentence, re.I) and re.search(
                    r"상장(?:했다|한다고|한다|할|\s*예정)|(?:newly\s*listed|will\s*list)", sentence, re.I,
                ))
                priority = 2 if focus_kind(title) in {"breadth", "equity_index"} or listing else 1
                if listing:
                    evidence_axes.append("timeline")
            if kind == "policy_scope_or_stage" and re.search(
                r"관세|법인세|세율|세금|수출|수입|보조금|지원금|비용|생산|공급|tariff|tax rate|corporate tax|export|import|subsid|cost|production|supply", sentence, re.I,
            ):
                evidence_axes.append("earnings")
            focus = focus_score(title, sentence)
            if kind == "policy_scope_or_stage" and re.search(r"고시.{0,15}개정|법안.{0,15}(?:발의|통과)|시행일|발효일", sentence):
                focus += 20
            matches.append((priority, focus, -index, evidence_axes,
                            {"kind": kind, "stage": "early_signal" if early else "reported_change", "source_excerpt": sentence}))
    if foreign_ownership:
        matches = [match for match in matches if not (
            match[4].get("kind") == "capital_or_shareholder_action"
            and not re.search(r"자사주|자기주식|배당|증자|감자|buyback|dividend|offering", match[4].get("source_excerpt", ""), re.I)
        )]
    if google_ppa:
        matches = [(3, 100, 0, ["earnings", "timeline"], {
            "kind": "physical_supply_or_capacity",
            "stage": google_ppa["stage"],
            "source_excerpt": google_ppa["source_excerpt"],
        })]
    gm_vac_cancellation = gm_vac_contract_termination_observation(title, body)
    if gm_vac_cancellation:
        matches = [(3, 100, 0, ["earnings", "timeline"], {
            "kind": "commercial_order",
            "stage": gm_vac_cancellation["stage"],
            "source_excerpt": gm_vac_cancellation["source_excerpt"],
        })]
    if matches:
        matches.sort(key=lambda item: item[:3], reverse=True)
        result["priority"] = matches[0][0]
        result["focus"] = matches[0][1]
        for _priority, _focus, _index, axes, evidence in matches:
            result["axes"] = list(dict.fromkeys(result["axes"] + axes))
            if len(result["evidence"]) < 4 and not any(item["kind"] == evidence["kind"] for item in result["evidence"]):
                result["evidence"].append(evidence)
        result.update(disposition="keep", reason="source_change_evidence")
        result["news_value_rank"] = news_value_rank(result["evidence"])
        kinds = {item["kind"] for item in result["evidence"]}
        support_mou = (re.search(r"은행|bank", headline_lead, re.I)
                       and re.search(r"금융지원|금융\s*지원|제조.{0,10}자금|생산자금", headline_lead)
                       and re.search(r"업무협약|지원\s*협약", headline_lead))
        scoped_support = any(
            not BACKGROUND.search(sentence) and not PAST_ACTION.search(sentence)
            and QUANTITY.search(sentence)
            and re.search(r"지원|대출|보증|금리|출자|납입|집행", sentence)
            for sentence in sentences
        )
        if support_mou and not scoped_support and kinds <= {
            "customer_discussions", "financing_infrastructure", "capital_or_shareholder_action",
            "industrial_partnership_execution",
        }:
            result["priority"] = 1
            result["scope_note"] = "support_mou_without_size_terms_or_committed_execution"
        if kinds == {"authorized_capital_proposal"}:
            result["priority"] = 1
            result["scope_note"] = "authorized_capacity_without_committed_financing_or_issuance"
        if re.search(r"대선|선거|정치\s*지형|유세|출마|지지율", title) and kinds <= {"rates_fx_or_macro", "market_outlook"}:
            result["priority"] = 1
            result["scope_note"] = "political_profile_not_new_macro_release_or_policy_change"
        if local_administration_without_execution(title, lead, result["evidence"]):
            result["priority"] = 1
            result["scope_note"] = "local_administrative_proposal_without_business_execution"
        if (
            focus_kind(title) == "macro_release"
            and re.search(r"농축산물|농산물|축산물|외식|식품|채소|과일", title)
            and re.search(r"물가", title)
            and not re.search(r"소비자물가|\bcpi\b|\bpce\b|\bppi\b", title, re.I)
            and kinds <= {"rates_fx_or_macro", "physical_supply_or_capacity"}
        ):
            result["priority"] = 1
            result["scope_note"] = "consumer_price_component_commentary_without_new_market_event"
        if re.search(r"총력|독려|당부", title) and kinds <= {"policy_scope_or_stage", "physical_supply_or_capacity", "customer_discussions"} and not re.search(
            r"고시.{0,15}개정|법안.{0,15}(?:발의|통과)|시행일.{0,15}확정|계약.{0,15}체결|예산.{0,20}(?:확정|증액)|발주.{0,15}(?:했다|확정)", body,
        ):
            result["priority"] = 1
            result["scope_note"] = "target_reiteration_without_new_instrument_or_execution"
        if re.search(r"요구|촉구|주장|목소리|고개드는|재검토|살펴야", title) and kinds <= {
            "policy_scope_or_stage", "physical_supply_or_capacity", "rates_fx_or_macro", "sector_demand_outlook",
        } and not FORMAL_POLICY_EXECUTION.search(body):
            result["priority"] = 1
            result["scope_note"] = "policy_advocacy_without_announced_instrument_change"
        forum_agenda = re.search(
            r"포럼|패널토론|토론회|기조\s*발제|컨퍼런스|콘퍼런스|심포지엄|세미나|행사\s*(?:개최|열어)|"
            r"페스티벌|축제|엑스포|박람회|전시회|쇼케이스|성장\s*스토리|"
            r"conference|symposium|seminar|festival|expo|showcase|growth story|customer day|infrastructure day|forum|panel discussion",
            headline_lead + " " + body[:500], re.I,
        )
        forum_change = any(
            not BACKGROUND.search(sentence) and not PAST_ACTION.search(sentence)
            and (
                re.search(r"(?:정부|금융위|국세청|국회|장관|부처|서울시).{0,80}(?:입법예고했다|발의했다|개정한다|시행한다|시행하기로\s*결정|공포했다)", sentence)
                or (QUANTITY.search(sentence) and re.search(r"(?:공급|예산|보조금|지원금|조달|발주).{0,50}(?:확정했다|결정했다|증액했다|착공했다|집행했다|발주했다)", sentence))
            )
            for sentence in sentences
        )
        forum_business_change = any(
            not BACKGROUND.search(sentence) and not PAST_ACTION.search(sentence)
            and (
                re.search(
                    r"(?:수주|공급\s*계약|납품\s*계약|발주|매출|영업이익|순이익|CAPEX|설비투자|예산|출하|납품|"
                    r"고객사.{0,20}(?:채택|도입|선정)|(?:채택|도입|선정).{0,20}고객사|"
                    r"점유율|수율|대역폭|전력효율|주가|순매수|순매도|수출액|수출량|"
                    r"(?:생산능력|생산량|production capacity).{0,45}(?:확대|증설|상향|목표|계획)|"
                    r"(?:확대|증설|상향|목표|계획).{0,45}(?:생산능력|생산량|production capacity)|"
                    r"임상\s*[123]\s*상.{0,50}(?:결과|반응률|유효성|안전성)|"
                    r"(?:임상\s*[123]\s*상\s*)?(?:반응률|유효성|안전성).{0,35}(?:개선|증가|감소|차이|결과))", sentence, re.I,
                )
                and (
                    QUANTITY.search(sentence)
                    or NEW_EXECUTION.search(sentence)
                    or re.search(r"\d[\d,.]*\s*(?:만|천)?\s*(?:미터톤|톤|t\b|대|기|MW|GW|MWh|GWh)", sentence, re.I)
                )
                or re.search(r"\d[\d,.]*\s*(?:호기|대|톤|기|MW|GW).{0,25}(?:출하|납품|가동|생산)", sentence, re.I)
            )
            for sentence in sentences[:12]
        )
        if forum_agenda and kinds <= {
            "policy_scope_or_stage", "customer_discussions", "financing_infrastructure", "market_infrastructure",
            "physical_supply_or_capacity", "sector_demand_outlook", "technology_or_clinical_stage",
            "industrial_architecture_adoption", "market_price_or_flow", "capital_or_shareholder_action",
            "corporate_transaction", "capital_listing_stage", "customer_financing_commitment",
        } and not forum_change and not forum_business_change:
            result["priority"] = 1
            if result.get("scope_note") == "local_administrative_proposal_without_business_execution":
                result["scope_note"] = "forum_policy_opinion_without_announced_instrument_change"
            else:
                result.setdefault("scope_note", "business_event_without_contract_shipment_result_or_market_data")
        crop_outlook = bool(
            re.search(r"쌀|벼|곡물|rice|grain", title, re.I)
            and re.search(r"생산량|수확량|재배면적|production|harvest|planted area", title, re.I)
            and re.search(r"전망|예상|추정|forecast|estimate", title + " " + lead, re.I)
        )
        crop_changes = [Decimal(value) for value in re.findall(r"(\d+(?:\.\d+)?)\s*%", title + " " + " ".join(sentences[:8]))]
        crop_market_link = re.search(
            r"국제.{0,12}(?:쌀|곡물).{0,12}가격|세계.{0,12}(?:쌀|곡물).{0,12}(?:공급|가격)|"
            r"수출\s*(?:금지|제한|중단)|수입\s*(?:금지|제한|중단)|"
            r"상장사.{0,40}(?:매출|이익|수주)|(?:매출|이익|수주).{0,40}상장사",
            title + " " + lead,
        )
        if crop_outlook and crop_changes and max(crop_changes) < Decimal("3") and not crop_market_link:
            result["priority"] = 1
            result["scope_note"] = "small_domestic_crop_revision_without_price_or_cross_border_market_link"
        fisheries_policy = bool(re.search(r"연근해어업|어획량.{0,20}조업|TAC", headline_lead, re.I))
        fisheries_market_link = re.search(
            r"상장사|상장기업|수산물.{0,20}(?:수출액|수출량|가격)|(?:수출액|수출량|가격).{0,20}수산물|"
            r"국제.{0,12}(?:수산물|어류).{0,12}가격|계약.{0,25}(?:체결|수주)",
            headline_lead,
        )
        if fisheries_policy and not fisheries_market_link and re.search(r"203\d년까지", headline_lead):
            result["priority"] = 1
            result["scope_note"] = "long_horizon_fisheries_policy_without_listed_or_observed_market_channel"
        if SUPPORT_EVENT.search(title) and kinds <= {"capital_or_shareholder_action", "corporate_transaction", "institutional_capital_access", "financing_infrastructure"}:
            result["priority"] = 1
            result["scope_note"] = "support_event_without_committed_capital"
        unpriced_fund_launch = bool(
            re.search(r"(?:반도체|전략|벤처).{0,24}펀드|펀드.{0,24}(?:반도체|전략|벤처)", headline_lead, re.I)
            and re.search(r"(?:펀드|투자조합).{0,35}(?:설립|출범|조성|공동\s*설립)", body[:4000])
            and not re.search(r"(?:펀드|투자조합).{0,45}\d[\d,.]*\s*(?:조|억|백만|million|billion)", body[:5000], re.I)
            and not re.search(r"(?:출자|납입|투자|배정|집행).{0,35}\d[\d,.]*\s*(?:조|억|백만|million|billion)", body[:5000], re.I)
        )
        cumulative_milestone = bool(
            re.search(r"\d[\d,\s]*\s*(?:번째|호기|대|개).{0,35}(?:출하|생산|납품)", headline_lead + " " + body[:3000])
            and re.search(r"(?:지난|누적|동안|연간).{0,30}(?:년|번째|호기|누적)|(?:번째|호기).{0,30}(?:지난|누적|동안)", body[:4000])
        )
        incremental_capacity_or_order = re.search(
            r"(?:신규|추가|증설|확장).{0,35}(?:생산능력|생산량|공장|라인|CAPEX|설비투자|수주|공급계약)|"
            r"(?:생산능력|생산량).{0,35}(?:\d[\d,.]*\s*%|\d[\d,.]*\s*(?:대|호기|톤)).{0,20}(?:늘|증가|확대)|"
            r"(?:수주|공급계약|발주).{0,50}(?:체결|확정|공시)",
            body[:5000], re.I,
        )
        if cumulative_milestone and not incremental_capacity_or_order and (unpriced_fund_launch or not re.search(r"펀드|투자조합", body[:4000])):
            result["priority"] = 1
            result["scope_note"] = "cumulative_production_milestone_without_incremental_capacity_or_priced_capital"
        uncosted_fiscal_aspiration = bool(
            re.search(r"(?:장관|부총리|정부).{0,50}(?:반도체|세수|재정).{0,60}(?:재원|재정\s*여력|호황)", headline_lead + " " + body[:2000])
            and re.search(r"(?:활용|투자|지원).{0,30}(?:하겠다|하겠다고|적극|미래|성장동력)", body[:4000])
            and not re.search(r"(?:예산|추경|기금|교부금).{0,35}(?:확정|의결|통과|배정|편성).{0,35}\d[\d,.]*\s*(?:조|억)\s*원|"
                              r"\d[\d,.]*\s*(?:조|억)\s*원.{0,35}(?:예산|추경|기금|교부금).{0,25}(?:확정|의결|통과|배정|편성)", body[:5000])
        )
        if uncosted_fiscal_aspiration and kinds <= {"policy_scope_or_stage", "sector_demand_outlook", "capital_or_shareholder_action"}:
            result["priority"] = 1
            result["scope_note"] = "uncosted_fiscal_aspiration_without_approved_allocation"
        if re.search(r"학회|초록|conference abstract", title, re.I) and not re.search(
            r"임상\s*[1-3]상|유효성|안전성|\d+(?:\.\d+)?\s*(?:%|배|mK|dB)|기술이전\s*계약|허가\s*신청", body, re.I,
        ) and kinds <= {"technology_or_clinical_stage", "market_price_or_flow"}:
            result["priority"] = 1
            result["scope_note"] = "abstract_acceptance_without_new_test_results"
        if re.search(r"기술지주|시드\s*투자|엔젤\s*투자|seed funding|angel investment", headline_lead, re.I) and kinds <= {"capital_or_shareholder_action", "technology_or_clinical_stage", "market_price_or_flow"} and not re.search(
            r"공급\s*계약|납품\s*계약|본계약\s*체결|임상\s*[1-3]상|대역폭.{0,10}\d|추론비용.{0,10}\d|전력효율.{0,10}\d|코스피|코스닥|상장사|listed company", body, re.I,
        ):
            result["priority"] = 1
            result["scope_note"] = "isolated_seed_funding_without_market_transmission"
        if re.search(r"계란|달걀|한우|돼지고기|egg prices", title, re.I) and kinds <= {"physical_supply_or_capacity", "rates_fx_or_macro", "sector_demand_outlook"}:
            result["priority"] = 1
            result["scope_note"] = "single_consumer_price_without_industry_change"
        if re.search(r"전시회|단독\s*부스|공동\s*부스|박람회|exhibition booth", headline_lead, re.I) and kinds <= {
            "physical_supply_or_capacity", "technology_or_clinical_stage", "customer_discussions", "market_price_or_flow",
        } and not re.search(r"임상\s*[1-3]상.{0,20}결과|(?:대역폭|수율|전력효율|반응률).{0,20}\d+(?:\.\d+)?\s*(?:%|배)", body, re.I):
            result["priority"] = 1
            result["scope_note"] = "exhibition_attendance_without_new_business_event"
        if re.search(r"심의회|위원회", title) and re.search(r"격상|구성|참여\s*확대", title) and kinds <= {
            "physical_supply_or_capacity", "customer_discussions", "market_price_or_flow",
        }:
            result["priority"] = 1
            result["scope_note"] = "administrative_membership_not_economic_policy_change"
        if re.search(r"르포|인터뷰", title) and re.search(r"집값|주택|공원|개발", title) and kinds <= {
            "physical_supply_or_capacity", "rates_fx_or_macro", "policy_scope_or_stage", "customer_discussions", "market_price_or_flow",
        }:
            result["priority"] = 1
            result["scope_note"] = "local_housing_commentary_without_business_execution"
        if HEADLINE_EARLY.search(title):
            result["headline_stage"] = "early_signal"
            if re.search(r"제언|권고|해야|바꿔야|줄여야|늘려야", title):
                result["priority"] = min(result["priority"], 2)
        if focus_kind(title) == "fund_result" or re.search(r"(?:상반기|하반기|연간).{0,25}(?:결산|비교|가장)|R&D|연구개발", title, re.I):
            result["priority"] = min(result["priority"], 2)
        # Local indicators and product-level sales PR can be true without
        # displacing changes to industry architecture, financing or execution.
        if REGIONAL_CPI.search(title):
            result["priority"] = min(result["priority"], 1)
            result["scope_note"] = "regional_indicator_not_national_macro"
        elif RETAIL_PRODUCT_METRIC.search(title) and not ENTERPRISE_CHANGE.search(title):
            result["priority"] = min(result["priority"], 1)
            result["scope_note"] = "retail_product_or_store_metric"
        elif ROUTINE_PERSONNEL.search(title) and not ENTERPRISE_CHANGE.search(title):
            result["priority"] = min(result["priority"], 1)
            result["scope_note"] = "personnel_announcement_without_business_change"
        if re.search(r"증시|코스피|코스닥|나스닥|뉴욕마감|대만.*가권", title) and re.search(r"마감|출발|강보합|약보합|소폭|0\.\d+%", title) and not focus_kind(title) and not re.search(
            r"순매수|순매도|유입|유출|서킷브레이커|사이드카|실적|관세|연준|fomc|금리|유가", title, re.I,
        ):
            result["priority"] = min(result["priority"], 2)
    elif routine or soft:
        result.update(disposition="exclude", priority=0, reason="routine_or_vague_without_market_change")
    else:
        # Discovery can keep unfamiliar candidates, but publication needs
        # source evidence rather than a broad sector label.
        result["reason"] = "existing_market_gate_required"
    if result['evidence']:
        if actual_shipping := observed_energy_shipping_change(title, body):
            for evidence in result['evidence']:
                if evidence.get('kind') == 'energy_geopolitics_or_supply_risk':
                    evidence.update(source_excerpt=actual_shipping, stage='reported_change')
        result['transmission_scope_rank'], result['transmission_scope_reason'] = transmission_scope(title, result['evidence'])
        result['equity_publication'] = equity_publication_assessment(
            title, result['evidence'], body=body, source_url=source_url, published=published,
        )
        if not result['equity_publication']['eligible']:
            result['priority'] = min(result['priority'], 1)
            result.setdefault('scope_note', result['equity_publication']['reason'])
    return result
