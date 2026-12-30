"""Article-bound transformer exposure analysis, never an enacted export restriction."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
import hashlib
import re

PREFIX = "cn-transformer-risk:"
RECOVERY = {
    "https://www.yna.co.kr/view/AKR20261230028600009": "연합뉴스",
    "https://n.news.naver.com/article/138/0002253791": "디지털데일리",
}


def candidate(title):
    return bool(re.search(r"중국|中", title) and re.search(r"변압기", title)
                and re.search(r"보복|반격|대응|공급망|수출.*(?:통제|제한)", title))


def recovery(now):
    # Recover the requested story only while it can still be fresh. RSS discovery
    # remains active independently of this one-time fallback.
    return RECOVERY if dt.date(2026, 12, 30) <= now.date() <= dt.date(2027, 1, 1) else {}


def supported_fact(key):
    return bool(re.fullmatch(PREFIX + r"(?:scenario|(?:capacity|imports|us-share):\d+(?:\.\d+)?|"
                             r"exports:(?:global|us):20\d\d:1-\d{1,2}:\d+(?:\.\d+)?)", key))


def describe(item, facts):
    item["supply_profile"]["details"] = [
        note for key, note in item["transformer_fact_details"].items() if key in facts
    ]
    item["supply_impact_evidence_sha256"] = {
        key: value for key, value in item["supply_impact_evidence_sha256"].items() if key in facts
    }


def extract(event, url, source, title, body, published, now, already_seen):
    if not candidate(title) or not dt.timedelta(0) <= now - published <= dt.timedelta(hours=48):
        return
    text = " ".join(body.split())
    if re.search(r"정정보도|사실무근|오보|부인했|반박했|근거가?\s*없", text):
        return
    rows = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", body) if s.strip()]
    if not re.search(r"SCMP|사우스차이나모닝포스트|전문가|연구원|애널리스트", text):
        return
    scenario = next((s for s in rows if re.search(r"변압기", s)
                     and re.search(r"카드|수단|선택지|압박", s)
                     and re.search(r"분석|전망|언급|주장", s)
                     and re.search(r"수\s*있|가능성|거론", s)
                     and not re.search(r"아니|않|무관|앞서|당시|지난해", s)), None)
    if not scenario or not re.search(r"중국|中", text) or not re.search(r"보복|반격|대응|압박", text):
        return
    facts, details = {}, {}

    def add(key, note, evidence):
        key = PREFIX + key
        facts[key] = hashlib.sha256(evidence.encode()).hexdigest()
        details[key] = note

    add("scenario", "성격: 전문가가 제시한 보복 가능성입니다. 중국 정부의 변압기 수출금지 발표가 아닙니다.", scenario)
    number = r"(\d+(?:\.\d+)?)\s*%"
    patterns = (
        ("capacity", r"(?:전\s*세계|글로벌)\s*(?:변압기\s*)?생산\s*능력(?:의|에서)?\s*(?:약\s*)?" + number,
         "중국의 세계 변압기 생산능력 비중: 약 {}% (기사 인용 통계)."),
        ("imports", r"변압기\s*수요(?:의|에서)?\s*(?:약\s*)?" + number + r"(?:가량|정도)?(?:를|을|가|는)?\s*수입에\s*의존",
         "미국의 변압기 수입 의존도: 약 {}%. 모든 수입국을 합친 수치이며 중국산 비중이 아닙니다."),
        ("us-share", r"중국(?:산|의)\s*(?:미국|美)\s*변압기\s*시장\s*점유율(?:은|이)?\s*(?:약\s*)?" + number,
         "중국의 미국 변압기 시장 점유율: 약 {}%. 세계 생산능력 비중과 구분해야 합니다."),
    )
    for kind, pattern, template in patterns:
        for index, row in enumerate(rows):
            match = re.search(pattern, row)
            context = " ".join(rows[max(0, index - 1):index + 1])
            if not match or re.search(r"잘못|아니|않|정정|허위", row):
                continue
            if kind == "capacity" and not re.search(r"중국|CEC", row):
                continue
            if kind == "imports" and not re.search(r"미국", row):
                continue
            value = Decimal(match[1])
            if not 0 <= value <= 100:
                continue
            value = format(value.normalize(), "f")
            add(kind + ":" + value, template.format(value), context)
            break
    if not all(any(key.startswith(PREFIX + kind + ":") for key in facts) for kind in ("capacity", "imports")):
        return
    # Preserve a period and geography for growth rates, not a bare percentage.
    if re.search(r"올해\s*1\s*[~∼～-]\s*7월\s*중국의\s*변압기\s*수출액", text):
        for destination, months, pattern in (
            ("global", 7, r"올해\s*1\s*[~∼～-]\s*7월\s*중국의\s*변압기\s*수출액[^.]{0,35}?" + number + r"\s*(?:증가|급증)"),
            ("us", 2, r"1\s*[~∼～-]\s*2월[^.]{0,12}?대미\s*수출(?:은|이)?\s*" + number + r"\s*(?:늘|증가|급증)"),
        ):
            match = re.search(pattern, text)
            if match:
                value = format(Decimal(match[1]).normalize(), "f")
                label = "전체 수출액" if destination == "global" else "대미 수출"
                add(f"exports:{destination}:{published.year}:1-{months}:{value}",
                    f"기사 인용 수출 흐름: {published.year}년 1~{months}월 중국 변압기 {label} {value}% 증가. 현재 수출 중단을 뜻하지 않습니다.", match[0])
    fresh = {key for key in facts if not already_seen("supply:impact-fact:" + key)}
    if not fresh:
        return
    attribution = "SCMP를 인용한 " if re.search(r"SCMP|사우스차이나모닝포스트", text) else ""
    item = event("transformer-risk", published.date(), source, url,
                 "중국 변압기, 대미 보복 수단 거론 · 수출통제 결정 아님",
                 attribution + source + " 보도에서 전문가가 변압기를 미국에 대한 압박 수단으로 거론했습니다. "
                 "데이터센터 전력설비의 공급 집중도와 수입 의존도를 점검할 사안입니다.",
                 [], [f"{published:%Y년 %m월 %d일 %H:%M} KST 기사 등록 · 정책 의결일·시행일 아님",
                      "변압기 수출통제 결정·대상품목·시행일은 이 보도로 확인되지 않았습니다."],
                 "중국 상무부의 품목별 공고·수출허가와 실제 납기·가격 변화입니다. 국내 업체 수주·수혜 확정으로 해석하지 않습니다.",
                 reported=True)
    item.update(published_kst=published.isoformat(), published_precision="time", transformer_supply_analysis=True,
                transformer_fact_details=details, supply_impact_evidence_sha256=facts,
                supply_analysis=True, supply_impact_facts=sorted(fresh))
    return item
