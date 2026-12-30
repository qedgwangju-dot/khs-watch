"""Cross-check supply policy milestones. This module never sends or commits seen state."""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import io
import re
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlsplit

try:
    import khs_china_robot_export_control as china
    import khs_robot_research_impact as research
    import khs_transformer_supply_risk as transformer
    import khs_ndaa_ai_policy as congress
    import khs_supply_policy_milestones as milestones
    from khs_article_detail import ArticleHTMLParser, extract_article_detail, news_article_json_ld
except ImportError:
    from scripts import khs_china_robot_export_control as china
    from scripts import khs_robot_research_impact as research
    from scripts import khs_transformer_supply_risk as transformer
    from scripts import khs_ndaa_ai_policy as congress
    from scripts import khs_supply_policy_milestones as milestones
    from scripts.khs_article_detail import ArticleHTMLParser, extract_article_detail, news_article_json_ld


RULE_KEY = "supply_chain_policy_change"
KST = dt.timezone(dt.timedelta(hours=9))
ET_US = dt.timezone(dt.timedelta(hours=-5))  # December publication dates
GALLIUM = "https://www.asiaone.com/china/china-approves-first-us-gallium-shipment-2023-sources-say"
MOFCOM = "https://www.mofcom.gov.cn/zfxxgk/fdzdgknr/ztfl/dwmygl/art/2026/art_c486608d598f42be97f03adcff825098.html"
EU = "https://ec.europa.eu/commission/presscorner/api/files/document/print/en/qanda_26_2721/QANDA_26_2721_EN.pdf"
ESS = "https://public-inspection.federalregister.gov/2026-25552.pdf"
ESS_FINAL = "https://www.govinfo.gov/content/pkg/FR-2026-12-16/html/2026-25552.htm"
CAR = "https://www.govinfo.gov/content/pkg/BILLS-119hr8730eh/html/BILLS-119hr8730eh.htm"
CAR_STATUS = congress.BillSpec("hr", 8730, "vehicle")
ROBOT_STATUS = congress.BillSpec("hr", 11244, "ndaa")
EU_NEWS = "https://koreaittimes.com/news/articleView.html?idxno=160009"
AMR_NEWS = "https://www.irobotnews.com/news/articleView.html?idxno=50045"
ROBOT_NEWS = "https://n.news.naver.com/mnews/article/366/0001211793?sid=101"
CAR_NEWS = "https://sedaily.com/article/20125365"
ESS_NEWS = "https://n.news.naver.com/mnews/article/029/0003064223?sid=101"


def _plain(raw):
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw)).split())


def _has(text, *terms):
    text = text.casefold()
    return all(term.casefold() in text for term in terms)


def _pdf(url):
    from pypdf import PdfReader

    if url not in (EU, ESS, milestones.GRID_PDF):
        raise ValueError("unexpected policy PDF")
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "KHS-policy-watch"}), timeout=10) as resp:
        data = resp.read(6_000_001)
    if len(data) > 6_000_000 or not data.startswith(b"%PDF"):
        raise ValueError("not a bounded policy PDF")
    reader = PdfReader(io.BytesIO(data))
    grid = url == milestones.GRID_PDF
    if len(reader.pages) > (120 if grid else 30):
        raise ValueError("unexpected policy PDF length")
    pages = reader.pages[:3] if grid else reader.pages
    return " ".join(" ".join(page.extract_text() for page in pages).split())


def _article(raw, url, now, listing=""):
    if urlsplit(url).hostname == "www.chosun.com":
        return research.publisher_article(raw, url, listing, now, _plain)
    if url == research.NAVER and not re.search(
        r'<meta\s+property="og:url"\s+content="' + re.escape(url) + r'"', raw, re.I
    ):
        raise ValueError("portal document mismatch")
    article = extract_article_detail(raw, listing_title=listing, source_url=url)
    if not article["body_verified"] or not article["title_aligned"]:
        raise ValueError("article text not verified")
    stamp = article["published_kst"]
    if urlsplit(url).hostname in {"www.newsis.com", "nwww.newsis.com"}:
        # Newsis og:published_time can be the revision time. The matching
        # NewsArticle datePublished is the original publication timestamp.
        parser = ArticleHTMLParser()
        parser.feed(raw)
        data = news_article_json_ld(parser.json_ld_parts, article["title"])
        stamp = data.get("datePublished") or stamp
    if not stamp and urlsplit(url).hostname == "n.news.naver.com":
        match = re.search(r'_ARTICLE_DATE_TIME[^>]*data-date-time="([\d: -]+)"', raw)
        if match:
            stamp = dt.datetime.fromisoformat(match[1]).replace(tzinfo=KST).isoformat()
    published = dt.datetime.fromisoformat(stamp)
    if published.tzinfo is None or published > now:
        raise ValueError("article time missing or in the future")
    return article["title"], article["body"], published.astimezone(KST)


def _event(key, day, source, link, title, core, details, timeline, follow, *, links=(), reported=False):
    stamp = dt.datetime.combine(day, dt.time.min, tzinfo=KST)
    return {
        "supply_event": "supply:" + key, "source": source, "link": link,
        "title": title, "body_verified": True, "published_precision": "date",
        "published_kst": stamp.isoformat(), "official_direct_verified": not reported,
        "supply_profile": {"title": title, "core": core, "details": details, "timeline": timeline,
                           "next": follow, "links": list(links)},
    }


def lines(profile):
    result = [
        "- 핵심: " + profile["core"],
        *("  • " + fact for fact in profile["details"]),
        "- 타임라인:",
        *("  • " + step for step in profile["timeline"]),
        "- 다음 확인: " + profile["next"],
    ]
    if profile["links"]:
        result.append("- 근거: " + " · ".join(
            f'<a href="{html.escape(url, quote=True)}">{label}</a>' for label, url in profile["links"]
        ))
    return result


def _gallium(docs, news):
    title, body, date = news.get(GALLIUM, ("", "", None))
    if not (date and date.date() == dt.date(2026, 12, 8)
            and _has(title, "gallium", "US", "2023")
            and _has(body, "approved the first shipment of gallium to the US", "three people",
                     "less than one metric ton", "last month", "Shenzhen", "condition of anonymity",
                     "not clear whether any additional shipments", "no gallium metal shipments to the US since June 2023")):
        return
    links = []
    timeline = ["2023년 수출통제 도입 → 2026년 11월 선전 정상회담 무렵 승인설 → 12월 8일 로이터 보도"]
    if _has(docs.get(MOFCOM, ""), "2026年第59号", "2026年11月28日起至2027年1月27日", "2024年第46号",
            "对美国出口管制", "第二款暂停实施"):
        timeline.append("중국 상무부 제59호: 대미 통제 공고 제46호 제2항 적용 유예는 2026년 11월 28일~2027년 1월 27일입니다.")
        links.append(("중국 상무부", MOFCOM))
    item = _event("gallium:us-license-2026-11", date.date(), "로이터 전재 · AsiaOne", GALLIUM,
                  "중국, 대미 갈륨 1톤 미만 수출 허가 보도…실제 선적은 미확인",
                  "로이터는 익명 소식통 3명을 인용해 중국이 2023년 통제 도입 후 처음으로 미국행 갈륨 수출을 허가했다고 보도했습니다.",
                  ["물량은 소식통 2명이 밝힌 1톤 미만입니다. 보도 당시 중국 통계에는 2023년 6월 이후 대미 금속 갈륨 선적 기록이 없었습니다.",
                   "회담과의 인과관계나 추가 허가는 확인되지 않았습니다. 개별 허가가 반도체용 갈륨 공급 정상화를 뜻하지는 않습니다."],
                  timeline, "추가 수출허가와 중국 해관의 실제 미국행 통관 물량입니다.", links=links, reported=True)
    item.update(published_kst=date.isoformat(), published_precision="time")
    return item


def _diversify(docs, news):
    if not _has(docs.get(EU, ""), "Diversify EU package", "9 December 2026", "permanent magnets and inverters",
                "proposals to the European Parliament and to the Council", "8-week period of feedback"):
        return
    facts = ["로봇·전기차·전력변환 장비의 대체 조달처가 쟁점입니다. 중국산 일괄 수입금지나 한국 업체의 수주 확정은 아닙니다."]
    if _has(docs[EU], "case-by-case", "tariffs or quotas", "demand aggregation"):
        facts.insert(0, "의존 위험을 품목별로 분석한 뒤 관세·쿼터나 공동 수요 확보 같은 수단을 검토하는 방식입니다.")
    links = []
    title, body, _ = news.get(EU_NEWS, ("", "", None))
    if _has(title, "영구자석", "인버터") and _has(body, "영구자석 공급 92% 단일 국가", "집행위원회", "인버터"):
        facts.insert(0, "Korea IT Times는 EU 영구자석 공급의 92%가 한 국가에 집중됐다고 전했습니다.")
        links.append(("Korea IT Times", EU_NEWS))
    return _event("eu:diversify-proposal-2026", dt.date(2026, 12, 9), "EU 집행위원회", EU,
                  "EU, 영구자석·인버터 공급망 다변화 제안",
                  "EU 집행위가 특정 공급국 의존을 줄이기 위한 다변화 패키지를 제안했습니다. 영구자석과 인버터를 우선 검토 분야로 꼽았습니다.",
                  facts, ["2026년 12월 9일 제안 → 공개 의견수렴 8주 예정 · 유럽의회와 EU 이사회 심의 필요",
                          "품목별 의무와 시행일은 확정되지 않았습니다."],
                  "최종 적용 품목·기준과 국내 공급사의 가격 경쟁력 및 고객 인증입니다.", links=links)


def _vehicles(docs, news, action):
    if not action:
        return
    day, stage = action["date"], action["stage"]
    if day > dt.date(2026, 12, 10):
        return _bill_change(CAR_STATUS, action)
    if not (day == dt.date(2026, 12, 10) and stage == "received-senate"
            and _has(docs.get(CAR, ""), "Connected Vehicle Security Act of 2026",
                     "Motor vehicles.--On and after January 1, 2027", "a foreign entity of concern may not manufacture, sell",
                     "authorizations", "SEC. 12. SUNSET", "15 years after the date of the enactment", "subsequent 5-year periods",
                     "Passed the House of Representatives December 9, 2026")):
        return
    links = [("상원 접수 기록", CAR_STATUS.url)]
    facts = ["금지 기간은 제정일로부터 15년이며, 안보상 필요성 판단 등 요건을 충족하면 5년씩 연장할 수 있습니다. ‘2042년까지 확정’은 아닙니다."]
    title, body, _ = news.get(CAR_NEWS, ("", "", None))
    if _has(title, "2042", "공급망") and _has(body, "외교부", "공급망", "커넥티드"):
        facts.append("서울경제는 중국 외교부가 글로벌 공급망을 훼손한다며 반발했다고 보도했습니다.")
        links.append(("서울경제", CAR_NEWS))
    return _event("hr8730:received-senate", day, "미 하원 통과 문안", CAR,
                  "미 커넥티드카 제한안 상원 접수…중국산 차량 전면 금지 확정 아님",
                  "H.R.8730 하원안은 우려 외국 기업의 미국 내 차량 제조·판매와 수입 등을 제한합니다. 기업의 지배관계와 별도 허가에 따라 적용이 달라집니다.",
                  facts, ["2026년 12월 9일 미 하원 통과 → 12월 10일 상원 접수 · 제정 전", "하원안상 차량 제한 시작일은 2027년 1월 1일입니다."],
                  "상원 수정·최종 제정 여부와 완성차 업체별 지분·지배관계 및 예외 허가입니다.", links=links)


def _batteries(docs, news, now):
    # The public-inspection copy contains a placeholder, not an enforceable closing date.
    gazette = docs.get(ESS_FINAL, "")
    deadline = re.search(r"DATES:\s*Comments .{0,150}?received by ([A-Za-z]+ \d{1,2}, \d{4})", gazette, re.I)
    published = bool(deadline and _has(gazette, "December 16, 2026", "2026-25552", "BIS-2026-0199"))
    body = gazette if published else docs.get(ESS, "")
    if not _has(body, "November 3, 2026", "Secretary of Commerce initiated an investigation", "section 232",
                "BIS-2026-0199", "battery cells", "inverters", "battery management systems",
                "associated software", "tariffs or quotas"):
        return
    if published:
        day, key, url = dt.date(2026, 12, 16), "published", ESS_FINAL
        close = dt.datetime.strptime(deadline[1], "%B %d, %Y").date()
        if not day < close <= day + dt.timedelta(days=90):
            return
        step = f"2026년 12월 16일 게재 → 의견 제출 마감 {close.isoformat()} (미국 현지)"
    else:
        if now.astimezone(ET_US).date() >= dt.date(2026, 12, 16) or not _has(
                body, "2026-25552 Filed: 12/11/2026", "Publication Date: 12/16/2026", "21 DAYS AFTER PUBLICATION"):
            return
        day, key, url = dt.date(2026, 12, 11), "inspection", ESS
        step = "2026년 12월 11일 사전공개 → 12월 16일 게재 예정 → 실제 게재 후 21일 내 의견 접수 (미국 현지)"
    links = []
    title, article, _ = news.get(ESS_NEWS, ("", "", None))
    if _has(title, "배터리", "ESS") and _has(article, "미국 상무부", "수입산 배터리", "에너지저장장치", "조사에 착수"):
        links.append(("디지털타임스", ESS_NEWS))
    return _event("bis:2026-25552:" + key, day, "미 상무부 · BIS-2026-0199", url,
                  "미 배터리·ESS 232조 조사, " + ("의견 마감일 공표" if published else "의견수렴 예고…관세율 미정"),
                  "미 상무부가 수입 배터리와 에너지저장장치의 안보 영향을 조사합니다. 관세나 수입 쿼터는 의견수렴 대상이지 확정 조치가 아닙니다.",
                  ["배터리 셀·소재, 인버터, 배터리 관리장치와 관련 소프트웨어도 포함합니다. 중국산에만 한정된 조사가 아닙니다."],
                  ["2026년 11월 3일 조사 개시", step],
                  "대상 품목·국가별 예외와 최종 조치입니다. 한국 업체도 미국 생산분과 수입 부품의 영향이 다를 수 있습니다.", links=links)


def _bill_change(spec, action):
    stage = action["stage"]
    if stage not in {"passed-house", "passed-senate", "house-agreed-senate-amendment",
                     "senate-agreed-house-amendment", "presented", "signed", "enacted",
                     "vetoed", "passage-failed"}:
        return
    label = congress.STAGE_LABELS[stage]
    issue, scope = ("미 커넥티드카 제한안", "우려 외국 기업 정의와 적용 기한") if spec == CAR_STATUS else (
        "미 FY2027 국방수권법", "로봇 조달 관련 발의안 제852조 유지 여부와 적용 범위")
    change = congress.STAGE_EXPLANATIONS[stage]
    day = action["date"]
    return _event(f"hr{spec.number}:{stage}:{day}", day, "미 의회 · GovInfo", spec.url,
                  f"{issue} · {label}",
                  change + " 최초 문안의 개별 제한이 그대로 시행된다는 의미는 아닙니다.",
                  [f"대상: {spec.identifier} 법안 전체의 처리 단계입니다."],
                  [f"{day.year}년 {day.month}월 {day.day}일 미국 현지 · {label}"], f"최신 문안에서 확인할 사항: {scope}.")


def _robots(docs, news, action):
    if action and action["date"] > dt.date(2026, 12, 14):
        return _bill_change(ROBOT_STATUS, action)
    page = docs.get(congress.RULES_PAGE_URL, "")
    if not (page and _has(page, "H.R. 11244", "H. Res. 1699",
            "H. RES. 1691: Not agreed to by a record vote of 197-224", "December 10, 2026",
            "RULE II COMMITTEE ACTION: REPORTED BY A RECORD VOTE of 8-3 on December 14, 2026")):
        return
    facts = ["발의안 제852조는 제정 1년 뒤부터 특정 외국 기업이 제조·조립한 지상 로봇의 미 국방부 조달·임차 등을 제한하는 안입니다. 민간 판매 전면 금지가 아닙니다."]
    links = [("발의안 §852", congress.RULES_PDF_URL)]
    timeline = ["2026년 12월 10일 첫 심의규칙안 부결(197 대 224) → 12월 14일 규칙위가 새 안을 8 대 3으로 보고 (미국 현지)"]
    title, body, _ = news.get(AMR_NEWS, ("", "", None))
    if _has(title, "로봇", "AMR", "AGV") and _has(body, "국방수권법", "자율이동로봇", "무인운반로봇"):
        facts.append("휴머노이드는 명시됐습니다. 자율이동로봇(AMR)·무인운반로봇(AGV)까지 포함될 수 있다는 것은 로봇신문의 해석입니다.")
        links.append(("로봇신문", AMR_NEWS))
    if china.official_body_verified(docs.get(china.OFFICIAL_URL, "")):
        timeline.append("중국은 별개로 11월 30일 일부 로봇·관절·기술 수출허가제를 공고했습니다. 시행일은 2026년 12월 29일입니다.")
        links.append(("중국 제63호", china.OFFICIAL_URL))
    title, body, _ = news.get(ROBOT_NEWS, ("", "", None))
    if _has(title, "로봇 안보", "반사이익") and _has(body, "핵심 부품", "수출을 통제", "한국 기업"):
        facts.append("조선비즈가 전한 한국 기업의 대체 공급 가능성은 전망이며, 실제 수주가 확인된 것은 아닙니다.")
        links.append(("조선비즈", ROBOT_NEWS))
    return _event("hr11244:rule-1699-reported", dt.date(2026, 12, 14), "미 하원 규칙위원회", congress.RULES_PAGE_URL,
                  "미 로봇 조달 제한안, 하원 심의규칙 재추진…AMR·AGV 적용 미확정",
                  "하원 규칙위가 H.R.11244 심의 절차를 다시 마련했습니다. 이번 표결은 절차안에 관한 것으로 법안 통과가 아닙니다.",
                  facts, timeline, "본회의 처리 결과와 제852조의 최종 대상·예외, 한국산 대체 조달 공고입니다.", links=links)


# Use the listing only for discovery. Bind each change to one complete sentence
# from the matching publisher's article, never to snippets or related headlines.
FEEDS = {
    "https://www.newsis.com/RSS/international.xml": ("뉴시스", "www.newsis.com"),
    "https://www.newsis.com/RSS/industry.xml": ("뉴시스", "www.newsis.com"),
    "https://www.yna.co.kr/rss/international.xml": ("연합뉴스", "www.yna.co.kr"),
    "https://www.yna.co.kr/rss/industry.xml": ("연합뉴스", "www.yna.co.kr"),
    "https://www.koreaittimes.com/rss/allArticle.xml": ("Korea IT Times", "www.koreaittimes.com"),
    "https://www.irobotnews.com/rss/allArticle.xml": ("로봇신문", "www.irobotnews.com"),
    "https://rss.etnews.com/Section901.xml": ("전자신문", "www.etnews.com"),
    "https://www.hankyung.com/feed/international": ("한국경제", "www.hankyung.com"),
    "https://www.sedaily.com/RSS/International": ("서울경제", "www.sedaily.com"),
    "https://rss.donga.com/international.xml": ("동아일보", "www.donga.com"),
    "https://rss.donga.com/economy.xml": ("동아일보", "www.donga.com"),
    **{url: ("조선일보", "www.chosun.com") for url in sorted(research.FEEDS)},
}
# Jurisdiction, subject, milestone, next evidence. The first five reports have
# independent primary-source checks above; reprints are not a new milestone.
TOPICS = {
    "cn-optical-module": (r"중국|中|상무부", r"(?:광|光)\s*(?:트랜시버|송수신기)", (
        ("embargo", r"수출을?\s*(?:전면\s*)?(?:금지했|중단했)"),
        ("expanded", r"수출\s*(?:통제|제한|허가).{0,24}(?:강화했|확대했|도입했)"),
        ("eased", r"수출\s*(?:통제|제한|허가).{0,24}(?:완화했|해제했)"),
    ), "중국 상무부의 완제품 품목 명세와 허가 조건·적용일"),
    "us-uas": (r"FCC|미\s*연방통신위", r"DJI|XAG|리브랜딩|재브랜딩", (
        ("delayed", r"(?:판매|수입).{0,40}(?:유예했|연기했)"),
        ("eased", r"(?:판매|수입).{0,40}(?:철회했|해제했|완화했)"),
        ("expanded", r"(?:판매|수입).{0,30}(?:대상|범위).{0,10}확대했"),
    ), "FCC 변경 공고와 대상 모델·예외 및 적용 시점"),
    "cn-inp": (r"중국|中|상무부", r"인화인듐|인듐\s*인화물|인듐인|\bInP\b|광\s*트랜시버", (
        ("embargo", r"수출을? (?:전면 )?(?:금지했|중단했)"),
        ("expanded", r"수출\s*(?:통제|제한|허가).{0,24}(?:강화했|확대했)"),
        ("eased", r"수출\s*(?:통제|제한|허가).{0,24}(?:완화했|해제했)"),
    ), "중국 상무부 공고와 인화인듐 허가 범위·실제 공급량"),
    "us-defence-magnets": (r"미국|美|미 국방부|펜타곤", r"희토류\s*자석|영구자석|NdFeB|SmCo", (
        ("delay", r"(?:조달|납품|제한|금지).{0,32}(?:연기했|유예했)"),
        ("waiver", r"(?:면제|예외).{0,12}(?:승인했|허용했)"),
    ), "미 국방부 계약별 적용 범위·면제 기간"),
    "us-dc": (r"미국|美|미 상무부", r"데이터\s*센터|클라우드|원격\s*접근", (
        ("withdrawn", r"(?:제한|규제|통제).{0,18}철회했"),
        ("licensing", r"(?:이용|접근|사용).{0,25}(?:허가 지침을 발표했|예외를 승인했)"),
    ), "미국 내 컴퓨팅 자원 접근과 제3국 규칙의 적용 차이"),
    "us-grid": (r"미국|美|미 에너지부", r"전력망|변압기|대규모\s*전력|BESS", (
        ("withdrawn", r"(?:심사|규제|제한).{0,18}철회했"),
        ("prohibition", r"(?:거래|도입|설치|수입).{0,15}(?:금지했|불허했)"),
        ("licence", r"(?:거래|도입|설치|수입).{0,15}조건부(?:로)? (?:허가했|승인했)"),
    ), "미 에너지부의 대상 거래·장비별 조건과 허가 기한"),
    "cn-inputs": (r"중국|中|미[·ㆍ-]?중", r"인화인듐|광소재|희토류|반도체", (),
                  "수출허가와 고객 납기·원가"),
    "cn-gallium": (r"중국|中|베이징", r"갈륨", (
        ("shipment", r"통관을? (?:마쳤|완료)|실제(?:로)? (?:수출|선적)(?:했|됐|을 시작)|선적을 (?:재개했|완료했)"),
        ("more-permits", r"추가(?:로)? .{0,15}(?:허가했|승인했)|추가 (?:수출 )?(?:허가|승인)를 (?:받았|내렸)"),
        ("suspension", r"유예(?:를| 기간을) (?:다시 |추가로 )?연장했|수출 금지를 재개했"),
    ), "추가 허가·통관 물량과 상무부 공고의 적용 기간"),
    "eu-parts": (r"EU|유럽연합|유럽의회", r"영구자석|인버터", (
        ("vote", r"최종 (?:승인|의결|채택)했|본회의를 통과했"),
        ("effective", r"(?:다변화|조달|의존).{0,55}(?:시행됐|발효됐|시행에 들어갔)"),
    ), "품목별 조달 기준과 유예기간"),
    "us-robot": (r"미국|美|미 (?:국방|의회|하원|상원)", r"로봇|휴머노이드|AMR|AGV", (
        ("procurement", r"(?:조달|구매).{0,45}(?:지침을 발표했|금지했|시행했|제한에 들어갔)"),
        ("removed", r"(?:조달|구매).{0,45}(?:조항을 삭제했|대상에서 제외했)"),
    ), "미 국방부 지침·대상 기업과 실제 발주"),
    "cn-robot": (r"중국|中|상무부", r"로봇|휴머노이드|로봇용 관절", (
        ("implemented", r"수출.{0,18}(?:시행에 들어갔|시행했|발효됐)"),
        ("changed", r"수출.{0,16}(?:통제|허가).{0,20}(?:완화했|대상을 확대했|대상에서 제외했)"),
    ), "중국 상무부의 대상 품목·기술과 허가 예외"),
    "us-vehicles": (r"미국|美|미 상무부", r"커넥티드카|커넥티드 차량|중국산 (?:자동)?차", (
        ("guidance", r"(?:수입|판매|제조).{0,45}(?:시행규칙을 발표했|예외를 승인했|금지를 시행했)"),
    ), "업체별 지배관계와 허가 예외"),
    "us-ess": (r"미국|美|미 상무부", r"배터리|ESS|에너지저장장치", (
        ("findings", r"(?:232조|안보 조사).{0,45}(?:결과를 발표했|보고서를 제출했|조사를 종료했)"),
        ("tariff", r"(?:관세|쿼터).{0,30}(?:부과하기로 결정했|부과했|최종 확정했|도입했)"),
        ("exemption", r"(?:관세|쿼터).{0,30}(?:면제했|적용 대상에서 제외했)"),
    ), "232조 조사 결과·적용 대상과 발효일"),
}


def _matches(text, jurisdiction, subject):
    return re.search(jurisdiction, text) and re.search(subject, text)


# An analysis headline alone is not a policy action. Each paraphrase below
# needs a source-attributed company/material/impact assertion in one sentence.
IMPACT_FACTS = (
    ("cn-tech-scope-robot-bio-solar-battery", "로봇",
     (r"중국", r"로봇", r"태양광", r"바이오", r"배터리", r"수출\s*통제"),
     "통제 범위: 기사는 중국의 기술 통제가 로봇에서 태양광·바이오의약품·배터리로도 확장되는 흐름을 다뤘습니다."),
    ("uscbc-robot-bottleneck", "로봇",
     (r"스타인|미[·ㆍ]?중기업협의회|USCBC", r"로봇", r"병목", r"분석|평가|지적"),
     "로봇: 미·중기업협의회 회장은 반도체에 이은 기술 병목으로 로봇을 지목했습니다. 이는 전문가의 평가입니다."),
    ("axt-inp-export-risk", "광소재",
     (r"(?<![A-Za-z])AXT(?![A-Za-z])", r"인화인듐", r"수출\s*통제", r"과제|어려움|난항|위험|차질"),
     "광소재: 기사에 따르면 AXT는 인화인듐 수출통제를 주요 사업 과제로 지목했습니다."),
    ("coherent-inp-shortage", "광소재",
     (r"코히런트|Coherent", r"인화인듐", r"부족", r"경고|우려"),
     "광통신: 코히런트도 인화인듐 부족을 경고했다고 전했습니다. 대체 조달과 납기를 확인할 사안입니다."),
    ("y-dy-tb-export-price-pressure", "희토류",
     (r"이트륨", r"디스프로슘", r"터븀", r"수출\s*제한", r"가격\s*급등"),
     "희토류: 이트륨·디스프로슘·터븀의 수출 제한에 따른 가격 상승 압력도 전했습니다."),
)
IMPACT_BLOCKED = re.compile(r"부인|무관|아니|않았|해소|철회|거짓|허위|오보|취소|반박")


def impact_candidate(title):
    return bool(
        _matches(title, r"중국|中|미[·ㆍ-]?중", r"로봇|인화인듐|희토류|광소재|반도체")
        and re.search(r"수출|통제|규제|공급망|부족|병목|조달|패권|맞불", title)
    )


def impact_fact_key(fact):
    return "supply:impact-fact:" + fact


def _set_impact_facts(item, facts):
    item = {**item, "supply_profile": dict(item["supply_profile"])}
    item["supply_analysis"] = True
    item["supply_impact_facts"] = sorted(facts)
    digest = hashlib.sha256("|".join(sorted(facts)).encode()).hexdigest()[:24]
    item["supply_event"] = "supply:impact:" + digest
    if item.get("transformer_supply_analysis"):
        transformer.describe(item, facts)
    elif item.get("robot_research"):
        research.describe(item, facts)
        item["supply_impact_evidence_sha256"] = {k: item["supply_impact_evidence_sha256"][k] for k in facts}
    else:
        item["supply_profile"]["details"] = [row[3] for row in IMPACT_FACTS if row[0] in facts]
    return item


def supply_impact(url, source, title, body, published, now, already_seen):
    if not (impact_candidate(title) and dt.timedelta(0) <= now - published <= dt.timedelta(hours=48)):
        return
    text = " ".join(body.split())
    if not _has(text, "중국") or not re.search(r"수출\s*(?:통제|제한)", text):
        return
    sentences = [sentence.strip() for sentence in re.split(r"(?<=[.!?。．])\s+|\n+", body)]
    facts = {}
    for key, sector, patterns, summary in IMPACT_FACTS:
        evidence = next((sentence for sentence in sentences if 25 <= len(sentence) <= 500
                         and not IMPACT_BLOCKED.search(sentence)
                         and all(re.search(pattern, sentence, re.I) for pattern in patterns)), None)
        if evidence:
            facts[key] = evidence
    # Generic rivalry commentary must contain a concrete business/material risk.
    if not any(key in facts for key in ("axt-inp-export-risk", "coherent-inp-shortage",
                                        "y-dy-tb-export-price-pressure")):
        return
    unseen = [key for key in facts if not already_seen(impact_fact_key(key))]
    if not unseen:
        return
    sectors = list(dict.fromkeys(row[1] for row in IMPACT_FACTS if row[0] in facts))
    timeline = [f"{published.year}년 {published.month}월 {published.day}일 {published:%H:%M} KST 기사 등록 · 정책 시행일 아님"]
    if re.search(r"내년\s*1월\s*10일까지.{0,60}무역\s*휴전.{0,60}연장 합의 발표가 나오지", text):
        timeline.append(f"기사상 무역휴전 시한: {published.year + 1}년 1월 10일. "
                        "연장 발표가 없었다는 보도이며, 공식 협상 결과와 품목별 허가 유예는 별도로 확인해야 합니다.")
    attribution = f"{source}가 NYT를 인용해" if _has(text, "뉴욕타임스", "NYT", "따르면") else f"{source}가"
    item = _event("impact", published.date(), source, url,
                  "중국 수출통제, " + "·".join(sectors) + " 공급망 영향",
                  attribution + " 중국의 수출통제와 맞물린 " + "·".join(sectors)
                  + " 조달·기술 확보 위험을 보도했습니다.",
                  [], timeline,
                  "기업별 수출허가·납기·재고와 실제 대체 조달입니다. 국내 관련 기업의 수주 확정이나 일괄 수혜를 뜻하지는 않습니다.",
                  reported=True)
    item.update(published_kst=published.isoformat(), published_precision="time",
                supply_impact_evidence_sha256={
                    key: hashlib.sha256(facts[key].encode()).hexdigest() for key in unseen})
    return _set_impact_facts(item, unseen)


def merge_impact_reports(output):
    # A reprint may add/remove a paragraph. Deduplicate assertions, not URLs,
    # while leaving genuinely new assertions eligible until receipt confirmation.
    result, covered = {}, set()
    for key, item in sorted(output.items(), key=lambda row: (
            -len(row[1].get("supply_impact_facts", [])), row[1]["published_kst"], row[1]["link"])):
        if not item.get("supply_impact_facts"):
            result[key] = item
            continue
        fresh = set(item["supply_impact_facts"]) - covered
        if not fresh:
            continue
        covered.update(fresh)
        item = _set_impact_facts(item, fresh)
        result[item["supply_event"]] = item
    return result


_OPTICS = r"(?:광|光)\s*(?:트랜시버|송수신기|모듈|송수신\s*모듈)"
_DRONE = r"드론|무인항공기|무인기|\bUAS\b|DJI|XAG"
_FCC = r"FCC|미(?:국)?\s*연방통신위"
_SUBJECTS = (
    ("optics", _OPTICS), ("inp", r"인화인듐|인듐\s*인화물|인듐인|\bInP\b"),
    ("magnets", r"영구\s*자석|희토류\s*자석"), ("rare-earth", r"희토류"),
    ("gallium", r"갈륨"), ("germanium", r"게르마늄"), ("graphite", r"흑연"),
    ("robot", r"로봇|휴머노이드|액추에이터"), ("grid", r"변압기|인버터|전력망"),
    ("battery", r"배터리|ESS|에너지저장장치"),
)
_CHINA = r"중국|中|상무부"
_POLICY_RISK = r"보복|반격|맞불|무기화|대응\s*카드|수출(?:을|에 대한)?\s*(?:제한|통제|중단|규제|금지|허가)|빗장"
_NOT_NEW = r"정정보도|사실무근|오보|부인했|반박했|근거가?\s*없|발표하지\s*않|사실이\s*아니"


def _supply_headline(title):
    return bool((re.search(r"비가시권|BVLOS", title) and re.search(_DRONE, title))
                or (re.search(_CHINA, title) and re.search(_POLICY_RISK, title)
                 and any(re.search(subject, title) for _, subject in _SUBJECTS))
                or (re.search(_FCC + r"|미국|美", title) and re.search(_DRONE, title)
                    and re.search(r"판매|중단|제재|수입|규제|금지|철회|유예|리브랜딩|재브랜딩|인증", title)))


def _supply_update(url, source, title, body, published):
    """Require independent evidence in the article, not just the feed's framing."""
    if not _supply_headline(title) or re.search(_NOT_NEW, title + " " + body[:1800]):
        return
    rows = [s for s in re.split(r"(?<=[.!?])\s+", " ".join(body.split())[:2600])
            if 20 <= len(s) <= 205 and s.endswith("다.") and not re.search(r"기자\s*=|https?://|[<>]", s)]
    timeline = [f"{published:%Y년 %m월 %d일 %H:%M} KST 보도 · 결정일·시행일과 구분"]
    if re.search(_DRONE, title):
        for i, row in enumerate(rows):
            if (not re.search(r"(?:FCC|연방통신위원회)(?:\s*\(FCC\))?(?:는|가|이|은)", row)
                    or not re.search(_DRONE, row)
                    or not re.search(r"(?:판매|수입|유통|인증).{0,28}(?:금지|중단|제한|취소)(?:했다|했으며|.{0,14}(?:명령했|결정했|의결했|명령을 내렸))", row)
                    or re.search(r"제안|검토|전망|가능성|촉구|주장|철회|유예|추정|않|과거|지난해|당시|앞서|했지만|했으나", row)):
                continue
            # Never reissue the already tracked DA 26-1374 decision as a press story.
            docket = re.search(r"\b(DA|FCC)[ -]*(\d{2})[–-](\d{1,5})\b", row, re.I)
            names = {"오텔": "autel", "스카이디오": "skydio"}
            makers = sorted({names.get(x, x.lower()) for x in re.findall(r"DJI|XAG|오텔|Autel|스카이디오|Skydio", row, re.I)})
            if not docket and not makers:
                continue
            if ((docket and docket.groups()[1:] == ("26", "1374")) or
                    (not docket and set(makers) <= {"dji", "xag"} and
                     re.search(r"리브랜딩|재브랜딩|상표|브랜드|XAG|26-184|26-1374", body))):
                return
            scope = "-".join(docket.groups()).lower() if docket else "-".join(makers)
            details = []
            for note in rows[i+1:i+4]:
                if not re.search(_DRONE + r"|해당\s*(?:장비|제품|조치|규정)|이번\s*(?:명령|조치)", note):
                    continue
                if re.search(r"적용|시행|발효|유예", note) and re.search(r"\d+\s*(?:월|일)|관보", note):
                    timeline.append(note)
                elif re.search(r"기존|재고|수리|예외|제외|인증", note):
                    details.append(note)
            item = _event("us-uas:restriction:" + scope, published.date(), source, url, title, row,
                          details[:2] + ["언론 보도 기준입니다. 판매 제한과 기존 기기의 운용 금지는 별개입니다."],
                          timeline[:3], "FCC 원문에서 대상 모델·예외와 관보 게재일·적용일을 확인합니다.", reported=True)
            break
        else:
            return
    else:
        # Keep a dated authority action separate from industry forecasts.
        for topic, subject in _SUBJECTS:
            if not re.search(subject, title):
                continue
            for row in rows:
                if (not re.search(r"중국\s*(?:정부|상무부|해관총서)(?:가|는|은|이)", row)
                        or re.search(r"과거|당시|앞서|기존|검토|전망|가능성|촉구|예상|아니|않|했지만|했으나|주장", row)
                        or not re.search(subject, row)):
                    continue
                date_pattern = r"(?:(20\d\d)년\s*)?(\d{1,2})월\s*(\d{1,2})일(?:부터|에|자로)"
                dates = list(re.finditer(date_pattern, row))
                if len(dates) != 1:
                    continue
                date = dates[0]
                clause = row[:date.start()] + row[date.end():]
                action = re.search(r"수출\s*(금지|제한|허가제|통제|규제)(?:\s*(?:조치|대상|시행))?"
                                   r"(?:를|을|에)?\s*(시행|발표|도입|확대|완화|해제|연기|공고)했다", clause)
                if (not action or not re.search(r"(?:" + subject + r")(?:\s*완제품)?(?:의|에\s*대한)?\s*$",
                                                clause[:action.start()])):
                    continue
                if not date[1] and (int(date[2]) < published.month - 1 or re.search(r"내년|지난해", row)):
                    continue
                try:
                    day = dt.date(int(date[1] or published.year), int(date[2]), int(date[3]))
                except ValueError:
                    continue
                if not -2 <= (day - published.date()).days <= 366:
                    continue
                stage = {"발표": "notice", "공고": "notice"}.get(action[2], action[2])
                key = f"cn-export:{topic}:{action[1]}:{stage}:{day.isoformat()}"
                notes = [s for s in rows if s != row and re.search(subject, s)
                         and re.search(r"허가\s*대상|예외|제외|유예|적용\s*범위|승인\s*조건", s)]
                item = _event(key, published.date(), source, url, title, row, notes[:2],
                              timeline + [f"{day.year}년 {day.month}월 {day.day}일: 보도상 수출{action[1]} {action[2]} · 공고 대조 전"],
                              "중국 상무부 공고의 시행일·허가 예외와 실제 수출·공급 변화를 확인합니다.", reported=True)
                item.update(published_kst=published.isoformat(), published_precision="time")
                return item
        # A possible countermeasure is analysis only. Require an attributed
        # scenario plus a separate concrete supply consequence for that product.
        for topic, subject in _SUBJECTS:
            if not re.search(subject, title):
                continue
            scenario = next((s for s in rows if _matches(s, _CHINA, subject)
                             and re.search(_POLICY_RISK, s)
                             and re.search(r"전망했|분석했|내다봤|경고했|지적했|보도했|진단했", s)
                             and re.search(r"가능성|수\s*있|카드|우려", s)
                             and not re.search(r"않|무관|과거|앞서|반박", s)), "")
            if not scenario:
                continue
            impact = next((s for s in rows if s != scenario and re.search(subject, s)
                           and re.search(r"납기|인도\s*지연|공급\s*(?:부족|차질|지연)|조달\s*(?:비용|차질)|"
                                         r"대체.{0,10}(?:생산|공급|인증)|생산\s*차질|공급량|점유율", s)
                           and re.search(r"\d+(?:[.]\d+)?\s*(?:%|개월|주|배|분의|일)|지연|차질|부족", s)
                           and not re.search(r"예전에|해소|무관|종목|추천|수혜주", s)), "")
            if not impact:
                continue
            key = "cn-risk:" + topic + (":delay" if re.search(r"납기|지연|차질", impact) else ":exposure")
            if topic == "optics" and re.search(r"카운터포인트|미국의소리|3분의\s*2", body):
                key = milestones.MODULE_RISK
            item = _event(key, published.date(), source, url, title, scenario, ["공급망 영향: " + impact],
                          timeline + ["가능성에 대한 분석입니다. 별도 수출금지 결정이나 시행일을 뜻하지 않습니다."],
                          "상무부의 품목별 공고·허가 기준과 실제 조달 비용·납기 변화를 확인합니다.", reported=True)
            item["supply_analysis"] = True
            break
        else:
            return
    item.update(published_kst=published.isoformat(), published_precision="time")
    return item


def _candidates(feed, raw):
    source, host = FEEDS[feed]
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        if host != "www.yna.co.kr":
            raise
        # Bare ampersands occur in YNA's embedded-video attributes. Leave article
        # links, titles, CDATA and all other parse errors to the XML parser.
        raw = re.sub(r'(<media:content\s+url=")(https://www\.youtube\.com/[^"]+)(")',
                     lambda m: m[1] + re.sub(r"&(?=[\w-]+=)", "&amp;", m[2]) + m[3], raw)
        root = ET.fromstring(raw)
    for row in root.iter("item"):
        title = _plain(row.findtext("title") or "")
        url = (row.findtext("link") or "").strip()
        if not url.startswith(("https://" + host + "/", "http://" + host + "/")):
            continue
        if research.candidate(title):
            address = urlsplit(url)
            yield address._replace(scheme="https", fragment="", query="" if feed in research.FEEDS else address.query).geturl(), (source, title)
            continue
        if feed in research.FEEDS:
            continue
        if not _supply_headline(title):
            if not any(_matches(title, country, subject) for country, subject, *_ in TOPICS.values()):
                continue
            if not (re.search(r"관세|쿼터|통제|승인|허가|수출|선적|공급망|다변화|조달|규제|금지|제한|232조|시행|통관|수입|불허|철회|면제|유예|연기", title)
                    or impact_candidate(title)):
                continue
        address = urlsplit(url)
        if host == "www.donga.com":
            # Keep the same date, article ID and revision; the standard page can return a recommendation rail.
            path = re.fullmatch(r"/news/(?:[A-Za-z]+/)?article/all/(\d{8}/\d+/\d+)/?", address.path)
            if not path:
                continue
            address = address._replace(path="/news/amp/all/" + path[1], query="")
        yield address._replace(scheme="https", fragment="").geturl(), (source, title)


def _followup(url, source, title, body, published, now):
    if not dt.timedelta(0) <= now - published <= dt.timedelta(hours=48):
        return
    for topic, (country, subject, steps, check) in TOPICS.items():
        if not _matches(title, country, subject):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", body[:1400]):
            if not (28 <= len(sentence) <= 210 and sentence.endswith("다.") and _matches(sentence, country, subject)):
                continue
            if re.search(r"예정|전망|관측|예상|검토|가능성|미확인|부인|않았|아니|없었|주장|지난해|작년|기자|https?://|[<>]", sentence):
                continue
            if topic == "cn-gallium" and not re.search(r"미국|미국행|대미|對美", sentence):
                continue
            if topic in {"cn-optical-module", "us-uas"}:
                if re.search(r"추진|방침|계획|추정|과거|당시|앞서|했지만|했으나|철회하라|사실무근|오보|반박", sentence):
                    continue
                if topic == "cn-optical-module" and not re.search(
                        r"(?:중국(?:\s*(?:정부|상무부))?|中\s*상무부)(?:이|가|은|는).{0,65}"
                        r"(?:광|光)\s*(?:트랜시버|송수신기)(?:\s*완제품)?(?:의|에\s*대한)?\s*수출", sentence):
                    continue
                if topic == "us-uas" and not re.search(r"드론|무인항공기|무인기|UAS|영상감시", sentence):
                    continue
            if topic == "us-ess" and not re.search(r"232조|국가안보|안보 조사", sentence):
                continue
            if topic == "eu-parts" and not re.search(r"조달|의존|다변화|공급망", sentence):
                continue
            if topic == "us-robot" and not re.search(r"중국|中|국방부|국방수권법", sentence):
                continue
            if topic in {"cn-inp", "us-defence-magnets", "us-dc", "us-grid"}:
                if not milestones.followup_matches(topic, sentence):
                    continue
            for name, change in steps:
                if re.search(change, sentence):
                    item = _event(f"{topic}:{name}", published.date(), source, url, title, sentence,
                                  ["언론 보도 기준입니다. 공식 원문과 구체적인 적용 범위는 별도 확인이 필요합니다."],
                                  [f"{published.year}년 {published.month}월 {published.day}일 {published:%H:%M} KST 보도 · 시행일과 구분"],
                                  check + "입니다.", reported=True)
                    item.update(published_kst=published.isoformat(), published_precision="time")
                    return item
    return _supply_update(url, source, title, body, published)


def _read_section(fetch):
    page = fetch(congress.RULES_PAGE_URL, timeout=8)
    pdf = congress._rules_pdf_url(page)
    congress._extract_h11244_ugv_section(congress._fetch_rules_pdf(pdf))
    return _plain(page)


def _status(spec, raw, now):
    status = congress.parse_bill_status(raw, spec, now)
    expected = "Connected Vehicle Security" if spec == CAR_STATUS else "National Defense Authorization"
    if expected not in status["title"]:
        raise ValueError("bill title mismatch")
    return status["action"]


def collect(now, fetch, already_seen, *, feeds=FEEDS, failure=None):
    """Refresh documents in parallel. A broken publisher must not discard other policies."""
    if now.tzinfo is None:
        raise ValueError("timezone required")
    today = now.astimezone(KST).date()
    us_day = now.astimezone(ET_US).date()
    docs, news, actions, candidates = {}, {}, {}, {}
    feeds_read = 0
    articles_read = 0
    matched = 0
    pending = milestones.sources(today, us_day, already_seen)
    recovery = transformer.recovery(now)
    pending.update(recovery)
    if research.recovery_due(now, lambda key: already_seen(impact_fact_key(key))):
        pending.update((*research.MIRRORS, research.INTERVIEW, china.OFFICIAL_URL))
    def due(day, key):
        return 0 <= (today - dt.date(2026, 12, day)).days <= 14 and not already_seen("supply:" + key)

    if due(8, "gallium:us-license-2026-11"):
        pending.update((MOFCOM, GALLIUM))
    if due(9, "eu:diversify-proposal-2026"):
        pending.update((EU, EU_NEWS))
    if due(10, "hr8730:received-senate"):
        pending.update((CAR, CAR_NEWS))
    if due(14, "hr11244:rule-1699-reported"):
        pending.update((congress.RULES_PAGE_URL, china.OFFICIAL_URL, AMR_NEWS, ROBOT_NEWS))
    if us_day < dt.date(2026, 12, 16) and due(11, "bis:2026-25552:inspection"):
        pending.update((ESS, ESS_NEWS))
    if us_day >= dt.date(2026, 12, 16) and due(16, "bis:2026-25552:published"):
        pending.update((ESS_FINAL, ESS_NEWS))
    bills = {spec.url: spec for spec in (CAR_STATUS, ROBOT_STATUS)}
    if dt.date(2026, 12, 10) <= today <= dt.date(2027, 1, 20):
        pending.update(bills)
    articles = {GALLIUM, EU_NEWS, AMR_NEWS, ROBOT_NEWS, CAR_NEWS, ESS_NEWS} | milestones.ARTICLES
    articles.update((*research.MIRRORS, research.INTERVIEW))
    articles.update(recovery)

    def read(url):
        if url in (EU, ESS, milestones.GRID_PDF):
            return _pdf(url)
        if url == congress.RULES_PAGE_URL:
            return _read_section(fetch)
        if url == EU_NEWS:
            try:
                raw = fetch(url, timeout=9)
            except (TimeoutError, OSError):
                raw = fetch(url.replace("://koreaittimes.com", "://www.koreaittimes.com"), timeout=7)
        else:
            raw = fetch(url, timeout=7)
        if url in (china.OFFICIAL_URL, milestones.UAS_REGISTER) or url in milestones.REGISTER:
            return raw
        if url in bills:
            return _status(bills[url], raw, now)
        if url in feeds:
            return dict(_candidates(url, raw))
        if url in candidates:
            return _article(raw, url, now, candidates[url][1])
        if url in articles:
            return _article(raw, url, now)
        return _plain(raw)

    def error(url, issue):
        print(f"supply_policy_check_failed host={urlsplit(url).hostname} reason={issue}")
        if failure and url in pending - articles:
            failure(url, issue)

    with ThreadPoolExecutor(max_workers=10) as pool:
        tasks = {pool.submit(read, url): url for url in sorted(pending | set(feeds))}
        for task in as_completed(tasks):
            url = tasks[task]
            try:
                data = task.result()
                if url in feeds:
                    feeds_read += 1
                    candidates.update(data)
                elif url in articles:
                    news[url] = data
                elif url in bills:
                    actions[url] = data
                else:
                    docs[url] = data
            except Exception as exc:
                error(url, type(exc).__name__)
        output = {}
        def add(item):
            if item and not already_seen(item["supply_event"]):
                output.setdefault(item["supply_event"], item)

        published = set()
        if milestones.UAS_REGISTER in docs:
            try:
                notice = milestones.uas_publication(_event, docs[milestones.UAS_REGISTER], us_day)
                if notice:
                    published.add(milestones.UAS_ORDER)
                    add(notice)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                error(milestones.UAS_REGISTER, type(exc).__name__)
        for url, rin in milestones.REGISTER.items():
            if url not in docs:
                continue
            try:
                for item in milestones.register_events(_event, rin, docs[url], us_day):
                    published.add(rin)
                    add(item)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                error(url, type(exc).__name__)
        for url, build in milestones.CHECKS:
            if url not in pending:
                continue
            if url == milestones.UAS_NOTICE and milestones.UAS_ORDER in published:
                continue
            if ((url == milestones.DOE and milestones.GRID_RIN in published)
                    or (url == milestones.OIRA and milestones.AI_RIN in published)):
                continue
            try:
                add(build(_event, docs, news))
            except (ValueError, KeyError, TypeError) as exc:
                error(url, type(exc).__name__)

        for url, make in (
            (GALLIUM, lambda: _gallium(docs, news)),
            (EU, lambda: _diversify(docs, news)),
            (CAR, lambda: _vehicles(docs, news, actions.get(CAR_STATUS.url))),
            (congress.RULES_PAGE_URL, lambda: _robots(docs, news, actions.get(ROBOT_STATUS.url))),
            (ESS_FINAL if ESS_FINAL in pending else ESS, lambda: _batteries(docs, news, now)),
        ):
            try:
                item = make()
                if url in docs and not item and url not in (CAR, congress.RULES_PAGE_URL):
                    error(url, "document-markers-changed")
                if url == GALLIUM and url in news and not item:
                    print("supply_policy_check_failed host=www.asiaone.com reason=article-markers-changed")
                add(item)
            except (ValueError, TypeError, KeyError) as exc:
                error(url, type(exc).__name__)
        # Bound detail fetches; never use the headline alone as a fallback.
        selected = [url for url in candidates if url not in articles or
                    (urlsplit(url).hostname == "www.donga.com" and url not in news)]
        selected.sort(key=lambda url: not (_supply_headline(candidates[url][1])
                                            or research.candidate(candidates[url][1])
                                            or milestones.priority(candidates[url][1])))
        selected = selected[:10]
        reviews = [(url, "조선일보", news[url]) for url in research.MIRRORS if url in news]
        for url, source in recovery.items():
            if url in news:
                title, body, stamp = news[url]
                item = transformer.extract(_event, url, source, title, body, stamp, now, already_seen)
                if item:
                    add(_set_impact_facts(item, item["supply_impact_facts"]))
        review_needed = (milestones.BVLOS_RIN not in published
                         and not already_seen("supply:" + milestones.BVLOS_KEY))
        for url, task in [(url, pool.submit(read, url)) for url in selected]:
            try:
                title, body, stamp = task.result()
                articles_read += 1
                source = candidates[url][0]
                if (review_needed and re.search(r"비가시권|BVLOS", title) and re.search(_DRONE, title)
                        and dt.timedelta(0) <= now - stamp <= dt.timedelta(hours=48)
                        and re.search(r"OIRA|정보규제국", body) and not re.search(_NOT_NEW, title + body)):
                    try:
                        if milestones.BVLOS_REVIEW not in docs:
                            docs[milestones.BVLOS_REVIEW] = _plain(fetch(milestones.BVLOS_REVIEW, timeout=8))
                        completed = milestones.bvlos_review(_event, docs[milestones.BVLOS_REVIEW],
                                                           (url, source, body, stamp), us_day)
                        if completed:
                            add(completed)
                            matched += 1
                            review_needed = False
                            continue
                    except (OSError, ValueError, TypeError, KeyError) as exc:
                        error(milestones.BVLOS_REVIEW, type(exc).__name__)
                if research.candidate(title):
                    reviews.append((url, source, (title, body, stamp)))
                if urlsplit(url).hostname == "www.chosun.com":
                    continue  # This feed is scoped to supplier exposure, not general headlines.
                item = transformer.extract(_event, url, source, title, body, stamp, now, already_seen)
                if item:
                    item = _set_impact_facts(item, item["supply_impact_facts"])
                elif transformer.candidate(title):
                    # Do not reintroduce a delivered exposure scenario through
                    # the older generic risk key. Actual dated actions still pass.
                    item = _followup(url, source, title, body, stamp, now)
                    if item and item.get("supply_analysis"):
                        item = None
                else:
                    item = _followup(url, source, title, body, stamp, now)
                if not item:
                    item = supply_impact(url, source, title, body, stamp, now, already_seen)
                if item:
                    matched += 1
                add(item)
            except Exception as exc:
                error(url, type(exc).__name__)
        for url, source, article in reviews:
            facts = {k: v for k, v in research.verified_facts(url, article, now).items()
                     if not already_seen(impact_fact_key(k))}
            if not facts:
                continue
            if not docs.get(china.OFFICIAL_URL):
                try:
                    docs[china.OFFICIAL_URL] = fetch(china.OFFICIAL_URL, timeout=7)
                except Exception as exc:
                    error(china.OFFICIAL_URL, type(exc).__name__)
                    break
            item = research.research_item(_event, url, source, article, facts,
                                          docs[china.OFFICIAL_URL] or "", news.get(research.INTERVIEW))
            if item:
                add(_set_impact_facts(item, facts))
            else:
                error(china.OFFICIAL_URL, "robot-research-scope-unconfirmed")
        output = merge_impact_reports(output)
    print(f"supply_policy_rss feeds_ok={feeds_read}/{len(feeds)} candidates={len(candidates)} "
          f"verified={articles_read}/{len(selected)} matched={matched}")
    print(f"supply_policy verified_articles={len(news)} feed_candidates={len(candidates)} unseen={len(output)}")
    return sorted(output.values(), key=lambda item: (item["published_kst"], item["supply_event"]), reverse=True)
