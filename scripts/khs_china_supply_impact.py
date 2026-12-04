"""Narrow exceptions for body-verified China supply-chain impact reports.

The trusted watch otherwise remains foreign/official-source first. This module
does not allowlist either domestic publisher for unrelated article discovery.
"""

from __future__ import annotations

import html
import re

try:
    from khs_china_robot_export_control import OFFICIAL_URL as ROBOT_NOTICE_URL, extract_mofcom_article
except ImportError:
    from scripts.khs_china_robot_export_control import OFFICIAL_URL as ROBOT_NOTICE_URL, extract_mofcom_article

RULE_KEY = "china_policy_supply_chain_impacts"
ROBOT_MARKET_EVENT = "china-robot-notice63-unitree-market-reaction-2026-12-01"
MINERAL_EVENT = "china-japan-mineral-semiconductor-supply-impact-2026-12-01"
ROBOT_COST_EVENT = "china-robot-notice63-supply-cost-gap-2026-12-04"
JAPAN_NOTICE_URL = "https://www.mofcom.gov.cn/zcfb/blgg/art/2026/art_2fd7cc23d7e1472194bb09d180e193db.html"
CASES = {
    ROBOT_MARKET_EVENT: {
        "url": "https://www.yna.co.kr/view/AKR20261201041851009",
        "headline": "中, '다리 달린 로봇' 수출 통제…군사 전용 우려(종합)",
        "source": "연합뉴스", "official": ROBOT_NOTICE_URL,
    },
    MINERAL_EVENT: {
        "url": "https://www.etnews.com/20261201000361",
        "headline": "中 광물 수출 통제, 반도체 소부장 공급망 위기 현실",
        "source": "전자신문", "official": JAPAN_NOTICE_URL,
    },
    ROBOT_COST_EVENT: {
        "url": "https://markettimes.co.kr/2026/12/04/%ED%9D%AC%ED%86%A0%EB%A5%98-%EC%9D%B4%EC%96%B4-%EB%A1%9C%EB%B4%87%EA%B9%8C%EC%A7%80-%EB%B9%97%EC%9E%A5-%EA%B1%B4-%EB%B6%80%ED%92%88%EB%B9%84-28%EB%B0%B0-%ED%83%88%EC%A4%91%EA%B5%AD-%EB%94%9C%EB%A0%88/",
        "headline": "희토류 이어 로봇까지 빗장 건 中…부품비 2.8배 ‘탈중국 딜레마’",
        "source": "마켓타임스", "official": ROBOT_NOTICE_URL,
        "published_date": "2026-12-04",
    },
}


def japan_notice_verified(raw: str) -> bool:
    title = re.search(r"<title[^>]*>(.*?)</title>", raw or "", re.I | re.S)
    title_text = re.sub(r"\s+", "", html.unescape(title.group(1) if title else ""))
    body = re.sub(r"\s+", "", extract_mofcom_article(raw))
    return (
        "2026年第1号" in title_text
        and "日本" in title_text
        and "禁止所有两用物项对日本军事用户、军事用途" in body
        and "一切有助于提升日本军事实力的其他最终用户用途出口" in body
        and "2026年1月6日" in body
    )


def report_verified(event: str, title: str, body: str) -> bool:
    title = re.sub(r"\s+", " ", html.unescape(title or ""))
    body = re.sub(r"\s+", " ", html.unescape(body or ""))
    if event == ROBOT_MARKET_EVENT:
        return all((
            "로봇" in title, "수출" in title, "중국" in body,
            "유니트리" in body, "유비테크" in body,
            bool(re.search(r"전장\s*대비\s*8\.04\s*%\s*하락한\s*채\s*거래를\s*마감", body)),
            bool(re.search(r"장\s*중\s*한때\s*5\.57\s*%", body)),
            bool(re.search(r"매출의\s*40\s*%가량.*?해외", body)),
        ))
    if event == MINERAL_EVENT:
        return all((
            "광물" in title, "반도체" in title, "수출" in title,
            "저마늄" in body, "갈륨" in body, "이트륨" in body,
            "일본" in body and "광학계" in body,
            bool(re.search(r"3\s*[~∼～-]\s*4년까지\s*대기", body)),
            bool(re.search(r"최대\s*40개월", body)),
            "셀렌화아연" in body,
        ))
    if event == ROBOT_COST_EVENT:
        return all((
            "로봇" in title and "부품비" in title and "2.8배" in title,
            "모건스탠리" in body and "옵티머스 2세대" in body,
            "4만6000달러" in body and "13만1000달러" in body,
            "2만2000달러" in body and "5만8000달러" in body,
            "1만5000달러" in body and "4만7000달러" in body,
            "6만8000달러" in body and "80%" in body,
            ("12월 29일" in body or "29일부터" in body) and "수출허가" in body,
            "액추에이터" in body and "정밀 로봇손" in body,
            "맥킨지" in body and "3만~15만달러" in body and "2만달러 미만" in body,
        ))
    return False


def story_profile(event: str) -> dict[str, object] | None:
    if event == ROBOT_MARKET_EVENT:
        return {
            "title": "중국 로봇 수출통제 후 유니트리 주가 하락",
            "core": "연합뉴스에 따르면 수출통제 공고 뒤 유니트리는 12월 1일 8.04% 하락 마감했습니다.",
            "stage": "기존 제63호 공고에 대한 시장 반응 보도이며 새 규제 발표가 아닙니다.",
            "event_date": "2026년 12월 1일", "event_date_label": "시장 반응 (중국 현지)",
            "actual_bullets": [
                "유니트리의 상하이 증시 종가는 전일 대비 8.04% 하락했습니다.",
                "홍콩 상장 유비테크는 장중 한때 5.57% 하락했습니다. 이는 종가 수치가 아닙니다.",
                "연합뉴스가 전한 Reuters·시티그룹 분석은 유니트리 매출의 약 40%가 해외에서 나온다고 설명했습니다.",
            ],
            "timeline": "2026년 11월 30일 중국 제63호 공고 → 2026년 12월 1일 시장 반응 보도 → 2026년 12월 29일 시행 예정",
            "scope_note": "주가 변동을 규제 하나의 효과로 단정할 수 없고, 실제 수출허가·기업 실적 영향은 확인되지 않았습니다.",
            "secondary_source": f'<a href="{ROBOT_NOTICE_URL}">중국 상무부 제63호 공고</a>',
            "next": "허가 처리, 제품별 적용 범위와 기업의 해외 공급·실적 변화를 확인합니다.",
        }
    if event == MINERAL_EVENT:
        return {
            "title": "중국 광물 수출통제, 한국 반도체 장비 납기 차질 보도",
            "core": "전자신문은 중국 광물 수출통제가 일본산 광학 부품을 쓰는 국내 반도체 장비 공급에 영향을 준다고 보도했습니다.",
            "stage": "기존 수출통제 이후 업계의 조달·납기 사례 보도이며 새 규제 발표가 아닙니다.",
            "event_date": "2026년 12월 1일", "event_date_label": "보도일",
            "actual_bullets": [
                "기사에 따르면 저마늄 광학계 부품의 대기 기간이 3~4년에 이른다는 업계 사례가 제시됐습니다.",
                "셀렌화아연 대체 부품을 쓰는 국내 한 업체는 장비 납품에 최대 40개월이 걸린다고 전했습니다.",
                "기사에는 갈륨 기판과 이트륨 관련 수급 부담도 언급됩니다. 기간은 해당 취재 사례이지 업계 전체의 확정 납기가 아닙니다.",
            ],
            "timeline": "2026년 1월 6일 중국의 대일 이중용도 통제 공고·시행 → 2026년 12월 1일 국내 장비 공급망 보도 → 후속 허가·납기 확인",
            "scope_note": "1월 공고의 금지는 일본 군사 사용자·군사용 및 군사력 증강 관련 최종용도에 관한 것입니다. 일본행 민간 수출 전체의 일괄 금지로 단정할 수 없습니다.",
            "secondary_source": f'<a href="{JAPAN_NOTICE_URL}">중국 상무부 제1호 공고</a>',
            "next": "일본 부품사와 국내 고객사의 실제 허가·납기, 소재 대체 및 후속 공식 조치를 확인합니다.",
        }
    if event == ROBOT_COST_EVENT:
        return {
            "title": "중국 로봇 수출허가제, 비중국 조달 BOM 2.8배 추산",
            "core": "마켓타임스가 인용한 모건스탠리 추산에서 테슬라 옵티머스 2세대 기준 휴머노이드 1대 부품비는 중국 조달 46,000달러, 비중국 조달 131,000달러로 약 2.8배 차이입니다.",
            "stage": "중국 제63호 수출허가제 관련 비용 분석 보도이며, 신규 규제 발표나 확정 구매가격은 아닙니다.",
            "event_date": "2026년 11월 30일", "event_date_label": "중국 공고일",
            "show_publication_date": True,
            "actual_bullets": [
                "기사에 인용된 모건스탠리가 테슬라 옵티머스 2세대를 기준으로 추산한 지난해 휴머노이드 1대 부품비입니다. 중국 외 조달 시 격차는 85,000달러이며, 실제 구매가격이나 테슬라 공시 원가는 아닙니다.",
                "기사에 따르면 전체 비용 격차의 약 80%인 68,000달러는 액추에이터(중국 22,000달러·비중국 58,000달러)와 정밀 로봇손(중국 15,000달러·비중국 47,000달러)에서 발생합니다.",
                "맥킨지는 휴머노이드 1대 부품비를 30,000달러에서 150,000달러로 추산하고, 본격 상용화를 위해 장기적으로 20,000달러 미만이 필요하다고 분석했습니다.",
                "마켓타임스가 인용한 SAG 집계는 2026년 3분기 세계 휴머노이드 출하 16,500대, 전년 대비 347% 증가, 중국 기업 비중 약 97%로 제시합니다. 외부 통계는 기사 인용 수치입니다.",
                "중국 상무부·해관총서 공고는 11월 30일 발표됐고, 요건에 해당하는 일부 보행 로봇·관절·소프트웨어·기술은 12월 29일부터 수출허가 대상입니다. 포괄적 수출금지는 아닙니다.",
                "한국 부품사의 대체 공급 기회는 애널리스트 전망입니다. 실제 수주·매출·중국산 부품 의존 기업의 차질 규모는 확인되지 않았습니다.",
            ],
            "timeline": "2026년 11월 30일 중국 제63호 공고 → 2026년 12월 4일 비용 격차 분석 보도 → 2026년 12월 29일 허가제 시행 예정",
            "scope_note": "비용은 모건스탠리 추산을 마켓타임스가 인용한 값입니다. 실제 제품별 통제 여부·허가 거부·생산 차질·한국 업체 수혜는 확인되지 않았으며, 허가제는 일괄 금지가 아닙니다.",
            "secondary_source": f'<a href="{ROBOT_NOTICE_URL}">중국 상무부 제63호 공고</a>',
            "next": "12월 29일 시행 후 허가 발급·지연, 중국산 핵심부품 의존도, 한국 업체의 인증·수주·매출 공시를 확인합니다.",
        }
    return None
