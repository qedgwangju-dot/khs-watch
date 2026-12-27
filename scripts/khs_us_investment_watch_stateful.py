#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import html
import importlib.util
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import email.utils
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
WATCH_PATH = HERE / "khs_us_investment_watch.py"

spec = importlib.util.spec_from_file_location("khs_us_investment_watch", WATCH_PATH)
if spec is None or spec.loader is None:
    raise RuntimeError(f"watcher load failed: {WATCH_PATH}")
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)
core = watch.core

GUARD_VERSION = 4

_ORIG_LOAD = core._load
_ORIG_RSS = core._rss
_ORIG_KEY = core._key
_ORIG_SEMANTIC_KEY = core._semantic_key
_ORIG_RUN_EVENT_KEY = core._run_event_key

_SHARED_STATE: dict | None = None
_BOOTSTRAP_GUARD = False
_RSS_CALLS = 0
_RSS_BUFFER: list[dict] = []
_RSS_BATCH_DONE = False
_RSS_FATAL = ""
_RSS_INCOMPLETE = ""
_DELIVERY_HOLDS: set[str] = set()


def _norm(value: str) -> str:
    value = html.unescape(value or "").lower().replace("韓", "한국")
    value = (
        value.replace("–", "-")
        .replace("—", "-")
        .replace("∼", "~")
        .replace("～", "~")
    )
    return re.sub(r"\s+", " ", value).strip()


def _is_official(row: dict) -> bool:
    # 기사 제목 속 기관명이 출처 공식성을 대체하지 못하게 한다.
    # 기사 제목에 기관·기업명이 들어갔다는 이유만으로 '공식자료'로 승격하지 않는다.
    # 발행 출처명 또는 실제 링크 도메인이 공식기관/공식회사인 경우만 fallback 공식으로 본다.
    source_blob = _norm(str(row.get("source") or ""))
    link_blob = _norm(str(row.get("link") or ""))
    official_source_tokens = [
        "정책브리핑",
        "대한민국 정책브리핑",
        "산업통상부",
        "산업통상",
        "재정경제부",
        "기획재정부",
        "과학기술정보통신부",
        "과기정통부",
        "ercot",
        "puct",
        "texas governor",
        "white house",
        "백악관",
        "sec",
        "westinghouse",
        "cameco",
        "brookfield",
        "한국전력",
        "한국수력원자력",
        "kepco",
        "khnp",
    ]
    official_domains = [
        "korea.kr", "motir.go.kr", "moef.go.kr", "msit.go.kr",
        "whitehouse.gov", "sec.gov", "ercot.com", "puc.texas.gov",
        "westinghousenuclear.com", "cameco.com", "brookfield.com",
        "kepco.co.kr", "khnp.co.kr",
    ]
    return (
        any(token in source_blob for token in official_source_tokens)
        or any(domain in link_blob for domain in official_domains)
    )


def _is_korean_government(row: dict) -> bool:
    host = urllib_parse_host(str(row.get("link") or ""))
    source = _norm(str(row.get("source") or ""))
    return (
        host in {"www.korea.kr", "korea.kr", "www.motir.go.kr", "motir.go.kr", "www.moef.go.kr", "moef.go.kr"}
        or source in {"산업통상부", "정책브리핑", "대한민국 정책브리핑", "재정경제부", "기획재정부"}
    )


def _is_us_white_house(row: dict) -> bool:
    host = urllib_parse_host(str(row.get("link") or ""))
    source = _norm(str(row.get("source") or ""))
    return host in {"whitehouse.gov", "www.whitehouse.gov"} or source in {"white house", "the white house", "백악관 공식"}


def _is_alaska_taiwan_offtake_source(row: dict) -> bool:
    host = urllib_parse_host(str(row.get("link") or ""))
    return host in {"www.cpc.com.tw", "cpc.com.tw", "www.moea.gov.tw", "moea.gov.tw", "glenfarne.com", "www.glenfarne.com", "glenfarnegroup.com", "www.glenfarnegroup.com", "alaska-lng.com", "www.alaska-lng.com"}


def _is_alaska_project_developer_source(row: dict) -> bool:
    # 사업 개발사·사업법인의 원문만 FID·실제 착공·금융종결 승격 근거로 인정.
    host = urllib_parse_host(str(row.get("link") or ""))
    return host in {
        "glenfarnegroup.com", "www.glenfarnegroup.com",
        "glenfarne.com", "www.glenfarne.com",
        "alaska-lng.com", "www.alaska-lng.com",
        "agdc.us", "www.agdc.us",
    }


def _is_alaska_tax_primary(row: dict) -> bool:
    # 세금 법률의 최종 성립·발효는 알래스카 주정부/주의회 공식 문서만 근거로 승격한다.
    host = urllib_parse_host(str(row.get("link") or ""))
    source = _norm(str(row.get("source") or ""))
    return (
        host in {
            "gov.alaska.gov", "www.gov.alaska.gov", "akleg.gov", "www.akleg.gov",
            "tax.alaska.gov", "www.tax.alaska.gov", "revenue.alaska.gov",
            "www.revenue.alaska.gov",
        }
        or source in {
            "alaska state legislature", "alaska governor",
            "office of governor mike dunleavy", "alaska department of revenue",
        }
    )


def _is_alaska_tax_original_report(row: dict) -> bool:
    return (
        _norm(str(row.get("source") or "")) == "매일경제"
        and urllib_parse_host(str(row.get("link") or "")) in
        {"www.mk.co.kr", "mk.co.kr", "m.mk.co.kr"}
        and str(row.get("published") or "")[:10] >= "2026-10-15"
    )


def urllib_parse_host(value: str) -> str:
    import urllib.parse
    return (urllib.parse.urlsplit(value).hostname or "").lower()


def _family(row: dict) -> str:
    low = _norm(f"{row.get('title', '')} {row.get('source', '')}")

    if row.get("_encinal_pm_only"):
        return "encinal_pm"
    if row.get("_samsung_texas_only"):
        return "samsung_texas_expansion"
    if row.get("_encinal_detail_only"):
        return "encinal_detail"
    # Do not reduce this documented retrospective to a new project agreement.
    if _is_white_house_dec18_recap(row):
        return ""

    # Later capital calls may not leak into the historic first-payment state.
    if _followup_facts(row):
        return "funding_followup"
    if _nuclear_funding_timing(row):
        return "nuclear_funding_timing"

    # 무역흑자 실제 누적치와 '연말 돌파 확실시'라는 전망은 별도 사건축.
    if any(x in low for x in ("대미", "對美", "한국 미국", "korea us", "korean us")) and any(
        x in low for x in ("무역흑자", "무역수지 흑자", "trade surplus", "trade balance surplus")
    ):
        return "us_trade_surplus"

    westinghouse = "웨스팅하우스" in low or "westinghouse" in low
    stake = any(
        token in low
        for token in [
            "지분",
            "소수지분",
            "지분인수",
            "인수 추진",
            "stake",
            "equity",
            "acquisition",
            "acquire",
            "이사회",
            "board seat",
            "의결권",
        ]
    )
    if westinghouse and stake:
        return "westinghouse_stake"

    if any(
        token in low
        for token in [
            "파이로",
            "파이로프로세싱",
            "pyroprocessing",
            "사용후핵연료",
            "spent nuclear fuel",
            "핵연료주기",
            "fuel cycle",
            "핵연료 재활용",
            "재처리",
        ]
    ):
        return "nuclear_fuel_cycle_pyro"

    if any(
        token in low
        for token in [
            "45영업일",
            "45일 안전판",
            "조기 송금",
            "조기송금",
            "자금 납입",
            "첫 송금",
            "첫 집행",
            "첫 납입",
            "capital call",
        ]
    ):
        if _has_later_transfer(row) and not _first_transfer_context(row):
            return "funding_followup"
        return "funding_execution"

    if any(
        token in low
        for token in [
            "수익배분",
            "손실분담",
            "risk-pooling",
            "리스크 풀링",
            "프로젝트별 손익",
            "원리금",
            "손실 상계",
            "투자회수",
        ]
    ):
        return "return_safeguard"

    if ("ap1000" in low or "apr1400" in low) and re.search(r"\d+\s*기", low):
        return "nuclear_build"

    if any(
        token in low
        for token in [
            "1천억달러",
            "100 billion",
            "2천억달러",
            "2000억달러",
            "200 billion",
            "원전 8기",
            "원전8기",
            "eight nuclear",
            "첫 사업",
            "첫사업",
            "첫 사업군",
            "first project",
            "합의 임박",
            "합의 근접",
            "nears agreement",
        ]
    ) and any(token in low for token in ["대미투자", "한국", "korea", "한미"]):
        return "energy_package"

    if "엔시날" in low or "encinal" in low or "6.3gw" in low:
        return "encinal"

    if any(q in low for q in ["알래스카", "alaska lng", "alaska pipeline", "alaska gasline", "阿拉斯加"]):
        return "alaska_lng"

    if "ercot" in low or "batch zero" in low or "large load" in low:
        return "ercot_large_load"

    if any(
        token in low
        for token in [
            "두산에너빌리티",
            "doosan enerbility",
            "비에이치아이",
            "babcock & wilcox",
            "base electron",
            "siemens energy",
            "ge vernova",
            "fastpower",
            "가스터빈",
            "gas turbine",
            "hrsg",
            "증기터빈",
            "steam turbine",
            "천연가스 보일러",
            "natural gas boiler",
        ]
    ):
        return "power_equipment_supply"

    if any(
        token in low
        for token in ["원전", "ap1000", "apr1400", "nuclear"]
    ):
        return "nuclear_build"

    if any(
        token in low
        for token in ["반도체", "삼성전자", "sk하이닉스", "semiconductor"]
    ):
        return "semiconductor_investment"

    if any(
        token in low
        for token in ["텍사스", "texas", "데이터센터", "data center", "가스발전", "gas power", "gas plant"]
    ):
        return "texas_ai_power"

    try:
        legacy = _ORIG_RUN_EVENT_KEY(row)
    except Exception:
        legacy = ""
    if legacy:
        return f"legacy_{legacy}"

    try:
        semantic = _ORIG_SEMANTIC_KEY(row)
    except Exception:
        semantic = ""
    if semantic:
        return f"legacy_{semantic}"

    return ""


def _material_facts(row: dict) -> set[str]:
    low = _norm(str(row.get("title") or ""))
    facts: set[str] = set()

    # 퍼센트 범위는 단일 퍼센트보다 먼저 뽑아 중복을 막는다.
    range_re = re.compile(
        r"(\d+(?:\.\d+)?)\s*(?:~|-|to)\s*(\d+(?:\.\d+)?)\s*%"
    )
    for match in range_re.finditer(low):
        facts.add(f"percent:{match.group(1)}~{match.group(2)}")
    without_ranges = range_re.sub(" ", low)
    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*%", without_ranges):
        facts.add(f"percent:{match.group(1)}")

    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*(gw|mw|mtpa)\b", low):
        facts.add(f"{match.group(2)}:{match.group(1)}")

    # 원화 환산값은 환율에 따라 움직이므로 상태 변화 판정에서 제외한다.
    for match in re.finditer(
        r"(\d+(?:\.\d+)?(?:천|백)?)\s*(억|조)\s*(?:달러|불)", low
    ):
        facts.add(f"usd:{match.group(1)}{match.group(2)}")
    for match in re.finditer(
        r"\$\s*(\d+(?:\.\d+)?)\s*(billion|million|trillion)?", low
    ):
        facts.add(f"usd:{match.group(1)}{match.group(2) or ''}")

    for model in ["ap1000", "apr1400"]:
        if model in low:
            start = low.find(model)
            window = low[start : start + 80]
            for match in re.finditer(r"(\d+)\s*기", window):
                facts.add(f"{model}:{match.group(1)}기")

    if any(
        token in low
        for token in [
            "원전",
            "reactor",
            "터빈",
            "turbine",
            "hrsg",
            "보일러",
            "ap1000",
            "apr1400",
        ]
    ):
        for match in re.finditer(r"(\d+)\s*기", low):
            facts.add(f"units:{match.group(1)}기")

    for token in ["45영업일", "12~15개월", "12-15개월", "20년", "30년"]:
        if token in low:
            facts.add(f"schedule:{token}")

    milestones = [
        ("공식확정", ["공식 확정", "최종 확정", "확정 발표"]),
        ("발표실행", ["발표했다", "공개했다", "공식 발표했다", "unveils", "unveiled", "announced"]),
        ("발표예정", ["발표 가능성", "발표 예상", "발표 예정", "expected to announce", "set to announce", "could announce"]),
        ("체결", ["체결", "본계약", "계약 체결", "signed agreement"]),
        ("수주발주", ["수주", "발주", "구매주문", "purchase order"]),
        ("승인", ["승인", "approved", "벤더 승인", "vendor approval"]),
        ("허가", ["허가", "permit"]),
        ("착공", ["착공", "groundbreaking", "construction start"]),
        ("최종투자결정", ["최종투자결정", " fid"]),
        ("금융종결", ["금융종결", "financial close"]),
        ("전력구매계약", ["ppa", "전력구매계약", "전력판매계약"]),
        ("장기구매계약", [" spa", "장기구매계약"]),
        ("기본합의", [" hoa", "heads of agreement"]),
        ("송금집행", ["송금 완료", "송금했다", "송금됐다", "납입 완료", "납입했다", "집행 완료", "집행했다"]),
        ("의결", ["의결"]),
        ("선정", ["선정"]),
        (
            "공식정정",
            [
                "정정",
                "사실이 아닙니다",
                "확정된 바 없습니다",
                "결정된 바 없습니다",
                "미확정",
            ],
        ),
        ("전원인가", ["전원 인가", "energized"]),
    ]
    for tag, terms in milestones:
        if any(term in low for term in terms):
            facts.add(f"stage:{tag}")

    if any(x in low for x in (
        "검토", "추진", "예정", "요구", "요청", "협의", "계획", "절차 완료 후",
        "송금할", "납입할", "집행할", "확정된 바", "미확정", "하지 않", "완료 전",
    )):
        facts.discard("stage:송금집행")

    # 한국어 기사 제목은 실제 발표 후에도 단순히 '발표'라고 쓰는 경우가 많다.
    # 다만 예정/예고/전망 기사와 혼동하지 않도록 트럼프 직접 발표 문맥 + 미래표현 부재일 때만 실행 단계로 본다.
    if "트럼프" in low and "발표" in low and not any(
        term in low
        for term in ["발표 예정", "발표 예상", "발표 가능성", "발표 전망", "발표 예고", "앞두고", "곧 발표", "발표할", "발표할 듯", "발표할 것으로"]
    ):
        facts.add("stage:발표실행")

    if "이사회" in low or "board seat" in low:
        facts.add("governance:board")
    if "의결권" in low or "voting right" in low:
        facts.add("governance:voting")

    parties = [
        ("westinghouse", ["웨스팅하우스", "westinghouse"]),
        ("khnp", ["한수원", "한국수력원자력", "khnp"]),
        ("kepco", ["한전", "한국전력", "kepco"]),
        ("doosan", ["두산에너빌리티", "doosan enerbility"]),
        ("hyundaiec", ["현대건설", "hyundai e&c", "hyundai engineering & construction"]),
        ("beomhanmecatec", ["범한메카텍", "beomhan mecatec"]),
        ("bhi", ["비에이치아이", "bhi"]),
        ("gevernova", ["ge vernova"]),
        ("siemens", ["siemens energy"]),
        ("bw", ["babcock & wilcox", "b&w"]),
        ("baseelectron", ["base electron"]),
        ("applieddigital", ["applied digital"]),
        ("posco", ["포스코", "posco"]),
        ("kogas", ["한국가스공사", "kogas"]),
        ("glenfarne", ["glenfarne"]),
        ("kumkang", ["금강공업", "kumkang kind"]),
        ("ercot", ["ercot"]),
    ]
    for label, terms in parties:
        if any(term in low for term in terms):
            facts.add(f"party:{label}")

    if _is_official(row):
        facts.add("source:official")

    return facts


# v3 원칙: 기사/URL 자체는 절대 알림 상태가 아니다.
# 기사와 공식자료는 아래의 정규화된 사건 상태값을 뒷받침하는 증거로만 사용한다.
_RAW_MATERIAL_FACTS = _material_facts

_NEGATION_TERMS = (
    "확정된 바 없습니다",
    "확정된 바가 없습니다",
    "결정된 바 없습니다",
    "결정된 바가 없습니다",
    "정해진 바 없습니다",
    "정해진 바가 없습니다",
    "확정된 바 없음",
    "확정되지 않았습니다",
    "결정되지 않았습니다",
    "미확정",
    "아직 확정 전",
    "사실이 아닙니다",
    "not confirmed",
    "not decided",
)

def _source_key(row: dict) -> str:
    source = _norm(str(row.get("source") or "unknown"))
    link = _norm(str(row.get("link") or ""))

    # 포털 재게시본과 원매체 URL을 서로 다른 독립 출처로 이중 계산하지 않는다.
    # 네이버 언론사 코드: 015=한국경제, 008=머니투데이, 421=뉴스1.
    aliases = (
        (("한국경제", "한경", "hankyung.com", "article/015/"), "한국경제"),
        (("머니투데이", "moneytoday", "mt.co.kr", "article/008/"), "머니투데이"),
        (("뉴스1", "news1.kr", "article/421/"), "뉴스1"),
        (("연합뉴스", "yna.co.kr", "article/001/"), "연합뉴스"),
        (("매일경제", "매경", "mk.co.kr", "article/009/"), "매일경제"),
        (("이투데이", "etoday.co.kr"), "이투데이"),
        (("reuters", "reuters.com"), "reuters"),
        (("bloomberg", "bloomberg.com"), "bloomberg"),
    )
    blob = f"{source} {link}"
    for tokens, canonical in aliases:
        if any(token in blob for token in tokens):
            return canonical
    return source

def _published_key(row: dict) -> str:
    return str(row.get("published") or "")

def _official_status_fact(row: dict) -> str:
    low = _norm(str(row.get("title") or ""))
    if _is_official(row) and any(term in low for term in _NEGATION_TERMS):
        return "official_status:unconfirmed"
    if _is_official(row) and any(
        term in low for term in ["공식 확정", "최종 확정", "확정 발표", "공식 발표", "announces", "announced", "fact sheet", "approved", "signed"]
    ):
        return "official_status:confirmed"
    return ""

def _korean_usd_tokens(low: str) -> list[str]:
    out: list[str] = []
    for match in re.finditer(r"(\d+(?:\.\d+)?(?:천|백)?)\s*(억|조)\s*(?:달러|불)", low):
        out.append(f"{match.group(1)}{match.group(2)}")
    for match in re.finditer(r"\$\s*(\d+(?:\.\d+)?)\s*(billion|million|trillion)?", low):
        out.append(f"{match.group(1)}{match.group(2) or ''}")
    return list(dict.fromkeys(out))

def _usd_billion_mentions(low: str) -> list[tuple[str, int, int]]:
    out: list[tuple[str, int, int]] = []
    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*(억|조)\s*(?:달러|불)", low):
        number = float(match.group(1))
        value = number / 10.0 if match.group(2) == "억" else number * 1000.0
        normalized = f"{value:.3f}".rstrip("0").rstrip(".")
        out.append((normalized, match.start(), match.end()))
    for match in re.finditer(r"\$?\s*(\d+(?:\.\d+)?)\s*(billion|million|trillion)\b", low):
        number = float(match.group(1))
        unit = match.group(2)
        if unit == "million":
            number /= 1000.0
        elif unit == "trillion":
            number *= 1000.0
        normalized = f"{number:.3f}".rstrip("0").rstrip(".")
        out.append((normalized, match.start(), match.end()))
    dedup: list[tuple[str, int, int]] = []
    seen: set[tuple[str, int, int]] = set()
    for item in out:
        if item not in seen:
            dedup.append(item)
            seen.add(item)
    return dedup


def _usd_billion_values(low: str) -> list[str]:
    out: list[str] = []
    for value, _, _ in _usd_billion_mentions(low):
        if value not in out:
            out.append(value)
    return out


def _alaska_specific_usd_values(low: str) -> list[str]:
    out: list[str] = []
    broad_terms = (
        "대미투자", "대미 투자", "전략투자", "전략 투자", "전략적 투자",
        "investment plan", "strategic investment", "investment package", "total investment",
    )
    for value, start, end in _usd_billion_mentions(low):
        before = low[max(0, start - 60):start]
        after = low[end:min(len(low), end + 70)]
        specific = False
        if "알래스카" in before[-40:] or "alaska lng" in before[-60:]:
            specific = True
        if re.search(r"(?:investment|funding|spending|use).{0,28}alaska(?:\s+lng)?", after):
            specific = True
        alaska_pos = after.find("알래스카")
        if 0 <= alaska_pos <= 45:
            bridge = after[:alaska_pos]
            if not any(term in bridge for term in broad_terms):
                specific = True
        if specific and value not in out:
            out.append(value)
    return out


def _overall_investment_usd_values(low: str) -> list[str]:
    alaska_values = set(_alaska_specific_usd_values(low))
    out: list[str] = []
    broad_terms = (
        "대미투자", "대미 투자", "전략투자", "전략 투자", "전략적 투자",
        "investment plan", "strategic investment", "investment package", "total investment",
    )
    for value, start, end in _usd_billion_mentions(low):
        if value in alaska_values:
            continue
        window = low[max(0, start - 45):min(len(low), end + 45)]
        if any(term in window for term in broad_terms) and value not in out:
            out.append(value)
    return out


def _explicit_model_units(low: str, model: str) -> set[str]:
    escaped = re.escape(model)

    # 같은 제목에 "원전 8기 AP1000 6기 APR1400 2기"처럼 여러 숫자·노형이
    # 연속으로 나오면 역방향 정규식이 앞 노형의 숫자를 다음 노형에 잘못 붙일 수 있다.
    # 노형→기수 표기가 있으면 그것만 우선 사용하고, 없을 때만 기수→노형을 허용한다.
    forward = {
        match.group(1)
        for match in re.finditer(rf"{escaped}\s*(?:형|노형)?\s*(\d+)\s*기", low)
    }
    if forward:
        return forward

    return {
        match.group(1)
        for match in re.finditer(rf"(?<![a-z0-9])(\d+)\s*기\s*(?:의\s*)?{escaped}\b", low)
    }

def _explicit_total_nuclear_units(low: str) -> set[str]:
    values: set[str] = set()
    patterns = [
        r"(?:미국\s*)?(?:대형\s*)?원전\s*(?:최대\s*)?(\d+)\s*기",
        r"(\d+)\s*기\s*(?:의\s*)?(?:미국\s*)?(?:대형\s*)?원전",
        r"(?:up to\s*)?(\d+)\s+(?:nuclear\s+)?reactors?",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, low):
            values.add(match.group(1))
    return values

def _money_near_anchor(low: str, anchors: tuple[str, ...]) -> set[str]:
    out: set[str] = set()
    for match in re.finditer(r"(\d+(?:\.\d+)?(?:천|백)?)\s*(억|조)\s*(?:달러|불)", low):
        start, end = match.span()
        window = low[max(0, start - 45): min(len(low), end + 45)]
        if any(anchor in window for anchor in anchors):
            if any(term in window for term in ["전체 대미투자", "총 대미투자", "총 투자약속", "전체 투자"]):
                continue
            out.add(f"{match.group(1)}{match.group(2)}")
    for match in re.finditer(r"\$\s*(\d+(?:\.\d+)?)\s*(billion|million|trillion)?", low):
        start, end = match.span()
        window = low[max(0, start - 45): min(len(low), end + 45)]
        if any(anchor in window for anchor in anchors):
            out.add(f"{match.group(1)}{match.group(2) or ''}")
    return out

def _known_archived_funding_notice(row: dict) -> bool:
    """The 2026-09-17 joint explanation was re-indexed as 2026-11-15.
    A renewed RSS timestamp is not a new government decision.
    A different direct official document remains eligible.
    """
    title = re.sub(r"[\s,·.]", "", _norm(str(row.get("title") or "")))
    if "대미투자관련송금규모시기1호사업발표등은확정된바가없습니다" not in title:
        return False
    if not _is_korean_government(row):
        return False
    link = str(row.get("link") or "")
    host = urllib_parse_host(link)
    return (
        host == "news.google.com"
        or "newsId=148972123" in link
        or "newsId=148972113" in link
        or (host in {"motir.go.kr", "www.motir.go.kr"} and "/172220/" in link)
        or str(row.get("published") or "")[:10] == "2026-09-17"
    )


def _funding_context(row: dict) -> str:
    return _norm(f"{row.get('title', '')} {row.get('summary', '')}").replace("弗", "달러")


def _publication_year(row: dict) -> int | None:
    try:
        stamp = dt.datetime.fromisoformat(str(row.get("published") or "").replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=dt.timezone.utc)
        return stamp.astimezone(dt.timezone(dt.timedelta(hours=9))).year
    except (ValueError, TypeError):
        return None


def _direct_korean_government(row: dict) -> bool:
    return urllib_parse_host(str(row.get("link") or "")) in {
        "korea.kr", "www.korea.kr", "m.korea.kr", "motir.go.kr", "www.motir.go.kr",
        "moef.go.kr", "www.moef.go.kr", "mofe.go.kr", "www.mofe.go.kr",
    } and _is_korean_government(row)


def _later_transfer_pattern() -> re.Pattern:
    return re.compile(
        r"(?:추가|후속|[2-9]\s*차|두\s*번째|second|additional|follow-up)\s*"
        r"(?:(?:대미\s*)?(?:투자금|투자\s*자금|자금|출자금)\s*)?"
        r"(?:송금|납입|집행|지급|출자|capital call)"
    )


def _has_later_transfer(row: dict) -> bool:
    return bool(_later_transfer_pattern().search(_funding_context(row)))


def _first_transfer_context(row: dict) -> bool:
    return bool(re.search(
        r"(?:첫|1\s*차|최초)\s*(?:대미\s*)?(?:투자금|자금|송금|집행|납입|지급)",
        _funding_context(row),
    ))


def _followup_approval_confirmed(clause: str, pending_terms: tuple[str, ...]) -> bool:
    # A dated execution plan after a comma does not undo an earlier decision.
    # Remove only that separate schedule phrase; keep decision plans, denial,
    # conditions and other pending language in the approval evidence.
    decision_context = re.sub(
        r",\s*(?:오는\s*)?(?:\d{1,2}\s*월\s*)?\d{1,2}\s*일(?:까지|부터|에)?\s*"
        r"(?:송금|납입|집행|출자)\s*예정(?=\s*(?:$|[-,.]))",
        " ", clause,
    )
    if any(term in decision_context for term in pending_terms):
        return False
    return bool(
        any(term in decision_context for term in (
            "의결 완료", "의결했다", "승인 완료", "승인했다", "송금 확정", "납입 확정",
        ))
        or re.search(r"(?:송금|납입|집행|출자)\s*(?:을|를)?\s*(?:하기로\s*)?(?:최종\s*)?(?:결정|의결|승인|확정)", decision_context)
        or re.search(r"(?:송금|납입|집행|출자)\s*(?:을|를)?\s*하기로\s*(?:했다|했다고|했습니다)(?![가-힣])", decision_context)
        or re.search(r"(?:송금|납입|집행|출자)\s*(?:을|를)?\s*하기로(?=\s*(?:$|[-,.]))", decision_context)
    )


def _followup_facts(row: dict) -> set[str]:
    title = _norm(str(row.get("title") or "")).replace("弗", "달러")
    blob = _funding_context(row)
    year = _publication_year(row)
    explicit_context = any(x in blob for x in (
        "대미투자", "대미 투자", "대미 전략투자", "대미 전략적 투자",
        "한미전략투자", "한미 전략투자", "한미 전략적 투자", "텍사스",
        "엔시날", "encinal", "project star",
    ))
    # Proven wording from the Dec 15 minister briefing omitted the project
    # name. Keep it as broad investment scope, not a different first payment.
    minister_context = (
        year == 2026
        and str(row.get("published") or "")[:7] == "2026-12"
        and "김정관" in blob
        and re.search(r"76\s*억\s*(?:달러|불)", blob)
        and re.search(r"(?:미국|美|(?<!\S)미(?=\s))", blob)
        and _has_later_transfer(row)
    )
    if year is None or not (explicit_context or minister_context):
        return set()
    anchor = _later_transfer_pattern()
    # Limit each amount/stage to the clause concerning the additional transfer.
    # Do not borrow an adjacent nuclear delay, cumulative amount, or first-transfer amount.
    facts: set[str] = set()
    scope = "star" if any(x in blob for x in ("1호", "텍사스", "엔시날", "encinal", "project star")) else "investment"
    for clause in re.split(r"…|[;\n]|(?<=[다요])\.\s+|[.!?]\s+", blob):
        anchors = list(anchor.finditer(clause))
        if not anchors:
            continue
        if any(x in clause for x in ("원전 투자", "원전 선지급", "project power")) and not any(x in clause for x in ("텍사스", "엔시날", "1호", "project star")):
            continue
        amounts = []
        for value, start, end in _usd_billion_mentions(clause):
            distance = min(max(a.start() - end, start - a.end(), 0) for a in anchors)
            before = clause[max(0, start - 14):start]
            if distance <= 42 and not any(x in before for x in ("누적", "총사업비", "총 투자", "연간 한도", "첫 송금", "1차 송금")):
                amounts.append((distance, value))
        if not amounts:
            continue
        best = min(d for d, _ in amounts)
        values = {v for d, v in amounts if d == best}
        if len(values) != 1:
            continue
        amount = f"{float(next(iter(values))) * 10:.3f}".rstrip("0").rstrip(".")
        pending_terms = (
            "예정", "검토", "추진", "요구", "요청", "송금하라", "협의", "계획",
            "여부", "조건부", "확정된 바", "미확정", "하지 않", "완료 전",
            "논의", "결정할", "결정될", "결정 전", "의결 전", "의결할",
            "승인할", "승인 전", "결정 방침", "결정 앞", "결정 전망", "결정 가능",
            "확정할", "확정되면", "결정하면", "확정 시", "승인되면", "승인 시",
        )
        pending = any(x in clause for x in pending_terms)
        direct = _direct_korean_government(row)
        if any(x in clause for x in _NEGATION_TERMS) or any(x in clause for x in ("미송금", "송금하지 않", "납입하지 않")):
            stage = "unconfirmed_official" if direct else "unconfirmed_reported"
        elif any(x in clause for x in ("송금 완료", "송금했다", "송금됐다", "납입 완료", "납입했다", "집행 완료", "집행했다")) and not pending:
            stage = "executed_official" if direct else "execution_reported"
        elif _followup_approval_confirmed(clause, pending_terms):
            stage = "approved_official" if direct else "approval_reported"
        elif any(x in clause for x in ("요청", "요구", "송금하라", "capital call")):
            stage = "requested_official" if direct else "request_reported"
        else:
            stage = "review_reported"
        # Include an explicit tranche when present. "추가" alone denotes the
        # same second capital call as "2차"; 3+ retain their own separate scope.
        ordinal = re.search(r"([3-9])\s*차", clause)
        tranche = ordinal.group(1) if ordinal else "2"
        facts.add(f"followup_funding:{year}:{scope}:{tranche}:{amount}:{stage}")
    # The public December 8 briefing was reported directly by Kyunghyang.
    # These two dates are explicitly attributed to that report, not a primary
    # government document and not a completed transfer.
    if _direct_korean_government(row) and row.get("link") == "https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/172559/view" and "76억불 집행 의결" in title and year == 2026:
        facts = {"followup_funding:2026:star:2:76:approved_official"}
    if facts and row.get("link") == "https://www.khan.co.kr/article/202612081600001/amp":
        if row.get("briefing_request_date") == "2026-10-15":
            facts.add("followup_request_date_reported:2026-10-15")
        if row.get("briefing_due_date") == "2026-12-22":
            facts.add("followup_due_date_et_reported:2026-12-22")
    return facts


def _nuclear_funding_timing(row: dict) -> set[str]:
    blob = _funding_context(row)
    if not any(x in blob for x in ("대미투자", "대미 투자", "미국 원전", "한미 원전", "project power", "웨스팅하우스", "텍사스", "엔시날")):
        return set()
    year = _publication_year(row)
    if year is None:
        return set()
    for clause in re.split(r"…|[;\n]|[.!?]\s+", blob):
        if not any(x in clause for x in ("원전", "project power")):
            continue
        if not any(x in clause for x in ("투자", "송금", "선지급", "납입", "집행")):
            continue
        if any(x in clause for x in ("내년 이후", "내년으로 연기", "내년으로 미뤄", "내년으로 넘")):
            target = year + 1
        else:
            match = re.search(r"(20\d{2})\s*년\s*(?:이후|으로 연기|으로 미뤄)", clause)
            if not match:
                continue
            target = int(match.group(1))
        stage = "official" if _direct_korean_government(row) else "reported"
        return {f"nuclear_funding_not_before:{target}:{stage}"}
    return set()


def _candidate_facts(row: dict, family: str) -> set[str]:
    low = _norm(str(row.get("title") or ""))
    if _known_archived_funding_notice(row):
        return set()
    if family == "encinal_pm":
        return _encinal_pm_facts(row)
    if family == "samsung_texas_expansion":
        return _samsung_texas_facts(row)
    if family == "encinal_detail":
        return _encinal_detail_facts(row)
    if family == "funding_followup":
        return _followup_facts(row)
    if family == "nuclear_funding_timing":
        return _nuclear_funding_timing(row)
    raw = _RAW_MATERIAL_FACTS(row)
    facts: set[str] = set()
    official_status = _official_status_fact(row)
    if family == "alaska_lng" and official_status == "official_status:confirmed" and not _is_korean_government(row):
        # 미국의 공식 투자 주장은 한국 정부의 법적 투자 승인 증거가 아니다.
        official_status = ""
    if official_status:
        # 정부가 '미확정'이라고 밝힌 기사에서는 제목 속 배경 숫자를 상태값으로 승격하지 않는다.
        facts.add(official_status)
        if official_status.endswith("unconfirmed"):
            return facts

    parties = {x for x in raw if x.startswith("party:")}
    stages = {x for x in raw if x.startswith("stage:") and x != "stage:공식정정"}
    # A media report of non-confirmation is not execution or an official correction.
    if (family == "funding_execution" or family.startswith("legacy_funding")) and any(
        term in low for term in _NEGATION_TERMS
    ):
        return facts

    if family == "us_trade_surplus":
        report_text = _norm(f"{row.get('title', '')} {row.get('summary', '')}")
        # 1~9월 같은 *실제 누적 기간*과 숫자가 같은 구간에 있어야 한다.
        # '연간 1,000억달러 돌파 확실시'는 실현값으로 사용하지 않는다.
        period = re.search(r"1\s*[~∼～\-–—]\s*(9|10|11|12)\s*월", report_text)
        if period:
            window = report_text[period.start():period.end() + 85]
            m = re.search(r"(\d{2,4}(?:,\d{3})?)\s*억\s*(?:달러|불)", window)
            if m:
                amount = int(m.group(1).replace(",", ""))
                month = int(period.group(1))
                if 0 < amount < 5000:
                    facts.add(f"us_trade_surplus_2026_month{month}_100m_usd:{amount}")
                    speculative = any(x in report_text for x in (
                        "확실시", "가능성", "전망", "예상", "눈앞", "넘어설", "넘길 것",
                        "approaching", "expected to", "forecast", "likely to",
                    ))
                    actual_crossing = amount >= 1000 and month >= 10 and not speculative
                    if actual_crossing:
                        facts.add("us_trade_surplus_2026_threshold:actual")
        return facts

    if family == "nuclear_build":
        for value in _explicit_total_nuclear_units(low):
            facts.add(f"nuclear_total_units:{value}")
        for value in _explicit_model_units(low, "ap1000"):
            facts.add(f"ap1000_units:{value}")
        for value in _explicit_model_units(low, "apr1400"):
            facts.add(f"apr1400_units:{value}")
        if _is_official(row) and any(term in low for term in ["원전 프레임워크", "project power"]):
            if any(term in low for term in ["합의", "agreed", "agreement"]):
                facts.add("nuclear_framework_status:agreed")
                facts.add("nuclear_project_status:individual_projects_pending")
            usd_values = set(_usd_billion_values(low))
            # 총재원·건설비·예비비·선지급금을 같은 슬롯에 섞지 않는다.
            if "120" in usd_values:
                facts.add("nuclear_framework_usd_b:120")
            if "100" in usd_values and any(term in low for term in ["건설비", "건설비용", "overnight cost", "construction cost"]):
                facts.add("nuclear_construction_cost_usd_b:100")
            if "20" in usd_values and any(term in low for term in ["예비비", "contingency"]):
                facts.add("nuclear_contingency_usd_b:20")
            upfront_terms = ["선지급", "먼저 지급", "선제 지급", "upfront payment", "advance payment", "prepayment"]
            longlead_terms = ["장주기", "장납기", "long lead", "long-lead"]
            if "10" in usd_values and any(term in low for term in upfront_terms):
                facts.add("nuclear_upfront_payment_usd_b:10")
                executed_upfront = any(
                    term in low
                    for term in [
                        "선지급 완료", "지급 완료", "송금 완료", "집행 완료",
                        "선지급했다", "지급했다", "송금했다", "집행했다",
                        "upfront payment completed", "advance payment completed",
                        "prepayment completed", "paid", "transferred", "disbursed",
                    ]
                )
                facts.add(
                    "nuclear_upfront_payment_status:executed"
                    if executed_upfront
                    else "nuclear_upfront_payment_status:conditional"
                )
            if any(term in low for term in longlead_terms) and any(
                term in low for term in ["구매주문", "구매 주문", "발주 완료", "발주했다", "purchase order", "ordered", "po issued"]
            ):
                facts.add("nuclear_longlead_order_status:ordered")
        if _is_official(row):
            source_low = _norm(str(row.get("source") or ""))
            project_power_context = (
                "project power" in low
                or "한미 원전" in low
                or (
                    any(model in low for model in ["ap1000", "apr1400"])
                    and any(place in low for place in ["미국", "united states", "u.s.", "usg", "korea", "한국"])
                )
            )

            # Project Power는 '프레임워크 합의'와 실제 실행단계를 분리한다.
            # 실행단계 승격은 Project Power/미국 배치 문맥 + 공식자료가 동시에 확인될 때만 허용한다.
            if project_power_context and any(term in low for term in [
                "framework signed", "framework has been signed", "signed the framework",
                "프레임워크 서명 완료", "프레임워크에 서명했다", "프레임워크 공식 서명",
            ]):
                facts.add("nuclear_framework_signature_status:signed")

            if project_power_context and any(term in low for term in [
                "definitive agreement signed", "definitive agreements signed",
                "definitive agreements executed", "최종 계약 체결", "본계약 체결",
            ]):
                facts.add("nuclear_definitive_agreement_status:signed")

            if project_power_context and any(term in low for term in [
                "specific site selected", "specific sites selected", "specific site identified",
                "specific federal site selected", "specific federal site identified",
                "개별 부지 확정", "부지 선정 완료", "부지 확정", "사업 부지 선정",
            ]):
                facts.add("nuclear_federal_site_status:selected")

            if project_power_context and any(term in low for term in [
                "waiver agreement signed", "waiver executed", "waiver finalized",
                "one-time waiver approved", "예외 합의 체결", "예외 적용 확정",
                "일회성 예외 확정", "타협협정 예외 체결",
            ]):
                facts.add("nuclear_settlement_waiver_status:executed")

            if project_power_context and any(term in low for term in [
                "financial close", "financing closed", "financing finalized",
                "금융종결", "자금조달 종결", "금융약정 체결",
            ]):
                facts.add("nuclear_financing_status:closed")

            if project_power_context and any(term in low for term in [
                "combined license approved", "combined license issued",
                "construction permit approved", "construction permit issued",
                "복합허가 승인", "건설허가 승인", "건설허가 발급",
            ]):
                facts.add("nuclear_regulatory_status:approved")

            if (
                "ap1000" in low
                and any(term in low for term in ["2기", "two ap1000", "two units"])
                and any(term in low for term in [
                    "epc contract signed", "epc agreement signed", "epc 계약 체결", "설계·조달·시공 계약 체결",
                ])
            ):
                facts.add("nuclear_phase1_epc_status:signed")

            award_terms = [
                "purchase order", "po issued", "contract awarded", "supply contract",
                "공급계약", "구매주문", "발주", "수주", "공급사 선정",
            ]
            qualify_terms = [
                "vendor approval", "vendor qualification", "qualified supplier",
                "공급사 승인", "벤더 승인", "품질 검증 완료", "공급자 등록",
            ]
            supplier_tokens = {
                "doosan": ["두산에너빌리티", "doosan enerbility"],
                "hyundaiec": ["현대건설", "hyundai e&c", "hyundai engineering & construction"],
                "beomhanmecatec": ["범한메카텍", "beomhan mecatec"],
                "bhi": ["비에이치아이", "bhi"],
            }
            if project_power_context:
                for supplier, tokens in supplier_tokens.items():
                    if not any(token in low for token in tokens):
                        continue
                    if any(term in low for term in award_terms):
                        facts.add(f"nuclear_supplier_award:{supplier}")
                    if any(term in low for term in qualify_terms):
                        facts.add(f"nuclear_vendor_qualification:{supplier}")

            if any(term in low for term in ["non-binding", "nonbinding", "비구속"]):
                facts.add("nuclear_framework_binding:nonbinding")
            if any(term in low for term in ["definitive agreements pending", "definitive agreement pending", "subject to definitive agreements", "final negotiations pending", "최종 협상 필요", "본계약 후속 확정"]):
                facts.add("nuclear_definitive_agreement_status:pending")
            if any(term in low for term in ["federal sites planned", "federal sites designated", "연방정부 부지 예정", "연방정부 지정 부지"]):
                facts.add("nuclear_federal_site_status:planned")
            if (
                "ap1000" in low
                and any(term in low for term in ["beginning with ap1000 2기", "starting with ap1000 2기", "ap1000 2기부터", "1단계 ap1000 2기"])
            ):
                facts.add("nuclear_initial_ap1000_units:2")
            if (
                "waiver" in low
                and "2025" in low
                and any(term in low for term in ["contemplated", "would allow", "예외 적용 검토", "일회성 예외"])
            ):
                facts.add("nuclear_settlement_waiver_status:contemplated")
            if (
                "apr1400" in low
                and "westinghouse" in low
                and any(term in low for term in ["20억달러", "$2 billion", "us$2 billion", "2 billion"])
                and any(term in low for term in ["per apr1400", "reactor당", "기당", "per reactor"])
            ):
                facts.add("nuclear_apr1400_wh_value_per_unit_usd_b:2")
            if (
                "ap1000" in low
                and any(term in low for term in ["한국 시공사", "한국 건설사", "korean construction"])
                and any(term in low for term in ["기자재", "equipment", "supply chain"])
                and any(term in low for term in ["참여", "include", "participat"])
            ):
                facts.add("nuclear_korean_ap1000_supply_chain:included")
            if any(term in source_low for term in ["westinghouse", "cameco", "brookfield"]):
                facts.add("nuclear_counterparty_confirmation:official")
        facts |= parties
        facts |= stages
        return facts

    if family == "westinghouse_stake":
        for match in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:~|-|to)\s*(\d+(?:\.\d+)?)\s*%", low):
            facts.add(f"stake_range_percent:{match.group(1)}~{match.group(2)}")
        for pattern in [
            r"(?:지분(?:율)?|stake)\D{0,18}(\d+(?:\.\d+)?)\s*%",
            r"(\d+(?:\.\d+)?)\s*%\D{0,18}(?:지분(?:율)?|stake)",
        ]:
            for match in re.finditer(pattern, low):
                facts.add(f"stake_percent:{match.group(1)}")
        if _is_official(row):
            if any(term in low for term in ["cornerstone equity investment", "potential equity investment", "지분 투자 예정", "지분 투자 검토"]):
                facts.add("stake_status:contemplated")
            if any(term in low for term in ["subject to definitive agreements", "definitive agreements pending", "최종 계약 필요", "본계약 후속 확정"]):
                facts.add("equity_definitive_agreement_status:pending")
            if "due diligence" in low or "실사 필요" in low:
                facts.add("equity_due_diligence_status:pending")
            if any(term in low for term in ["regulatory approvals", "regulatory approval", "규제 승인 필요"]):
                facts.add("equity_regulatory_approval_status:pending")
            if any(term in low for term in ["definitive agreement signed", "definitive agreements signed", "최종 계약 체결"]):
                facts.add("equity_definitive_agreement_status:signed")
            if any(term in low for term in ["due diligence completed", "실사 완료"]):
                facts.add("equity_due_diligence_status:completed")
            if any(term in low for term in ["regulatory approval obtained", "regulatory approvals obtained", "규제 승인 완료"]):
                facts.add("equity_regulatory_approval_status:approved")
            if any(term in low for term in ["equity investment closed", "transaction closed", "지분 취득 완료", "투자 종결"]):
                facts.add("equity_closing_status:completed")
        # 이사회·의결권은 '추진/가능/목표' 기사만으로 상태를 올리지 않는다.
        # 실제 권리 확보가 공식자료에서 확인된 경우에만 물질적 상태변화로 채택한다.
        governance_blob = low
        speculative_governance = any(term in governance_blob for term in [
            "노린", "추진", "목표", "가능", "관심", "검토", "협의", "협상",
            "aim", "seek", "seeking", "target", "possible", "consider", "negotiat",
        ])
        if _is_official(row) and not speculative_governance:
            if any(term in governance_blob for term in [
                "이사회 지명권 확보", "이사회 참여권 확보", "이사 선임", "이사회 진입 확정",
                "board seat secured", "board representation agreed", "appointed to the board",
                "nomination right", "appointment right",
            ]):
                facts.add("governance:board")
            if any(term in governance_blob for term in [
                "의결권 확보", "의결권 부여", "voting rights secured", "voting rights granted",
            ]):
                facts.add("governance:voting")
        facts |= parties
        facts |= stages
        return facts

    if family == "funding_execution":
        if "45영업일" in low:
            facts.add("funding_wait:45영업일")
        # First-transfer amount/date/stage are historical fields. Unscoped
        # capital calls and additional instalments cannot replace them.
        if not _first_transfer_context(row) or _has_later_transfer(row):
            return facts
        if any(term in low for term in ["송금", "납입", "집행", "capital call"]):
            future_terms = [
                "예정", "가능성", "가능", "검토", "협의", "요구", "임박", "계획",
                "이달 말", "월말", "곧 송금", "송금할", "납입할", "집행할",
                "요청", "추진", "절차 완료 후", "확정된 바", "하지 않", "논의", "여부",
            ]
            executed_terms = [
                "송금 완료", "납입 완료", "집행 완료", "송금했다", "납입했다", "집행했다",
                "송금됐다", "납입됐다", "집행됐다",
            ]
            future = any(term in low for term in future_terms)
            executed = any(term in low for term in executed_terms) and not future
            if executed:
                facts.add("stage:송금집행")
            elif future:
                facts.add("stage:송금예정")

            for value in _money_near_anchor(
                low,
                ("첫 송금", "첫 투자금", "첫 자금 집행", "첫 납입", "초기 집행", "자금 납입", "투자금 송금", "capital call"),
            ):
                facts.add(f"funding_amount_usd:{value}")
            for match in re.finditer(r"(20\d{2})[-./년]\s*(\d{1,2})[-./월]\s*(\d{1,2})", low):
                window = low[max(0, match.start()-55): min(len(low), match.end()+55)]
                if any(anchor in window for anchor in ["송금", "납입", "집행"]):
                    facts.add(f"funding_date:{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}")
        facts |= parties
        return facts

    if family == "return_safeguard":
        if any(term in low for term in ["수익배분", "원리금", "risk-pooling", "리스크 풀링", "손실분담", "투자회수"]):
            facts |= {x for x in raw if x.startswith("percent:")}
            if "20년" in low:
                facts.add("repayment_horizon:20년")
            facts |= stages
        return facts | parties

    if family == "energy_package":
        for value in _explicit_total_nuclear_units(low):
            facts.add(f"package_nuclear_units:{value}")
        for value in _overall_investment_usd_values(low):
            facts.add(f"package_overall_usd_b:{value}")
        facts |= stages
        return facts | parties

    if family == "encinal":
        if "6.3gw" in low or "엔시날" in low or "encinal" in low or "project star" in low:
            if "6.3gw" in low:
                facts.add("encinal_total_gw:6.3")
            for match in re.finditer(r"(\d+(?:\.\d+)?)\s*mw\b", low):
                facts.add(f"encinal_total_mw:{match.group(1)}")
            if "1.4gw" in low:
                facts.add("encinal_phase1_gw:1.4")
            if "4.9gw" in low:
                facts.add("encinal_phase2_gw:4.9")
            if any(term in low for term in ["사업비", "총사업비", "project cost", "project costs", "estimated cost"]):
                for value in _usd_billion_values(low):
                    facts.add(f"encinal_project_cost_usd_b:{value}")
            if _is_official(row) and any(term in low for term in ["제1호", "제 1 호", "1호", "공식 추진", "project star"]):
                facts.add("encinal_status:confirmed_first")
            if "2029" in low:
                facts.add("encinal_phase1_year:2029")
            if "2032" in low:
                facts.add("encinal_full_year:2032")
            facts |= stages
        return facts | parties

    if family == "alaska_lng":
        # 비용 추정 오차의 상한(+100%)은 실제 원가 증액이나 한국 분담액이 아니다.
        # GaffneyCline 'Class 5' 위험은 보도/원문 검증 사건으로 분리한다.
        cost_text = _norm(f"{row.get('title', '')} {row.get('summary', '')}")
        cost_context = any(x in cost_text for x in ("사업비", "건설비", "공사비", "cost estimate", "cost overrun", "비용"))
        class_five = any(x in cost_text for x in ("5등급", "5 등급", "class 5", "class v", "class-v"))
        reported_upper = (
            re.search(r"\+\s*100\s*%", cost_text) is not None
            or any(x in cost_text for x in ("최대 2배", "두 배로 늘", "2배까지 늘", "cost could double"))
        )
        if cost_context and class_five and reported_upper:
            facts.add("alaska_cost_estimate_class:5")
            facts.add("alaska_cost_uncertainty_upper_percent:100")
            facts.add("alaska_cost_uncertainty_status:reported")
        project_tax = any(x in low for x in ("알래스카", "alaska lng", "alaska pipeline", "project north"))
        tax_reference = any(x in low for x in ("재산세", "property tax", "property-tax"))
        korea_reference_for_tax = any(x in low for x in ("한국", "korean", "south korea"))
        tax_request = any(x in low for x in (
            "감면 요청", "면제 요청", "감면을 요청", "면제를 요청",
            "재산세 감면 요구", "property tax relief request", "asked for property tax relief",
            "asks for property tax relief", "requested a property tax break",
        ))
        request_negated = any(x in low for x in (
            "감면 요청하지", "면제 요청하지", "요청한 사실 없다", "요청할 계획",
            "요청 예정", "요청 검토", "요청을 부인",
            "did not ask", "has not requested", "may ask", "plans to ask",
        ))
        if project_tax and tax_reference and korea_reference_for_tax and tax_request and not request_negated:
            if _is_korean_government(row):
                facts.add("alaska_tax_relief_request_status:official_confirmed")
            else:
                # 언론 확인 단계. 계약·미국측 감면 승인·법률 제정과 구분한다.
                facts.add("alaska_tax_relief_request_status:reported")

        if (
            project_tax and tax_reference and "2033" in low
            and any(x in low for x in (
                "7억4000만달러", "7억 4000만 달러",
                "$740 million", "740 million", "740m",
            ))
        ):
            facts.add("alaska_tax_2033_liability_estimate_usd_m:740")

        if project_tax and tax_reference and _is_alaska_tax_primary(row):
            no_enactment = any(x in low for x in (
                "failed", "not enacted", "not signed", "rejected",
                "부결", "미통과", "법안 상정", "제안", "추진",
                "proposed", "proposal", "would", "could", "seeks",
            ))
            if not no_enactment and any(x in low for x in (
                "signed into law", "signed the alaska lng tax law",
                "alaska lng tax reform enacted", "alaska lng property tax law enacted",
                "재산세 감면법 주지사 서명 완료", "알래스카 lng 재산세 감면법 공포",
            )):
                facts.add("alaska_tax_law_status:enacted")
            if not no_enactment and any(x in low for x in (
                "alaska lng property tax relief is now effective",
                "alaska lng property tax exemption took effect",
                "alaska lng tax relief entered into force",
                "알래스카 lng 재산세 감면 시행 확정",
            )):
                facts.add("alaska_tax_relief_status:effective")

        # 현지 의원이 전한 투자 선행조건은 정부 FID/투자 승인과 다른 보도 사실.
        host = (urllib_parse_host(str(row.get("link") or "")))
        summary = _norm(str(row.get("summary") or ""))
        if (
            _norm(str(row.get("source") or "")) == "alaska public media"
            and host in {"alaskapublic.org", "www.alaskapublic.org"}
            and "after final investment decision" in summary
            and "commercially reasonable" in summary
            and "korean" in summary
        ):
            facts.add("alaska_fid_after_commercial_review:reported")
        for match in re.finditer(r"(\d+(?:\.\d+)?)\s*mtpa\b", low):
            facts.add(f"alaska_mtpa:{match.group(1)}")
        if _is_official(row) and any(term in low for term in ["검토 착수", "검토에 착수", "project north"]):
            facts.add("alaska_bilateral_status:review_started")
        alaska_usd = _alaska_specific_usd_values(low)
        if any(term in low for term in ["사업비", "총사업비", "project cost", "estimated cost", "project costs"]):
            for value in alaska_usd:
                facts.add(f"alaska_project_cost_usd_b:{value}")
        korea_reference = any(term in low for term in ["한국", "south korea", "korean"])
        investment_reference = any(term in low for term in ["투자", "investment"])
        korean_approval_phrase = any(term in low for term in [
            "한국 정부 알래스카 lng 투자 확정", "알래스카 lng 투자 최종 결정",
            "한국 정부 알래스카 lng 투자 승인", "한국의 알래스카 lng 투자 확정",
            "korean government formally approved alaska lng investment",
            "republic of korea approved alaska lng investment",
        ])
        if korea_reference and investment_reference:
            for value in alaska_usd:
                if (
                    _is_korean_government(row)
                    and official_status == "official_status:confirmed"
                    and korean_approval_phrase
                ):
                    facts.add(f"alaska_korea_investment_usd_b:{value}")
                elif _is_us_white_house(row):
                    facts.add(f"alaska_us_claim_usd_b:{value}")
                else:
                    facts.add(f"alaska_reported_amount_usd_b:{value}")

        if _is_us_white_house(row) and "2026-10-13" in str(row.get("published") or "") and "54" in alaska_usd:
            # 백악관의 10월13일 동일 투자 주장 재확인: 한국의 투자승인과 독립된 사건.
            facts.add("alaska_us_reiteration:2026-10-13")

        taiwan_reference = any(x in low for x in ["대만", "taiwan", "cpc corporation"])
        project_reference = "알래스카" in low or "alaska lng" in low or "alaska pipeline" in low
        share_thirty = bool(re.search(r"(?<!\d)30\s*%", low) or "30 percent" in low)
        share_purchase = any(x in low for x in ["구매", "사들이", "purchase", "buy", "offtake", "도입"])
        other_us_share = any(x in low for x in [
            "미국산 수입 비중", "미국산 lng 비중", "share of us lng imports",
            "share of u.s. lng imports", "total lng imports from the us",
        ])
        if taiwan_reference and project_reference and share_thirty and share_purchase and not other_us_share:
            # 원문 뉴스 보도의 30%는 계약 체결 사실이 아니라 미확정 주장으로 저장.
            facts.add("alaska_taiwan_project_share_reported:30")
        if taiwan_reference and project_reference and share_purchase and not other_us_share:
            # 30% 물량·20년 기간·44억달러는 미국 측 발언의 세 가지 속성일 뿐
            # 대만의 확정 구매계약·투자금 실제 납입이 아니다.
            if any(term in low for term in [
                "20년", "20 years", "20-year", "twenty years", "next 20 years",
            ]):
                facts.add("alaska_taiwan_term_reported_years:20")
            taiwan_investment_nearby = any(term in low for term in [
                "대만 투자", "대만 추가", "taiwan invest", "taiwan pledg",
                "taiwan would invest", "taiwan will invest", "taiwan to invest",
                "taiwan committed", "taiwan committing", "taiwan commits", "taiwan commit", "대만이",
            ])
            if share_thirty and taiwan_investment_nearby and (
                re.search(r"(?<!\d)44\s*억\s*(?:달러|불)", low)
                or re.search(r"\$\s*4\.4\s*billion", low)
                or re.search(r"\b4\.4\s*billion", low)
            ):
                facts.add("alaska_taiwan_us_investment_claim_usd_b:4.4")

        # 실제 사업 착공과 대통령의 '오늘 밤부터 시작 가능' 발언을 구분한다.
        if project_reference and "2026-10-13" in str(row.get("published") or ""):
            if any(term in low for term in ["모든 연방 허가", "연방 허가 모두", "all federal permits", "all permits secured", "all the permits"]):
                facts.add("alaska_us_permits_reiteration:2026-10-13")
            if any(term in low for term in ["오늘 밤부터 착공 가능", "오늘 밤 시작할 수", "could start tonight", "start tonight"]):
                facts.add("alaska_us_construction_start_claim:2026-10-13")

        if taiwan_reference and project_reference and _is_alaska_taiwan_offtake_source(row):
            binding_contract = any(x in low for x in [
                "binding gas sales and purchase agreement signed",
                "definitive lng sales purchase agreement executed",
                "구속력 있는 장기 lng 구매계약 체결",
                "장기구매 본계약 서명 완료",
            ])
            if binding_contract:
                facts.add("alaska_taiwan_offtake_status:binding_contract_signed")
        if project_reference and _is_alaska_project_developer_source(row):
            # 구속력 있는 실행단계는 사업 개발사·사업법인 공식 발표만 허용.
            pending_words = [
                "planned", "expected", "expects", "aims", "targets", "targeted",
                "pre-fid", "approaching", "toward fid", "working towards",
                "before fid", "could", "may", "subject to", "예정", "목표", "검토", "계획", "가능",
            ]
            not_pending = not any(term in low for term in pending_words)
            # Phase One은 알래스카 내수 공급 가스관, Phase Two는 수출용 LNG 액화기지.
            # 두 단계의 금융종결·FID·상업운전은 별도이며 합쳐서 '전체 확정' 처리하지 않는다.
            phase_one = any(term in low for term in ["phase one", "phase 1", "1단계"]) and "pipeline" in low
            phase_two = any(term in low for term in ["phase two", "phase 2", "2단계"]) and any(term in low for term in ["lng", "export", "수출", "액화"])
            fid_completed = any(term in low for term in [
                "reached final investment decision", "final investment decision reached",
                "fid completed", "fid achieved", "최종투자결정 완료",
            ])
            if not_pending and phase_one and fid_completed:
                facts.add("alaska_phase1_pipeline_fid_status:completed")
            if not_pending and phase_two and fid_completed:
                facts.add("alaska_phase2_export_fid_status:completed")
            if not_pending and not phase_one and not phase_two and any(term in low for term in [
                "alaska lng final investment decision reached",
                "alaska lng reached final investment decision",
                "alaska lng fid completed", "alaska lng fid achieved",
                "알래스카 lng 최종투자결정 완료",
            ]):
                facts.add("alaska_glenfarne_fid_status:completed")
            if not_pending and any(term in low for term in [
                "alaska lng financial close completed",
                "alaska lng financing closed",
                "알래스카 lng 금융종결 완료",
            ]):
                facts.add("alaska_project_financing_status:closed")
            if not_pending and any(term in low for term in [
                "alaska lng construction has begun",
                "alaska lng construction has commenced",
                "alaska lng construction started",
                "알래스카 lng 실제 착공",
                "알래스카 lng 공사 착수 완료",
            ]):
                facts.add("alaska_physical_construction_status:started")
        # 일반 기사 속 FID·착공·발표 언급은 실제 알래스카 사업 완료와 다르다.
        # 검증된 프로젝트별 단계만 승격하고 원문에서 포괄 추출된 stages는 배제한다.
        # 금강공업의 API 5L X70 인증 연관성만으로 프로젝트 공급사 상태를 올리지 않는다.
        # 공급계약/선정/승인/공식확정처럼 프로젝트 단계가 실제 상승한 경우에만 당사자로 채택한다.
        if "party:kumkang" in parties and not any(
            stage in stages
            for stage in ["stage:수주발주", "stage:체결", "stage:선정", "stage:승인", "stage:공식확정"]
        ):
            parties.discard("party:kumkang")
        return facts | parties

    if family == "ercot_large_load":
        for match in re.finditer(r"(\d+(?:\.\d+)?)\s*gw\b", low):
            facts.add(f"ercot_request_gw:{match.group(1)}")
        facts |= stages
        return facts | parties

    if family == "power_equipment_supply":
        facts |= parties
        facts |= stages
        for match in re.finditer(r"(\d+(?:\.\d+)?)\s*(gw|mw)\b", low):
            facts.add(f"equipment_capacity_{match.group(2)}:{match.group(1)}")
        if any(term in low for term in ["계약", "수주", "발주", "구매주문", "purchase order"]):
            for value in _korean_usd_tokens(low):
                facts.add(f"equipment_contract_usd:{value}")
        return facts

    if family == "semiconductor_investment":
        if any(term in low for term in ["대미투자", "미국 투자", "반도체 투자"]):
            for value in _korean_usd_tokens(low):
                facts.add(f"semiconductor_investment_usd:{value}")
        return facts | stages | parties

    if family == "texas_ai_power":
        facts |= stages
        facts |= parties
        for match in re.finditer(r"(\d+(?:\.\d+)?)\s*gw\b", low):
            facts.add(f"texas_power_gw:{match.group(1)}")
        if "20년" in low and any(term in low for term in ["ppa", "전력구매", "전력판매", "계약기간", "장기계약"]):
            facts.add("ppa_years:20")
        return facts

    # 구형/기타 사건축도 기사 URL이 아니라 단계·당사자 변화만 상태로 사용한다.
    return stages | parties | ({official_status} if official_status else set())

def _fact_slot(family: str, fact: str) -> str:
    if family == "encinal_pm":
        # A target is a target; its confirmed contract amount lives elsewhere.
        if fact.startswith(("encinal_pm_target:", "encinal_pm_meeting:")):
            return family + "|" + fact.split(":")[0] + "|" + fact.split(":")[-1]
    if family == "samsung_texas_expansion":
        return family + "|" + fact.split(":")[0]
    if family == "encinal_detail":
        # Timelines/capacities use a stable phase slot; procurement milestones
        # stay independently tracked, including the distinction from reports.
        if fact.startswith(("encinal_detail_phase:", "encinal_detail_contract_target:", "encinal_detail_first_use_until:")):
            return family + "|" + ":".join(fact.split(":")[:2])
    if family == "westinghouse_stake" and fact.startswith(("stake_percent:", "stake_range_percent:")):
        return f"{family}|stake_equity_percent"
    fixed_prefixes = (
        "nuclear_total_units:", "ap1000_units:", "apr1400_units:", "nuclear_framework_status:", "nuclear_project_status:", "nuclear_framework_usd_b:",
        "nuclear_framework_binding:", "nuclear_definitive_agreement_status:", "nuclear_federal_site_status:",
        "nuclear_initial_ap1000_units:", "nuclear_settlement_waiver_status:", "nuclear_apr1400_wh_value_per_unit_usd_b:",
        "nuclear_korean_ap1000_supply_chain:", "nuclear_counterparty_confirmation:",
        "nuclear_construction_cost_usd_b:", "nuclear_contingency_usd_b:", "nuclear_upfront_payment_usd_b:",
        "nuclear_upfront_payment_status:", "nuclear_longlead_order_status:",
        "nuclear_framework_signature_status:", "nuclear_financing_status:", "nuclear_regulatory_status:",
        "nuclear_phase1_epc_status:",
        "stake_percent:", "stake_range_percent:", "stake_status:", "equity_definitive_agreement_status:",
        "equity_due_diligence_status:", "equity_regulatory_approval_status:", "equity_closing_status:", "funding_amount_usd:", "funding_date:", "funding_wait:",
        "repayment_horizon:", "package_nuclear_units:", "package_overall_usd_b:",
        "encinal_total_gw:", "encinal_total_mw:", "encinal_phase1_gw:", "encinal_phase2_gw:",
        "encinal_project_usd:", "encinal_project_cost_usd_b:", "encinal_status:", "encinal_phase1_year:", "encinal_full_year:",
        "alaska_project_cost_usd_b:", "alaska_korea_investment_usd_b:", "alaska_reported_amount_usd_b:", "alaska_bilateral_status:",
        "alaska_us_claim_usd_b:", "alaska_us_reiteration:", "alaska_taiwan_project_share_reported:", "alaska_taiwan_offtake_status:",
        "alaska_taiwan_term_reported_years:", "alaska_taiwan_us_investment_claim_usd_b:",
        "alaska_us_permits_reiteration:", "alaska_us_construction_start_claim:",
        "alaska_cost_estimate_class:", "alaska_cost_uncertainty_upper_percent:", "alaska_cost_uncertainty_status:",
        "alaska_tax_relief_request_status:", "alaska_tax_2033_liability_estimate_usd_m:",
        "alaska_tax_law_status:", "alaska_tax_relief_status:",
        "alaska_glenfarne_fid_status:", "alaska_project_financing_status:",
        "alaska_physical_construction_status:",
        "alaska_phase1_pipeline_fid_status:", "alaska_phase2_export_fid_status:",
        "ercot_request_gw:", "semiconductor_investment_usd:", "ppa_years:",
        "official_status:",
    )
    for prefix in fixed_prefixes:
        if fact.startswith(prefix):
            return f"{family}|{prefix[:-1]}"
    if fact in {"stage:발표예정", "stage:발표실행"}:
        return f"{family}|stage:announcement"
    if family == "funding_execution" and fact in {"stage:송금예정", "stage:송금집행"}:
        return f"{family}|stage:funding"
    if fact.startswith("stage:") or fact.startswith("party:") or fact.startswith("governance:"):
        return f"{family}|{fact}"
    # 여러 설비 용량·계약금처럼 동시에 존재할 수 있는 값은 값 자체를 슬롯으로 둔다.
    return f"{family}|{fact}"

def _accepted_facts_for_group(family: str, rows: list[dict]) -> tuple[set[str], dict[str, list[dict]]]:
    support: dict[str, list[dict]] = {}
    for row in rows:
        for fact in _candidate_facts(row, family):
            support.setdefault(fact, []).append(row)

    eligible: dict[str, list[dict]] = {}
    for fact, evidence in support.items():
        sources = {_source_key(r) for r in evidence}
        official = any(_is_official(r) for r in evidence)
        # 실제 계약 당사자(CPC·Glenfarne)의 공식 보도자료에 한해 계약 체결 1차 근거 인정.
        if family == "alaska_lng" and fact == "alaska_taiwan_offtake_status:binding_contract_signed":
            official = official or any(_is_alaska_taiwan_offtake_source(r) for r in evidence)
        if family == "alaska_lng" and fact.startswith((
            "alaska_glenfarne_fid_status:", "alaska_project_financing_status:",
            "alaska_physical_construction_status:",
            "alaska_phase1_pipeline_fid_status:", "alaska_phase2_export_fid_status:",
        )):
            official = official or any(_is_alaska_project_developer_source(r) for r in evidence)
        # 의회·정부의 법률 제정/발효 단계는 기사 2건으로 대체할 수 없다.
        if family == "alaska_lng" and fact in {
            "alaska_tax_law_status:enacted", "alaska_tax_relief_status:effective",
        }:
            if not any(_is_alaska_tax_primary(r) for r in evidence):
                continue
            official = True
        # 공식자료 1건 또는 서로 다른 출처 2곳 이상이 같은 상태값을 지지해야 승격한다.
        firsthand_report = (
            family == "alaska_lng"
            and fact == "alaska_fid_after_commercial_review:reported"
            and any(
                _norm(str(x.get("source") or "")) == "alaska public media"
                and urllib_parse_host(str(x.get("link") or ""))
                    in {"alaskapublic.org", "www.alaskapublic.org"}
                for x in evidence
            )
        )
        firsthand_tax_report = (
            family == "alaska_lng"
            and fact in {
                "alaska_tax_relief_request_status:reported",
                "alaska_tax_2033_liability_estimate_usd_m:740",
            }
            and any(_is_alaska_tax_original_report(r) for r in evidence)
        )
        if family in {"funding_followup", "nuclear_funding_timing", "encinal_detail"}:
            # A government statement seen only via a news aggregator remains
            # a report until the direct government source supports the stage.
            official = any(_direct_korean_government(r) for r in evidence)
        firsthand_briefing_date = (
            family == "funding_followup"
            and fact.startswith(("followup_request_date_reported:", "followup_due_date_et_reported:"))
            and any(r.get("link") == "https://www.khan.co.kr/article/202612081600001/amp" for r in evidence)
        )
        # Only these narrowly scoped direct-original reports are admitted
        # as explicitly labelled preliminary signals, not confirmed contracts.
        if family == "encinal_pm":
            official = any(_direct_korean_government(r) or _is_kospo_original(r) for r in evidence)
        pm_lead = family == "encinal_pm" and fact.endswith(":reported") and any(_is_pm_firsthand_report(r) for r in evidence)
        if family == "samsung_texas_expansion":
            official = any(_is_samsung_original(r) for r in evidence)
            # A media report alone cannot establish a company investment plan.
            if not official:
                continue
        vendor_lead = (
            family == "encinal_detail"
            and fact.startswith(("encinal_detail_vendor:", "encinal_detail_vendor_scope:", "encinal_detail_participation:"))
            and fact.endswith(":reported")
            and any(_is_encinal_vendor_original_report(r) for r in evidence)
        )
        if official or len(sources) >= 2 or firsthand_report or firsthand_tax_report or firsthand_briefing_date or pm_lead or vendor_lead:
            eligible[fact] = evidence

    # 한 슬롯에 상충하는 값이 여럿이면 공식성→독립 출처 수→최신성 순으로 하나만 채택한다.
    chosen: dict[str, str] = {}
    for fact, evidence in eligible.items():
        slot = _fact_slot(family, fact)
        score = (
            1 if any(_is_official(r) for r in evidence) else 0,
            len({_source_key(r) for r in evidence}),
            max((_published_key(r) for r in evidence), default=""),
            fact,
        )
        prev = chosen.get(slot)
        if prev is None:
            chosen[slot] = fact
            continue
        prev_evidence = eligible[prev]
        prev_score = (
            1 if any(_is_official(r) for r in prev_evidence) else 0,
            len({_source_key(r) for r in prev_evidence}),
            max((_published_key(r) for r in prev_evidence), default=""),
            prev,
        )
        if score > prev_score:
            chosen[slot] = fact

    accepted = set(chosen.values())

    # 미국 대미투자 원전의 기수·노형 구성은 정부가 공식적으로
    # "구체적인 사항은 아직 정해지지 않았다"고 밝힌 상태다.
    # 따라서 기사 2건 이상이 같은 숫자를 반복해도 원전 기수·노형의
    # 상태 전이로 승격하지 않는다. 공식 자료가 해당 숫자를 확정했을 때만 바꾼다.
    if family == "nuclear_build":
        quantitative = {
            item for item in accepted
            if item.startswith(("nuclear_total_units:", "ap1000_units:", "apr1400_units:"))
        }
        framework_official = "nuclear_framework_status:agreed" in accepted
        for item in list(quantitative):
            evidence = eligible.get(item, [])
            official_support = framework_official or any(
                _is_official(row)
                and _official_status_fact(row) == "official_status:confirmed"
                for row in evidence
            )
            if not official_support:
                accepted.discard(item)
                print(f"nuclear_unconfirmed_quantitative_suppressed=true fact={item}")

        def _unit(prefix: str) -> int | None:
            values = [
                int(item.split(":", 1)[1])
                for item in accepted
                if item.startswith(prefix) and item.split(":", 1)[1].isdigit()
            ]
            return values[0] if len(values) == 1 else None

        total = _unit("nuclear_total_units:")
        ap1000 = _unit("ap1000_units:")
        apr1400 = _unit("apr1400_units:")
        if total is not None and ap1000 is not None and apr1400 is not None and ap1000 + apr1400 > total:
            accepted = {
                item for item in accepted
                if not item.startswith(("ap1000_units:", "apr1400_units:"))
            }
            print(
                "nuclear_model_split_inconsistent_suppressed=true "
                f"total={total} ap1000={ap1000} apr1400={apr1400}"
            )

    return accepted, support


_FAMILY_LABELS = {
    "westinghouse_stake": "웨스팅하우스 지분·거버넌스",
    "nuclear_fuel_cycle_pyro": "사용후핵연료·파이로 투자",
    "funding_execution": "대미투자 자금 집행·45영업일",
    "funding_followup": "대미투자 후속 자금·추가 송금",
    "nuclear_funding_timing": "대미 원전 투자 일정 변경",
    "legacy_funding_official": "대미투자 자금 조건·정부 입장",
    "legacy_funding_media": "대미투자 자금 조건·보도",
    "return_safeguard": "대미투자 수익배분·원금회수",
    "energy_package": "대미투자 에너지 패키지",
    "encinal": "텍사스 엔시날 발전사업",
    "encinal_detail": "텍사스 엔시날 기자재·사업 진척",
    "encinal_pm": "엔시날 국내 일감·사업관리자",
    "samsung_texas_expansion": "삼성전자 텍사스 자체 투자",
    "alaska_lng": "알래스카 LNG",
    "us_trade_surplus": "대미 무역흑자·통상 압박",
    "ercot_large_load": "ERCOT 대형부하·계통연계",
    "power_equipment_supply": "가스터빈·증기터빈·HRSG 공급망",
    "nuclear_build": "미국 원전 구성·발주",
    "semiconductor_investment": "반도체 대미투자",
    "texas_ai_power": "텍사스 AI 전력",
}


def _human_fact(value: str) -> str:
    if value.startswith("encinal_pm_"):
        labels = {
            "encinal_pm_status:kospo:negotiating:reported": "한국남부발전 사업관리자(PM) 참여·인력 파견 협의(매일경제 단독 보도, 공식 선정·파견 전)",
            "encinal_pm_status:kospo:negotiating:official": "한국남부발전 사업관리자 참여·파견 협의 정부/당사자 확인(선정·파견 전)",
            "encinal_pm_status:kospo:appointed:reported": "남부발전 사업관리자 선정 보도(공식 원문 확인 전)",
            "encinal_pm_status:kospo:appointed:official": "남부발전 사업관리자 선정 공식 확인(실제 파견 별도)",
            "encinal_pm_status:kospo:dispatched:reported": "남부발전 실제 파견 보도(공식 원문 확인 전)",
            "encinal_pm_status:kospo:dispatched:official": "남부발전 실제 인력 파견 공식 확인",
            "encinal_pm_host:nextera:reported": "파견 검토 장소: 미국 발전사 넥스트에라에너지 현지 사무실",
            "encinal_pm_role:procurement:reported": "파견 시 발주정보를 국내 업체에 공유하고 납품 가능 기업을 미국 측에 추천하는 역할",
            "encinal_pm_precedent:niles_trumbull:reported": "과거 미국 발전사업 국산 기자재 의무사용: 나일스 2,400만달러·트럼불 3,300만달러(엔시날 신규 수주 아님)",
            "encinal_pm_precedent:niles_trumbull:official": "남부발전 과거 미국 발전사업 국산 기자재 의무사용: 나일스 2,400만달러·트럼불 3,300만달러(트럼불 2023년 당시 실제 수출 4,300만달러; 엔시날과 별개)",
        }
        if value in labels:
            return labels[value]
        if value.startswith("encinal_pm_meeting:"):
            _, period, grade = value.split(":")
            return f"미국 상무부–남부발전 영상회의 {period} 예정" + ("(공식 확인)" if grade=="official" else "(단일 보도·개최 전)")
        if value.startswith("encinal_pm_target:"):
            _, amount, percent, total, grade = value.split(":")
            # Values in million USD, so mixed 억/만 notation remains exact.
            def usd_m(v):
                n=int(v)
                return (f"{n//100:,}억" + (f"{(n%100)*100:,}만" if n%100 else "") + "달러") if n>=100 else f"{n*100:,}만달러"
            return f"한국 기업 수주 목표 {usd_m(amount)} 이상(총사업비 {usd_m(total)}의 {percent}%; " + ("공식 목표" if grade=="official" else "정부 입장 보도") + "·확정 계약액 아님)"
    if value.startswith("samsung_texas_"):
        name, amount = value.split(":", 1)
        if name == "samsung_texas_prior":
            return f"기존 텍사스 투자 계획 {int(amount)*10:,}억달러 이상"
        if name == "samsung_texas_total":
            return f"확대 투자 계획 최대 {int(amount)*10:,}억달러(삼성전자 미국법인 집행; 정부 전략투자와 별개)"
        if name == "samsung_texas_additional":
            return f"추가 투자 약 {int(amount)*10:,}억달러(계획, 실제 집행액 아님)"
        if name == "samsung_texas_new_fabs":
            return f"테일러 신규 공장 {amount}곳 추가 계획"
        if name == "samsung_texas_fab_budget":
            return f"신규 공장 건설에 약 {int(amount)*10:,}억달러 배정"
        if name == "samsung_texas_process":
            return "신규 시설: 2나노미터 이하 로직·고대역폭메모리(HBM) 베이스다이 및 첨단 패키징"
        if name == "samsung_texas_fab1":
            return f"테일러 1공장 가동 중, {amount}년 양산 목표"
        if name == "samsung_texas_fab2":
            return f"테일러 2공장 건설 중, {amount}년 생산 목표"
        if name == "samsung_texas_infrastructure":
            return "나머지 투자금은 기존 미국 사업 기반시설 강화; 오스틴 공정·인프라 개선 중"
    if value.startswith("encinal_detail_"):
        if value.startswith("encinal_detail_participation:"):
            _, kind, stage, grade = value.split(":")
            labels = {
                ("epc", "planned"): "국내 건설사의 설계·조달·시공(EPC) 참여 확대 추진(개별 수주 아님)",
                ("sme_direct", "planned"): "중소 기자재 업체의 미국 발주처 직접 납품 기회 확대 방침(개별 발주 아님)",
                ("doosan_delivery", "phase12_constrained"): "두산에너빌리티: 기존 수주 물량 때문에 2029년 가동 목표 1·2단계 납기 제약",
                ("hdhe_orders", "split"): "HD현대일렉트릭 1단계 변압기: 복수 건 분할 발주(개별 계약액 미공개)",
                ("hdhe_orders", "below_disclosure"): "HD현대일렉트릭: 개별 변압기 계약액이 공시 기준 미달로 비공개라는 보도",
            }
            if kind == "briefing_scheduled":
                label = f"국내 중소 기자재 업체 엔시날 사업 설명회 {stage} 개최 계획(개최 완료 아님)"
            elif kind == "briefing_held":
                label = f"국내 중소 기자재 업체 엔시날 사업 설명회 {stage} 개최"
            else:
                label = labels[(kind, stage)]
            return label + (" · 정부 원문" if grade == "official" else " · 보도 단계/공식 확인 전")
        if value.startswith(("encinal_detail_vendor:", "encinal_detail_vendor_scope:")):
            prefix, company, product, stage, grade = value.split(":")
            who = _ENCINAL_VENDOR_LABELS[company]
            what = _ENCINAL_VENDOR_PRODUCT_LABELS[product]
            evidence = "정부 원문 확인" if grade == "official" else "언론 보도·기업/정부 공식 확인 전"
            if prefix.endswith("_scope"):
                phase = {"phase1":"1단계", "phase34":"3·4단계"}[stage]
                return f"{who} {what}: {phase} 사업 범위({evidence})"
            label = _ENCINAL_VENDOR_STAGE_LABELS[stage]
            tail = "·확정 수주 아님" if stage in {"negotiating", "selected"} else "·개별 금액/물량 별도 확인"
            return f"{who} {what}: {label}({evidence}{tail})"
        if value.startswith("encinal_detail_phase:"):
            _, phase, capacity, start, operation = value.split(":")
            technology = "가스터빈 단독" if phase in {"1", "2"} else "가스복합"
            return f"{phase}단계({technology}) {int(capacity):,}MW · {start}년 착공·{operation}년 상업운전 목표(보도)"
        if value.startswith("encinal_detail_first_use_until:"):
            _, phase, period = value.split(":")
            return f"1차 투자금 집행 일정: {period.replace('-', '년 ')}까지(보도)"
        if value.startswith("encinal_detail_contract_target:"):
            _, contract, period = value.split(":")
            return f"가스터빈 공급·설계/조달/시공(EPC) 계약 {period.replace('-', '년 ')} 체결 목표(보도)"
        detail_labels = {
            "encinal_detail_transformer_order:reported": "국내 변압기 등 일부 기자재 실제 발주 확인 보도(기업명·금액·물량 미공개)",
            "encinal_detail_transformer_order:official": "국내 변압기 등 일부 기자재 실제 발주 정부 원문 확인(기업명·금액·물량 별도 확인)",
            "encinal_detail_additional_supply:negotiating": "추가 기자재 공급은 국내 기업과 협의 중(확정 발주 아님)",
            "encinal_detail_local_candidates:recommended": "정부가 국내 후보 기업을 미국 측에 추천; 기자재·시공 참여 확대 추진",
            "encinal_detail_preparation:reported": "개발 기획 → 착공 준비 단계 진입(실제 착공 전)",
            "encinal_detail_first_use:confirmed_report": "1차 투자금 사용처 재확인: 주기기 생산 순번 예약·예비설계·개발비",
            "encinal_detail_second_use:plan_report": "2차 투자금 사용계획 재확인: 1·2단계 공사비와 3·4단계 장납기 주기기(가스터빈·증기터빈 등) 대금",
            "encinal_detail_second_use_items:hrsg_transformer": "3·4단계 장납기 품목에 배열회수보일러·주변압기도 포함(계획·개별 발주와 구분)",
            "encinal_detail_receiver:planned_ispv": "추가 자금 수취 예정: 사업 투자목적 특수목적법인(I-SPV) 계좌(실제 입금 전)",
            "encinal_detail_slot_land:final_signature": "가스터빈 생산 순번 예약계약·부지 매매계약 최종 서명 단계(서명 완료 아님)",
            "encinal_detail_epc:negotiation": "예비설계 진행·설계/조달/시공(EPC) 계약조건 협의 중",
            "encinal_detail_risk:procurement": "정부 판단: 가스터빈 가격 상승·생산 순번 미확보에 따른 납기 지연 방지 목적",
            "encinal_detail_risk:credit_customer": "정부 판단: 신설 사업법인 신용 보완과 장기 전력 수요처 유치 목적(구매계약 확정 아님)",
            "encinal_detail_monitoring:us_office": "정부·투자공사 정례협의 및 미국 현지 지사 설립으로 집행 점검 계획",
        }
        if value in detail_labels:
            return detail_labels[value]
    if value.startswith("followup_funding:"):
        _, year, scope, tranche, amount, stage = value.split(":", 5)
        labels = {
            "request_reported": "미국 추가 납입 요청 보도", "requested_official": "추가 납입 요청 공식 확인",
            "review_reported": "추가 납입 검토·계획 보도", "approval_reported": "의결 보도·공식 원문 확인 전",
            "approved_official": "의결 공식 확인", "execution_reported": "실제 집행 보도·공식 원문 확인 전",
            "executed_official": "실제 추가 집행 공식 확인", "unconfirmed_reported": "미확정 보도",
            "unconfirmed_official": "정부 미확정 설명",
        }
        project = "텍사스 엔시날 " if scope == "star" else ""
        return f"{year}년 {project}{tranche}차 {amount}억달러 {labels[stage]}"
    if value.startswith("followup_request_date_reported:"):
        return f"미국 요청일 {value.split(':', 1)[1]}(정부 브리핑 보도)"
    if value.startswith("followup_due_date_et_reported:"):
        return f"미국 제시 납입 기한 {value.split(':', 1)[1]}(미 동부시간·정부 브리핑 보도)"
    if value.startswith("nuclear_funding_not_before:"):
        _, year, stage = value.split(":")
        return f"원전 투자 집행 {year}년 이후로 변경" + (" 공식 확인" if stage == "official" else " 보도·공식 원문 확인 전")
    match = re.fullmatch(r"us_trade_surplus_2026_month(9|10|11|12)_100m_usd:(\d+)", value)
    if match:
        return f"2026년 1~{match.group(1)}월 대미 무역흑자 누적 {match.group(2)}억달러(연간 전망과 구분)"
    labels = {
        "official_status:unconfirmed": "정부 공식상태 미확정",
        "official_status:confirmed": "정부 공식확정",
        "nuclear_framework_status:agreed": "한미 원전 프레임워크 합의",
        "nuclear_project_status:individual_projects_pending": "개별 원전 프로젝트 후속 확정 필요",
        "nuclear_framework_binding:nonbinding": "프레임워크 비구속",
        "nuclear_definitive_agreement_status:pending": "최종 계약 후속 협상 필요",
        "nuclear_federal_site_status:planned": "연방정부 부지 배치 예정·개별 부지 미확정",
        "nuclear_initial_ap1000_units:2": "1단계 AP1000 2기",
        "nuclear_settlement_waiver_status:contemplated": "2025 타협협정 일회성 예외 검토",
        "nuclear_korean_ap1000_supply_chain:included": "AP1000 한국 시공·기자재 참여 방향 포함",
        "nuclear_counterparty_confirmation:official": "Westinghouse·Cameco 측 공식 확인",
        "nuclear_upfront_payment_status:conditional": "최대 100억달러 선지급은 조건부 협의 단계",
        "nuclear_upfront_payment_status:executed": "원전 선지급 실제 집행 확인",
        "nuclear_longlead_order_status:ordered": "장주기 품목 구매주문·발주 확인",
        "nuclear_framework_signature_status:signed": "한미 원전 프레임워크 공식 서명 완료",
        "nuclear_financing_status:closed": "원전 사업 금융종결 확인",
        "nuclear_regulatory_status:approved": "원전 사업 건설·복합허가 승인 확인",
        "nuclear_phase1_epc_status:signed": "1단계 AP1000 2기 EPC 계약 체결",
        "nuclear_settlement_waiver_status:executed": "2025 타협협정 일회성 예외 최종 체결",
        "nuclear_federal_site_status:selected": "개별 원전 부지 선정·확정",
        "nuclear_definitive_agreement_status:signed": "Project Power 최종 계약 체결",
        "stake_status:contemplated": "Westinghouse 지분투자 프레임워크 포함·미종결",
        "equity_definitive_agreement_status:pending": "지분 최종계약 미체결",
        "equity_due_diligence_status:pending": "지분투자 실사 필요",
        "equity_regulatory_approval_status:pending": "지분투자 규제승인 필요",
        "equity_definitive_agreement_status:signed": "지분 최종계약 체결",
        "equity_due_diligence_status:completed": "지분투자 실사 완료",
        "equity_regulatory_approval_status:approved": "지분투자 규제승인 완료",
        "equity_closing_status:completed": "지분투자 종결",
        "encinal_status:confirmed_first": "대미투자 1호 공식 확정",
        "alaska_bilateral_status:review_started": "한미 공식상태 검토 착수",
        "alaska_cost_estimate_class:5": "알래스카 LNG 사업비 초기 5등급 추정(정밀 설계 전)",
        "alaska_cost_uncertainty_upper_percent:100": "초기 비용 추정 상방 오차 최대 +100%(확정 증액 아님)",
        "alaska_cost_uncertainty_status:reported": "GaffneyCline 비용 추정 불확실성 보고·실제 공사비 증액 미확정",
        "us_trade_surplus_2026_threshold:actual": "2026년 대미 무역흑자 누적 1,000억달러 실제 초과 확인(전망과 별개)",
        "alaska_fid_after_commercial_review:reported": "현지 주의원 발언 보도: Glenfarne FID 이후 한국 별도 상업성 심사, 아직 투자결정 없음",
        "alaska_tax_relief_request_status:reported": "한국이 알래스카 LNG 재산세 감면을 요청했다는 10월15일 단독보도·미국 승인 아님",
        "alaska_tax_relief_request_status:official_confirmed": "한국 정부 원문에서 재산세 감면 요청 확인·미국 승인 아님",
        "alaska_tax_2033_liability_estimate_usd_m:740": "2033년 연간 재산세 약 1조원 부담 추산·확정 절감액 아님",
        "alaska_tax_law_status:enacted": "알래스카 재산세 감면 법률 성립·실제 시행일 별도 확인",
        "alaska_tax_relief_status:effective": "알래스카 재산세 감면 법적 발효 확인·실제 적용금액 별도 계산",
        "alaska_us_reiteration:2026-10-13": "백악관 10월13일 알래스카 540억달러 투자 주장 재확인·한국 승인과 별개",
        "alaska_taiwan_project_share_reported:30": "대만의 알래스카 LNG 30% 구매 주장 보도·구속력 있는 구매계약 미확인",
        "alaska_taiwan_term_reported_years:20": "미국 발표: 대만 알래스카 LNG 30% 구매 기간 20년·대만 확정 본계약 미확인",
        "alaska_taiwan_us_investment_claim_usd_b:4.4": "미국 발표: 대만 알래스카 LNG 44억달러 투자 주장·대만 확정 및 납입 미확인",
        "alaska_us_permits_reiteration:2026-10-13": "미국 대통령 연방 인허가 확보 재언급·신규 인허가 취득 아님",
        "alaska_us_construction_start_claim:2026-10-13": "미국 대통령 착공 가능 발언·실제 착공 확인 아님",
        "alaska_glenfarne_fid_status:completed": "Glenfarne 공식 Alaska LNG 전체 사업 FID 완료",
        "alaska_phase1_pipeline_fid_status:completed": "Alaska LNG 1단계 내수용 가스관 FID 완료",
        "alaska_phase2_export_fid_status:completed": "Alaska LNG 2단계 LNG 수출기지 FID 완료",
        "alaska_project_financing_status:closed": "Alaska LNG 개발사 공식 사업 금융종결 완료",
        "alaska_physical_construction_status:started": "Alaska LNG 개발사 공식 현장 착공 확인",
        "alaska_taiwan_offtake_status:binding_contract_signed": "대만 알래스카 LNG 구속력 있는 장기구매 본계약 체결 확인",
        "funding_wait:45영업일": "선정 통지 후 최소 45영업일",
        "repayment_horizon:20년": "원리금 회수 기준 20년",
        "ppa_years:20": "전력계약 20년",
    }
    if value in labels:
        return labels[value]
    prefix_labels = {
        "nuclear_total_units:": "원전 전체 ",
        "ap1000_units:": "AP1000 ",
        "apr1400_units:": "APR1400 ",
        "nuclear_framework_usd_b:": "원전 프레임워크 총재원 ",
        "nuclear_construction_cost_usd_b:": "원전 건설비 ",
        "nuclear_contingency_usd_b:": "원전 예비비 ",
        "nuclear_upfront_payment_usd_b:": "원전 선지급 한도 ",
        "nuclear_apr1400_wh_value_per_unit_usd_b:": "APR1400 1기당 Westinghouse 예상 가치 ",
        "stake_percent:": "웨스팅하우스 지분 ",
        "stake_range_percent:": "웨스팅하우스 지분 범위 ",
        "funding_amount_usd:": "첫 자금 집행 ",
        "funding_date:": "자금 집행일 ",
        "package_nuclear_units:": "패키지 원전 ",
        "package_overall_usd_b:": "대미투자 전체/전략 규모 ",
        "encinal_total_gw:": "Encinal 총 ",
        "encinal_total_mw:": "Encinal 총 ",
        "encinal_phase1_gw:": "Encinal 1단계 ",
        "encinal_phase2_gw:": "Encinal 후속 ",
        "encinal_project_usd:": "Encinal 사업비 ",
        "encinal_project_cost_usd_b:": "Encinal 공식 사업비 ",
        "encinal_phase1_year:": "Encinal 1단계 상업운전 ",
        "encinal_full_year:": "Encinal 전체 가동 ",
        "ercot_request_gw:": "ERCOT 요청 ",
        "semiconductor_investment_usd:": "반도체 대미투자 ",
        "alaska_project_cost_usd_b:": "알래스카 LNG 총사업비 ",
        "alaska_korea_investment_usd_b:": "알래스카 LNG 한국 전략투자 ",
        "alaska_reported_amount_usd_b:": "알래스카 LNG 보도수치 ",
        "alaska_us_claim_usd_b:": "백악관 알래스카 LNG 투자 주장 ",
        "alaska_taiwan_us_investment_claim_usd_b:": "미국 발표 대만 투자 주장 ",
        "alaska_mtpa:": "알래스카 LNG ",
        "equipment_contract_usd:": "설비 계약 ",
        "equipment_capacity_gw:": "설비 용량 ",
        "equipment_capacity_mw:": "설비 용량 ",
        "texas_power_gw:": "텍사스 전력 ",
    }
    for prefix, label in prefix_labels.items():
        if value.startswith(prefix):
            raw = value.split(":", 1)[1]
            suffix = ""
            if prefix.endswith("_units:"):
                suffix = "기"
            elif prefix.endswith("_percent:"):
                suffix = "%"
            elif prefix.endswith("_gw:"):
                suffix = "GW"
            elif prefix.endswith("_mw:"):
                suffix = "MW"
            elif prefix.endswith("_mtpa:"):
                suffix = "MTPA"
            elif prefix.endswith("_usd_b:"):
                try:
                    raw = f"{float(raw) * 10:g}억"
                except Exception:
                    pass
                suffix = "달러"
            elif "_usd:" in prefix:
                suffix = "달러"
            return f"{label}{raw}{suffix}"
    supplier_names = {
        "doosan": "두산에너빌리티",
        "hyundaiec": "현대건설",
        "beomhanmecatec": "범한메카텍",
        "bhi": "비에이치아이",
    }
    if value.startswith("nuclear_supplier_award:"):
        raw = value.split(":", 1)[1]
        return f"Project Power/AP1000 공급·발주 확정: {supplier_names.get(raw, raw)}"
    if value.startswith("nuclear_vendor_qualification:"):
        raw = value.split(":", 1)[1]
        return f"Project Power/AP1000 공급사 검증·승인: {supplier_names.get(raw, raw)}"
    if value.startswith("percent:"):
        return value.split(":", 1)[1] + "%"
    if value.startswith("gw:"):
        return value.split(":", 1)[1] + "GW"
    if value.startswith("mw:"):
        return value.split(":", 1)[1] + "MW"
    if value.startswith("mtpa:"):
        return value.split(":", 1)[1] + "MTPA"
    if value.startswith("usd:"):
        return value.split(":", 1)[1] + "달러"
    if value.startswith("stage:"):
        return value.split(":", 1)[1]
    if value == "governance:board":
        return "이사회 참여"
    if value == "governance:voting":
        return "의결권"
    party_names = {
        "party:westinghouse": "Westinghouse",
        "party:khnp": "한국수력원자력",
        "party:kepco": "한국전력",
        "party:doosan": "두산에너빌리티",
        "party:hyundaiec": "현대건설",
        "party:beomhanmecatec": "범한메카텍",
        "party:bhi": "비에이치아이",
        "party:gevernova": "GE Vernova",
        "party:siemens": "Siemens Energy",
        "party:bw": "Babcock & Wilcox",
        "party:baseelectron": "Base Electron",
        "party:applieddigital": "Applied Digital",
        "party:posco": "포스코",
        "party:kogas": "한국가스공사",
        "party:glenfarne": "Glenfarne",
        "party:kumkang": "금강공업",
        "party:ercot": "ERCOT",
    }
    return party_names.get(value, value)


def _event_key(family: str, facts: set[str]) -> str:
    payload = family + "|" + "|".join(sorted(facts))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


def _migration_seed(state: dict) -> None:
    # v2에서 기사 제목의 주변 숫자가 상태로 누적된 오염값을 제거하고,
    # 현재 교차검증된 기준선만 사건 상태로 다시 잡는다.
    buckets = state.setdefault("event_states", {})
    buckets.clear()
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    buckets["nuclear_build"] = {
        "facts": [
            "official_status:unconfirmed",
        ],
        "slots": {
            "nuclear_build|official_status": "official_status:unconfirmed",
        },
        "initialized_at": now,
        "updated_at": now,
        "last_title": "정부 기준선: 대미투자 원전 프로젝트의 기수·노형·부지·사업자는 미확정",
        "last_source": "migration-v4",
        "evidence": [],
    }
    buckets["funding_execution"] = {
        "facts": ["official_status:unconfirmed"],
        "slots": {"funding_execution|official_status": "official_status:unconfirmed"},
        "initialized_at": now,
        "updated_at": now,
        "last_title": "정부 기준선: 송금 규모·시기 미확정",
        "last_source": "migration-v3",
        "evidence": [],
    }

def _migrate_alaska_investment_semantics(state: dict) -> None:
    if int(state.get("alaska_investment_semantics_version") or 0) >= 2:
        return
    bucket = (state.setdefault("event_states", {}).get("alaska_lng") or {})
    facts = [str(x) for x in (bucket.get("facts") or [])]
    slots = {str(k): str(v) for k, v in (bucket.get("slots") or {}).items()}
    evidence = bucket.get("evidence") or []
    evidence_text = _norm(" ".join(str(x.get("title") or "") for x in evidence if isinstance(x, dict)))
    old_fact = slots.get("alaska_lng|alaska_project_usd")
    if old_fact == "alaska_project_usd:540억" and "540억" in evidence_text and any(x in evidence_text for x in ["한국", "korea", "korean"]):
        facts = [x for x in facts if x != old_fact]
        slots.pop("alaska_lng|alaska_project_usd", None)

    # v1에서 54B를 '한국 전략투자 확정액'처럼 저장한 값을 되돌린다.
    old_korea = slots.get("alaska_lng|alaska_korea_investment_usd_b")
    if old_korea == "alaska_korea_investment_usd_b:54":
        facts = [x for x in facts if x != old_korea]
        slots.pop("alaska_lng|alaska_korea_investment_usd_b", None)

    if "540억" in evidence_text or "54 billion" in evidence_text:
        facts.append("alaska_reported_amount_usd_b:54")
        slots["alaska_lng|alaska_reported_amount_usd_b"] = "alaska_reported_amount_usd_b:54"
        bucket["facts"] = sorted(set(facts))
        bucket["slots"] = slots
        bucket["last_source"] = str(bucket.get("last_source") or "") + " · amount-role-unconfirmed"
    state["alaska_investment_semantics_version"] = 2


def _migrate_amount_scope_guard(state: dict) -> None:
    if int(state.get("amount_scope_guard_version") or 0) >= 1:
        return
    buckets = state.setdefault("event_states", {})
    package = buckets.get("energy_package") or {}
    if package:
        package["facts"] = sorted(set(str(x) for x in (package.get("facts") or []) if not str(x).startswith("package_usd:")))
        package["slots"] = {str(k): str(v) for k, v in (package.get("slots") or {}).items() if str(k) != "energy_package|package_usd"}
        package["last_source"] = str(package.get("last_source") or "") + " · amount-scope-corrected"
    alaska = buckets.get("alaska_lng") or {}
    if alaska:
        bad = "alaska_reported_amount_usd_b:200"
        alaska["facts"] = sorted(set(str(x) for x in (alaska.get("facts") or []) if str(x) != bad))
        slots = {str(k): str(v) for k, v in (alaska.get("slots") or {}).items()}
        if slots.get("alaska_lng|alaska_reported_amount_usd_b") == bad:
            slots.pop("alaska_lng|alaska_reported_amount_usd_b", None)
        alaska["slots"] = slots
        alaska["last_source"] = str(alaska.get("last_source") or "") + " · total-vs-alaska-corrected"
    state["amount_scope_guard_version"] = 1


def _migrate_announcement_stage_guard(state: dict) -> None:
    if int(state.get("announcement_stage_guard_version") or 0) >= 1:
        return
    for family, bucket in (state.setdefault("event_states", {}) or {}).items():
        facts = [str(x) for x in (bucket.get("facts") or [])]
        slots = {str(k): str(v) for k, v in (bucket.get("slots") or {}).items()}
        executed = "stage:발표실행" in facts
        pending = "stage:발표예정" in facts
        slots.pop(f"{family}|stage:발표실행", None)
        slots.pop(f"{family}|stage:발표예정", None)
        if executed:
            facts = [x for x in facts if x != "stage:발표예정"]
            slots[f"{family}|stage:announcement"] = "stage:발표실행"
        elif pending:
            slots[f"{family}|stage:announcement"] = "stage:발표예정"
        bucket["facts"] = sorted(set(facts))
        bucket["slots"] = slots
    state["announcement_stage_guard_version"] = 1


def _migrate_joint_fact_sheet_status(state: dict) -> None:
    if int(state.get("joint_fact_sheet_status_version") or 0) >= 1:
        return
    nuclear = (state.setdefault("event_states", {}).get("nuclear_build") or {})
    facts = [str(x) for x in (nuclear.get("facts") or [])]
    slots = {str(k): str(v) for k, v in (nuclear.get("slots") or {}).items()}
    if "nuclear_framework_status:agreed" in facts:
        facts = [x for x in facts if x != "official_status:unconfirmed"]
        slots.pop("nuclear_build|official_status", None)
        facts.append("nuclear_project_status:individual_projects_pending")
        slots["nuclear_build|nuclear_project_status"] = "nuclear_project_status:individual_projects_pending"
        nuclear["facts"] = sorted(set(facts))
        nuclear["slots"] = slots
    state["joint_fact_sheet_status_version"] = 1


def _migrate_westinghouse_framework_equity(state: dict) -> None:
    if int(state.get("westinghouse_framework_equity_version") or 0) >= 1:
        return
    bucket = (state.setdefault("event_states", {}).get("westinghouse_stake") or {})
    if bucket:
        stale = {"stake_percent:10", "stage:의결", "governance:board", "governance:voting"}
        bucket["facts"] = sorted(set(str(x) for x in (bucket.get("facts") or []) if str(x) not in stale))
        bucket["slots"] = {
            str(k): str(v) for k, v in (bucket.get("slots") or {}).items()
            if str(v) not in stale and str(k) not in {
                "westinghouse_stake|stake_percent",
                "westinghouse_stake|stake_equity_percent",
                "westinghouse_stake|stage:의결",
                "westinghouse_stake|governance:board",
                "westinghouse_stake|governance:voting",
            }
        }
        bucket["last_source"] = str(bucket.get("last_source") or "") + " · official-framework-reset"
    state["westinghouse_framework_equity_version"] = 1


def _migrate_project_power_funding_roles(state: dict) -> None:
    if int(state.get("project_power_funding_roles_version") or 0) >= 1:
        return
    bucket = (state.setdefault("event_states", {}).get("nuclear_build") or {})
    if bucket:
        facts = {str(x) for x in (bucket.get("facts") or [])}
        slots = {str(k): str(v) for k, v in (bucket.get("slots") or {}).items()}

        # 과거 파서가 1,200억 총재원과 1,000억 건설비·200억 예비비·100억 선지급을
        # nuclear_framework_usd_b 한 슬롯에 섞을 수 있었으므로 총재원은 120으로 고정하고 역할별로 분리한다.
        facts = {x for x in facts if not x.startswith("nuclear_framework_usd_b:")}
        facts.add("nuclear_framework_usd_b:120")
        slots["nuclear_build|nuclear_framework_usd_b"] = "nuclear_framework_usd_b:120"

        baseline = {
            "nuclear_construction_cost_usd_b:100",
            "nuclear_contingency_usd_b:20",
            "nuclear_upfront_payment_usd_b:10",
            "nuclear_upfront_payment_status:conditional",
        }
        facts |= baseline
        slots["nuclear_build|nuclear_construction_cost_usd_b"] = "nuclear_construction_cost_usd_b:100"
        slots["nuclear_build|nuclear_contingency_usd_b"] = "nuclear_contingency_usd_b:20"
        slots["nuclear_build|nuclear_upfront_payment_usd_b"] = "nuclear_upfront_payment_usd_b:10"
        slots["nuclear_build|nuclear_upfront_payment_status"] = "nuclear_upfront_payment_status:conditional"
        bucket["facts"] = sorted(facts)
        bucket["slots"] = slots
        bucket["last_source"] = str(bucket.get("last_source") or "") + " · project-power-funding-roles"
    state["project_power_funding_roles_version"] = 1


def _migrate_encinal_project_cost_role(state: dict) -> None:
    if int(state.get("encinal_project_cost_role_version") or 0) >= 1:
        return
    bucket = (state.setdefault("event_states", {}).get("encinal") or {})
    if bucket:
        facts = {str(x) for x in (bucket.get("facts") or [])}
        slots = {str(k): str(v) for k, v in (bucket.get("slots") or {}).items()}
        # 첫 송금 24억달러(2.4B)가 Project Star 총사업비로 오염된 과거 상태를
        # 산업통상부 확정 총사업비 223억달러(22.3B)로 교정한다.
        facts = {x for x in facts if not x.startswith("encinal_project_cost_usd_b:")}
        facts.add("encinal_project_cost_usd_b:22.3")
        slots["encinal|encinal_project_cost_usd_b"] = "encinal_project_cost_usd_b:22.3"
        bucket["facts"] = sorted(facts)
        bucket["slots"] = slots
        bucket["last_source"] = str(bucket.get("last_source") or "") + " · project-cost-vs-funding-corrected"
    state["encinal_project_cost_role_version"] = 1


def _migrate_alaska_stale_stages(state: dict) -> None:
    if int(state.get("alaska_stale_stages_guard_version") or 0) >= 1:
        return
    bucket = (state.setdefault("event_states", {}).get("alaska_lng") or {})
    if bucket:
        bucket["facts"] = sorted({
            str(x) for x in (bucket.get("facts") or [])
            if not str(x).startswith("stage:")
        })
        bucket["slots"] = {
            str(k): str(v) for k, v in (bucket.get("slots") or {}).items()
            if not str(k).startswith("alaska_lng|stage:")
        }
        bucket["last_source"] = str(bucket.get("last_source") or "") + " · alaska-stage-provenance-reset"
    state["alaska_stale_stages_guard_version"] = 1


def _migrate_alaska_claim_scope(state: dict) -> None:
    if int(state.get("alaska_us_claim_scope_version") or 0) >= 1:
        return
    bucket = (state.setdefault("event_states", {}).get("alaska_lng") or {})
    if bucket:
        old_facts = {str(x) for x in bucket.get("facts") or []}
        old_claim = "alaska_reported_amount_usd_b:50"
        if old_claim in old_facts:
            bucket["historical_reported_usd_b"] = sorted(set(
                (bucket.get("historical_reported_usd_b") or []) + ["50"]
            ))
        bucket["facts"] = sorted(x for x in old_facts if x != old_claim)
        bucket["slots"] = {
            str(k): str(v) for k, v in (bucket.get("slots") or {}).items()
            if str(v) != old_claim
        }
    state["alaska_us_claim_scope_version"] = 1


def _migrate_archived_funding_notice(state: dict) -> None:
    # Correct only the proven false 2026-11-15 RSS event. Never clear delivery keys
    # or the separately recorded October 1 first-transfer event.
    if int(state.get("archived_funding_notice_guard_version") or 0) >= 1:
        return
    bucket = (state.get("event_states") or {}).get("legacy_funding_official") or {}
    evidence = list(bucket.get("evidence") or [])
    archived = [row for row in evidence if _known_archived_funding_notice(row)]
    if archived and "stage:송금집행" in (bucket.get("facts") or []) and _known_archived_funding_notice({
        "title": bucket.get("last_title"), "source": bucket.get("last_source"),
        "link": archived[0].get("link"), "published": archived[0].get("published"),
    }):
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        bucket["facts"] = sorted(set(bucket.get("facts") or []) - {"stage:송금집행"})
        bucket["slots"] = {k: v for k, v in (bucket.get("slots") or {}).items() if v != "stage:송금집행"}
        bucket["updated_at"] = now
        bucket["archive_correction"] = {
            "original_published": "2026-09-17",
            "official_url": "https://www.korea.kr/news/policyNewsView.do?newsId=148972123",
            "reason": "old government explanation re-indexed by RSS, not a transfer",
            "previous_rss_published": archived[0].get("published"),
        }
        official = state.get("official_status") or {}
        if (
            official.get("title") == "[상태 변화] legacy funding official — 송금집행"
            and str(official.get("updated_at") or "")[:10] == "2026-11-15"
        ):
            # Restore the exact pre-error snapshot from the preceding persisted commit,
            # 4fe107673d0556d53b86061f54bb4b7e941241f8; not a new official assertion.
            state["official_status"] = {
                "status": "official_seen",
                "title": "[상태 변화] 알래스카 LNG — 현지 주의원 발언 보도: Glenfarne FID 이후 한국 별도 상업성 심사, 아직 투자결정 없음 · 알래스카 LNG 보도수치 540억달러",
                "source": "대한민국 정책브리핑",
                "updated_at": now,
                "restored_original_updated_at": "2026-10-14T01:14:00.594660+00:00",
            }
        print("archived_funding_notice_state_corrected=true")
    state["archived_funding_notice_guard_version"] = 1


def _migrate_followup_funding_false_stage(state: dict) -> None:
    if int(state.get("followup_funding_guard_version") or 0) >= 1:
        return
    buckets = state.get("event_states") or {}
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    for family, exact_title in (
        ("legacy_energy_package_media", "정부, 대미투자 1호에 76억달러 추가 송금 검토"),
        ("nuclear_build", "원전 100억 달러 송금, 국내 절차 완료 후"),
    ):
        bucket = buckets.get(family) or {}
        if exact_title not in str(bucket.get("last_title") or ""):
            continue
        if "stage:송금집행" not in (bucket.get("facts") or []):
            continue
        evidence = bucket.get("evidence") or []
        if not evidence or any(any(x in str(r.get("title") or "") for x in ("송금 완료", "송금했다", "납입 완료", "집행했다")) for r in evidence):
            continue
        if family == "nuclear_build" and "nuclear_upfront_payment_status:conditional" not in bucket.get("facts", []):
            continue
        bucket["facts"] = sorted(set(bucket.get("facts") or []) - {"stage:송금집행"})
        bucket["slots"] = {k: v for k, v in (bucket.get("slots") or {}).items() if v != "stage:송금집행"}
        bucket["updated_at"] = now
        bucket["funding_stage_correction"] = "송금 검토/조건부 보도; 실제 집행 아님. 기존 발송 키 보존."
        print(f"false_funding_stage_corrected={family}")
    state["followup_funding_guard_version"] = 1


def _restore_corrupted_first_transfer(state: dict) -> None:
    """Repair only the proven Dec 17 overwrite, not a new transfer event."""
    bucket = (state.get("event_states") or {}).get("funding_execution") or {}
    polluted = {"funding_amount_usd:76억", "funding_date:2026-10-01", "stage:송금예정"}
    if set(bucket.get("facts") or []) != polluted:
        return
    if "추가 투자금 납입 요구" not in str(bucket.get("last_title") or ""):
        return
    # This is the exact earlier first-transfer bucket from the verified
    # 70b1430ab484446e80237fb9dfb6838e53051927 commit. Keep delivery receipts.
    historical = {"facts":["funding_amount_usd:24억","funding_date:2026-10-01","stage:송금집행"],"slots":{"funding_execution|funding_amount_usd":"funding_amount_usd:24억","funding_execution|funding_date":"funding_date:2026-10-01","funding_execution|stage:funding":"stage:송금집행"},"initialized_at":"2026-09-21T13:18:18.976289+00:00","updated_at":"2026-10-01T23:16:02.287139+00:00","last_title":"재정경제부 확인 2026-10-01 정부 첫 대미투자금 24억달러 첫 송금 완료 텍사스 엔시날","last_source":"뉴스1","evidence":[{"source":"뉴스1","title":"재정경제부 확인 2026-10-01 정부 첫 대미투자금 24억달러 첫 송금 완료 텍사스 엔시날","link":"https://www.news1.kr/economy/trend/6307297","published":"2026-10-01T01:56:00+00:00"},{"source":"뉴스1","title":"24억달러 첫 송금…韓 대미투자 1호 텍사스 발전소 자재 발주 본격화 - 뉴스1","link":"https://news.google.com/rss/articles/CBMiVEFVX3lxTE5CdDY2RlBjUkQ0RTg1QjZBcHlkTDB5LXJRdlZZbFdNeHJMUkJJUEwyUkdjUU03ZFpneFVpZnhubnFJeHBMTkZLb0F5OU85SjRUUjE1aNIBWkFVX3lxTE1vcW5pTVl6LXZyNjVJekhROG1Rcm9RWFFPZEpIbmZXb2pTRmhQZnctX1N1RGlwX05wNmsxMFhlZUxURUc2alVvcmdSMkRXek90UjV4eGdyV3dDUQ?oc=5","published":"2026-10-01T21:00:00+00:00"}]}
    state.setdefault("event_states", {})["funding_execution"] = historical
    state["first_transfer_scope_repair_version"] = 1
    print("first_transfer_scope_restored=true")


def _protect_completed_first_transfer(facts: set[str], prior: set[str], evidence_map: dict[str, list[dict]]) -> set[str]:
    if "stage:송금집행" not in prior:
        return set(facts)
    kept = set(facts)
    for fact in facts:
        if fact in prior or not fact.startswith(("funding_amount_usd:", "funding_date:", "stage:송금")):
            continue
        if fact == "stage:송금예정":
            kept.discard(fact)
            continue
        # A direct Korean-government correction explicitly about the first
        # completed transfer may change a historic amount/date, but later
        # negotiation headlines or re-indexed plans may not.
        correction = any(
            _direct_korean_government(row) and _first_transfer_context(row)
            and not _has_later_transfer(row)
            and any(term in _funding_context(row) for term in ("정정", "오기", "잘못 기재"))
            and any(term in _funding_context(row) for term in ("송금 완료", "송금했다", "납입 완료", "납입했다"))
            for row in evidence_map.get(fact, [])
        )
        if not correction:
            kept.discard(fact)
    return kept


def _reconcile_delivery_journal(state: dict) -> None:
    # Receipts are persisted before/after the Telegram POST. A confirmed
    # receipt may repair a missed state commit; an uncertain receipt never
    # becomes a success key or gets automatically retried.
    path = core.DATA / "khs_us_investment_delivery_journal.json"
    if not path.exists():
        return
    journal = json.loads(path.read_text(encoding="utf-8"))
    if journal.get("version") != 1 or not isinstance(journal.get("batches"), dict):
        raise RuntimeError("invalid investment delivery journal; refuse to reset")
    for batch in journal["batches"].values():
        events = batch.get("events") or []
        status = batch.get("status")
        if status in {"in_flight", "uncertain", "partial"}:
            _DELIVERY_HOLDS.update(str(e["family"]) for e in events if e.get("family"))
            continue
        if status != "confirmed":
            continue
        ids = batch.get("message_ids") or []
        if len(ids) != batch.get("chunks") or not ids or any(not isinstance(x, int) or x <= 0 for x in ids):
            raise RuntimeError("invalid confirmed investment delivery receipt")
        for e in events:
            key = str(e.get("key") or "")
            if not key or key in state.setdefault("seen", {}):
                continue
            state["seen"][key] = e["seen_at"]
            if e.get("semantic_key"):
                state.setdefault("semantic_seen", {})[e["semantic_key"]] = e["seen_at"]
            family, snapshot = e.get("family"), e.get("bucket")
            if family and snapshot:
                current = state.setdefault("event_states", {}).get(family) or {}
                if str(snapshot.get("updated_at") or "") >= str(current.get("updated_at") or ""):
                    state["event_states"][family] = snapshot
            print("confirmed_delivery_state_recovered=true")


def _load() -> dict:
    global _SHARED_STATE, _BOOTSTRAP_GUARD
    state = _ORIG_LOAD()
    _reconcile_delivery_journal(state)
    _restore_corrupted_first_transfer(state)
    old_version = int(state.get("event_state_guard_version") or 0)
    _BOOTSTRAP_GUARD = old_version < GUARD_VERSION
    state.setdefault("event_states", {})
    _migrate_alaska_investment_semantics(state)
    _migrate_amount_scope_guard(state)
    _migrate_announcement_stage_guard(state)
    _migrate_joint_fact_sheet_status(state)
    _migrate_westinghouse_framework_equity(state)
    _migrate_project_power_funding_roles(state)
    _migrate_encinal_project_cost_role(state)
    _migrate_alaska_stale_stages(state)
    _migrate_alaska_claim_scope(state)
    _migrate_archived_funding_notice(state)
    _migrate_followup_funding_false_stage(state)
    if _BOOTSTRAP_GUARD:
        state["event_state_guard_version"] = GUARD_VERSION
        state["event_state_guard_started_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
        # 기사/URL 기반 과거 event key와 오염된 원전 기수·노형 상태는 v4에서 재사용하지 않는다.
        state["seen"] = {
            k: v for k, v in (state.get("seen") or {}).items()
            if not str(k).startswith("stateevt_")
        }
        state["semantic_seen"] = {
            k: v for k, v in (state.get("semantic_seen") or {}).items()
            if not str(k).startswith("eventstate_")
        }
        _migration_seed(state)
    _SHARED_STATE = state
    return state

def _bucket(family: str) -> dict:
    assert _SHARED_STATE is not None
    buckets = _SHARED_STATE.setdefault("event_states", {})
    item = buckets.setdefault(
        family,
        {
            "facts": [],
            "slots": {},
            "initialized_at": "",
            "updated_at": "",
            "last_title": "",
            "last_source": "",
            "evidence": [],
        },
    )
    item.setdefault("facts", [])
    item.setdefault("slots", {})
    item.setdefault("initialized_at", "")
    item.setdefault("evidence", [])
    return item

def _suppress_followup_scope_aliases(facts: set[str], prior: set[str]) -> set[str]:
    # The same tranche/amount/stage with a broad label is not a new event
    # once the concrete Project Star scope is established. Do not infer
    # that a different amount, year, tranche, or approval is the same fact.
    kept = set(facts)
    for fact in facts:
        pieces = fact.split(":")
        if len(pieces) != 6 or pieces[0] != "followup_funding" or pieces[2] != "investment":
            continue
        specific = ":".join(pieces[:2] + ["star"] + pieces[3:])
        if specific in facts or specific in prior:
            kept.discard(fact)
            print("followup_scope_alias_suppressed=true")
    return kept


def _apply_state(family: str, evidence_row: dict, facts: set[str], evidence_map: dict[str, list[dict]]) -> set[str]:
    bucket = _bucket(family)
    slots = {str(k): str(v) for k, v in (bucket.get("slots") or {}).items()}
    changed: set[str] = set()
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    if not bucket.get("initialized_at"):
        bucket["initialized_at"] = now

    if family == "funding_followup":
        facts = _suppress_followup_scope_aliases(facts, set(slots.values()) | set(bucket.get("facts") or []))

    if family == "funding_execution":
        facts = _protect_completed_first_transfer(facts, set(slots.values()) | set(bucket.get("facts") or []), evidence_map)

    if family == "encinal_detail":
        facts = _suppress_vendor_lower_stages(facts, set(slots.values()) | set(bucket.get("facts") or []))

    if family == "funding_execution" and "stage:송금집행" in facts:
        stale = slots.pop("funding_execution|official_status", None)
        if stale == "official_status:unconfirmed":
            print("funding_stale_unconfirmed_removed=true")

    for fact in sorted(facts):
        slot = _fact_slot(family, fact)
        if slots.get(slot) == fact:
            continue
        slots[slot] = fact
        changed.add(fact)

    if changed:
        # 이미 저장된 다른 사실을 뒷받침한 과거 공식자료를 이번 변화의 대표 출처로 표시하지 않는다.
        change_evidence_row = _pick_evidence_row(changed, evidence_map, [evidence_row])
        bucket["slots"] = dict(sorted(slots.items()))
        bucket["facts"] = sorted(set(slots.values()))
        bucket["updated_at"] = now
        bucket["last_title"] = str(change_evidence_row.get("title") or "")
        bucket["last_source"] = str(change_evidence_row.get("source") or "")
        refs = []
        seen_refs = set()
        for fact in sorted(changed):
            for row in evidence_map.get(fact, []):
                key = (_source_key(row), str(row.get("link") or ""))
                if key in seen_refs:
                    continue
                seen_refs.add(key)
                refs.append({
                    "source": str(row.get("source") or ""),
                    "title": str(row.get("title") or ""),
                    "link": str(row.get("link") or ""),
                    "published": str(row.get("published") or ""),
                })
                if len(refs) >= 5:
                    break
            if len(refs) >= 5:
                break
        bucket["evidence"] = refs
    return changed

def _source_quality(row: dict) -> int:
    blob = _norm(f"{row.get('source', '')} {row.get('link', '')}")
    top = [
        "reuters", "bloomberg", "연합뉴스", "뉴스1", "뉴시스", "mbc",
        "산업통상", "정책브리핑", "white house", "백악관",
    ]
    solid = [
        "한국경제", "머니투데이", "한겨레", "서울경제", "매일경제",
        "한국일보", "조선비즈", "전자신문", "뉴스핌", "ytn", "동아일보",
    ]
    if any(token in blob for token in top):
        return 2
    if any(token in blob for token in solid):
        return 1
    return 0


def _pick_evidence_row(changed: set[str], evidence_map: dict[str, list[dict]], fallback: list[dict]) -> dict:
    candidates: list[dict] = []
    seen = set()
    for fact in changed:
        for row in evidence_map.get(fact, []):
            key = (str(row.get("link") or ""), str(row.get("title") or ""))
            if key in seen:
                continue
            seen.add(key)
            candidates.append(row)
    if not candidates:
        candidates = list(fallback)
    candidates.sort(
        key=lambda r: (
            1 if _is_official(r) else 0,
            _source_quality(r),
            _published_key(r),
        ),
        reverse=True,
    )
    return candidates[0] if candidates else {}

def _evidence_identity(row: dict) -> str:
    # Preserve scoped body/original-source evidence even if a portal copy
    # arrived first. Independent-source counting still uses _source_key.
    scoped = any(row.get(k) for k in ("_encinal_detail_only", "_encinal_pm_only", "_samsung_texas_only"))
    origin = urllib_parse_host(str(row.get("link") or "")) if scoped else ""
    body = _norm(str(row.get("detail_body") or "")) if scoped else ""
    material = (
        _norm(str(row.get("title") or "")), _source_key(row),
        bool(row.get("_encinal_detail_only")), bool(row.get("_encinal_pm_only")),
        bool(row.get("_samsung_texas_only")), origin, body,
    )
    return hashlib.sha256(repr(material).encode("utf-8")).hexdigest()[:20]


def _collapse_rows(rows: list[dict]) -> list[dict]:
    assert _SHARED_STATE is not None
    now = dt.datetime.now(dt.timezone.utc)

    # URL/기사 단위 중복 제거는 수집 정리에만 사용한다. 알림 판정 key에는 쓰지 않는다.
    unique: dict[str, dict] = {}
    for row in rows:
        evidence_key = _evidence_identity(row)
        unique.setdefault(evidence_key, row)

    groups: dict[str, list[dict]] = {}
    suppressed_unclassified = 0
    for row in unique.values():
        family = _family(row)
        if not family:
            suppressed_unclassified += 1
            continue
        groups.setdefault(family, []).append(row)
        scoped_only = any(row.get(k) for k in ("_encinal_detail_only", "_encinal_pm_only", "_samsung_texas_only"))
        if not scoped_only and family != "nuclear_funding_timing" and _nuclear_funding_timing(row):
            groups.setdefault("nuclear_funding_timing", []).append(row)
        if not scoped_only and family != "funding_followup" and _followup_facts(row):
            groups.setdefault("funding_followup", []).append(row)
        # 복수 프로젝트를 한 제목에 넣은 백악관 브리핑도 Project North 사건축에 반영.
        title = _norm(str(row.get("title") or ""))
        if not scoped_only and family != "alaska_lng" and ("알래스카" in title or "alaska lng" in title):
            groups.setdefault("alaska_lng", []).append(row)

    # v4 전환 첫 실행은 공식 확인 상태만 기준선으로 흡수하고 과거 기사를 재발송하지 않는다.
    if _BOOTSTRAP_GUARD:
        for family, family_rows in groups.items():
            accepted, evidence_map = _accepted_facts_for_group(family, family_rows)
            if not accepted:
                continue
            evidence_row = _pick_evidence_row(accepted, evidence_map, family_rows)
            _apply_state(family, evidence_row, accepted, evidence_map)
        _SHARED_STATE["event_state_guard_baselined_at"] = now.isoformat()
        print(f"event_state_guard_v4_baseline_families={len(groups)}")
        return []

    out: list[dict] = []
    for family, family_rows in sorted(groups.items(), key=lambda item: (item[0] not in {"funding_followup", "nuclear_funding_timing", "encinal_detail", "encinal_pm", "samsung_texas_expansion"}, item[0])):
        if family in _DELIVERY_HOLDS:
            print(f"delivery_reconciliation_required={family}")
            continue
        accepted, evidence_map = _accepted_facts_for_group(family, family_rows)
        if not accepted:
            continue

        evidence_row = _pick_evidence_row(accepted, evidence_map, family_rows)

        # 정부 공식상태가 '미확정'인 동안 AP1000/APR1400 노형별 기수 변경은
        # 언론 2곳만으로 상태 전이시키지 않는다. 정부·발주처 등 공식 근거가
        # 해당 노형별 새 기수를 직접 확인한 경우에만 기존 기준선을 바꾼다.
        if family == "nuclear_build":
            bucket = _bucket(family)
            slots = {str(k): str(v) for k, v in (bucket.get("slots") or {}).items()}
            official_unconfirmed = (
                slots.get("nuclear_build|official_status") == "official_status:unconfirmed"
                or "official_status:unconfirmed" in set(bucket.get("facts") or [])
            )
            if official_unconfirmed:
                filtered = set(accepted)
                for fact in list(filtered):
                    if not fact.startswith(("ap1000_units:", "apr1400_units:")):
                        continue
                    slot = _fact_slot(family, fact)
                    previous = slots.get(slot)
                    if previous and previous != fact:
                        evidence = evidence_map.get(fact, [])
                        if not any(_is_official(row) for row in evidence):
                            filtered.discard(fact)
                            print(
                                "nuclear_model_transition_pending_official=true "
                                f"previous={previous} candidate={fact}"
                            )
                accepted = filtered
                if not accepted:
                    continue
                evidence_row = _pick_evidence_row(accepted, evidence_map, family_rows)

        previous_slots = dict(_bucket(family).get("slots") or {})
        changed = _apply_state(family, evidence_row, accepted, evidence_map)
        if not changed:
            continue
        # 발송 출처도 변경된 사실의 증거만 사용하여 백악관 과거 자료가
        # 이번 매일경제 재산세 요청 보도의 출처인 것처럼 보이지 않게 한다.
        evidence_row = _pick_evidence_row(changed, evidence_map, family_rows)

        current = set(str(x) for x in _bucket(family).get("facts") or [])
        state_key = _event_key(family, current)
        label = _FAMILY_LABELS.get(family, family.replace("_", " "))
        visible = [_human_fact(x) for x in sorted(changed)]

        synthetic = dict(evidence_row)
        synthetic["title"] = (
            f"[상태 변화] {label} — " + " · ".join(visible[:6])
            if visible else f"[신규 사건] {label}"
        )
        synthetic["_state_guard_family"] = family
        synthetic["_state_guard_key"] = state_key
        synthetic["_state_guard_delta"] = sorted(changed)
        # Full machine-readable delta for the formatter; the legacy title
        # remains a short summary. Never truncate the delivered facts to six.
        display = []
        for fact in sorted(changed):
            previous = previous_slots.get(_fact_slot(family, fact))
            support = evidence_map.get(fact) or []
            preferred = _pick_evidence_row({fact}, evidence_map, [evidence_row])
            ordered = [preferred] + list(support)
            sources = []
            used_sources = set()
            for ref in ordered:
                source_key = _source_key(ref)
                if not ref.get("link") or source_key in used_sources:
                    continue
                used_sources.add(source_key)
                sources.append({k: str(ref.get(k) or "") for k in ("source", "link", "published")})
                if len(sources) >= 2:
                    break
            display.append({
                "fact": fact,
                "label": _human_fact(fact),
                "previous": _human_fact(str(previous)) if previous and previous != fact else "",
                "sources": sources,
            })
        synthetic["_state_guard_display"] = display
        synthetic["_state_guard_evidence"] = _bucket(family).get("evidence") or []
        # 기사 제목·URL은 근거일 뿐 상태 key/변화판정에는 포함되지 않는다.
        synthetic["_state_guard_evidence_title"] = str(evidence_row.get("title") or "")
        out.append(synthetic)

        if len(out) >= 5:
            break

    if suppressed_unclassified:
        print(f"event_state_guard_unclassified_suppressed={suppressed_unclassified}")
    print(f"event_state_changes={len(out)}")
    return out

def _self_test() -> int:
    nuclear_rows = [
        {
            "title": "미국 원전 8기 검토…AP1000 6기·APR1400 2기",
            "source": "Reuters",
            "link": "https://example.com/a",
            "published": "2026-09-20T00:00:00+00:00",
        },
        {
            "title": "美 원전 8기 협의, AP1000 6기 APR1400 2기 거론",
            "source": "뉴스1",
            "link": "https://example.com/b",
            "published": "2026-09-20T00:05:00+00:00",
        },
    ]
    accepted, _ = _accepted_facts_for_group("nuclear_build", nuclear_rows)
    if accepted:
        raise RuntimeError(f"unconfirmed nuclear numbers became state: {accepted}")

    official_nuclear_rows = [
        {
            "title": "미국 원전 8기·AP1000 6기·APR1400 2기 공식 확정 발표",
            "source": "산업통상부",
            "link": "https://example.com/official-nuclear",
            "published": "2026-09-20T00:06:00+00:00",
        },
    ]
    accepted, _ = _accepted_facts_for_group("nuclear_build", official_nuclear_rows)
    expected = {"nuclear_total_units:8", "ap1000_units:6", "apr1400_units:2", "official_status:confirmed"}
    if not expected.issubset(accepted):
        raise RuntimeError(f"official nuclear state parsing failed: {accepted}")

    ambiguous_total_rows = [
        {
            "title": "대미투자 AP1000·APR1400 포함 원전 8기 건설 보도",
            "source": "한국경제",
            "link": "https://www.hankyung.com/example",
            "published": "2026-09-20T00:10:00+00:00",
        },
        {
            "title": "미국 AP1000과 APR1400 포함 원전 8기 협의",
            "source": "머니투데이",
            "link": "https://www.mt.co.kr/example",
            "published": "2026-09-20T00:11:00+00:00",
        },
    ]
    accepted, _ = _accepted_facts_for_group("nuclear_build", ambiguous_total_rows)
    if accepted:
        raise RuntimeError(f"ambiguous unconfirmed total became state: {accepted}")

    inconsistent_rows = [
        {
            "title": "미국 원전 8기, AP1000 6기·APR1400 8기 보도",
            "source": "한국경제",
            "link": "https://www.hankyung.com/bad-a",
            "published": "2026-09-20T00:12:00+00:00",
        },
        {
            "title": "원전 8기, AP1000 6기 APR1400 8기라는 보도",
            "source": "뉴스1",
            "link": "https://www.news1.kr/bad-b",
            "published": "2026-09-20T00:13:00+00:00",
        },
    ]
    accepted, _ = _accepted_facts_for_group("nuclear_build", inconsistent_rows)
    if accepted:
        raise RuntimeError(f"inconsistent unconfirmed nuclear numbers became state: {accepted}")

    same_publisher_rows = [
        {
            "title": "APR1400 8기 검토 보도",
            "source": "한국경제",
            "link": "https://www.hankyung.com/article/example",
            "published": "2026-09-20T00:14:00+00:00",
        },
        {
            "title": "APR1400 8기 검토 보도",
            "source": "네이버",
            "link": "https://n.news.naver.com/mnews/article/015/0000000000",
            "published": "2026-09-20T00:15:00+00:00",
        },
    ]
    accepted, _ = _accepted_facts_for_group("nuclear_build", same_publisher_rows)
    if "apr1400_units:8" in accepted:
        raise RuntimeError(f"same publisher was double-counted as independent confirmation: {accepted}")

    official_funding = [{
        "title": "대미투자 3,500억달러 약속…첫 송금 규모·시기는 확정된 바 없습니다",
        "source": "대한민국 정책브리핑",
        "link": "https://example.com/official",
        "published": "2026-09-20T01:00:00+00:00",
    }]
    accepted, _ = _accepted_facts_for_group("funding_execution", official_funding)
    if accepted != {"official_status:unconfirmed"}:
        raise RuntimeError(f"funding background number leaked into state: {accepted}")

    single_article = [{
        "title": "텍사스 AI 전력사업 20년 장기계약 검토",
        "source": "한국경제",
        "link": "https://example.com/one",
        "published": "2026-09-20T02:00:00+00:00",
    }]
    accepted, _ = _accepted_facts_for_group("texas_ai_power", single_article)
    if accepted:
        raise RuntimeError(f"single article became event state: {accepted}")

    ercot = [{
        "title": "ERCOT 데이터센터 계통연계 요청 474GW",
        "source": "ERCOT",
        "link": "https://example.com/ercot",
        "published": "2026-09-20T03:00:00+00:00",
    }]
    accepted, _ = _accepted_facts_for_group("ercot_large_load", ercot)
    if "ercot_request_gw:474" not in accepted or any("474기" in x for x in accepted):
        raise RuntimeError(f"ERCOT unit contamination regression: {accepted}")

    if "540억" not in _korean_usd_tokens("알래스카 LNG에 한국 540억불 투자 발표 가능성"):
        raise RuntimeError("억불 parser regression")
    canonical = _usd_billion_values("알래스카 LNG에 한국 540억불 투자, Reuters $54 billion")
    if canonical != ["54"]:
        raise RuntimeError(f"Alaska investment canonicalization regression: {canonical}")
    reported_rows = [
        {
            "title": "트럼프, 알래스카 LNG 사업에 한국 540억불 투자 발표 가능성",
            "source": "연합뉴스",
            "link": "https://example.com/alaska-report-a",
            "published": "2026-09-30T00:10:00+00:00",
        },
        {
            "title": "Trump set to announce $54 billion Korean investment in Alaska LNG",
            "source": "Reuters",
            "link": "https://example.com/alaska-report-b",
            "published": "2026-09-30T00:11:00+00:00",
        },
    ]
    accepted, _ = _accepted_facts_for_group("alaska_lng", reported_rows)
    if "alaska_reported_amount_usd_b:54" not in accepted:
        raise RuntimeError(f"Alaska reported amount parsing regression: {accepted}")
    if "alaska_korea_investment_usd_b:54" in accepted or "alaska_project_cost_usd_b:54" in accepted:
        raise RuntimeError(f"Alaska 54B was over-classified before official confirmation: {accepted}")

    bad_package_rows = [
        {"title": "백악관, 한국 대미투자 발표에 알래스카 LNG 540억달러·원전 8기 포함 확인", "source": "MBC 뉴스", "link": "https://example.com/package-bad-a", "published": "2026-10-01T00:00:00+00:00"},
        {"title": "한국 대미투자 발표에 알래스카 LNG 540억달러와 원전 8기 포함", "source": "디지털타임스", "link": "https://example.com/package-bad-b", "published": "2026-10-01T00:01:00+00:00"},
    ]
    accepted, _ = _accepted_facts_for_group("energy_package", bad_package_rows)
    if "package_overall_usd_b:54" in accepted or any(x.startswith("package_usd:") for x in accepted):
        raise RuntimeError(f"Alaska 54B leaked into package total: {accepted}")
    if "package_nuclear_units:8" not in accepted:
        raise RuntimeError(f"package nuclear units lost while filtering amount: {accepted}")

    bad_alaska_rows = [
        {"title": "백악관 트럼프, 한국 2000억 달러 대미 투자 곧 공개…알래스카 LNG 포함", "source": "뉴스핌", "link": "https://example.com/alaska-bad-a", "published": "2026-10-01T00:02:00+00:00"},
        {"title": "한국 2000억달러 대미투자 계획 공개, 알래스카 LNG 포함", "source": "연합뉴스", "link": "https://example.com/alaska-bad-b", "published": "2026-10-01T00:03:00+00:00"},
    ]
    accepted, _ = _accepted_facts_for_group("alaska_lng", bad_alaska_rows)
    if any(x.endswith(":200") and x.startswith("alaska_") for x in accepted):
        raise RuntimeError(f"overall 200B leaked into Alaska amount: {accepted}")

    executed_rows = [
        {"title": "백악관 트럼프, 2000억달러 한국 대미투자 발표…에너지사업 집중", "source": "뉴스1", "link": "https://example.com/executed-a", "published": "2026-10-01T01:00:00+00:00"},
        {"title": "트럼프, 2000억달러 한국 대미투자 발표…원전·가스 포함", "source": "한국경제", "link": "https://example.com/executed-b", "published": "2026-10-01T01:01:00+00:00"},
    ]
    accepted, _ = _accepted_facts_for_group("energy_package", executed_rows)
    if "stage:발표실행" not in accepted:
        raise RuntimeError(f"actual Trump announcement was not promoted: {accepted}")

    upcoming_rows = [
        {"title": "트럼프, 2000억달러 한국 대미투자 발표 예정", "source": "뉴스1", "link": "https://example.com/upcoming-a", "published": "2026-10-01T01:02:00+00:00"},
        {"title": "트럼프, 2000억달러 한국 대미투자 발표 가능성", "source": "한국경제", "link": "https://example.com/upcoming-b", "published": "2026-10-01T01:03:00+00:00"},
    ]
    accepted, _ = _accepted_facts_for_group("energy_package", upcoming_rows)
    if "stage:발표실행" in accepted:
        raise RuntimeError(f"upcoming announcement was falsely promoted as executed: {accepted}")

    good_alaska_rows = [
        {"title": "백악관, 한국 대미투자에 알래스카 LNG 540억달러 포함", "source": "MBC 뉴스", "link": "https://example.com/alaska-good-a", "published": "2026-10-01T00:04:00+00:00"},
        {"title": "한국 대미투자에 알래스카 LNG 540억달러 포함", "source": "디지털타임스", "link": "https://example.com/alaska-good-b", "published": "2026-10-01T00:05:00+00:00"},
    ]
    accepted, _ = _accepted_facts_for_group("alaska_lng", good_alaska_rows)
    if "alaska_reported_amount_usd_b:54" not in accepted:
        raise RuntimeError(f"direct Alaska 54B amount not captured: {accepted}")

    kumkang_candidate_rows = [
        {
            "title": "금강공업, 알래스카 LNG API 5L X70 공급 자격 확보",
            "source": "데이터투자",
            "link": "https://example.com/kumkang-a",
            "published": "2026-09-28T03:13:00+00:00",
        },
        {
            "title": "금강공업 알래스카 LNG X70 공급 참여 가능성",
            "source": "뉴스1",
            "link": "https://example.com/kumkang-b",
            "published": "2026-09-28T04:00:00+00:00",
        },
    ]
    accepted, _ = _accepted_facts_for_group("alaska_lng", kumkang_candidate_rows)
    if "party:kumkang" in accepted:
        raise RuntimeError(f"kumkang candidate was promoted without project award: {accepted}")

    split_title = "원전 8기 AP1000 6기 APR1400 2기"
    if _explicit_model_units(_norm(split_title), "ap1000") != {"6"}:
        raise RuntimeError("AP1000 unit adjacency regression")
    if _explicit_model_units(_norm(split_title), "apr1400") != {"2"}:
        raise RuntimeError("APR1400 unit adjacency regression")

    funding_rows = _verified_funding_baseline_rows()
    accepted, _ = _accepted_facts_for_group("funding_execution", funding_rows)
    required_funding = {
        "funding_amount_usd:24억",
        "funding_date:2026-10-01",
        "stage:송금집행",
    }
    if not required_funding.issubset(accepted):
        raise RuntimeError(f"completed first funding baseline failed: {accepted}")
    if "stage:송금예정" in accepted:
        raise RuntimeError(f"completed first funding was misclassified as pending: {accepted}")

    planned_funding_rows = [
        {
            "title": "2026-10-31 첫 송금 21억~24억달러 예정",
            "source": "뉴스1",
            "link": "https://example.com/funding-planned-a",
            "published": "2026-09-30T00:00:00+00:00",
        },
        {
            "title": "첫 투자금 24억달러 이달 말 송금할 계획",
            "source": "한국일보",
            "link": "https://example.com/funding-planned-b",
            "published": "2026-09-30T00:01:00+00:00",
        },
    ]
    accepted, _ = _accepted_facts_for_group("funding_execution", planned_funding_rows)
    if "stage:송금집행" in accepted:
        raise RuntimeError(f"planned funding was falsely promoted as executed: {accepted}")

    official_rows = _official_project_baseline_rows()
    by_family = {}
    for row in official_rows:
        by_family.setdefault(_family(row), []).append(row)

    accepted, _ = _accepted_facts_for_group("encinal", by_family.get("encinal", []))
    required_encinal = {
        "encinal_status:confirmed_first",
        "encinal_project_cost_usd_b:22.3",
        "encinal_total_mw:6472",
        "encinal_phase1_year:2029",
        "encinal_full_year:2032",
    }
    if not required_encinal.issubset(accepted):
        raise RuntimeError(f"official Project Star baseline failed: {accepted}")

    transfer_only_encinal = [{
        "title": "텍사스 엔시날 첫 투자금 24억달러 미국 송금 완료",
        "source": "아주경제",
        "link": "https://example.com/encinal-transfer-only",
        "published": "2026-10-01T05:30:00+00:00",
    }]
    transfer_accepted, _ = _accepted_facts_for_group("encinal", transfer_only_encinal)
    if any(x.startswith("encinal_project_cost_usd_b:") for x in transfer_accepted):
        raise RuntimeError(f"Encinal first transfer contaminated project cost: {transfer_accepted}")

    accepted, _ = _accepted_facts_for_group("nuclear_build", by_family.get("nuclear_build", []))
    required_nuclear = {
        "nuclear_framework_status:agreed",
        "nuclear_total_units:8",
        "ap1000_units:6",
        "apr1400_units:2",
        "nuclear_framework_usd_b:120",
        "nuclear_construction_cost_usd_b:100",
        "nuclear_contingency_usd_b:20",
        "nuclear_upfront_payment_usd_b:10",
        "nuclear_upfront_payment_status:conditional",
        "nuclear_framework_binding:nonbinding",
        "nuclear_definitive_agreement_status:pending",
        "nuclear_federal_site_status:planned",
        "nuclear_initial_ap1000_units:2",
        "nuclear_settlement_waiver_status:contemplated",
        "nuclear_apr1400_wh_value_per_unit_usd_b:2",
        "nuclear_korean_ap1000_supply_chain:included",
        "nuclear_counterparty_confirmation:official",
    }
    if not required_nuclear.issubset(accepted):
        raise RuntimeError(f"official Project Power baseline failed: {accepted}")

    if any(x in accepted for x in {"nuclear_framework_usd_b:100", "nuclear_framework_usd_b:20", "nuclear_framework_usd_b:10"}):
        raise RuntimeError(f"Project Power amount roles collapsed into total framework slot: {accepted}")

    executed_power = [{
        "title": "산업통상부 공식 Project Power 최대 100억달러 선지급 완료 장주기 품목 구매주문 발주 완료",
        "source": "대한민국 정책브리핑",
        "link": "https://example.com/project-power-executed",
        "published": "2026-12-15T00:00:00+00:00",
    }]
    executed_accepted, _ = _accepted_facts_for_group("nuclear_build", executed_power)
    if "nuclear_upfront_payment_status:executed" not in executed_accepted:
        raise RuntimeError(f"Project Power upfront execution parsing failed: {executed_accepted}")
    if "nuclear_longlead_order_status:ordered" not in executed_accepted:
        raise RuntimeError(f"Project Power long-lead PO parsing failed: {executed_accepted}")

    accepted, _ = _accepted_facts_for_group("westinghouse_stake", by_family.get("westinghouse_stake", []))
    required_stake = {
        "stake_range_percent:5~10",
        "stake_status:contemplated",
        "equity_definitive_agreement_status:pending",
        "equity_due_diligence_status:pending",
        "equity_regulatory_approval_status:pending",
    }
    if not required_stake.issubset(accepted):
        raise RuntimeError(f"official Westinghouse equity baseline failed: {accepted}")

    accepted, _ = _accepted_facts_for_group("alaska_lng", by_family.get("alaska_lng", []))
    if "alaska_bilateral_status:review_started" not in accepted:
        raise RuntimeError(f"official Project North baseline failed: {accepted}")

    pending_alaska = [{
        "title": "Project North 알래스카 LNG 착공 예정·Glenfarne FID 이후 한국 투자 검토",
        "source": "대한민국 정책브리핑",
        "link": "https://www.korea.kr/example",
    }]
    accepted_pending, _ = _accepted_facts_for_group("alaska_lng", pending_alaska)
    if "stage:착공" in accepted_pending or "stage:최종투자결정" in accepted_pending:
        raise RuntimeError(f"Alaska future-stage falsely completed: {accepted_pending}")
    reported, _ = _accepted_facts_for_group("alaska_lng", _verified_alaska_fid_report_rows())
    if "alaska_fid_after_commercial_review:reported" not in reported:
        raise RuntimeError(f"verified Alaska report not recorded: {reported}")
    if any(x in reported for x in ["stage:최종투자결정", "stage:착공"]):
        raise RuntimeError(f"Alaska future event was promoted to completion: {reported}")
    rows, errors, ok = _fetch_query_batch(["alaska", "project power", "taiwan"], lambda q: [{"title": q}], max_workers=2)
    if errors or len(rows) != 3 or len(ok) != 3:
        raise RuntimeError(f"parallel RSS batch regression: rows={rows}, errors={errors}")
    us_statement, _ = _accepted_facts_for_group("alaska_lng", _verified_alaska_us_reiteration_rows())
    if not {"alaska_us_claim_usd_b:54", "alaska_us_reiteration:2026-10-13"}.issubset(us_statement):
        raise RuntimeError(f"White House reiteration classification regression: {us_statement}")
    if any(x.startswith("alaska_korea_investment_usd_b:") for x in us_statement):
        raise RuntimeError(f"White House claim falsely became Korean approval: {us_statement}")

    reported_30 = [{
        "title": "Trump Taiwan agrees purchase 30% Alaska LNG pipeline gas",
        "source": "뉴스1",
        "link": "https://www.news1.kr/test",
    }]
    one_source, _ = _accepted_facts_for_group("alaska_lng", reported_30)
    if "alaska_taiwan_project_share_reported:30" in one_source:
        raise RuntimeError("single Taiwan 30% headline incorrectly promoted")
    reported_30.append({
        "title": "Taiwan to purchase 30 percent of Alaska LNG pipeline gas, Trump claims",
        "source": "Reuters",
        "link": "https://www.reuters.com/test",
    })
    two_source, _ = _accepted_facts_for_group("alaska_lng", reported_30)
    if "alaska_taiwan_project_share_reported:30" not in two_source:
        raise RuntimeError("independently corroborated Taiwan 30% claim lost")
    if "alaska_taiwan_offtake_status:binding_contract_signed" in two_source:
        raise RuntimeError("reported Taiwan share became signed offtake")
    generic_30 = [{
        "title": "Taiwan raises US LNG share to 30% of total imports and considers Alaska LNG",
        "source": "Reuters",
        "link": "https://www.reuters.com/generic",
    }]
    generic_facts, _ = _accepted_facts_for_group("alaska_lng", generic_30)
    if "alaska_taiwan_project_share_reported:30" in generic_facts:
        raise RuntimeError("Taiwan US-import share contaminated Alaska project share")
    counterparty = [{
        "title": "CPC Corp Taiwan Alaska LNG binding gas sales and purchase agreement signed",
        "source": "CPC Corp",
        "link": "https://www.cpc.com.tw/official-test",
    }]
    counterparty_accepted, _ = _accepted_facts_for_group("alaska_lng", counterparty)
    if "alaska_taiwan_offtake_status:binding_contract_signed" not in counterparty_accepted:
        raise RuntimeError("Taiwan counterparty signed SPA not accepted")
    counterparty[0]["title"] = "CPC Corp Taiwan Alaska LNG nonbinding letter of intent signed"
    loif, _ = _accepted_facts_for_group("alaska_lng", counterparty)
    if "alaska_taiwan_offtake_status:binding_contract_signed" in loif:
        raise RuntimeError("Taiwan nonbinding LOI became signed SPA")

    alaska_speech_rows = _verified_alaska_taiwan_rally_rows()
    speech_facts, _ = _accepted_facts_for_group("alaska_lng", alaska_speech_rows)
    must_be_claims = {
        "alaska_taiwan_project_share_reported:30",
        "alaska_taiwan_term_reported_years:20",
        "alaska_taiwan_us_investment_claim_usd_b:4.4",
    }
    if not must_be_claims.issubset(speech_facts):
        raise RuntimeError(f"Alaska Taiwan US announcement parsing failed: {speech_facts}")
    if any(x in speech_facts for x in [
        "alaska_taiwan_offtake_status:binding_contract_signed",
        "alaska_korea_investment_usd_b:54", "stage:착공", "stage:최종투자결정",
    ]):
        raise RuntimeError(f"US rally promise incorrectly became binding progress: {speech_facts}")

    planned_start = [{
        "title": "Trump Alaska LNG all federal permits secured, could start tonight",
        "source": "Bloomberg",
        "published": "2026-10-13",
        "link": "https://www.bloomberg.com/example",
    }]
    speech_start, _ = _accepted_facts_for_group("alaska_lng", planned_start)
    if "stage:착공" in speech_start or "alaska_taiwan_offtake_status:binding_contract_signed" in speech_start:
        raise RuntimeError(f"Alaska permissions/speech falsely became actual construction: {speech_start}")

    taiwan_wrong_amount = [
        {"title": "Taiwan Alaska LNG to invest $4.4 billion on pipeline", "source": "Bloomberg", "link": "https://www.bloomberg.com/test"},
        {"title": "Taiwan investing $4.4 billion into Alaska LNG", "source": "Associated Press", "link": "https://apnews.com/test"},
    ]
    claimed, _ = _accepted_facts_for_group("alaska_lng", taiwan_wrong_amount)
    if "alaska_korea_investment_usd_b:4.4" in claimed or "alaska_project_cost_usd_b:4.4" in claimed:
        raise RuntimeError(f"Taiwan 4.4B contaminated Korean capital/project cost: {claimed}")
    developer_pending = [{
        "title": "Alaska LNG approaches FID and could start construction soon",
        "source": "Glenfarne",
        "link": "https://glenfarnegroup.com/test-pending",
    }]
    pending_dev, _ = _accepted_facts_for_group("alaska_lng", developer_pending)
    if any(x.startswith(("alaska_glenfarne_fid_status:", "alaska_physical_construction_status:")) for x in pending_dev):
        raise RuntimeError(f"Alaska developer pending FID falsely promoted: {pending_dev}")
    developer_completed = [{
        "title": "Alaska LNG reached final investment decision and Alaska LNG financing closed and Alaska LNG construction has commenced",
        "source": "Glenfarne",
        "link": "https://glenfarnegroup.com/test-completed",
    }]
    executed_dev, _ = _accepted_facts_for_group("alaska_lng", developer_completed)
    required = {
        "alaska_glenfarne_fid_status:completed",
        "alaska_project_financing_status:closed",
        "alaska_physical_construction_status:started",
    }
    if not required.issubset(executed_dev):
        raise RuntimeError(f"Alaska project true execution events not captured: {executed_dev}")

    stage_rows = [{
        "title": "Alaska LNG phase one pipeline reached final investment decision",
        "source": "Glenfarne",
        "link": "https://glenfarnegroup.com/phase-one-test",
    }]
    phase_one_facts, _ = _accepted_facts_for_group("alaska_lng", stage_rows)
    if "alaska_phase1_pipeline_fid_status:completed" not in phase_one_facts:
        raise RuntimeError(f"Alaska Phase One pipeline FID not recorded: {phase_one_facts}")
    if "alaska_glenfarne_fid_status:completed" in phase_one_facts or "alaska_phase2_export_fid_status:completed" in phase_one_facts:
        raise RuntimeError(f"Alaska Phase One pipeline FID incorrectly became export FID: {phase_one_facts}")
    stage_rows[0]["title"] = "Alaska LNG phase two LNG export terminal reached final investment decision"
    phase_two_facts, _ = _accepted_facts_for_group("alaska_lng", stage_rows)
    if "alaska_phase2_export_fid_status:completed" not in phase_two_facts:
        raise RuntimeError(f"Alaska Phase Two export FID not recorded: {phase_two_facts}")

    # 재산세 언론보도와 정부 확정·법률 성립·실제 시행을 단계별로 독립 검증한다.
    tax_report, _ = _accepted_facts_for_group("alaska_lng", _verified_alaska_tax_report_rows())
    if not {
        "alaska_tax_relief_request_status:reported",
        "alaska_tax_2033_liability_estimate_usd_m:740",
    }.issubset(tax_report):
        raise RuntimeError(f"Alaska tax report omitted: {tax_report}")
    if any(x in tax_report for x in (
        "alaska_tax_relief_request_status:official_confirmed",
        "alaska_tax_law_status:enacted", "alaska_tax_relief_status:effective",
    )):
        raise RuntimeError(f"Alaska tax request promoted into approved relief: {tax_report}")

    official_tax_request = [{
        "title": "산업통상부 공식 한국 정부 알래스카 LNG 재산세 감면 요청 사실 확인",
        "source": "산업통상부",
        "link": "https://www.motir.go.kr/official-test",
    }]
    confirmed_tax_request, _ = _accepted_facts_for_group("alaska_lng", official_tax_request)
    if "alaska_tax_relief_request_status:official_confirmed" not in confirmed_tax_request:
        raise RuntimeError(f"Korean official tax request not recognized: {confirmed_tax_request}")
    if any(x.endswith(":enacted") or x.endswith(":effective") for x in confirmed_tax_request):
        raise RuntimeError(f"Korean tax request became US law: {confirmed_tax_request}")

    house_passed = [{
        "title": "Alaska LNG property tax bill HB 381 passed House, not signed into law",
        "source": "Alaska State Legislature",
        "link": "https://www.akleg.gov/test",
    }]
    house_facts, _ = _accepted_facts_for_group("alaska_lng", house_passed)
    if any(x.startswith(("alaska_tax_law_status:", "alaska_tax_relief_status:")) for x in house_facts):
        raise RuntimeError(f"House-only vote promoted into enacted law: {house_facts}")

    media_enacted = [
        {"title": "Alaska LNG property tax reform enacted", "source": "Reuters", "link": "https://www.reuters.com/test"},
        {"title": "Alaska LNG property tax reform enacted", "source": "Bloomberg", "link": "https://www.bloomberg.com/test"},
    ]
    media_facts, _ = _accepted_facts_for_group("alaska_lng", media_enacted)
    if "alaska_tax_law_status:enacted" in media_facts:
        raise RuntimeError(f"media repetition promoted tax law: {media_facts}")

    primary_enacted = [{
        "title": "Alaska LNG property tax reform enacted and signed into law",
        "source": "Alaska State Legislature",
        "link": "https://www.akleg.gov/test-law",
    }]
    law_facts, _ = _accepted_facts_for_group("alaska_lng", primary_enacted)
    if "alaska_tax_law_status:enacted" not in law_facts or "alaska_tax_relief_status:effective" in law_facts:
        raise RuntimeError(f"legislative passage vs effectiveness regression: {law_facts}")

    primary_effective = [{
        "title": "Alaska LNG property tax exemption took effect",
        "source": "Alaska Department of Revenue",
        "link": "https://revenue.alaska.gov/test-effective",
    }]
    effect_facts, _ = _accepted_facts_for_group("alaska_lng", primary_effective)
    if "alaska_tax_relief_status:effective" not in effect_facts:
        raise RuntimeError(f"actual tax relief effective status missed: {effect_facts}")

    # 단일 사건축의 과거 공식기준이 이번 신규 보도의 대표 출처를 가리지 않아야 한다.
    old_white_house = {"title": "백악관 과거 알래스카 LNG 투자 주장", "source": "White House", "link": "https://www.whitehouse.gov/old"}
    new_tax_report = _verified_alaska_tax_report_rows()[0]
    evidence_by_fact = {
        "alaska_us_claim_usd_b:54": [old_white_house],
        "alaska_tax_relief_request_status:reported": [new_tax_report],
    }
    selected = _pick_evidence_row(
        {"alaska_tax_relief_request_status:reported"},
        evidence_by_fact,
        [old_white_house],
    )
    if selected.get("source") != "매일경제":
        raise RuntimeError(f"stale official story replaced new tax-report evidence: {selected}")

    print("alaska_property_tax_stage_self_test=passed")
    print("alaska_delta_evidence_self_test=passed")
    # 비용 범위는 확정 증액으로 승격되지 않고, 2개 독립 매체에만 반응한다.
    cost_reports = _verified_alaska_cost_warning_rows()
    cost_one, _ = _accepted_facts_for_group("alaska_lng", cost_reports[:1])
    if any(x.startswith("alaska_cost_") for x in cost_one):
        raise RuntimeError(f"single cost article wrongly confirmed: {cost_one}")
    cost_both, _ = _accepted_facts_for_group("alaska_lng", cost_reports)
    required_cost = {
        "alaska_cost_estimate_class:5",
        "alaska_cost_uncertainty_upper_percent:100",
        "alaska_cost_uncertainty_status:reported",
    }
    if not required_cost.issubset(cost_both):
        raise RuntimeError(f"two-source Class 5 risk missed: {cost_both}")
    if any(x.startswith(("alaska_project_cost_usd_b:", "alaska_korea_investment_usd_b:")) for x in cost_both):
        raise RuntimeError(f"cost uncertainty became actual investment: {cost_both}")

    # 1~9월 847억달러는 실적이고 연말 1천억달러는 '확실시' 전망이다.
    trade_reports = _verified_us_trade_surplus_rows()
    trade_one, _ = _accepted_facts_for_group("us_trade_surplus", trade_reports[:1])
    if any(x.startswith("us_trade_surplus_") for x in trade_one):
        raise RuntimeError(f"one trade article got confirmed: {trade_one}")
    trade_both, _ = _accepted_facts_for_group("us_trade_surplus", trade_reports)
    if "us_trade_surplus_2026_month9_100m_usd:847" not in trade_both:
        raise RuntimeError(f"real nine-month surplus missing: {trade_both}")
    if "us_trade_surplus_2026_threshold:actual" in trade_both:
        raise RuntimeError(f"forecast trillion-surplus misread as achieved: {trade_both}")
    actual_rows = [
        {
            "title": "2026년 1~10월 대미 무역흑자 1005억달러 돌파",
            "source": "연합뉴스",
            "link": "https://example.com/future-confirmed-1",
            "published": "2026-11-01",
        },
        {
            "title": "2026년 1~10월 대미 무역흑자 1005억달러 기록",
            "source": "헤럴드경제",
            "link": "https://example.com/future-confirmed-2",
            "published": "2026-11-01",
        },
    ]
    actual_facts, _ = _accepted_facts_for_group("us_trade_surplus", actual_rows)
    if "us_trade_surplus_2026_threshold:actual" not in actual_facts:
        raise RuntimeError(f"confirmed threshold event not detected: {actual_facts}")

    # Re-indexed old government explanation, negation with a particle,
    # positive transfer, migration and failed-query retry regressions.
    archived = {
        "title": "(보도설명) 대미투자 관련, 송금 규모·시기, 1호 사업 발표 등은 확정된 바가 없습니다. - 대한민국 정책브리핑",
        "source": "대한민국 정책브리핑",
        "link": "https://news.google.com/rss/articles/archived",
        "published": "2026-11-15T05:13:24+00:00",
    }
    if _candidate_facts(archived, "legacy_funding_official"):
        raise RuntimeError("re-indexed September 17 explanation became a new event")
    for title in ("대미투자 후속 송금 일정은 확정된 바가 없습니다", "첫 송금 금액은 결정된 바가 없습니다"):
        row = {**archived, "title": title, "link": "https://www.korea.kr/new-explanation"}
        family = _family(row)
        if _candidate_facts(row, family) != {"official_status:unconfirmed"}:
            raise RuntimeError(f"government negation became execution: {title}")
    media_row = {**archived, "title": "첫 송금 규모는 확정된 바가 없습니다", "source": "Reuters", "link": "https://example.com/negation"}
    if "stage:송금집행" in _candidate_facts(media_row, "funding_execution"):
        raise RuntimeError("media negation promoted to execution")
    test_state = {
        "seen": {"sent-key": "old"}, "semantic_seen": {"sent-semantic-key": "old"},
        "official_status": {"status": "official_seen", "title": "[상태 변화] legacy funding official — 송금집행", "updated_at": "2026-11-15T19:54:08+00:00"},
        "event_states": {
            "legacy_funding_official": {
                "facts": ["stage:송금집행"], "slots": {"legacy_funding_official|stage:송금집행": "stage:송금집행"},
                "last_title": archived["title"], "last_source": archived["source"], "evidence": [archived],
            },
            "funding_execution": {"facts": sorted(required_funding)},
        },
    }
    _migrate_archived_funding_notice(test_state)
    if test_state["event_states"]["legacy_funding_official"]["facts"]:
        raise RuntimeError("archived false transfer was not removed")
    if set(test_state["event_states"]["funding_execution"]["facts"]) != required_funding:
        raise RuntimeError("valid first transfer changed")
    if test_state["seen"] != {"sent-key": "old"} or test_state["semantic_seen"] != {"sent-semantic-key": "old"}:
        raise RuntimeError("delivery history was modified")
    if test_state["official_status"]["status"] != "official_seen" or "restored_original_updated_at" not in test_state["official_status"]:
        raise RuntimeError("pre-error official status not restored")
    attempts = {}
    def retry_fetch(query):
        attempts[query] = attempts.get(query, 0) + 1
        if query == "recover" and attempts[query] == 1:
            raise OSError("temporary failure")
        if query == "persist":
            raise OSError("persistent failure")
        return [] if query == "empty" else [{"title": query}]
    retry_rows, retry_errors, retry_ok = _fetch_query_batch(
        ["empty", "recover", "persist"], retry_fetch, max_workers=1, retry_delay=0
    )
    if retry_ok != {"empty", "recover"} or retry_errors != ["persist"] or attempts != {"empty": 1, "recover": 2, "persist": 2}:
        raise RuntimeError("failed-query retry or empty-feed classification regressed")
    try:
        _validate_collection_result("", "partial coverage", False)
    except RuntimeError:
        pass
    else:
        raise RuntimeError("partial no-alert run incorrectly marked successful")
    _validate_collection_result("", "partial coverage", True)
    _validate_collection_result("", "", False)
    # Later capital-call evidence must not overwrite the first transfer,
    # become an execution, borrow a cumulative number, or lose a second topic.
    followup = _verified_followup_report_rows()
    accepted, _ = _accepted_facts_for_group("funding_followup", followup)
    request = "followup_funding:2026:star:2:76:request_reported"
    if request not in accepted or any("executed_official" in x or ":100:" in x for x in accepted):
        raise RuntimeError(f"additional transfer scope/amount regression: {accepted}")
    if _accepted_facts_for_group("funding_followup", followup[:1])[0]:
        raise RuntimeError("single unconfirmed capital-call source promoted")
    mixed = {"title": "정부, 텍사스 가스발전에 76억달러 연내 추가 송금…원전 투자는 내년 이후", "source": "한겨레", "link": "https://example.com/mixed", "published": "2026-12-08"}
    if _family(mixed) != "funding_followup" or "followup_funding:2026:star:2:76:review_reported" not in _followup_facts(mixed):
        raise RuntimeError(f"mixed project capital-call parsing failed: {_followup_facts(mixed)}")
    if _nuclear_funding_timing(mixed) != {"nuclear_funding_not_before:2027:reported"}:
        raise RuntimeError("mixed headline lost nuclear funding timeline")
    approved = {"title": "대미투자 1호 76억달러 2차 송금 의결 완료", "source": "재정경제부", "link": "https://www.korea.kr/test-approval", "published": "2026-12-20"}
    completed = {**approved, "title": "대미투자 1호 76억달러 2차 송금 완료", "link": "https://www.korea.kr/test-payment"}
    if "followup_funding:2026:star:2:76:approved_official" not in _followup_facts(approved):
        raise RuntimeError("approval was not separated from execution")
    if "followup_funding:2026:star:2:76:executed_official" not in _followup_facts(completed):
        raise RuntimeError("official additional transfer completion missed")
    conditional = {**completed, "title": "대미투자 1호 76억달러 추가 송금 완료 예정"}
    if any("executed_official" in x for x in _followup_facts(conditional)):
        raise RuntimeError("future transfer promoted to execution")
    if "stage:송금집행" in _RAW_MATERIAL_FACTS({"title": "원전 100억달러 송금, 국내 절차 완료 후", "source": "뉴스1"}):
        raise RuntimeError("conditional nuclear transfer promoted")
    broad = "followup_funding:2026:investment:2:76:request_reported"
    broad_approval = "followup_funding:2026:investment:2:76:approved_official"
    broad_new_amount = "followup_funding:2026:investment:2:77:request_reported"
    broad_new_tranche = "followup_funding:2026:investment:3:76:request_reported"
    broad_new_year = "followup_funding:2027:investment:2:76:request_reported"
    if _suppress_followup_scope_aliases({broad}, {request}):
        raise RuntimeError("same capital call with a broader project label was not deduplicated")
    if _suppress_followup_scope_aliases({request, broad}, set()) != {request}:
        raise RuntimeError("same-run capital call alias was not deduplicated")
    distinct = {broad_approval, broad_new_amount, broad_new_tranche, broad_new_year}
    if _suppress_followup_scope_aliases(distinct, {request}) != distinct:
        raise RuntimeError("capital call alias guard swallowed an independent new fact")
    # Reproduce the real Dec 17 runtime failure, including the headline
    # without an explicit Project Star name. Neither candidate nor reducer
    # may overwrite the completed October 1 first payment.
    minister = {
        "title": '김정관, 美 76억불 추가 투자금 납입 요구에 "타당성 논의" - 연합뉴스',
        "source": "연합뉴스", "link": "https://example.com/minister",
        "published": "2026-12-15T16:03:02+00:00",
    }
    minister_ytn = {**minister, "source": "YTN", "link": "https://example.com/minister-ytn"}
    minister_facts, _ = _accepted_facts_for_group("funding_followup", [minister, minister_ytn])
    if _family(minister) != "funding_followup" or broad not in minister_facts:
        raise RuntimeError(f"actual later-call headline lost: {minister_facts}")
    if _candidate_facts(minister, "funding_execution"):
        raise RuntimeError("later minister briefing contaminated first payment")
    polluted = {"funding_amount_usd:76억", "funding_date:2026-10-01", "stage:송금예정"}
    if _protect_completed_first_transfer(polluted, required_funding, {}) != {"funding_date:2026-10-01"}:
        raise RuntimeError("historic first payment overwritten by later or stale facts")
    damaged = {
        "seen": {"confirmed": "preserve"}, "semantic_seen": {"confirmed": "preserve"},
        "event_states": {"funding_execution": {"facts": sorted(polluted), "last_title": minister["title"]}},
    }
    _restore_corrupted_first_transfer(damaged)
    if set(damaged["event_states"]["funding_execution"]["facts"]) != required_funding or damaged["seen"] != {"confirmed": "preserve"} or damaged["semantic_seen"] != {"confirmed": "preserve"}:
        raise RuntimeError("first-payment recovery lost delivery history")
    # A final decision is new even when the requested amount is unchanged.
    # A headline that omits the decision/completion verb is ambiguous.
    for title, stage in (
        ("정부, 대미투자 1호 76억달러 추가 송금 결정", "approval_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금하기로 결정", "approval_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금하기로 했다", "approval_reported"),
        ("정부, ‘대미투자 1호’ 사업에 76억 달러 추가 송금하기로 - KBS 뉴스", "approval_reported"),
        ("정부, 대미투자 1호 76억달러 추가 납입하기로 했다고 밝혔다", "approval_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금 결정, 22일 송금 예정", "approval_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금하기로 했다, 오는 12월 22일까지 송금 예정 - 연합뉴스", "approval_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금 완료", "execution_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금 여부 결정 예정", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금 결정 예정", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금 결정할 예정", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금 결정 여부 논의", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금하기로 할 예정", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금하기로 검토", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금하기로 논의", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금하기로 계획", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금 결정하지 않았다", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금 의결 계획", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금하기로 했다면", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금, 22일 송금 예정", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금 결정 예정, 22일 송금 예정", "review_reported"),
        ("정부, 대미투자 1호 76억달러 추가 송금 결정, 22일 송금 예정이나 의결 전", "review_reported"),
        ("정부, 대미투자 1호에 76억달러 추가 송금…총 100억달러 규모", "review_reported"),
    ):
        row = {"title": title, "source": "연합뉴스", "link": "https://example.com/new-stage", "published": "2026-12-18"}
        want = f"followup_funding:2026:star:2:76:{stage}"
        got = _followup_facts(row)
        if want not in got or any(":100:" in x for x in got):
            raise RuntimeError(f"new-stage or cumulative-amount regression: {title}: {got}")
    decision = {
        "title": "정부, 대미투자 1호 76억달러 추가 송금하기로 했다, 22일 송금 예정",
        "source": "머니투데이", "link": "https://example.com/decision-1", "published": "2026-12-18",
    }
    decision_peer = {**decision, "source": "뉴스1", "link": "https://example.com/decision-2"}
    decision_fact = "followup_funding:2026:star:2:76:approval_reported"
    if _accepted_facts_for_group("funding_followup", [decision])[0]:
        raise RuntimeError("single-source decision bypassed evidence threshold")
    if _accepted_facts_for_group("funding_followup", [decision, decision_peer])[0] != {decision_fact}:
        raise RuntimeError("confirmed decision with future execution was missed or promoted to execution")
    decision_official = {**decision, "source": "재정경제부", "link": "https://www.korea.kr/test-decision"}
    if _accepted_facts_for_group("funding_followup", [decision_official])[0] != {"followup_funding:2026:star:2:76:approved_official"}:
        raise RuntimeError("direct official decision lost its approval-only stage")
    detail = _verified_encinal_body_recovery_rows()
    accepted_detail, detail_evidence = _accepted_facts_for_group("encinal_detail", detail)
    required_detail = {
        "encinal_detail_transformer_order:reported",
        "encinal_detail_additional_supply:negotiating",
        "encinal_detail_local_candidates:recommended",
        "encinal_detail_preparation:reported",
        "encinal_detail_first_use:confirmed_report",
        "encinal_detail_first_use_until:1:2027- 1분기",
        "encinal_detail_second_use:plan_report",
        "encinal_detail_second_use_items:hrsg_transformer",
        "encinal_detail_receiver:planned_ispv",
        "encinal_detail_slot_land:final_signature",
        "encinal_detail_epc:negotiation",
        "encinal_detail_phase:1:564:2027:2029",
        "encinal_detail_phase:2:1388:2027:2029",
        "encinal_detail_phase:3:2260:2028:2031",
        "encinal_detail_phase:4:2260:2029:2032",
    }
    if not required_detail.issubset(accepted_detail):
        raise RuntimeError(f"Encinal body evidence missing: {required_detail - accepted_detail}; got {accepted_detail}")
    if _accepted_facts_for_group("encinal_detail", detail[:1])[0]:
        raise RuntimeError("single report bypassed corroboration")
    negative = {**detail[0], "detail_body":"재정경제부 운영위원회, 텍사스 엔시날 Project Star. 변압기 등 국내 기업에 발주 예정이며 아직 발주되지 않았다."}
    if any(x.startswith("encinal_detail_transformer_order:") for x in _encinal_detail_facts(negative)):
        raise RuntimeError("pending procurement promoted to order")
    if _candidate_facts({**detail[0], "_encinal_detail_only": False}, "encinal_detail"):
        raise RuntimeError("unverified RSS title became body evidence")
    parser = _DetailArticleParser()
    parser.feed('<meta property="og:title" content="테스트"><meta property="article:published_time" content="2026-12-18T11:00:00+09:00"><div id="dic_area">본문<br><p>변압기</p></div><div>관련기사</div>')
    if "변압기" not in "".join(parser.body) or "관련기사" in "".join(parser.body) or not parser.published:
        raise RuntimeError("article parser lost body or included unrelated stories")
    sample_stamp = email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))
    sample_feed = "<rss><channel><item><title>대미투자 엔시날 발전소</title><link>https://www.yna.co.kr/view/AKR20261218074151002</link><pubDate>" + sample_stamp + "</pubDate></item><item><title>무관 기사</title></item></channel></rss>"
    parsed_feed = _detail_feed_items(sample_feed, "https://www.yna.co.kr/rss/economy.xml")
    if len(parsed_feed) != 1 or parsed_feed[0]["source"] != "연합뉴스":
        raise RuntimeError("publisher feed relevance/date test failed")
    parser = _PublisherArticleParser()
    parser.feed('<article><p>운영위원회에서 발주 확인</p><script>ignore</script></article><article>무관 기사</article>')
    if "발주 확인" not in "".join(parser.parts) or "무관 기사" in "".join(parser.parts) or "ignore" in "".join(parser.parts):
        raise RuntimeError("publisher article scope test failed")
    try:
        _detail_feed_items("<html>access failed</html>", "https://www.yna.co.kr/rss/economy.xml")
    except RuntimeError:
        pass
    else:
        raise RuntimeError("publisher failure became no-news result")
    flash = {"source":"뉴시스", "link":"https://www.newsis.com/view/NISX20261218_0003914769", "title":"[속보] 정부, 대미투자 1호 프로젝트에 76억弗 추가송금 의결", "rss_description":'[세종=뉴시스] <p><img src="example.jpg"/></p><br />'}
    flash_html = "<html><h1>" + flash["title"] + "</h1></html>"
    if not _verified_title_only_flash(flash, flash_html, "") or _verified_title_only_flash({**flash, "link":"https://www.newsis.com/view/NISX999"}, flash_html, ""):
        raise RuntimeError("verified title-only flash classification failed")
    if _publisher_full_rss_body(flash):
        raise RuntimeError("headline-only flash incorrectly accepted as full body")
    full_rss = {**flash, "rss_description": "본문 " * 160 + "◎공감언론 뉴시스"}
    if not _publisher_full_rss_body(full_rss):
        raise RuntimeError("publisher full RSS article fallback failed")
    # Replay only scoped real article facts; a single firsthand report is
    # preliminary and does not enter the confirmed-contract family.
    recovered = _verified_december_followups()
    pm = recovered[0]
    accepted_pm, _ = _accepted_facts_for_group("encinal_pm", [pm])
    pm_required = {
        "encinal_pm_status:kospo:negotiating:reported",
        "encinal_pm_host:nextera:reported",
        "encinal_pm_role:procurement:reported",
        "encinal_pm_meeting:2026년 12월 말:reported",
        "encinal_pm_target:4460:20:22300:reported",
        "encinal_pm_precedent:niles_trumbull:reported",
    }
    if not pm_required.issubset(accepted_pm):
        raise RuntimeError(f"PM lead missing scoped facts: {pm_required - accepted_pm}; got {accepted_pm}")
    portal_pm = {**pm, "link":"https://n.news.naver.com/mnews/article/009/1"}
    if _evidence_identity(portal_pm) == _evidence_identity(pm) or _source_key(portal_pm) != _source_key(pm):
        raise RuntimeError("original PM evidence lost or repost counted independently")
    vendor_rows = recovered[4:6]
    vendor_accepted, _ = _accepted_facts_for_group("encinal_detail", vendor_rows)
    vendor_required = {
        "encinal_detail_vendor:hdhe:transformer:contract:reported",
        "encinal_detail_vendor_scope:hdhe:transformer:phase1:reported",
        "encinal_detail_vendor:doosan:steam_turbine:negotiating:reported",
        "encinal_detail_vendor_scope:doosan:steam_turbine:phase34:reported",
        "encinal_detail_vendor:gevernova:gas_turbine:ordered:reported",
    }
    if not vendor_required.issubset(vendor_accepted):
        raise RuntimeError(f"named vendor milestone missing: {vendor_required - vendor_accepted}")
    if any(":official" in x or "doosan:steam_turbine:contract:" in x for x in vendor_accepted):
        raise RuntimeError("vendor reporting promoted to confirmed contract")
    participation_required = {
        "encinal_detail_participation:epc:planned:reported",
        "encinal_detail_participation:sme_direct:planned:reported",
        "encinal_detail_participation:briefing_scheduled:2027년 초:reported",
        "encinal_detail_participation:doosan_delivery:phase12_constrained:reported",
        "encinal_detail_participation:hdhe_orders:split:reported",
        "encinal_detail_participation:hdhe_orders:below_disclosure:reported",
    }
    if not participation_required.issubset(vendor_accepted):
        raise RuntimeError(f"Encinal participation facts missing: {participation_required - vendor_accepted}")
    if any(":briefing_held:" in x for x in vendor_accepted):
        raise RuntimeError("planned briefing classified as held")
    foreign = {**vendor_rows[0], "detail_body":"관가에 따르면 별개 사업의 국내 건설사 EPC 참여를 추진한다."}
    if _encinal_participation_facts(foreign, _norm(foreign["detail_body"])):
        raise RuntimeError("unrelated EPC entered Encinal facts")
    if _accepted_facts_for_group("encinal_detail", [{**vendor_rows[0], "link":"https://example.com/repost"}])[0]:
        raise RuntimeError("unverified single-source procurement lead bypassed gate")
    print("encinal_participation_scope_and_missing_details_self_test=passed")
    if "encinal_detail_vendor:hdhe:transformer:selected:reported" in _suppress_vendor_lower_stages(vendor_accepted, set()):
        raise RuntimeError("same vendor selection repeated after contract report")
    if _accepted_facts_for_group("encinal_detail", [{**vendor_rows[1], "link":"https://example.com/repost"}])[0]:
        raise RuntimeError("unverified vendor repost bypassed evidence gate")
    neg = {**vendor_rows[1], "detail_body":"엔시날 발전소. 관가에 따르면 두산에너빌리티 증기터빈 공급계약은 체결되지 않았다."}
    if _encinal_vendor_facts(neg, _norm(neg["detail_body"])):
        raise RuntimeError("negated contract parsed as award")
    print("encinal_named_vendor_and_original_evidence_self_test=passed")
    if _accepted_facts_for_group("encinal_pm",[{**pm,"link":"https://example.com/repost"}])[0]:
        raise RuntimeError("unverified repost bypassed preliminary gate")
    if any(":appointed:" in x or ":dispatched:" in x for x in accepted_pm):
        raise RuntimeError("negotiated PM promoted to completed dispatch")
    official_funding = _candidate_facts(recovered[1],"funding_followup")
    if official_funding != {"followup_funding:2026:star:2:76:approved_official"}:
        raise RuntimeError(f"official approval/transfer distinction failed: {official_funding}")
    if "encinal_detail_transformer_order:official" not in _candidate_facts(recovered[2],"encinal_detail"):
        raise RuntimeError("government original transformer order not detected")
    samsung, _ = _accepted_facts_for_group("samsung_texas_expansion",[recovered[3]])
    required_samsung = {"samsung_texas_prior:37","samsung_texas_total:133","samsung_texas_additional:96","samsung_texas_fab_budget:75","samsung_texas_new_fabs:3","samsung_texas_process:logic_hbm_packaging","samsung_texas_fab1:2027","samsung_texas_fab2:2030","samsung_texas_infrastructure:ongoing_projects"}
    if not required_samsung.issubset(samsung):
        raise RuntimeError(f"Samsung investment facts lost: {required_samsung - samsung}")
    if not _is_white_house_dec18_recap({"title":"America First at Work - President Trump Fortified American Energy Dominance and Revived American Manufacturing with U.S.-Korea Deals"}):
        raise RuntimeError("White House retrospective not isolated")
    print("encinal_pm_and_official_funding_samsung_self_test=passed")
    print("encinal_publisher_title_only_self_test=passed")
    print("encinal_publisher_fallback_self_test=passed")
    print(f"encinal_body_delta_self_test=passed facts={len(accepted_detail)}")
    print("followup_decision_and_execution_schedule_self_test=passed")
    print("first_transfer_scope_recovery_and_decision_stage_self_test=passed")
    print("followup_scope_alias_self_test=passed")
    print("followup_funding_and_nuclear_timing_self_test=passed")
    print("archived_funding_negation_and_migration_self_test=passed")
    print("source_retry_and_incomplete_no_alert_self_test=passed")
    print("us_trade_and_alaska_cost_regression=passed")
    print("state_event_guard_self_test=passed")
    return 0


# December 18 White House release is a retrospective. Its $350B/$200B
# and energy allocations must not become a new Korean approval or payment.
def _is_white_house_dec18_recap(row: dict) -> bool:
    title = _norm(str(row.get("title") or ""))
    link = str(row.get("link") or "")
    return (
        "america-first-at-work-president-trump-fortified-american-energy-dominance-and-revived-american-manufacturing-with-u-s-korea-deals" in link
        or ("america first at work" in title and "energy dominance" in title and "korea" in title)
    )


def _is_kospo_original(row: dict) -> bool:
    return urllib_parse_host(str(row.get("link") or "")) in {"kospo.co.kr", "www.kospo.co.kr"} and "남부발전" in str(row.get("source") or "")


def _is_samsung_original(row: dict) -> bool:
    return urllib_parse_host(str(row.get("link") or "")) in {"semiconductor.samsung.com", "news.samsung.com", "samsung.com", "www.samsung.com"} and "삼성" in str(row.get("source") or "")


def _is_pm_firsthand_report(row: dict) -> bool:
    # The original publisher body, an attributed government official, and
    # a named project/actor are required. No syndication/keyword-only promotion.
    body = _norm(str(row.get("detail_body") or ""))
    return (
        urllib_parse_host(str(row.get("link") or "")) in {"mk.co.kr", "www.mk.co.kr", "m.mk.co.kr"}
        and _source_key(row) == "매일경제"
        and bool(row.get("_encinal_pm_only"))
        and ("엔시날" in body or "encinal" in body)
        and "남부발전" in body and "정부 관계자" in body
        and ("프로젝트매니저" in body or "프로젝트 매니저" in body or "사업관리자" in body or "(pm)" in body)
    )


def _encinal_pm_facts(row: dict) -> set[str]:
    if not row.get("_encinal_pm_only"):
        return set()
    body = _norm(str(row.get("detail_body") or ""))
    if not ("엔시날" in body or "encinal" in body or "project star" in body) or "남부발전" not in body:
        return set()
    if not any(x in body for x in ("대미투자", "대미 전략투자", "전략투자", "전략적 투자", "project star")):
        return set()
    grade = "official" if _direct_korean_government(row) or _is_kospo_original(row) else "reported"
    facts = set()
    clauses = re.split(r"(?<=[다요])\.\s*|[;\n]", body)
    for clause in clauses:
        if "남부발전" in clause and any(x in clause for x in ("파견", "사업관리자", "프로젝트매니저", "프로젝트 매니저", "(pm)")):
            neg = any(x in clause for x in ("철회", "중단", "파견하지", "선정되지", "사실이 아니", "미확정"))
            plan = any(x in clause for x in ("추진", "협의", "검토", "예정", "방안", "가능성", "목표"))
            if not neg:
                if plan:
                    facts.add("encinal_pm_status:kospo:negotiating:" + grade)
                elif any(x in clause for x in ("파견 완료", "파견했다", "파견됐다", "파견을 마쳤")):
                    facts.add("encinal_pm_status:kospo:dispatched:" + grade)
                elif any(x in clause for x in ("선정했다", "선정됐다", "선정 완료", "지정했다", "지정됐다")):
                    facts.add("encinal_pm_status:kospo:appointed:" + grade)
        if "남부발전" in clause and "넥스트에라에너지" in clause and "사무실" in clause and "파견" in clause and grade=="reported":
            facts.add("encinal_pm_host:nextera:reported")
        if "파견" in clause and ("발주" in clause and "공유" in clause and "추천" in clause) and grade=="reported":
            facts.add("encinal_pm_role:procurement:reported")
        if "상무부" in clause and "남부발전" in clause and any(x in clause for x in ("영상회의", "화상회의")) and any(x in clause for x in ("예정", "논의하게 될", "이르면")):
            stamp = str(row.get("published") or "")
            try:
                when = dt.datetime.fromisoformat(stamp.replace("Z","+00:00"))
                when = when.astimezone(dt.timezone(dt.timedelta(hours=9)))
                period = f"{when.year}년 {when.month}월 말"
            except (ValueError, TypeError):
                period = ""
            if period and any(x in clause for x in ("이달 말", "월말", f"{when.month}월 말")):
                facts.add("encinal_pm_meeting:" + period + ":" + grade)
        # Only accept amount/percentage/denominator in the same target clause.
        compact = clause.replace(",", "")
        target = re.search(r"(\d+)\s*억\s*(\d+)\s*만\s*(?:달러|불)", compact)
        percent = re.search(r"(\d+(?:\.\d+)?)\s*%", compact)
        total = re.search(r"(?:사업비|사업 규모)\s*[\(（]?\s*(\d+)\s*억\s*(?:달러|불)", compact)
        if target and percent and total and ("수주" in clause or "일감" in clause) and ("목표" in clause or "최소" in clause or "이상" in clause) and any(x in clause for x in ("한국 기업", "국내 기업", "국내기업")):
            # Million USD; validate explicit percentage rather than inferring it.
            amount = int(target.group(1))*100 + int(target.group(2))/100
            denom = int(total.group(1))*100
            if amount.is_integer() and abs(amount/denom*100-float(percent.group(1))) < 0.05:
                facts.add(f"encinal_pm_target:{int(amount)}:{percent.group(1)}:{denom}:{grade}")
    if all(x in body for x in ("나일스","트럼","2400만","3300만")) and grade=="reported":
        facts.add("encinal_pm_precedent:niles_trumbull:reported")
    return facts


def _samsung_texas_facts(row: dict) -> set[str]:
    if not row.get("_samsung_texas_only"):
        return set()
    body = _norm(str(row.get("detail_body") or ""))
    if not all(x in body for x in ("texas", "samsung", "investment", "taylor")):
        return set()
    if not _is_samsung_original(row):
        return set()
    facts = set()
    prior = re.search(r"more than (?:us)?\$\s*(\d+)\s*billion", body)
    total = re.search(r"(?:up to|as much as) (?:us)?\$\s*(\d+)\s*billion", body)
    fabs = re.search(r"(?:approximately|about) (?:us)?\$\s*(\d+)\s*billion[^.]{0,160}?(three|\d+) additional fabrication facilities", body)
    if prior:
        facts.add("samsung_texas_prior:" + prior.group(1))
    if total:
        facts.add("samsung_texas_total:" + total.group(1))
    # Difference from the old baseline is an approximate increment, not
    # a separate government investment or independent expenditure.
    if prior and total and int(total.group(1)) > int(prior.group(1)):
        facts.add("samsung_texas_additional:" + str(int(total.group(1))-int(prior.group(1))))
    if fabs:
        facts.add("samsung_texas_fab_budget:" + fabs.group(1))
        facts.add("samsung_texas_new_fabs:" + ("3" if fabs.group(2)=="three" else fabs.group(2)))
    if all(x in body for x in ("2-nanometer", "base dies", "advanced packaging")):
        facts.add("samsung_texas_process:logic_hbm_packaging")
    first = re.search(r"first fab[^.]{0,180}?mass production targeted for (20\d{2})", body)
    second = re.search(r"second fab[^.]{0,180}?production targeted to begin in (20\d{2})", body)
    if first and "in operation" in first.group(0):
        facts.add("samsung_texas_fab1:" + first.group(1))
    if second and "under construction" in second.group(0):
        facts.add("samsung_texas_fab2:" + second.group(1))
    if "remaining funds" in body and "infrastructure" in body and "austin" in body:
        facts.add("samsung_texas_infrastructure:ongoing_projects")
    return facts


def _verified_december_followups() -> list[dict]:
    # Bounded recovery of directly read, original publications.
    # Body strings are factual paraphrases, not synthetic fresh articles.
    return [
        {
            "_encinal_pm_only":True, "source":"매일경제",
            "title":"[단독] 대미투자 1호에 남부발전 직원보내 일감 챙긴다",
            "link":"https://www.mk.co.kr/news/business/12243745",
            "published":"2026-12-27T17:19:23+09:00",
            "detail_body":"대미 전략투자 1호 텍사스 엔시날. 산업통상부는 남부발전의 한국 측 프로젝트매니저(PM) 참여와 인력 파견을 협의 중. 남부발전 직원을 넥스트에라에너지 현지 사무실에 파견하는 방안. 정부 관계자에 따르면 이르면 이달 말 미국 상무부와 남부발전 영상회의를 열어 논의하게 될 예정. 파견 시 기자재 발주 정보 국내 업체 공유 및 한국 기업 추천 역할. 과거 나일스·트럼불 국산 기자재 2400만달러·3300만달러. 정부는 최소한 전체 사업비(223억달러)의 20%인 44억6000만달러 이상을 한국 기업이 수주해야 한다는 입장.",
        },
        {
            "source":"산업통상부",
            "title":"제9차 한미전략투자 운영위원회 개최, 텍사스 가스복합화력발전 프로젝트 2차 투자금 76억불 집행 의결",
            "summary":"대미투자 1호 텍사스 엔시날 76억불 추가 송금 의결",
            "link":"https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/172559/view",
            "published":"2026-12-18",
        },
        {
            "_encinal_detail_only":True, "source":"산업통상부",
            "title":"제9차 한미전략투자 운영위원회 Project Star 사업 진행상황",
            "link":"https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/172559/view",
            "published":"2026-12-18",
            "detail_body":"산업통상부 재정경제부 제9차 운영위원회 텍사스 엔시날 Project Star. 변압기 등 일부 기자재는 이미 국내기업에 발주된 상황. 1·2단계 공사비와 3·4단계 가스터빈·증기터빈·배열회수보일러·주변압기 등 장납기 주기기 대금. 1단계(564MW)와 2단계(1388MW)는 2027년 착공해 2029년 상업운전 목표. 3단계(2260MW)와 4단계(2260MW)는 각각 2028년과 2029년 착공해 2031년과 2032년 상업운전 목표.",
        },
        {
            "_samsung_texas_only":True, "source":"삼성전자",
            "title":"Samsung Electronics to Expand Advanced Semiconductor Manufacturing Investment in Texas to US$133 Billion",
            "link":"https://semiconductor.samsung.com/sas/local-news/samsung-electronics-to-expand-advanced-semiconductor-manufacturing-investment-in-texas-to-us133-billion/",
            "published":"2026-12-16",
            # The release date is confirmed by the Dec 16 company announcement
            # reported by Yonhap. Do not rely on an invented precise hour.
            "detail_body":"Samsung Texas Taylor investment: more than US$37 billion before expansion, now up to US$133 billion. Approximately US$75 billion will fund three additional fabrication facilities in Taylor. 2-nanometer and below logic, base dies and advanced packaging. First fab in operation, with mass production targeted for 2027. Second fab is under construction, with production targeted to begin in 2030. Remaining funds strengthen infrastructure for ongoing projects, including Austin upgrades.",
        },
        {
            "_encinal_detail_only":True, "source":"매일경제",
            "title":"[단독] HD 변압기·두산 터빈…텍사스서 일감 챙긴다",
            "link":"https://www.mk.co.kr/news/business/12243736",
            "published":"2026-12-27T17:17:00+09:00",
            "detail_body":"관가에 따르면 대미 전략투자 1호 엔시날 발전소에 HD현대일렉트릭 등 국내 기업이 변압기를 공급하기로 했다. 두산에너빌리티는 3·4단계 증기터빈 공급 막판 협상이 진행 중이다. GE버노바에는 가스터빈을 주문한 것으로 전해졌다. 두산에너빌리티는 기존 수주 물량이 쌓여 있어 2029년 가동 목표인 1·2단계에는 납기를 맞추기 어렵다. 산업부는 국내 건설사의 EPC 참여를 추진한다. 중소 기자재 업체가 미국 발주처에 직접 납품할 기회를 넓힐 방침이다. 2027년 초 국내 중소 기자재 업체 대상 엔시날 발전소 사업 설명회를 열기로 했다.",
        },
        {
            "_encinal_detail_only":True, "source":"이투데이",
            "title":"대미투자 1호 사업 일감 가시화…HD현대일렉트릭, 美 변압기 수주",
            "link":"https://www.etoday.co.kr/news/view/2665529",
            "published":"2026-12-27T18:03:00+09:00",
            "detail_body":"대미 전략투자 1호 텍사스 엔시날 발전소. 관가와 업계에 따르면 HD현대일렉트릭은 1단계 사업 변압기 공급계약 일부를 체결했다. 여러 건으로 분할 발주됐으며 개별 계약 규모는 공시 기준에 미치지 않아 공개되지 않았다. 두산에너빌리티는 3·4단계 증기터빈 공급 방안이 논의 중이다.",
        },
    ]


# Body evidence has its own event axis. Funding approval can already be sent
# while new procurement facts still need to be delivered.
# Vendor and product are independent from the government-level anonymous
# order. A reported milestone is never a confirmed contract.
_ENCINAL_VENDOR_NAMES = {
    "hdhe": ("hd현대일렉트릭", "현대일렉트릭"),
    "doosan": ("두산에너빌리티",),
    "gevernova": ("ge버노바", "ge 버노바", "ge vernova"),
    "hyosung": ("효성중공업",),
    "ls": ("ls일렉트릭", "ls electric"),
    "bhi": ("비에이치아이",),
    "snt": ("snt에너지",),
}
_ENCINAL_VENDOR_LABELS = {
    "hdhe": "HD현대일렉트릭", "doosan": "두산에너빌리티", "gevernova": "GE버노바",
    "hyosung": "효성중공업", "ls": "LS ELECTRIC", "bhi": "비에이치아이", "snt": "SNT에너지",
}
_ENCINAL_VENDOR_PRODUCTS = {
    "transformer": ("변압기",), "steam_turbine": ("증기터빈", "스팀터빈", "증기 터빈"),
    "gas_turbine": ("가스터빈", "가스 터빈"), "hrsg": ("배열회수보일러", "hrsg"),
    "breaker": ("차단기",), "switchgear": ("개폐기",),
}
_ENCINAL_VENDOR_PRODUCT_LABELS = {
    "transformer": "변압기", "steam_turbine": "증기터빈", "gas_turbine": "가스터빈",
    "hrsg": "배열회수보일러", "breaker": "차단기", "switchgear": "개폐기",
}
_ENCINAL_VENDOR_STAGE_LABELS = {
    "selected": "공급 참여 구체화", "negotiating": "공급 협상·논의", "contract": "공급계약 체결",
    "ordered": "발주", "delivered": "납품", "cancelled": "계약 해지·취소",
}


def _encinal_vendor_facts(row: dict, body: str) -> set[str]:
    if not ("엔시날" in body or "encinal" in body or "project star" in body):
        return set()
    grade = "official" if _direct_korean_government(row) else "reported"
    # Split sentences, then named-actor segments. Do not pair a supplier
    # with another supplier's equipment or a separate project's contract.
    aliases = {alias: key for key, names in _ENCINAL_VENDOR_NAMES.items() for alias in names}
    actor_re = re.compile("|".join(re.escape(x) for x in sorted(aliases, key=len, reverse=True)))
    facts = set()
    for clause in re.split(r"(?<=[다요])\.\s*|[;\n]", body):
        if any(x in clause for x in ("다른 발전소", "다른 사업", "별개 프로젝트", "별도 프로젝트", "과거 수주", "기존 수주 물량")):
            continue
        matches = list(actor_re.finditer(clause))
        for i, match in enumerate(matches):
            key = aliases[match.group()]
            segment = clause[match.end():matches[i+1].start() if i+1 < len(matches) else len(clause)]
            products = [p for p, terms in _ENCINAL_VENDOR_PRODUCTS.items() if any(x in segment for x in terms)]
            if len(products) != 1:
                continue
            product = products[0]
            if any(x in segment for x in ("계약하지", "체결하지", "체결되지", "발주되지", "공급하지", "확정되지", "사실무근", "부인", "미체결", "미발주", "미확정", "수주 여부", "계약 여부", "파악하기 어려운")):
                continue
            tentative = any(x in segment for x in ("협상", "논의", "협의", "조율", "검토", "가능성", "전망", "예정", "계획", "목표"))
            stage = ""
            if re.search(r"계약.{0,12}(?:해지했다|해지됐|취소됐다|취소했)", segment) and not tentative:
                stage = "cancelled"
            elif re.search(r"(?:납품|인도).{0,8}(?:완료|했다|됐다)", segment) and not tentative:
                stage = "delivered"
            elif re.search(r"(?:공급)?계약.{0,15}(?:체결했다|체결했|체결됐|체결되었|체결한|체결 완료|일부 체결)", segment) and not tentative:
                stage = "contract"
            elif re.search(r"(?:발주|주문).{0,8}(?:했다|됐|완료|한 것으로)", segment) and not tentative:
                stage = "ordered"
            elif any(x in segment for x in ("협상", "논의", "협의", "조율")):
                stage = "negotiating"
            elif "공급하기로" in segment and not tentative:
                stage = "selected"
            if not stage:
                continue
            facts.add(f"encinal_detail_vendor:{key}:{product}:{stage}:{grade}")
            if re.search(r"(?<!\d)3\s*[·,~\-]\s*4\s*단계", segment):
                facts.add(f"encinal_detail_vendor_scope:{key}:{product}:phase34:{grade}")
            elif re.search(r"(?<!\d)1\s*단계", segment) and not re.search(r"1\s*[·,~\-]\s*2\s*단계", segment):
                facts.add(f"encinal_detail_vendor_scope:{key}:{product}:phase1:{grade}")
    # In a consecutive sentence the contract scope may be explicit, without
    # repeating the supplier name. Only attach to a single named contract.
    contracts = [x for x in facts if x.startswith("encinal_detail_vendor:") and ":contract:" in x]
    if len(contracts) == 1 and re.search(r"(?:성사된 계약|해당 계약|체결된 계약)은\s*1\s*단계 사업 물량", body):
        _, key, product, _, _ = contracts[0].split(":")
        facts.add(f"encinal_detail_vendor_scope:{key}:{product}:phase1:{grade}")
    return facts


def _is_encinal_vendor_original_report(row: dict) -> bool:
    host = urllib_parse_host(str(row.get("link") or ""))
    source = _source_key(row)
    body = _norm(str(row.get("detail_body") or ""))
    original = (
        (source == "매일경제" and host in {"mk.co.kr", "www.mk.co.kr", "m.mk.co.kr"})
        or (source == "이투데이" and host in {"etoday.co.kr", "www.etoday.co.kr", "m.etoday.co.kr"})
    )
    return original and bool(row.get("_encinal_detail_only")) and any(
        x in body for x in ("관가", "정부 관계자", "업계에 따르면", "업계 관계자")
    )


def _suppress_vendor_lower_stages(facts: set[str], previous: set[str]) -> set[str]:
    # A replay of an earlier selection or negotiation is not another award.
    # A new official confirmation, delivery, or cancellation is independent.
    rank = {"negotiating": 0, "selected": 1, "ordered": 2, "contract": 3, "delivered": 4}
    result = set(facts)
    for fact in facts:
        if not fact.startswith("encinal_detail_vendor:"):
            continue
        parts = fact.split(":")
        if parts[3] not in rank:
            continue
        for other in facts | previous:
            if not other.startswith("encinal_detail_vendor:"):
                continue
            op = other.split(":")
            if parts[1:3] == op[1:3] and parts[4] == op[4] and rank.get(op[3], -1) > rank[parts[3]]:
                result.discard(fact)
                break
    return result


# Procurement-access milestones are distinct from an awarded EPC or
# component contract. Scope and evidence are mandatory.
def _encinal_participation_facts(row: dict, body: str) -> set[str]:
    if not ("엔시날" in body or "encinal" in body or "project star" in body):
        return set()
    year = _publication_year(row)
    if year is None:
        return set()
    grade = "official" if _direct_korean_government(row) else "reported"
    text = body.replace("내년", f"{year+1}년")
    facts = set()
    clauses = re.split(r"(?<=[다요])\.\s*|[;\n]", text)
    for clause in clauses:
        if any(x in clause for x in ("다른 프로젝트", "별개 사업", "다른 발전소", "사실무근", "추진하지", "추진하지 않", "개최하지", "열지 않", "참여하지 않", "납품하지 않")):
            continue
        domestic = any(x in clause for x in ("국내 건설사", "한국 건설사", "국내건설사", "우리 건설사"))
        epc = "epc" in clause or all(x in clause for x in ("설계", "조달", "시공"))
        if domestic and epc and any(x in clause for x in ("참여", "수주")):
            if any(x in clause for x in ("추진", "지원", "확대", "협의", "검토", "방침")):
                facts.add(f"encinal_detail_participation:epc:planned:{grade}")
        sme = any(x in clause for x in ("중소 기자재", "중소기자재", "중소기업", "중소 업체"))
        if sme and "직접" in clause and ("납품" in clause or "공급" in clause) and ("미국" in clause or "발주처" in clause) and any(x in clause for x in ("기회", "확대", "방침", "추진", "지원", "넓힐")):
            facts.add(f"encinal_detail_participation:sme_direct:planned:{grade}")
        # The original report says early 2027, not a particular date.
        # A later actual meeting date can be independently announced.
        if ("설명회" in clause or "사업설명회" in clause) and sme:
            stamp = re.search(r"(20\d{2})년\s*(초|상반기|[1-9]\d?월(?:\s*[1-9]\d?일)?)", clause)
            if stamp:
                when = stamp.group(1) + "년 " + stamp.group(2)
                if any(x in clause for x in ("개최했다", "개최됐다", "열었다", "마쳤다")) and not any(x in clause for x in ("예정", "계획", "열기로")):
                    facts.add(f"encinal_detail_participation:briefing_held:{when}:{grade}")
                elif any(x in clause for x in ("열기로", "개최 예정", "개최할", "개최하기로", "열 계획", "개최한다", "개최 계획")):
                    facts.add(f"encinal_detail_participation:briefing_scheduled:{when}:{grade}")
        if ("두산에너빌리티" in clause and "2029년" in clause and re.search(r"1\s*[·,~\-]\s*2\s*단계", clause)
            and "납기" in clause and any(x in clause for x in ("맞추기 어렵", "부족", "제약", "불가능"))
            and any(x in clause for x in ("기존 수주", "수주 물량", "수주잔고", "기존 물량"))):
            facts.add(f"encinal_detail_participation:doosan_delivery:phase12_constrained:{grade}")
    # A contract reference may be followed by separate detail sentences.
    # Tie these details only to one identified HD transformer contract.
    vendor = _encinal_vendor_facts(row, body)
    contracts = [x for x in vendor if x.startswith("encinal_detail_vendor:") and ":contract:" in x]
    if contracts == [f"encinal_detail_vendor:hdhe:transformer:contract:{grade}"]:
        if re.search(r"(?:여러 건|복수 건|여러 차례)[^.]{0,55}분할\s*발주", text):
            facts.add(f"encinal_detail_participation:hdhe_orders:split:{grade}")
        if re.search(r"개별 계약[^.]{0,65}공시 기준[^.]{0,30}(?:미치지|미달)[^.]{0,40}(?:공개되지|미공개)", text):
            facts.add(f"encinal_detail_participation:hdhe_orders:below_disclosure:{grade}")
    return facts


def _encinal_detail_facts(row: dict) -> set[str]:
    if not row.get("_encinal_detail_only") or _publication_year(row) is None:
        return set()
    body = _norm(str(row.get("detail_body") or ""))
    context = _norm(str(row.get("title") or "") + " " + body)
    if not ("project star" in context or "엔시날" in context or (
        any(x in context for x in ("대미", "한미 전략투자", "한미전략투자"))
        and "텍사스" in context and "발전" in context
    )):
        return set()
    facts = _encinal_vendor_facts(row, body) | _encinal_participation_facts(row, body)
    if not any(x in body for x in ("운영위원회", "운영위", "재정경제부", "한미전략투자공사")):
        return facts
    year = _publication_year(row)
    text = body.replace("내년", f"{year + 1}년")
    sentences = re.split(r"(?<=[다요])\.\s*|[;\n]", text)
    direct = _direct_korean_government(row)
    for clause in sentences:
        actual_order = (
            "변압기" in clause and ("국내 기업" in clause or "국내기업" in clause or "한국 기업" in clause)
            and re.search(r"발주\s*(?:된|됐|되었|한 상태|했다|완료|확인)", clause)
            and not any(x in clause for x in ("미발주", "발주되지", "발주하지", "발주 예정", "발주할", "발주 계획", "발주 가능", "발주 검토", "발주 여부", "미확정", "아직 발주"))
        )
        if actual_order:
            facts.add("encinal_detail_transformer_order:" + ("official" if direct else "reported"))
        if ("추가" in clause and ("기자재" in clause or "공급" in clause) and "공급" in clause
            and ("국내 기업" in clause or "국내기업" in clause or "한국 기업" in clause or "국내" in text)
            and ("협의" in clause or "협상" in clause) and not any(x in clause for x in ("협의 중단", "협의하지", "협의 예정"))):
            facts.add("encinal_detail_additional_supply:negotiating")
        if "후보" in clause and ("국내 기업" in clause or "국내기업" in clause) and "추천" in clause and not any(x in clause for x in ("추천할", "추천 예정", "추천하지")):
            facts.add("encinal_detail_local_candidates:recommended")
        if "착공 준비 단계" in clause and any(x in clause for x in ("진입", "거쳐", "있다", "진행")) and not any(x in clause for x in ("진입 예정", "진입할", "아직", "착공 완료")):
            facts.add("encinal_detail_preparation:reported")
        if ("1차 투자금" in clause or "1차 송금" in clause or "1차 자금" in clause) and "슬롯예약" in clause and "예비설계" in clause and "개발비" in clause:
            facts.add("encinal_detail_first_use:confirmed_report")
        if re.search(r"1\s*[·ㆍ~\-]\s*2\s*단계", clause) and re.search(r"3\s*[·ㆍ~\-]\s*4\s*단계", clause) and "공사비" in clause and ("장납기" in clause or "주기기" in clause):
            facts.add("encinal_detail_second_use:plan_report")
            if "배열회수보일러" in clause and "주변압기" in clause:
                facts.add("encinal_detail_second_use_items:hrsg_transformer")
        if "i-spv" in clause and "계좌" in clause and ("송금" in clause or "납입" in clause) and any(x in clause for x in ("예정", "송금한다", "송금할", "납입할")):
            facts.add("encinal_detail_receiver:planned_ispv")
        if "슬롯예약계약" in clause.replace(" ", "") and "부지 매매계약" in clause and "최종 서명 단계" in clause and "완료" not in clause:
            facts.add("encinal_detail_slot_land:final_signature")
        if "예비설계" in clause and "epc" in clause and "계약" in clause and "협의" in clause:
            facts.add("encinal_detail_epc:negotiation")
        if "가스터빈" in clause and any(x in clause for x in ("제작 순번", "제작순번", "생산 순번", "생산순번", "슬롯")) and any(x in clause for x in ("지연", "가격 인상")):
            facts.add("encinal_detail_risk:procurement")
        if "현지" in clause and "지사" in clause and "설립" in clause and "정례" in clause and any(x in clause for x in ("계획", "방침", "예정")):
            facts.add("encinal_detail_monitoring:us_office")
    # Adjacent sentences of the same briefing: cash and signature schedules
    # are plans, not completed expenditure/contracts.
    for m in re.finditer(r"(?:1차 투자금|1차 송금액|1차 자금)", text):
        segment = text[m.start():m.start()+250].split("2차 투자")[0]
        target = re.search(r"(20\d{2})년\s*([1-4])분기까지\s*집행", segment)
        if target and "슬롯예약" in segment:
            facts.add(f"encinal_detail_first_use_until:1:{target.group(1)}- {target.group(2)}분기")
    for m in re.finditer(r"(20\d{2})년\s*([1-4])분기", text):
        segment = text[max(0,m.start()-90):m.end()+100]
        if "가스터빈" in segment and "epc" in segment and any(x in segment for x in ("계약을 맺", "계약 체결", "계약을 체결", "주요 계약을 체결")) and ("목표" in segment or "계획" in segment or "계약을 맺" in segment):
            facts.add(f"encinal_detail_contract_target:gt_epc:{m.group(1)}- {m.group(2)}분기")
    if any(x in text for x in ("신용 이력", "신용이력")) and any(x in text for x in ("전력 수요처", "전력수요처", "하이퍼스케일러")) and any(x in text for x in ("유치", "계약 조건")):
        facts.add("encinal_detail_risk:credit_customer")
    # Separate each phase. Explicit capacities and both dated milestones
    # must be present, never infer an allocation from total project capacity.
    compact = text.replace(",", "")
    for p in ("1","2","3","4"):
        cap = re.search(rf"(?<!\d){p}\s*단계\s*\(\s*(\d+)\s*mw\s*\)", compact)
        timeline = re.search(rf"(?<!\d){p}\s*단계[^.;\n]{{0,70}}?(20\d{{2}})년?\s*착공[^.;\n]{{0,70}}?(20\d{{2}})년?\s*(?:상업운전|가동|운전)", compact)
        if cap and timeline:
            facts.add(f"encinal_detail_phase:{p}:{cap.group(1)}:{timeline.group(1)}:{timeline.group(2)}")
    # Explicit common group schedule (1,2) or sequential paired schedule (3,4).
    cap1 = re.search(r"1\s*단계\s*\(\s*(\d+)\s*mw\s*\)", compact)
    cap2 = re.search(r"2\s*단계\s*\(\s*(\d+)\s*mw\s*\)", compact)
    if cap1 and cap2:
        segment = compact[cap2.start():cap2.start()+170]
        schedule = re.search(r"(20\d{2})년\s*(?:중\s*)?착공[^.;\n]{0,45}?(20\d{2})년\s*(?:상업운전|가동|운전)", segment)
        if schedule:
            for p, cap in (("1",cap1),("2",cap2)):
                facts.add(f"encinal_detail_phase:{p}:{cap.group(1)}:{schedule.group(1)}:{schedule.group(2)}")
    c3 = re.search(r"3\s*단계\s*\(\s*(\d+)\s*mw\s*\)", compact)
    c4 = re.search(r"4\s*단계\s*\(\s*(\d+)\s*mw\s*\)", compact)
    pair = re.search(r"3\s*[·ㆍ]\s*4\s*단계\s*\(\s*각\s*(\d+)\s*mw\s*\)", compact)
    if (c3 and c4) or pair:
        segment = compact[(c4 or pair).start():(c4 or pair).start()+200]
        schedule = re.search(r"(20\d{2})년?\s*(?:과|~|·|[-–])\s*(20\d{2})년\s*착공[^.;\n]{0,65}?(20\d{2})년?\s*(?:과|~|·|[-–])\s*(20\d{2})년\s*(?:순차\s*)?(?:상업운전|가동|운전)", segment)
        if schedule:
            for p, cap, start, op in (("3",c3 or pair,1,3),("4",c4 or pair,2,4)):
                facts.add(f"encinal_detail_phase:{p}:{cap.group(1)}:{schedule.group(start)}:{schedule.group(op)}")
    # Never mark a changed phase without corroborated evidence.
    return facts


def _verified_encinal_body_recovery_rows() -> list[dict]:
    # Independent original articles directly read on Dec 18. Store only
    # factual paraphrases of their bodies, with original publication dates.
    # This is bounded recovery evidence, not a manufactured fresh article.
    common = "재정경제부 제9차 한미전략투자 운영위원회, 텍사스 엔시날 Project Star. "
    return [
        {
            "title": "정부, 대미투자 1호에 76억달러 추가 송금…총 100억달러(종합)",
            "source": "연합뉴스",
            "link": "https://www.yna.co.kr/amp/view/AKR20261218074151002",
            "published": "2026-12-18T11:35:34+09:00",
            "_encinal_detail_only": True,
            "detail_body": common + "변압기 등 일부 기자재는 국내 기업에 발주된 상태. 추가 기자재 공급은 국내 기업과 협의 중. 정부는 국내 기업 후보군을 미국 측에 추천했고 기자재·시공 참여 확대를 지원할 계획. 사업은 개발 기획을 거쳐 착공 준비 단계로 진행. 1차 투자금은 슬롯예약계약, 예비설계, 개발비 등에 집행 중이고 2027년 1분기까지 집행될 예정. 2차 투자금은 1·2단계 공사비와 3·4단계 가스터빈·증기터빈 등 장납기 주기기 대금 중심. 가스터빈 가격 인상 및 제작 순번 미확보에 따른 공기 지연 방지 목적. 신용 이력이 없는 사업법인의 안정적 자금 확보와 장기 전력 수요처 유치에 유리하다는 판단. 정부와 공사는 정례 협의 및 미국 현지 지사 설립으로 지속 점검할 계획.",
        },
        {
            "title": "대미투자 1호 텍사스 발전소에 76억달러 추가 송금 의결…22일까지 납입",
            "source": "이데일리",
            "link": "https://marketin.edaily.co.kr/News/ReadE?newsId=02692886645679832",
            "published": "2026-12-18T11:13:14+09:00",
            "_encinal_detail_only": True,
            "detail_body": common + "변압기 등 일부 기자재는 국내 기업에 발주됐다. 1차 투자금은 슬롯예약계약·예비설계·개발비 등에 쓰이고 2027년 1분기까지 집행될 예정. 2차 투자금은 1·2단계 공사비와 3·4단계 가스터빈·증기터빈·배열회수보일러·주변압기 장납기 주기기 대금. I-SPV 계좌로 송금한다. 사업은 착공 준비 단계에 있다. 예비설계 진행 및 EPC 계약조건 협의 중. 가스터빈 슬롯예약계약과 부지 매매계약은 최종 서명 단계다. 2027년 1분기 가스터빈 공급계약 및 EPC 계약을 맺을 계획. 1단계(564MW)와 2단계(1388MW)는 2027년 착공해 2029년 상업운전 목표. 3단계(2260MW)와 4단계(2260MW)는 각각 2028년과 2029년 착공해 2031년과 2032년 가동 목표. 가스터빈 가격 인상·제작 순번 미확보로 인한 공기 지연 방지 목적. 정례 협의 및 미국 현지 지사 설립을 통해 점검할 계획.",
        },
        {
            "title": "AI 전력수요 겨냥한 텍사스 발전소 건설 본격화…76억달러 추가 투입",
            "source": "전기신문",
            "link": "https://www.electimes.com/news/articleView.html?idxno=376266",
            "published": "2026-12-18T13:01:38+09:00",
            "_encinal_detail_only": True,
            "detail_body": common + "변압기 등 일부 기자재는 국내 기업에 발주됐으며 추가 공급 협의도 진행 중. 정부가 국내 기업 후보군을 미국 측에 추천했으며 기자재·시공 참여 확대 추진. 사업은 착공 준비 단계로 진입. 1차 투자금은 슬롯예약계약·예비설계·개발비 등에 사용되며 2027년 1분기까지 집행될 예정. 2차 투자금은 1·2단계 착공 공사비와 3·4단계 장납기 주기기 대금. I-SPV 계좌로 송금할 예정. 예비설계 진행과 EPC 계약조건 협의 중. 가스터빈 슬롯예약계약과 부지 매매계약 최종 서명 단계. 2027년 1분기 주요 계약을 체결하고 인허가 후 1·2단계 착공 계획. 1단계(564MW)와 2단계(1388MW)는 2027년 착공해 2029년 상업운전 목표. 가스터빈 제작 순번 미확보로 공기 지연 위험. 신용이력 보완과 장기 전력수요처 유치에 유리하다는 판단. 미국 측과 정례 협의 및 현지 지사 설립으로 점검할 방침.",
        },
        {
            "title": "美 텍사스 발전사업 76억弗 요구…정부 송금 여부 검토(종합)",
            "source": "뉴시스",
            "link": "https://www.newsis.com/view/NISX20261208_0003900802",
            "published": "2026-12-08",
            "_encinal_detail_only": True,
            "detail_body": "재정경제부 브리핑: 대미투자 텍사스 엔시날. 1차 투자금 슬롯예약계약, 예비설계, 개발비 등에 사용. 2차 투자 요청은 1·2단계 착공 공사비와 3·4단계 가스터빈·증기터빈·배열회수보일러·주변압기 등 장납기 주기기 대금.",
        },
        {
            "title": "[속보] 정부, 텍사스 가스발전소에 76억달러 추가 송금 의결···누적액 100억달러",
            "source": "뉴스21통신",
            "link": "https://www.news21tongsin.co.kr/news/313407",
            "published": "2026-12-18T14:07:55+09:00",
            "_encinal_detail_only": True,
            "detail_body": common + "1단계(564MW)와 2단계(1388MW)는 2027년 착공해 2029년 상업운전 목표. 3·4단계(각 2260MW)는 2028~2029년 착공을 거쳐 2031~2032년 순차 가동 목표.",
        },
    ]


# The existing RSS route provides only titles. Read a bounded number of
# actual article bodies via public Naver news search and article pages.
# No new API key, dependency or scheduled job.
_DETAIL_NAVER_SOURCES = {
    "001": "연합뉴스", "421": "뉴스1", "003": "뉴시스", "018": "이데일리",
    "009": "매일경제", "015": "한국경제", "011": "서울경제", "366": "조선비즈",
    "014": "파이낸셜뉴스", "005": "국민일보", "422": "연합뉴스TV",
    "008": "머니투데이", "056": "KBS", "374": "SBS Biz", "138": "디지털데일리",
    "030": "전자신문", "028": "한겨레", "032": "경향신문",
}


class _DetailArticleParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.body = []
        self.title = ""
        self.published = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta":
            prop = attrs.get("property", "") or attrs.get("name", "")
            if prop == "og:title":
                self.title = attrs.get("content", "")
            if prop in {"article:published_time", "og:article:published_time"}:
                self.published = attrs.get("content", "")
        if attrs.get("data-date-time") and "modified" not in attrs.get("class", "").lower() and not self.published:
            self.published = attrs["data-date-time"]
        if self.depth and tag not in {"br","img","hr","input","meta","link","source","wbr","area","col","embed","param","track"}:
            self.depth += 1
        elif tag in {"div","article"} and attrs.get("id") == "dic_area":
            self.depth = 1
        if self.depth and tag in {"br", "p", "div"}:
            self.body.append("\n")

    def handle_endtag(self, tag):
        if self.depth and tag not in {"br","img","hr","input","meta","link","source","wbr","area","col","embed","param","track"}:
            self.depth -= 1
            if tag in {"p","div","article"}:
                self.body.append("\n")

    def handle_data(self, data):
        if self.depth:
            self.body.append(data)


def _detail_html(url: str, expected_host: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "ko-KR,ko;q=0.9"})
    with urllib.request.urlopen(req, timeout=8) as response:
        if urllib_parse_host(response.geturl()) != expected_host:
            raise RuntimeError("unexpected detail source redirect")
        return response.read(2_000_000).decode("utf-8", errors="replace")


def _detail_search_urls(query: str) -> list[str]:
    url = "https://search.naver.com/search.naver?" + urllib.parse.urlencode({"where":"news","query":query,"sort":"1"})
    raw = html.unescape(_detail_html(url, "search.naver.com"))
    found = []
    for m in re.finditer(r"https://n\.news\.naver\.com/(?:mnews/)?article/(\d{3})/(\d+)", raw):
        code, article_id = m.groups()
        if code in _DETAIL_NAVER_SOURCES:
            u = f"https://n.news.naver.com/mnews/article/{code}/{article_id}"
            if u not in found:
                found.append(u)
    if not found and not any(x in raw for x in ("검색결과가 없습니다", "검색 결과가 없습니다", "검색 결과가 없")):
        raise RuntimeError("detail search returned no parseable results")
    # Diversity first so retransmission of one outlet cannot consume the budget.
    seen_codes = set()
    diverse = []
    for u in found:
        code = u.split("/")[-2]
        if code not in seen_codes:
            diverse.append(u)
            seen_codes.add(code)
    return (diverse + [u for u in found if u not in diverse])[:6]


def _detail_article(url: str) -> list[dict]:
    code = url.split("/")[-2]
    parser = _DetailArticleParser()
    parser.feed(_detail_html(url, "n.news.naver.com"))
    body = " ".join(parser.body).strip()
    if len(body) < 100 or not parser.title or not parser.published:
        raise RuntimeError("article body or original publication time missing")
    try:
        published = dt.datetime.fromisoformat(parser.published.replace("Z","+00:00"))
        if published.tzinfo is None:
            published = published.replace(tzinfo=dt.timezone(dt.timedelta(hours=9)))
    except ValueError:
        raise RuntimeError("article publication time invalid")
    now = dt.datetime.now(dt.timezone.utc)
    if published > now + dt.timedelta(minutes=10):
        raise RuntimeError("article publication time in future")
    if now - published > dt.timedelta(days=14):
        return []
    row = {
        "title": parser.title, "source": _DETAIL_NAVER_SOURCES[code], "link": url,
        "published": published.isoformat(), "_encinal_detail_only": True,
        "detail_body": body,
    }
    out = [row] if _encinal_detail_facts(row) else []
    pm = {**row, "_encinal_detail_only":False, "_encinal_pm_only":True}
    if _encinal_pm_facts(pm):
        out.append(pm)
    return out


# Independent publisher feeds supplement the portal. Feed availability is
# not proof that a relevant full article was successfully read.
_DETAIL_PUBLISHER_FEEDS = {
    "https://www.yna.co.kr/rss/economy.xml": "연합뉴스",
    "https://www.newsis.com/RSS/economy.xml": "뉴시스",
    "https://www.mk.co.kr/rss/30100041/": "매일경제",
    "https://www.mk.co.kr/rss/50100032/": "매일경제",
    "https://rss.etoday.co.kr/eto/industry_news.xml": "이투데이",
}


class _PublisherArticleParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.finished = False
        self.parts = []
        self.published = ""
        self.title = ""
        self.ignore = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta":
            prop = attrs.get("property") or attrs.get("name") or ""
            if prop == "og:title":
                self.title = attrs.get("content", "")
            if prop in {"article:published_time", "og:article:published_time"}:
                self.published = attrs.get("content", "")
        if self.finished:
            return
        if tag == "article":
            self.depth += 1
        if self.depth and tag in {"script", "style", "nav", "aside"}:
            self.ignore += 1
        if self.depth and tag in {"p", "br", "h2", "h3"} and not self.ignore:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.depth and tag in {"script", "style", "nav", "aside"} and self.ignore:
            self.ignore -= 1
        if tag == "article" and self.depth:
            self.depth -= 1
            if not self.depth:
                self.finished = True

    def handle_data(self, data):
        if self.depth and not self.ignore and not self.finished:
            self.parts.append(data)


def _encinal_relevant_title(title: str) -> bool:
    t = _norm(title)
    return ("엔시날" in t or "project star" in t or (
        ("대미" in t or "한미" in t or "텍사스" in t or "미국" in t)
        and any(x in t for x in ("발전", "변압기", "기자재", "투자 1호", "투자1호", "전략투자", "남부발전", "사업관리자", "일감"))
    ))


def _detail_feed_items(raw: str, feed: str) -> list[dict]:
    root = ET.fromstring(raw)
    if root.tag.lower() != "rss" or root.find("channel") is None:
        raise RuntimeError("invalid publisher RSS")
    entries = root.findall("./channel/item")
    if not entries:
        raise RuntimeError("publisher RSS unexpectedly empty")
    source = _DETAIL_PUBLISHER_FEEDS[feed]
    rows = []
    for node in entries:
        title = html.unescape(node.findtext("title") or "").strip()
        if not _encinal_relevant_title(title):
            continue
        link = (node.findtext("link") or node.findtext("guid") or "").strip()
        host = urllib_parse_host(link)
        allowed_hosts = {"연합뉴스":{"www.yna.co.kr","yna.co.kr"}, "뉴시스":{"www.newsis.com","newsis.com"}, "매일경제":{"www.mk.co.kr","mk.co.kr","m.mk.co.kr"}, "이투데이":{"www.etoday.co.kr","etoday.co.kr","m.etoday.co.kr"}}
        if host not in allowed_hosts[source]:
            continue
        try:
            published = email.utils.parsedate_to_datetime(node.findtext("pubDate") or "")
            if published.tzinfo is None:
                raise ValueError("timezone absent")
        except (ValueError, TypeError, OverflowError):
            raise RuntimeError("relevant publisher RSS article lacks valid date")
        now = dt.datetime.now(dt.timezone.utc)
        if published > now + dt.timedelta(minutes=10):
            raise RuntimeError("publisher RSS article in future")
        if now - published > dt.timedelta(days=14):
            continue
        rows.append({"title":title,"source":source,"link":link,"published":published.isoformat(), "rss_description":node.findtext("description") or ""})
    return rows


def _detail_feed(feed: str) -> list[dict]:
    return _detail_feed_items(_detail_html(feed, urllib_parse_host(feed)), feed)


def _publisher_rss_text(row: dict) -> str:
    # Strip markup in the publisher's own RSS description, not a search snippet.
    raw = str(row.get("rss_description") or "")
    return html.unescape(re.sub(r"<[^>]*>", " ", raw)).strip()


def _publisher_full_rss_body(row: dict) -> str:
    body = _publisher_rss_text(row)
    # Newsis publishes entire article text in some RSS descriptions. Its
    # byline/footer and substantial body distinguish these from teasers.
    if row.get("source") == "뉴시스" and len(body) >= 400 and "◎공감언론 뉴시스" in body and not re.search(r"\.\.\.\s*$", body):
        return body.split("◎공감언론 뉴시스", 1)[0].strip()
    return ""


def _verified_title_only_flash(row: dict, raw: str, parsed_body: str) -> bool:
    # This exact Dec 18 dispatch was independently checked on the publisher
    # page and RSS: it contains a title and a dateline/image, no article body.
    # Do not generalize to unknown flash articles or actual HTTP failures.
    if row.get("source") != "뉴시스" or row.get("link") != "https://www.newsis.com/view/NISX20261218_0003914769":
        return False
    title = str(row.get("title") or "")
    if not title.startswith("[속보]") or "76억" not in title or "추가송금 의결" not in title:
        return False
    desc = re.sub(r"\s+", "", _publisher_rss_text(row))
    visible_title = html.unescape(re.sub(r"<[^>]*>", "", raw))
    return desc == "[세종=뉴시스]" and len(parsed_body) < 150 and _norm(title) in _norm(visible_title)


def _publisher_body(row: dict) -> list[dict]:
    url = row["link"]
    host = urllib_parse_host(url)
    if row["source"] == "연합뉴스":
        url = re.sub(r"/view/(AKR\d+)", r"/amp/view/\1", url)
    parser = _PublisherArticleParser()
    rss_body = _publisher_full_rss_body(row)
    try:
        raw = _detail_html(url, host)
    except Exception:
        if not rss_body:
            raise
        raw = ""
    parser.feed(raw)
    body = re.split(r"관련\s*뉴스|관련\s*기사|저작권자", " ".join(parser.parts), maxsplit=1)[0].strip()
    # Prefer an original publisher's structured articleBody when present.
    # For Maeil Business, the article can be a div rather than article.
    if row.get("source") in {"매일경제", "이투데이"} and len(body) < 150 and raw:
        for match in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', raw, re.S|re.I):
            try:
                obj = json.loads(match.group(1))
                items = obj if isinstance(obj,list) else [obj]
                for item in items:
                    if isinstance(item,dict):
                        for node in [item] + (item.get("@graph") or []):
                            if isinstance(node,dict) and isinstance(node.get("articleBody"),str) and len(node["articleBody"])>150:
                                body = node["articleBody"]
                                parser.finished = True
                                break
            except (ValueError,TypeError):
                continue
    if len(body) < 150 or not parser.finished:
        if rss_body:
            body = rss_body
            print("encinal_publisher_full_rss_body=true")
        elif raw and _verified_title_only_flash(row, raw, body):
            print("encinal_publisher_verified_headline_only=true")
            return []
        else:
            raise RuntimeError("publisher full article unavailable")
    # RSS pubDate is a source-provided fallback, never execution time.
    stamp = parser.published or row["published"]
    try:
        parsed = dt.datetime.fromisoformat(stamp.replace("Z","+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("timezone absent")
    except ValueError:
        raise RuntimeError("publisher publication timestamp invalid")
    if parsed > dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=10):
        raise RuntimeError("publisher article in future")
    result = {**row, "link":url,"published":parsed.isoformat(),"_encinal_detail_only":True,"detail_body":body}
    out = [result] if _encinal_detail_facts(result) else []
    pm = {**result, "_encinal_detail_only":False, "_encinal_pm_only":True}
    if _encinal_pm_facts(pm):
        out.append(pm)
    return out


def _publisher_encinal_detail_rows() -> tuple[list[dict], bool]:
    feeds = list(_DETAIL_PUBLISHER_FEEDS)
    candidates, failures, good = _fetch_query_batch(feeds, _detail_feed, max_workers=2, retry_delay=0)
    by_url = {r["link"]:r for r in candidates}
    # Maintain bounded runtime, but mark a cap as incomplete.
    urls = list(by_url)[:10]
    rows, errors, read_ok = _fetch_query_batch(urls, lambda url: _publisher_body(by_url[url]), max_workers=4, retry_delay=0)
    complete = not failures and not errors and len(by_url) <= len(urls)
    print(f"encinal_publisher_feeds={len(good)}/{len(feeds)} encinal_publisher_body={len(read_ok)}/{len(by_url)} relevant={len(rows)} complete={str(complete).lower()}")
    return rows, complete


def _live_encinal_detail_rows() -> tuple[list[dict], str]:
    queries = ["대미투자 텍사스 변압기 기자재", "엔시날 발전소 가스터빈 계약 발주", "대미투자 엔시날 남부발전 파견 수주 목표", "엔시날 발전소 국내 건설사 EPC 중소 기자재 사업설명회", "대미투자 엔시날 두산 증기터빈 납기 공급 계약"]
    urls, search_errors, searches_ok = _fetch_query_batch(queries, _detail_search_urls, max_workers=2, retry_delay=0)
    unique = list(dict.fromkeys(urls))
    # Cap body requests per run; distinguish omitted candidates from empty feeds.
    rows, body_errors, bodies_ok = _fetch_query_batch(unique[:10], _detail_article, max_workers=5, retry_delay=0)
    print(f"encinal_body_search={len(searches_ok)}/{len(queries)} encinal_body_read={len(bodies_ok)}/{len(unique)} encinal_body_relevant={len(rows)}")
    incomplete = ""
    if search_errors or body_errors or len(unique) > 10:
        supplemental, complete = _publisher_encinal_detail_rows()
        rows.extend(supplemental)
        # A current publisher feed is not equivalent to the portal's
        # 14-day search window. A successful fallback must not turn missing
        # portal coverage into a verified no-news result.
        incomplete = (
            f"Encinal body coverage incomplete: portal {len(searches_ok)}/{len(queries)}, "
            f"article {len(bodies_ok)}/{len(unique)}; "
            f"publisher fallback {'complete within feeds' if complete else 'incomplete'}"
        )
        print("encinal_body_incomplete=true " + incomplete)
    return rows, incomplete


def _verified_followup_report_rows() -> list[dict]:
    # Verified original articles, retained only for this missed-event recovery.
    # Exact headlines are retained; the summary fields identify the amounts
    # and project as reported in the articles, not invented official findings.
    return [
        {
            "title": '美 "韓, 대미투자금 76억달러 연내 추가 송금하라"',
            "summary": "대미투자 1호 텍사스 엔시날 사업에 사용 가능성이 보도됨. 76억달러 2차 송금 요구.",
            "source": "한국경제",
            "link": "https://www.hankyung.com/article/2026120752321",
            "published": "2026-12-07T15:08:00+00:00",
        },
        {
            "title": '내년 한미투자공사 출자액 9001억원…美 “76억弗 추가 송금하라”',
            "summary": "대미투자 1호 텍사스 발전소 관련 2차 송금 추진. 76억달러 추가 송금 요구.",
            "source": "헤럴드경제",
            "link": "https://biz.heraldcorp.com/article/10962462?sec=002",
            "published": "2026-12-08T02:35:54+00:00",
        },
        {
            "title": "[속보]정부, ‘대미투자 1호’ 발전소에 미국 10조원 추가 송금 요청받아···이달 중 결정",
            "summary": "정부 브리핑 보도: 텍사스 엔시날 76억달러 2차 납입 요청. 12월 22일 미 동부시간이 미국 제시 납입 기한. 이달 중 송금 여부 결정.",
            "source": "경향신문",
            "link": "https://www.khan.co.kr/article/202612081600001/amp",
            "published": "2026-12-08T07:00:00+00:00",
            "briefing_request_date": "2026-10-15",
            "briefing_due_date": "2026-12-22",
        },
    ]


def _verified_funding_baseline_rows() -> list[dict]:
    return [
        {
            "title": "재정경제부 확인 2026-10-01 정부 첫 대미투자금 24억달러 첫 송금 완료 텍사스 엔시날",
            "source": "뉴스1",
            "link": "https://www.news1.kr/economy/trend/6307297",
            "published": "2026-10-01T01:56:00+00:00",
        },
        {
            "title": "재정경제부 확인 2026-10-01 텍사스 엔시날 첫 투자금 24억달러 미국 송금 완료",
            "source": "아주경제",
            "link": "https://v.daum.net/v/qxaIoHd8vp",
            "published": "2026-10-01T05:30:00+00:00",
        },
    ]


def _verified_alaska_tax_report_rows() -> list[dict]:
    # 10월15일 매일경제 단독기사(재산세 '요청')를 한 번만 사건으로 채택한다.
    # 동일 기사의 전재·재인용은 독립적인 정부 확인으로 세지 않는다.
    return [{
        "title": "한국 정부 알래스카 LNG 재산세 감면 요청 보도: 2033년 연간 7억4000만달러 부담 추산",
        "source": "매일경제",
        "link": "https://m.mk.co.kr/news/economy/12177076",
        "published": "2026-10-15T08:45:00+00:00",
    }]


def _verified_alaska_cost_warning_rows() -> list[dict]:
    # 10월 21일 최초 보도와 독립 확인 보도를 한 차례의 '위험 발견'로 기록.
    # 보고서 원문은 2025년 12월 주의회에 공개된 기존 자료이며
    # +100%는 Class 5의 추정오차 상한, 실제 증액/한국 확정 분담금이 아니다.
    return [
        {
            "title": "한국 70조 내라더니…알래스카 LNG 사업비 2배 늘수도 보고서 파장",
            "summary": "GaffneyCline 보고서: 알래스카 LNG 사업비 초기 Class 5 비용 추정, 오차 -50%~+100% 가능성",
            "source": "머니투데이",
            "link": "https://www.mt.co.kr/world/2026/10/21/2026102103300258722",
            "published": "2026-10-20T18:36:00+00:00",
        },
        {
            "title": "알래스카 LNG, 초기 타당성검토 단계…비용 2배로 늘 수 있어",
            "summary": "GaffneyCline 보고서: 알래스카 LNG 사업비 초기 5등급 오차 -50%~+100%",
            "source": "TJB",
            "link": "https://www.tjb.co.kr/news05/bodo/view/id/105117/version/1",
            "published": "2026-10-20T23:28:00+00:00",
        },
    ]


def _verified_us_trade_surplus_rows() -> list[dict]:
    # 1~9월 847억달러는 실적 누적, 연간 1,000억달러는 전망이다.
    return [
        {
            "title": "사상 첫 대미 무역흑자 1000억달러 돌파 확실…정부, 트럼프 투자 압박에 고심",
            "summary": "2026년 1~9월 대미 무역흑자 847억달러. 연간 1000억달러 돌파는 전망",
            "source": "헤럴드경제",
            "link": "https://biz.heraldcorp.com/article/10906018",
            "published": "2026-10-18T01:07:00+00:00",
        },
        {
            "title": "대미 무역흑자 1천억불 눈앞…트럼프 투자 압박에 난감한 정부",
            "summary": "2026년 1~9월 대미 무역흑자 847억달러. 연간 1000억달러 돌파는 전망",
            "source": "연합뉴스",
            "link": "https://www.yna.co.kr/amp/view/AKR20261017041500003",
            "published": "2026-10-17T21:17:00+00:00",
        },
    ]


def _verified_alaska_fid_report_rows() -> list[dict]:
    # 검증된 현지 언론 인터뷰 한 건을 일회성 사건증거로 기록하며 URL은 감시하지 않는다.
    return [{
        "title": "알래스카 LNG Glenfarne FID 이후 한국의 상업성 심사·투자 미결정 (현지 주의원 발언 보도)",
        "summary": "Korean officials said after final investment decision they would consider investing if commercially reasonable",
        "source": "Alaska Public Media",
        "link": "https://alaskapublic.org/news/economy/energy/2026-10-09/trumps-push-for-50b-korean-investment-in-alaska-gasline-faces-familiar-economic-challenges",
        "published": "2026-10-10T00:57:00+00:00",
    }]


def _official_project_baseline_rows() -> list[dict]:
    link = "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156783865"
    published = "2026-10-01T00:00:00+00:00"
    return [
        {
            "title": "산업통상부 공식 Project Star 엔시날 제1호 공식 추진 사업비 223억달러 6472MW 2029 1단계 2032 전체 가동",
            "source": "대한민국 정책브리핑",
            "link": link,
            "published": published,
        },
        {
            "title": "산업통상부 공식 Project Power 한미 원전 프레임워크 합의 원전 8기 AP1000 6기 APR1400 2기 최대 1200억달러 건설비용 1000억달러 예비비 200억달러 연말까지 최대 100억달러 먼저 지급 장주기 품목 선제 확보 상업적 합리성 검토와 국회보고를 전제로 협의",
            "source": "대한민국 정책브리핑",
            "link": link,
            "published": published,
        },
        {
            "title": "산업통상부 공식 Project North 알래스카 LNG 검토 착수 상업적 합리성 국내법 요건 충족 시 추진 여부 결정",
            "source": "대한민국 정책브리핑",
            "link": link,
            "published": published,
        },
        {
            "title": "Cameco 공식 Project Power 원전 프레임워크 원전 8기 AP1000 6기 APR1400 2기 최대 1200억달러 terms non-binding definitive agreements pending federal sites planned beginning with AP1000 2기 2025 settlement agreement one-time waiver contemplated APR1400 reactor당 20억달러 Westinghouse value",
            "source": "Cameco",
            "link": "https://www.cameco.com/media/news/cameco-acknowledges-united-states-and-republic-of-korea-announcement-of-framework-for",
            "published": "2026-09-30T12:00:00+00:00",
        },
        {
            "title": "Westinghouse Brookfield 공식 한국 Westinghouse cornerstone equity investment 5~10% potential equity investment terms non-binding subject to definitive agreements due diligence regulatory approvals pending",
            "source": "Westinghouse",
            "link": "https://info.westinghousenuclear.com/news/u.s.-korea-framework-advances-deployment-of-westinghouse-nuclear-technology-in-the-united-states",
            "published": "2026-10-01T12:00:00+00:00",
        },
        {
            "title": "산업통상부 공식 Project Power AP1000 6기 한국 시공사 기자재기업 참여 확대 한미 원전 프레임워크 합의",
            "source": "산업통상부",
            "link": "https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/172253/view",
            "published": "2026-10-01T00:00:00+00:00",
        },
    ]


def _fetch_query_batch_once(queries: list[str], fetcher, max_workers: int = 8) -> tuple[list[dict], list[str], set[str]]:
    """Collect independent queries; a valid empty feed is a successful query."""
    rows: list[dict] = []
    failures: list[str] = []
    successful: set[str] = set()
    if not queries:
        return rows, failures, successful

    def fetch_one(query: str):
        return fetcher(query)

    with ThreadPoolExecutor(max_workers=min(max_workers, len(queries))) as pool:
        jobs = {pool.submit(fetch_one, query): query for query in queries}
        for future in as_completed(jobs):
            query = jobs[future]
            try:
                result = future.result()
                successful.add(query)
                rows.extend(result)
            except Exception as exc:
                failures.append(query)
                print(f"state_guard_rss_error={type(exc).__name__} http_status={getattr(exc, 'code', 'n/a')} query={query[:85]}")

    return rows, failures, successful


def _fetch_query_batch(queries: list[str], fetcher, max_workers: int = 8, retry_delay: float = 2.0) -> tuple[list[dict], list[str], set[str]]:
    started = time.monotonic()
    rows, failures, successful = _fetch_query_batch_once(queries, fetcher, max_workers)
    # Retry only failed queries, bounded by the existing 8-minute job timeout.
    # A slow first pass must not start another full pass.
    if failures and time.monotonic() - started < 75:
        time.sleep(retry_delay)
        attempted = len(failures)
        recovered_rows, failures, recovered = _fetch_query_batch_once(
            sorted(failures), fetcher, max_workers
        )
        rows.extend(recovered_rows)
        successful.update(recovered)
        print(f"source_retry_attempted={attempted} source_retry_recovered={len(recovered)} source_retry_remaining={len(failures)}")
    return rows, failures, successful


def _verified_alaska_us_reiteration_rows() -> list[dict]:
    # 2026-10-13 백악관 공식 보도자료를 최초 1회 사건으로 기록.
    # 한국 정부 승인·송금 완료의 증거로 절대 취급하지 않는다.
    return [{
        "title": "백악관 공식 2026-10-13 한국 에너지투자 패키지 중 알래스카 LNG 540억달러 포함 주장 재확인",
        "source": "White House",
        "link": "https://www.whitehouse.gov/releases/2026/10/president-trump-visits-alaska-delivering-results-for-the-last-frontier/",
        "published": "2026-10-13",
    }]


def _verified_alaska_taiwan_rally_rows() -> list[dict]:
    # 독립 취재 매체가 확인한 '미국 정부의 발언'만 보존한다.
    # 각 매체 원문에 직접 없는 수치나 계약 확정 여부를 덧붙이지 않는다.
    return [
        {
            "title": "Trump says Taiwan will purchase 30% of Alaska LNG pipeline gas over 20 years and Taiwan will invest additional $4.4 billion; Taiwan not yet confirmed",
            "source": "Bloomberg",
            "link": "https://news.bloomberglaw.com/health-law-and-business/trump-says-taiwan-to-buy-gas-from-alaska-lng-pipeline-project",
            "published": "2026-10-14",
        },
        {
            "title": "Trump says Taiwan agrees to buy 30% of Alaska LNG pipeline gas; US Commerce Secretary says Taiwan commits $4.4 billion investment, Taiwan ministry not yet confirmed",
            "source": "Reuters",
            "link": "https://www.reuters.com/business/energy/trump-says-taiwan-agrees-buy-30-gas-alaska-pipeline-2026-10-14/",
            "published": "2026-10-14",
        },
        {
            "title": "Trump claims Taiwan has a 20-year Alaska LNG gas purchase agreement at Wasilla rally, actual binding contract not yet verified",
            "source": "Associated Press",
            "link": "https://apnews.com/article/aa4ec095692c57a851a942c0f21624f7",
            "published": "2026-10-14",
        },
    ]

def _rss(query: str) -> list[dict]:
    global _RSS_CALLS, _RSS_BUFFER, _RSS_BATCH_DONE, _RSS_FATAL, _RSS_INCOMPLETE
    _RSS_CALLS += 1
    if not _RSS_BATCH_DONE:
        _RSS_BATCH_DONE = True
        queries = list(dict.fromkeys(core.QUERIES))
        fresh_rows, failures, successes = _fetch_query_batch(queries, _ORIG_RSS)
        _RSS_BUFFER.extend(fresh_rows)
        alaska_queries = [
            q for q in queries
            if any(token in q.lower() for token in ("알래스카", "alaska", "glenfarne", "taiwan", "대만"))
        ]
        alaska_successes = sum(q in successes for q in alaska_queries)
        print(
            f"source_query_total={len(queries)} source_query_succeeded={len(successes)} "
            f"source_query_failed={len(failures)} alaska_coverage={alaska_successes}/{len(alaska_queries)} "
            f"trusted_rows={len(fresh_rows)}"
        )
        # Do not confuse a partial scan with a verified no-change run.
        # Keep independently supported new alerts eligible under the existing
        # evidence/coverage thresholds; if no alert is produced, fail the run
        # rather than persisting an incomplete no-alert checkpoint.
        if failures:
            _RSS_INCOMPLETE = (
                f"partial source coverage: {len(successes)}/{len(queries)} sources, "
                f"Alaska {alaska_successes}/{len(alaska_queries)}"
            )
            print(f"source_coverage_incomplete=true {_RSS_INCOMPLETE}")
        # Hard-fail without committing a new 'no alerts' state when source coverage collapses.
        if (
            not successes
            or (alaska_queries and not alaska_successes)
            or len(failures) > max(5, len(queries) // 4)
        ):
            _RSS_FATAL = (
                f"unreliable RSS coverage: {len(successes)}/{len(queries)} sources, "
                f"Alaska {alaska_successes}/{len(alaska_queries)}, "
                f"{len(fresh_rows)} trusted rows"
            )

    if _RSS_CALLS < len(core.QUERIES):
        return []

    body_rows, body_incomplete = _live_encinal_detail_rows()
    _RSS_BUFFER.extend(body_rows)
    if body_incomplete:
        _RSS_INCOMPLETE = "; ".join(x for x in (_RSS_INCOMPLETE, body_incomplete) if x)
    if dt.datetime.now(dt.timezone.utc).date() <= dt.date(2027, 1, 7):
        _RSS_BUFFER.extend(_verified_encinal_body_recovery_rows())
        _RSS_BUFFER.extend(_verified_december_followups())
    _RSS_BUFFER.extend(_official_project_baseline_rows())
    _RSS_BUFFER.extend(_verified_funding_baseline_rows())
    if dt.datetime.now(dt.timezone.utc).date() <= dt.date(2027, 1, 7):
        _RSS_BUFFER.extend(_verified_followup_report_rows())
    _RSS_BUFFER.extend(_verified_alaska_fid_report_rows())
    _RSS_BUFFER.extend(_verified_alaska_tax_report_rows())
    _RSS_BUFFER.extend(_verified_alaska_cost_warning_rows())
    _RSS_BUFFER.extend(_verified_us_trade_surplus_rows())
    _RSS_BUFFER.extend(_verified_alaska_us_reiteration_rows())
    _RSS_BUFFER.extend(_verified_alaska_taiwan_rally_rows())
    flushed = _collapse_rows(_RSS_BUFFER)
    _RSS_BUFFER = []
    return flushed


def _key(row: dict) -> str:
    state_key = str(row.get("_state_guard_key") or "")
    if state_key:
        return f"stateevt_{state_key}"
    return _ORIG_KEY(row)


def _semantic_key(row: dict) -> str:
    state_key = str(row.get("_state_guard_key") or "")
    family = str(row.get("_state_guard_family") or "")
    if state_key and family:
        return f"eventstate_{family}_{state_key}"
    return _ORIG_SEMANTIC_KEY(row)


def _run_event_key(row: dict) -> str:
    family = str(row.get("_state_guard_family") or "")
    state_key = str(row.get("_state_guard_key") or "")
    if family and state_key:
        return f"eventstate_{family}_{state_key}"
    if family:
        return f"eventstate_{family}"
    return _ORIG_RUN_EVENT_KEY(row)


# Project Power 실행단계는 일반 '원전' 기사보다 좁은 키워드로 추가 감시한다.
# 새 워크플로를 만들지 않고 기존 대미투자 watcher의 검색면만 넓힌다.
for _query in [
    '"Project Power" Westinghouse Korea definitive agreement waiver site AP1000 APR1400 when:30d',
    '"Project Power" AP1000 EPC purchase order long lead Korea when:30d',
    'Westinghouse AP1000 Korea Doosan Hyundai E&C BHI Beomhan purchase order contract when:30d',
    '웨스팅하우스 AP1000 한국 두산에너빌리티 현대건설 비에이치아이 범한메카텍 발주 수주 공급계약 when:30d',
    'APR1400 미국 waiver 타협협정 예외 최종계약 부지 건설허가 when:30d',
]:
    if _query not in core.QUERIES:
        core.QUERIES.append(_query)

for _term in [
    "Project Power", "definitive agreement", "waiver", "financial close",
    "purchase order", "long lead", "EPC", "vendor qualification",
    "건설허가", "복합허가", "부지 선정", "공급계약", "벤더 승인",
    "두산에너빌리티", "현대건설", "비에이치아이", "범한메카텍",
]:
    if _term not in core.MATERIAL:
        core.MATERIAL.append(_term)

# 기존 Google News 검색면만 보강한다. 별도 워크플로·전송경로는 만들지 않는다.
for _query in [
    '"알래스카 LNG" "재산세" "감면" when:14d',
    '"알래스카 LNG" 재산세 면제 한국 정부 when:14d',
    '"Alaska LNG" "property tax" "Korea" tax relief when:14d',
    '"Alaska LNG" "HB 381" OR "HB 4001" tax bill when:45d',
    '"Alaska LNG" property tax reform signed into law when:45d',
]:
    if _query not in core.QUERIES:
        core.QUERIES.append(_query)

for _source in ["매일경제", "Alaska Public Media", "Alaska Beacon", "Alaska State Legislature", "Alaska Governor"]:
    if _source not in core.TRUSTED:
        core.TRUSTED.append(_source)
for _term in ["감면 요청", "면제 요청", "property tax relief", "tax relief", "tax reform", "HB 381", "HB 4001", "재산세 감면"]:
    if _term not in core.MATERIAL:
        core.MATERIAL.append(_term)

# 동일한 대미투자 감시·Telegram·상태파일을 유지하며 비용 재산정과 통상압박만 확장.
for _query in [
    '"알래스카 LNG" "사업비" "2배" when:14d',
    '"알래스카 LNG" 개프니클라인 5등급 100% when:30d',
    '"GaffneyCline" "Alaska LNG" "Class 5" cost when:30d',
    '"Alaska LNG" "cost estimate" "FEED" financing when:30d',
    '"Alaska LNG" revised project cost Glenfarne FID when:30d',
    '"대미 무역흑자" "1~9월" "847억" when:30d',
    '"대미 무역흑자" "1~10월" 수출 누적 when:30d',
    '"대미 무역흑자" "1000억달러" 누적 when:30d',
    '"한국 미국 무역흑자" "관세" "알래스카" when:30d',
]:
    if _query not in core.QUERIES:
        core.QUERIES.append(_query)
for _source in ["머니투데이", "TJB", "헤럴드경제", "연합뉴스", "GaffneyCline"]:
    if _source not in core.TRUSTED:
        core.TRUSTED.append(_source)
for _term in ["GaffneyCline", "개프니클라인", "5등급", "Class 5", "Class V", "사업비", "오차", "건설비", "비용 추정", "무역흑자", "무역수지 흑자", "847억", "1000억달러"]:
    if _term not in core.MATERIAL:
        core.MATERIAL.append(_term)

# Widen the existing source set; no new schedule or receiver.
for _query in [
    '"대미투자" 추가 송금 OR 2차 납입 OR 후속 자금요청 when:14d',
    '"한미전략투자" 운영위원회 의결 송금 when:14d',
    '"대미투자" 엔시날 2차 납입 요청 기한 when:14d',
    '"대미투자" 원전 투자 내년 이후 연기 송금 when:14d',
    '"Project Power" Korea nuclear investment payment delayed when:30d',
    '"Project Star" Korea capital call second payment Encinal when:30d',
    'site:korea.kr 대미투자 2차 납입 운영위원회 when:14d',
    'site:motir.go.kr 대미투자 원전 송금 집행 일정 when:14d',
    'site:moef.go.kr 대미투자 추가 송금 의결 when:14d',
]:
    if _query not in core.QUERIES:
        core.QUERIES.append(_query)
for _source in ["경향신문", "한겨레", "헤럴드경제", "재정경제부"]:
    if _source not in core.TRUSTED:
        core.TRUSTED.append(_source)
for _term in ["추가 송금", "추가송금", "2차 납입", "후속 자금요청", "투자 일정", "capital call", "납입 기한"]:
    if _term not in core.MATERIAL:
        core.MATERIAL.append(_term)

# Prioritize decision, payment, and government committee headlines.
# Do not treat same-day articles with an ambiguous title as execution.
for _query in reversed([
    '"대미투자" "76억달러" 송금 결정 when:7d',
    '"대미투자" "76억" 송금 완료 의결 when:7d',
    '"대미투자" "1호" "추가 송금" when:7d',
    '"한미전략투자" 운영위원회 2차 납입 결정 when:7d',
    '"김정관" "76억" 추가 투자금 납입 when:7d',
    'site:mofe.go.kr 대미투자 운영위원회 납입 when:7d',
]):
    if _query not in core.QUERIES:
        core.QUERIES.insert(0, _query)
for _term in ["송금 결정", "추가 송금 결정", "납입 의결", "추가 투자금", "캐피탈콜", "캐피털콜"]:
    if _term not in core.MATERIAL:
        core.MATERIAL.append(_term)

for _query in reversed([
    '"대미투자" 남부발전 파견 OR 사업관리자 OR 일감 when:14d',
    '"엔시날" 국내기업 수주 목표 OR 프로젝트매니저 when:14d',
    'site:kospo.co.kr 엔시날 OR "Project Star" when:30d',
    'site:motir.go.kr 대미투자 남부발전 OR 사업관리자 when:14d',
    '"엔시날" EPC OR 사업설명회 OR 중소기업 OR 직접납품 when:14d',
    'site:motir.go.kr 엔시날 기자재 설명회 OR EPC OR 참여 when:30d',
    '"대미투자" 추가 송금 완료 OR 납입 완료 when:14d',
    '"삼성전자" 텍사스 반도체 추가 투자 when:14d',
]):
    if _query not in core.QUERIES:
        core.QUERIES.insert(0, _query)
for _term in ["남부발전", "파견", "일감", "사업관리자", "수주 목표", "프로젝트매니저", "투자 확대"]:
    if _term not in core.MATERIAL:
        core.MATERIAL.append(_term)
for _source in ["매일경제", "한국남부발전", "삼성전자"]:
    if _source not in core.TRUSTED:
        core.TRUSTED.append(_source)

core._load = _load
core._rss = _rss
core._key = _key
core._semantic_key = _semantic_key
core._run_event_key = _run_event_key


def _validate_collection_result(fatal: str, incomplete: str, has_alert: bool) -> None:
    if fatal:
        raise RuntimeError(fatal)
    if incomplete and not has_alert:
        raise RuntimeError(f"no-alert decision unverified; {incomplete}; retry on next scheduled run")


def main() -> int:
    result = watch.main()
    incomplete = _RSS_INCOMPLETE or ("unresolved Telegram delivery for " + ", ".join(sorted(_DELIVERY_HOLDS)) if _DELIVERY_HOLDS else "")
    _validate_collection_result(_RSS_FATAL, incomplete, core.ALERT.exists())
    return result


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        raise SystemExit(_self_test())
    raise SystemExit(main())
