"""Evidence for university exposure to China's legged-robot export controls."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from urllib.parse import urlsplit

try:
    import khs_china_robot_export_control as china
    from khs_article_detail import titles_align, trim_article_footer
except ImportError:
    from scripts import khs_china_robot_export_control as china
    from scripts.khs_article_detail import titles_align, trim_article_footer


KST = dt.timezone(dt.timedelta(hours=9))
FEEDS = {
    "https://www.chosun.com/arc/outboundfeeds/rss/category/economy/?outputType=xml",
    "https://www.chosun.com/arc/outboundfeeds/rss/category/international/?outputType=xml",
}
PUBLISHER = "https://www.chosun.com/economy/tech_it/2026/12/25/GP3VIASM7VBDXN4PZQL5SCTUKI/"
NAVER = "https://n.news.naver.com/article/023/0004017482"
INTERVIEW = ("https://autonomousfuture.co/news/us-labs-chinese-humanoid-robots-risk-falling-behind-"
             "uc-san-diego-professor-usd-1-million-unitree-agibot/")
MIRRORS = (PUBLISHER, NAVER)
PREFIX = "cn-robot-labs:"
BASE_FACTS = {"us-share:80", "us-cost:10", "kr-hardware:13:92.3", "kr-software:13:84.6"}
MAX_AGE = dt.timedelta(hours=48)


def candidate(title):
    return (bool(re.search(r"휴머노이드|로봇", title))
            and bool(re.search(r"중국|中|유니트리|애지봇", title))
            and bool(re.search(r"수출|통제|규제|허가|조달|의존|대체|구매비|연구비|공급망", title)))


def recovery_due(now, seen):
    # An RSS listing may roll off before a retry. Do not replay an old article.
    start = dt.datetime(2026, 12, 25, 0, 39, tzinfo=KST)
    return dt.timedelta() <= now - start <= MAX_AGE and not all(seen(PREFIX + f) for f in BASE_FACTS)


def publisher_article(raw, url, listing, now, plain):
    """Read the publisher's embedded article, never other cards on the page."""
    address = urlsplit(url)
    match = re.fullmatch(r"/(?:economy|international)/[^/]+/(\d{4}/\d\d/\d\d)/([A-Z0-9]{26})/", address.path)
    marker = re.search(r"\bFusion\.globalContent\s*=\s*", raw)
    if not match or not marker or address.netloc != "www.chosun.com":
        raise ValueError("missing publisher document")
    data, _ = json.JSONDecoder().raw_decode(raw, marker.end())
    if (data.get("canonical_website") != "chosun" or data.get("canonical_url") != address.path
            or data.get("_id") != match[2]):
        raise ValueError("publisher identity mismatch")
    title = plain(data["headlines"]["basic"])
    body = trim_article_footer("\n".join(plain(p["content"]) for p in data["content_elements"]
                                         if p.get("type") == "text" and p.get("content")))
    stamp = dt.datetime.fromisoformat(data["first_publish_date"].replace("Z", "+00:00"))
    if (not stamp.tzinfo or stamp > now or stamp.astimezone(KST).strftime("%Y/%m/%d") != match[1]
            or not title or not titles_align(listing or title, title) or len(body) < 180):
        raise ValueError("unverified publisher article")
    return title, body, stamp.astimezone(KST)


def interview_verified(article):
    if not article:
        return False
    title, body, stamp = article
    return (stamp.date() == dt.date(2026, 12, 1) and "US labs" in title and "Chinese humanoid" in title
            and all(term in body for term in (
                "Henrik Christensen", "University of California San Diego",
                "60-80% of academic humanoid research in the US uses Chinese humanoid platforms",
                "Atlas (Boston Dynamics) and Digit (Agility) would be close to an order of magnitude more expensive",
            )))


_NEGATED = re.compile(r"사실무근|사실이\s*아니|근거가?\s*없|오보|허위|반박|부인|정정|아니라|않았|아니다|철회")
_PERCENT = r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*%"
_US = re.compile(r"미국(?:의|내)?\s*(?:주요\s*)?대학")
_CHINESE = re.compile(r"중국산|중국\s*업체|유니트리|애지봇")


def _number(pattern, text, limit):
    found = re.findall(pattern, text)
    if len(found) == 1 and 0 < float(found[0]) <= limit:
        return f"{float(found[0]):g}"
    return ""


def evidence(title, body):
    """Keep a percentage with its population and a multiple with its comparison."""
    if not candidate(title) or _NEGATED.search(title) or re.search(r"정정\s*보도|사실무근|보도를\s*철회", body):
        return {}
    sentences = [" ".join(x.split()) for x in re.split(r"(?<=[.!?。])\s+|\n+", body)]
    if not any(("중국" in s or "中" in s) and re.search(r"로봇|휴머노이드", s)
               and re.search(r"수출\s*(?:통제|제한|허가|규제)", s) and not _NEGATED.search(s)
               for s in sentences):
        return {}
    facts = {}
    for i, line in enumerate(sentences):
        if not 15 <= len(line) <= 360 or _NEGATED.search(line):
            continue
        prev = sentences[i-1] if i and not _NEGATED.search(sentences[i-1]) else ""
        us = _US.search(line) and "휴머노이드" in line and "연구" in line and _CHINESE.search(line)
        if (us and re.search(r"기반|사용|활용|의존|이용", line)
                and re.search(r"추정|분석|최대|평가|추산", line)
                and not re.search(r"목표|성장률|연구비|증가율|감소율|국산화율|매출|영업이익", line)):
            share = _number(_PERCENT, line, 100)
            if share:
                facts["us-share:" + share] = line
        if re.search(r"미국산\s*(?:로봇|휴머노이드)?(?:으로|로)\s*(?:대체|교체|전환)", line):
            context = line if us else prev + " " + line
            cost = _number(r"(?:구매|구입)\s*(?:비용|비|가격)(?:이|가|은|는|만|도)?\s*(?:약|거의|최대)?\s*"
                           r"(\d{1,3}(?:\.\d+)?)\s*배", line, 100)
            if (cost and float(cost) > 1 and (us or re.search(r"이를|이들|중국산|해당\s*(?:장비|로봇)", line))
                    and _US.search(context) and _CHINESE.search(context)
                    and "휴머노이드" in context and "연구" in context
                    and re.search(r"추정|분석|추산|전망|예상|가까이", line)
                    and not re.search(r"감소|낮아|줄어|절감|저렴|개발비|연구비", line)):
                facts["us-cost:" + cost] = context
        if (re.search(r"산업통상부|산업부|산업통상자원부", line) and "조사" in line
                and "휴머노이드" in line and "중국산" in line and "하드웨어" in line):
            count = _number(r"대학\s*(\d{1,4})\s*(?:곳|개교)", line, 9999)
            hardware = _number(_PERCENT, line, 100)
            if not count or not hardware:
                continue
            facts[f"kr-hardware:{count}:{hardware}"] = line
            other = sentences[i+1] if i+1 < len(sentences) else ""
            if ("동작 제어" in other and "소프트웨어" in other and "미국산" in other
                    and not _NEGATED.search(other)):
                software = _number(_PERCENT, other, 100)
                if software:
                    facts[f"kr-software:{count}:{software}"] = line + " " + other
    # Conflicting figures in one story need review, not arbitrary selection.
    if len({k.split(":")[0] for k in facts}) < len(facts):
        return {}
    return {PREFIX + k: v for k, v in facts.items()}


def verified_facts(url, article, now):
    title, body, published = article
    if not dt.timedelta() <= now - published <= MAX_AGE or published.date() < china.ANNOUNCED:
        return {}
    facts = evidence(title, body)
    if url in MIRRORS and (published.date() != dt.date(2026, 12, 25)
                           or {k[len(PREFIX):] for k in facts} != BASE_FACTS):
        return {}
    return facts


def research_item(event, url, source, article, facts, official, interview):
    """An impact report is not a new rule. Require separate evidence for the legal context."""
    title, body, published = article
    if not facts or not china.detailed_scope_verified(official):
        return None
    if not re.search(r"本公告自2026年12月29日起正式实施", re.sub(r"\s+", "", china.extract_mofcom_article(official))):
        return None
    checked = interview_verified(interview) and url in MIRRORS
    dates = ["2026년 11월 30일: 중국 상무부·해관총서 제63호 공고"]
    links = [("중국 상무부 제63호", china.OFFICIAL_URL)]
    if checked:
        links.append(("UCSD 교수 인터뷰", INTERVIEW))
        dates.append("12월 1일: 미국 대학의 연구 장비 의존도·구매비 추정 인터뷰")
    dates.append("2026년 12월 29일: 공고상 시행일(중국 현지) · 개별 허가 여부는 별도")
    report_date = f"{published.year}년 {published.month}월 {published.day}일: {source} 분석 보도"
    dates.insert(-1 if published.date() < china.EFFECTIVE else len(dates), report_date)
    item = event("impact", published.date(), source, url, title, "", [], dates,
                 "연구용 소프트웨어의 허가 처리 기간, 대학의 조달 변경과 국산 장비 발주 여부입니다.",
                 links=links, reported=True)
    item.update(
        published_kst=published.isoformat(), published_precision="time",
        robot_research={
            "interview": checked,
            "platforms": any("유니트리" in v and "애지봇" in v for v in facts.values()),
            "upper": any("최대" in v or "~" in v for k, v in facts.items() if ":us-share:" in k),
            "shipments": bool(re.search(r"세계 휴머노이드(?:\(인간형 로봇\))? 출하량의 97%를 차지하는 중국", body)),
            "switching": all(t in body for t in ("기존 AI 모델과 학습 데이터", "추가로 학습", "시간과 비용")),
        },
        supply_impact_evidence_sha256={k: hashlib.sha256(v.encode()).hexdigest() for k, v in facts.items()},
    )
    return item


def describe(item, keys):
    """Rebuild both headline and copy after removing previously delivered assertions."""
    info = item["robot_research"]
    profile = item["supply_profile"]
    fields = {}
    for key in keys:
        name, *values = key.removeprefix(PREFIX).split(":")
        fields[name] = values
    details = []
    if "us-cost" in fields:
        ratio = fields["us-cost"][0]
        title = f"중국 로봇 수출통제…미 대학, 미국산 교체 시 구매비 약 {ratio}배 추정"
        core = ("미국 대학이 중국산 연구용 휴머노이드를 미국산으로 대체할 경우의 장비 가격 비교입니다. "
                "교체 의무가 생겼거나 전체 연구비가 그만큼 오른 것은 아닙니다.")
        if info["interview"]:
            details.append("비교 대상: UC 샌디에이고의 헨리크 크리스텐센 교수는 미국산 아틀라스와 디지트를 예로 들었습니다.")
    elif "us-share" in fields:
        title = "중국 로봇 수출통제…미 대학의 휴머노이드 연구 의존도"
        core = "미국 대학의 휴머노이드 연구에서 중국산 장비 의존도가 쟁점입니다."
    else:
        title = "중국 로봇 수출통제…국내 대학의 연구용 휴머노이드 공급망"
        core = "산업부 조사에 따르면 국내 대학의 휴머노이드 연구 장비는 해외 기술 의존도가 높습니다."
    if "us-share" in fields:
        value = fields["us-share"][0]
        platforms = "유니트리·애지봇 등 " if info["platforms"] else ""
        qualifier = "최대 " if info["upper"] else "약 "
        share = f"미국 대학 휴머노이드 연구의 {qualifier}{value}%가 {platforms}중국산 플랫폼을 이용한다는 추정입니다."
        if info["interview"]:
            share += " 교수 인터뷰의 추정 범위는 60~80%이며 전수조사 결과가 아닙니다."
        details.insert(0, "미국: " + share)
    survey = []
    for key, label in (("kr-hardware", "중국산 하드웨어"), ("kr-software", "미국산 동작 제어 소프트웨어")):
        if key in fields:
            n, pct = fields[key]
            survey.append(f"{label} {pct}%")
    if survey:
        details.append(f"한국: 기사에 인용된 산업부 조사(휴머노이드 보유 대학 {n}곳) 기준 " + ", ".join(survey) + "입니다.")
    if info["shipments"]:
        details.append("구분: 기사에 나온 중국 비중 97%는 세계 휴머노이드 출하량 기준입니다. 전체 로봇 시장 점유율은 아닙니다.")
    if info["switching"]:
        details.append("영향: 장비가 달라지면 기존 AI 모델과 데이터를 그대로 쓰기 어려워 재학습에 시간과 비용이 더 들 수 있습니다.")
    details += [
        "적용 대상: 중국은 특정 보행 로봇·전용 관절과 보행 로봇용 소프트웨어 4종, 기술 10종의 수출에 허가를 요구합니다. 전면 금지는 아닙니다.",
        "예외: 통제 제품으로 조합할 수 없는 단족·이족 완제품은 제외되지만 전용 시뮬레이션·모델 훈련 시스템까지 면제되지는 않습니다. 기초연구 예외는 동작·작업 제어 기술에 한정됩니다.",
    ]
    item["title"] = title
    profile.update(title=title, core=core, details=details)
