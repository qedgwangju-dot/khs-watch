#!/usr/bin/env python3
"""2026-10-04 전쟁 감시 최종 의미·중복·출처 귀속 게이트.

기존 수집/상태/Telegram 경로는 그대로 두고 마지막 판정층만 보강한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import os
import re
import urllib.parse

import war_peace_reconstruction_watch_diplomacy_flash as prev
import war_peace_reconstruction_watch_energy_ceasefire as energy_pause

watch = prev.watch
# 기존 Google News 수집 경로에 '11월 3일 전 이란 공격' 방향 변화만 보강한다.
# 일반 전쟁·종전 기사와 별도 전송 경로를 만들지 않는다.
MIDTERM_IRAN_QUERY = '(Trump OR 트럼프) (Iran OR 이란) (midterm OR 중간선거 OR "November 3" OR "11월 3일") (attack OR strike OR 공격 OR 유예) when:3h'
if MIDTERM_IRAN_QUERY not in watch.QUERIES:
    watch.QUERIES.insert(0, MIDTERM_IRAN_QUERY)
runner = prev.runner
base = prev.base
guard = prev.guard

_orig_emergency_marks = prev._emergency_marks
_orig_marks = prev._marks
_orig_korean_title = prev._korean_title
_orig_signals = prev._signals
_orig_score_item = watch.score_item
_orig_item_id = watch.item_id
_orig_topic_label = watch.topic_label
_orig_final_color = prev._final_item_color
_orig_verdict = guard._verdict
_orig_semantic_fix = prev._semantic_output_fix
_orig_verify_alert = runner.verify_alert
_orig_translate_ko = watch.translate_ko
_CHINA_TITLE_OVERRIDES = {}  # 현재 실행 동안에만 유지; 신규 상태파일 생성 없음


def translate_ko(title):
    """출처 귀속이 의미의 일부인 제목은 번역 단계에서 귀속 문구를 보존한다."""
    raw = str(title or "")
    low = raw.lower()
    # Run #977 translated a claim of capture as an obligation to capture.
    # Limit this override to the recorded headline's exact factual content.
    normalized = ' '.join(html.unescape(raw).split())
    if re.fullmatch(
        r'Russian strikes on Ukraine kill three as Moscow claims to capture (?:a |the )?village[.!]?',
        normalized, flags=re.I,
    ):
        return '러시아의 우크라이나 공격으로 3명 사망…러시아 측은 마을을 점령했다고 주장'
    # Run 1144: the translation connected the casualties to the service cuts.
    # The source headline reports the cuts and casualties alongside each other.
    service_cuts = re.fullmatch(
        r"Russian attacks cut power, heating and water hours before New Year['’]s ceasefire, "
        r"as (\d+) killed, (\d+) injured across Ukraine[.!]?",
        normalized, flags=re.I,
    )
    if service_cuts:
        killed, injured = service_cuts.groups()
        return (f'러시아 공격으로 전력·난방·수도 공급 차단… 우크라이나 전역에서 '
                f'{killed}명 사망·{injured}명 부상, 새해 휴전 몇 시간 전')
    if raw in _CHINA_TITLE_OVERRIDES:
        return _CHINA_TITLE_OVERRIDES[raw]
    china_stage = _china_fuel_stage({"title_original": raw, "description": ""})
    if china_stage:
        return _china_fuel_title({"title_original": raw}, china_stage)
    if (
        ("drones strike two ships" in low and "bulgaria" in low and "black sea" in low)
        or ("drone sinks ship off bulgaria" in low)
    ):
        return "불가리아 흑해 경제수역에서 드론 공격으로 상선 2척 피격, 이 중 1척 침몰 — 공격 주체는 공식 확인 전"
    if (
        "israel" in low
        and any(x in low for x in ("oct. 7", "oct 7", "october 7", "10월 7일"))
        and any(x in low for x in ("attack risk abroad", "attacks abroad", "terror threat", "terror risk", "해외 공격 위험", "해외 테러"))
        and any(x in low for x in ("anniversary", "주년"))
    ):
        return "이스라엘 국가안보회의, 10월 7일 3주년 전후 해외의 이스라엘인·유대인 대상 공격 위험 증가 경고 — 실제 공격 발생 아님"
    if (
        any(x in low for x in ("iran army", "iran amry", "이란군"))
        and any(x in low for x in ("preemptive attack", "preemptive strike", "선제 공격", "선제공격"))
        and any(x in low for x in ("if necessary", "if needed", "necessary", "필요한 경우", "필요시"))
    ):
        return "이란군, 필요할 경우 선제공격에 나설 수 있다고 경고 — 실제 공격 발생이 아닌 조건부 군사위협"
    if (
        "tanker crew rescued in black sea" in low
        and "attack set ship ablaze" in low
    ):
        return "러시아 교통부, 흑해에서 무인수상정 공격으로 화재가 난 유조선 승무원 23명 전원 구조됐다고 발표"
    if (
        ("iran must" in low or "iran" in low)
        and "enrichment" in low
        and any(x in low for x in ("vice president", "jd vance", "vance"))
        and any(x in low for x in ("end war", "end the war", "ending the war"))
    ):
        return "미국 부통령 JD Vance, 이란이 전쟁 종식을 원하면 우라늄 농축 능력을 의미 있게 감축해야 한다고 제시 — 미국 측 협상 조건, 합의 진전 아님"
    if (
        any(x in low for x in ("saudi-led coalition", "saudi coalition", "사우디 주도 연합군"))
        and any(x in low for x in ("riyadh", "리야드"))
        and any(x in low for x in ("intercepted", "intercept", "destroyed", "요격"))
        and any(x in low for x in ("houthi", "후티"))
    ):
        return "사우디 주도 연합군, 리야드 북쪽 상공서 후티 탄도미사일 요격 확인 — 후티의 리야드 공항 등 타격 주장은 사우디 확인 전"
    if (
        any(x in low for x in ("houthi", "후티"))
        and any(x in low for x in ("saudi", "사우디"))
        and any(x in low for x in ("rabigh", "라빅"))
        and any(x in low for x in ("refinery", "정유시설", "aramco", "아람코"))
    ):
        return "후티의 사우디 공항·라빅 Aramco 정유시설 공격 보도 — 공항 피해는 사우디 확인, 라빅 정유시설은 후티 주장 단계"
    if (
        ("tass calculations" in low or "tass calculation" in low)
        and "drone" in low and "2026" in low
    ):
        return "TASS 집계: 러시아가 2026년 최대 규모급 드론 공격을 받았다고 보도 — 세부 규모·피해는 독립 확인 필요"
    if (
        "russian" in low and ("poltava" in low or "odessa" in low or "odesa" in low)
        and ("radar" in low or "data center" in low)
        and any(x in low for x in ("hit", "strike", "struck", "attacked"))
    ):
        return "TASS: 러시아 국방부는 폴타바·오데사 등에서 우크라이나군 레이더·데이터센터를 타격했다고 주장 — 독립 확인 전"
    return _orig_translate_ko(raw)


watch.translate_ko = translate_ko


def _title(row):
    return prev._display_title_text(row)


def _text(row):
    return prev._text(row)


# 중국 정제연료 수출: 원유 생산·중동 공격·전망성 발언과 분리해 판정한다.
# 업계 인용 수출승인 보도는 정부 공식 공표·실제 선적·통관 자료와 다르다.
CHINA_FUEL_MARKS = {
    "report": "중국정제연료수출재개업계보도",
    "approval": "중국정제연료수출정부승인",
    "shipment": "중국정제연료실제선적보도",
    "customs": "중국정제연료수출세관확인",
    "restriction": "중국정제연료수출제한변화",
    "revision": "중국정제연료수출승인변경",
}
CHINA_FUEL_QUERIES = [
    '(China OR Chinese OR 중국 OR 中国) ("refined fuel exports" OR "fuel exports" OR "refined product exports" OR "成品油出口" OR "정제연료 수출" OR "석유제품 수출") (resume OR restart OR approval OR quota OR suspend OR shipments OR 재개 OR 승인 OR 중단 OR 配额) when:3h',
    'site:reuters.com/business/energy China ("fuel exports" OR "refined products") when:1d',
    'site:customs.gov.cn (成品油出口 OR 汽油出口 OR 柴油出口 OR 航煤出口) (数据 OR 统计 OR 月度) when:2d',
]
for _china_query in reversed(CHINA_FUEL_QUERIES):
    if _china_query not in watch.QUERIES:
        watch.QUERIES.insert(1, _china_query)


def _china_fuel_period(row):
    title = str(row.get("title_original") or row.get("title") or "").lower()
    pub = watch.parse_pub(row.get("published", ""))
    local = pub.astimezone(watch.KST) if pub else dt.datetime.now(watch.KST)
    months = {
        "january": 1, "february": 2, "march": 3, "april": 4, "may": 5,
        "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
        "november": 11, "december": 12,
    }
    month = local.month
    for word, number in months.items():
        if re.search(r"\b" + word + r"\b", title):
            month = number
            break
    ko_month = re.search(r"(1[0-2]|[1-9])월", title)
    if ko_month:
        month = int(ko_month.group(1))
    # 1월에 전년도 12월 실적을 확인하는 경우 월말 회계기간을 보존한다.
    year = local.year - 1 if local.month == 1 and month == 12 else local.year
    return f"{year:04d}-{month:02d}"


def _china_fuel_official(row):
    src = " ".join((str(row.get("source", "")), str(row.get("link", "")), str(row.get("resolved_url", "")))).lower()
    return any(x in src for x in (
        "customs.gov.cn", "mofcom.gov.cn", "ndrc.gov.cn", "gov.cn",
        "海关总署", "商务部", "国家发展改革委", "중국 해관총서", "중국 상무부",
    ))


def _china_fuel_trusted(row):
    # Walter Bloomberg 등의 소셜 속보 재게시를 Bloomberg 통신 자체로 오인하지 않는다.
    source = str(row.get("source", "")).strip().lower()
    raw_url = str(row.get("resolved_url") or row.get("link") or "")
    try:
        host = (urllib.parse.urlparse(raw_url).hostname or "").lower()
    except Exception:
        host = ""
    if any(x in source for x in ("walter bloomberg", "walterbloomberg", "financialjuice", "financial juice")):
        return False
    if _china_fuel_official(row):
        return True
    publishers = {"reuters", "ap", "ap news", "associated press", "bloomberg", "bloomberg news",
                  "financial times", "연합뉴스", "新华社", "신화통신", "xinhua", "중국증권보"}
    domains = ("reuters.com", "apnews.com", "bloomberg.com", "ft.com",
               "yna.co.kr", "xinhuanet.com", "news.cn")
    return source in publishers or any(host == d or host.endswith("." + d) for d in domains)


def _china_fuel_stage(row):
    """제목 중심 탐지로 본문 속 이란전쟁 언급이 공급 기사를 확전으로 오염시키지 않게 한다."""
    title = str(row.get("title_original") or row.get("title") or "").lower()
    summary = title + " " + str(row.get("description", "")).lower()
    china = _china_fuel_official(row) or any(x in summary for x in ("china", "chinese", "beijing", "중국", "中国", "北京"))
    products = any(x in summary for x in (
        "refined fuel", "refined product", "fuel export", "fuel shipment",
        "gasoline exports", "diesel exports", "jet fuel exports",
        "成品油", "정제연료", "정유제품", "석유제품",
    ))
    exports = any(x in summary for x in ("export", "shipment", "exports", "出口", "수출", "선적"))
    if not (china and products and exports):
        return None
    # 취소·중단·지연은 'brief halt 뒤 재개'와 구분한다.
    if any(v in title for v in ("suspends october", "suspends refined fuel", "halts october", "halts refined fuel", "bans refined fuel", "stops refined fuel")):
        return "restriction"
    if any(x in title for x in (
        "to halt", "halts exports", "suspends export", "suspended exports",
        "fuel export ban", "stops fuel exports", "delays resumption",
        "export suspension extended", "暂停出口", "停止出口",
        "수출 중단", "수출 금지", "재개 연기", "수출 재중단",
    )):
        return "restriction"
    if any(x in title for x in (
        "raises export", "cuts export", "revises export", "revised export",
        "additional export quota", "export quota raised", "export quota reduced",
        "上调", "下调", "增批", "削减", "수출 승인량 상향", "수출 승인량 하향", "수출 물량 수정",
    )):
        return "revision"
    shipped = any(x in title for x in (
        "shipments depart", "shipments have resumed", "first cargo depart",
        "first fuel cargo", "loaded for export", "refined fuel exported",
        "customs data show", "customs data shows", "actual exports",
        "first shipment", "首批出口", "已出口", "海关数据显示",
        "실제 선적", "선적 시작", "수출 실적", "통관 확인",
        "出口数据", "海关统计", "海关发布", "수출 통계", "customs figures", "export data show",
    ))
    if shipped:
        if _china_fuel_official(row) and any(x in summary for x in (
            "customs", "海关", "세관", "해관", "통관", "exported", "出口", "수출 실적",
        )):
            return "customs"
        return "shipment"
    if any(x in summary for x in (
        "resume", "restart", "resumption", "set to", "approved", "approval",
        "allowed to export", "export quota", "export permits", "resume exports",
        "恢复出口", "批准", "配额", "重新出口", "재개", "승인", "할당", "수출 허용",
    )):
        return "approval" if _china_fuel_official(row) else "report"
    return None


def _china_fuel_title(row, stage):
    period = _china_fuel_period(row)
    mo = f"{int(period[-2:])}월"
    if stage == "report":
        return f"중국, {mo} 휘발유·경유·항공유 수출 재개 예정 — 업계 관계자 인용 보도, 정부 발표·실제 선적 확인 전"
    if stage == "approval":
        return f"중국, {mo} 정제연료 수출 승인 공식 발표 — 승인량과 실제 통관 수출은 별도 확인"
    if stage == "shipment":
        return f"중국, {mo} 정제연료 선적 재개 보도 — 실제 선적 물량·수출 통계 교차확인 필요"
    if stage == "customs":
        return f"중국, {mo} 정제연료 수출 실적 공식자료 확인 — 품목별 물량·통관 기간 구분"
    if stage == "revision":
        return f"중국, {mo} 정제연료 수출 승인 물량 변경 — 변경 전후 물량·근거 확인 필요"
    return f"중국, {mo} 정제연료 수출 제한 변화 — 실제 선적·공급 감소 여부 확인 필요"


def _china_fuel_signals(row, stage):
    if stage == "report":
        source_url = " ".join((str(row.get("link", "")), str(row.get("resolved_url", "")))).lower()
        title = str(row.get("title_original", "")).lower()
        if _china_fuel_period(row) == "2026-10" and (
            "china-resume-october-fuel-exports-after-brief-halt" in source_url
            or "china to resume october fuel exports" in title
        ):
            return ["중국 10월 정제연료 수출 재개 예정 — 약 370만 톤 승인 보도(Reuters 업계 관계자 인용) — 9월 예상 400만 톤 초과와 구분; 당국 공식 발표·선적·통관 실적은 아직 별개"]
        return ["중국 정제연료 수출 재개 예정이라는 업계 보도 — 정부 공식 공표·선적·세관 실적을 순서대로 추가 확인"]
    if stage == "approval":
        return ["중국 정부의 정제연료 수출 승인 발표 — 승인량이 모두 출항하거나 최종 수출 실적으로 인식된 것은 아님"]
    if stage == "shipment":
        return ["정제연료 선적·출항 보도 — 선적 물량·항만·선적일과 중국 해관총서 실제 수출 실적의 교차확인 필요"]
    if stage == "customs":
        return ["중국 세관 공식 통계상 정제연료 수출 — 휘발유·경유·항공유의 개별 실적과 이전 달 대비 변화는 구분"]
    if stage == "revision":
        return ["중국 정제연료 수출 승인 규모 수정 — 기존 승인 수량과 새 승인 수량의 차액을 검증하고 이전 보도와 중복합산 금지"]
    return ["중국 정제연료 수출 제한·재중단 보도 — 기존 승인량과 실제 취소·선적 감소를 구분"]


def _china_fuel_event_id(row, stage):
    period = _china_fuel_period(row)
    key = f"china|refined-fuel-exports|{period}|{stage}"
    if stage == "revision":
        # 조정량이 다르면 별도 개정으로 보존하되 매체별 재인용은 같은 ID 사용.
        title = str(row.get("title_original", "")).lower()
        amt = re.search(r"(\d+(?:\.\d+)?)\s*(?:million\s+(?:metric\s+)?tonnes?|million\s+(?:metric\s+)?tons?|万吨|만\s*톤)", title)
        key += "|" + (amt.group(0) if amt else _published_day(row))
    return hashlib.sha256(("event|" + key).encode()).hexdigest()[:20]


def _published_day(row):
    try:
        pub = watch.parse_pub(row.get("published", ""))
        if pub:
            return pub.astimezone(watch.KST).date().isoformat()
    except Exception:
        pass
    return dt.datetime.now(watch.KST).date().isoformat()


def _week_key():
    iso = dt.datetime.now(watch.KST).isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _future_refinery_policy(row):
    # 원제목뿐 아니라 검색 스니펫/본문에 미래형 공격 방침이 있으면 잡는다.
    # 다만 이미 발생한 피격·화재와 구분하기 위해 '향후/계획/예고' 동사가 반드시 필요하다.
    t = _text(row)
    future = any(x in t for x in (
        "will hit", "will strike", "will attack", "plans to strike", "plans to attack",
        "double down on attacking", "vows to strike", "vows to attack",
        "will keep hitting", "will continue hitting", "will intensify strikes",
        "공격하겠다", "타격하겠다", "공격할 것", "타격할 것",
        "공격 확대", "타격 확대", "공격 늘리", "공격을 늘리", "보복 공격 예고",
        "공격을 강화", "타격을 강화", "계속 공격", "계속 타격",
    ))
    target = any(x in t for x in ("refinery", "refineries", "oil refinery", "정유소", "정유시설", "정유 공장"))
    actual_now = any(x in _title(row) for x in (
        "refinery hit", "refinery struck", "refinery attacked", "refinery fire",
        "정유시설 피격", "정유소 피격", "정유시설 화재", "정유소 화재",
    ))
    return future and target and not actual_now


def _aramco_houthi_claim(row):
    title = _title(row)
    text = _text(row)
    aramco_riyadh = (
        any(x in text for x in ("aramco", "아람코"))
        and any(x in text for x in ("riyadh", "리야드"))
    )
    houthi = any(x in text for x in ("houthi", "houthis", "ansar allah", "후티", "안사르 알라", "안사르알라"))
    attack = any(x in text for x in (
        "say they attacked", "says it attacked", "said it attacked", "claimed responsibility",
        "claimed it attacked", "targeted aramco", "attacked aramco",
        "공격했다고 밝혔다", "공격했다고 주장", "공격 주장", "공격했다며",
    ))
    weapon = any(x in text for x in (
        "ballistic missile", "ballistic missiles", "missile", "missiles", "drone", "drones",
        "탄도미사일", "미사일", "드론",
    ))
    return aramco_riyadh and houthi and attack and weapon


def _aramco_fire_unattributed(row):
    title = _title(row)
    text = _text(row)
    core = (
        any(x in title for x in ("aramco", "아람코"))
        and any(x in title for x in ("riyadh", "리야드"))
        and any(x in title for x in ("fire", "smoke", "blaze", "화재", "연기"))
    )
    explicit = any(x in title for x in (
        "missile attack", "drone attack", "attacked by", "strike on", "struck by",
        "미사일 공격", "드론 공격", "공격받", "피격", "공습",
    ))
    uncertain = any(x in text for x in (
        "no immediate claim of responsibility", "no claim of responsibility",
        "no immediate confirmation", "cause was not immediately known",
        "원인 미확정", "배후 미확정", "공격 주체 미확정", "공식 확인 전",
    ))
    return core and not explicit and uncertain and not _aramco_houthi_claim(row)


def _peace_conditions_commentary(row):
    t = _title(row)
    peace = any(x in t for x in (
        "conditions for peace", "peace conditions", "conditions for a peaceful solution",
        "terms for peace", "종전 조건", "평화 조건", "평화적 해결 조건",
    ))
    speaker = any(x in t for x in (
        "medvedev", "comments on", "commented on", "outlined", "names conditions",
        "메드베데프", "논평", "조건을 제시", "조건 제시",
    ))
    return peace and speaker


def _lukoil_side_deal(row):
    title = _title(row)
    text = _text(row)
    commercial = any(x in text for x in (
        "lukoil", "루코일", "oil deal", "big deal", "asset sale",
        "sale of overseas assets", "overseas asset sale", "해외자산 매각",
        "해외 자산 매각", "석유업체 빅딜", "석유 업체 빅딜", "자산 거래",
    ))
    talks = any(x in text for x in (
        "peace talks", "ukraine talks", "ceasefire talks", "종전 협상", "휴전 협상", "우크라 종전",
    ))
    title_hint = any(x in title for x in ("석유업체 빅딜", "oil deal", "lukoil", "루코일"))
    return commercial and talks and title_hint


def _hormuz_tanker_attack(row):
    title = _title(row)
    text = _text(row)
    hormuz = any(x in text for x in ("hormuz", "호르무즈"))
    tanker = any(x in text for x in ("tanker", "tankers", "crude oil tanker", "유조선"))
    hit = any(x in text for x in (
        "struck by an unknown projectile", "struck by unknown projectile", "hit by an unknown projectile",
        "tanker struck", "tankers struck", "attacked", "attack on tanker",
        "피격", "정체불명 발사체", "미확인 발사체", "유조선 공격",
    ))
    title_hit = any(x in title for x in (
        "tanker struck", "tankers struck", "tanker hit", "tankers hit", "tanker attack",
        "유조선 피격", "유조선 공격", "유조선 잇달아 피격", "유조선 2척 피격",
    ))
    recent = any(x in text for x in ("ukmto", "past 24 hours", "last 24 hours", "지난 24시간", "하루 새"))
    return hormuz and tanker and hit and (title_hit or recent)


def _kyiv_bridge_attack(row):
    t = _title(row)
    kyiv = any(x in t for x in ("kyiv", "kiev", "키이우", "키예프"))
    bridge = any(x in t for x in ("bridge", "bridges", "교량", "다리"))
    strike = any(x in t for x in (
        "strikes on", "attacks on", "bridge attack", "bridge strikes",
        "공격", "공습", "피격",
    ))
    return kyiv and bridge and strike


def _kyiv_evacuation_strike_warning(row):
    t = _title(row)
    kyiv = any(x in t for x in ("kyiv", "kiev", "키이우", "키예프"))
    leave = any(x in t for x in ("leave kyiv", "leave kiev", "evacuate", "evacuation", "떠나라", "대피"))
    threat = any(x in _text(row) for x in (
        "massive retaliatory strikes", "massive strikes", "mortal danger",
        "대규모 보복 공격", "대규모 공격", "최후통첩", "위험",
    ))
    return kyiv and leave and threat


def _new_tanker_attack_variant(row):
    t = _title(row)
    return any(x in t for x in ("another tanker", "additional tanker", "fourth tanker", "fifth tanker", "추가 유조선", "또 다른 유조선", "4번째 유조선", "5번째 유조선"))


def _hormuz_on_peace_attack(row):
    t = _text(row).lower()
    hormuz = any(x in t for x in ("hormuz", "호르무즈"))
    vessel = any(x in t for x in ("mt on peace", "on peace", "온 피스", "온피스"))
    panama_12 = (
        any(x in t for x in ("panama-flagged", "panama flagged", "파나마 선적", "파나마 국적", "파나마"))
        and any(x in t for x in ("12 crew", "12 seafarers", "12 injured", "12명 부상", "12명이 부상"))
    )
    strike = any(x in t for x in (
        "struck by a projectile", "hit by a projectile", "projectile struck", "tanker attacked",
        "피격", "공격", "발사체",
    ))
    return hormuz and strike and (vessel or panama_12)


def _iran_south_unattributed_explosions(row):
    t = _text(row).lower()
    south = any(x in t for x in (
        "sirik", "qeshm", "keshm", "minab", "hormozgan",
        "시리크", "게슘", "케슘", "미나브", "호르무즈간",
    ))
    explosion = any(x in t for x in ("explosion", "explosions", "blast", "blasts", "폭발", "폭발음"))
    explicit_attack = any(x in t for x in (
        "hostile projectile", "enemy attack", "air strike", "airstrike",
        "missile strike", "drone strike", "projectile hit", "projectiles hit",
        "적의 공격", "공습", "미사일 공격", "드론 공격", "발사체 피격", "발사체가 타격",
    ))
    attack_explicitly_unconfirmed = any(x in t for x in (
        "no hostile projectile", "no projectile strike", "no airstrike",
        "no hostile projectile or airstrike", "projectile or airstrike was officially confirmed",
        "발사체·공습 확인 여부", "발사체 피격 확인 전", "공습 확인 전",
        "원인 미확정 단계",
    ))
    return south and explosion and (attack_explicitly_unconfirmed or not explicit_attack)


def _saudi_east_west_pipeline_recovery(row):
    t = _text(row).lower()
    east_west = any(x in t for x in (
        "east-west pipeline", "east west pipeline", "petroline",
        "동서 송유관", "동-서 송유관", "동서 파이프라인",
    ))
    volume = any(x in t for x in ("5.8 million", "5.8m", "580만", "5,800,000"))
    recovery = any(x in t for x in (
        "resumed", "restarted", "restart", "recovered", "recovery", "flow remains uninterrupted",
        "재가동", "수송 회복", "운송 회복", "흐름 회복", "가동 재개",
    ))
    return east_west and volume and recovery


def _south_korea_russia_fuel_background(row):
    src = " ".join([str(row.get("link", "")), str(row.get("resolved_url", ""))]).lower()
    t = _text(row).lower()
    if "south-korea-exports-eased-russia-fuel-crisis-caused-by-drone-strikes-ukraine-2026-10-06" in src:
        return True
    return (
        any(x in t for x in ("south korea exports", "south korean exports", "한국 수출"))
        and any(x in t for x in ("russia fuel crisis", "russian fuel crisis", "러시아 연료 위기"))
        and any(x in t for x in ("july and august", "7월", "8월", "176,000", "176000"))
    )


def _israel_oct7_abroad_warning(row):
    t = _text(row).lower()
    israel = any(x in t for x in ("israel", "israeli", "이스라엘"))
    anniversary = (
        any(x in t for x in ("oct. 7", "oct 7", "october 7", "10월 7일"))
        and any(x in t for x in ("anniversary", "주년"))
    )
    warning = any(x in t for x in (
        "warns of attack risk abroad", "warns of attacks abroad", "attack risk abroad",
        "terror threat abroad", "terror risk abroad", "heightened terror threat",
        "해외 공격 위험", "해외 테러 위험", "공격 위험 경고",
    ))
    actual = any(x in t for x in (
        "attack occurred", "attacked today", "was attacked", "were attacked",
        "explosion killed", "casualties reported", "공격이 발생", "실제 공격",
        "피격됐다", "폭발로 사망", "사상자 발생",
    ))
    return israel and anniversary and warning and not actual


def _recycled_iran_full_scale_war_rhetoric(row):
    """이미 수개월 전 공개된 이란 대통령의 '전면전' 표현 재인용을 신규 사건에서 제외한다."""
    t = _text(row).lower()
    iran = any(x in t for x in ("iran", "iranian", "이란"))
    president = any(x in t for x in ("president", "pezeshkian", "페제쉬키안", "대통령"))
    full_war = any(x in t for x in ("full-scale war", "full scale war", "전면전", "전면 전쟁"))
    resistance = any(x in t for x in ("resist", "resistance", "저항"))
    return iran and president and full_war and resistance


def _statement_only_no_action(row):
    """속보형 인용문이 실제 공격·피해·합의 행동 없이 발언만 전달하면 군사사건으로 승격하지 않는다."""
    src = str(row.get("source", "")).lower()
    t = _text(row).lower()
    aggregator = any(x in src for x in ("walter bloomberg", "tass", "fars"))
    speech = any(x in t for x in (
        " says ", " said ", " warns ", " warned ", " threatens ", " threatened ",
        "believes ", "reiterates ", "repeated ", "말했습니다", "밝혔", "경고", "위협", "반복",
    ))
    concrete = any(x in t for x in (
        "was hit", "were hit", "struck", "attacked", "launched missiles", "launched drones",
        "intercepted", "killed", "injured", "damaged", "explosion", "fire broke out",
        "피격", "공격을 받", "미사일을 발사", "드론을 발사", "요격", "사망", "부상", "피해", "폭발", "화재",
        "agreement signed", "ceasefire signed", "합의 체결", "휴전 체결",
    ))
    return aggregator and speech and not concrete


def _conditional_military_threat(row):
    """조건부·미래형 군사위협을 실제 공격과 분리한다."""
    t = _text(row).lower()
    military = any(x in t for x in (
        "army", "amry", "military", "armed forces", "군", "군대", "군부",
    ))
    threat = any(x in t for x in (
        "preemptive attack", "preemptive strike", "launch a preemptive", "start a preemptive",
        "선제 공격", "선제공격", "선제 타격", "선제타격",
    ))
    conditional = any(x in t for x in (
        "if necessary", "if needed", "if required", "when necessary", "could launch", "may launch",
        "필요한 경우", "필요할 경우", "필요시", "필요하면", "할 수 있다", "나설 수",
    ))
    actual = any(x in t for x in (
        "launched a preemptive attack", "carried out a preemptive strike", "struck today",
        "공격을 개시했다", "선제 공격을 감행", "선제타격을 실시", "실제 공격",
    ))
    return military and threat and conditional and not actual


def _non_concrete_endgame_rhetoric(row):
    """종전이 임박했다는 전망·평가를 실제 휴전/협상 진전과 분리한다."""
    t = _text(row).lower()
    theater = any(x in t for x in (
        "ukraine", "russia", "iran", "israel", "gaza", "yemen",
        "우크라이나", "러시아", "이란", "이스라엘", "가자", "예멘",
    ))
    rhetoric = any(x in t for x in (
        "nearing its end", "nearly over", "almost over", "peace is getting closer",
        "peace getting closer", "end is near", "could end soon", "will end soon",
        "believes the conflict", "thinks the conflict", "expects the war",
        "분쟁이 거의 끝", "전쟁이 거의 끝", "종전이 가까워", "평화가 가까워",
        "곧 끝날 것", "끝이 가까워",
    ))
    concrete = any(x in t for x in (
        "ceasefire agreement signed", "peace agreement signed", "signed ceasefire",
        "talks resumed", "negotiations resumed", "meeting date set", "summit date set",
        "휴전 합의 체결", "평화협정 체결", "협상 재개", "회담 재개",
        "회담 날짜 확정", "정상회담 날짜 확정",
    ))
    return theater and rhetoric and not concrete


def _trump_ukraine_peace_rhetoric(row):
    """전망·수사성 종전 발언을 실제 협상 진전과 분리한다."""
    src = " ".join([str(row.get("source", "")), str(row.get("link", "")), str(row.get("resolved_url", ""))]).lower()
    t = _text(row).lower()
    exact = "2198491" in src
    trump = any(x in t for x in ("trump", "트럼프"))
    ukraine = any(x in t for x in ("ukraine", "russia-ukraine", "우크라이나", "러시아-우크라이나"))
    rhetoric = any(x in t for x in (
        "believes the conflict is almost over", "conflict is almost over",
        "peace is getting closer", "peace is actually getting closer",
        "nearing its end", "almost over", "분쟁이 거의 끝", "평화가 가까워", "종전이 가까워",
    ))
    concrete = any(x in t for x in (
        "signed agreement", "ceasefire agreement signed", "official ceasefire",
        "합의문 서명", "휴전 합의 체결", "공식 휴전",
    ))
    return (exact or (trump and ukraine and rhetoric)) and not concrete


def _historical_kuwait_base_footage(row):
    """과거 개전 초기 Camp Buehring 공습의 10월 7일 영상 공개를 신규 공격과 분리."""
    raw = _text(row).lower()
    iran = any(x in raw for x in ("iran", "iranian", "이란"))
    kuwait = any(x in raw for x in ("kuwait", "쿠웨이트"))
    us_forces = any(x in raw for x in (
        "us troops", "u.s. troops", "american troops", "us military",
        "u.s. military", "american forces", "미군", "미국 군인",
    ))
    retreat = any(x in raw for x in (
        "abandon", "withdraw", "evacuate", "retreat", "forced out",
        "철수", "철수해야", "기지에서 나와", "기지를 떠나",
    ))
    old_evidence = any(x in raw for x in (
        "camp buehring", "캠프 부에링", "캠프 뷰링",
        "newly obtained footage", "new footage", "released footage",
        "opening days", "seven months ago", "7 months ago",
        "전쟁 초기", "개전 초기", "과거 영상", "새 영상", "7개월 전",
    ))
    title = str(row.get("title_original") or "").lower()
    # 실전에서 확인된 CBS 10월 7일 기사 재인용 계열에만 날짜 예외 적용.
    recap_title = any(x in title for x in (
        "iranian attacks forced us troops to abandon",
        "iran attacks forced u.s. troops to abandon",
        "iranian attacks drove us troops from kuwait base",
        "iranian attacks forced us to withdraw",
        "iran attacks forced us to withdraw",
        "이란의 공격으로 미군은 쿠웨이트 기지를 철수",
    ))
    try:
        pub = watch.parse_pub(row.get("published", ""))
        report_date = pub.astimezone(watch.KST).date() if pub else None
    except Exception:
        report_date = None
    known_oct_reprint = (
        report_date is not None
        and dt.date(2026, 10, 7) <= report_date <= dt.date(2026, 10, 10)
        and recap_title
    )
    # 사건 이후 새로 발생한 공격의 명시적 제목은 절대 과거 기사로 억제하지 않는다.
    new_strike = any(x in title for x in (
        "strikes again", "another strike", "attacked today", "attacks today",
        "new attack on kuwait", "fresh attack on kuwait",
        "쿠웨이트 기지 신규 공습", "쿠웨이트 기지 추가 공습",
    ))
    return iran and kuwait and us_forces and retreat and (old_evidence or known_oct_reprint) and not new_strike



def _iran_three_day_strike_plan(row, *, trust_required=True):
    """3일 공습 '계획 보도'만 검출한다. 출처 확인과 사건 식별을 별도로 관리한다."""
    title = html.unescape(str(row.get("title_original") or row.get("title") or "")).lower()
    title = re.sub(r"\s+", " ", title)
    source = " ".join(str(row.get(k) or "") for k in ("source", "link", "resolved_url")).lower()
    credible = any(x in source for x in (
        "연합뉴스", "yonhap", "경향신문", "reuters", "axios", "nytimes",
        "new york times", "뉴욕타임스", "associated press", "apnews", "아나돌루",
        "sbs", "kbs", "mbc", "ytn", "jtbc", "obs경인tv",
        "아주경제", "한국경제", "매일경제", "서울경제", "연합인포맥스",
        "머니투데이", "이데일리", "뉴스1", "조선일보", "동아일보", "중앙일보",
    ))
    iran = any(x in title for x in ("iran", "iranian", "이란", "테헤란"))
    days = bool(re.search(r"(?:3\s*일(?:간)?|3[- ]day|three[- ]day|72[- ]hour)", title))
    action = any(x in title for x in (
        "strike", "attack", "bombing", "assault", "offensive",
        "집중공격", "공격", "공습", "폭격", "타격",
    ))
    planned = any(x in title for x in (
        "plan", "option", "prepare", "consider", "develop", "proposal",
        "계획", "준비", "검토", "구상", "제동",
    ))
    executed = any(x in title for x in (
        "launched strikes", "strikes began", "attack began", "bombing started",
        "실제 공습 개시", "공격 개시", "공습 감행", "공격 감행",
    ))
    return (credible or not trust_required) and iran and days and action and planned and not executed


def _trump_iran_midterm_no_strike(row, *, trust_required=True):
    """11월 3일 전 이란 추가 공격 유예 '발언'만 별도로 감지한다.

    원문 제목에 현재 발언이 있어야 하며, 본문에 인용된 과거 입장만으로 감지하지 않는다.
    실제 공격, 준비태세, 합의 체결과 혼동하지 않는다.
    """
    title = html.unescape(str(row.get("title_original") or row.get("title") or "")).lower()
    description = html.unescape(str(row.get("description") or "")).lower()
    source = " ".join(str(row.get(k) or "") for k in ("source", "link", "resolved_url")).lower()
    trusted = any(x in source for x in (
        "reuters", "associated press", "ap news", "axios", "cnbc",
        "bloomberg", "wall street journal", "wsj", "financial times",
        "truthsocial.com", "whitehouse.gov", "연합뉴스", "yonhap",
        "경향신문", "아이뉴스24", "obs경인tv", "아주경제", "뉴스1", "kbs", "sbs", "mbc", "ytn", "jtbc",
        "한국경제", "매일경제", "서울경제", "조선일보", "중앙일보", "동아일보",
    ))
    scope = title + " " + description
    trump = any(x in scope for x in ("trump", "트럼프"))
    iran = any(x in scope for x in ("iran", "iranian", "이란", "테헤란"))
    election = any(x in scope for x in (
        "midterm", "mid-term", "nov. 3", "nov 3", "november 3",
        "11월 3일", "11월3일", "중간선거",
        "us elections in november", "u.s. elections in november",
        "elections in november", "november elections",
    ))
    pledge = any(x in title for x in (
        "will not attack iran", "will not be attacking iran",
        "won't attack iran", "won’t attack iran", "will not strike iran",
        "won't strike iran", "won’t strike iran",
        "no iran attacks", "no attack on iran", "no new strikes on iran",
        "no strikes on iran", "will not resume military strikes on iran",
        "rules out iran attack", "rules out new iran attack",
        "not attacking iran", "no iran strikes", "no new attack on iran",
        "이란 공격하지 않", "이란을 공격하지 않", "이란 공습하지 않",
        "이란에 대한 공격 유예", "이란 공격 유예", "이란 공격 안 하",
        "이란 공격 없", "이란 공격 안 한다", "이란 공격 안 한다고",
        "이란 공격 안 한다는", "이란 공격 안 할", "이란 공격 안 해",
        "이란 공격 안해", "이란 공격 안한다", "이란 공격 안 한다",
        "이란에 공격 안", "이란 타격하지 않",
    ))
    # 원문 직접 게시물은 공식 고정 ID로 판정하되, 일반 기사의 본문 속 과거 인용에는 적용하지 않는다.
    official = "117406186276133332" in source
    quote = "we will not be attacking iran at any time prior to the midterm elections" in (
        title + " " + description
    )
    # Reuters 등 일부 제목은 공격 대상국을 생략하므로 본문 이란 문맥과 함께 판정한다.
    implicit_iran_pledge = (
        any(x in title for x in (
            "will not attack before", "won't attack before", "will not strike before",
            "will not launch an attack before", "no attacks before",
        ))
        and "iran" in description
    )
    denial = pledge or implicit_iran_pledge or (official and quote)
    # 선거 전(pre-election)과 선거 후(post-election)를 서로 반대로 해석하지 않는다.
    temporal_text = scope if official else title
    before_election = any(x in temporal_text for x in (
        "before midterm", "before the midterm", "prior to midterm",
        "prior to the midterm", "ahead of midterm", "ahead of the midterm",
        "until after midterm", "until after the midterm",
        "before nov", "before the nov", "prior to nov", "prior to the nov",
        "before november 3", "before the november 3",
        "before us elections in november", "before u.s. elections in november",
        "before elections in november",
        "11월 3일 전", "11월3일 전", "11월 3일 이전", "11월3일 이전",
        "중간선거 전", "중간선거 이전", "중간선거까지", "선거 전",
    ))
    actual_title = any(x in title for x in (
        "despite pledge", "despite trump", "strikes iran despite",
        "attacked iran", "bombed iran", "launches strikes", "launched strikes",
        "공격 감행", "실제 공습", "공격 개시", "공습 개시",
        "pledge reversed", "reverses pledge", "withdraws pledge",
        "방침 철회", "입장 번복",
    ))
    return (
        (trusted or not trust_required)
        and trump and iran and election and denial and before_election
        and not actual_title
        and not _iran_three_day_strike_plan(row)
    )


def _trump_iran_midterm_pledge_reversal(row):
    """유예 철회·번복은 실제 공습이 아니라 경고성 입장 변화로 분리한다."""
    title = str(row.get("title_original") or "").lower()
    source = " ".join(str(row.get(k) or "") for k in ("source", "link", "resolved_url")).lower()
    trusted = any(x in source for x in (
        "reuters", "associated press", "ap news", "axios", "cnbc",
        "bloomberg", "wall street journal", "wsj", "whitehouse.gov",
        "truthsocial.com", "연합뉴스", "yonhap",
    ))
    return (
        trusted
        and any(x in title for x in ("trump", "트럼프", "white house", "백악관"))
        and any(x in title for x in ("iran", "이란"))
        and any(x in title for x in ("midterm", "november 3", "nov. 3", "중간선거", "11월 3일"))
        and any(x in title for x in (
            "reverses no-attack pledge", "reverses pledge not to attack",
            "withdraws no-strike pledge", "no longer rules out strike",
            "may attack iran before", "could strike iran before",
            "공격 유예 철회", "이란 공격 유예 번복", "선거 전 이란 공격 재검토",
        ))
        and not any(x in title for x in ("launched", "bombed", "attacked", "공격 개시", "공습 개시"))
    )


def _iran_direct_talks_denial_only(row):
    """직접 대면협상 부인을 전체 외교채널 결렬·군사확전으로 오인하지 않는다."""
    t = _text(row).lower()
    iran = any(x in t for x in ("iran", "iranian", "tehran", "이란", "테헤란"))
    us = any(x in t for x in ("u.s.", "us ", "united states", "america", "미국", "워싱턴"))
    direct_denial = any(x in t for x in (
        "denied direct talks", "denies direct talks", "no direct talks", "not in direct talks",
        "no direct negotiations", "not in direct negotiations",
        "직접 협상 부인", "직접협상 부인", "직접 접촉 부인", "직접협상은 부인",
    ))
    true_breakdown = any(x in t for x in (
        "talks collapsed", "negotiations collapsed", "walked away from talks",
        "talks broke down", "rejects all talks", "will not negotiate at all",
        "협상 결렬", "대화 결렬", "모든 협상 거부", "협상에서 이탈",
    ))
    return iran and us and direct_denial and not true_breakdown


def _regional_recap_without_discrete_event(row):
    """여러 전선을 한 제목에 묶은 종합·재가공 기사는 구체적 신규 사건이 없으면 속보에서 제외한다."""
    title = _title(row).lower()
    saudi_houthi = any(x in title for x in ("saudi", "사우디")) and any(x in title for x in ("houthi", "houthis", "후티"))
    iran_us = any(x in title for x in ("iran", "이란")) and any(x in title for x in ("u.s.", "us ", "미국", "미-이란", "미·이란", "미 이란"))
    mixed_recap = (
        saudi_houthi and iran_us
        and any(x in title for x in ("충돌 격화", "교전 격화", "hostilities escalate", "clashes escalate"))
        and any(x in title for x in ("대화 지속", "협상 지속", "talks continue", "dialogue continues"))
    )
    discrete = any(x in title for x in (
        "airport", "refinery", "aramco", "riyadh", "jazan", "najran", "aden",
        "공항", "정유", "아람코", "리야드", "지잔", "나지란", "아덴",
        "missile", "drone", "intercept", "killed", "injured", "damage",
        "미사일", "드론", "요격", "사망", "부상", "피해",
    ))
    return mixed_recap and not discrete


def _vance_iran_enrichment_condition(row):
    src = " ".join([str(row.get("source", "")), str(row.get("link", "")), str(row.get("resolved_url", ""))]).lower()
    t = _text(row).lower()
    exact = "2198519" in src
    iran = any(x in t for x in ("iran", "iranian", "이란"))
    enrichment = any(x in t for x in ("enrichment", "uranium enrichment", "농축", "우라늄 농축"))
    vp = any(x in t for x in ("jd vance", "vance", "vice president", "미국 부통령", "밴스"))
    end_war = any(x in t for x in ("end war", "end the war", "ending the war", "전쟁 종식", "전쟁을 끝", "종전"))
    return (exact or (iran and enrichment and vp and end_war))


def _saudi_riyadh_intercept_vs_claim(row):
    t = _text(row).lower()
    saudi = any(x in t for x in ("saudi", "사우디"))
    houthi = any(x in t for x in ("houthi", "houthis", "후티"))
    riyadh = any(x in t for x in ("riyadh", "리야드"))
    intercept = any(x in t for x in (
        "intercepted", "intercept", "destroyed north of riyadh", "north of riyadh",
        "요격", "격추", "리야드 북쪽", "리야드 북부",
    ))
    missile = any(x in t for x in ("ballistic missile", "missile", "탄도미사일", "미사일"))
    claimed_target = any(x in t for x in (
        "king khalid", "king khalid international airport", "킹칼리드", "킹 칼리드",
        "claimed", "claims", "주장",
    ))
    return saudi and houthi and riyadh and intercept and missile and claimed_target


def _tass_turkmenistan_visit_noise(row):
    src = " ".join([str(row.get("source", "")), str(row.get("link", ""))]).lower()
    t = _text(row).lower()
    if "tass.com/politics/2198439" in src:
        return True
    return (
        "tass" in src
        and "turkmenistan" in t
        and "cis summit" in t
        and "caspian" in t
        and any(x in t for x in ("pezeshkian", "페제쉬키안"))
    )


def _saudi_houthi_airport_refinery_cluster(row):
    t = _text(row).lower()
    corrected = str(row.get("title_ko", "")).lower()
    if "공항 피해는 사우디 확인" in corrected and "라빅" in corrected and "후티 주장 단계" in corrected:
        return True
    saudi = any(x in t for x in ("saudi", "사우디"))
    houthi = any(x in t for x in ("houthi", "houthis", "후티"))
    attack = any(x in t for x in (
        "attack", "attacked", "strike", "struck", "missile", "drone",
        "공격", "공습", "피격", "미사일", "드론",
    ))
    airport = any(x in t for x in ("airport", "airports", "공항"))
    refinery = any(x in t for x in ("refinery", "aramco", "rabigh", "정유시설", "정유소", "아람코", "라빅"))
    airport_damage = airport and any(x in t for x in (
        "two airports", "2 airports", "damage", "damaged", "injured",
        "공항 두 곳", "공항 2곳", "피해", "부상",
    ))
    named_targets = any(x in t for x in ("jazan", "najran", "riyadh", "rabigh", "자잔", "나지란", "리야드", "라빅"))
    return saudi and houthi and attack and ((airport and refinery) or airport_damage or (airport and named_targets))


def _aden_airport_attack_cluster(row):
    """같은 아덴 국제공항 탄도미사일·드론 공격의 매체별 재보도를 하나로 묶는다."""
    t = _text(row).lower()
    aden = any(x in t for x in ("aden", "아덴"))
    # 국내 재게시 제목에서 지명이 빠져 "예멘 핵심공항"으로 축약되는 동일 사건도 식별한다.
    aden_alias = (
        any(x in t for x in ("예멘 핵심공항", "예멘 핵심 공항", "yemen key airport"))
        and any(x in t for x in ("착륙 직전", "긴급 회항", "회항", "runway", "활주로"))
    )
    aden = aden or aden_alias
    airport = any(x in t for x in ("international airport", "airport", "국제공항", "공항"))
    houthi = any(x in t for x in ("houthi", "houthis", "후티"))
    attack = any(x in t for x in (
        "ballistic missile", "missile", "drone", "attack", "attacked", "strike", "struck",
        "탄도미사일", "미사일", "드론", "공격", "공습", "피격",
    ))
    return aden and airport and houthi and attack


def _saudi_oct06_attack_signature(row):
    """10월 5~6일 시작된 동일 사우디 공항·라빅 공격 재보도를 발행일과 무관하게 식별한다."""
    t = _text(row).lower()
    targets = sum(bool(x in t) for x in ("jazan", "najran", "riyadh", "rabigh", "자잔", "나지란", "리야드", "라빅"))
    airport = any(x in t for x in ("airport", "airports", "공항"))
    refinery = any(x in t for x in ("refinery", "aramco", "정유시설", "아람코"))
    return targets >= 2 and airport and refinery and _saudi_houthi_airport_refinery_cluster(row)


def _new_saudi_houthi_attack_variant(row):
    t = _text(row).lower()
    return any(x in t for x in (
        "another attack", "new attack", "additional attack", "another strike", "new strike",
        "again attacked", "second wave", "또다시 공격", "추가 공격", "새 공격", "2차 공습",
    ))


def _cluster_day(row, shift_hours=6):
    try:
        pub = watch.parse_pub(row.get("published", ""))
        if pub:
            return (pub.astimezone(watch.KST) - dt.timedelta(hours=shift_hours)).date().isoformat()
    except Exception:
        pass
    return (dt.datetime.now(watch.KST) - dt.timedelta(hours=shift_hours)).date().isoformat()


def _trump_la_sd_hypothetical(row):
    """정치 연설의 가정적 수사를 실제 군사 신규 변화로 올리지 않는다."""
    t = _text(row)
    trump = any(x in t for x in ("trump", "트럼프"))
    cities = (
        any(x in t for x in ("los angeles", "로스앤젤레스", "la "))
        and any(x in t for x in ("san diego", "샌디에이고"))
    )
    rhetoric = any(x in t for x in (
        "let them take out los angeles", "let 'em take out los angeles",
        "let them take out san diego", "let 'em take out san diego",
        "small price to pay", "파괴될 수도 있다", "공격하도록 내버려",
        "작은 대가", "작은 대가를 치를",
    ))
    concrete = any(x in t for x in (
        "missile launched at los angeles", "missile launched at san diego",
        "attack on los angeles", "attack on san diego",
        "credible intelligence", "specific threat", "미사일 발사", "실제 공격",
        "구체적 위협", "신뢰할 만한 정보",
    ))
    return trump and cities and rhetoric and not concrete


def _mokha_counteroffensive_context(row):
    """후티의 과거 목하 점령을 현재 사실로 재생산하지 않고 현재 반격을 잡는다."""
    t = _text(row)
    mokha = any(x in t for x in ("mokha", "mocha", "al-makha", "목하", "모카"))
    houthi = any(x in t for x in ("houthi", "houthis", "후티"))
    current = any(x in t for x in (
        "counteroffensive", "counter-offensive", "reclaim", "recapture", "retake",
        "expel", "free bab al-mandeb", "saudi-backed forces", "yemeni forces",
        "탈환 공세", "탈환작전", "탈환 작전", "반격", "되찾", "축출",
        "사우디 지원 예멘군", "예멘 정부군",
    ))
    return mokha and houthi and current


def _stale_mokha_capture_only(row):
    t = _text(row)
    mokha = any(x in t for x in ("mokha", "mocha", "al-makha", "목하", "모카"))
    houthi = any(x in t for x in ("houthi", "houthis", "후티"))
    capture = any(x in t for x in (
        "captured mokha", "seized mokha", "control of mokha", "took mokha",
        "목하를 점령", "모카를 점령", "목하 장악", "모카 장악",
    ))
    old = any(x in t for x in (
        "last month", "early september", "in september", "since september",
        "지난달", "9월 초", "9월에", "9월부터",
    ))
    return mokha and houthi and capture and old and not _mokha_counteroffensive_context(row)


def _tass_russian_strike_claim(row):
    src = " ".join([str(row.get("source", "")), str(row.get("link", ""))]).lower()
    t = _text(row)
    tass = "tass" in src
    exact = "2197955" in src
    actors = any(x in t for x in ("russian troops", "russian forces", "russian defense ministry", "러시아군", "러시아 국방부"))
    action = any(x in t for x in ("hit", "struck", "strike", "attacked", "destroyed", "타격", "공격"))
    objects = any(x in t for x in ("poltava", "odessa", "odesa", "radar", "data center", "데이터센터", "레이더"))
    return tass and (exact or (actors and action and objects))


def _tass_largest_drone_attack(row):
    src = " ".join([str(row.get("source", "")), str(row.get("link", ""))]).lower()
    t = _text(row)
    return "tass" in src and (
        "2197959" in src
        or (
            any(x in t for x in ("largest drone attack", "biggest drone attack", "최대 규모의 드론 공격", "최대 규모 드론 공격"))
            and any(x in t for x in ("2026", "tass calculation", "tass calculations", "tass 집계", "타스 집계"))
        )
    )


def _energy_announcement_unverified(row):
    """An announcement or press account is not independently verified implementation."""
    return bool(energy_pause._marks(row)) and not row.get("energy_bilateral_implementation_verified", False)


def emergency_marks(row):
    marks = list(_orig_emergency_marks(row))
    if _aramco_fire_unattributed(row):
        marks = [m for m in marks if m != "후티리야드미사일위협"]
    return sorted(set(marks))


prev._emergency_marks = emergency_marks


def marks(row):
    china_stage = _china_fuel_stage(row)
    if china_stage:
        return [CHINA_FUEL_MARKS[china_stage]]
    out = list(_orig_marks(row))
    if _energy_announcement_unverified(row):
        out.append("에너지휴전발표양측이행미확인")
    if _aramco_houthi_claim(row):
        out.append("후티리야드아람코공격주장")
    if _future_refinery_policy(row):
        out.append("러정유시설보복공격확대예고")
    if _aramco_fire_unattributed(row):
        out.append("리야드아람코화재원인미확정")
    if _peace_conditions_commentary(row):
        out.append("러시아종전조건입장표명")
    if _lukoil_side_deal(row):
        out.append("루코일종전협상연계상업거래")
    if _hormuz_tanker_attack(row):
        out.append("호르무즈유조선피격클러스터")
    if _hormuz_on_peace_attack(row):
        out.append("호르무즈온피스유조선피격")
    if _iran_south_unattributed_explosions(row):
        out.append("이란남부폭발원인미확정")
    if _saudi_east_west_pipeline_recovery(row):
        out.append("사우디동서송유관회복")
    if _israel_oct7_abroad_warning(row):
        out.append("이스라엘10월7일해외공격위험경고")
    if _vance_iran_enrichment_condition(row):
        out.append("미국부통령이란농축종전조건")
    if _trump_iran_midterm_no_strike(row):
        out.append("트럼프이란중간선거전공격유예")
    if _iran_three_day_strike_plan(row):
        out.append("미국이란3일집중공격계획보도")
    if _trump_iran_midterm_pledge_reversal(row):
        out.append("트럼프이란공격유예철회가능성")
    if _iran_direct_talks_denial_only(row):
        out.append("이란직접협상부인")
    if _non_concrete_endgame_rhetoric(row):
        out.append("종전전망성발언")
    if _conditional_military_threat(row):
        out.append("조건부군사위협")
    if _statement_only_no_action(row):
        out.append("발언단독행동미확인")
    if _saudi_riyadh_intercept_vs_claim(row):
        out.append("사우디리야드후티미사일요격확인")
    if _saudi_houthi_airport_refinery_cluster(row):
        out.append("사우디후티공항정유시설공격클러스터")
    if _aden_airport_attack_cluster(row):
        out.append("예멘아덴공항후티공격클러스터")
    if _mokha_counteroffensive_context(row):
        out.append("목하탈환공세")
    if _tass_russian_strike_claim(row):
        out.append("러시아국방부타격주장")
    if _tass_largest_drone_attack(row):
        out.append("TASS러시아최대드론공격집계")
    out = [m for m in out if not (_aramco_fire_unattributed(row) and m == "후티리야드미사일위협")]
    return sorted(set(out))


prev._marks = marks


def korean_title(ms):
    if "에너지휴전발표양측이행미확인" in ms:
        return "트럼프의 우크라이나·러시아 에너지 휴전 발표 — 우크라이나 조건부 동참·러시아 공식 확인·실제 이행 미확정"
    if "후티리야드아람코공격주장" in ms:
        return "후티, 리야드 Aramco 시설 미사일·드론 공격 주장 — 사우디·Aramco 독립 확인 대기"
    if "리야드아람코화재원인미확정" in ms:
        return "리야드 아람코 시설 인근 화재·연기 — 공격 여부·원인·배후 미확정"
    if "러정유시설보복공격확대예고" in ms:
        return "우크라이나, 러시아 정유시설 공격 확대 예고 — 실제 신규 피격 확인과 구분"
    if "러시아종전조건입장표명" in ms:
        return "메드베데프, 우크라이나 종전 조건 재확인 — 실제 합의 진전이 아닌 러시아 측 입장 표명"
    if "루코일종전협상연계상업거래" in ms:
        return "종전 협상 과정에서 루코일 해외자산 매각 논의 — 휴전 진전과 별개의 상업거래"
    if "사우디동서송유관회복" in ms:
        return "사우디 동서 송유관 재가동 — 하루 580만배럴 수송 회복, 호르무즈 우회 공급능력 개선"
    if "호르무즈온피스유조선피격" in ms:
        return "호르무즈 해협서 MT On Peace 발사체 피격 — 선원 12명 부상(인도인 11명), 오만으로 치료 이송·공격 주체 미확정"
    if "이란남부폭발원인미확정" in ms:
        return "이란 남부 시리크·게슘·미나브 일대 폭발음 — 원인·공격 주체 미확정, 발사체·공습 공식 확인 대기"
    if "호르무즈유조선피격클러스터" in ms:
        return "호르무즈 유조선 피격 지속 — 미확인 발사체·선박 피해를 실제 해상안보 사건으로 추적"
    if "이스라엘10월7일해외공격위험경고" in ms:
        return "이스라엘 국가안보회의, 10월 7일 3주년 전후 해외의 이스라엘인·유대인 대상 공격 위험 증가 경고 — 실제 공격 발생 아님"
    if "미국부통령이란농축종전조건" in ms:
        return "미국 부통령 JD Vance, 이란이 전쟁 종식을 원하면 우라늄 농축 능력을 의미 있게 감축해야 한다고 제시 — 미국 측 협상 조건, 합의 진전 아님"
    if "트럼프이란중간선거전공격유예" in ms:
        return "트럼프, 11월 3일 미국 중간선거 전 이란 추가 공격 없다고 발표 — 대통령 발언 확인, 봉쇄 유지·휴전 합의 미확정"
    if "미국이란3일집중공격계획보도" in ms:
        return "미 국방부의 이란 3일 집중공격 방안 보도 — 계획·검토 단계, 대통령 승인·실제 공습 확인되지 않음"
    if "트럼프이란공격유예철회가능성" in ms:
        return "트럼프, 이란 선거 전 공격 유예 입장 재검토·번복 신호 — 실제 공격 명령·피격 여부 별도 확인"
    if "이란직접협상부인" in ms:
        return "이란 측, 미국과 직접협상은 부인 — 중재국 메시지 교환·간접 접촉 가능성과 전체 협상 결렬을 구분"
    if "종전전망성발언" in ms:
        return "전쟁·분쟁 종식이 가까워졌다는 전망성 발언 — 구체적 휴전 합의·협상 재개·일정 확정 전에는 실제 진전으로 보지 않음"
    if "조건부군사위협" in ms:
        return "이란군, 필요할 경우 선제공격에 나설 수 있다고 경고 — 실제 공격 발생이 아닌 조건부 군사위협"
    if "사우디리야드후티미사일요격확인" in ms:
        return "사우디 주도 연합군, 리야드 북쪽 상공서 후티 탄도미사일 요격 확인 — 후티의 리야드 공항 등 타격 주장은 사우디 확인 전"
    if "예멘아덴공항후티공격클러스터" in ms:
        return "후티, 예멘 아덴 국제공항에 탄도미사일·드론 공격 — 동일 사건의 매체별 재보도는 1건으로 묶음"
    if "목하탈환공세" in ms:
        return "사우디 지원 예멘군, 후티가 장악했던 목하·바브엘만데브 일대 탈환 공세 — 후티의 9월 점령은 배경"
    if "러시아국방부타격주장" in ms:
        return "러시아 국방부, 폴타바·오데사 등에서 우크라이나군 레이더·데이터센터를 타격했다고 주장 — 독립 확인 전"
    if "TASS러시아최대드론공격집계" in ms:
        return "TASS 집계: 러시아가 2026년 최대 규모 드론 공격을 받았다고 보도 — 세부 피해·귀속은 추가 확인"
    return _orig_korean_title(ms)


prev._korean_title = korean_title


def signals(ms):
    out = []
    if "에너지휴전발표양측이행미확인" in ms:
        out.append("🟡 미국 대통령의 에너지 휴전 발표 단계 — 양측 독립 확인·발효 일정·실제 공격 중단 확인 전에는 휴전 성립으로 표시하지 않음")
    if "후티리야드아람코공격주장" in ms:
        out.append("🔴 후티가 리야드 Aramco 시설을 탄도미사일·드론으로 공격했다고 주장 — 현장 화재·연기와 별개로 사우디·Aramco의 피해·요격·원인 공식 확인은 후속 검증")
    if "리야드아람코화재원인미확정" in ms:
        out.append("🟡 Reuters는 리야드 Aramco 시설 인근 화재·연기를 확인했지만 당시 공격 여부·원인·배후는 공식 확인 전")
    if "러정유시설보복공격확대예고" in ms:
        out.append("🟡 젤렌스키의 러시아 정유시설 공격 확대 방침·보복 예고 — 실제 신규 정유시설 피격·화재·가동중단과 분리")
    if "러시아종전조건입장표명" in ms:
        out.append("🟡 메드베데프가 우크라이나 평화 조건을 재확인한 입장 표명 — 회담 타결·휴전 합의로 승격하지 않음")
    if "루코일종전협상연계상업거래" in ms:
        out.append("🟡 푸틴·미 특사 간 루코일 해외자산 매각 논의 — 종전회담과 같은 자리에서 논의됐지만 휴전 진전 자체는 아님")
    if "호르무즈온피스유조선피격" in ms:
        out.append("🔴 MT On Peace가 호르무즈 해협에서 발사체에 피격돼 선원 12명이 부상(인도인 11명) — 오만 당국이 치료 이송, 공격 주체는 미확정")
    elif "호르무즈유조선피격클러스터" in ms:
        out.append("🔴 UKMTO 기준 호르무즈·오만 인근 유조선의 미확인 발사체 피격이 반복 — 동일 사건 재인용과 실제 추가 피격을 분리")
    if "이란남부폭발원인미확정" in ms:
        out.append("🟡 이란 남부 시리크·게슘·미나브 일대에서 복수 폭발음 보도 — 원인·공격 주체가 확인되기 전에는 실제 공습·피격으로 승격하지 않음")
    if "사우디동서송유관회복" in ms:
        out.append("🟢 사우디 동서 송유관 원유 수송이 하루 580만배럴 수준으로 회복 — 과거 공격의 현재 신규 확전이 아니라 실물 공급 복구 신호")
    if "이스라엘10월7일해외공격위험경고" in ms:
        out.append("🟡 이스라엘 국가안보회의가 10월 7일 3주년 전후 해외 공격 위험 증가를 경고 — 실제 공격 발생과는 구분")
    if "미국부통령이란농축종전조건" in ms:
        out.append("🟡 미국 부통령 JD Vance가 이란의 우라늄 농축 능력 감축을 전쟁 종식 조건으로 제시 — 미국 측 협상 조건이며 합의 진전 자체는 아님")
    if "트럼프이란중간선거전공격유예" in ms:
        out.append("🟡 트럼프 10월 8일 공개 발언: 11월 3일 중간선거 이전 미국의 이란 추가공격을 하지 않겠다는 입장 — 봉쇄는 유지, 합의·휴전은 확정되지 않음; 11월 4일 공격 결정도 아님")
    if "미국이란3일집중공격계획보도" in ms:
        out.append("🟡 미국 언론 보도에 따르면 미 국방부가 약 3일간의 집중공격 방안을 준비 — 실행 명령·공격 개시가 아니며 11월 3일 이후 공격 확정도 아님")
    if "트럼프이란공격유예철회가능성" in ms:
        out.append("🟡 선거 전 이란 공격 유예 방침 변경 가능성 — 대통령의 입장 변화와 실제 군사작전 개시는 별도로 확인")
    if "이란직접협상부인" in ms:
        out.append("🟡 이란 측의 직접협상 부인은 대면협상 부재 확인 — 중재국을 통한 메시지 교환·간접 접촉까지 결렬됐다는 뜻은 아님")
    if "종전전망성발언" in ms:
        out.append("🟡 종전이 가까워졌다는 평가·전망 — 구체적 합의문, 협상 재개, 회담 일정이 확인되기 전에는 실제 종전 진전으로 승격하지 않음")
    if "조건부군사위협" in ms:
        out.append("🟡 이란군의 선제공격 가능성 경고 — 조건부·미래형 발언이며 실제 공격 개시와 분리")
    if "사우디리야드후티미사일요격확인" in ms:
        out.append("🔴 사우디 주도 연합군이 리야드 북쪽에서 후티 탄도미사일 요격을 확인 — 후티의 킹칼리드 국제공항 등 타격 주장은 사우디 확인 전")
    if "예멘아덴공항후티공격클러스터" in ms:
        out.append("🔴 예멘 교통부 기준 후티가 아덴 국제공항을 탄도미사일·드론으로 공격 — 동일 사건의 연합뉴스TV·KBS 등 재보도는 중복 송출하지 않음")
    if "목하탈환공세" in ms:
        out.append("🔴 현재 변화는 사우디 지원 예멘군의 목하·바브엘만데브 탈환 공세 — 후티의 9월 목하 점령을 신규 속보로 재사용하지 않음")
    if "러시아국방부타격주장" in ms:
        out.append("🔴 러시아 국방부가 폴타바·오데사 등에서 레이더·데이터센터를 타격했다고 주장 — TASS 중계이며 독립 확인 전")
    if "TASS러시아최대드론공격집계" in ms:
        out.append("🔴 TASS 집계로 러시아의 2026년 최대 규모 드론 공격 보도 — 피해·발사 주체·규모는 독립 자료로 추가 확인")

    # 이 게이트에서 의미를 확정한 사건은 상위 모듈의 범용 신호를 덧붙이지 않는다.
    # 그래야 '공격 확대 예고'가 '실제 피격', '상업거래'가 '휴전 진전'으로 다시 오염되지 않는다.
    custom = {
        "후티리야드아람코공격주장", "리야드아람코화재원인미확정",
        "러정유시설보복공격확대예고", "러시아종전조건입장표명",
        "루코일종전협상연계상업거래", "호르무즈유조선피격클러스터",
        "이스라엘10월7일해외공격위험경고", "호르무즈온피스유조선피격",
        "트럼프이란중간선거전공격유예", "트럼프이란공격유예철회가능성",
        "미국이란3일집중공격계획보도",
        "미국부통령이란농축종전조건", "사우디리야드후티미사일요격확인",
        "이란남부폭발원인미확정", "사우디동서송유관회복",
        "목하탈환공세", "러시아국방부타격주장", "TASS러시아최대드론공격집계",
        "예멘아덴공항후티공격클러스터", "종전전망성발언", "조건부군사위협",
        "이란직접협상부인", "에너지휴전발표양측이행미확인",
    }
    if set(ms) & custom:
        return out
    return _orig_signals(ms)


prev._signals = signals


def score_item(row, now):
    # 송출 직전 품질게이트(3시간)와 후보 선별 기준을 동일하게 맞춘다.
    # 공개시각을 확인하지 못한 기사는 "신규/속보"로 승격하지 않는다.
    age = watch.age_minutes(row, now)
    fresh_limit = int(getattr(prev, "FRESH_NEWS_MAX_MINUTES", 3 * 60))
    if age is None:
        return 0, []
    if age > fresh_limit:
        return 0, []
    china_stage = _china_fuel_stage(row)
    if china_stage:
        if not _china_fuel_trusted(row):
            return 0, []
        row["title_ko"] = _china_fuel_title(row, china_stage)
        _CHINA_TITLE_OVERRIDES[str(row.get("title_original", ""))] = row["title_ko"]
        row["signals_ko"] = _china_fuel_signals(row, china_stage)
        row["china_fuel_stage"] = china_stage
        stage_tag = {
            "report": "수출승인업계보도", "approval": "수출승인공식발표",
            "shipment": "선적재개보도", "customs": "세관실적확인",
            "restriction": "수출제한", "revision": "수출물량변경",
        }[china_stage]
        return 100, sorted(["중국·정제연료", stage_tag, "공급변화", "원유와구분"])
    # 미국 11/3 선거일 종료 후에는 기존 10/8 발언을 새 정책 변화로 재송출하지 않는다.
    # 미국 동부시각 11/4 00:00 = 한국시각 11/4 14:00 (2026년 표준시).
    election_end_kst = dt.datetime(2026, 11, 4, 14, 0, tzinfo=watch.KST)
    if now >= election_end_kst and _trump_iran_midterm_no_strike(row):
        return 0, []
    if _regional_recap_without_discrete_event(row) or _historical_kuwait_base_footage(row):
        return 0, []
    # 이미 확인된 10/8 정책 발언을 생소한 출처가 되풀이하더라도
    # 일반 전쟁 기사로 재분류하지 않는다. 신뢰 매체가 아니면 송출 보류.
    if _trump_iran_midterm_no_strike(row, trust_required=False) and not _trump_iran_midterm_no_strike(row):
        return 0, []
    if _iran_three_day_strike_plan(row, trust_required=False) and not _iran_three_day_strike_plan(row):
        return 0, []
    if (
        _trump_la_sd_hypothetical(row)
        or _recycled_iran_full_scale_war_rhetoric(row)
        or _stale_mokha_capture_only(row)
        or _tass_turkmenistan_visit_noise(row)
        or _south_korea_russia_fuel_background(row)
    ):
        return 0, []
    score, tags = _orig_score_item(row, now)
    ms = set(marks(row))
    tags = list(tags or [])
    yellow = {
        "러정유시설보복공격확대예고", "리야드아람코화재원인미확정",
        "러시아종전조건입장표명", "루코일종전협상연계상업거래",
        "이스라엘10월7일해외공격위험경고", "이란남부폭발원인미확정",
        "종전전망성발언", "조건부군사위협", "발언단독행동미확인",
        "에너지휴전발표양측이행미확인",
    }
    if ms & yellow:
        tags = [t for t in tags if t not in ("확전", "휴전·평화", "재건", "종전·협상")]
        tags += ["협상·위협제약"]
        score = max(score, 98)
    if "에너지휴전발표양측이행미확인" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = signals(ms)
        tags = [t for t in tags if t not in ("확전", "휴전·평화", "재건", "종전·협상", "에너지부분휴전")]
        tags += ["우크라이나·러시아", "미국대통령발표", "양측이행미확인", "휴전발효미확인"]
        score = max(score, 98)
    if "미국이란3일집중공격계획보도" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("확전", "확전위험", "휴전·평화", "재건", "종전·협상")]
        tags += ["미국·이란", "공격계획보도", "승인미확정", "실제공격아님", "3일작전방안"]
        score = max(score, 99)
    if "트럼프이란중간선거전공격유예" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("확전", "확전위험", "휴전·평화", "재건", "종전·협상")]
        tags += ["미국·이란", "대통령공개발언", "선거전공격유예", "11월3일", "봉쇄유지", "휴전미확정"]
        score = max(score, 100)
    if "트럼프이란공격유예철회가능성" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("확전", "휴전·평화", "재건", "종전·협상")]
        tags += ["미국·이란", "공격유예재검토", "실제공격미확인", "11월3일"]
        score = max(score, 100)
    if "러정유시설보복공격확대예고" in ms:
        tags += ["우크라이나·러시아", "확전위험", "공격확대예고"]
    if "후티리야드아람코공격주장" in ms:
        tags = [t for t in tags if t not in ("휴전·평화", "재건", "종전·협상")]
        tags += ["사우디·후티", "확전", "Aramco", "공격주장", "공식확인대기"]
        score = max(score, 100)
    if "리야드아람코화재원인미확정" in ms:
        tags += ["사우디·아람코", "에너지시설위험", "원인미확정"]
    if "러시아종전조건입장표명" in ms:
        tags += ["우크라이나·러시아", "종전조건", "입장표명"]
    if "루코일종전협상연계상업거래" in ms:
        tags += ["우크라이나·러시아", "협상연계상업거래", "이해충돌점검"]
    if "이스라엘10월7일해외공격위험경고" in ms:
        row["title_ko"] = korean_title(ms)
        tags = [t for t in tags if t not in ("확전", "휴전·평화", "재건", "종전·협상")]
        tags += ["이스라엘", "해외안보경고", "실제공격아님"]
        score = max(score, 98)
    if "미국부통령이란농축종전조건" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("확전", "휴전·평화", "재건", "종전·협상")]
        tags += ["미국·이란", "협상조건", "합의진전아님", "JD Vance"]
        score = max(score, 98)
    if "이란직접협상부인" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("확전", "확전위험", "재확전위험", "휴전·평화", "재건")]
        tags += ["이란·미국", "직접협상부인", "간접접촉별도확인", "군사확전아님"]
        score = max(score, 98)
    if "종전전망성발언" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("확전", "휴전·평화", "재건", "종전·협상")]
        tags += ["전망성발언", "합의진전아님"]
        score = max(score, 98)
    if "조건부군사위협" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("확전", "휴전·평화", "재건", "종전·협상")]
        tags += ["군사위협", "조건부발언", "실제공격아님"]
        score = max(score, 98)
    if "발언단독행동미확인" in ms:
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("확전", "휴전·평화", "재건", "종전·협상")]
        tags += ["발언단독", "실제행동미확인"]
        score = max(score, 92)
    if "사우디리야드후티미사일요격확인" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("휴전·평화", "재건", "종전·협상")]
        tags += ["사우디·후티", "확전", "미사일요격확인", "공항타격주장미확인"]
        score = max(score, 100)
    if "예멘아덴공항후티공격클러스터" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("휴전·평화", "재건", "종전·협상")]
        tags += ["예멘·후티", "확전", "아덴국제공항", "민간항공위험"]
        score = max(score, 100)
    if "이란남부폭발원인미확정" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("확전", "휴전·평화", "재건", "종전·협상")]
        tags += ["이란·호르무즈", "원인미확정", "공식확인대기"]
        score = max(score, 98)
    if "사우디동서송유관회복" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("확전", "휴전·평화", "재건", "종전·협상", "에너지위험", "반대신호")]
        tags += ["사우디", "실물공급회복", "원유수송회복", "580만배럴"]
        score = max(score, 100)
    if "호르무즈온피스유조선피격" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("휴전·평화", "재건", "종전·협상")]
        tags += ["이란·호르무즈", "확전", "해상안보", "유조선피격", "MT On Peace", "선원12명부상"]
        score = max(score, 100)
    if "호르무즈유조선피격클러스터" in ms:
        tags = [t for t in tags if t not in ("휴전·평화", "재건", "종전·협상")]
        tags += ["이란·호르무즈", "확전", "해상안보", "유조선피격"]
        score = max(score, 100)
    if "목하탈환공세" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("휴전·평화", "재건", "종전·협상")]
        tags += ["예멘·후티", "확전", "해상병목", "탈환공세"]
        score = max(score, 100)
    if "러시아국방부타격주장" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("휴전·평화", "재건", "종전·협상")]
        tags += ["우크라이나·러시아", "확전", "러시아측주장", "독립확인대기"]
        score = max(score, 100)
    if "TASS러시아최대드론공격집계" in ms:
        row["title_ko"] = korean_title(ms)
        row["signals_ko"] = []
        tags = [t for t in tags if t not in ("휴전·평화", "재건", "종전·협상")]
        tags += ["우크라이나·러시아", "확전", "TASS집계", "독립확인필요"]
        score = max(score, 100)
    if _kyiv_bridge_attack(row) or _kyiv_evacuation_strike_warning(row):
        tags = [t for t in tags if t not in ("휴전·평화", "재건", "종전·협상")]
        tags += ["우크라이나·러시아", "확전", "인프라위험"]
        score = max(score, 100)
    return min(score, 100), sorted(set(tags))


watch.score_item = score_item


def _stable_source_url(row):
    raw = (row.get("resolved_url") or row.get("link") or "").strip()
    if not raw:
        return None
    try:
        p = urllib.parse.urlparse(raw)
        host = p.netloc.lower().replace("www.", "")
        path = re.sub(r"/+$", "", p.path or "/")
        if any(x in host for x in ("reuters.com", "apnews.com", "ukmto.org")) and path:
            return host + path.lower()
    except Exception:
        return None
    return None


def _us_qeshm_strike_event(row):
    """같은 날 미군의 이란 케슘섬 타격 재보도를 동일 사건으로 식별한다.

    단순 폭발음, 장래 공격 계획, 이후 명시된 별도 공격은 섞지 않는다.
    """
    title = " ".join(str(row.get(k, "")) for k in ("title_original", "title", "title_ko")).lower()
    qeshm = any(x in title for x in ("qeshm", "gheshm", "keshm", "케슘", "게슘"))
    us = any(x in title for x in ("u.s.", "us ", "america", "american", "미국", "美,", "미군", "美 "))
    iran = any(x in title for x in ("iran", "이란"))
    strike = any(x in title for x in ("strike", "struck", "airstrike", "attacked", "attack on", "공습", "타격", "공격"))
    non_event = any(x in title for x in ("plans to", "may strike", "could strike", "proposal", "strike threat",
                                         "계획", "검토", "예고", "우려", "가능성", "공격 경고"))
    separate_wave = any(x in title for x in ("second wave", "another strike", "additional strike",
                                             "2차 공습", "추가 공습", "재공습", "다시 공습"))
    return qeshm and us and iran and strike and not (non_event or separate_wave)


def item_id(row):
    if _us_qeshm_strike_event(row):
        event_day = _published_day(row)
        # 기존에 송출되어 seen 처리된 11/3 원보도 ID를 유지한다.
        # 새 canonical ID를 만들면 수정 직후 같은 사건을 재발송할 수 있다.
        if event_day == "2026-11-03":
            return "11f7a256925e0247b456"
        return hashlib.sha256(("event|us-iran|qeshm-strike|" + event_day).encode()).hexdigest()[:20]
    china_stage = _china_fuel_stage(row)
    if china_stage:
        return _china_fuel_event_id(row, china_stage)
    # 같은 작전 보도는 출처와 무관하게 하나의 사건 ID로 식별한다.
    # 신뢰도가 낮은 매체만 있는 경우 실제 알림에서는 별도 필터로 제외한다.
    if _iran_three_day_strike_plan(row, trust_required=False):
        return hashlib.sha256(b"event|us-iran|pentagon-three-day-strike-plan|2026-10-08").hexdigest()[:20]
    if _trump_iran_midterm_no_strike(row):
        return hashlib.sha256(b"event|us-iran|trump-no-strikes-before-midterms|2026-10-08").hexdigest()[:20]
    if _trump_iran_midterm_pledge_reversal(row):
        return hashlib.sha256(("event|us-iran|trump-strike-pledge-reversal|" + _published_day(row)).encode()).hexdigest()[:20]
    if _iran_direct_talks_denial_only(row):
        return hashlib.sha256(("event|iran-us|direct-talks-denial|" + _published_day(row)).encode()).hexdigest()[:20]
    if _conditional_military_threat(row):
        return hashlib.sha256(("event|conditional-military-threat|" + _published_day(row)).encode()).hexdigest()[:20]
    if _non_concrete_endgame_rhetoric(row):
        return hashlib.sha256(("event|endgame-rhetoric|" + _published_day(row)).encode()).hexdigest()[:20]
    if _aden_airport_attack_cluster(row):
        return hashlib.sha256(("event|yemen-houthi|aden-airport-attack|" + _published_day(row)).encode()).hexdigest()[:20]
    if _vance_iran_enrichment_condition(row):
        return hashlib.sha256(("event|us-iran|vance-enrichment-condition|" + _published_day(row)).encode()).hexdigest()[:20]
    if _saudi_riyadh_intercept_vs_claim(row):
        return hashlib.sha256(("event|saudi-houthi|riyadh-missile-intercept|" + _published_day(row)).encode()).hexdigest()[:20]
    if _saudi_east_west_pipeline_recovery(row):
        return hashlib.sha256("event|saudi|east-west-pipeline-recovery|2026-10-06".encode()).hexdigest()[:20]
    if _hormuz_on_peace_attack(row):
        return hashlib.sha256("event|hormuz|mt-on-peace|2026-10-06".encode()).hexdigest()[:20]
    if _iran_south_unattributed_explosions(row):
        key = f"iran-south|unattributed-explosions|{_published_day(row)}"
        return hashlib.sha256(("event|" + key).encode()).hexdigest()[:20]
    if _saudi_houthi_airport_refinery_cluster(row):
        if _saudi_oct06_attack_signature(row):
            key = "saudi-houthi|airport-refinery-attack|2026-10-06"
        else:
            key = f"saudi-houthi|airport-refinery-attack|{_cluster_day(row, 12)}"
        if _new_saudi_houthi_attack_variant(row):
            norm = re.sub(r"\W+", " ", _title(row)).strip()
            key += "|additional|" + norm[:80]
        return hashlib.sha256(("event|" + key).encode()).hexdigest()[:20]
    if _israel_oct7_abroad_warning(row):
        key = f"israel|oct7-abroad-warning|{_published_day(row)}"
        return hashlib.sha256(("event|" + key).encode()).hexdigest()[:20]
    if _hormuz_tanker_attack(row):
        key = f"hormuz|tanker-attack-cluster|{_published_day(row)}"
        if _new_tanker_attack_variant(row):
            norm = re.sub(r"\W+", " ", _title(row)).strip()
            key += "|additional|" + norm[:80]
        return hashlib.sha256(("event|" + key).encode()).hexdigest()[:20]
    if _future_refinery_policy(row):
        return hashlib.sha256(("event|ukraine-russia|refinery-retaliation-policy|" + _week_key()).encode()).hexdigest()[:20]
    if _lukoil_side_deal(row):
        return hashlib.sha256(("event|ukraine-russia|lukoil-side-deal|" + _week_key()).encode()).hexdigest()[:20]
    if _aramco_fire_unattributed(row):
        return hashlib.sha256(("event|saudi-aramco|riyadh-unattributed-fire|" + _published_day(row)).encode()).hexdigest()[:20]
    if _peace_conditions_commentary(row):
        return hashlib.sha256(("event|ukraine-russia|peace-conditions-commentary|" + _published_day(row)).encode()).hexdigest()[:20]
    stable = _stable_source_url(row)
    if stable:
        return hashlib.sha256(("url|" + stable).encode()).hexdigest()[:20]
    return _orig_item_id(row)


watch.item_id = item_id


def topic_label(row):
    if _energy_announcement_unverified(row):
        return "우크라이나·러시아 · 에너지 휴전 발표·양측 검증 대기"
    if _china_fuel_stage(row):
        return "중국 · 정제연료 수출·공급변화"
    ms = set(marks(row))
    if "후티리야드아람코공격주장" in ms:
        return "사우디·후티 · Aramco 공격 주장"
    if "리야드아람코화재원인미확정" in ms:
        return "사우디·아람코 · 화재 원인 미확정"
    if "러정유시설보복공격확대예고" in ms:
        return "우크라이나·러시아 · 정유시설 보복 공격 예고"
    if "러시아종전조건입장표명" in ms:
        return "우크라이나·러시아 · 종전 조건 입장"
    if "루코일종전협상연계상업거래" in ms:
        return "우크라이나·러시아 · 종전협상 연계 상업거래"
    if "호르무즈온피스유조선피격" in ms:
        return "이란·호르무즈 · MT On Peace 피격"
    if "이란남부폭발원인미확정" in ms:
        return "이란 남부 · 폭발 원인 미확정"
    if "호르무즈유조선피격클러스터" in ms:
        return "이란·호르무즈 · 유조선 피격"
    if "이스라엘10월7일해외공격위험경고" in ms:
        return "이스라엘 · 10월 7일 해외 공격 위험 경고"
    if "미국부통령이란농축종전조건" in ms:
        return "미국·이란 · 종전 협상 조건"
    if "트럼프이란중간선거전공격유예" in ms:
        return "미국·이란 · 11월 3일 전 추가공격 유예 발언"
    if "미국이란3일집중공격계획보도" in ms:
        return "미국·이란 · 3일 집중공격 계획 보도"
    if "트럼프이란공격유예철회가능성" in ms:
        return "미국·이란 · 선거 전 공격유예 입장 변경"
    if "이란직접협상부인" in ms:
        return "이란·미국 · 직접협상 부인·간접접촉 구분"
    if "종전전망성발언" in ms:
        return "전쟁·외교 · 종전 전망성 발언"
    if "조건부군사위협" in ms:
        return "이란 · 조건부 선제공격 경고"
    if "발언단독행동미확인" in ms:
        return "전쟁·외교 · 발언 단독"
    if "사우디리야드후티미사일요격확인" in ms:
        return "사우디·후티 · 리야드 미사일 요격"
    if "예멘아덴공항후티공격클러스터" in ms:
        return "예멘·후티 · 아덴 국제공항 공격"
    if "사우디동서송유관회복" in ms:
        return "사우디 · 동서 송유관 공급회복"
    if "사우디후티공항정유시설공격클러스터" in ms:
        return "사우디·후티"
    if "목하탈환공세" in ms:
        return "예멘·후티·바브엘만데브 · 탈환 공세"
    if "러시아국방부타격주장" in ms:
        return "우크라이나·러시아 · 러시아 국방부 타격 주장"
    if "TASS러시아최대드론공격집계" in ms:
        return "우크라이나·러시아 · 대규모 드론 공격"
    return _orig_topic_label(row)


watch.topic_label = topic_label
try:
    prev.clean_mod.clean_topic_label = topic_label
except Exception:
    pass


def final_color(row):
    if _energy_announcement_unverified(row):
        return "yellow"
    china_stage = _china_fuel_stage(row)
    if china_stage:
        return "green" if china_stage == "customs" else "yellow"
    ms = set(marks(row))
    if "사우디동서송유관회복" in ms:
        return "green"
    if "후티리야드아람코공격주장" in ms:
        return "red"
    if "사우디리야드후티미사일요격확인" in ms:
        return "red"
    if "예멘아덴공항후티공격클러스터" in ms:
        return "red"
    if "미국부통령이란농축종전조건" in ms:
        return "yellow"
    if "트럼프이란중간선거전공격유예" in ms or "트럼프이란공격유예철회가능성" in ms:
        return "yellow"
    if "미국이란3일집중공격계획보도" in ms:
        return "yellow"
    if "이란직접협상부인" in ms:
        return "yellow"
    if "종전전망성발언" in ms:
        return "yellow"
    if "조건부군사위협" in ms:
        return "yellow"
    if "발언단독행동미확인" in ms:
        return "yellow"
    if ms & {
        "러정유시설보복공격확대예고", "리야드아람코화재원인미확정",
        "러시아종전조건입장표명", "루코일종전협상연계상업거래",
        "이스라엘10월7일해외공격위험경고", "이란남부폭발원인미확정",
    }:
        return "yellow"
    if "호르무즈온피스유조선피격" in ms:
        return "red"
    if "호르무즈유조선피격클러스터" in ms:
        return "red"
    if ms & {"목하탈환공세", "러시아국방부타격주장", "TASS러시아최대드론공격집계"}:
        return "red"
    if _kyiv_bridge_attack(row) or _kyiv_evacuation_strike_warning(row):
        return "red"
    return _orig_final_color(row)


prev._final_item_color = final_color
prev._emergency_color = final_color
guard._enhanced_body_color = final_color
guard.prev._strict_body_color = final_color
guard.prev.core._body_color = final_color


_PEACE_MARKS = {
    "아라치위트코프뉴욕회동확인", "이란뉴욕대표단외교전권", "뉴욕중재종전합의안협의",
    "미구체조치시외교재개환영", "이란직접협상확인", "정식휴전합의", "종전합의",
    "아라치미국체류추가협상",
}


def verdict(items):
    china_stages = [_china_fuel_stage(x) for x in items]
    china_stages = [s for s in china_stages if s]
    others = [x for x in items if not _china_fuel_stage(x)]
    if china_stages and not others:
        verified = "customs" in china_stages
        return (
            "<b>투자 판정</b>\n"
            "- <b>핵심:</b> 중국 정제연료 수출 관련 공급 변화 — 원유 생산량이나 군사적 휴전과는 다른 신호\n"
            + ("- <b>현재 단계:</b> 세관 실적 확인 단계\n" if verified else "- <b>현재 단계:</b> 업계 보도·승인·선적·변경 단계 — 실수출 실적 확인 전\n")
            + "- <b>시장:</b> 경유·휘발유·항공유의 공급압력과 정제마진에 영향 가능; 유가 하락 확정 아님\n"
            + "- <b>다음:</b> 중국 당국 확인 → 실제 선적 → 세관 수출량 → 품목별 정제마진"
        )
    if china_stages and others and not any(final_color(x) == "red" for x in others):
        return (
            "<b>투자 판정</b>\n"
            "- <b>핵심:</b> 중국 정제연료 공급회복 기대와 별도 외교·군사위험이 병존\n"
            "- <b>현재 단계:</b> 수출 승인 보도와 실제 선적·통관 실적은 구분\n"
            "- <b>시장:</b> 정제연료 공급완화는 상품별 정제마진에 작용하지만 해상보험·전쟁위험은 별개\n"
            "- <b>다음:</b> 선적·세관 확인, 호르무즈 항행, 별도 군사행동"
        )
    colors = [final_color(x) for x in items]
    red = "red" in colors
    yellow = "yellow" in colors
    all_marks = {m for x in items for m in marks(x)}
    peace = bool(all_marks & _PEACE_MARKS)
    supply_recovery = "사우디동서송유관회복" in all_marks
    if any(_kyiv_bridge_attack(x) or _kyiv_evacuation_strike_warning(x) for x in items):
        red = True
    if red and supply_recovery:
        return (
            "<b>투자 판정</b>\n"
            "- <b>핵심:</b> 실제 공격·해상안보 위험은 지속되지만 사우디 동서 송유관 수송은 하루 580만배럴 수준으로 회복\n"
            "- <b>현재 단계:</b> 군사 위험과 실물 공급 회복이 동시에 존재 — 과거 공격과 현재 재가동을 같은 확전 신호로 합치지 않음\n"
            "- <b>시장:</b> 해운·보험 위험프리미엄은 남지만 원유 공급 차질 압력은 일부 완화\n"
            "- <b>다음:</b> 송유관 지속 가동 → 얀부 선적 → 추가 공격 여부 → 실제 수출 물량"
        )
    if red and china_stages:
        return (
            "<b>투자 판정</b>\n"
            "- <b>핵심:</b> 실제 군사·해상안보 위험과 중국 정제연료 수출 재개 보도는 서로 다른 방향의 신호\n"
            "- <b>현재 단계:</b> 전쟁위험은 지속되며 중국은 수출 승인·선적·세관 실적의 확인 수준을 별도로 추적\n"
            "- <b>시장:</b> 경유·휘발유·항공유 공급완화 가능성에도 해상운송·보험 위험은 잔존\n"
            "- <b>다음:</b> 공격·항행 실제 변화, 중국 정제연료 선적량, 세관 통계"
        )
    if red and peace:
        return (
            "<b>투자 판정</b>\n"
            "- <b>핵심:</b> 실제 공격과 구체적 외교 진전이 동시에 존재\n"
            "- <b>현재 단계:</b> 혼재 단계 — 협상 문구보다 실제 교전 감소·합의 이행이 우선\n"
            "- <b>시장:</b> 군사 위험과 완화 기대가 충돌해 유가·해운·보험 변동성이 확대될 수 있음\n"
            "- <b>다음:</b> 실제 공격 빈도 → 공식 합의문 → 이행 여부"
        )
    if red:
        return (
            "<b>투자 판정</b>\n"
            "- <b>핵심:</b> 신규 변화의 중심은 실제 공격·해상안보·운영 위험\n"
            "- <b>현재 단계:</b> 군사·안보 위험 지속 — 상업거래나 조건 제시를 휴전 진전으로 보지 않음\n"
            "- <b>시장:</b> 유가·해운·보험 위험프리미엄 상승 압력\n"
            "- <b>다음:</b> 추가 공격 → 시설·선박 피해 → 운항 제한 → 실제 교전 강도"
        )
    if yellow and "트럼프이란중간선거전공격유예" in all_marks:
        return (
            "<b>투자 판정</b>\n"
            "- <b>핵심:</b> 트럼프의 11월 3일 전 이란 추가공격 유예 발언 확인\n"
            "- <b>현재 단계:</b> 대통령 발표·군사행동 유예 — 봉쇄 유지, 이란과 휴전·종전 합의 미확정\n"
            "- <b>시장:</b> 추가 미국 공습 우려 완화 가능성과 호르무즈 실제 운항·보험 위험은 별개\n"
            "- <b>다음:</b> 유예 입장 변경 → 실제 군사 명령·타격 → 중재 협상 결과 → 11월 3일 이후 별도 판단"
        )
    if yellow and any(_energy_announcement_unverified(x) for x in items):
        return (
            "<b>투자 판정</b>\n"
            "- <b>핵심:</b> 트럼프의 에너지 휴전 발표는 외교적 제안·발표 단계로, 실제 휴전 성립이 아님\n"
            "- <b>현재 단계:</b> 우크라이나의 조건부 동참 의사·러시아 공식 확인·실제 공격 중단을 각각 검증해야 함\n"
            "- <b>시장:</b> 정유시설·전력망 공격과 경유·전력 위험프리미엄 완화를 확정할 수 없음\n"
            "- <b>다음:</b> 양측 공식 합의 → 발효 시각 → 공격 중단 24·72시간 → 위반·피해 확인"
        )
    if yellow:
        return (
            "<b>투자 판정</b>\n"
            "- <b>핵심:</b> 공격 확대 예고·협상 조건·원인 미확정 위험·상업거래를 실제 공격이나 휴전 진전과 분리\n"
            "- <b>현재 단계:</b> 경계·협상 제약 단계 — 실제 행동 확인 전 방향성 과대평가 금지\n"
            "- <b>시장:</b> 확인 전에는 위험프리미엄의 방향보다 변동성 확대 요인\n"
            "- <b>다음:</b> 실제 공격 발생 → 공식 책임 확인 → 협상 결과 → 운영 영향"
        )
    return _orig_verdict(items)


guard._verdict = verdict


def semantic_fix(text):
    text = _orig_semantic_fix(text)
    lines = text.splitlines()
    item_re = re.compile(r"^(?:[🔴🟢🟡]\s+)?\[(속보|신규|후속)\]\s+<b>(\d+)\.\s+([^<]+)</b>")
    positions = [i for i, line in enumerate(lines) if item_re.search(line)]
    rendered = []
    for n, i in enumerate(positions):
        end = positions[n + 1] if n + 1 < len(positions) else len(lines)
        for j in range(i + 1, end):
            if lines[j] in ("<b>시장 파급</b>", "<b>시장 반응</b>", "<b>투자 판정</b>"):
                end = j
                break
        block = "\n".join(lines[i:end]).lower()
        m = item_re.search(lines[i])
        if not m:
            continue
        level, idx = m.group(1), m.group(2)
        marker = None
        topic = None
        if any(x in block for x in (
            "에너지 휴전 발표·양측 검증 대기",
            "에너지 휴전 발표 — 우크라이나 조건부 동참",
            "양측 독립 확인·발효 일정·실제 공격 중단 확인 전",
        )):
            marker, topic = "🟡", "우크라이나·러시아 · 에너지 휴전 발표·양측 검증 대기"
        elif "중국 · 정제연료 수출·공급변화" in block:
            marker = "🟢" if "세관실적확인" in block else "🟡"
            topic = "중국 · 정제연료 수출·공급변화"
        elif any(x in block for x in ("11월 3일 미국 중간선거 전 이란 추가 공격 없다고 발표", "11월 3일 중간선거 이전 미국의 이란 추가공격")):
            marker, topic = "🟡", "미국·이란 · 11월 3일 전 추가공격 유예 발언"
        elif any(x in block for x in ("3일 집중공격 방안 보도", "3일간의 집중공격 방안을 준비")):
            marker, topic = "🟡", "미국·이란 · 3일 집중공격 계획 보도"
        elif any(x in block for x in ("이란 선거 전 공격 유예 입장 재검토", "선거 전 이란 공격 유예 방침 변경")):
            marker, topic = "🟡", "미국·이란 · 선거 전 공격유예 입장 변경"
        elif any(x in block for x in ("동서 송유관 재가동", "하루 580만배럴 수송 회복", "실물 공급 복구 신호")):
            marker, topic = "🟢", "사우디 · 동서 송유관 공급회복"
        elif any(x in block for x in ("리야드 aramco 시설 미사일·드론 공격 주장", "리야드 aramco 시설을 탄도미사일·드론으로 공격했다고 주장")):
            marker, topic = "🔴", "사우디·후티 · Aramco 공격 주장"
        elif any(x in block for x in ("mt on peace", "선원 12명 부상(인도인 11명)")):
            marker, topic = "🔴", "이란·호르무즈 · MT On Peace 피격"
        elif any(x in block for x in ("원인·공격 주체 미확정", "원인 미확정 단계, 발사체·공습 확인 여부 추적")) and any(x in block for x in ("시리크", "게슘", "미나브")):
            marker, topic = "🟡", "이란 남부 · 폭발 원인 미확정"
        elif any(x in block for x in ("유조선 피격 지속", "유조선 잇달아 피격", "유조선 2척 피격")):
            marker, topic = "🔴", "이란·호르무즈 · 유조선 피격"
        elif any(x in block for x in ("정유시설 공격 확대 예고", "실제 신규 피격 확인과 구분")):
            marker, topic = "🟡", "우크라이나·러시아 · 정유시설 보복 공격 예고"
        elif any(x in block for x in ("아람코 시설 인근 화재·연기", "공격 여부·원인·배후 미확정")):
            marker, topic = "🟡", "사우디·아람코 · 화재 원인 미확정"
        elif any(x in block for x in ("종전 조건 재확인", "실제 합의 진전이 아닌 러시아 측 입장 표명")):
            marker, topic = "🟡", "우크라이나·러시아 · 종전 조건 입장"
        elif any(x in block for x in ("루코일 해외자산 매각", "휴전 진전과 별개의 상업거래")):
            marker, topic = "🟡", "우크라이나·러시아 · 종전협상 연계 상업거래"
        elif any(x in block for x in ("직접협상은 부인", "직접협상 부인", "no direct talks", "denies direct talks")):
            marker, topic = "🟡", "이란·미국 · 직접협상 부인·간접접촉 구분"
        elif any(x in block for x in ("10월 7일 3주년 전후 해외", "oct. 7 anniversary", "october 7 anniversary")):
            marker, topic = "🟡", "이스라엘 · 10월 7일 해외 공격 위험 경고"
        elif (
            " · 확전" in block
            or any(x in block for x in (
                "strikes on", "bridge attack", "bridge strikes", "massive retaliatory strikes",
                "미사일 공격", "드론 공격", "공습", "피격", "보복 공습", "대규모 보복",
            ))
        ):
            marker = "🔴"
            topic = m.group(3).strip()
        if marker:
            lines[i] = f"{marker} [{level}] <b>{idx}. {topic}</b>"
            rendered.append((marker, block))

    if rendered:
        lines = [line for line in lines if not (
            "<b>공격·확전</b>" in line or "<b>재건·휴전</b>" in line or
            "<b>실물 공급회복</b>" in line or "<b>협상 제약·불확실성</b>" in line or
            "<b>군사위협·협상 제약</b>" in line
        )]
        badges = []
        all_headers = "\n".join(lines).lower()
        has_red_line = bool(re.search(r"(?m)^🔴\s+\[(?:속보|신규|후속)\]", all_headers))
        has_green_line = bool(re.search(r"(?m)^🟢\s+\[(?:속보|신규|후속)\]", all_headers))
        has_yellow_line = bool(re.search(r"(?m)^🟡\s+\[(?:속보|신규|후속)\]", all_headers))
        if any(m == "🔴" for m, _ in rendered) or has_red_line:
            badges.append("🔴 <b>공격·확전</b>")
        if has_green_line:
            if any(x in all_headers for x in ("실물물동량", "원유공급회복", "원유 물동량 회복", "세관실적확인", "정제연료 수출 실적")):
                badges.append("🟢 <b>실물 공급회복</b>")
            else:
                badges.append("🟢 <b>재건·휴전</b>")
        if any(m == "🟡" for m, _ in rendered) or has_yellow_line:
            if "중국 · 정제연료 수출·공급변화" in all_headers and not has_red_line:
                badges.append("🟡 <b>정제연료 공급변화·승인 보도</b>")
            else:
                badges.append("🟡 <b>군사위협·협상 제약</b>")
        if badges and lines:
            lines.insert(1, "  |  ".join(dict.fromkeys(badges)))
    return "\n".join(lines)


prev._semantic_output_fix = semantic_fix


def _conditional_preemptive_red_item(text):
    """Check each alert item independently so a red sibling cannot inherit yellow text."""
    heading_pattern = re.compile(
        r"(?m)^[🔴🟢🟡]?\s+\[(?:속보|신규|후속)\]\s+<b>\d+\."
    )
    headings = list(heading_pattern.finditer(text))
    conditional_preemptive = re.compile(
        r"(?:선제공격|선제 공격).*(?:필요한 경우|필요할 경우|필요시|조건부)|"
        r"(?:필요한 경우|필요할 경우|필요시|조건부).*(?:선제공격|선제 공격)",
        re.S,
    )
    for index, heading in enumerate(headings):
        item_text = text[heading.start():]
        if not re.match(r"^🔴\s+\[(?:속보|신규|후속)\]", item_text):
            continue
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        item_text = item_text[:end - heading.start()]
        section = re.search(r"(?m)^<b>(?:시장 반응|시장 참고|투자 판정)</b>", item_text)
        if section:
            item_text = item_text[:section.start()]
        if conditional_preemptive.search(item_text):
            return True
    return False


def verify_alert(test_mode=False):
    _orig_verify_alert(test_mode=test_mode)
    if not watch.ALERT.exists():
        return
    text = watch.ALERT.read_text(encoding="utf-8")
    low = text.lower()
    issues = []
    if re.search(r"(?m)^🔴\s+\[(?:속보|신규|후속)\].*중국 · 정제연료 수출·공급변화", text):
        issues.append("중국 정제연료 수출 변화를 전쟁 공격·확전으로 오분류")
    if "트럼프의 우크라이나·러시아 에너지 휴전 발표" in text:
        if re.search(r"(?m)^🟢\s+\[(?:속보|신규|후속)\].*(?:에너지 휴전|에너지 부분휴전)", text):
            issues.append("미국 대통령 단독 에너지 휴전 발표를 양측 공식 이행 확정으로 표시")
        if "양측 검증 대기" not in text and "실제 이행 미확정" not in text:
            issues.append("일방적 에너지 휴전 발표에서 상대방 확인과 실물 이행 불확실성 누락")
    if "중국 · 정제연료 수출·공급변화" in text:
        if "수출 재개 예정" in text and ("세관 실적 확인 단계" in text or "수출 완료" in text):
            issues.append("중국 정제연료 수출예정 보도를 실제 완료 실적으로 승격")
    if "후티의 리야드 탄도미사일 공격·요격 신호" in text and "fire-smoke-seen-near-aramco" in low:
        issues.append("아람코 원인 미확정 화재를 후티 미사일 공격으로 귀속")
    if "🟢" in text and any(x in low for x in ("루코일 해외자산 매각", "석유업체 빅딜")):
        issues.append("상업거래를 휴전 진전으로 표시")
    if "🔴" in text and "정유시설 공격 확대 예고" in text:
        issues.append("미래 공격 예고를 실제 피격으로 표시")
    if "🔴" in text and "종전 조건 재확인" in text:
        issues.append("종전 조건 입장표명을 실제 확전으로 표시")
    if "후티가 전략항 목하를 점령" in text or "후티가 전략항 모카를 점령" in text:
        issues.append("후티의 과거 목하 점령을 신규 현재 사건으로 재사용")
    if ("로스앤젤레스" in text and "샌디에이고" in text and ("파괴될 수도" in text or "take out los angeles" in low)):
        issues.append("트럼프의 가정적 정치 발언을 실제 군사 신규 변화로 표시")
    if "tass.com/defense/2197955" in low and ("러시아 국방부" not in text or "주장" not in text):
        issues.append("TASS 러시아 국방부 타격 주장을 독립 확인된 사실처럼 표시")
    if "tass.com/defense/2197955" in low and "독립 확인 전" not in text:
        issues.append("TASS 러시아 국방부 타격 주장에 독립확인 상태 누락")
    if "tass.com/politics/2197959" in low and ("TASS 집계" not in text or "독립 확인" not in text):
        issues.append("TASS 드론 규모 집계를 확정 사실처럼 표시")
    if ("라빅" in text and "정유시설" in text and "후티" in text) and "주장 단계" not in text:
        issues.append("라빅 정유시설 공격을 후티 주장 단계와 사우디 확인 피해로 분리하지 않음")
    if "tass.com/politics/2198439" in low:
        issues.append("투르크메니스탄 CIS·카스피 정상 일정 기사를 종전·협상 신규 변화로 표시")
    if "2198519" in low and ("미국 부통령" not in text or "협상 조건" not in text):
        issues.append("이란 농축 조건 발언의 미국 부통령 JD Vance 귀속 또는 협상조건 성격 누락")
    if re.search(r"(?ms)^🔴\s+\[(?:속보|신규|후속)\].{0,260}(?:직접협상 부인|직접협상은 부인|no direct talks|denies direct talks)", text, re.I):
        issues.append("이란의 직접협상 부인을 실제 군사 확전으로 표시")
    if ("사우디-후티" in text or "사우디·후티" in text) and ("미-이란 대화 지속" in text or "미·이란 대화 지속" in text):
        issues.append("구체적 신규 사건 없는 중동 종합 재가공 기사를 별도 속보로 표시")
    if re.search(r"(?ms)^🔴\s+\[(?:속보|신규|후속)\].{0,300}(?:3일 집중공격 계획|3일 집중공격 방안 보도)", text):
        issues.append("미 국방부의 검토용 3일 공격 방안을 실제 확전·공습 개시로 표시")
    if "트럼프, 11월 3일 미국 중간선거 전 이란 추가 공격 없다고 발표" in text:
        item_line = next((ln for ln in text.splitlines() if "미국·이란 · 11월 3일 전 추가공격 유예 발언" in ln), "")
        if not item_line.startswith("🟡"):
            issues.append("선거 전 공격유예 대통령 발언을 실제 군사 확전이나 휴전 확정으로 분류")
        if "봉쇄 유지" not in text or "휴전 합의 미확정" not in text:
            issues.append("이란 공격유예 알림에서 봉쇄 유지·휴전 미확정 조건 누락")
    if "후티의 리야드 탄도미사일 공격·요격 신호" in text:
        issues.append("리야드 미사일 요격 확인과 후티의 공항 타격 주장을 혼합 표시")
    if "승무원이 선박에 불을 붙였" in text:
        issues.append("Reuters 유조선 제목 문법을 오역해 승무원이 방화한 것으로 표시")
    if "10월을 앞두고 해외 공격 위험 경고 7주년" in text:
        issues.append("이스라엘 10월 7일 3주년 해외 공격위험 경고 제목을 오역")
    if re.search(r"(?ms)^🔴\s+\[(?:속보|신규|후속)\]\s+<b>\d+\.[^<]*</b>\n[^\n]*(?:10월 7일 3주년|해외 공격 위험 증가 경고)", text):
        issues.append("이스라엘의 해외 공격위험 경고를 실제 공격·확전으로 표시")
    if re.search(r"(?ms)^🔴\s+\[(?:속보|신규|후속)\]\s+<b>\d+\.[^<]*</b>\n[^\n]*(?:시리크|게슘|미나브)[^\n]*(?:원인 미확정|원인·공격 주체 미확정)", text):
        issues.append("이란 남부 원인 미확정 폭발음을 실제 공격·확전으로 표시")
    if ("mt on peace" in low or "온 피스" in text) and "12명" in text and "부상" in text and "공격 주체" not in text:
        issues.append("MT On Peace 피격의 피해·공격주체 확인 수준을 구분하지 않음")
    if "south-korea-exports-eased-russia-fuel-crisis-caused-by-drone-strikes-ukraine-2026-10-06" in low:
        issues.append("과거 러시아 연료위기·한국 수출 배경기사를 신규 확전으로 표시")
    if "드론이 불가리아에서 침몰" in text:
        issues.append("Reuters 불가리아 흑해 선박 드론 공격 제목을 문법 오역")
    if "AMRY" in text or "amry" in low:
        issues.append("Iran Army 원문 오탈자를 번역 과정에서 그대로 노출")
    if _conditional_preemptive_red_item(text):
        issues.append("조건부 선제공격 경고를 실제 공격·확전으로 표시")
    if "공개시각 확인 필요" in text:
        issues.append("공개시각을 확인하지 못한 기사를 신규·속보 알림으로 송출")
    if "영문 기사 번역이 일시적으로 지연됨" in text:
        issues.append("번역 실패·지연 placeholder를 실제 알림 본문으로 송출")
    if re.search(r"(?ms)^🔴\s+\[(?:속보|신규|후속)\].{0,360}(?:원인 미확정|원인·공격 주체 미확정|공식 확인 전|독립 확인 전)", text):
        issues.append("확인 수준이 미확정인 사건을 실제 공격·확전으로 표시")
    item_urls = re.findall(r'<a href="([^"]+)">[^<]+ 원문</a>', text)
    if len(item_urls) != len(set(item_urls)):
        issues.append("동일 원문 URL이 여러 신규·속보 항목으로 중복 송출")
    stale_ages = [int(x) for x in re.findall(r"(\d{3,})분 전", text)]
    if any(x > int(getattr(prev, "FRESH_NEWS_MAX_MINUTES", 3 * 60)) for x in stale_ages):
        issues.append("3시간을 초과한 오래된 기사가 신규·후속 알림으로 송출됨")
    if re.search(r"(?ms)^🔴\s+\[(?:속보|신규|후속)\]\s+<b>\d+\.[^<]*</b>\n[^\n]*(?:동서 송유관|580만배럴)[^\n]*(?:회복|재가동)", text):
        issues.append("사우디 동서 송유관 공급회복을 신규 확전으로 표시")
    aden_blocks = re.findall(r"(?ms)^[🔴🟢🟡]?\s*\[(?:속보|신규|후속)\]\s+<b>\d+\.[^<]*</b>\n[^\n]*(?:아덴 국제공항|aden international airport)[^\n]*(?:미사일|공격|공습|missile|attack)", text, flags=re.I)
    if len(aden_blocks) > 1:
        issues.append("동일 아덴 국제공항 공격을 매체별 재보도로 중복 송출")
    # 기사 출처가 달라도 10월 8일 동일 정책 발언이 여러 항목이면 전송을 중단한다.
    # 서로 다른 원문 URL 검사만으로는 한국어 재보도 중복을 탐지하지 못한다.
    all_lines = text.splitlines()
    item_title_lines = [
        all_lines[i + 1] for i, line in enumerate(all_lines[:-1])
        if re.match(r"^[🔴🟢🟡]?\s*\[(?:속보|신규|후속)\]\s*<b>\d+\.", line)
    ]
    # 같은 1건 안의 본문·신호가 모두 원발언을 인용해도 중복으로 세지 않는다.
    repeated_midterm_pledges = [
        line for line in item_title_lines
        if re.search(r"트럼프", line)
        and re.search(r"(?:중간선거 전|중간선거 이전|11월 ?3일.{0,14}전)", line)
        and re.search(r"이란.{0,8}공격", line)
        and re.search(r"(?:없|안 |않|유예)", line)
        and not re.search(r"(?:3\s*일.{0,15}(?:집중|공격|공습)|3[- ]day|three[- ]day|72[- ]hour)", line, re.I)
    ]
    if len(repeated_midterm_pledges) > 1:
        issues.append("같은 10월 8일 트럼프 이란 공격유예 발언을 매체별 중복 정책 알림으로 송출")
    repeated_three_day_plan = [
        line for line in item_title_lines
        if re.search(r"(?:3\s*일|3[- ]day|three[- ]day|72[- ]hour)", line, re.I)
        and re.search(r"(?:이란|iran)", line, re.I)
        and re.search(r"(?:집중|공격|공습|타격|strike|attack)", line, re.I)
        and re.search(r"(?:계획|준비|검토|제동|plan|prepar|option)", line, re.I)
    ]
    if len(repeated_three_day_plan) > 1:
        issues.append("미 국방부의 동일 3일 집중공격 계획 보도를 복수 기사로 중복 송출")
    if issues:
        raise RuntimeError("WAR_OCT04_QUALITY_GATE: " + " | ".join(issues))


runner.verify_alert = verify_alert


def _rendered_item_count(text):
    return len(re.findall(r"(?m)^[🔴🟢🟡]?\s*\[(?:속보|신규|후속)\]\s+<b>\d+\.", text or ""))


def _sync_pending_to_rendered_alert():
    """최종 렌더링에 실제 포함된 항목만 seen 처리되도록 pending을 맞춘다."""
    if not watch.ALERT.exists() or not watch.PENDING.exists():
        return
    alert_text = watch.ALERT.read_text(encoding="utf-8")
    rendered = _rendered_item_count(alert_text)
    pending = json.loads(watch.PENDING.read_text(encoding="utf-8"))
    ids = list(pending.get("ids", []))
    if not ids:
        return
    if rendered <= 0:
        raise RuntimeError("WAR_OCT04_DELIVERY_GATE: alert exists but no rendered items")
    if rendered < len(ids):
        pending["ids"] = ids[:rendered]
        pending["deferred_ids"] = ids[rendered:]
        pending["rendered_count"] = rendered
        watch.PENDING.write_text(json.dumps(pending, ensure_ascii=False), encoding="utf-8")


def _run_and_verify():
    watch.run(test=False)
    _sync_pending_to_rendered_alert()
    runner.verify_alert(test_mode=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--finalize", action="store_true")
    ap.add_argument("--telegram-test", action="store_true")
    args = ap.parse_args()
    if args.finalize:
        watch.finalize()
        return
    if args.telegram_test:
        base._write_inline_test()
    else:
        from war_peace_reconstruction_watch_runtime import run_bounded
        return run_bounded(watch, _run_and_verify,
                           allow_partial=os.environ.get('WAR_ALLOW_PARTIAL') == 'true')
    _sync_pending_to_rendered_alert()
    runner.verify_alert(test_mode=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

