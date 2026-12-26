"""Primary-source gates for US compute, defence magnets, optical inputs and grid equipment."""
from __future__ import annotations

import datetime as dt
import json
import re
from urllib.parse import urlencode


DONGA = "https://n.news.naver.com/mnews/article/020/0003771573?ntype=RANKING&rc=N&sid=104"
DONGA_ORIGINAL = "https://www.donga.com/news/amp/all/20261222/135245020/2"
YAHOO = "https://finance.yahoo.com/markets/stocks/articles/pentagons-ban-chinese-rare-earth-225002407.html?guccounter=1"
OPTICS = "https://www.datatooza.com/article/202612231429204066afd33d0cda_80"
INDIUM = "https://www.newsis.com/view/NISX20261209_0003902015"
GRID_ORDER = "https://www.whitehouse.gov/presidential-actions/2026/08/declaring-a-national-emergency-to-secure-the-united-states-bulk-power-system/"
OIRA = "https://www.reginfo.gov/public/do/eoDetails?rrid=1635914"
DFARS = "https://www.acquisition.gov/dfars/252.225-7052-restriction-acquisition-certain-magnets-tantalum-and-tungsten."
DOE = "https://www.energy.gov/articles/energy-department-implements-president-trumps-executive-order-protect-americas-electric"
GRID_PDF = "https://www.energy.gov/sites/default/files/2026-12/Securing_the_US_Bulk-Power_System.pdf"
MOFCOM = "https://www.mofcom.gov.cn/zcfb/zc/art/2025/art_a1e7086f811049659048e96867fc6af0.html"
ARTICLES = {DONGA, DONGA_ORIGINAL, YAHOO, OPTICS, INDIUM}
AI_RIN = "0694-AK63"
GRID_RIN = "1901-AB79"
AI_REVIEW = "bis:0694-AK63:review"
MAGNETS = "dfars:252.225-7052:magnets:2027-01-01"
INP = "cn-inp:us-chip-bills:optics-sourcing"
GRID_PROPOSAL = "doe:1901-AB79:proposal"


def register_url(rin):
    fields = ["title", "type", "document_number", "html_url", "publication_date", "agencies",
              "regulation_id_numbers", "effective_on", "comments_close_on", "abstract"]
    return "https://www.federalregister.gov/api/v1/documents.json?" + urlencode({
        "conditions[regulation_id_number]": rin, "order": "newest", "per_page": 5, "fields[]": fields,
    }, doseq=True)


REGISTER = {register_url(rin): rin for rin in (AI_RIN, GRID_RIN)}


def sources(today, us_day, seen):
    # The one-time reports expire; the two rule dockets continue independently.
    if today < dt.date(2026, 12, 22):
        return set()
    urls = set(REGISTER)
    if today <= dt.date(2026, 12, 30) and not seen("supply:" + AI_REVIEW):
        urls.update((OIRA, DONGA, DONGA_ORIGINAL))
    if us_day < dt.date(2027, 1, 1) and not seen("supply:" + MAGNETS):
        urls.update((DFARS, YAHOO))
    if dt.date(2026, 12, 23) <= today <= dt.date(2026, 12, 30) and not seen("supply:" + INP):
        urls.update((OPTICS, INDIUM, MOFCOM))
    if dt.date(2026, 12, 23) <= us_day < dt.date(2026, 12, 29) and not seen("supply:" + GRID_PROPOSAL):
        urls.update((DOE, GRID_ORDER, GRID_PDF))
    return urls


def require(text, *terms):
    if not all(term.casefold() in text.casefold() for term in terms):
        raise ValueError("document-markers-changed")


def article(news, url, day, *terms):
    title, body, stamp = news[url]
    if stamp.date() != dt.date(2026, 12, day):
        raise ValueError("article-date-changed")
    require(body, *terms)
    return title, body, stamp


def cloud(event, docs, news):
    require(docs[OIRA], "Pending EO 12866 Regulatory Review", "RIN: " + AI_RIN,
            "Received Date: 12/16/2026", "Restricting Foreign Country of Concern Access to U.S. Data Centers",
            "DOC / BIS", "Stage: Interim Final Rule")
    details = ["쟁점: 칩을 수출하지 않고 해외 고객에게 미국 서버의 AI 연산 능력을 빌려주는 경우입니다."]
    timeline = ["2026년 12월 16일: 미국 OIRA 접수 · 잠정최종규칙안 심사 중"]
    # The OIRA record does not name China. Never consume the story on a
    # portal timeout without validating that part against the publisher.
    for url in (DONGA, DONGA_ORIGINAL):
        try:
            title, body, _ = article(news, url, 22, "중국 기업", "미국 내 데이터센터", "원격",
                                     "클라우드", "제3국", "심사", "Restricting Foreign Country of Concern Access")
            require(title, "원격", "클라우드")
        except (KeyError, ValueError):
            continue
        if not re.search(r"사실무근|오보|정정보도|규제안을 철회", body):
            break
    else:
        raise ValueError("cloud-report-not-verified")
    details.append("보도: 동아일보는 중국 기업을 지목했지만 미국 심사 기록은 특정 국가를 명시하지 않았습니다.")
    details.append("구분: 11월 제3국 데이터센터 규제와 달라 기존 기준을 그대로 적용할 수 없습니다.")
    timeline.append("12월 22일: 동아일보 보도 · 적용 고객·연산 기준·예외·발효일은 아직 미확인")
    return event(AI_REVIEW, dt.date(2026, 12, 16), "미 백악관 OIRA", OIRA,
                 "미국, AI 서버 원격 이용 제한안 심사",
                 "미 상무부가 우려국의 미국 내 데이터센터 접근을 제한하는 안을 제출했습니다. 아직 심사 중이며 클라우드 이용이 금지된 것은 아닙니다.",
                 details, timeline, "0694-AK63 관보 원문에서 클라우드 사업자의 고객 확인 의무와 허가·시행 조건을 확인합니다.",
                 links=[("동아일보", url)])


def magnets(event, docs, news):
    require(docs[DFARS], "252.225-7052", "North Korea", "China", "Russian Federation", "Iran",
            "Effective through December 31, 2026, the Contractor shall not deliver under this contract any covered material melted or produced",
            "Effective January 1, 2027, the Contractor shall not deliver under this contract any covered material mined, refined, separated, melted, or produced",
            "end item, manufactured in any covered country, that contains a covered material",
            "cobalt and samarium ore or feedstock, including recycled material",
            "mining of neodymium, iron, and boron through production of finished magnets",
            "50 percent or more covered material by weight effective January 1, 2027",
            "electronic device, unless otherwise specified", "milling of the recycled material and sintering",
            "nonavailability determination")
    links = []
    if YAHOO in news:
        title, _, _ = article(news, YAHOO, 22, "Pentagon", "NdFeB", "SmCo", "China", "Jan. 1")
        require(title, "Magnets")
        links.append(("관련 보도", YAHOO))
    item = event(MAGNETS, dt.date(2026, 12, 22), "미 국방조달규정 252.225-7052", DFARS,
                 "미 국방부, 2027년 1월부터 희토류 자석 원료 채굴국까지 확인",
                 "미 국방부 납품 제한이 중국·러시아·이란·북한에서 채굴·정제·분리한 원료까지 확대됩니다. 민간 사용을 전면 금지하는 조치는 아닙니다.",
                 ["대상: 해당 조항이 적용되는 계약의 네오디뮴철붕소(NdFeB)·사마륨코발트(SmCo) 자석과 대상국에서 제조한 해당 소재 포함 완제품입니다.",
                  "예외: 계약에 별도 지정이 없는 전자기기, 미국에서 분쇄·소결한 재활용 NdFeB, 조달 불가 공식 판정 등입니다.",
                  "조건: 대상 소재가 중량의 50% 이상이면 기성품 예외를 적용받지 못합니다."],
                 ["2026년 12월 31일: 미국 현행 용융·생산 단계 기준 마지막 날",
                  "2027년 1월 1일: 채굴·정제·분리까지 확대 · SmCo는 재활용 원료도 추적"],
                 "방산업체의 원산지 증빙, 대체 조달 계약과 예외 판정입니다.", links=links)
    item["supply_date_label"] = "관련 보도일(KST)" if links else "시행 전 감시 기준일"
    return item


def optics(event, docs, news):
    require(docs[MOFCOM], "2025年第10号", "2025年2月4日", "3C004.a", "磷化铟", "申请许可", "自发布之日起正式实施")
    title, body, stamp = article(news, OPTICS, 23, "미국 의회", "3대 칩 통제법", "광트랜시버", "인듐 인화물(InP)",
                                 "수출통제 강화 가능성", "오이솔루션", "북미", "공급 이력")
    require(title, "광트랜시버")
    _, metal, _ = article(news, INDIUM, 9, "고려아연", "온산제련소", "99.999% 이상", "연간 약 150톤, 세계 수요의 약 11%", "인듐")
    if re.search(r"사실무근|정정보도|오보|가능성을 부인", body + metal):
        raise ValueError("contested-report")
    item = event(INP, stamp.date(), "데이터투자", OPTICS,
                 "중국의 인화인듐 통제 강화 가능성…광트랜시버 납기 변수",
                 "중국은 이미 인화인듐(InP) 수출에 허가를 요구합니다. 미 의회의 대중 반도체 법안 처리 이후 추가 통제 가능성이 거론됐지만 새 금수 조치는 확인되지 않았습니다.",
                 ["영향: InP 소자 조달이 늦어지면 서버·GPU를 잇는 광트랜시버 납기와 데이터센터 증설 일정에 부담이 될 수 있습니다.",
                  "뉴시스: 고려아연 온산제련소의 순도 99.999% 이상 인듐 생산은 연간 약 150톤으로 세계 수요의 약 11%입니다. InP 기판 점유율이 아닙니다.",
                  "데이터투자: 오이솔루션은 북미 통신장비 공급 이력이 있습니다. 신규 AI용 수주나 국내 업체 수혜가 확정된 것은 아닙니다."],
                 ["2025년 2월 4일: 중국 공고 제10호 시행 · InP(3C004.a) 수출허가 대상",
                  "2026년 12월 9일: 인듐 공급 보도 → 12월 23일 추가 통제 가능성 보도 · 새 시행일 없음"],
                 "중국 상무부의 추가 공고, 실제 허가 지연과 고객 인증·발주를 확인합니다.",
                 links=[("중국 상무부", MOFCOM), ("뉴시스", INDIUM)], reported=True)
    item.update(supply_analysis=True, published_precision="time", published_kst=stamp.isoformat())
    return item


def grid(event, docs, news):
    require(docs[GRID_ORDER], "August 26, 2026", "acquisition, importation, transfer, or installation",
            "Covered Foreign Entity", "arms embargo or sanctions regime", "22 C.F.R. 126.1", "undue risk",
            "69,000 volts", "does not include facilities used in the local distribution", "capacitors",
            "substation transformers", "grid-connected inverters", "battery energy storage systems",
            "high voltage circuit breakers", "generation turbines", "software, firmware")
    require(docs[DOE], "December 23, 2026", "Notice of Proposed Rulemaking", "transactions initiated after August 26, 2026",
            "does not prohibit the purchase or use of any specific equipment", "removal or replacement of existing equipment",
            "60 days after publication in the Federal Register")
    require(docs[GRID_PDF], "intended for publication on December 29, 2026", "DOE-HQ-2026-1123", "RIN " + GRID_RIN,
            "Notice of proposed rulemaking", "authorize it by license subject to mitigation",
            "60 DAYS AFTER DATE OF PUBLICATION", "January 27, 2027, at 2:00 PM EST")
    return event(GRID_PROPOSAL, dt.date(2026, 12, 23), "미 에너지부", DOE,
                 "미 에너지부, 외국산 전력망 장비 거래 심사안 공개",
                 "미 에너지부는 안보 위험이 있는 거래를 금지하거나 조건부로 허가하는 절차를 제안했습니다. 중국·러시아 등 특정국 제품의 일괄 수입 금지는 아닙니다.",
                 ["조건: 미국의 무기금수·제재 기준 등에 해당하는 외국 주체와 연계되고 안보 위험이 인정된 거래입니다. 허가에는 위험 완화 조건을 붙일 수 있습니다.",
                  "범위: 69kV 이상 송전선 등을 포함한 대형 전력망의 변압기·차단기·인버터·BESS·터빈·커패시터 및 제어용 소프트웨어 등입니다. 지역 배전은 제외됩니다.",
                  "영향: 기존 설비를 즉시 교체하라는 안은 아닙니다. 국내 업체 수주도 확정되지 않았습니다."],
                 ["2026년 8월 26일: 미국 행정명령 · 그 이후 시작한 취득·수입·이전·설치 거래 대상",
                  "12월 23일: 규칙안 공개 → 12월 29일 관보 게재 예정 · 실제 게재 후 60일간 의견수렴",
                  "2027년 1월 27일: 14:00 미 동부 공개회의 예정(한국 1월 28일 04:00) · 최종 발효일 미정"],
                 "DOE의 대상 기업·부품 판정, 조건부 허가와 미국 전력사의 실제 발주입니다.",
                 links=[("행정명령", GRID_ORDER), ("규칙안 PDF", GRID_PDF)])


CHECKS = ((OIRA, cloud), (DFARS, magnets), (OPTICS, optics), (DOE, grid))

FOLLOWUP_CONTEXT = {
    "cn-inp": (r"중국|中", r"인화인듐|인듐\s*인화물|인듐인|\bInP\b", r"수출"),
    "us-defence-magnets": (r"국방부|펜타곤|DFARS", r"납품|조달|방산", r"중국|러시아|중국산|대상국"),
    "us-dc": (r"미국?\s*(?:내|본토)", r"중국|우려국", r"원격|클라우드"),
    "us-grid": (r"(?:에너지부|DOE)(?:가|는|에서)", r"외국산|중국산|러시아산|해외 공급", r"전력망|변압기|송전|계통"),
}


def priority(title):
    return re.search(r"인화인듐|인듐\s*인화물|광\s*트랜시버|희토류\s*자석|영구자석|원격\s*접근|클라우드|전력망|변압기", title)


def followup_matches(topic, sentence):
    if re.search(r"추진|방침|계획|추정|검토|철회하라|요구|과거|당시|앞서|했지만|했으나|보류|부인|해명|사실무근|오보|전했다는", sentence):
        return False
    return all(re.search(pattern, sentence) for pattern in FOLLOWUP_CONTEXT[topic])


def register_events(event, rin, raw, us_day):
    """Report dated milestones, not a second synopsis of a press release or a future listing."""
    data = json.loads(raw)
    if data.get("count") == 0:
        return
    cloud_rule = rin == AI_RIN
    agency = "Commerce Department" if cloud_rule else "Energy Department"
    subject = "미국, 우려국의 자국 데이터센터 접근 제한" if cloud_rule else "미국, 외국산 전력망 장비 거래 심사"
    for row in data["results"]:
        day = dt.date.fromisoformat(row["publication_date"])
        if day < dt.date(2026, 12, 23) or not 0 <= (us_day - day).days <= 14:
            continue
        if rin not in row["regulation_id_numbers"] or not any(a.get("name") == agency for a in row["agencies"]):
            continue
        number, link = row["document_number"], row["html_url"]
        if not (re.fullmatch(r"\d{4}-\d{5}", number)
                and re.fullmatch(rf"https://www\.federalregister\.gov/documents/{day:%Y/%m/%d}/{number}/[\w-]+", link)):
            continue
        text = row["title"] + " " + (row.get("abstract") or "")
        if not re.search(r"data centers?" if cloud_rule else r"bulk[- ]power system", text, re.I):
            continue
        if cloud_rule and not re.search(r"foreign countr(?:y|ies) of concern", text, re.I):
            continue
        if re.search(r"withdraw|correction|rescission|repeal|delay|extension|postpon", text, re.I):
            continue
        if row["type"] not in {"Proposed Rule", "Rule"}:
            continue
        proposed = row["type"] == "Proposed Rule"
        field = "comments_close_on" if proposed else "effective_on"
        if not row.get(field):
            continue
        milestone = dt.date.fromisoformat(row[field])
        if milestone < day:
            continue
        phase = "의견 마감" if proposed else "발효"
        stage = "규칙안" if proposed else "규칙"
        when = f"{milestone.year}년 {milestone.month}월 {milestone.day}일"
        if proposed:
            core = f"규칙안이 연방관보에 게재돼 의견 제출 기한이 {when}로 확인됐습니다. 최종 규정 시행일이 아닙니다."
        else:
            core = f"연방관보에 규칙이 게재됐습니다. 문서상 발효일은 {when}이며, 개별 의무의 준수일과는 다를 수 있습니다."
        details = ("칩의 물리적 수출과 구분해 미국 내 연산 서비스의 이용자·허가 조건을 확인할 사안입니다."
                   if cloud_rule else "장비의 원산지만으로 거래 금지를 단정할 수 없습니다. 대상 거래와 공급자별 판정을 구분해야 합니다.")
        yield event(f"register:{rin}:{field}:{milestone}", day, "미 연방관보 " + number, link,
                    f"{subject} {stage} · {when} {phase}", core, [details],
                    [f"{day.year}년 {day.month}월 {day.day}일: 미국 관보 게재 → {when} {phase}"],
                    f"규제번호 {rin}의 적용 기준·예외와 후속 일정 변경을 확인합니다.")
