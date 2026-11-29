#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse, parse_qs, urljoin
import xml.etree.ElementTree as ET

import requests
from bs4 import BeautifulSoup

try:
    from alert_timeline_dates import extract_original_dates, korean_date as source_korean_date, parse_timestamp, timeline_lines, verified_age_days
except ModuleNotFoundError:
    from scripts.alert_timeline_dates import extract_original_dates, korean_date as source_korean_date, parse_timestamp, timeline_lines, verified_age_days

try:
    import korea_aidc_policy_watch as base
except ModuleNotFoundError:
    from scripts import korea_aidc_policy_watch as base

try:
    from googlenewsdecoder import new_decoderv1
except Exception:  # pragma: no cover
    new_decoderv1 = None

STATE = base.STATE
OUT = base.OUT
ALERT = base.ALERT
PENDING = base.PENDING
STATUS = base.STATUS
META = OUT / "korea_aidc_policy_alert_meta.json"
KST = base.KST
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/152 Safari/537.36",
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.5",
}
MAX_AGE_DAYS = base.MAX_AGE_DAYS
SGC_GUNSAN_RSS = (
    "https://news.google.com/rss/search?q="
    + quote_plus('("SGC에너지" OR "SGC AI 인프라") ("AIDC" OR "AI 데이터센터") (군산 OR "60MW" OR "300MW" OR 착공 OR 운영 OR 본계약 OR KT클라우드)')
    + "&hl=ko&gl=KR&ceid=KR:ko"
)
AIDC_ECOSYSTEM_RSS = (
    "https://news.google.com/rss/search?q="
    + quote_plus('("AIDC 생태계" OR "인공지능 데이터센터 생태계" OR "AI 데이터센터 규제") ("규제합리화" OR "인허가" OR "소부장" OR "2000억원" OR "2천억원" OR "특구")')
    + "&hl=ko&gl=KR&ceid=KR:ko"
)
AIDC_POWER_DEMAND_RSS = (
    "https://news.google.com/rss/search?q="
    + quote_plus('("AIDC" OR "AI 데이터센터" OR "인공지능 데이터센터") ("전력수요" OR "전기본") ("3~4GW" OR "3∼4GW" OR "축소" OR "7.9GW" OR "11.9GW")')
    + "&hl=ko&gl=KR&ceid=KR:ko"
)
AIDC_POWER_DEMAND_OFFICIAL_RSS = (
    "https://news.google.com/rss/search?q="
    + quote_plus('site:mcee.go.kr ("AIDC" OR "인공지능 데이터센터") ("전력수요" OR "12차 전기본")')
    + "&hl=ko&gl=KR&ceid=KR:ko"
)
AIDC_POWER_DEMAND_MEDIA_BASELINE_ALT = {
    "id": "aidc-power-20261026-dailian",
    "title": "AIDC 수요 예상보다 적어…전기본 전력수요 3~4GW 축소 검토 - 데일리안",
    "publisher": "데일리안",
    "source": "국내 주요 언론",
    "official": False,
    "url": "https://www.dailian.co.kr/news/view/1706392",
    "published": "Mon, 26 Oct 2026 09:49:00 GMT",
    "category": "AIDC 전력수요 전망 재검토",
    "stage": 2,
}
AIDC_POWER_DEMAND_MEDIA_BASELINE = {
    "id": "aidc-power-20261023-mk",
    "title": "AI 데이터센터 전력 수요 3~4GW 축소 검토 - 매일경제",
    "publisher": "매일경제",
    "source": "국내 주요 언론",
    "official": False,
    "url": "https://www.mk.co.kr/news/business/12184442",
    "published": "Fri, 23 Oct 2026 08:47:00 GMT",
    "category": "AIDC 전력수요 전망 재검토",
    "stage": 2,
}
AIDC_ECOSYSTEM_OFFICIAL_RSS = (
    "https://news.google.com/rss/search?q="
    + quote_plus('site:korea.kr ("AIDC" OR "인공지능 데이터센터") ("규제합리화" OR "생태계 지원" OR "2000억원")')
    + "&hl=ko&gl=KR&ceid=KR:ko"
)
# Direct official feeds, independent of Google News redirects.
# Source URLs are published in the ministries' own RSS guides.
AIDC_MINISTRY_DIRECT_RSS = (
    ("과학기술정보통신부 보도자료 직접 RSS", "https://www.msit.go.kr/user/rss/rss.do?bbsSeqNo=94"),
    ("과학기술정보통신부 고시 직접 RSS", "https://www.msit.go.kr/user/rss/rss.do?bbsSeqNo=83"),
    ("기후에너지환경부 보도자료 직접 RSS", "https://www.mcee.go.kr/home/web/board/rss.do?menuId=10598&boardMasterId=939"),
    ("기후에너지환경부 고시 직접 RSS", "https://www.mcee.go.kr/home/web/law/rss.do?menuId=71&condition.typeCode=admrul"),
)


def parse_ministry_policy_rss(xml_text: str, source: str, feed_url: str) -> list[dict[str, Any]]:
    """Use direct publisher links and preserve the original AIDC relevance filter."""
    root = ET.fromstring(xml_text)
    if root.tag.rsplit("}", 1)[-1].lower() not in ("rss", "rdf"):
        raise ValueError("not a ministry RSS document")
    rows = []
    for item in root.iter():
        if item.tag.rsplit("}", 1)[-1].lower() != "item":
            continue
        title = base.tag_text(item, "title")
        compact_title = re.sub(r"\s+", "", title.lower())
        if not any(term in compact_title for term in ("aidc", "인공지능데이터센터", "ai데이터센터")):
            continue
        if not any(term in compact_title for term in ("특별법", "시행령", "시행규칙", "하위법령", "입법예고", "전력계통영향평가", "전력특례", "그리드코드", "계통연계규정", "인허가", "특구", "규제합리화", "생태계지원", "세액공제", "전력수요")):
            continue
        link = urljoin(feed_url, base.tag_text(item, "link"))
        host = (urlparse(link).hostname or "").lower()
        if urlparse(link).scheme != "https" or not any(host == h or host.endswith("." + h) for h in ("msit.go.kr", "mcee.go.kr")):
            continue
        published = base.tag_text(item, "pubDate") or base.tag_text(item, "date")
        if not base.parse_date(published):
            continue
        category, stage = base.classify(title)
        rows.append({
            "id": base.digest(source + "|" + link),
            "title": title, "publisher": source.split(" 직접 RSS", 1)[0],
            "source": source, "official": True, "url": link,
            "published": published, "category": category, "stage": stage,
        })
    return rows


EXTRA_RSS_SOURCES = (
    ("국내 AIDC 사업 실행", False, SGC_GUNSAN_RSS),
    ("AIDC 생태계 지원 언론", False, AIDC_ECOSYSTEM_RSS),
    ("AIDC 생태계 공식자료", True, AIDC_ECOSYSTEM_OFFICIAL_RSS),
    ("AIDC 전력수요 전망 언론", False, AIDC_POWER_DEMAND_RSS),
    ("AIDC 전력수요 전망 공식", True, AIDC_POWER_DEMAND_OFFICIAL_RSS),
)

# 검색엔진이 누락해도 원문을 직접 다시 확인한다. 이 URL은 정책 기준선일 뿐
# 검증 성공·신규 상태 상승이 없으면 알림으로 만들지 않는다.
AIDC_ECOSYSTEM_MEDIA_BASELINE = {
    "id": "aidc-20261023-media-news1",
    "title": "정부, AIDC 건립 문턱 낮춘다…소부장·솔루션에 2000억 지원 - 전자신문",
    "publisher": "전자신문",
    "source": "국내 주요 언론",
    "official": False,
    "url": "https://www.etnews.com/20261023000261",
    "published": "Fri, 23 Oct 2026 05:00:00 GMT",
    "category": "AIDC 생태계 지원 방안",
    "stage": 3,
}
AIDC_ECOSYSTEM_OFFICIAL_BASELINE = {
    "id": "aidc-20261023-official",
    "title": "인공지능 데이터센터(AIDC) 생태계 지원 방안 발표",
    "publisher": "과학기술정보통신부",
    "source": "대한민국 정책브리핑",
    "official": True,
    "url": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786535",
    "published": "Fri, 23 Oct 2026 05:00:00 GMT",
    "category": "AIDC 생태계 지원 방안",
    "stage": 3,
}

AIDC_ULSAN_PRESIDENTIAL_BRIEFING = {
    "id": "aidc-ulsan-sk-presidential-progress-20261121",
    "title": "대통령 울산 SK 인공지능 데이터센터 현장 방문·공정률 71% 확인",
    "publisher": "대한민국 청와대",
    "source": "청와대 공식 브리핑",
    "official": True,
    "url": "https://www.president.go.kr/briefings/zXB9A2D7",
    "published": "2026-11-21",
    "category": "울산 SK AIDC 현장 진행",
    "stage": 4,
}


# Published government documents, not article-text snapshots. Each run still
# fetches and verifies the original body; the existing 21-day window applies.
AIDC_NOV20_OFFICIAL_SOURCES = (
    {
        "id": "aidc-20261120-decree-156790072",
        "title": "인공지능 데이터센터 특별법 하위법령 제정안 입법예고",
        "publisher": "과학기술정보통신부", "source": "대한민국 정책브리핑",
        "official": True,
        "url": "https://m.korea.kr/briefing/pressReleaseView.do?newsId=156790072",
        "published": "2026-11-20", "category": "입법예고", "stage": 5,
    },
    {
        "id": "aidc-20261120-decree-148976211",
        "title": "AI 데이터센터 구축 빨라진다…인허가 일괄처리·평가 특례 마련",
        "publisher": "과학기술정보통신부", "source": "대한민국 정책브리핑",
        "official": True,
        "url": "https://www.korea.kr/news/policyNewsView.do?newsId=148976211&pWise=sub&pWiseSub=R1",
        "published": "2026-11-20", "category": "입법예고", "stage": 5,
    },
    {
        "id": "aidc-20261120-power-156790061",
        "title": "과기정통부-기후부, AI 데이터센터 신속 구축을 위한 전력계통영향평가 제도 개선 추진",
        "publisher": "기후에너지환경부·과학기술정보통신부", "source": "대한민국 정책브리핑",
        "official": True,
        "url": "https://m.korea.kr/briefing/pressReleaseView.do?gubun=pressRelease&newsId=156790061&pageIndex=1&repCode=",
        "published": "2026-11-20", "category": "전력 특례 개선 추진 (미확정)", "stage": 4,
    },
    {
        "id": "aidc-20261120-power-156790068",
        "title": "과기정통부-기후부, 인공지능 데이터센터 신속 구축을 위한 전력계통영향평가 제도 개선 추진",
        "publisher": "과학기술정보통신부", "source": "대한민국 정책브리핑",
        "official": True,
        "url": "https://m.korea.kr/briefing/pressReleaseView.do?gubun=pressRelease&newsId=156790068&pageIndex=1&repCode=",
        "published": "2026-11-20", "category": "전력 특례 개선 추진 (미확정)", "stage": 4,
    },
    {
        "id": "aidc-20261120-power-modu",
        "title": "과기정통부-기후부, AI 데이터센터 신속 구축을 위한 전력계통영향평가 제도 개선 추진",
        "publisher": "기후에너지환경부", "source": "정부 모두의 광장 보도자료",
        "official": True,
        "url": "https://modu.go.kr/front/board/boardContentsView.do?board_id=250&contents_id=baf11bb23e6b4363a2349bf57800dcec&menu_id=599",
        "published": "2026-11-20", "category": "전력 특례 개선 추진 (미확정)", "stage": 4,
    },
)


def direct_policy_event(row: dict[str, Any]) -> str:
    """Recognize only the exact identified public documents, including official mirrors."""
    if not row.get("official"):
        return ""
    parsed = urlparse(str(row.get("url", "")))
    if parsed.scheme != "https":
        return ""
    host, query = (parsed.hostname or "").lower(), parse_qs(parsed.query)
    nid = query.get("newsId", [""])[0]
    if host in ("korea.kr", "www.korea.kr", "m.korea.kr"):
        if parsed.path == "/briefing/pressReleaseView.do" and nid in ("156790061", "156790068"):
            return "aidc|power-special"
        if (parsed.path == "/briefing/pressReleaseView.do" and nid == "156790072") or (
            parsed.path == "/news/policyNewsView.do" and nid == "148976211"
        ):
            return "aidc|decree-preannouncement"
    if host in ("modu.go.kr", "www.modu.go.kr") and parsed.path == "/front/board/boardContentsView.do" and query.get("contents_id") == ["baf11bb23e6b4363a2349bf57800dcec"]:
        return "aidc|power-special"
    return ""


def normalize_policy_body(text: str) -> str:
    return " ".join(text.lower().replace("㎿", "mw").replace("인·허가", "인허가").split())


def grid_proposal_facts(body: str) -> str:
    """Extract the operative proposed threshold, not rejected alternative capacities."""
    body = normalize_policy_body(body)
    limit = re.search(r"계약\s*전력\s*(\d+(?:\.\d+)?)\s*(?:mw|메가와트)\s*이하", body)
    if not limit or not all(x in body for x in ("비수도권", "전력계통영향평가", "특구", "비기술적", "면제")):
        return ""
    if not ("메가프로젝트" in body and "인허가 일괄처리" in body and any(x in body for x in ("우선", "패스트트랙"))):
        return ""
    if not any(x in body for x in ("추진", "입법예고", "개정할 예정")):
        return ""
    return f"proposal|nonmetro={float(limit.group(1)):g}mw|zone=technical-only|priority=mega-and-one-stop"


def decree_draft_facts(body: str) -> bool:
    body = normalize_policy_body(body)
    return (
        all(x in body for x in ("입법예고", "시행령", "시행규칙", "인허가", "전력계통영향평가"))
        and bool(re.search(r"(?:12월|12\.)\s*30|다음\s*달\s*30일", body))
        and bool(re.search(r"계약\s*전력\s*50\s*(?:mw|메가와트)\s*이하", body))
        and any(x in body for x in ("특별법", "aidc"))
    )


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def semantic_key(row: dict[str, Any]) -> str:
    """URL·언론사·기사 제목 해시가 아니라 사업·법령의 의미 있는 상태로 분류."""
    direct = direct_policy_event(row)
    if direct:
        return direct
    title = base.norm(str(row.get("title", ""))).lower()
    aidc_topic = any(x in title for x in ("aidc", "인공지능 데이터센터", "ai 데이터센터", "ai데이터센터"))
    # 1회성 사업 현장점검: 정책 확정 및 다른 AIDC 법령 사건과 분리.
    if aidc_topic and "울산" in title and "sk" in title and "대통령" in title and any(
        x in title for x in ("현장 방문", "현장 점검", "공정률 71%")
    ):
        return "aidc|ulsan-sk|presidential-progress|20261121"
    # 12차 전기본 AIDC '추가 전력수요' 감축 검토는 규제완화 예산안과 별도 사건이다.
    # 최종 확정은 반드시 정부 공식문서로 검증한다.
    if aidc_topic and any(x in title for x in ("전력수요", "전력 수요", "전기본", "전력계획", "최대전력")) and any(
        x in title for x in ("하향", "축소", "감축", "재검토", "줄이", "7.9gw", "11.9gw", "3~4gw", "3∼4gw", "3-4gw")
    ):
        return "aidc|power-demand|revision-review"
    if aidc_topic and any(x in title for x in ("예산 최종 확정", "예산 국회 확정")) and any(
        x in title for x in ("국산화", "소부장", "2천억", "2000억")
    ):
        return "aidc|ecosystem-support|budget-enacted"
    support_marker = any(x in title for x in ("생태계 지원", "규제합리화", "규제 완화", "국산화", "소부장"))
    if aidc_topic and support_marker and any(x in title for x in ("생태계", "2천억", "2000억", "2,000억", "규제", "인허가", "국산화", "소부장")):
        return "aidc|ecosystem-support|government-proposal"
    if ("sgc에너지" in title or "sgc ai 인프라" in title) and (
        "군산" in title or "300mw" in title or "60mw" in title
    ):
        if "운영" in title or "시운전" in title:
            return "aidc|sgc-gunsan|operation"
        if "착공" in title:
            return "aidc|sgc-gunsan|groundbreaking"
        if "본계약" in title or "계약 완료" in title:
            return "aidc|sgc-gunsan|contract"
        if "kt클라우드" in title or "kt cloud" in title:
            return "aidc|sgc-gunsan|operator-partner"
        return "aidc|sgc-gunsan|plan"
    if "알박기" in title and ("93%" in title or "신청 물량" in title or "신청물량" in title):
        return "aidc|anti-hoarding|queue-evidence"
    if "알박기" in title and ("법 개정" in title or "매매 제한" in title or "매각" in title):
        return "aidc|anti-hoarding|legal-limit"
    if "세액공제" in title or "자가 소비" in title or "자가소비" in title:
        return "aidc|tax-credit|eligibility"
    if "그리드코드" in title or "계통 연계 규정" in title:
        return "aidc|grid-code|requirements"
    # A joint grid-assessment policy announcement is distinct from a draft decree.
    if aidc_topic and "전력계통영향평가" in title and any(x in title for x in ("제도 개선", "패스트트랙", "우선 평가", "우선 심사")) and not "하위법령" in title:
        return "aidc|power-special"
    if "입법예고" in title:
        return "aidc|decree-preannouncement"
    if any(x in title for x in ("시행령 확정", "시행령 제정", "국무회의", "시행령 공포")):
        return "aidc|decree-final"
    if any(x in title for x in ("하위법령", "공개토론회", "밑그림")):
        return "aidc|subordinate-rules-design"
    if "전력계통영향평가" in title or "전력 특례" in title:
        return "aidc|power-special"
    if "특구" in title and any(x in title for x in ("지정", "확정", "특례", "지원")):
        return "aidc|special-zone"
    if ("전원 인가" in title or "착공" in title or "발주" in title) and "aidc" in title:
        return "aidc|project-execution|unverified"

    # 알 수 없는 제목을 새 사건으로 자동 등록하지 않는다. 검증 대기만 기록.
    return "aidc|unclassified"

def event_level(row: dict[str, Any]) -> int:
    key = semantic_key(row)
    if key == "aidc|ulsan-sk|presidential-progress|20261121":
        return 45 if verified_ulsan_presidential_briefing(row) else 0
    if key == "aidc|power-demand|revision-review":
        # 한 번 검증된 '검토'는 기사 수·재인용·신문사 변경으로 승격되지 않는다.
        return 30
    if key == "aidc|ecosystem-support|government-proposal":
        # 정부 발표를 다른 매체가 재인용해도 같은 사건 단계다.
        return 30
    if key == "aidc|ecosystem-support|budget-enacted":
        return 65 if verified_official_url(row) else 0
    if key.startswith("aidc|sgc-gunsan|"):
        stage = key.rsplit("|", 1)[-1]
        return {"plan": 31, "operator-partner": 41, "contract": 51,
                "groundbreaking": 61, "operation": 71}.get(stage, 31)
    if key in ("aidc|unclassified", "aidc|project-execution|unverified"):
        return 0
    if key in ("aidc|tax-credit|eligibility", "aidc|grid-code|requirements"):
        # 언론 발언(20)·정부 확정 규칙(65)은 서로 다른 정책 단계.
        return 65 if row.get("official") and str(row.get("category")) == "시행령 확정" else (
            45 if row.get("official") else 20
        )
    return base.event_level(row)

def candidate_priority(row: dict[str, Any], key: str) -> tuple[int, int, int]:
    """Prefer directly verifiable original articles for the AIDC power-demand review."""
    level = event_level(row)
    score = base.source_score(row)
    if key in ("aidc|decree-preannouncement", "aidc|power-special"):
        # Known direct government documents must not be crowded out by RSS mirrors.
        return int(direct_policy_event(row) == key) * 2 + int("news.google.com" not in str(row.get("url", ""))), level, score
    if key == "aidc|power-demand|revision-review":
        direct_original = int("news.google.com" not in str(row.get("url", "")))
        return direct_original, level, score
    return level, score, 0


def collapse(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(semantic_key(row), []).append(row)
    result: list[dict[str, Any]] = []
    for key, members in grouped.items():
        best = max(
            members,
            key=lambda r: (
                event_level(r),
                base.source_score(r),
                len(re.findall(r"\d+(?:\.\d+)?(?:gw|mw|%|년|일)?", str(r.get("title", "")).lower())),
                str(r.get("published", "")),
            ),
        ).copy()
        best["event_key"] = key
        best["members"] = members
        result.append(best)
    result.sort(
        key=lambda r: (
            event_level(r),
            base.parse_date(str(r.get("published", ""))) or datetime.min.replace(tzinfo=timezone.utc),
        ),
        reverse=True,
    )
    return result


def resolve_url(url: str) -> str:
    url = str(url or "").strip()
    if not url or "news.google.com" not in url:
        return url
    if new_decoderv1 is not None:
        try:
            decoded = new_decoderv1(url, interval=0.15)
            if isinstance(decoded, dict) and decoded.get("status") and decoded.get("decoded_url"):
                return str(decoded["decoded_url"]).strip()
        except Exception as exc:  # noqa: BLE001
            print(f"aidc_google_news_decode_failed={type(exc).__name__}")
    try:
        response = requests.get(url, headers=HEADERS, timeout=15, allow_redirects=True)
        response.raise_for_status()
        if response.url and "news.google.com" not in response.url:
            return response.url
    except Exception as exc:  # noqa: BLE001
        print(f"aidc_google_news_redirect_failed={type(exc).__name__}")
    return url


def clean_paragraph(text: str) -> str:
    value = " ".join(str(text or "").split())
    noise = ("재판매 및 db 금지", "무단전재", "copyright", "기사제보", "많이 본", "관련기사")
    if any(x in value.lower() for x in noise):
        return ""
    return value


def enrich(row: dict[str, Any], session: requests.Session) -> dict[str, Any]:
    result = row.copy()
    resolved = resolve_url(str(row.get("url", "")))
    if resolved:
        result["url"] = resolved
    if not resolved or "news.google.com" in resolved:
        result["article_body"] = ""
        result["enrich_error"] = "Google News 원문 링크 복원 실패"
        return result
    try:
        response = session.get(resolved, headers=HEADERS, timeout=20, allow_redirects=True)
        response.raise_for_status()
        if response.url:
            result["url"] = response.url
        soup = BeautifulSoup(response.text, "html.parser")
        # 원문 게시일·수정일·법령 시행일과 Google News RSS 노출일은 분리한다.
        evidence = extract_original_dates(response.text)
        result["timeline_evidence"] = evidence
        result["rss_published"] = str(result.get("published", ""))
        if evidence.get("published"):
            from email.utils import format_datetime
            parsed = parse_timestamp(evidence["published"])
            if parsed is not None:
                result["published"] = format_datetime(parsed)
                result["date_verified_from_publisher"] = True
        else:
            result["date_verified_from_publisher"] = False
        for node in soup.select("script, style, noscript, nav, footer, header, aside"):
            node.decompose()
        selectors = (
            "article p", "#articleBody p", "#article_body p", "#textBody p",
            ".articleBody p", ".article-body p", ".article_view p", ".article-view p",
            ".view_text p", ".viewer p", ".news_body p", ".news-body p", "main p",
        )
        best: list[str] = []
        for selector in selectors:
            paragraphs = [clean_paragraph(n.get_text(" ", strip=True)) for n in soup.select(selector)]
            paragraphs = [x for x in paragraphs if len(x) >= 35]
            if sum(map(len, paragraphs)) > sum(map(len, best)):
                best = paragraphs
        if sum(map(len, best)) < 400:
            fallback = [clean_paragraph(n.get_text(" ", strip=True)) for n in soup.find_all("p")]
            fallback = [x for x in fallback if len(x) >= 45]
            if sum(map(len, fallback)) > sum(map(len, best)):
                best = fallback
        # 언론사 중에는 기사 본문을 p 태그가 아니라 div 섹션으로 제공하는 곳도 있다.
        # 페이지 전체가 아니라 기사 컨테이너만 대상으로 2차 복원한다.
        if sum(map(len, best)) < 350:
            for selector in (
                "[itemprop='articleBody']", "#articleBody", "#articleView",
                ".article-body", ".article_body", ".article_view", ".articleView",
                ".article-content", ".article_content", ".view-content",
                ".view_body", ".news_body", "article",
            ):
                candidates = []
                for node in soup.select(selector):
                    chunks = [
                        clean_paragraph(x) for x in node.get_text("\n", strip=True).splitlines()
                    ]
                    chunks = [x for x in chunks if len(x) >= 35]
                    candidate = "\n".join(chunks)
                    if 350 <= len(candidate) <= 25000 and (
                        "AIDC" in candidate or "인공지능 데이터센터" in candidate
                        or "AI 데이터센터" in candidate
                    ):
                        candidates.append(chunks)
                if candidates:
                    best = max(candidates, key=lambda x: sum(map(len, x)))
                    break
        unique: list[str] = []
        seen: set[str] = set()
        for paragraph in best:
            if paragraph and paragraph not in seen:
                unique.append(paragraph)
                seen.add(paragraph)
        result["article_body"] = "\n".join(unique)
        # Some government press releases use DIV/table elements instead of P.
        # Only on the identified document, try its visible main text and accept
        # it only when the complete event-specific evidence can be extracted.
        direct = direct_policy_event(result)
        if direct:
            check = decree_draft_facts if direct == "aidc|decree-preannouncement" else grid_proposal_facts
            if not check(result["article_body"]):
                for selector in ("#news_body", "#newsBody", "#newsContent", ".view_cont", ".view-content",
                                 ".article", ".board_view", "main", "#content", "#contents", "body"):
                    candidates = [
                        n.get_text(" ", strip=True) for n in soup.select(selector)
                    ]
                    valid = [x for x in candidates if 300 <= len(x) <= 50000 and check(x)]
                    if valid:
                        result["article_body"] = min(valid, key=len)
                        break
        if len(result["article_body"]) < 300:
            result["enrich_error"] = f"본문 추출량 부족({len(result['article_body'])}자)"
    except Exception as exc:  # noqa: BLE001
        result["article_body"] = ""
        result["enrich_error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
    return result


OFFICIAL_HOSTS = ("msit.go.kr", "korea.kr", "law.go.kr", "mcee.go.kr")


def verified_official_url(row: dict[str, Any]) -> bool:
    from urllib.parse import urlparse
    host = (urlparse(str(row.get("url", ""))).hostname or "").lower()
    return bool(row.get("official")) and (bool(direct_policy_event(row)) or any(
        host == root or host.endswith("." + root) for root in OFFICIAL_HOSTS
    ))

def verified_ulsan_presidential_briefing(row: dict[str, Any]) -> bool:
    from urllib.parse import urlparse
    parsed = urlparse(str(row.get("url", "")))
    return (bool(row.get("official")) and parsed.scheme == "https"
            and parsed.hostname in ("president.go.kr", "www.president.go.kr")
            and parsed.path.rstrip("/") == "/briefings/zXB9A2D7")


def material_signature(row: dict[str, Any]) -> str:
    """입법예고·세제·전력 용량의 실제 상태값만 별도로 지문에 반영한다."""
    key = str(row.get("event_key") or semantic_key(row))
    body = str(row.get("article_body") or "").lower()
    if key == "aidc|tax-credit|eligibility":
        rate = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%\s*세액공제", body)
        return "rate=" + (rate.group(1) if rate else "unspecified") + (
            "|rental" if ("코로케이션" in body or "임대" in body) else ""
        )
    if key in ("aidc|power-special", "aidc|grid-code|requirements"):
        if key == "aidc|power-special" and grid_proposal_facts(body):
            return grid_proposal_facts(body)
        mw = sorted(set(re.findall(r"\d+(?:\.\d+)?\s*(?:mw|gw)", body)))
        return "|".join(mw[:8]) or "requirements"
    if key.startswith("aidc|sgc-gunsan|"):
        mw = sorted(set(re.findall(r"\d+(?:\.\d+)?\s*mw", body)))
        return "|".join(mw[:8]) or "project-stage"
    if key in ("aidc|decree-preannouncement", "aidc|decree-final"):
        return "official-document-" + key.rsplit("|", 1)[-1]
    return ""


def verify_change(row: dict[str, Any]) -> tuple[bool, str]:
    """검증 실패 또는 제목만으로 만든 상태 변화를 알림에서 거부."""
    key = str(row.get("event_key") or semantic_key(row))
    body = " ".join(str(row.get("article_body") or "").lower().split())
    body = body.replace("인·허가", "인허가").replace("인ㆍ허가", "인허가").replace("인-허가", "인허가")
    title = str(row.get("title") or "").lower()
    official = verified_official_url(row)

    if key in ("aidc|unclassified", "aidc|project-execution|unverified"):
        return False, "제목 외 구체적인 사업·정책 상태 변화 검증 불가"

    if len(body) < 300:
        return False, "기사·공식자료 본문 직접 검증 실패"

    if not ("aidc" in body or "인공지능 데이터센터" in body
            or "ai 데이터센터" in body or "ai데이터센터" in body):
        return False, "본문의 AIDC 관련성을 검증하지 못함"

    if key == "aidc|ulsan-sk|presidential-progress|20261121":
        if not verified_ulsan_presidential_briefing(row):
            return False, "대통령실 현장 점검 공식 원문·경로 미확인"
        if not all(x in body for x in ("이재명 대통령", "울산", "sk", "공정률", "전력")):
            return False, "현장·공정률·전력 근거 확인 부족"
        if not re.search(r"(?:71\s*%.{0,40}공정률|공정률.{0,40}71\s*%)", body):
            return False, "공정률 71%의 실제 현장 설명 확인 실패"
        if not ("2027년" in body and "운영" in body and ("말" in body or "연말" in body)):
            return False, "2027년 말 운영 목표 근거 확인 실패"
        if not any(x in body for x in ("전문인력", "인력 부족", "인력 양성")):
            return False, "인력 병목 관련 공식 발언 확인 실패"
        return True, "대통령 공식 현장 방문과 공정률 확인, 추가 지원정책은 미확정"

    if key == "aidc|power-demand|revision-review":
        if not any(x in body for x in ("12차 전력수급기본계획", "12차 전기본", "제12차 전력수급기본계획")):
            return False, "제12차 전력수급기본계획 연결 근거 없음"
        if not any(x in body for x in ("7.9gw", "7.9기가와트", "11.9gw", "11.9기가와트")):
            return False, "기존 전력수요 전망 기준 숫자 미확인"
        if not re.search(r"3\s*[~∼〜-]\s*4\s*(?:gw|기가와트)", body) and not (
            ("3gw" in body or "3기가와트" in body) and ("4gw" in body or "4기가와트" in body)
        ):
            return False, "3~4GW 재검토 규모 확인 실패"
        if not any(x in body for x in ("축소", "하향", "줄이", "줄이는", "덜어", "반영하지")):
            return False, "축소 검토 방향 확인 실패"
        if not any(x in body for x in ("검토", "확정되지", "최종 확정 전", "논의", "아직 확정")):
            return False, "결정 완료와 검토 단계 구분 불가"
        return True, "AIDC 전력수요 3~4GW 하향 검토: 정부 최종 확정 전"
    if key == "aidc|ecosystem-support|government-proposal":
        if not (all(x in body for x in ("인허가", "특구")) and any(x in body for x in ("2000억", "2,000억", "2천억", "2천억원", "2,000억원"))
                and any(x in body for x in ("국산화", "소부장", "소재·부품·장비"))):
            return False, "2000억원 정부안·인허가·특구·국산화 필수 근거 불충분"
        if not any(x in body for x in ("규제합리화위원회", "규제 합리화위원회", "규제합리화 위원회")):
            return False, "제2차 규제합리화위원회 정책 발표 근거 확인 실패"
        return True, "2027년 2000억원 정부안 및 인허가·특구 지원 정책 발표"

    if key == "aidc|ecosystem-support|budget-enacted":
        if not official or not any(x in body for x in ("국회 의결", "본회의 통과", "예산 확정", "예산안 의결")):
            return False, "정부 예산안과 최종 예산확정을 구분해야 함"
        return True, "국회 예산 확정 공식 근거"

    if key == "aidc|tax-credit|eligibility":
        if not any(x in body for x in ("세액공제", "세액 공제")):
            return False, "세액공제 조건을 본문에서 확인하지 못함"
        if not any(x in body for x in ("자가 소비", "자가소비", "임대", "코로케이션", "15%")):
            return False, "적용 대상·세액공제 수치 확인 실패"
        if official and not any(
            x in body for x in ("법률 개정", "시행령 개정", "개정안 공포", "규정 확정", "세제개편안 발표")
        ):
            return False, "공식 자료여도 세제 적용조건을 바꾼 문서인지 확인할 수 없음"
        return True, "산업계 세제 개선 요구" if not official else "공식 세제 변경"

    if key == "aidc|anti-hoarding|queue-evidence":
        if not all(x in body for x in ("67.4", "62.8", "93")):
            return False, "전력 선점 물량 세 수치 교차 확인 실패"
        return True, "정량 근거 확인"
    if key == "aidc|anti-hoarding|legal-limit":
        if not ("법 개정" in body or "법률상 근거" in body or "매매 제한" in body):
            return False, "사업권 제한 법률 근거를 본문에서 확인하지 못함"
        return True, "법적 제약 제시"

    if key.startswith("aidc|sgc-gunsan|"):
        if not ("sgc" in body and "군산" in body):
            return False, "사업자·현장 교차 확인 실패"
        stage = key.rsplit("|", 1)[-1]
        markers = {
            "plan": ("계획", "추진", "투자"),
            "operator-partner": ("kt클라우드", "kt cloud"),
            "contract": ("본계약", "계약 체결", "계약 완료"),
            "groundbreaking": ("착공", "기공식"),
            "operation": ("상업운전", "운영 개시", "가동 개시", "시운전"),
        }
        if not any(x in body for x in markers[stage]):
            return False, f"프로젝트 {stage} 단계 본문 증거 없음"
        return True, "실제 프로젝트 단계 근거 확인"

    if key in ("aidc|decree-preannouncement", "aidc|decree-final"):
        if not official:
            return False, "입법예고·확정은 1차 공식 법령으로 재검증 필요"
        if direct_policy_event(row) == "aidc|decree-preannouncement":
            if not decree_draft_facts(body):
                return False, "11월 20일 입법예고 원문 핵심 근거 부족"
            return True, "공식 시행령·시행규칙 제정안 입법예고 확인: 최종 시행 전"
        if key.endswith("preannouncement") and not any(x in body for x in ("입법예고", "시행령안")):
            return False, "공식 입법예고 본문 증거 없음"
        if key.endswith("final") and not any(x in body for x in ("공포", "국무회의", "시행령 확정", "제정")):
            return False, "공식 확정 본문 증거 없음"
        return True, "공식 법령 단계 확인"

    if key == "aidc|subordinate-rules-design":
        if not any(x in body for x in ("하위법령", "공개토론회", "연구반", "시행령")):
            return False, "하위법령 설계 공식·보도 근거 부족"
        return True, "하위법령 설계 관련 사실 확인"

    if key == "aidc|special-zone":
        if not official:
            return False, "특구 계획 보도는 실제 지정이 아님"
        if not any(x in body for x in ("지정 고시", "특구 지정 완료", "특구로 지정했다", "특구로 확정", "최종 지정")):
            return False, "향후 특구 지정 계획과 실제 지정·고시를 구분"
        return True, "AIDC 특구 실제 지정 공식 근거"

    if key in ("aidc|power-special", "aidc|grid-code|requirements"):
        if not official:
            return False, "의견·보도는 확정 전력 특례/계통 규칙 변경이 아님"
        if key == "aidc|power-special" and grid_proposal_facts(body):
            return True, "관계부처 공식 개선 추진 확인: 고시 개정·실제 적용 전"
        if direct_policy_event(row) == "aidc|power-special":
            return False, "11월 20일 전력 특례의 계약전력·특구·우선평가 근거 부족"
        if not any(x in body for x in ("확정", "고시", "의결", "공포", "입법예고", "시행")):
            return False, "공식 내용의 실질적 변화 근거 부족"
        return True, "공식 적용 규정 확인"

    return False, "정의되지 않은 신규 사건으로 송출 금지"


def has(body: str, *terms: str) -> bool:
    lower = body.lower()
    return any(term.lower() in lower for term in terms)


def fact_lines(row: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    key = str(row.get("event_key", ""))
    body = str(row.get("article_body", ""))
    lower = body.lower()

    if key == "aidc|ulsan-sk|presidential-progress|20261121":
        return (
            [
                "• <b>11월 21일 대통령 울산 SK AI데이터센터 현장 점검·공정률 71%</b>를 청와대가 공식 확인",
                "• <b>2027년 말 운영 개시</b>는 계획 단계이며 SK그룹의 <b>5GW급 구축 구상</b>은 이 현장 단일 가동용량이 아님",
                "• 비상발전기 전환 약 3초는 <b>무정전 전원장치(UPS)</b>로 공급한다는 현장 설명이며, 전력 사고 발생 보고가 아님",
            ],
            [
                "• 대통령이 <b>전문 공사인력 부족·저렴하고 안정적인 재생에너지 전력 공급</b>을 주요 제약으로 지목",
                "• 공식 방문·공정률 확인은 신규 진행정보지만 <b>예산 배정·전력공급계약·인력지원책 확정</b>은 아님",
            ],
            [
                "• 실제 사업의 선행지표는 <b>전문인력 확보·지역 계통접속·전원 인가·서버 반입·실제 가동</b> 순서",
                "• AI 서버·전력기기·UPS·냉각 설비의 구체 납품계약과 전원 인가가 확인되기 전에는 확정 매출로 계산하지 않음",
            ],
        )
    if key == "aidc|power-demand|revision-review":
        return (
            [
                "• <b>12차 전기본 AIDC 추가 전력수요 7.9GW 중 3~4GW 감축 검토</b>; 반영 증가분은 단순 계산 시 3.9~4.9GW가 되지만 <b>최종 확정 전</b>",
                "• 3대 메가프로젝트 <b>1단계 8.4GW·2단계 10GW</b>는 프로젝트 구상 용량이며 전기본 반영 수치·전원 인가·실제 가동 용량과 별개",
                "• 2026년 10월 26일 국정감사에서 장관은 <b>수요 검증 진행 중이며 감축 규모는 확정되지 않았다</b>고 설명",
            ],
            [
                "• 과기정통부의 <b>인허가 간소화·국산화 2,000억원 정부안</b>과 기후부의 <b>전력수요 하향 검토</b>는 동시 발생했지만 정책 효과가 상충할 수 있음",
                "• 전망치 하향은 데이터센터 사업 취소 확정이나 이미 계약된 전력용량 회수와 동의어가 아님",
            ],
            [
                "• 프로젝트별 <b>전력사용계약·계통 접속 승인·전원 인가·GPU 설치·실가동 MW</b>를 각각 추적",
                "• 다음 확인: 12차 전기본 공식 정부안의 수요 증가분·지역별 송변전 계획·확정 사업자와 2027년 AIDC 국산화 사업의 실제 공모",
            ],
        )
    if key == "aidc|ecosystem-support|government-proposal":
        return (
            [
                "• 2026년 10월 23일 제2차 규제합리화위원회에서 AIDC 생태계 지원 방안을 발표",
                "• 2027년 국산 소재·부품·장비·소프트웨어 개발·실증 신규사업 <b>약 2,000억원은 정부 예산안 단계</b>이며 배정·수주 확정액이 아님",
                "• 인허가 일괄처리·전담창구·주차장 및 충전설비 규제 완화 추진, <b>2027년 상반기 특구 지정은 예정 단계</b>",
                "• 전산실·전력·냉각 무인설비를 규제 면적에서 제외하는 시행령 방향과 지역 상생계획 의무화가 추진됨",
            ],
            [
                "• 기존 AIDC 특별법 하위법령 설계에서 <b>구체적인 지원 예산·시설 규제·지역 특구 시간표를 함께 제시</b>한 새 정부 발표",
                "• 지원 확대가 데이터센터의 전력 접속 승인·송전선 착공·실제 전원 인가까지 보장한다는 의미는 아님",
            ],
            [
                "• 국산 냉각·UPS·배전·운영 소프트웨어는 정부 과제 공고→고객 검증→장비 조달을 확인해야 실제 매출 연결",
                "• 관측 순서: 2026년 10월 말 시행령 입법예고→2027년 예산 확정·공모→2027년 상반기 특구 지정→개별 프로젝트 수전·착공",
            ],
        )

    if key == "aidc|ecosystem-support|budget-enacted":
        return (
            ["• AIDC 국산화·실증 지원 예산이 국회·공식 문서에서 최종 확정된 상태"],
            ["• 정부안 2,000억원 발표와 최종 예산 의결은 서로 다른 사건"],
            ["• 세부 배정·수행기관·정부과제 공고·수혜기업 확정까지 별도 확인"],
        )

    if key == "aidc|anti-hoarding|queue-evidence":
        new = [
            "• 이번 변화의 핵심은 하위법령 논의 자체가 아니라 <b>전력 선점 문제가 실제 물량으로 확인됐다는 점</b>",
        ]
        if "67.4gw" in lower and "62.8gw" in lower and "93%" in lower:
            new.append("• 전력계통영향평가 신청 <b>67.4GW</b> 가운데 데이터센터가 <b>62.8GW·93%</b>를 차지")
        if "39.9gw" in lower and "7gw" in lower:
            new.append("• 1차 심사 공급가능 물량은 <b>39.9GW</b>지만 본심사 완료는 <b>7GW</b>에 그쳐, 약 <b>33GW</b>가 중간 단계에 머물러 있음")
        if has(body, "기한 근거", "추진해야 하는지"):
            new.append("• 시행령 구성 초안에는 AIDC 인정 뒤 <b>언제까지 실제 사업을 추진해야 하는지에 대한 기한 근거가 없는 것</b>으로 보도됨")
        changed = [
            "• 9월 9일의 ‘하위법령을 만든다’에서 한 단계 나아가, <b>특례가 계통 선점·허수 수요를 키울 수 있다는 정량 근거</b>가 추가됨",
            "• 따라서 전력 특례의 크기뿐 아니라 <b>미추진 사업 회수·유효기간·실수요 검증 장치</b>가 중요해짐",
        ]
        invest = [
            "• 실제 착공 프로젝트에는 계통 확보 경쟁이 더 중요해지고, <b>변압기·개폐기·케이블·UPS·BESS 발주는 ‘신청 GW’보다 본심사·전원 인가 GW</b>를 봐야 함",
            "• 허수 물량 정리가 강화되면 실수요 프로젝트의 접속 여력이 개선될 수 있지만, 규제가 약하면 계통 병목이 장기화될 수 있음",
        ]
        return new, changed, invest

    if key == "aidc|anti-hoarding|legal-limit":
        new = [
            "• 전력계통영향평가 면제를 받아도 <b>전력 공급이 자동 보장되는 것은 아니라는 점</b>이 확인됨",
            "• 연구반은 설계전력·AI 장비 전력·한전 계약전력의 <b>정합성을 신고 단계에서 확인</b>해 허수 사업자를 걸러내는 방향을 검토",
        ]
        if has(body, "매각 금지", "매매 제한", "법률상 근거"):
            new.append("• 사업권 매각·매매 자체를 막으려면 재산권 제한 문제가 있어 <b>시행령만으로는 어렵고 법률 개정 근거가 필요</b>하다는 연구반 설명")
        if "300" in lower and "확정" in lower:
            new.append("• 일각의 <b>300kW 기준은 확정된 수치가 아니며</b>, AIDC 인정 기준과 AI 장비 전력 비율도 계속 논의 중")
        changed = [
            "• 9월 9일 공개토론회의 큰 틀에서 새로 나온 것은 <b>‘알박기’를 시행령만으로 완전히 막기 어렵다는 법적 한계</b>",
            "• 즉 특례 확대와 함께 진성 사업자 검증·법 개정 여부가 별도 정책 변수로 생김",
        ]
        invest = [
            "• 전력 특례 수혜 여부보다 <b>한전 계약전력·실제 공급 가능 용량·착공 의지</b>가 프로젝트 가치 판단에서 더 중요해짐",
            "• 사업권 거래 제한이 법 개정으로 강화되면 단순 부지·계통 선점 가치보다 실제 개발 능력을 가진 사업자의 상대가치가 커질 수 있음",
        ]
        return new, changed, invest

    if key == "aidc|subordinate-rules-design":
        new = [
            "• 2027년 3월 10일 특별법 시행 전 <b>AIDC 인정 범위·신고·인허가 일괄처리·전력 특례·비수도권 특구</b>의 세부 기준을 만드는 단계",
            "• 이 단계에서는 구체 시행령 조문이 확정된 것이 아니라 연구반 구성안과 이해관계자 의견을 모으는 중",
        ]
        changed = [
            "• 특별법이 이미 공포된 상태에서 <b>누가 실제 특례 대상이 되고 어떤 절차를 줄일지</b>를 정하는 실행 규칙 단계로 이동",
        ]
        invest = [
            "• 실제 돈은 시행령·전력 기준 확정 → 전원 인가 → 착공 이후 <b>변압기·개폐기·케이블·UPS·BESS·냉각·건설</b> 발주로 연결",
            "• 가장 중요한 미확정은 AIDC 인정 기준과 전력계통영향평가 특례·면제의 구체 범위",
        ]
        return new, changed, invest

    if key == "aidc|tax-credit|eligibility":
        rate_match = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%\s*세액공제", lower)
        rate_label = f"{rate_match.group(1)}%" if rate_match else "공제율 재검증 필요"
        date_label = base.kdate(str(row.get("published", "")))
        is_official = verified_official_url(row)
        status = "정부 공식 세제 적용조건" if is_official else "산업계의 제도 개선 요구"
        new = [
            f"• <b>{date_label} {status}</b>: 자가소비 전용과 임대·외부 제공형 AIDC의 세액공제 적용 범위가 핵심 쟁점",
            f"• 기사에 등장하는 세액공제율은 <b>{rate_label}</b>. 정부의 공식 적용대상 변경인지, 업계 요구인지 반드시 구분",
        ]
        if has(body, "100㎿", "100mw"):
            new.append(
                "• 100MW급 AIDC의 생산유발효과 등은 포럼 발표자가 제시한 추산이며, <b>국가 예산·실제 수주·매출 확정액이 아님</b>"
            )
        if has(body, "150일", "90일", "40일"):
            new.append(
                "• 법정 처리 기한은 150일·90일·40일(사유에 따른 1회 최대 30일 연장)이며, <b>기한 내 거부통지가 없을 때 처리 완료로 보는 규정</b>과 실제 전력 공급 보장은 구분"
            )
        changed = [
            "• 기존 하위법령 설계 논의에서 세액공제의 실질적 수혜대상·사업자 유형이 구체적인 논쟁으로 부상",
            f"• 확인 상태는 <b>{status}</b>이고, 최종 세법 개정·시행령 확정 여부는 별도 추적",
        ]
        invest = [
            "• 임대형·외부 서비스형 데이터센터 포함 여부는 운영사의 세후 투자수익률에 영향을 줄 수 있음",
            "• 세액공제 법령·적용조건·전력계통 접속·착공·금융조달 확인 전에는 확정 지원금·매출로 계산하지 않음",
        ]
        return new, changed, invest

    if key == "aidc|grid-code|requirements":
        return (
            ["• AIDC 전력계통 연계 기술기준·그리드코드의 공식 적용조건이 새로 확인된 단계"],
            ["• 산업계 규제완화 건의와 기후에너지환경부의 확정 기술요건은 별개"],
            ["• 계통 연계·인버터·전력변환장치·안전인증 사양 확정 후 실제 발주에 연결"],
        )

    if key == "aidc|decree-preannouncement":
        if decree_draft_facts(body):
            new = [
                "• 시행령·시행규칙 제정안 공식 입법예고: AIDC 인정·신고·인허가 일괄처리 기준 구체화",
                "• 비수도권 신축·증축·전환 AIDC 계약전력 50MW 이하 전력계통영향평가 면제안",
            ]
            normalized = normalize_policy_body(body)
            if re.search(r"(?:12월|12\.)\s*30|다음\s*달\s*30일", normalized):
                new.append("• 의견수렴 종료: 12월 30일")
            if re.search(r"(?:3월|3\.)\s*10일?", normalized):
                new.append("• 법률 시행일인 2027년 3월 10일에 하위법령 동시 시행 목표")
            if "공청회" in normalized and re.search(r"(?:12월|12\.)\s*9|다음\s*달\s*9일", normalized):
                new.append("• 12월 9일 공청회 예정")
            if "설계전력비율" in normalized and "1.5" in normalized:
                new.append("• AIDC 설계전력비율 1.5 이하 인정 기준안")
            return new, ["• 기존 하위법령 설계에서 실제 입법예고안 공개로 진전; 최종 확정·시행 전"], ["• 인허가·착공 일정 단축 가능성; 실제 전력공급계약과 전원 인가·발주는 별도 확인"]
        return (
            ["• 정부 시행령 초안이 공개돼 <b>AIDC 인정·전력·인허가 특례 문구를 실제 조문으로 검증할 수 있는 단계</b>"],
            ["• 토론회·연구반 의견 수준에서 <b>공식 입법예고안</b>으로 단계가 올라감"],
            ["• 숫자·면제 범위가 구체화되면 실제 프로젝트별 전원 인가·착공 가능성을 다시 평가해야 함"],
        )

    if key == "aidc|power-special":
        proposal = grid_proposal_facts(body)
        if proposal:
            limit = proposal.split("nonmetro=", 1)[1].split("mw", 1)[0]
            return (
                [
                    f"• 비수도권 AIDC 계약전력 {limit}MW 이하 계통영향평가 면제안 (입법예고)",
                    "• AIDC 특구 내 규모와 무관하게 비기술적 평가 면제 추진; 기술적 평가는 유지",
                    "• 메가프로젝트·인허가 일괄처리 신청 AIDC 우선 평가 추진",
                    "• 관련 고시 개정 및 세부 평가 매뉴얼 마련 전으로 최종 적용 미확정",
                ],
                ["• 시행령 제정안과 별개로 관계부처가 평가 간소화·우선 처리 방안까지 발표"],
                ["• 평가 대기·착공 일정 단축 가능; 계통접속·전력공급·실제 발주 확정을 의미하지 않음"],
            )
        return (
            ["• AIDC 전력계통영향평가 관련 공식 규정 변화 확인"],
            ["• 공식 문서의 적용 시점·면제 대상 및 개정 내용 별도 확인"],
            ["• 실제 전원 인가·착공·발주 단계가 실적 연결의 기준"],
        )

    if key == "aidc|decree-final":
        return (
            ["• 시행령·하위규칙이 확정돼 <b>실제 적용 기준이 법적 효력을 갖는 단계</b>로 이동"],
            ["• 입법예고안과 최종 조문 사이에서 바뀐 숫자·대상·경과조치를 확인해야 함"],
            ["• 이제 정책 기대보다 실제 전원 인가·특구 지정·착공·발주가 실적 연결의 핵심"],
        )

    if key.startswith("aidc|sgc-gunsan|"):
        step = key.rsplit("|", 1)[-1]
        stage_text = {"plan": "계획", "operator-partner": "운영사 참여", "contract": "본계약", "groundbreaking": "착공", "operation": "운영"}.get(step, "사업 진행")
        new = [f"• SGC에너지 군산 AIDC: <b>{stage_text}</b> 단계. 1단계 <b>60MW</b>, 수요에 따른 최대 <b>300MW</b> 단계적 확장 가능성을 분리해 확인"]
        if has(body, "2028년 1분기", "2028년 1q"):
            new.append("• 1단계 운영 목표는 <b>2028년 1분기</b>로 확인")
        if has(body, "kt클라우드", "kt cloud"):
            new.append("• KT클라우드는 설계·구축·운영(DBO) 파트너로 참여하며, 단순 테마가 아니라 실제 구축·운영 역할이 확인됨")
        if has(body, "현대엔지니어링"):
            new.append("• 현대엔지니어링은 공동 시공사로 건축·토목·설비·통신 및 일부 전력·냉각 설비를 담당")
        changed = [
            "• 국내 AIDC 기대를 신청용량이 아니라 <b>본계약 → 착공 → 전원 인가 → 시운전 → 운영</b> 단계로 분리해 추적",
            "• 300MW는 확정 동시 가동용량이 아니라 <b>수요에 따른 단계적 확장 상단</b>으로 분리",
        ]
        invest = [
            "• 직접 매출 연결은 60MW 1단계의 EPC·전력·냉각·모듈형 설비 발주와 운영 개시가 먼저이며, 300MW 전량을 선반영하지 않음",
            "• SGC에너지의 에너지 공급·개발 참여와 KT클라우드 DBO, 시공사 역할을 구분해 실제 수익 귀속을 추적",
        ]
        return new, changed, invest

    # 여기로 온 사건은 알림 게이트에서 차단된다. 제목 재서술을 '새 사실'로 만들지 않는다.
    return (
        ["• 직접 검증된 새로운 정책·사업 상태가 없음"],
        ["• 기사 발행과 정책 변경을 구분"],
        ["• 실제 공식 조건·전원 인가·착공·발주 확인 후 재평가"],
    )


def source_link(row: dict[str, Any]) -> str:
    label = html.escape(str(row.get("publisher") or row.get("source") or "원문"))
    url = html.escape(str(row.get("url") or ""), quote=True)
    return f'<a href="{url}"><b>{label}</b></a>' if url else label


def render(row: dict[str, Any]) -> str:
    title = html.escape(base.norm(str(row.get("title", ""))))
    category = html.escape(str(row.get("category", "AIDC 특별법")))
    if str(row.get("event_key", "")) == "aidc|power-demand|revision-review":
        category = "AIDC 전력수요 3~4GW 하향 검토 (미확정)"
    if str(row.get("event_key", "")).startswith("aidc|ecosystem-support|"):
        category = "AIDC 생태계 지원·정부안" if row["event_key"].endswith("government-proposal") else "AIDC 지원 예산 확정"
    if str(row.get("event_key")) == "aidc|decree-preannouncement":
        category = "시행령·시행규칙 입법예고 (최종 확정 전)"
    if str(row.get("event_key")) == "aidc|power-special" and grid_proposal_facts(str(row.get("article_body", ""))):
        category = "전력계통영향평가 개선 추진 (최종 적용 전)"
    if str(row.get("event_key")) == "aidc|tax-credit|eligibility":
        category = "공식 세제 변경" if verified_official_url(row) else "산업계 세제 개선 요구"
    new, changed, invest = fact_lines(row)
    project_event = str(row.get("event_key", "")).startswith(
        ("aidc|sgc-gunsan|", "aidc|ulsan-sk|")
    )
    header = "<b>한국 AIDC 사업 실행 새 변화</b>" if project_event else "<b>한국 AIDC 정책·전력 특례 새 변화</b>"
    evidence = dict(row.get("timeline_evidence") or {})
    rss_date = str(row.get("rss_published") or row.get("published") or "")
    chronology = timeline_lines(evidence, rss_published=rss_date)
    if evidence.get("published") and evidence.get("published") != rss_date:
        # 날짜값 자체가 다를 때만 검색 노출일을 별도 참고값으로 쓴다.
        if source_korean_date(evidence.get("published")) != source_korean_date(rss_date):
            chronology.append(f"검색 노출일(게시일과 다름)  {source_korean_date(rss_date)}")
    chronology_html = [f"<b>{html.escape(text.split('  ', 1)[0])}</b>  {html.escape(text.split('  ', 1)[-1])}"
                       for text in chronology]
    return "\n".join([
        header,
        "",
        "<b>한눈에 보기</b>",
        f"• <b>현재 단계</b>  {category}",
        f"• <b>이번 핵심</b>  {re.sub('<[^>]+>', '', new[0]).removeprefix('• ').strip()}",
        "• <b>알림 기준</b>  같은 기사 재노출이 아니라 새 숫자·법적 제약·공식화·사업단계 변화가 생길 때만 전송",
        "",
        f"<b>{title}</b>",
        *chronology_html,
        f"<b>출처</b>  {source_link(row)}",
        "",
        "<b>이번에 새로 추가된 사실</b>",
        *new,
        "",
        "<b>기존 알림과 달라진 점</b>",
        *changed,
        "",
        "<b>투자 연결</b>",
        *invest,
        "",
        "<b>다음 확인</b>",
        "• 입법예고·시행령 확정 여부와 최종 조문",
        "• 전력계통영향평가 특례·면제의 실제 MW·적용 조건",
        "• 계통 신청 → 본심사 → 전원 인가 → 착공으로 실제 전환되는 GW",
        "• 미추진 사업 회수·유효기간·사업권 거래 제한에 대한 추가 법 개정 여부",
    ]).rstrip() + "\n"


def parse_iso(value: str) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def main() -> int:
    OUT.mkdir(exist_ok=True)
    for path in (ALERT, PENDING, STATUS, META):
        if path.exists():
            path.unlink()

    state = base.load_state()
    last_state_time = parse_iso(str(state.get("updated_at", "")))
    now = datetime.now(timezone.utc)
    migration = int(state.get("dedupe_version") or 0) < 4
    session = requests.Session()
    session.headers.update(HEADERS)

    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    for source, official, url in base.RSS_SOURCES + EXTRA_RSS_SOURCES:
        try:
            response = session.get(url, timeout=30)
            response.raise_for_status()
            rows.extend(base.parse_rss(response.text, source, official))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{source}: {type(exc).__name__}")

    # A failed direct feed is reported as source failure; zero matches in a
    # successfully parsed feed is distinct and is not a failure.
    for source, url in AIDC_MINISTRY_DIRECT_RSS:
        try:
            response = session.get(url, timeout=12)
            response.raise_for_status()
            found = parse_ministry_policy_rss(response.text, source, url)
            rows.extend(found)
            print(f"aidc_ministry_rss_ok={source} candidates={len(found)}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{source}: {type(exc).__name__}")
            print(f"aidc_ministry_rss_failed={source} {type(exc).__name__}")

    recent: list[dict[str, Any]] = []
    for row in rows:
        dt = base.parse_date(str(row.get("published", "")))
        if dt and now - dt.astimezone(timezone.utc) > timedelta(days=MAX_AGE_DAYS):
            continue
        recent.append(row)

    # 공식 정책브리핑 원문을 검색엔진에 의존하지 않고 직접 재검증한다.
    # 발행 후 21일 이내만 후보로 넣고, 본문 추출/증거 검증 실패 시 미전송.
    baseline_date = base.parse_date(AIDC_ECOSYSTEM_OFFICIAL_BASELINE["published"])
    if baseline_date and timedelta(0) <= now - baseline_date.astimezone(timezone.utc) <= timedelta(days=MAX_AGE_DAYS):
        recent.append(dict(AIDC_ECOSYSTEM_OFFICIAL_BASELINE))
        recent.append(dict(AIDC_ECOSYSTEM_MEDIA_BASELINE))

    power_date = base.parse_date(AIDC_POWER_DEMAND_MEDIA_BASELINE["published"])
    if power_date and timedelta(0) <= now - power_date.astimezone(timezone.utc) <= timedelta(days=MAX_AGE_DAYS):
        recent.append(dict(AIDC_POWER_DEMAND_MEDIA_BASELINE))
        recent.append(dict(AIDC_POWER_DEMAND_MEDIA_BASELINE_ALT))

    # 검색색인과 무관하게 대통령실 공식 브리핑을 직접 조회한다.
    # 출처가 열리지 않으면 사건을 소비하지 않고 다음 실행에서 재시도한다.
    visit_date = base.parse_date(AIDC_ULSAN_PRESIDENTIAL_BRIEFING["published"])
    if visit_date and timedelta(0) <= now - visit_date.astimezone(timezone.utc) <= timedelta(days=MAX_AGE_DAYS):
        recent.append(dict(AIDC_ULSAN_PRESIDENTIAL_BRIEFING))

    for original in AIDC_NOV20_OFFICIAL_SOURCES:
        published = base.parse_date(original["published"])
        if published and timedelta(0) <= now - published.astimezone(timezone.utc) <= timedelta(days=MAX_AGE_DAYS):
            recent.append(dict(original))

    events = collapse(recent)
    seen = {str(k): int(v) for k, v in dict(state.get("seen_events", {})).items()}
    known_signatures = {str(k): str(v) for k, v in dict(state.get("material_signatures", {})).items()}
    held: list[str] = []
    selected: dict[str, Any] | None = None
    backlog_count = 0
    ignored_legacy = 0

    for event in events:
        key = str(event["event_key"])
        if key == "aidc|unclassified" or key == "aidc|project-execution|unverified":
            held.append("미분류: 구체적인 사업·정책 상태 추출 필요")
            continue

        current = event_level(event)
        previous = int(seen.get(key, 0))
        if current < previous:
            continue

        if previous == current and current > 0:
            # 동일 정책 상태·출처 등급의 후속 기사: 새로운 사실이 아닐 수 있음.
            # 동일 공식 문서의 수치 변경 감시 대상만 아래에서 추가 검증한다.
            if key not in (
                "aidc|tax-credit|eligibility", "aidc|power-special",
                "aidc|grid-code|requirements", "aidc|decree-final",
                "aidc|decree-preannouncement",
            ):
                continue

        members = list(event.get("members") or [event])
        # 원문 직접 검증 가능한 기사부터 확인해 Google News 디코딩 실패를 회피한다.
        candidates = sorted(
            members, key=lambda r: candidate_priority(r, key), reverse=True
        )
        verified = None
        reject_reasons: list[str] = []
        official_fetch_failed = False
        # 정부 종합자료·언론 원문 양쪽을 확인할 수 있도록 이 사건만 최대 5개 출처 확인.
        max_candidates = 5 if key in (
            "aidc|ecosystem-support|government-proposal",
            "aidc|power-demand|revision-review",
            "aidc|decree-preannouncement", "aidc|power-special",
        ) else 3
        for candidate in candidates[:max_candidates]:
            enriched = enrich(candidate, session)
            enriched["event_key"] = key
            ok, reason = verify_change(enriched)
            if ok:
                verified = enriched
                verified["verification"] = reason
                break
            reason = str(enriched.get("enrich_error") or reason)
            if key == "aidc|ulsan-sk|presidential-progress|20261121" and enriched.get("enrich_error"):
                official_fetch_failed = True
            reject_reasons.append(reason)

        if verified is None:
            held.append(f"{key}: {'; '.join(reject_reasons[:2]) or '본문 직접 검증 실패'}")
            if official_fetch_failed:
                errors.append("청와대 울산 AIDC 공식 브리핑 원문 조회·추출 실패")
            continue

        # Use the verified official document, not the highest unverified RSS stage.
        if key in ("aidc|decree-preannouncement", "aidc|power-special"):
            current = event_level(verified)
            if key == "aidc|decree-preannouncement":
                current = 55
            elif grid_proposal_facts(str(verified.get("article_body", ""))):
                current = 45
            if current < previous:
                continue
        evidence = dict(verified.get("timeline_evidence") or {})
        original_age = verified_age_days(evidence, now)
        revised = parse_timestamp(evidence.get("modified", ""))
        revised_age = ((now - revised).total_seconds() / 86400) if revised else None
        if original_age is not None and original_age > MAX_AGE_DAYS and (
            revised_age is None or revised_age > MAX_AGE_DAYS
        ):
            # 검색엔진이 새로 색인한 과거 문서: 신규 공식 변경으로 보고하지 않는다.
            held.append(f"{key}: 과거 원문 재색인 차단 / {source_korean_date(evidence['published'])}")
            seen[key] = max(previous, current)
            continue

        fact_sig = material_signature(verified)
        sig_changed = bool(
            fact_sig and known_signatures.get(key) is not None
            and known_signatures[key] != fact_sig
        )
        should_notify = current > previous or sig_changed

        pub = base.parse_date(str(verified.get("published", "")))
        pub_utc = pub.astimezone(timezone.utc) if pub else None

        # v4 최초 도입 당시 이전에 전송되었던 지난 기사 재해석으로 인한 일괄 재발송 금지.
        if migration and (not bool(state.get("initialized")) or (last_state_time and pub_utc and pub_utc <= last_state_time)):
            should_notify = False
            ignored_legacy += 1

        if not should_notify:
            seen[key] = max(previous, current)
            if fact_sig:
                known_signatures.setdefault(key, fact_sig)
            continue

        if selected is None:
            selected = verified
            selected["event_key"] = key
            selected["event_level"] = current
            selected["material_signature"] = fact_sig
        else:
            # 이번 실행에서 전송할 첫 사건만 소비하고 나머지는 다음 실행에 남긴다.
            backlog_count += 1

    if selected is not None:
        key = str(selected["event_key"])
        seen[key] = max(int(seen.get(key, 0)), int(selected["event_level"]))
        if selected["material_signature"]:
            known_signatures[key] = str(selected["material_signature"])

    pending = {
        "initialized": True,
        "seen_events": seen,
        "material_signatures": known_signatures,
        "updated_at": now.isoformat(),
        "source_errors": errors,
        "dedupe_version": 4,
        "held_for_verification_count": len(held),
        "held_examples": held[:5],
        "eligible_backlog_count": backlog_count,
        "legacy_suppressed_count": ignored_legacy,
    }
    PENDING.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if selected is not None:
        ALERT.write_text(render(selected), encoding="utf-8")
        meta = {
            "event_key": str(selected["event_key"]),
            "event_level": int(selected["event_level"]),
            "material_signature": str(selected["material_signature"]),
            "title": str(selected.get("title", "")),
            "verification": str(selected.get("verification", "")),
            "fingerprint": digest(
                str(selected["event_key"]) + "|" + str(selected["event_level"])
                + "|" + str(selected["material_signature"])
            ),
        }
        META.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    STATUS.write_text(
        "# 한국 AIDC 정책·전력 특례 감시 v4\n\n"
        f"- 정책 후보: **{len(events)}건**\n"
        f"- 검증 후 알림: **{'예' if selected else '아니오'}**\n"
        f"- 공식·본문 확인 실패 또는 미분류: **{len(held)}건**\n"
        f"- 다음 실행 보류 사건: **{backlog_count}건**\n"
        f"- 이전 기사 재전송 차단: **{ignored_legacy}건**\n"
        f"- 원천 오류: **{len(errors)}곳**\n"
        "- 트리거: **검증한 사건·공식 상태 변화만, 제목 자체는 제외**\n",
        encoding="utf-8",
    )
    print(
        f"aidc_v4_events={len(events)} notify={bool(selected)} "
        f"held={len(held)} backlog={backlog_count} migration={migration} errors={len(errors)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
