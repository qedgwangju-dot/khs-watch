from __future__ import annotations

import html
import re
from typing import Any

import requests
from bs4 import BeautifulSoup

try:
    from alert_timeline_dates import extract_original_dates, korean_date as original_korean_date, parse_timestamp, verified_age_days
except ModuleNotFoundError:
    from scripts.alert_timeline_dates import extract_original_dates, korean_date as original_korean_date, parse_timestamp, verified_age_days

try:
    import korea_energy_mix_watch as watch
except ModuleNotFoundError:
    from scripts import korea_energy_mix_watch as watch


try:
    import korea_energy_mix_solar as solar
    import korea_energy_mix_visual as visual
except ModuleNotFoundError:
    from scripts import korea_energy_mix_solar as solar
    from scripts import korea_energy_mix_visual as visual

_ORIGINAL_RENDER = watch.render
_ORIGINAL_COLLECT = watch.collect
_ORIGINAL_SELECT_NOTIFY = watch.select_notify_rows
_ORIGINAL_TOPIC_MATCH = watch.topic_match
_ORIGINAL_EVENT_LEVEL = watch.event_level
# 정책 상태 기반 중복 방지: 기사 발행일은 새 이벤트의 근거가 아니다.
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.6",
}



# Presidential conditional nuclear expansion is a policy-direction signal,
# not a renewed consultation announcement or an approved new reactor project.
PRESIDENT_NUCLEAR_REVIEW_KEY = "12th-plan|nuclear-presidential-review|conditional-expansion"
_PRESIDENT_SOURCE_ERRORS: list[str] | None = None
_PRESIDENT_REFERENCE_DATE = "2026-11-29"
_PRESIDENT_REFERENCES = (
    ("이데일리", "https://www.edaily.co.kr/News/Read?mediaCodeNo=257&newsId=01977846645650640",
     "이 대통령, 추가 원전 가능성 열어둬…여력 있다면 검토", "Sun, 29 Nov 2026 08:52:15 GMT"),
    ("머니투데이", "https://www.mt.co.kr/politics/2026/11/29/2026112919553945537",
     "이 대통령, 원전 여력 있다면 추가 검토…국민 의견 모아봐야", "Sun, 29 Nov 2026 10:57:00 GMT"),
)
_PRESIDENT_NUCLEAR_SEARCHES = (
    {"name": "대통령 원전 정책 발언", "official": False,
     "query": '("대통령" OR "이재명" OR "李" OR "李") ("원전" OR "원자력") ("추가" OR "더 짓" OR "여력") when:7d'},
    {"name": "청와대 원전 정책 공식", "official": True,
     "query": '(site:president.go.kr OR site:korea.kr OR site:mcee.go.kr) ("원전" OR "원자력") ("추가 건설" OR "전기본" OR "공론화") when:7d'},
)



# The Dec 17 published correction is a new material state, not another
# newspaper headline for the old government-draft or deliberation keys.
PLAN_JAN_KEY = "12th-plan|schedule|government-draft-target|2027-01-early-mid"
PLAN_NUCLEAR_KEY = "12th-plan|nuclear-recommendation|20261217"
PLAN_COAL_KEY = "12th-plan|coal-transition-roadmap|20261216"
PLAN_RECOVERY_DAYS = 30
PLAN_SOURCES = {
    "schedule": (
        ("기후에너지환경부 공식 브리핑", "https://www.korea.kr/briefing/policyBriefingView.do?newsId=156794438", "2026-12-17", True),
        ("연합뉴스", "https://www.yna.co.kr/view/AKR20261217086900530", "2026-12-17", False),
        ("이데일리", "https://www.edaily.co.kr/News/Read?mediaCodeNo=257&newsId=03017606645679504", "2026-12-17", False),
        ("파이낸셜뉴스", "https://www.fnnews.com/news/202612271814505186", "2026-12-27", False),
    ),
    "nuclear": (
        ("기후에너지환경부", "https://m.korea.kr/briefing/pressReleaseView.do?newsId=156794223", "2026-12-17", True),
        ("기후에너지환경부 공식자료(KDI)", "https://eiec.kdi.re.kr/policy/materialView.do?num=291532", "2026-12-17", True),
        ("기후에너지환경부 공식 브리핑", "https://www.korea.kr/briefing/policyBriefingView.do?newsId=156794438", "2026-12-17", True),
    ),
    "coal": (
        ("기후에너지환경부", "https://m.korea.kr/briefing/pressReleaseView.do?newsId=156794044", "2026-12-16", True),
        ("대한민국 정책브리핑", "https://www.korea.kr/news/policyNewsView.do?newsId=148978145", "2026-12-16", True),
        ("기후에너지환경부 공식자료(KDI)", "https://eiec.kdi.re.kr/policy/materialView.do?num=291485", "2026-12-16", True),
    ),
}
def _compact_plan(s):
    import unicodedata
    return re.sub(r"\s+|,", "", unicodedata.normalize("NFKC",str(s)).lower())

def _plan_candidate(title):
    """Only current issue: distinguish an expected date from an actual draft.
    Do not alter the existing October delay key or unrelated energy sources."""
    s=_compact_plan(title)
    plan=("전기본" in s or "전력수급기본계획" in s)
    if "11차" in s and "12차" not in s:return ""
    if "석탄발전" in s and ("로드맵" in s or "60기" in s) and ("폐지" in s or "전환" in s):
        return "coal"
    if "원전" in s and ("공론화" in s or "공론위" in s) and any(x in s for x in ("권고","결과","발전량비중","원전비중")):
        # A future government-draft date has precedence over the recommendation.
        if not (plan and any(x in s for x in ("내년","연초","1월","2월","2027년")) and ("정부안" in s or "확정" in s)):
            return "nuclear"
    if plan and any(x in s for x in ("정부안","확정","1월로","2월로","연초로")):
        if re.search(r"내년|연초|연내|2027년|(?:^|[^\d])(?:1[012]|[1-9])월",s):
            # Actual publication and actual final approval remain eligible.
            if any(x in s for x in ("공개했다","공개완료","최종공고","확정했다","확정완료")) and not any(x in s for x in ("예정","전망","하겠다","할계획","할듯")):
                return ""
            return "schedule"
    return ""

def _schedule_dec17(body):
    s=_compact_plan(body)
    if not ("12차전기본" in s or "12차전력수급기본계획" in s):return False
    if not ("권고" in s and ("장관" in s or "김성환" in s) and ("정부안" in s or "정부의견" in s)):return False
    # Require the quoted early-to-mid January target and later procedures,
    # not a headline containing only "확정".
    return bool(re.search(r"1월초[·ㆍ~∼–\-]?중순",s)
        and re.search(r"공청회",s) and re.search(r"국회(?:에)?보고",s)
        and any(x in s for x in ("확정하겠다","확정하고","확정을하고","확정할","확정하겠","확정하겠다","확정하겠다며","확정하고자","확정하겠다고")))

def _nuclear_dec17(body):
    s=_compact_plan(body)
    return ("권고" in s and "2040년" in s and "319명" in s
        and bool(re.search(r"750twh이상.{0,200}?30%이상.{0,22}?50%미만",s))
        and bool(re.search(r"750twh미만.{0,200}?30%이상.{0,22}?40%미만.{0,100}?30%미만",s)))

def _coal_dec16(body):
    s=_compact_plan(body)
    return (all(x in s for x in ("석탄발전","로드맵","2040년","60기","39기","23기","16기","21기","최대9기","안보전원"))
        and bool(re.search(r"2027년.{0,22}?2032년.{0,85}?23기",s))
        and bool(re.search(r"2033년.{0,22}?2037년.{0,85}?16기",s))
        and bool(re.search(r"2038년.{0,22}?2040년.{0,85}?21기",s))
        and "대체전원" in s and "12차전력수급기본계획" in s)

def _published_day(evidence):
    dt=parse_timestamp(evidence.get("published"))
    return dt.date().isoformat() if dt else ""

def _policy_document(ref,check):
    """Fresh original retrieval; select an article container that actually
    contains the required facts, not site navigation or a list of headlines."""
    from urllib.parse import urlsplit
    publisher,url,day,official=ref
    response=requests.get(url,headers=_HEADERS,timeout=10,allow_redirects=True)
    response.raise_for_status()
    a=(urlsplit(url).hostname or "").lower().removeprefix("www.").removeprefix("m.")
    b=(urlsplit(response.url).hostname or "").lower().removeprefix("www.").removeprefix("m.")
    if a!=b or urlsplit(response.url).scheme!="https":raise ValueError("unexpected publisher redirect")
    evidence=extract_original_dates(response.text)
    soup=BeautifulSoup(response.text,"html.parser")
    # A government page often has an explicit date above a DIV body.
    actual=_published_day(evidence)
    if actual!=day:
        if actual:raise ValueError("publisher posting date mismatch")
        whole=soup.get_text(" ",strip=True)
        y,m,d=map(int,day.split("-"))
        if not re.search(fr"{y}\s*[.\-/년]\s*0?{m}\s*[.\-/월]\s*0?{d}(?!\d)",whole[:12000]):
            raise ValueError("publisher posting date not verified")
        evidence["published"]=day
        evidence["published_source"]="원문 게시일 표시"
    for node in soup.select("script,style,noscript,nav,header,footer,aside,.related,.recommend,.popular,.hot_news"):
        node.decompose()
    candidates=[]
    for sel in ("#articleBody","#article_body","#articleBodyContents","#article-view-content-div",
                "#news_body_area","#news_body","#newsBody","#newsContent","#articleView",
                ".article_view",".article-view",".article-body",".article_body",".article_txt",
                ".news_body",".view_cont",".view-content",".view_body",".article_content",
                "article","main","#contents","#content","body"):
        for node in soup.select(sel):
            body=node.get_text(" ",strip=True)
            if 100<=len(body)<=100000 and check(body):candidates.append(body)
    if not candidates:raise ValueError("required material facts not verified in original")
    return {"publisher":publisher,"url":response.url,"official":official,"day":day,
            "body":min(candidates,key=len),"evidence":evidence}

def _policy_row(kind,key,title,stage,category,docs,facts):
    from datetime import datetime
    from email.utils import format_datetime
    first=docs[0]
    pub=parse_timestamp(first["evidence"].get("published") or first["day"])
    row={"id":watch.digest(key),"title":title,"publisher":first["publisher"],"source":"직접 원문 대조",
         "official":any(d["official"] for d in docs),"url":first["url"],
         "published":format_datetime(pub),"category":category,"plan_stage":stage,"stage":9,
         "event_key":key,"_plan_policy":dict(facts,kind=kind,key=key),
         "_original_body":"\n".join(d["body"] for d in docs),"_original_url":first["url"],
         "_original_fetch_error":"","_timeline_evidence":dict(first["evidence"]),
         "evidence_publishers":list(dict.fromkeys(d["publisher"] for d in docs)),
         "evidence_count":len(docs),"_policy_links":[(d["publisher"],d["url"]) for d in docs]}
    row["members"]=[dict(row)]
    return row

def _known_plan_rows(now,seen,errors):
    """Bounded, source-verified recovery. Existing receipts and seen keys
    are not reset; the new keys represent an actual correction or omitted milestone."""
    from datetime import date
    result=[]
    checks={"schedule":_schedule_dec17,"nuclear":_nuclear_dec17,"coal":_coal_dec16}
    keys={"schedule":PLAN_JAN_KEY,"nuclear":PLAN_NUCLEAR_KEY,"coal":PLAN_COAL_KEY}
    for kind in ("schedule","nuclear","coal"):
        day="2026-12-16" if kind=="coal" else "2026-12-17"
        if not 0 <= (now.date()-date.fromisoformat(day)).days <= PLAN_RECOVERY_DAYS:continue
        if int(seen.get(keys[kind],0))>=1:continue
        docs=[];failed=[]
        for ref in PLAN_SOURCES[kind]:
            try:
                doc=_policy_document(ref,checks[kind])
                docs.append(doc)
                # The official recommendation and roadmap are complete first-party
                # policy documents. Schedule may instead use two independent reports.
                if kind!="schedule" and doc["official"]:break
                if kind=="schedule" and (any(x["official"] for x in docs) or len({x["publisher"] for x in docs})>=2):break
            except Exception as exc:failed.append(ref[0]+": "+type(exc).__name__)
        ok=bool(docs) and (any(d["official"] for d in docs) or (kind=="schedule" and len({d["publisher"] for d in docs})>=2))
        if not ok:
            errors.append("전기본 "+kind+" 공식/교차 원문 미확인: "+", ".join(failed))
            print("energy_plan_source_held=true kind="+kind)
            continue
        facts={"event_day":day}
        if kind=="schedule":
            # Obtain the linked follow-up for the historical range, not as
            # a fresh event. Require exact labels and both range endpoints.
            try:
                article=_policy_document(PLAN_SOURCES["schedule"][-1],_schedule_dec17)
                body=_compact_plan(article["body"])
                if all(x in body for x in ("657.6","694.1","847.3","885.1","4월","8월","전력소비량")):
                    facts["ranges"]=[[657.6,694.1],[847.3,885.1]]
                    facts["range_basis"]="12월27일 보도에서 확인한 4·8월 잠정 전망(최종치 아님)"
                facts["followup_verified"]=True
                if article["url"] not in {d["url"] for d in docs}:docs.append(article)
            except Exception as exc:
                # The verified Dec 17 schedule is not invalidated by an
                # inaccessible supplementary article.
                print("energy_plan_followup_unavailable="+type(exc).__name__)
            facts["target"]="2027년 1월 초·중순"
            result.append(_policy_row(kind,keys[kind],"12차 전기본 일정 정정: 1월 정부안 목표, 최종 확정 전",
                "정부안 마련 목표 (공개·확정 전)","전기본 수립 일정",docs,facts))
        elif kind=="nuclear":
            facts.update(threshold=750,high=[30,50],low=[30,40],participants=319)
            result.append(_policy_row(kind,keys[kind],"12월 17일 원전 공론화 정책권고안 제출",
                "공론화 권고안 제출 (정부 결정 전)","원전·전원믹스",docs,facts))
        else:
            facts.update(previous=39,total=60,periods=[23,16,21],reserve_max=9)
            result.append(_policy_row(kind,keys[kind],"12월 16일 석탄발전 폐지·지원 로드맵",
                "정부 로드맵 발표 (발전기별 일정 미확정)","석탄발전·전원믹스",docs,facts))
        print("energy_plan_source_verified=true kind="+kind+" sources="+str(len(docs)))
    return result

def _plan_lines(row):
    f=row["_plan_policy"]
    if f["kind"]=="jan-gas":
        lines=[
            "• 실제 발언: 2026년 12월 31일 홍의락 한국가스공사 사장 공개 글; 아시아경제 보도: 2027년 1월 1일 16:06.",
            "• 원전은 기저전원, 재생에너지는 확대, 가스발전은 빠른 출력 조절로 두 전원을 보완하자는 제안.",
            "• 원전 출력조정 제약·재생에너지 변동성과 고립계통 문제를 함께 해결하자는 취지.",
            "• 미확정: 신규 액화천연가스(LNG) 발전용량·발전비중·발주·정부안 반영 여부.",
            "• 산업 영향(조건부): 가스의 조정력 가치가 커질 수 있으나 가스 가격·발전량·계통 보상에 따라 실제 매출과 이익은 달라짐.",
            "• 다음 확인: 제12차 전기본 정부안의 LNG 설비용량·발전량·유연성 보상 및 석탄 대체전원.",
        ]
        if f.get("official_support"):lines.append("• 가스공사 12월 31일 공식자료(별도 간담회)는 재생 변동 대응 방향을 뒷받침하지만 12월 31일 공개 글 자체나 정부 결정을 입증하는 자료는 아님.")
    elif f["kind"]=="coal-workforce":
        lines=[
            "• 정정·보충: 2026년 12월 30일 기후부·고용노동부와 발전 5사, 노동부 산하 6개 기관 등이 석탄발전 노동자 고용안정 업무협약을 체결.",
            "• 신규 실행 단계: 폐지 일정 사전 안내, 발전사·협력사 고용정보 데이터베이스 구축, 공동 직무전환·재배치, 직무훈련·재취업·창업 지원 및 지역 협력체계 운영.",
            "• 기존 일정 재확인: 2027년 하동·보령·삼천포 7기 폐지, 2040년까지 60기 폐지 목표; 2027년 9월 노동자·폐지지역 지원 특별법 시행 예정.",
            "• 산업 영향: 발전소 전환 전 고용·지역 지원체계 마련; 대체 발전설비 발주·보상 규모·개별 폐지 일정의 신규 확정은 아님.",
            "• 다음 확인: 특별지구 선정, 발전기별 폐지 및 대체전원 계획, 지원 집행·실제 발주.",
        ]
    elif f["kind"]=="jan-minister":
        lines=[
            "• 원전·재생에너지 조화 방향을 12차 전기본에 반영할 계획; 신규 원전 기수·발전비중 미확정.",
            "• 2027년 GW급 해상풍력 착공 추진, 변전소 건설기간 단축·민간 역량 활용.",
            "• 2040년 석탄발전 폐지는 기존 로드맵 유지; 개별 발주·전원 인가와 구분.",
            "• 용인·호남 첨단산업 전력·용수 적기 공급 추진. 다음 확인: 정부안·풍력별 착공·전력망 발주.",
        ]
        if f.get("ev_budget_verified"):lines.append("• 전기차 재정지원 30만→43만대 (+13만, +43.3%): 2026년 12월 2일 확정 예산 재확인, 이번 신규 증액 아님.")
        if f.get("coal_annual_verified"):lines.append("• 2027년 하동·보령·삼천포 석탄 7기 폐지 일정은 12월 30일 정부 자료에서 확인된 기존 일정.")
    elif f["kind"]=="schedule":
        lines=[
            "• 정정: 12월 17일에 장관이 제시한 것은 2027년 1월 초·중순 정부안 마련 목표이며 당시 정부안이 공개된 것이 아님.",
            "• 정부안 목표일과 실제 공개일은 별개이며 후속 보도를 새 확정 사건으로 계산하지 않음.",
            "• 공청회·국회 보고·전력정책심의위원회 심의 등 후속 절차 이후 최종 확정; 2027년 2월 이후 전망은 확정 날짜가 아님.",
            "• 신규 원전 기수·석탄 대체전원·송변전설비계획은 최종 전기본 및 개별 후속 계획 확인 필요.",
        ]
        if f.get("ranges"):
            a,b=f["ranges"]
            lines.insert(2,f"• 2040년 소비량 잠정전망: 2026년 4월 {a[0]:.1f}~{a[1]:.1f} → 8월 {b[0]:.1f}~{b[1]:.1f}TWh (하단 +{b[0]-a[0]:.1f}, 상단 +{b[1]-a[1]:.1f}TWh). "+f["range_basis"]+".")
        lines.append("• 경제·산업 영향: 발전원별 투자 규모와 전력망 발주 일정의 불확실성 지속; 기존 확정 사업 취소를 의미하지 않음.")
    elif f["kind"]=="nuclear":
        lines=[
            "• 12월 17일 시민참여단 319명의 숙의 결과에 따른 정책권고안 제출.",
            "• 2040년 전력수요 750TWh 이상이면 원전 발전량 비중 30% 이상 50% 미만 권고.",
            "• 750TWh 미만이면 30% 이상 40% 미만 중심, 30% 미만도 함께 검토.",
            "• 발전량 비중은 설비용량·신규 원전 기수와 다름; 정부안과 최종 전기본에 실제 반영되는 내용 확인.",
        ]
    elif f["kind"]=="future-schedule":
        lines=["• 정부안 마련 목표: "+f["target"]+"; 실제 정부안 공개·최종 의결 전.",
               "• 원문에서 확인한 정부 발언 또는 복수 독립보도 기준; 이전 목표 대비 실제 일정 변경을 추적.",
               "• 다음 확인: 정부안 원문·공청회·국회 보고·최종 심의."]
    elif f["kind"] in ("release-draft","release-final"):
        lines=["• 원문에서 실제 "+("최종 의결·확정" if f["kind"]=="release-final" else "정부안 공개")+" 상태 확인.",
               "• 신규 원전·석탄 대체전원·전력수요·송변전 수치와 실제 발주 조건은 공식 세부표를 별도로 확인."]
    else:
        lines=[
            "• 기존 11차 전기본 2038년까지 39기 폐지 → 정부 로드맵 2040년까지 60기 상업운전 종료 목표 (+21기).",
            "• 2027~2032년 23기: 대체전원 상업운전에 맞춰 폐지.",
            "• 2033~2037년 16기: 수급에 맞춰 폐지 일정 조정, LNG·양수발전·ESS 등 전환 추진.",
            "• 2038~2040년 잔여 21기: 순차 조기폐지; 이 중 최대 9기는 2035년까지 비상 예비전원으로 지정하는 방안.",
            "• 최대 9기는 상업운전 지속 확정 또는 60기에 추가되는 물량이 아님.",
            "• 발전기별 폐지 시점·대체전원·재원·실제 설비 발주는 아직 확정 전.",
        ]
    return "\n".join(["<b>검증된 정책 변화</b>"]+ [html.escape(x) for x in lines]+
        ["<b>원문 대조</b>"]+[f'<a href="{html.escape(url,quote=True)}"><b>{html.escape(name)}</b></a>' for name,url in row["_policy_links"]])

def _actual_plan_release(body,key):
    """Future scheduled wording is not a released plan, even on government sites."""
    s=_compact_plan(body)
    if not ("12차전기본" in s or "12차전력수급기본계획" in s):return False
    if key=="12th-plan|government-draft":
        return bool(re.search(r"정부안.{0,22}?(?:공개했다|발표했다|공개하였다|발표하였다|확정했다|확정하였다)",s))
    if key=="12th-plan|final":
        return bool(re.search(r"(?:전력정책심의위원회|전력정책심의회).{0,120}?(?:심의.{0,10}?확정했다|의결했다|의결하였다|확정하였다)",s))
    return False



def _future_draft_target(body,day):
    """Only a fresh, attributable draft target, not a forecast of final approval.
    Calendar dates are normalized using the original publication day."""
    from datetime import date
    s=_compact_plan(body)
    if not ("12차전기본" in s or "12차전력수급기본계획" in s):return None
    if not any(x in s for x in ("장관","기후부","기후에너지환경부")):return None
    published=date.fromisoformat(day)
    matches=[]
    for m in re.finditer(r"(?<!\d)(?:(20\d{2})년|(내년|올해))?(1[0-2]|[1-9])월(?:(초[·ㆍ~∼\-]?중순|초순|중순|말|하순|초|[12]?\d일|3[01]일))?",s):
        y,rel,month,part=m.groups();month=int(month)
        a,b=max(0,m.start()-45),min(len(s),m.end()+60)
        segment=s[a:b]
        if not ("정부안" in segment or "정부의견" in segment):continue
        # Avoid dates in a separate retrospective sentence.
        if any(x in segment for x in ("당초","지난해","지난10월","지난4월","지난8월")) and not re.search(r"(?:장관|정부)는.{0,45}?(?:정부안|정부의견)",segment):continue
        after=s[m.end():min(len(s),m.end()+60)]
        if not re.search(r"(?:확정|공개|발표|마련|내놓)(?:하겠|할계획|할예정|을목표|하겠다고|한다는목표|하기로|할방침|겠다고|을하고|하고)",after):continue
        year=int(y) if y else published.year+(1 if rel=="내년" or (not rel and month<published.month) else 0)
        if (year,month)<(published.year,published.month) or year>published.year+1:continue
        part=(part or "").replace("·","").replace("ㆍ","").replace("~","").replace("∼","").replace("-","")
        part={"초중순":"초·중순","초순":"초","하순":"말"}.get(part,part)
        matches.append((year,month,part))
    # Conflicting target dates cannot be resolved by title ranking.
    matches=list(dict.fromkeys(matches))
    if len(matches)!=1:return None
    year,month,part=matches[0]
    if (year,month)==(2027,1) and part in ("","초","초·중순","중순") and _schedule_dec17(body):
        return PLAN_JAN_KEY,"2027년 1월 초·중순"
    label=f"{year}년 {month}월"+(" "+part if part else "")
    return f"12th-plan|schedule|government-draft-target|{year}-{month:02d}|{part or 'month'}",label

def _plan_update_source(member,now):
    """Actual publisher host, actual posting date, and actual body.
    Google News labels do not establish official evidence."""
    from urllib.parse import urlsplit
    from datetime import date
    evidence={}
    resolved,body,error=fetch_article_body(str(member.get("url","")),evidence)
    day=_published_day(evidence)
    if error or not day or len(body)<300:raise ValueError("original body/date unavailable")
    age=(now.date()-date.fromisoformat(day)).days
    if age<0 or age>max(4,watch.MAX_AGE_HOURS//24+1):raise ValueError("original date outside monitoring window")
    host=(urlsplit(resolved).hostname or "").lower()
    allowed={"korea.kr":"대한민국 정책브리핑","mcee.go.kr":"기후에너지환경부","kpx.or.kr":"전력거래소","eiec.kdi.re.kr":"KDI 공식자료",
        "fnnews.com":"파이낸셜뉴스","yna.co.kr":"연합뉴스","edaily.co.kr":"이데일리","newsis.com":"뉴시스","news1.kr":"뉴스1",
        "mk.co.kr":"매일경제","hankyung.com":"한국경제","sedaily.com":"서울경제","mt.co.kr":"머니투데이","etnews.com":"전자신문","heraldcorp.com":"헤럴드경제"}
    domain=next((d for d in allowed if host==d or host.endswith("."+d)),"")
    if urlsplit(resolved).scheme!="https" or not domain:raise ValueError("publisher not verified")
    official=domain in ("korea.kr","mcee.go.kr","kpx.or.kr","eiec.kdi.re.kr")
    return {"publisher":allowed[domain],"domain":domain,"url":resolved,"official":official,"day":day,"body":body,"evidence":evidence}

def _new_plan_rows(members,now,seen,errors):
    """Preserve future verified schedule and actual release events even after
    the historical correction is delivered. Unresolved candidates remain held."""
    groups={};tried=set()
    # Prefer already-resolved official/publisher URLs. Limit network work so
    # a batch cannot monopolize the existing 12-minute workflow.
    members=sorted(members,key=lambda m:("news.google.com" in str(m.get("url","")),not bool(m.get("official"))))
    for member in members[:12]:
        url=str(member.get("url",""))
        if not url or url in tried:continue
        tried.add(url)
        title=str(member.get("title",""))
        raw=_plan_candidate(title)
        try:
            doc=_plan_update_source(member,now);body=doc["body"]
            fact=None
            if _actual_plan_release(body,"12th-plan|final"):
                # An official actual final plan supersedes a prior forecast.
                fact=("release-final","12th-plan|final|verified-published","12차 전기본 최종 확정","최종 확정·의결","전기본 확정·의결",{})
            elif _actual_plan_release(body,"12th-plan|government-draft"):
                fact=("release-draft","12th-plan|government-draft|verified-published","12차 전기본 정부안 실제 공개","정부안 공개","전기본 정부안",{})
            elif raw=="schedule":
                if _schedule_dec17(body):continue # direct Dec17 route owns this event
                target=_future_draft_target(body,doc["day"])
                if target and target[0]==PLAN_JAN_KEY:continue
                if target:
                    fact=("future-schedule",target[0],"12차 전기본 정부안 목표 변경","정부안 마련 목표 (미공개)","전기본 수립 일정",{"target":target[1]})
            elif raw=="nuclear" and _nuclear_dec17(body):continue
            elif raw=="coal" and _coal_dec16(body):continue
            if not fact:
                # Do not use an unsupported new proposal or partial old article
                # as a new event. No seen-state consumption.
                errors.append("전기본 후속 공식 변경 검증 보류: "+title[:100]);continue
            kind,key,name,stage,category,values=fact
            if int(seen.get(key,0))>=1:continue
            group=groups.setdefault(key,{"fact":fact,"docs":{}})
            group["docs"][doc["domain"]]=doc
        except Exception as exc:
            errors.append("전기본 후속 원문 조회/판정 실패: "+type(exc).__name__+" "+title[:80])
    rows=[]
    for key,group in groups.items():
        kind,_,title,stage,category,values=group["fact"]
        docs=list(group["docs"].values())
        if not any(d["official"] for d in docs) and len(docs)<2:
            errors.append("전기본 후속 정책 교차검증 부족: "+key);continue
        docs.sort(key=lambda d:not d["official"])
        values=dict(values,event_day=docs[0]["day"])
        rows.append(_policy_row(kind,key,title,stage,category,docs,values))
        print("energy_plan_future_verified=true key="+key)
    return rows


# 2027 New Year statements are not an approved government draft. Preserve
# the actual speech date, publisher date, and confirmed legacy receipt.
JAN_MINISTER_KEY = "12th-plan|direction|2027-new-year-minister"
JAN_MINISTER_LEGACY_KEY = "12th-plan|fact|0a2ec4d329abb1c8"
JAN_GAS_KEY = "12th-plan|gas-flexibility|kogas-role-proposal"
JAN_GAS_REF = ("아시아경제", "https://view.asiae.co.kr/article/2027010116060036680", "2027-01-01", False)
JAN_GAS_SUPPORT = (
    ("한국가스공사 공식 보도자료", "https://www.kogas.or.kr/site/koGas/bbs/View.do?Key=1010202000000&boardIdx=47973&cbIdx=41", "2026-12-31", True),
    ("가스신문", "https://www.gasnews.com/news/articleViewAmp.html?idxno=128412", "2026-12-31", False),
    ("투데이에너지", "https://www.todayenergy.kr/news/articleView.html?idxno=307722", "2026-12-31", False),
)
JAN_MINISTER_REFS = (
    ("뉴스1", "https://www.news1.kr/economy/trend/6404844", "2027-01-01", False),
    ("전자신문", "https://www.etnews.com/20261231000168", "2027-01-01", False),
    ("이데일리", "https://www.edaily.co.kr/News/Read?mediaCodeNo=257&newsId=01531766648593456", "2027-01-01", False),
    ("헤럴드경제", "https://biz.heraldcorp.com/article/10985832", "2027-01-01", False),
)
JAN_BUDGET_REF = ("기후에너지환경부 예산 확정", "https://m.korea.kr/briefing/pressReleaseView.do?newsId=156792068", "2026-12-03", True)
JAN_COAL_REF = ("기후에너지환경부·고용노동부", "https://m.korea.kr/briefing/pressReleaseView.do?newsId=156796053", "2026-12-30", True)

def _jan_gas_title(title):
    s=_compact_plan(title)
    return (("홍의락" in s or "가스공사" in s)
        and ("12차전기본" in s or "12차전력수급기본계획" in s)
        and ("가스" in s and any(x in s for x in ("유연성","새판","재생","역할","보완","조합")))
        and not any(x in s for x in ("정부안공개","최종의결","정부확정","계약체결","입찰공고")))

def _jan_minister_title(title):
    s=_compact_plan(title)
    return (any(x in s for x in ("김성환","기후장관","기후부장관"))
        and ("12차전기본" in s or "12차전력수급기본계획" in s)
        and ("신년사" in s or ("원전" in s and "재생" in s and "조화" in s))
        and any(x in s for x in ("담겠","담는다","조화","신년사"))
        and not any(x in s for x in ("공개했다","확정했다","의결했다","최종확정")))

def _jan_minister_core(body):
    s=_compact_plan(body)
    return (all(x in s for x in ("김","장관","신년사","재생에너지","원전","2040년","석탄발전","해상풍력","착공","변전소","민간"))
        and ("12차전기본" in s or "12차전력수급기본계획" in s)
        and ("gw" in s or "기가와트" in s)
        and any(x in s for x in ("건설기간","건설기간을"))
        and ("조화" in s or "함께활용" in s))

def _jan_gas_core(body):
    s=_compact_plan(body)
    return (all(x in s for x in ("홍의락","가스공사","원전","재생에너지","가스","기저전원","유연성","경직성","간헐성","고립계통"))
        and ("12차전기본" in s or "12차전력수급기본계획" in s)
        and ("제안" in s or "역할분담" in s)
        and ("전날페이스북" in s or "지난달31일" in s or "12월31일" in s))

def _jan_gas_support(body):
    s=_compact_plan(body)
    return (all(x in s for x in ("홍의락","가스공사","가스","전력"))
        and any(x in s for x in ("유연","변동","신속","기민"))
        and any(x in s for x in ("안정","균형","수급")))

def _jan_budget_core(body):
    s=_compact_plan(body)
    return all(x in s for x in ("2027년도","국회본회의","확정","전기차","30만대","43만대","2조1403억"))

def _jan_coal_core(body):
    s=_compact_plan(body)
    return all(x in s for x in ("석탄발전","고용안정","업무협약","하동","보령","삼천포","7기","2040년","60기"))

def _delivery_journal():
    import json
    path=watch.STATE_PATH.parent/"korea_energy_mix_delivery_receipts.json"
    if not path.exists():return {}
    j=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(j,dict):raise ValueError("invalid energy delivery journal")
    return j

def _confirmed_event(journal,key,level=1):
    return any(isinstance(x,dict) and x.get("event")==key and int(x.get("level",0))>=level
        and x.get("complete") and x.get("parts") and all(p.get("status")=="confirmed" and p.get("receiver_verified") for p in x["parts"])
        for x in journal.values())

def _ambiguous_event(journal,key,level):
    # A durable sending/uncertain record may mean that Telegram accepted the
    # photo before the process lost the response. Never regenerate or resend it.
    return any(isinstance(x,dict) and x.get("event")==key and int(x.get("level",0))==int(level)
        and not x.get("complete") and any(p.get("status") in ("sending","uncertain") for p in x.get("parts",[]))
        for x in journal.values())

def _jan_mirror_kind(member,now):
    from datetime import date
    title=str(member.get("title",""))
    stamp=watch.parse_date(str(member.get("published","")))
    day=stamp.astimezone(watch.KST).date() if stamp else None
    # Only dedupe mirrors of the current New Year statement in this window.
    # Future dates and actual government releases stay on existing routes.
    if _jan_minister_title(title) and day and 0 <= (day-date(2027,1,1)).days <= 4:
        return "minister"
    if _jan_gas_title(title) and day and 0 <= (day-date(2027,1,1)).days <= 4:
        return "gas"
    return ""

def _jan_policy_rows(now,seen,errors,journal):
    from datetime import date
    if not 0 <= (now.date()-date(2027,1,1)).days <= PLAN_RECOVERY_DAYS:return []
    rows=[]
    # Historical Jan 1 report already reached the configured chat. Reprints
    # are not a new event and we do not rewrite the old delivery state.
    minister_done=(int(seen.get(JAN_MINISTER_KEY,0))>=1 or _confirmed_event(journal,JAN_MINISTER_KEY)
        or _confirmed_event(journal,JAN_MINISTER_LEGACY_KEY))
    if minister_done:print("energy_jan_minister_already_delivered=true")
    else:
        docs=[]
        for ref in JAN_MINISTER_REFS:
            try:docs.append(_policy_document(ref,_jan_minister_core))
            except Exception as exc:print("energy_jan_minister_source_unavailable="+ref[0]+":"+type(exc).__name__)
            if len({d["publisher"] for d in docs})>=2:break
        if len({d["publisher"] for d in docs})>=2:
            facts={"event_day":"2027-01-01"}
            try:
                docs.append(_policy_document(JAN_BUDGET_REF,_jan_budget_core))
                facts["ev_budget_verified"]=True
            except Exception as exc:errors.append("전기차 기존 예산 원문 미확인: "+type(exc).__name__)
            try:
                docs.append(_policy_document(JAN_COAL_REF,_jan_coal_core))
                facts["coal_annual_verified"]=True
            except Exception as exc:errors.append("석탄 연간 폐지 일정 원문 미확인: "+type(exc).__name__)
            rows.append(_policy_row("jan-minister",JAN_MINISTER_KEY,"기후부 2027년 전원믹스·실행 방향",
                "장관 신년사·추진 계획 (정부안 미확정)","전원믹스·전력망",docs,facts))
            # Official budget/coal references corroborate historical context,
            # not the minister's New Year speech itself.
            rows[-1]["official"]=False
            rows[-1]["members"]=[dict(rows[-1])]
        else:
            errors.append("기후부 신년사 원문 교차확인 부족")
    if int(seen.get(JAN_GAS_KEY,0))>=1 or _confirmed_event(journal,JAN_GAS_KEY):
        return rows
    try:
        primary=_policy_document(JAN_GAS_REF,_jan_gas_core)
        docs=[primary]; official_support=False
        for ref in JAN_GAS_SUPPORT:
            try:
                d=_policy_document(ref,_jan_gas_support)
                docs.append(d)
                official_support=official_support or d["official"]
                if official_support:break
            except Exception as exc:
                print("energy_jan_gas_support_unavailable="+ref[0]+":"+type(exc).__name__)
        if len(docs)<2:
            raise ValueError("independent corroboration missing")
        facts={"event_day":"2026-12-31","official_support":official_support}
        row=_policy_row("jan-gas",JAN_GAS_KEY,"한국가스공사, 원전·재생·가스 역할 재설계 제안",
            "공기업 사장 정책 건의 (정부안 반영 미확인)","가스발전·전원믹스",docs,facts)
        # The official KOGAS statement supports the general flexibility
        # position; it is not the government's 12th-plan decision.
        row["official"]=False;row["members"]=[dict(row)]
        rows.append(row)
        print("energy_jan_gas_verified=true actual_event=2026-12-31")
    except Exception as exc:
        errors.append("가스공사 12차 전기본 제안 원문/교차검증 보류: "+type(exc).__name__)
        print("energy_jan_gas_held=true")
    return rows



COAL_WORKFORCE_KEY = "12th-plan|coal-workforce|agreement-20261230|verified-correction"
COAL_WORKFORCE_LEGACY_KEY = "12th-plan|fact|a38c56797e0c8b2c"
COAL_WORKFORCE_REFS = (
    ("고용노동부 공식 보도자료", "https://m.korea.kr/briefing/pressReleaseView.do?newsId=156796058", "2026-12-30", True),
    ("기후에너지환경부 공식 보도자료", "https://m.korea.kr/briefing/pressReleaseView.do?newsId=156796053", "2026-12-30", True),
    ("전기신문", "https://www.electimes.com/news/articleView.html?idxno=376798", "2026-12-30", False),
    ("매일노동뉴스", "https://www.labortoday.co.kr/news/articleView.html?idxno=238506", "2026-12-31", False),
)

def _workforce_core(body):
    s=_compact_plan(body)
    return (all(x in s for x in ("석탄","고용안정","업무협약","발전5사","6개","11개","하동","보령","삼천포","7기","2040년","60기","직무전환","재배치","고용정보","9월","특별법"))
        and any(x in s for x in ("직무훈련","교육훈련"))
        and any(x in s for x in ("창업","재취업","이전직"))
        and any(x in s for x in ("체결","서명")))

def _workforce_correction_rows(now,seen,errors,journal):
    from datetime import date
    if not 0 <= (now.date()-date(2026,12,30)).days <= PLAN_RECOVERY_DAYS:return []
    if int(seen.get(COAL_WORKFORCE_KEY,0))>=1:return []
    # The archived prior report contained only an irrelevant caption. The
    # existing delivery intent is NOT cleared. This is a content correction,
    # not a resend of that incomplete original bundle.
    prior=any(x.get("event")==COAL_WORKFORCE_LEGACY_KEY and
        any(p.get("kind")=="text" and p.get("status")=="confirmed" and p.get("receiver_verified") for p in x.get("parts",[]))
        for x in journal.values() if isinstance(x,dict))
    if not prior:return []
    docs=[]
    for ref in COAL_WORKFORCE_REFS:
        try:docs.append(_policy_document(ref,_workforce_core))
        except Exception as exc:print("energy_workforce_source_unavailable="+ref[0]+":"+type(exc).__name__)
        if any(x["official"] for x in docs) and any(not x["official"] for x in docs):break
    if not (any(x["official"] for x in docs) and any(not x["official"] for x in docs)):
        errors.append("석탄 고용협약 정정: 공식 원문·독립 보도 대조 부족")
        return []
    # At least one source must explicitly attest that the agreement was signed.
    if not any(re.search(r"(?:업무협약.{0,18}체결했|업무협약.{0,18}체결하였|협약.{0,18}서명했)",_compact_plan(x["body"])) for x in docs):
        errors.append("석탄 고용협약 체결 완료 확인 보류")
        return []
    docs.sort(key=lambda x:not x["official"])
    row=_policy_row("coal-workforce",COAL_WORKFORCE_KEY,"석탄발전 고용안정 협약 핵심 내용 정정·보충",
        "업무협약 체결 (지원 집행 전)","석탄발전·전원믹스",docs,{"event_day":"2026-12-30"})
    print("energy_workforce_correction_verified=true")
    return [row]


def _president_nuclear_headline(title: str) -> bool:
    import unicodedata
    value = unicodedata.normalize("NFKC", watch.norm(title)).lower()
    actor = bool(re.search(r"(?:이재명|이\s*대통령|대통령|李)", value))
    nuclear = "원전" in value or "원자력" in value
    additional = any(x in value for x in ("추가", "더 짓", "더 건설", "확대"))
    conditional = any(x in value for x in ("검토", "여력", "가능성", "열어", "더 짓는 것"))
    # Only a directly attributed stance, not an editorial prediction or third-party demand.
    excluded = any(x in value for x in ("촉구", "요구", "기고", "칼럼", "사설", "해야 한다는 주장",
                                       "최종 확정", "정부안", "건설 확정", "건설 결정", "반대 촉구"))
    return actor and nuclear and additional and conditional and not excluded


def _president_nuclear_body_verified(body: str) -> bool:
    value = watch.norm(body)
    actor = "대통령" in value and ("이재명" in value or "이 대통령" in value)
    nuclear = "원전" in value or "원자력" in value
    conditional = (
        any(x in value for x in ("여력이 있다면", "여력이 있으면", "여력 있다면", "여력 있으면",
                                 "여건이 되면", "추가 원전 건설도 검토", "추가 건설도 검토"))
        and any(x in value for x in ("검토", "더 하는", "추가 건설", "더 짓"))
    )
    # Restrict verification to direct reporting of an actual appearance or statement.
    context = any(x in value for x in ("간담회", "기자회견", "모두발언", "국무회의", "인터뷰", "질의응답"))
    return len(value) >= 350 and actor and nuclear and conditional and context


def _president_verified_members(row: dict[str, Any]) -> list[dict[str, Any]]:
    from urllib.parse import urlsplit
    from datetime import datetime, timezone
    allowed = {
        "edaily.co.kr": "이데일리", "mt.co.kr": "머니투데이", "yna.co.kr": "연합뉴스",
        "news1.kr": "뉴스1", "newsis.com": "뉴시스", "sedaily.com": "서울경제",
        "mk.co.kr": "매일경제", "hankyung.com": "한국경제", "einfomax.co.kr": "연합인포맥스",
        "president.go.kr": "청와대", "korea.kr": "정책브리핑", "mcee.go.kr": "기후에너지환경부",
    }
    official_domains = {"president.go.kr", "korea.kr", "mcee.go.kr"}
    groups: dict[str, dict[str, dict[str, Any]]] = {}
    # Directly known public articles first; bound the number of network requests.
    members = list(row.get("members") or [row])
    members.sort(key=lambda m: ("news.google.com" in str(m.get("url", "")), not bool(m.get("official"))))
    tried: set[str] = set()
    now = datetime.now(timezone.utc)
    for member in members[:12]:
        url = str(member.get("url") or "")
        if not url or url in tried:
            continue
        tried.add(url)
        evidence: dict[str, str] = {}
        resolved, body, error = fetch_article_body(url, evidence)
        host = (urlsplit(resolved).hostname or "").lower()
        domain = next((d for d in allowed if host == d or host.endswith("." + d)), "")
        if not domain or error or not _president_nuclear_body_verified(body):
            continue
        published = parse_timestamp(evidence.get("published", ""))
        if published is None or published.tzinfo is None:
            continue
        age = (now - published.astimezone(timezone.utc)).total_seconds() / 3600
        if age < -1 or age > watch.MAX_AGE_HOURS:
            continue
        day = published.astimezone(watch.KST).date().isoformat()
        item = dict(member, publisher=allowed[domain], official=domain in official_domains,
                    _timeline_evidence=evidence, _original_body=body,
                    _original_url=resolved, _original_fetch_error="")
        groups.setdefault(day, {})[domain] = item
        verified = list(groups[day].values())
        if any(x["official"] for x in verified) or len(verified) >= 2:
            return verified
    return []


def _restore_unsent_event(row, seen_ids, seen_events, next_ids, next_events) -> None:
    key = str(row["event_key"])
    if key in seen_events:
        next_events[key] = seen_events[key]
    else:
        next_events.pop(key, None)
    for member in row.get("members") or [row]:
        member_id = str(member.get("id") or "")
        if member_id and member_id not in seen_ids:
            next_ids.discard(member_id)


def headline_match(title: str) -> bool:
    """전기본 자체 언급 + 투자판단을 바꾸는 전원·전력망 수치만 보조로 잡는다."""
    lower = watch.norm(title).lower()
    honam_infra = (
        "호남" in lower
        and "반도체" in lower
        and any(term in lower for term in ("전력", "전기", "전력망", "용수", "gw", "팹"))
    )
    return _ORIGINAL_TOPIC_MATCH(title) or any(term in lower for term in watch.ENERGY_TERMS) or honam_infra


def semantic_event_key(row: dict[str, Any]) -> str:
    """기사 날짜·언론사가 아니라 정책 주제와 실제 상태를 기준으로 묶는다."""
    if row.get("_solar_facts"):
        return solar.key(row["_solar_facts"])
    if row.get("_plan_policy"):
        return row["_plan_policy"]["key"]
    title = watch.norm(str(row.get("title", ""))).lower()
    candidate=_plan_candidate(title)
    if candidate:
        return "12th-plan|verified-candidate|"+candidate

    if _president_nuclear_headline(title):
        return PRESIDENT_NUCLEAR_REVIEW_KEY

    # 2026-10-23 AIDC 수요 3~4GW 감액 검토는 10월 초의 일반 '과잉추계' 언급과 다른 사건.
    # 기존 2040년 총 AIDC 전력수요 11.9GW와 신규 증가분 7.9GW의 분모도 구분한다.
    aidc_load = any(term in title for term in ("aidc", "데이터센터", "ai 인프라", "ai인프라"))
    demand_cut = any(term in title for term in ("전력수요", "전력 수요", "전력계획", "전기본"))
    cut_marker = any(term in title for term in ("반토막", "3~4gw", "3∼4gw", "3-4gw", "3～4gw", "대폭 축소", "수요 축소"))
    if (aidc_load and demand_cut and cut_marker) or ("정부 전력계획 반토막" in title):
        return "12th-plan|aidc-demand|proposed-3to4gw-cut"

    if any(term in title for term in ("최종 확정", "최종안", "의결")):
        return "12th-plan|final"
    if "정부안" in title and any(term in title for term in ("발표", "공개", "확정")):
        return "12th-plan|government-draft"

    # 위원 명단 공개 공방은 같은 거버넌스 사건이며, 전원 숫자·정책단계가 바뀐 사건과 분리한다.
    if (
        "전기본" in title
        and any(term in title for term in ("위원", "전문위원", "총괄위원"))
        and any(term in title for term in ("명단", "공개", "비공개", "구성", "공방", "충돌", "숨기"))
    ):
        return "12th-plan|committee-governance|member-disclosure"

    # 호남 반도체는 '현재 4팹 공급 가능성'과 '9팹 확대 가정·14GW·전력망 원점 재검토'를
    # 서로 다른 상태 사건으로 관리한다. 앞선 6.3GW/65만t 보도가 뒤의 14GW 재검토 신호를
    # 중복으로 눌러버리면 안 된다.
    if "호남" in title and "반도체" in title:
        if any(term in title for term in ("14gw", "팹 9기", "팹9기", "9개", "전력망 계획 원점", "원점 점검", "원점 재검토")):
            return "12th-plan|honam-semiconductor|nine-fab-14gw-grid-review"
        if any(term in title for term in ("6.3gw", "65만", "전력·용수", "전기 6.3gw", "공급 가능")):
            return "12th-plan|honam-semiconductor|four-fab-6.3gw-water65-supply"

    # 원전 공론화로 전기본 정부안 시점이 실제로 늦어진 것은 공론화 '개시'와 별도 시간표 사건이다.
    if (
        "전기본" in title
        and any(term in title for term in ("지연", "늦", "연기", "미뤄", "순연"))
        and any(term in title for term in ("공론화", "3개월", "2~3개월", "10월"))
    ):
        return "12th-plan|schedule|government-draft-delay"

    # 전력망 실행정책은 기존 재생에너지 100GW 목표와 별도 사건으로 관리한다.
    if "전력망 혁신대책" in title:
        return "12th-plan|grid-innovation|policy-announcement"
    if "수용능력" in title and ("전력망" in title or "계통" in title or "기존 전력망" in title):
        return "12th-plan|grid-innovation|policy-announcement"
    if "계통관리변전소" in title and "해제" in title:
        return "12th-plan|grid-innovation|management-substation-release"
    if "접속권" in title and any(term in title for term in ("회수", "재배분", "재할당")):
        return "12th-plan|grid-innovation|access-right-recovery"
    if ("비증설" in title or "nwa" in title) and any(term in title for term in ("전력망", "계통", "ess")):
        return "12th-plan|grid-innovation|nwa-ess"
    if "171gw" in title and any(term in title for term in ("수용", "전력망", "계통")):
        return "12th-plan|grid-innovation|hosting-capacity-171gw"

    # LNG 기사 제목에 비교 표현으로 '원전 1기급'이 들어가도 원전 사건으로 오분류하지 않는다.
    if ("lng" in title or "가스발전" in title) and any(term in title for term in ("용량시장", "신규 용량", "발전시장")):
        nums = re.findall(r"\d+(?:\.\d+)?\s*(?:gw|mw)?", title)
        suffix = watch.digest("|".join(nums))[:12] if nums else "general"
        return f"12th-plan|lng-capacity-market|{suffix}"

    if any(term in title for term in ("원전", "원자력")):
        # 여론조사·찬반 비율 자체는 정책 상태 변화가 아니다.
        if any(term in title for term in ("여론조사", "국민인식", "10명 중", "찬성률", "필요하다는데")):
            if any(term in title for term in ("공론화", "숙의", "시민참여단", "공론화위", "3개월")):
                return "12th-plan|nuclear-deliberation"
            return "12th-plan|nuclear-opinion"

        if any(term in title for term in (
            "공론화", "숙의", "시민참여단", "공론화위", "3개월",
            "국민과 함께 논의", "원전 논의", "원전의 역할", "원전 역할",
            "단순 찬반", "찬반 아닌",
        )):
            return "12th-plan|nuclear-deliberation"

        if any(term in title for term in ("영덕", "기장", "부지 선정", "후보지")):
            return "12th-plan|nuclear-site"

        if any(term in title for term in ("계속운전", "수명연장", "계속 운전")):
            nums = re.findall(r"\d+(?:\.\d+)?\s*(?:기|년|gw|%)?", title)
            suffix = watch.digest("|".join(nums))[:12] if nums else "general"
            return f"12th-plan|nuclear-life-extension|{suffix}"

        # 실제 신규 기수·설비용량처럼 투자 판단을 바꾸는 숫자만 별도 상태로 저장.
        material_nums = re.findall(r"\d+(?:\.\d+)?\s*(?:gw|mw|기)", title)
        if material_nums and any(term in title for term in ("신규", "추가", "건설", "확대", "반영", "도입")):
            signature = watch.digest("|".join(material_nums))[:12]
            return f"12th-plan|nuclear-capacity|{signature}"

        # 해설·칼럼·후속 인터뷰처럼 구체적 상태값이 없는 원전 보도는 하나의 일반 주제로 묶는다.
        return "12th-plan|nuclear-general"

    if ("재생" in title or any(term in title for term in ("태양광", "해상풍력", "육상풍력", "풍력"))):
        if any(term in title for term in ("220gw", "236gw", "155gw", "61gw", "5.6배", "6배", "15년 뒤")):
            return "12th-plan|renewable-2040-capacity"
        material_nums = re.findall(r"\d+(?:\.\d+)?\s*(?:gw|mw)", title)
        if material_nums:
            return f"12th-plan|renewable-capacity|{watch.digest('|'.join(material_nums))[:12]}"
        return "12th-plan|renewable-general"

    if "데이터센터" in title and "전력수요" in title:
        if any(term in title for term in ("과잉", "과대", "불확실", "재점검")):
            return "12th-plan|demand|datacenter-overestimate"
        if any(term in title for term in ("상향", "하향", "수정", "재산정", "확정")):
            nums = re.findall(r"\d+(?:\.\d+)?\s*(?:gw|twh)", title)
            suffix = watch.digest("|".join(nums))[:12] if nums else watch.digest(title)[:12]
            return f"12th-plan|demand|datacenter-revision|{suffix}"

    if "전력수요" in title:
        nums = re.findall(r"\d+(?:\.\d+)?\s*(?:gw|twh)", title)
        suffix = watch.digest("|".join(nums))[:12] if nums else "general"
        return f"12th-plan|demand|{suffix}"

    if "공청회" in title:
        return "12th-plan|hearing"
    if any(term in title for term in ("총괄위원회", "분과회의")):
        return "12th-plan|committee"
    if any(term in title for term in ("정책토론회", "토론회")):
        return "12th-plan|forum"

    cleaned = re.sub(r"\s+-\s+[^-]{1,60}$", "", title)
    cleaned = re.sub(r"[^0-9a-z가-힣]+", " ", cleaned)
    return f"12th-plan|fact|{watch.digest(' '.join(cleaned.split()))[:16]}"


def semantic_event_level(row: dict[str, Any]) -> int:
    """정책 상태가 없는 기사·여론 재인용은 알림 트리거에서 제외한다."""
    key = semantic_event_key(row)
    if row.get("_solar_facts") or row.get("_plan_policy"):
        return 1
    if key.startswith("12th-plan|verified-candidate|"):
        return 0
    title = watch.norm(str(row.get("title", ""))).lower()

    if key == PRESIDENT_NUCLEAR_REVIEW_KEY:
        # Same policy position: official repost is not a second material event.
        return 1

    if key == "12th-plan|nuclear-opinion":
        return 0

    if key == "12th-plan|committee-governance|member-disclosure":
        # 단순 공개 요구·비공개 공방은 전원믹스/전력망/전기본 시간표를 바꾸지 않는다.
        material_change = any(term in title for term in (
            "명단 공개 결정", "명단을 공개하기로", "회의록 공개 결정",
            "위원 교체", "위원 사퇴", "위원회 재구성", "위원회 중단",
            "수립 중단", "수립 일정 연기", "전기본 일정 연기",
        ))
        if not material_change:
            return 0

    # 호남 반도체 현재 공급 가능성과 9팹 확대 가정의 14GW·전력망 재검토는 모두 중요하지만
    # 별개 상태로 기록한다.
    if key in {
        "12th-plan|honam-semiconductor|four-fab-6.3gw-water65-supply",
        "12th-plan|honam-semiconductor|nine-fab-14gw-grid-review",
    }:
        return 2 if bool(row.get("official")) else 1

    # 정부안 일정이 2~3개월 늦어지는 것은 정책 시간표 변화.
    if key == "12th-plan|schedule|government-draft-delay":
        return 2 if bool(row.get("official")) else 1

    if key == "12th-plan|demand|datacenter-overestimate":
        return 2 if bool(row.get("official")) else 1

    if key == "12th-plan|aidc-demand|proposed-3to4gw-cut":
        # 언론의 공식 발표 전 '검토'를 예산·전원 확정과 혼동하지 않는다.
        return 2 if bool(row.get("official")) else 1

    if key.startswith("12th-plan|fact|"):
        # 전기본이라는 단어만 들어간 정치 공방·평론은 투자 상태 변화가 아니다.
        material_terms = (
            "확정", "의결", "정부안 발표", "공청회", "공론화", "지연", "연기", "순연",
            "상향", "하향", "변경", "재검토", "원점 점검", "착수", "선정", "지정",
            "폐지", "신설", "증설", "공급 개시", "시행",
        )
        material_number = bool(re.search(r"\d+(?:\.\d+)?\s*(?:gw|mw|twh|%|기|개월|년)", title))
        if not material_number and not any(term in title for term in material_terms):
            return 0

    # 전력망 혁신대책은 '발표'와 '실제 시행'을 다른 상태 단계로 관리한다.
    # 같은 정책 제목이 다시 나와도 재알림하지 않되, 실제 해제·회수·적용이 시작되면 단계 상승으로 알린다.
    if key.startswith("12th-plan|grid-innovation|"):
        actual_markers = (
            "시행 시작", "시행됐다", "시행되었다", "적용 시작", "적용됐다",
            "해제 완료", "지정 해제됐다", "지정을 해제했다",
            "회수 완료", "접속권을 회수했다", "접속권 회수 실적",
            "공급 개시", "운영 개시", "상업운전",
        )
        actual = any(marker in title for marker in actual_markers)
        official = bool(row.get("official"))
        if actual and official:
            return 4
        if actual:
            return 3
        if official:
            return 2
        return 1

    # 2030 재생에너지 100GW 목표는 5월 공식 계획에서 이미 확정된 기준선이다.
    # 목표 재인용만으로는 재알림하지 않고, 실행 제도·수치가 실제 바뀐 경우만 통과시킨다.
    if "100gw" in title and "재생" in title and key.startswith("12th-plan|renewable-capacity|"):
        change_markers = (
            "전력망 혁신대책", "상향", "하향", "변경", "확정", "의결",
            "계통관리변전소", "접속권", "회수", "비증설", "유연접속",
        )
        if not any(marker in title for marker in change_markers):
            return 0

    if key in {"12th-plan|nuclear-general", "12th-plan|renewable-general"}:
        material_markers = (
            "확정", "의결", "정부안", "최종안", "공청회", "공론화", "숙의",
            "입법예고", "발표", "선정", "착수", "연기", "순연", "취소", "폐지",
        )
        if not any(marker in title for marker in material_markers):
            return 0

    return _ORIGINAL_EVENT_LEVEL(row)


def resolve_article_url(url: str) -> str:
    url = str(url or "").strip()
    if not url or "news.google.com" not in url:
        return url

    # 0.1.7의 동기 API를 고정 사용한다. 반환키(status)와 신버전(success)을 모두 허용한다.
    try:
        from googlenewsdecoder import gnewsdecoder

        result = gnewsdecoder(url, interval=0.2)
        if isinstance(result, dict):
            ok = bool(result.get("status") or result.get("success"))
            decoded = str(result.get("decoded_url") or "").strip()
            if ok and decoded and "news.google.com" not in decoded:
                return decoded
            if result.get("message"):
                print(f"google_news_decode_message={result.get('message')}")
    except Exception as exc:  # noqa: BLE001
        print(f"google_news_decode_failed={type(exc).__name__}:{exc}")

    try:
        response = requests.get(url, headers=_HEADERS, timeout=15, allow_redirects=True)
        response.raise_for_status()
        if response.url and "news.google.com" not in response.url:
            return response.url
    except Exception as exc:  # noqa: BLE001
        print(f"google_news_redirect_failed={type(exc).__name__}")
    return url


def _clean_paragraph(value: str) -> str:
    text = " ".join(str(value or "").split())
    noise = (
        "재판매 및 db 금지",
        "무단전재",
        "copyright",
        "기사제보",
        "관련기사",
        "많이 본",
        "이시간 핫 뉴스",
    )
    if any(token in text.lower() for token in noise):
        return ""
    return text


def fetch_article_body(url: str, evidence: dict[str, str] | None = None) -> tuple[str, str, str]:
    resolved = resolve_article_url(url)
    if not resolved:
        return url, "", "원문 URL 없음"
    try:
        response = requests.get(resolved, headers=_HEADERS, timeout=20, allow_redirects=True)
        response.raise_for_status()
        if response.url and "news.google.com" not in response.url:
            resolved = response.url
        if evidence is not None:
            evidence.update(extract_original_dates(response.text))
        soup = BeautifulSoup(response.text, "html.parser")
        for node in soup.select("script, style, noscript, nav, footer, header, aside"):
            node.decompose()

        selectors = (
            "article p",
            "#articleBody p",
            "#article_body p",
            "#textBody p",
            ".articleBody p",
            ".article-body p",
            ".article_view p",
            ".article-view p",
            ".articleView p",
            ".view_text p",
            ".viewer p",
            ".news_body p",
            ".news-body p",
            ".article_txt p",
            ".article-txt p",
            "main p",
        )
        best: list[str] = []
        for selector in selectors:
            paragraphs: list[str] = []
            for node in soup.select(selector):
                text = _clean_paragraph(node.get_text(" ", strip=True))
                if len(text) >= 35:
                    paragraphs.append(text)
            if sum(map(len, paragraphs)) > sum(map(len, best)):
                best = paragraphs

        if sum(map(len, best)) < 500:
            fallback: list[str] = []
            for node in soup.find_all("p"):
                text = _clean_paragraph(node.get_text(" ", strip=True))
                if len(text) >= 45:
                    fallback.append(text)
            if sum(map(len, fallback)) > sum(map(len, best)):
                best = fallback

        unique: list[str] = []
        seen: set[str] = set()
        for paragraph in best:
            key = re.sub(r"\s+", " ", paragraph).strip()
            if key and key not in seen:
                seen.add(key)
                unique.append(key)
        body = "\n".join(unique)
        if len(body) < 350:
            return resolved, "", "본문 추출량 부족"
        return resolved, body, ""
    except Exception as exc:  # noqa: BLE001
        return resolved, "", f"{type(exc).__name__}: {exc}"


def _has_any(text: str, *terms: str) -> bool:
    lower = text.lower()
    return any(term.lower() in lower for term in terms)


def _sentences(body: str) -> list[str]:
    # Python look-behind alternatives must each have a fixed width. Keep the
    # one-character punctuation and Korean "다." boundary as separate branches.
    parts = re.split(r"(?<=[.!?])\s+|(?<=다\.)\s+|\n+", body)
    return [" ".join(x.split()) for x in parts if len(" ".join(x.split())) >= 30]


def _generic_extract(body: str) -> list[str]:
    keywords = (
        "전력수요", "원전", "원자력", "재생에너지", "석탄", "lng", "가스발전",
        "ess", "송변전", "전력망", "공청회", "정부안", "확정", "준공", "부지",
        "발전소", "전력시장", "계통", "투자", "공론화",
    )
    scored: list[tuple[int, int, str]] = []
    for idx, sentence in enumerate(_sentences(body)):
        lower = sentence.lower()
        if any(x in lower for x in ("사진설명","사진 제공","사진=연합뉴스","기념촬영","굴뚝에서 수증기","수증기가 뿜어","무단전재","많이 본 뉴스")):
            continue
        # Unrelated headlines, timestamps and numeric recommendations are not
        # policy evidence. Require an energy-domain term before scoring numbers.
        if not any(k in lower for k in ("전력","원전","원자력","재생에너지","태양광","풍력","석탄","lng","가스발전","발전소","계통","송전","변전","ess","전기본","전원믹스")):
            continue
        score = sum(3 for k in keywords if k in lower)
        score += min(len(re.findall(r"\d+(?:\.\d+)?(?:gw|기|년|%)?", lower)), 4) * 2
        if "정부" in sentence or "기후" in sentence:
            score += 2
        if score > 0:
            scored.append((score, -idx, sentence))
    # Keep all distinct material numeric/dated facts; cap only ordinary background.
    unique={}
    for item in scored:unique.setdefault(re.sub(r"\s+","",item[2]),item)
    material=[x for x in unique.values() if re.search(r"\d[\d,.]*\s*(?:gw|mw|twh|gwh|%|기|억\s*원|조\s*원|만\s*대|년|개월|월|일)",x[2],re.I)]
    background=[x for x in unique.values() if x not in material]
    best=material+sorted(background,reverse=True)[:5]
    return [html.escape(x[2]) for x in sorted(best, key=lambda x: -x[1])]


def _interpret_grid_innovation(body: str) -> list[str]:
    lower = body.lower()
    if not (
        "전력망 혁신대책" in lower
        or ("계통관리변전소" in lower and "해제" in lower)
        or ("접속권" in lower and "회수" in lower)
        or ("비증설" in lower and "ess" in lower)
    ):
        return []

    lines = [
        "<b>원문이 말하는 핵심</b>",
        "• <b>2030년 재생에너지 100GW 목표 자체가 새로 생긴 것이 아니라</b>, 그 목표를 막던 계통 접속 병목을 실제 제도 변경으로 풀기 시작한 실행대책",
    ]
    if _has_any(lower, "10월 1일", "다음달 1일", "다음 달 1일") and "호남" in lower and "계통관리변전소" in lower and "해제" in lower:
        lines.append("• <b>10월 1일부터 호남권 계통관리변전소 지정 해제</b>가 시행될 예정으로, 신규 재생에너지의 접속 제한 방식이 실제로 바뀌는 일정이 생김")
    if "10gw" in lower and "접속권" in lower and "회수" in lower:
        lines.append("• 장기 지연사업의 접속권을 회수해 <b>호남에서 2030년까지 10GW 이상</b>을 실제 추진사업에 다시 배분하는 것이 핵심")
    if "171gw" in lower and ("수용량" in lower or "수용" in lower):
        lines.append("• 기사상 전국 계통 수용능력 목표는 <b>최대 171GW</b>로 제시되며, 이는 실제 설치량이 아니라 전력망이 받아들일 수 있는 상한 개념")
    if "ess" in lower and ("비증설" in lower or "기존 전력망" in lower):
        lines.append("• 송·배전선 신설만 기다리지 않고 <b>ESS 등 전력망 비증설 대안</b>으로 기존 망의 활용률을 높이는 방향이 실행 단계로 이동")
    lines.extend([
        "",
        "<b>쉽게 풀면</b>",
        "• 기존에는 '재생에너지 100GW를 깔겠다'가 목표였다면, 이번에는 <b>누가 언제 접속할 수 있는지와 빈 계통용량을 어떻게 다시 배분할지</b>를 바꾼 것",
        "• 직접 변화 축은 <b>배전망 ESS·PCS·VPP·계통운영 소프트웨어·변압기·개폐기·전력망 보강</b> 쪽이 더 선명함",
    ])
    return lines


def _interpret_renewable(body: str) -> list[str]:
    lower = body.lower()
    if not ("재생" in lower and "220gw" in lower):
        return []
    lines = [
        "<b>원문이 말하는 핵심</b>",
        "• 정부가 제12차 전기본에 반영할 재생에너지 보급 경로를 크게 끌어올리지만, <b>목표 GW만 늘려서는 실제 전력 공급이 보장되지 않는다는 내용</b>",
    ]
    if "33.4gw" in lower and "2040" in lower:
        lines.append("• 재생에너지 설비는 <b>2025년 33.4GW → 2040년 220GW</b>로 확대하는 구상")
    if all(x in lower for x in ("155gw", "45gw", "16gw")):
        lines.append("• 2040년 중심축은 <b>태양광 155GW > 해상풍력 45GW > 육상풍력 16GW</b>")
    if _has_any(lower, "전력망", "송배전망", "계통") and "ess" in lower:
        lines.extend([
            "",
            "<b>쉽게 풀면</b>",
            "• 발전소를 많이 지어도 송전선·변전소·ESS가 늦으면 전기를 필요한 곳으로 보내지 못함",
            "• 따라서 실질적인 병목은 <b>발전설비 → 계통 접속 → 송변전망 → ESS·양수발전</b> 순서에서 생길 수 있음",
        ])
    return lines


def _interpret_aidc_power_cut(body: str) -> list[str]:
    lower = body.lower()
    if not (("데이터센터" in lower or "aidc" in lower) and "7.9" in lower and
            re.search(r"3\s*[~～∼-]\s*4\s*(?:gw|기가와트)", lower) and
            any(x in lower for x in ("축소", "줄이", "반토막"))):
        return []
    return [
        "<b>전력계획 변화의 정확한 의미</b>",
        "• 2026년 8월에 제시된 2040년 AI 데이터센터 전력수요 <b>총 11.9GW</b> 중 "
        "<b>기존 4.0GW 대비 늘어난 7.9GW</b>가 이번 보도의 수요 증가분과 연결됨",
        "• 10월 23일 보도에서 <b>3~4GW를 12차 전기본에 덜 반영하는 방안</b>이 거론됐으나 "
        "이는 언론이 전한 정부 검토 내용이지 확정·고시가 아님",
        "• 따라서 7.9GW를 전체 데이터센터 총수요로 취급하거나 "
        "3.9~4.9GW를 정부의 새 최종 총수요로 단정하지 않음",
        "• 최종안의 데이터센터 항목별 추가수요·기존수요, 실제 전력계통 접속 확약 및 "
        "전원 인가 시점을 각각 확인해야 함",
        "",
        "<b>투자·실패 경로</b>",
        "• 지원예산·인허가 간소화와 별개로 계통계획에 반영되지 않는 AIDC는 "
        "송전·변전 발주와 서버 가동 일정이 밀릴 수 있음",
        "• 조기 지표는 12차 전기본 정부안의 데이터센터 추가 GW와 "
        "사업별 한전 공급확약·착공·전원 인가 GW",
    ]


def _interpret_datacenter_demand(body: str) -> list[str]:
    lower = body.lower()
    if not ("데이터센터" in lower and "전력" in lower and any(x in lower for x in ("11.9gw", "과잉", "과대", "불확실"))):
        return []

    lines = ["<b>원문이 말하는 핵심</b>"]
    if "158.4" in lower and "165.0" in lower:
        lines.append("• 제12차 전기본 수요전망소위의 2040년 최대전력 전망은 <b>158.4~165.0GW</b>")
    if "4.0gw" in lower and "11.9gw" in lower:
        lines.append("• AI 데이터센터 최대전력 가정은 <b>4.0GW → 11.9GW</b>로 4개월 만에 7.9GW 확대됐지만, 장관은 과잉 추계 가능성을 인정")
    if "96건" in lower and "4곳" in lower:
        lines.append("• 전력계통영향평가 통과 96건 중 실제 수전은 <b>4곳</b>에 그쳐 투자계획과 실제 전력사용 사이의 괴리가 큼")
    if "56건" in lower:
        lines.append("• 기사상 <b>56건은 전기사용 신청조차 하지 않은 상태</b>라 수요 전망의 실현 가능성을 다시 봐야 함")
    if "1.64" in lower and "1.60" in lower:
        lines.append("• 데이터센터 전력사용효율(PUE) 가정 1.64도 실측 평균 1.60·세계 평균 1.58보다 보수적이어서 수요 상향폭이 과대할 수 있다는 지적")
    lines.extend([
        "",
        "<b>쉽게 풀면</b>",
        "• ‘신청된 데이터센터 용량’을 실제 전력수요처럼 잡은 부분을 줄일 가능성이 생긴 것",
        "• 다음 전기본 수요 재산정에서 AI 데이터센터 GW가 하향되면 발전원·송전망·변전소 필요량도 같이 조정될 수 있음",
    ])
    return lines


def _interpret_honam_semiconductor_infra(body: str) -> list[str]:
    lower = body.lower()
    if not ("호남" in lower and "반도체" in lower and any(x in lower for x in ("14gw", "6.3gw", "65만", "팹 9기", "9개"))):
        return []

    lines = [
        "<b>원문이 말하는 핵심</b>",
    ]
    if "14gw" in lower and ("9기" in lower or "9개" in lower):
        lines.append("• <b>팹 9기 확대 가정 시 약 14GW</b>가 필요하다는 장관 전망 — 9기는 확정 물량이 아니라 확대 가정")
    if "6.3gw" in lower:
        lines.append("• 현재 계획된 팹 4기의 전력수요는 <b>약 6.3GW</b>로 제시")
    if "65만" in lower and ("용수" in lower or "t" in lower or "톤" in lower):
        lines.append("• 산업용수는 <b>하루 65만t</b> 규모가 공급 가능하다는 정부 입장")
    if "원점" in lower and "전력망" in lower:
        lines.append("• 제12차 전기본 확정 과정에서 <b>전력망 계획을 원점 재점검</b>하겠다고 밝힘")
    if "hvdc" in lower and ("4개" in lower or "4개 사업" in lower):
        lines.append("• 호남 수요가 커져도 기존 <b>해저 HVDC 4개 사업은 여전히 필요</b>하다는 입장")
    if "32" in lower and ("㎞" in lower or "km" in lower) and "345" in lower:
        lines.append("• 기존 <b>345kV 선로에서 약 32km를 분기</b>하는 공급 방안이 거론됨")
    if "기본 검토" in lower and ("설계" in lower or "입지" in lower):
        lines.append("• 다만 설계 착수·입지 확정은 <b>기본 검토 단계</b>라 실제 착공 확정으로 보면 안 됨")
    lines.extend([
        "",
        "<b>쉽게 풀면</b>",
        "• 핵심 변화는 ‘팹 확대 시 전력수요가 얼마나 커지는지’와 ‘그 수요를 반영해 송전망 우선순위를 다시 짜겠다’는 것",
        "• 따라서 확정 팹 수·송전선로 설계 착수·변전소·전원 인가 시점이 다음 검증 포인트",
    ])
    return lines


def _investment_readthrough(row: dict[str, Any], body: str) -> list[str]:
    lower = body.lower()
    category = str(row.get("category", ""))
    if not any(term in lower for term in ("재생에너지", "원전", "원자력", "lng", "가스발전", "ess", "전력망", "계통")):
        return []

    lines = ["<b>투자 판단</b>"]

    if "재생" in lower and ("220gw" in lower or "155gw" in lower):
        lines.extend([
            "• 재생에너지 비중이 커질수록 <b>ESS·PCS·송변전망·계통안정화 설비</b>의 정책 중요도와 설비투자 필요성이 같이 커짐",
            "• 다만 ‘재생에너지 확대 = 추가 원전·LNG 자동 축소’로 단정하면 안 됨. <b>재생에너지·저장장치·전력망이 계획대로 실제 구축될 경우</b> 12차 전기본의 추가 원전·LNG 필요량이 낮아질 여지는 있지만, 이는 정부 확정안이 아니라 투자 해석",
            "• 반대로 2040년 최대전력수요 전망이 크게 상향된 만큼, 재생에너지 확대와 별개로 <b>안정적인 전원·계통보강 수요가 동시에 커질 수 있음</b>",
        ])

    if category == "원전·전원믹스" or _has_any(lower, "원전", "원자력"):
        lines.extend([
            "• <b>11차 전기본 확정분과 12차 전기본의 추가 선택지는 분리해서 봐야 함</b>",
            "• 현재 확인 기준 제11차 전기본의 대형원전 2기(총 2.8GW)와 소형모듈원전 1기(0.7GW)는 기존 추진계획",
            "• 대형원전 후보지는 <b>경북 영덕</b>, 소형모듈원전 후보지는 <b>부산 기장</b>으로 선정된 상태이므로, 추가 원전 논의와 기존 확정분을 따로 봐야 함",
        ])

    return lines


def _interpret_nuclear_deliberation(body: str) -> list[str]:
    lower = body.lower()
    if not (_has_any(lower, "원전", "원자력") and _has_any(lower, "공론화", "숙의", "시민참여단")):
        return []

    lines = [
        "<b>원문이 말하는 핵심</b>",
        "• 정부가 제12차 전기본 확정 전에 <b>원전의 역할을 약 3개월간 공론화</b>하고, 시민참여단 숙의토론·공개토론회·온라인 의견수렴을 거쳐 결론을 전기본에 반영하는 절차",
        "• 핵심은 ‘신규 원전 찬반 기사’가 아니라 <b>원전 공론화 절차가 공식 개시됐고 전기본 확정 일정이 뒤로 밀렸다는 정책 상태 변화</b>",
    ]
    if "11명" in lower:
        lines.append("• 공론화위원회는 <b>위원장 포함 11명 이내</b>로 구성하고 원전 직접 이해관계자는 배제하는 방향")
    if "12월" in lower and _has_any(lower, "권고", "권고안"):
        lines.append("• 약 3개월 숙의 후 <b>12월 권고안</b> 도출을 목표로 하며, 공론화 결과와 전력수급·계통 검토를 종합해 전기본을 확정")
    if "10월" in lower and _has_any(lower, "미뤄", "순연", "뒤로"):
        lines.append("• 당초 10월로 예상됐던 제12차 전기본 정부안 일정은 <b>공론화 때문에 순연</b>")

    if any(x in lower for x in ("82.9%", "79.2%", "86.5%", "86.8%")):
        lines.extend([
            "",
            "<b>여론조사 숫자는 별도 구분</b>",
            "• 기사에 인용된 신규 원전·계속운전·SMR 찬성 수치는 <b>정부 공론화의 새 결정값이 아니라 별도 국민인식 조사 결과</b>",
            "• 따라서 같은 조사 수치가 며칠 뒤 다른 기사에 다시 인용돼도 정책 상태가 바뀐 것이 아니므로 재알림 사유로 보지 않음",
        ])
    return lines


def _interpret_nuclear_coal_lng(body: str) -> list[str]:
    lower = body.lower()
    if not (_has_any(lower, "신규 원전", "원전을 더", "원전 확대") and "석탄" in lower):
        return []

    lines = [
        "<b>원문이 말하는 핵심</b>",
        "• 전력수요 전망이 크게 올라간 상황에서 <b>2040년 석탄발전까지 없애려 하니, 그 빈자리를 어떤 발전원으로 채울지 다시 결정해야 한다</b>는 기사",
    ]

    if _has_any(lower, "다음 달", "내달") and "공청회" in lower:
        lines.append("• 정부와 제12차 전기본 총괄위원회는 <b>다음 달부터 신규 원전 확대와 2040년 석탄발전 폐지 등을 공론화</b>할 예정")

    if "대형원전 2기" in lower and "smr" in lower and "1기" in lower:
        lines.extend([
            "",
            "<b>이미 정해진 원전과 새로 검토하는 원전을 구분</b>",
            "• 제11차 전기본의 <b>대형원전 2기 + 소형모듈원전 1기</b>는 기존 확정 계획",
        ])
        if all(x in lower for x in ("영덕", "기장", "2037", "2038", "2035")):
            lines.append("• 기사 기준 예정지는 대형원전 2기 <b>경북 영덕</b>, 소형모듈원전 1기 <b>부산 기장</b>; 준공 예상은 소형모듈원전 2035년, 대형원전 2037·2038년")

    if "팹 4기" in lower and _has_any(lower, "원전을 더", "신규 원전"):
        lines.extend([
            "",
            "<b>이번에 새로 열린 가능성</b>",
            "• 김성환 장관은 호남 반도체 산단이 당초 <b>팹 4기보다 더 커지면 추가 원전 등 추가 대책을 검토</b>해야 한다고 언급",
        ])
        if "한빛 원전" in lower and "2개" in lower:
            lines.append("• 장관은 <b>한빛 원전에 2기를 더 지을 수 있는 부지</b>가 있다고 구체적으로 언급했지만, 이는 아직 신규 2기 건설 확정이 아니라 검토 가능성")

    if "최대 9기" in lower or "9기의 팹" in lower:
        lines.append("• 호남 산단 <b>최대 9개 팹</b> 가능성은 기사에 소개된 업계 관측으로, 정부 확정 물량과는 구분해야 함")

    if "2040" in lower and _has_any(lower, "석탄발전 폐지", "석탄발전 중단", "석탄발전 폐지 로드맵"):
        lines.extend([
            "",
            "<b>석탄을 없애면 생기는 문제</b>",
            "• 2040년까지 석탄발전을 단계적으로 폐지하면 <b>폐지 시점과 대체 발전소 준공 시점 사이의 발전 공백</b>을 막아야 함",
            "• 동시에 석탄발전 지역의 고용·지역경제를 옮기는 <b>정의로운 전환</b>까지 전기본과 함께 풀어야 함",
        ])

    if _has_any(lower, "1사 통합안", "발전공기업 5사"):
        lines.append("• 석탄발전 비중 축소와 함께 발전공기업 5사 재편도 논의 중이며, 기사상 <b>1사 통합안은 연구용역 권고 단계</b>로 최종 확정은 아님")

    if _has_any(lower, "lng 발전", "가스발전"):
        lines.extend([
            "",
            "<b>LNG가 왜 다시 거론되나</b>",
            "• LNG는 원전보다 건설기간이 짧고 출력 조절이 쉬워 <b>재생에너지의 간헐성과 탈석탄 공백을 메우는 보완전원</b>으로 검토",
            "• 다만 가스발전도 탄소를 배출하므로 장기적으로는 감축·수소화·비상전원화가 필요하다는 것이 정부의 방향",
        ])
        if "열 스팀" in lower and "호남" in lower:
            lines.append("• 호남 반도체 산단은 공정용 열·스팀 수요 때문에 <b>LNG 발전소 건설 가능성도 열어둔 상태</b>")

    if "10월" in lower and "정부안" in lower and "연내" in lower:
        lines.extend([
            "",
            "<b>앞으로 시간표</b>",
            "• 다음 달부터 신규 원전·탈석탄·전력시장·송변전 계획 토론 → <b>10월 정부안</b> → 국회 보고 등 절차 → <b>연내 제12차 전기본 확정</b>",
        ])

    lines.extend([
        "",
        "<b>쉽게 풀면</b>",
        "전력수요는 늘고 석탄은 없애야 하므로 <b>재생에너지 + 기존·신규 원전 + 일정 기간 LNG</b>를 어떤 비율과 일정으로 조합할지가 이번 전기본의 핵심. 추가 원전은 아직 확정이 아니라 공론화·검토 단계이고, 가장 먼저 볼 것은 <b>신규 원전 기수·부지, LNG 신규 용량, 석탄 폐지 연도별 물량, 10월 정부안</b>임",
    ])
    return lines


def interpret_article_body(row: dict[str, Any], body: str, error: str) -> str:
    if row.get("_plan_policy"):
        return _plan_lines(row)
    if row.get("_solar_facts"):
        return "\n".join(["<b>공식 태양광·계약시장 핵심 변화</b>"] + [html.escape(x) for x in solar.lines(row["_solar_facts"])])
    if row.get("event_key") == PRESIDENT_NUCLEAR_REVIEW_KEY and body:
        lines = [
            "<b>대통령 원전 정책 선행경보</b>",
            "• 기존 원전 건설계획은 유지하되 전력수요와 감당 가능한 여건을 고려해 추가 원전 건설도 검토할 수 있다는 대통령 발언.",
            "• 이번 발언은 신규 원전 기수·용량·부지의 확정이 아니며, 재생에너지 확대 기조와 국민 의견 수렴 절차를 유지.",
            "• 다음 확인: 원전 공론화 권고 → 제12차 전기본 정부안의 추가 원전 기수·용량 → 최종 확정 → 입지·인허가·발주.",
        ]
        if any(x in body for x in ("대형 원전 2기", "대형원전 2기", "원전 2기")):
            lines.insert(2, "• 제11차 전기본에 이미 반영된 대형 원전 2기는 이번 추가 건설안과 별개.")
        if "350만평" in body or "350만 평" in body:
            lines.append("• 호남 반도체 부지 약 350만 평 및 전력·용수 지원 발언은 정부 지원 의지이며 개별 설비 발주 확정은 아님.")
        return "\n".join(lines)
    if not body:
        title = watch.norm(str(row.get("title", ""))).lower()
        key = semantic_event_key(row)
        lines = [
            "<b>원문 본문 해석</b>",
            f"원문 본문 직접 확인 실패 ({html.escape(error or '접근 제한')})",
        ]
        if key in {
            "12th-plan|honam-semiconductor|four-fab-6.3gw-water65-supply",
            "12th-plan|honam-semiconductor|nine-fab-14gw-grid-review",
        }:
            lines.extend([
                "• 제목에서 직접 확인되는 범위: <b>팹 9기 가정 시 14GW 필요</b>·<b>전력망 계획 원점 점검</b>",
                "• 9기 자체는 확대 가정이므로 확정 팹 수로 표현하지 않음",
            ])
        elif key == "12th-plan|schedule|government-draft-delay":
            lines.append("• 제목에서 직접 확인되는 범위만 표시: <b>12차 전기본 정부안 일정 지연</b>")
        else:
            lines.append("임의 해석 생략")
        return "\n".join(lines)

    specialized = (
        _interpret_aidc_power_cut(body)
        or _interpret_datacenter_demand(body)
        or _interpret_honam_semiconductor_infra(body)
        or _interpret_grid_innovation(body)
        or _interpret_nuclear_deliberation(body)
        or _interpret_nuclear_coal_lng(body)
        or _interpret_renewable(body)
    )
    lines = ["<b>원문 본문 해석</b>"]
    if specialized:
        lines.extend(specialized)
        investment = _investment_readthrough(row, body)
        if investment:
            lines.extend(["", *investment])
        return "\n".join(lines)

    extracted = _generic_extract(body)
    if extracted:
        lines.extend([
            "<b>원문에서 확인되는 핵심</b>",
            *[f"• {x}" for x in extracted],
            "",
            "<b>해석 상태</b>",
            "전용 해석 규칙이 없는 기사라 원문 핵심 문장만 추려 표시 — 원문에 없는 의미는 임의로 추가하지 않음",
        ])
    else:
        lines.append("원문 본문은 확인했지만 핵심 문장을 안전하게 추출하지 못해 임의 해석은 생략")
    return "\n".join(lines)


def verify_source_dates_before_notify(
    rows: list[dict[str, Any]],
    seen_ids: set[str],
    seen_events: dict[str, int],
) -> tuple[list[dict[str, Any]], set[str], dict[str, int]]:
    """원문이 오래된 자료인 경우 Google News 재색인만으로 새 알림을 보내지 않는다."""
    notify, next_ids, next_events = _ORIGINAL_SELECT_NOTIFY(rows, seen_ids, seen_events)
    checked: list[dict[str, Any]] = []
    journal=_delivery_journal()
    for row in notify:
        key=str(row.get("event_key",""))
        if _ambiguous_event(journal,key,semantic_event_level(row)):
            _restore_unsent_event(row,seen_ids,seen_events,next_ids,next_events)
            if _PRESIDENT_SOURCE_ERRORS is not None:_PRESIDENT_SOURCE_ERRORS.append("텔레그램 응답 미확인, 자동 재전송 보류: "+key)
            print("energy_pending_receipt_quarantined=true event="+key)
            continue
        if row.get("_solar_facts") or row.get("_plan_policy"):
            checked.append(row)
            continue
        if row.get("event_key") == PRESIDENT_NUCLEAR_REVIEW_KEY:
            verified = _president_verified_members(row)
            if not verified:
                _restore_unsent_event(row, seen_ids, seen_events, next_ids, next_events)
                if _PRESIDENT_SOURCE_ERRORS is not None:
                    _PRESIDENT_SOURCE_ERRORS.append("대통령 추가원전 발언: 공식 원문 또는 독립 보도 2개 본문·게시일 검증 부족")
                print("president_nuclear_review_held=true reason=original_crosscheck_incomplete")
                continue
            # Use only verified publishers when the existing renderer describes source status.
            representative = max(verified, key=lambda x: (bool(x.get("official")), len(x.get("_original_body", ""))))
            selected = dict(row, **{k: v for k, v in representative.items()
                                    if k not in ("event_key", "members")})
            selected["event_key"] = PRESIDENT_NUCLEAR_REVIEW_KEY
            selected["members"] = verified
            selected["evidence_publishers"] = [v["publisher"] for v in verified]
            selected["evidence_count"] = len(verified)
            selected["plan_stage"] = "대통령 발언·조건부 검토"
            selected["stage"] = 8
            selected["category"] = "원전·전원믹스"
            checked.append(selected)
            print(f"president_nuclear_review_verified=true source_count={len(verified)}")
            continue
        evidence: dict[str, str] = {}
        resolved, body, error = fetch_article_body(str(row.get("url", "")), evidence)
        key = str(row.get("event_key", ""))
        if key == "12th-plan|aidc-demand|proposed-3to4gw-cut":
            import re
            normalized = " ".join(str(body or "").lower().split())
            numeric_cut = bool(re.search(r"3\s*[~～∼-]\s*4\s*(?:gw|기가와트)", normalized))
            evidence_ok = (
                len(normalized) >= 350
                and any(x in normalized for x in ("데이터센터", "aidc"))
                and any(x in normalized for x in ("전력수요", "전력 수요"))
                and "7.9" in normalized
                and numeric_cut
                and any(x in normalized for x in ("검토", "논의", "추진"))
            )
            if not evidence_ok:
                # 수집장애·본문 없는 기사로 송출하지 않고, 중복키도 소비하지 않는다.
                if key in seen_events:
                    next_events[key] = seen_events[key]
                else:
                    next_events.pop(key, None)
                for member in row.get("members") or [row]:
                    member_id = str(member.get("id", ""))
                    if member_id and member_id not in seen_ids:
                        next_ids.discard(member_id)
                print("aidc_power_cut_held=true reason=insufficient_original_text retained_for_retry=true")
                continue
        # Check stale originals before other validation to preserve the existing
        # reindex suppression semantics. Actual release must be verified, not
        # inferred from a future-tense headline.
        age = verified_age_days(evidence)
        if key in ("12th-plan|government-draft","12th-plan|final"):
            if error or not evidence.get("published") or not _actual_plan_release(body,key):
                _restore_unsent_event(row,seen_ids,seen_events,next_ids,next_events)
                if _PRESIDENT_SOURCE_ERRORS is not None:
                    _PRESIDENT_SOURCE_ERRORS.append("전기본 실제 공개/확정 원문 미확인: "+str(row.get("title",""))[:100])
                print("energy_plan_actual_release_held=true key="+key)
                continue
        if key=="12th-plan|forum" and (error or not _generic_extract(body)):
            _restore_unsent_event(row,seen_ids,seen_events,next_ids,next_events)
            if _PRESIDENT_SOURCE_ERRORS is not None:_PRESIDENT_SOURCE_ERRORS.append("전기본 토론회 본문·정책변화 미확인")
            print("energy_plan_forum_held=true")
            continue
        modified = parse_timestamp(evidence.get("modified", ""))
        modified_age_hours = None
        if modified is not None:
            from datetime import datetime, timezone
            modified_age_hours = (datetime.now(timezone.utc) - modified).total_seconds() / 3600
        # 기사 발견 후 96시간이 지났다는 이유만으로 실제 신규 정책을 버리지 않는다.
        # 과거 자료 재색인 방어는 30일 기준이며, 개정일이 최근이면 통과시킨다.
        stale_cutoff_hours = max(watch.MAX_AGE_HOURS, 30 * 24)
        if age is not None and age * 24 > stale_cutoff_hours and (
            modified_age_hours is None or modified_age_hours > stale_cutoff_hours
        ):
            print(
                f"energy_original_stale_suppressed=true key={row.get('event_key', '')} "
                f"published={original_korean_date(evidence.get('published', ''))}"
            )
            continue
        # A generic headline or photo caption cannot establish a policy change.
        if key.startswith("12th-plan|fact|") and (error or not evidence.get("published") or not _generic_extract(body)):
            _restore_unsent_event(row,seen_ids,seen_events,next_ids,next_events)
            if _PRESIDENT_SOURCE_ERRORS is not None:_PRESIDENT_SOURCE_ERRORS.append("전기본 원문 핵심사실 검증 보류: "+str(row.get("title",""))[:100])
            print("energy_generic_original_held=true key="+key)
            continue
        checked_row = row.copy()
        checked_row["_timeline_evidence"] = evidence
        checked_row["_original_body"] = body
        checked_row["_original_url"] = resolved
        checked_row["_original_fetch_error"] = error
        if not evidence.get("published"):
            print(
                f"energy_publication_unverified=true key={row.get('event_key', '')} "
                "RSS pubDate는 발표일로 표시하지 않음"
            )
        checked.append(checked_row)
    # main() renders only five rows. Never consume a sixth unseen notification.
    for deferred in checked[5:]:
        _restore_unsent_event(deferred, seen_ids, seen_events, next_ids, next_events)
        print(f"energy_notify_deferred=true key={deferred.get('event_key', '')}")
    return checked[:5], next_ids, next_events


def _replace_in_row(body: str, title_marker: str, before: str, after: str) -> str:
    start = body.find(title_marker)
    if start < 0:
        return body
    pos = body.find(before, start)
    if pos < 0:
        return body
    return body[:pos] + after + body[pos + len(before):]


def render_with_linked_source(rows: list[dict[str, Any]]) -> str:
    body = _ORIGINAL_RENDER(rows)
    for idx, row in enumerate(rows[:5], 1):
        original_url = str(row.get("url", ""))
        evidence = dict(row.get("_timeline_evidence") or {})
        if "_original_body" in row:
            resolved_url = str(row.get("_original_url") or original_url)
            article_body = str(row.get("_original_body") or "")
            fetch_error = str(row.get("_original_fetch_error") or "")
        else:
            resolved_url, article_body, fetch_error = fetch_article_body(original_url, evidence)

        shown_title = watch.display_title(str(row.get("title", "")), str(row.get("publisher", "")))
        title_marker = f"<b>{idx}. {html.escape(shown_title)}</b>"
        publisher = html.escape(str(row.get("publisher", "")))
        original_escaped = html.escape(original_url, quote=True)
        resolved_escaped = html.escape(resolved_url or original_url, quote=True)
        if publisher and (resolved_url or original_url):
            source_line = f"<b>출처</b>  {publisher}"
            linked_source_line = f'<b>출처</b>  <a href="{resolved_escaped}"><b>{publisher}</b></a>'
            body = _replace_in_row(body, title_marker, source_line, linked_source_line)

            link_label = "공식 원문 보기" if row.get("official") else "기사 원문 보기"
            standalone_link = f'\n<a href="{original_escaped}"><b>{link_label}</b></a>'
            body = _replace_in_row(body, title_marker, standalone_link, "")

        # 날짜의 이름 자체를 증거 수준에 맞게 쓴다. RSS 색인일은 게시일이 아니다.
        published_date = watch.korean_date(str(row.get("published", "")))
        old_date = f"<b>발표일</b>  {html.escape(published_date)}"
        timeline = []
        if evidence.get("published"):
            timeline.append(f"<b>원문 게시일</b>  {original_korean_date(evidence['published'])}")
            if evidence.get("modified"):
                timeline.append(f"<b>원문 수정일</b>  {original_korean_date(evidence['modified'])}")
            if published_date != original_korean_date(evidence["published"]):
                timeline.append(f"<b>검색 노출일(게시일과 다름)</b>  {published_date}")
        else:
            timeline.append("<b>원문 게시일</b>  확인 불가")
            timeline.append(f"<b>검색 노출일(발표일 아님)</b>  {published_date}")
        if evidence.get("event") and evidence.get("event_label"):
            timeline.append(
                f"<b>{html.escape(evidence['event_label'])}</b>  {original_korean_date(evidence['event'])}"
            )
        if evidence.get("effective"):
            timeline.append(f"<b>법령 시행일</b>  {original_korean_date(evidence['effective'])}")
        body = _replace_in_row(body, title_marker, old_date, "\n".join(timeline))

        explanation = interpret_article_body(row, article_body, fetch_error)
        marker = "\n<b>투자 판단 포인트</b>"
        row_start = body.find(title_marker)
        marker_pos = body.find(marker, max(row_start, 0))
        if marker_pos >= 0:
            body = body[:marker_pos] + f"\n{explanation}\n" + body[marker_pos:]

    return body


def collect_with_verified_aidc_reference() -> tuple[list[dict[str, Any]], list[str]]:
    global _PRESIDENT_SOURCE_ERRORS
    from urllib.parse import quote_plus
    # Scope the extra feeds to this dedicated runner, retaining original feeds unchanged.
    additional = tuple(
        {"name": src["name"], "official": src["official"],
         "url": "https://news.google.com/rss/search?q=" + quote_plus(src["query"]) + "&hl=ko&gl=KR&ceid=KR:ko"}
        for src in _PRESIDENT_NUCLEAR_SEARCHES
    )
    # Restrict additional queries to the new signal; avoid admitting unrelated rows
    # into the broad energy mix collection by using the original collector separately.
    rows, errors = _ORIGINAL_COLLECT()
    _PRESIDENT_SOURCE_ERRORS = errors
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    extra = []
    for src in additional:
        try:
            response = requests.get(src["url"], headers=_HEADERS, timeout=12)
            response.raise_for_status()
            parsed = watch.parse_rss(response.text, src["name"], src["official"])
            for item in parsed:
                published = watch.parse_date(str(item.get("published", "")))
                if (
                    _president_nuclear_headline(str(item.get("title", "")))
                    and published is not None
                    and -1 <= (now - published.astimezone(timezone.utc)).total_seconds() / 3600 <= watch.MAX_AGE_HOURS
                ):
                    extra.append(item)
        except Exception as exc:
            errors.append(f"{src['name']}: {type(exc).__name__}")
    # Known Nov 29 direct articles cover a missing Google News index. They still
    # pass the same live two-source body/date verification before any notification.
    for publisher, url, title, published in _PRESIDENT_REFERENCES:
        stamp = watch.parse_date(published)
        if stamp is not None and timedelta(0) <= now - stamp <= timedelta(hours=watch.MAX_AGE_HOURS):
            extra.append({
                "id": watch.digest("president-nuclear-review|" + url), "title": title,
                "publisher": publisher, "source": "직접 원문 복구", "official": False,
                "url": url, "published": published, "category": "원전·전원믹스",
                "plan_stage": "대통령 발언·조건부 검토", "stage": 8,
            })
    existing_target = []
    remaining = []
    for row in rows:
        if row.get("event_key") == PRESIDENT_NUCLEAR_REVIEW_KEY:
            existing_target.extend(row.get("members") or [row])
        else:
            remaining.append(row)
    combined = existing_target + extra
    if combined:
        for item in combined:
            item["stage"] = 8
            item["plan_stage"] = "대통령 발언·조건부 검토"
        rows = remaining + watch.collapse_events(combined)
        rows.sort(key=lambda x: int(x.get("stage", 0)), reverse=True)
    else:
        rows = remaining
    # Google News 검색누락에 대비한 2026-10-23 실제 보도 원문.
    # 보도일 기준 96시간 한정이며 본문 검증 실패 시 송출/seen 기록 모두 보류한다.
    from datetime import datetime, timedelta, timezone
    event_time = datetime(2026, 10, 23, 8, 47, tzinfo=timezone.utc)
    age = datetime.now(timezone.utc) - event_time
    if timedelta(0) <= age <= timedelta(hours=watch.MAX_AGE_HOURS):
        reference = {
            "id": watch.digest("mk-12184442|2026-10-23"),
            "title": "AI 키운다더니…정부 전력계획 반토막 - 매일경제",
            "publisher": "매일경제",
            "source": "국내 주요 언론",
            "official": False,
            "url": "https://www.mk.co.kr/news/all/12184442",
            "published": "Fri, 23 Oct 2026 08:47:00 GMT",
            "category": "전력수요 전망",
            "plan_stage": "보도·검토",
            "stage": 5,
        }
        key = semantic_event_key(reference)
        if not any(str(row.get("event_key")) == key for row in rows):
            reference["event_key"] = key
            reference["members"] = [reference]
            rows.append(reference)
    solar_rows, solar_errors = solar.collect()
    errors.extend(solar_errors)
    for item in solar_rows:
        item["members"] = [dict(item)]
        item["evidence_publishers"] = [item["publisher"]]
    # Targeted auctions must never escape the official-source gate via the old
    # RSS route. Preserve other members of a collapsed renewable-energy event.
    kept=[]; plan_candidates=[]
    local_now=now.astimezone(watch.KST)
    for item in rows:
        members=item.get("members") or [item]
        remaining=[]
        for m in members:
            title=str(m.get("title",""))
            if solar.auction_title(title):continue
            if _jan_mirror_kind(m,local_now):continue
            key=semantic_event_key(m)
            if _plan_candidate(title) or (key in ("12th-plan|government-draft","12th-plan|final") and ("전기본" in title or "전력수급기본계획" in title)):
                plan_candidates.append(m);continue
            remaining.append(m)
        if len(remaining)==len(members):kept.append(item)
        elif remaining:kept.extend(watch.collapse_events(remaining))
    # Known correction / missing milestones get a dedicated direct-source route.
    # Do not silently turn the same forecast headline into a government draft.
    prior=watch.load_state().get("seen_events",{})
    plan_rows=_known_plan_rows(now.astimezone(watch.KST),prior,errors)
    plan_rows.extend(_new_plan_rows(plan_candidates,now.astimezone(watch.KST),prior,errors))
    journal=_delivery_journal()
    jan_rows=_jan_policy_rows(local_now,prior,errors,journal)
    correction_rows=_workforce_correction_rows(local_now,prior,errors,journal)
    rows = jan_rows + correction_rows + plan_rows + solar_rows + kept
    return rows, errors


def _delivery_report(row):
    # Structured facts are already verified. Do not wrap them again in a
    # generic headline/interpretation template with duplicate conclusions.
    if row.get("_plan_policy"):
        f=row["_plan_policy"]
        ev=row.get("_timeline_evidence",{})
        pub=ev.get("published") or ""
        title=html.escape(str(row["title"]))
        stage=html.escape(str(row["plan_stage"]))
        day=html.escape(str(f["event_day"]))
        date_text=original_korean_date(pub) if pub else "원문 게시일 미확인"
        return "\n".join(["<b>한국 전기본·전원믹스 | "+title+"</b>",
            "<b>핵심 판정</b> "+stage,
            "사건일 "+day+" · 원문 게시일 "+html.escape(date_text),"",_plan_lines(row)])+"\n"
    return render_with_linked_source([row])


def render_for_delivery(rows):
    import hashlib,json
    from pathlib import Path
    manifest=[]
    for i,row in enumerate(rows[:5],1):
        report=_delivery_report(row)
        k=semantic_event_key(row)
        checkpoint=watch.next_checkpoint(str(row.get("plan_stage","")),str(row.get("category","")))
        charts=visual.render(row,report,watch.OUT_DIR/f"korea_energy_mix_visual_{i}",checkpoint)
        for chart in charts:chart["sha256"]=hashlib.sha256(Path(chart["path"]).read_bytes()).hexdigest()
        manifest.append({"key":k,"level":semantic_event_level(row),"report":report,"charts":charts,
                         "member_ids":[str(x.get("id")) for x in row.get("members") or [row] if x.get("id")]})
    p=watch.OUT_DIR/"korea_energy_mix_visual_manifest.json"
    p.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    watch.set_output("manifest_path",str(p))
    return "\n\n".join(entry["report"].strip() for entry in manifest)+"\n"


def main() -> int:
    watch.topic_match = headline_match
    watch.collect = collect_with_verified_aidc_reference
    watch.event_key = semantic_event_key
    watch.event_level = semantic_event_level
    watch.select_notify_rows = verify_source_dates_before_notify
    watch.render = render_for_delivery
    return watch.main()


if __name__ == "__main__":
    raise SystemExit(main())
