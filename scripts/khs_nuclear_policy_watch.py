#!/usr/bin/env python3
"""KHS high-impact nuclear / Westinghouse / SMR policy watch."""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import re
import urllib.parse
import urllib.request
import unicodedata
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo
try:
    from scripts.khs_source_fetch import fetch_text as shared_fetch_text
except ModuleNotFoundError:
    from khs_source_fetch import fetch_text as shared_fetch_text

KST = ZoneInfo("Asia/Seoul")
UTC = dt.timezone.utc
OUT_DIR = Path("out")
DATA_DIR = Path("data")
SEEN_PATH = DATA_DIR / "khs_nuclear_policy_seen.json"
ALERT_PATH = OUT_DIR / "khs_nuclear_policy_alert.md"
TITLE_PATH = OUT_DIR / "khs_nuclear_policy_title.txt"
ALERTS_JSON_PATH = OUT_DIR / "khs_nuclear_policy_alerts.json"
MAX_SOURCE_AGE_HOURS = int(os.getenv("KHS_NUCLEAR_MAX_AGE_HOURS", "72"))
WEC_MAX_SOURCE_AGE_HOURS = int(os.getenv("KHS_WEC_MAX_AGE_HOURS", "96"))
DIRECT_FINGERPRINT_VERSION = "ko-v2"

# Westinghouse도 기사/URL 신규가 아니라 지분율·거버넌스·계약단계의 사건 상태를 감지한다.
# 전환 이전의 기사들은 최신 상태의 기준선으로만 흡수하고 소급 재발송하지 않는다.
WEC_STATE_MODEL_CUTOFF_UTC = dt.datetime(2026, 10, 2, 0, 0, tzinfo=UTC)
WEC_STATE_MODEL_VERSION = 3
# Westinghouse 지분/거버넌스 Telegram 단일 소유자는
# khs-us-investment-telegram-watch.yml 이다. 이 정책 워처는 보조 증거를
# 수집할 수 있지만 지분/이사회 기사만으로 별도 Telegram 상태변화를 만들지 않는다.
WEC_EQUITY_ALERTS_DELEGATED_TO_US_INVESTMENT = True
WEC_FIXED_BASELINE = {
    "state_key": "approval:corporate_pending|approval:due_diligence_pending|approval:regulatory_pending|stage:definitive_agreement_pending|stake_range:5~10|status:framework_nonbinding|transaction:cornerstone_equity",
    "status": "공식 프레임워크·최종계약 미체결",
    "published_utc": "2026-10-01T00:00:00+00:00",
    "title": "Westinghouse 공식 한국 지분 5~10% 잠재 투자·비구속 프레임워크",
    "source": "Westinghouse·Cameco 공식",
    "link": "https://info.westinghousenuclear.com/news/u.s.-korea-framework-advances-deployment-of-westinghouse-nuclear-technology-in-the-united-states",
}

# SMR는 새 기사 자체가 아니라 주제·사건의 구조화된 상태 변화를 감지한다.
# 이 시각 이전 검색 결과는 새 모델 전환 시 소급 알림하지 않는다.
SMR_STATE_MODEL_CUTOFF_UTC = dt.datetime(2026, 9, 20, 4, 55, tzinfo=UTC)
SMR_STATE_MODEL_VERSION = 3
# 기사·보도는 증거 수집과 교차검증용이다. SMR 알림 상태 전이는 공식 출처에서
# 동일 사건의 실제 상태 변화가 확인된 경우에만 발생시킨다.
SMR_REQUIRE_OFFICIAL_CONFIRMATION = True

# 이미 시행된 2026-09-11 특별법·시행령은 영구 기준선이다.
# 상태 파일이 손실·초기화되더라도 새 기사 재게시를 신규 사건으로 다시 보내지 않는다.
SMR_FIXED_EVENT_BASELINES = {
    "law_decree": {
        "state_key": "law_decree|effective",
        "status": "특별법·시행령 시행",
        "published_utc": "2026-09-11T00:00:00+00:00",
        "title": "SMR 특별법·시행령 시행 기준선",
        "source": "국가법령정보센터",
        "link": "https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=283879",
        "official": True,
    }
}

# 미국 TVA Clinch River BWRX-300은 국내 SMR 정책축과 분리한 독립 사건축으로 추적한다.
# 2026-09-28 CPAR-2 건설허가는 이미 알림된 기준선이며 재발송하지 않는다.
BWRX_US_STATE_MODEL_VERSION = 3
BWRX_NRC_RELEASE = "https://www.nrc.gov/about-nrc/news-releases/2026/26-079"
BWRX_NRC_PROJECT = "https://www.nrc.gov/facilities-safety/new-reactors/advanced-reactors/who-were-working-with/advanced-reactor-application-projects/tva-clinch-river-cpa"
BWRX_TVA_MEDIA = "https://www.tva.com/news-media"
BWRX_TVA_PROJECT = "https://www.tva.com/energy/our-power-system/nuclear/clinch-river-small-modular-reactor"
BWRX_FIXED_BASELINE = {
    "stage": "construction_permit_issued",
    "rank": 2,
    "status": "NRC 건설허가 발급",
    "published_utc": "2026-09-29T00:00:00+00:00",
    "title": "NRC·TVA Clinch River Unit 1 BWRX-300 건설허가 발급",
    "source": "NRC·TVA 공식",
    "link": BWRX_NRC_RELEASE,
    "official": True,
}
BWRX_STAGE_RANK = {
    "construction_permit_issued": 2,
    "operating_license_application": 3,
    "capital_approval": 4,
    "major_equipment_order": 5,
    "construction_start": 6,
    "operating_license_issued": 7,
    "fuel_load": 8,
    "commissioning": 9,
    "commercial_operation": 10,
}
BWRX_STAGE_LABELS = {
    "construction_permit_issued": "NRC 건설허가 발급",
    "operating_license_application": "NRC 운영허가 신청·접수",
    "capital_approval": "TVA 최종 자본승인·투자결정",
    "major_equipment_order": "주기기·장주기 기자재 본발주",
    "construction_start": "실제 착공",
    "operating_license_issued": "NRC 운영허가 발급",
    "fuel_load": "연료장전 승인·착수",
    "commissioning": "시운전·계통연계",
    "commercial_operation": "상업운전 개시",
}
BWRX_RSS_QUERIES = [
    ("BWRX-300 미국 실행", '"BWRX-300" "Clinch River" TVA NRC construction operating license order board when:30d'),
    ("TVA Clinch River 실행", '"Clinch River" TVA "construction start" OR "operating license" OR "purchase order" OR "board approval" when:30d'),
]

# 국내 가동원전의 '규제 재가동 승인 → 실제 운전 → 발전재개/계통병입 → 100% 출력'
# 상태를 기사 신규 여부가 아니라 운전 단계로 추적한다. 한울4호기는 2026-08-19
# 자동정지를 기준선으로 잡고, 2026-10-07 재가동 승인은 교차검증된 첫 상승단계다.
HANUL4_STATE_MODEL_VERSION = 4
HANUL4_KHNP_MAIN = "https://www.khnp.co.kr/hanul/index.do"
HANUL4_KHNP_STATUS_MAIN = "https://www.khnp.co.kr/main/index.do"
HANUL4_KHNP_NPP = "https://npp.khnp.co.kr/"
HANUL4_KHNP_POWER = "https://www.khnp.co.kr/eng/realTimeBranch.do?branchCd=BR0304&key=520"
HANUL4_OCTOBER_RESUME_SOURCE = "https://www.uljin.go.kr/board/view.uljin?boardId=BBS_0000053&dataSid=763181&menuCd=DOM_000000103002011000&orderBy=REGISTER_DATE+DESC&paging=ok&startPage=1"
HANUL4_OCTOBER_FULL_SOURCE = "https://www.yna.co.kr/amp/view/AKR20261009033700053"
HANUL4_OCTOBER_FULL_UTC = "2026-10-09T02:22:00+00:00"
HANUL4_TITLE_PREFIX = "국내 원전 운전·재가동 웹감시: 한울4호기 "

HANUL4_KHNP_FACILITY = "https://www.khnp.co.kr/hanul/contents.do?key=1744"
HANUL4_NSSC_PRESS_LIST = "https://www.nssc.go.kr/ko/cms/FR_BBS_CON/BoardList.do?MENU_ID=190"
HANUL4_POLICY_BRIEFING_APPROVAL = "https://m.korea.kr/briefing/pressReleaseView.do?newsId=156784522&pWise=mSub&pWiseSub=C4"
HANUL4_RESTART_APPROVAL_PRIMARY = HANUL4_POLICY_BRIEFING_APPROVAL
HANUL4_RESTART_APPROVAL_SECONDARY = "https://www.newsis.com/view/NISX20261007_0003817361"
# 공식기관별 표기 기준을 보존한다. KHNP 시설현황은 '100만 kW급',
# NSSC 한울3·4호기 PSR 자료는 전기출력 '각 1,050 MWe'로 명시한다.
HANUL4_FACILITY_CAPACITY_LABEL = "100만 kW급"
HANUL4_NSSC_CAPACITY_LABEL = "1,050 MWe"
HANUL4_NSSC_CAPACITY_SOURCE = "https://www.nssc.go.kr/attach/namo/files/000004/20260528165153915_JPYQQ6WS.pdf"
HANUL4_KHNP_MAIN_FRESH_HOURS = 2
HANUL4_USER_SOURCE = "https://www.electimes.com/news/articleView.html?idxno=373171"
HANUL4_FIXED_BASELINE = {
    "kind": "domestic_reactor_operation",
    "reactor": "한울4호기",
    "stage": "automatic_trip",
    "rank": 0,
    "status": "2026-08-19 자동정지·정비",
    "published_utc": "2026-08-18T23:50:00+00:00",
    "cycle_started_utc": "2026-08-18T23:50:00+00:00",
    "published_kst": "2026-08-19T08:50:00+09:00",
    "title": "한울4호기 터빈발전기 정지 후 원자로 자동정지",
    "source": "한국수력원자력·한울원전환경감시센터",
    "link": HANUL4_KHNP_NPP,
    "official": True,
    "verified": True,
}
HANUL4_VERIFIED_APPROVAL = {
    "kind": "domestic_reactor_operation",
    "reactor": "한울4호기",
    "stage": "restart_approved",
    "rank": 1,
    "status": "원안위 재가동 승인",
    "published_utc": "2026-10-07T04:57:42+00:00",
    "published_kst": "2026-10-07T13:57:42+09:00",
    "published_time_basis": "뉴시스 최초 확인 가능 등록 시각(원안위 공식 보도자료는 날짜만 명시)",
    "title": "원안위, 한울4호기 재가동 승인",
    "source": "원자력안전위원회 보도자료 · 뉴시스 교차확인",
    "link": HANUL4_RESTART_APPROVAL_PRIMARY,
    "secondary_link": HANUL4_RESTART_APPROVAL_SECONDARY,
    "official": True,
    "verified": True,
    "verification": "원자력안전위원회 2026-10-07 보도자료 직접 확인 + 독립 언론 교차확인",
}
HANUL4_STAGE_RANK = {
    "automatic_trip": 0,
    "restart_approved": 1,
    "operating_status": 2,
    "generation_resumed": 3,
    "full_power": 4,
}
HANUL4_STAGE_LABELS = {
    "automatic_trip": "원자로 자동정지·정비",
    "restart_approved": "원안위 재가동 승인",
    "operating_status": "한국수력원자력 실시간 운영상태 '운전' 전환",
    "generation_resumed": "발전재개·계통병입 확인",
    "full_power": "100% 출력 도달",
}
HANUL4_RSS_QUERIES = [
    ("한울4호기 재가동 승인", '"한울 4호기" "재가동 승인" 원안위 when:7d'),
    ("한울4호기 발전재개", '"한울4호기" 발전재개 계통병입 when:14d'),
    ("한울4호기 출력회복", '("한울4호기" OR "한울 4호기") ("100% 출력" OR "전출력" OR "정상운전 출력 도달") when:14d'),
    ("한울4호기 재정지", '"한울4호기" 자동정지 재정지 원자로 정지 when:14d'),
]
HANUL4_TRUSTED_OUTLETS = (
    "연합뉴스", "뉴시스", "뉴스1", "이데일리", "전기신문", "파이낸셜뉴스",
    "머니투데이", "서울경제", "한국경제", "전자신문", "조선비즈", "헤럴드경제",
)
HANUL4_OFFICIAL_OUTLETS = (
    "원자력안전위원회", "원안위", "한국수력원자력", "한수원", "정책브리핑",
)


# 체코 테믈린 3·4호기는 2025년 두코바니 EPC의 추가 2기 선택권 단계.
# 2026-10-20 장관 협의는 정치적 후속 협력 기대이며 옵션 행사/별도 본계약 아님.
TEMELIN_MODEL_VERSION = 3
TEMELIN_CUTOFF_UTC = dt.datetime(2026, 10, 20, 5, 45, tzinfo=UTC)
TEMELIN_OPTION_SOURCE = ("https://mpo.gov.cz/en/guidepost/for-the-media/press-releases/"
    "epc-contract-for-completion-of-dukovany-has-been-signed--minister-of-industry-and-trade--lukas-vlcek-will-visit-korea-again-in-july--287912/")
TEMELIN_MEETING_SOURCE = "https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/172314/view"
TEMELIN_CEZ_SOURCE = "https://www.cez.cz/nextcez/cs/nove-jaderne-zdroje/elektrarna-temelin-ii/potencialni-dodavatele"
TEMELIN_OPTION_TENOR_YEARS = 5
TEMELIN_OPTION_REACTOR_DESIGN = "APR1000"
TEMELIN_OPTION_EXPECTED_NET_MW_PER_UNIT = 1000
TEMELIN_IAA_SOURCE = "https://commission.europa.eu/news-and-media/news/commission-proposes-new-measures-boost-eu-industry-and-jobs-2026-03-04_en"
TEMELIN_OFFICIAL_QUERIES = (
    ('한국 정부', 'site:motir.go.kr 테믈린 3 4 원전 when:30d'),
    ('한국 정책브리핑', 'site:korea.kr 테믈린 3 4 when:30d'),
    ('한국수력원자력', 'site:khnp.co.kr 테믈린 3 4 원전 when:30d'),
    ('체코 정부', 'site:mpo.gov.cz Temelin nuclear new units KHNP when:30d'),
    ('체코 전력회사', 'site:cez.cz Temelin new nuclear units contract when:30d'),
    ('EU 법규', '"Industrial Accelerator Act" "nuclear" enters into force when:30d'),
    # 두코바니 2026-10-29 기존 시공 협상결렬 이후의 실제 새 시공사 선정·계약만 추적한다.
    # 과거 협상결렬 보도를 반복해서 신규 계약으로 발송하지 않는다.
    ('한국 시공사', 'site:khnp.co.kr 두코바니 신규 시공사 선정 입찰 계약 when:30d'),
    ('한국 산업부', 'site:motir.go.kr 두코바니 새 시공사 계약 선정 when:30d'),
    ('체코 정부 시공', 'site:mpo.gov.cz Dukovany new construction contractor selected contract when:30d'),
    ('체코 발주처', 'site:cez.cz Dukovany construction contractor tender signed when:30d'),
    ('한수원 체코 현지 공식', 'site:khnpcesko.cz Dukovany novy stavebni dodavatel vyberove rizeni smlouva when:30d'),
    ('두코바니 후속 인허가', 'site:sujb.gov.cz Dukovany nove bloky povoleni k vystavbe when:30d'),
    ('두코바니 국내 공식 후속', 'site:motir.go.kr 두코바니 시공사 공동협력 입찰 건설허가 when:30d'),
)
TEMELIN_STAGES = {
    "government_decision": "체코 정부의 테믈린 신규 대형원전 건설 결정",
    "option_exercised": "테믈린 추가 2기 선택권 행사",
    "epc_signed": "테믈린 별도 EPC 본계약 체결",
    "financing_closed": "테믈린 건설 금융조달 확정",
    "construction_license": "테믈린 3·4호기 건설허가 발급",
    "equipment_order": "테믈린 3·4호기 핵심 기자재 본발주",
    "construction_started": "테믈린 3·4호기 착공",
    "option_ended": "테믈린 선택권 만료·철회",
    "eu_iaa_enacted": "EU 산업가속화법 원전 조달요건 최종 발효",
    "dukovany_new_tender": "두코바니 기존 시공협상 결렬 이후 신규 시공사 입찰 공식 개시",
    "dukovany_contractor_selected": "두코바니 신규 시공사 공식 선정",
    "dukovany_construction_contract_signed": "두코바니 신규 시공계약 공식 체결",
    "dukovany_cooperation_ended_transition": "두코바니 공동협력 협약 종료·후속 착수",
    "dukovany_bidder_candidates_named": "두코바니 신규 시공 유력 후보 2곳 공개",
    "dukovany_prebid_briefing_held": "두코바니 신규 시공사 입찰 사전설명회 개최",
    "dukovany_permit_application_submitted": "두코바니 신규 5·6호기 건설허가 신청",
    "dukovany_construction_permit_issued": "두코바니 신규 5·6호기 건설허가 발급",
}
# Only the Czech event axis uses these title-specific confirmed-delivery keys.
# The original shared state file and other nuclear topics are untouched.
CZECH_TITLE_PREFIX = "체코 원전: "
CZECH_DIRECT_RECOVERY_HOURS = 168
CZECH_DIRECT_CASES = (
    {
        "stage": "dukovany_cooperation_ended_transition",
        "published": "2026-11-26T05:00:00+00:00",
        "published_label": "2026-11-26 14:00 KST(정부 발표)",
        "title": "시공분야 공동협력 협약 종료 후 후속조치 착수 확인",
        "sources": (
            ("산업통상부 공식", "https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/172457/view?mno=&pageIndex=1"),
            ("정책브리핑 공식", "https://m.korea.kr/briefing/pressReleaseView.do?gubun=pressRelease&newsId=156791027&pageIndex=2&repCode="),
        ),
        "official": True,
    },
    {
        "stage": "dukovany_bidder_candidates_named",
        "published": "2026-11-28T18:27:00+00:00",
        "published_label": "2026-11-28(체코 현지 보도일)",
        "title": "한수원 부사장, 현대건설·삼성물산을 유력 시공 후보로 공개",
        "sources": (
            ("체코 공영방송 CT24 직접 인터뷰", "https://ct24.ceskatelevize.cz/clanek/domaci/favority-na-stavebni-prace-v-dukovanech-jsou-podle-khnp-dve-firmy-380041"),
            ("체코 통신사 CTK 인터뷰 인용", "https://www.ceskenoviny.cz/zpravy/2908118"),
        ),
        "official": False,
    },
)

TEMELIN_HISTORICAL_BASELINE = {
    "option_2025": {
        "stage": "option_in_dukovany_epc",
        "date": "2025-06-04",
        "status": "두코바니 5·6호기 EPC에 테믈린 추가 2기 5년 선택권 포함·아직 미행사",
        "option_tenor_years": TEMELIN_OPTION_TENOR_YEARS,
        "conditional_design": TEMELIN_OPTION_REACTOR_DESIGN,
        "expected_net_electric_capacity_mw_per_unit": TEMELIN_OPTION_EXPECTED_NET_MW_PER_UNIT,
        "contract_source": TEMELIN_OPTION_SOURCE,
        "link": TEMELIN_CEZ_SOURCE,
    },
    "ministerial_20261020": {
        "stage": "ministerial_interest",
        "date": "2026-10-20",
        "status": "제3차 두코바니 이행점검 협의체의 테믈린 후속 협력 희망",
        "link": TEMELIN_MEETING_SOURCE,
    },
    "travel_correction_20261021": {
        "stage": "ministerial_trip_denied",
        "date": "2026-10-21",
        "status": "산업통상부 공식 정정: 김정관 장관의 다음 주 체코 방문 계획 없음; 언론 수정본은 서울 협의",
        "link": "https://m.korea.kr/briefing/actuallyView.do?newsId=148974028",
    },
    "dukovany_construction_talks_ended_20261029": {
        "stage": "construction_talks_ended",
        "date": "2026-10-29",
        "status": "한수원-대우건설·두산에너빌리티 두코바니 시공계약 협상 종료(체코 EPC 전체 해지 아님)",
        "link": "https://www.khnpcesko.cz/blog/khnp-ukoncila-jednani-o-smlouve-na-stavebni-prace-pro-projekt-dukovany-bez-dosaz",
    },
    "dukovany_management_20261103": {
        "stage": "emergency_management",
        "date": "2026-11-03",
        "status": "산업통상부 두코바니 시공계약 협상 결렬 대응 긴급관리체계 발표; 새 시공사 선정·2027년 허가 일정 점검",
        "link": "https://english.motir.go.kr/eng/article/EATCLdfa319ada/2774/view",
    },
}


# 폴란드 PEJ·Westinghouse·Bechtel EPC는 기존 원전 워처의 독립 사건축이다.
# 2026-09-23 주요 상업조건 합의, 2026-10-08 선행 기자재 조달 착수,
# 2026-11-05 PEJ의 2027년 서명 전망 및 11월 WSJ 보도는 최초 기준선이다.
# 이전 사건의 기사 재게시를 신규 EPC 본계약으로 송출하지 않는다.
POLAND_EPC_CUTOFF_UTC = dt.datetime(2026, 11, 19, 15, 0, tzinfo=UTC)
POLAND_EPC_TITLE_PREFIX = "폴란드 AP1000 원전 EPC: "
POLAND_EPC_STAGES = {
    "epc_signed": "본계약 정식 체결",
    "epc_negotiations_terminated": "기존 본계약 협상 공식 종료",
    "epc_signing_delayed_again": "2027년 1분기 이후 본계약 추가 지연",
    "nuclear_construction_license": "원자력시설 건설허가 정식 발급",
    "financing_closed": "사업 금융조달 종결",
    "firm_long_lead_order": "주요 원전 기자재 확정 제작발주",
    "first_nuclear_concrete": "원자로 구조물 첫 콘크리트 타설",
}
POLAND_EPC_PRIORITY = {
    "epc_signed": 9, "epc_negotiations_terminated": 9,
    "nuclear_construction_license": 8, "financing_closed": 8,
    "epc_signing_delayed_again": 7, "first_nuclear_concrete": 7,
    "firm_long_lead_order": 6,
}
POLAND_EPC_DIRECT_FEEDS = (
    ("Westinghouse 공식 발표 피드", "https://info.westinghousenuclear.com/news/rss.xml"),
)
POLAND_EPC_QUERIES = (
    ("PEJ", "site:pej.pl Westinghouse Bechtel EPC umowa when:7d"),
    ("폴란드 정부", "site:gov.pl PEJ elektrownia jadrowa EPC when:7d"),
    ("Westinghouse", "site:info.westinghousenuclear.com Poland Westinghouse Bechtel AP1000 when:7d"),
    ("Bechtel", "site:bechtel.com Poland nuclear AP1000 EPC when:7d"),
)
POLAND_EPC_HISTORICAL_SOURCES = (
    "https://info.westinghousenuclear.com/news/westinghouse-bechtel-and-pej-agree-on-main-commercial-terms-to-deliver-first-polish-nuclear-power-plant",
    "https://info.westinghousenuclear.com/news/pej-and-westinghouse-begin-long-lead-item-procurement-process-for-polands-first-nuclear-power-plant",
)

SOURCES = [
    {"name": "Westinghouse strategic partnership", "url": "https://westinghousenuclear.com/strategic-partnership/press-releases/brookfield/"},
    {"name": "DOE Nuclear Energy", "url": "https://www.energy.gov/ne/articles/9-key-takeaways-president-trumps-executive-orders-nuclear-energy"},
]

SMR_OFFICIAL_SOURCES = [
    {
        "name": "과학기술정보통신부·정책브리핑",
        "url": "https://www.korea.kr/news/policyNewsView.do?newsId=148971747&pWiseMinistry=ministryNews&repCode=A00033&repCodeType=%EC%A0%95%EB%B6%80%EB%B6%80%EC%B2%98",
    },
]

WEC_RSS_QUERIES = [
    ("웨스팅하우스 지분·한국 뉴스", "웨스팅하우스 지분 인수 한국전력 산업통상부 한수원 when:7d"),
    ("웨스팅하우스 최신 지분율", "웨스팅하우스 지분율 5 10 7 20 의결권 이사회 when:7d"),
    ("웨스팅하우스 지분·해외 뉴스", "Westinghouse stake Korea KEPCO KHNP Brookfield Cameco when:7d"),
    ("웨스팅하우스 지분·공식입장 추적", "웨스팅하우스 산업통상부 한국전력 공식 발표 미확정 when:14d"),
]

WEC_OFFICIAL_DIRECT_SOURCES = [
    {
        "name": "Westinghouse",
        "url": "https://info.westinghousenuclear.com/news/u.s.-korea-framework-advances-deployment-of-westinghouse-nuclear-technology-in-the-united-states",
    },
    {
        "name": "Cameco",
        "url": "https://www.cameco.com/media/news/cameco-acknowledges-united-states-and-republic-of-korea-announcement-of-framework-for",
    },
]

SMR_RSS_QUERIES = [
    ("SMR 법·제도", "SMR 소형모듈원자로 특별법 시행령 과학기술정보통신부 연구개발특구 when:14d"),
    ("SMR 사업화·실증", "SMR 소형모듈원자로 상세설계 실증 사업화 민관 공동출자 SPC 특구 when:14d"),
    ("SMR 일정·예산", "SMR 2035 2027 상세설계 비경수형 건설 예산 상용화 when:30d"),
]

NUCLEAR_TERMS = [
    "westinghouse", "ap1000", "ap300", "nuclear reactor", "nuclear reactors", "new reactors", "nuclear power", "nuclear energy",
    "uranium", "nuclear fuel", "loan guarantee", "low-cost loans", "strategic partnership", "nuclear regulatory commission", "nrc",
    "data center", "data centers", "artificial intelligence", "ai race",
]
HIGH_IMPACT_TERMS = [
    "$80 billion", "80 billion", "$17.5 billion", "17.5 billion", "10 new reactors", "10 nuclear reactors", "at least $80 billion",
    "executive order", "president trump", "department of energy", "secretary of energy", "commerce", "u.s. government",
]

WEC_CORE = ["westinghouse", "웨스팅하우스", "wec"]
WEC_TRANSACTION = [
    "지분", "인수", "투자", "공동 인수", "공동인수", "출자", "주주", "경영 참여", "stake", "equity", "acquisition", "invest",
    "shareholder", "buyout", "ipo", "상장", "기업공개", "brookfield", "브룩필드", "cameco", "카메코", "kepco", "한국전력", "한전",
    "khnp", "한수원", "산업통상부", "산업부", "미국 정부", "u.s. government", "ap1000", "지식재산", "입찰 제한",
    "이사회", "의결권", "경영권", "board seat", "board representation", "voting right", "governance",
]
WEC_MATERIAL = [
    "공식 발표", "공식 확인", "공식 부인", "사실과 다르", "부인", "합의", "계약", "loi", "mou", "양해각서", "실사", "due diligence",
    "협상 개시", "협상 착수", "본협상", "우선협상", "term sheet", "텀시트", "취득", "매각", "지분율", "인수가격", "매각가격",
    "출자액", "투자금", "경영권", "이사회", "의결권", "voting rights", "cfius", "nrc", "승인", "인가", "사업권", "설계권",
    "조달권", "시공권", "입찰 제한", "지식재산권", "상장 신청", "ipo filing", "ipo 신청",
]
WEC_COMMENTARY_OR_MARKET = [
    "고차방정식", "열쇠", "주식인가", "사업인가", "전망", "분석", "진단", "수혜", "들썩", "특징주", "상승세", "주목", "기대",
    "논란", "평가", "급등", "급락", "상승", "하락", "마감", "장중", "주가", "투자심리", "테마", "관련주",
]
WEC_STRONG_EXECUTION = [
    "공식", "합의", "계약", "loi", "mou", "양해각서", "실사", "due diligence", "협상 개시", "협상 착수", "본협상", "우선협상",
    "term sheet", "텀시트", "취득", "매각", "지분율", "인수가격", "매각가격", "출자액", "투자금", "cfius", "nrc", "승인", "인가",
    "사업권", "설계권", "조달권", "시공권", "지식재산권",
]
WEC_OFFICIAL_OUTLETS = ["산업통상부", "정책브리핑", "한국전력", "한수원", "kepco", "khnp", "westinghouse", "cameco", "brookfield"]

SMR_CORE = ["smr", "소형모듈원자로", "소형모듈원전", "소형 모듈 원자로", "소형 모듈 원전"]
SMR_MATERIAL = [
    "특별법", "시행령", "제정", "시행", "기본계획", "시행계획", "촉진위원회", "예산", "지원금", "출자", "공동출자", "공동 출자",
    "spc", "특수목적법인", "상세설계", "실증", "사업화", "연구개발특구", "특구", "건설", "상용화", "착수", "승인", "허가",
    "공모", "선정", "협약", "수주", "핵연료 공급망", "핵연료 공급계약", "표준설계인가", "표준설계승인", "건설허가",
    "주기기", "epc", "발주", "계약", "전문인력", "규제 개선", "비경수형", "경수형",
]
SMR_STRONG = [
    "특별법", "시행령", "시행", "기본계획", "시행계획", "예산", "출자", "공동출자", "공동 출자", "spc", "특수목적법인",
    "상세설계", "실증", "사업화", "연구개발특구", "특구", "표준설계인가", "표준설계승인", "건설허가", "핵연료 공급계약",
    "주기기", "epc", "발주", "계약", "건설", "상용화", "착수", "승인", "허가", "공모", "선정", "협약",
]
SMR_COMMENTARY_OR_MARKET = ["전망", "분석", "진단", "수혜", "특징주", "급등", "급락", "상승", "하락", "주가", "테마", "관련주", "기대감"]
SMR_OFFICIAL_OUTLETS = [
    "과학기술정보통신부", "과기정통부", "정책브리핑", "대한민국 정책브리핑", "국가법령정보센터", "법제처",
    "산업통상부", "기후에너지환경부", "한국원자력연구원", "한국수력원자력", "한수원", "원자력안전위원회",
]
SMR_SIGNALS = [
    "특별법", "시행령", "시행", "2035", "2030년대", "2027", "상세설계", "공동출자", "공동 출자", "spc", "특수목적법인",
    "연구개발특구", "특구", "실증", "사업화", "비경수형", "경수형", "핵연료 공급망", "핵연료 공급계약", "촉진위원회",
    "기본계획", "시행계획", "표준설계인가", "표준설계승인", "건설허가", "주기기", "epc", "발주", "계약",
]

SOURCE_LABELS = {
    "Westinghouse strategic partnership": "Westinghouse 공식 전략 파트너십 발표",
    "DOE Nuclear Energy": "미국 에너지부 원전정책 공식자료",
}
TERM_LABELS = {
    "$80 billion": "최소 800억 달러 규모", "80 billion": "800억 달러", "$17.5 billion": "175억 달러", "17.5 billion": "175억 달러",
    "10 new reactors": "신규 원전 10기", "10 nuclear reactors": "원전 10기", "at least $80 billion": "최소 800억 달러",
    "executive order": "행정명령", "president trump": "트럼프 대통령", "department of energy": "미국 에너지부",
    "secretary of energy": "미국 에너지부 장관", "commerce": "상무부", "u.s. government": "미국 정부", "westinghouse": "Westinghouse",
    "ap1000": "AP1000", "ap300": "AP300", "nuclear reactor": "원자로", "nuclear reactors": "원자로", "new reactors": "신규 원전",
    "nuclear power": "원전", "nuclear energy": "원자력 에너지", "uranium": "우라늄", "nuclear fuel": "핵연료", "loan guarantee": "대출보증",
    "low-cost loans": "저리 대출", "strategic partnership": "전략적 파트너십", "nuclear regulatory commission": "미 원자력규제위원회",
    "nrc": "미 원자력규제위원회", "data center": "데이터센터", "data centers": "데이터센터", "artificial intelligence": "인공지능", "ai race": "AI 경쟁",
}


def now_kst() -> dt.datetime:
    return dt.datetime.now(tz=KST)


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    value = re.sub(r"<script\b.*?</script>", " ", value, flags=re.I | re.S)
    value = re.sub(r"<style\b.*?</style>", " ", value, flags=re.I | re.S)
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def fetch_text(url: str) -> str:
    text, error = shared_fetch_text(
        url,
        "KHS-nuclear-policy-watch contact=github-actions",
        timeout=20,
        attempts=2,
    )
    if error is not None or text is None:
        raise RuntimeError(error or "empty response")
    return text


def parse_date(text: str) -> dt.datetime | None:
    patterns = [
        (r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},\s+20\d{2}\b", ("%B %d, %Y", "%b %d, %Y")),
        (r"\b20\d{2}-\d{2}-\d{2}\b", ("%Y-%m-%d",)),
        (r"\b20\d{2}\.\s*\d{1,2}\.\s*\d{1,2}\.?\b", ("%Y.%m.%d", "%Y. %m. %d.")),
    ]
    for pattern, formats in patterns:
        match = re.search(pattern, text, re.I)
        if not match:
            continue
        candidate = re.sub(r"\s+", " ", match.group(0)).strip()
        for fmt in formats:
            try:
                return dt.datetime.strptime(candidate, fmt).replace(tzinfo=KST)
            except ValueError:
                pass
    return None


def title_from_text(text: str, fallback: str) -> str:
    match = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.I | re.S)
    return clean_text(match.group(1)) if match else fallback


def collect_direct_items(now: dt.datetime) -> list[dict]:
    items: list[dict] = []
    for source in SOURCES:
        try:
            raw = fetch_text(source["url"])
        except Exception as exc:
            print(f"nuclear_source_error={source['name']} {exc}")
            continue
        title = title_from_text(raw, source["name"])
        body = clean_text(raw)
        published = parse_date(body)
        if published and (now - published).total_seconds() / 3600 > MAX_SOURCE_AGE_HOURS:
            continue
        haystack = f"{title} {body}".lower()
        matched = [term for term in NUCLEAR_TERMS + HIGH_IMPACT_TERMS if term.lower() in haystack]
        if not any(term in matched for term in NUCLEAR_TERMS) or not any(term in matched for term in HIGH_IMPACT_TERMS):
            continue
        fingerprint = hashlib.sha256(f"{DIRECT_FINGERPRINT_VERSION}|{source['name']}|{title}|{source['url']}".encode("utf-8")).hexdigest()[:16]
        items.append({
            "kind": "direct_official", "fingerprint": fingerprint, "source": source["name"], "title": title, "link": source["url"],
            "published_kst": published.isoformat() if published else "확인 불가", "matched": sorted(set(matched))[:12],
        })
    return items


def _google_news_url(query: str) -> str:
    return "https://news.google.com/rss/search?q=" + urllib.parse.quote_plus(query) + "&hl=ko&gl=KR&ceid=KR:ko"


def _clean_rss_title(title: str) -> str:
    return re.sub(r"\s+-\s+[^-]{2,80}$", "", clean_text(title)).strip()


def _is_official_outlet(outlet: str) -> bool:
    low = (outlet or "").lower()
    return any(term.lower() in low for term in WEC_OFFICIAL_OUTLETS)


def _has_numeric_terms(title: str) -> bool:
    return bool(re.search(r"(?:\$|달러|원|억원|조원|%|퍼센트).*?\d|\d[\d,.]*\s*(?:억달러|달러|억원|조원|%)", title.lower()))


def _wec_state_facts(title: str, outlet: str = "") -> tuple[str, ...]:
    low = title.lower()
    facts: list[str] = []

    # 지분 범위는 단일 퍼센트보다 먼저 정규화한다.
    range_spans: list[tuple[int, int]] = []
    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:~|∼|–|—|-)\s*(\d+(?:\.\d+)?)\s*%", low):
        facts.append(f"stake_range:{match.group(1)}~{match.group(2)}")
        range_spans.append(match.span())

    scrubbed = low
    for start, end in reversed(range_spans):
        scrubbed = scrubbed[:start] + " " * (end - start) + scrubbed[end:]

    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*%?\s*\+\s*(?:α|알파|alpha)", scrubbed):
        facts.append(f"stake:{match.group(1)}+alpha")
        scrubbed = scrubbed.replace(match.group(0), " ")

    # '한국 20% 요구, 미국 7% 고수/제시'처럼 양측 숫자가 함께 나오는 경우는
    # 협상 양쪽의 상태값을 별도 슬롯으로 보존한다.
    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*%\s*(?:이상\s*)?(?:요구|목표|원해|희망)", scrubbed):
        facts.append(f"stake_korea_request:{match.group(1)}")
    for match in re.finditer(r"(?:미국(?:측)?[^\d%]{0,30})?(\d+(?:\.\d+)?)\s*%\s*(?:고수|제시|상한)", scrubbed):
        facts.append(f"stake_us_offer:{match.group(1)}")

    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*%", scrubbed):
        facts.append(f"stake:{match.group(1)}")

    # 양측 요구/제시로 역할이 명시된 숫자는 일반 지분 숫자로 이중 저장하지 않는다.
    if any(fact.startswith(("stake_korea_request:", "stake_us_offer:")) for fact in facts):
        facts = [fact for fact in facts if not fact.startswith("stake:")]

    # 지분과 직접 연결된 가격·출자액만 상태값으로 사용한다.
    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*(억|조)\s*달러", low):
        facts.append(f"price:{match.group(1)}{match.group(2)}달러")
    if "ipo" in low and ("할인" in low or "discount" in low):
        facts.append("pricing:ipo_discount")

    if "이사회" in low or "board seat" in low or "board representation" in low:
        # '진입 노린다/추진/가능/목표/검토'는 권리 확보가 아니라 협상 기대다.
        # 물질적 상태 변화는 실제 지명권·이사회석 확보 또는 명시적 제한이 확인될 때만 만든다.
        speculative_board = any(term in low for term in (
            "노린", "추진", "목표", "가능", "관심", "검토", "협의", "협상",
            "aim", "seek", "seeking", "target", "possible", "consider", "negotiat",
        ))
        if any(term in low for term in ("어려", "불가", "못해", "힘들", "부담", "difficult", "unlikely", "reluctant")):
            facts.append("governance:board_limited")
        elif any(term in low for term in (
            "확보", "합의", "선임", "지명권", "진입 확정",
            "secured", "agreed", "appointed", "appointment right", "nomination right",
        )) and not speculative_board:
            facts.append("governance:board")
    if "의결권" in low or "voting right" in low:
        facts.append("governance:voting_possible")

    if any(term in low for term in ("사실과 다르", "공식 부인", "부인", "정해진 바 없", "미확정", "not confirmed", "not decided")):
        facts.append("status:unconfirmed")
    elif any(term in low for term in ("최종 확정", "공식 확정", "확정 발표", "signed agreement", "officially confirmed")):
        facts.append("status:confirmed")
    elif any(term in low for term in ("non-binding", "nonbinding", "비구속")):
        facts.append("status:framework_nonbinding")

    if any(term in low for term in ("subject to definitive agreements", "definitive agreements", "final negotiations", "최종 계약 필요", "본계약 후속")):
        facts.append("stage:definitive_agreement_pending")
    elif any(term in low for term in ("실사", "due diligence")):
        facts.append("stage:due_diligence")
    elif any(term in low for term in ("loi", "mou", "양해각서", "term sheet", "텀시트")):
        facts.append("stage:pre_contract")
    elif any(term in low for term in ("본협상", "협상 개시", "협상 착수", "협의 중", "협의중", "negotiat")):
        facts.append("stage:negotiation")
    elif any(term in low for term in ("계약 체결", "합의 체결", "취득 완료", "인수 완료")):
        facts.append("stage:contracted")

    if any(term in low for term in ("due diligence", "실사 필요")) and not any(term in low for term in ("due diligence completed", "실사 완료")):
        facts.append("approval:due_diligence_pending")
    if any(term in low for term in ("regulatory approvals", "regulatory approval", "규제 승인 필요")):
        facts.append("approval:regulatory_pending")
    if any(term in low for term in ("corporate approvals", "corporate approval", "회사 승인 필요")):
        facts.append("approval:corporate_pending")
    if any(term in low for term in ("cornerstone equity investment", "potential equity investment")):
        facts.append("transaction:cornerstone_equity")

    return tuple(sorted(dict.fromkeys(facts)))


def _is_material_westinghouse(title: str, outlet: str = "") -> bool:
    low = title.lower()
    if not (any(term in low for term in WEC_CORE) and any(term in low for term in WEC_TRANSACTION)):
        return False

    facts = _wec_state_facts(title, outlet)
    if _is_official_outlet(outlet):
        # 공식 출처는 미확정·부인·확정·계약단계처럼 실제 상태를 말할 때만 통과.
        return bool(facts) or any(term in low for term in ("공식 발표", "공식 확인", "사실과 다르"))

    # 시장반응 기사에서 나온 6%·7% 등은 주가 등락률일 수 있으므로,
    # 지분율·계약·실사·가격 등 강한 거래상태 표현이 같이 있을 때만 통과시킨다.
    if any(term in low for term in WEC_COMMENTARY_OR_MARKET):
        return bool(facts) and any(term in low for term in WEC_STRONG_EXECUTION)

    # '지분율 줄다리기', '검토', '논란'처럼 숫자·거버넌스·계약단계가 없는
    # 일반 서술은 새로운 사건 상태가 아니다.
    return bool(facts)


def _self_test_material_filter() -> None:
    if _is_material_westinghouse("[특징주] 한전, 웨스팅하우스 지분투자설에 6%대 급등 마감", "연합뉴스"):
        raise RuntimeError("Westinghouse market-reaction filter regression")
    if _is_material_westinghouse("한전, 웨스팅하우스 지분확보설에 장중 7%대 급등", "연합뉴스"):
        raise RuntimeError("Westinghouse intraday-price filter regression")
    if not _is_material_westinghouse("한국전력, 웨스팅하우스 지분 인수 실사 착수…지분율 10% 협상", "연합뉴스"):
        raise RuntimeError("Westinghouse execution-state filter regression")
    if not _is_material_westinghouse("웨스팅하우스 지분 공동인수 보도는 사실과 다르다", "산업통상부"):
        raise RuntimeError("Westinghouse official-state filter regression")
    if _is_material_westinghouse("원전 투자 앞둔 정부, 미국과 웨스팅하우스 지분율 줄다리기", "news.sbs.co.kr"):
        raise RuntimeError("Westinghouse generic-stake-wording regression")
    if not _is_material_westinghouse("웨스팅하우스 지분 5~10% 인수…의결권 가능", "한국경제"):
        raise RuntimeError("Westinghouse concrete-stake-range regression")
    if _is_material_westinghouse("시공 넘어 경영 참여로… 韓 기업, 웨스팅하우스 이사회 진입 노린다", "IT조선"):
        raise RuntimeError("Westinghouse speculative-board-headline must not trigger material state change")
    if not _is_material_westinghouse("Westinghouse 공식 한국 측 이사회 지명권 확보 합의", "Westinghouse"):
        raise RuntimeError("Westinghouse confirmed-board-right must remain material")
    official_framework = _wec_state_key(
        "Westinghouse 공식 한국 지분 5~10% cornerstone equity investment terms non-binding subject to definitive agreements due diligence corporate approvals regulatory approvals",
        "Westinghouse",
    )
    for expected_fact in (
        "stake_range:5~10",
        "status:framework_nonbinding",
        "stage:definitive_agreement_pending",
        "approval:due_diligence_pending",
        "approval:corporate_pending",
        "approval:regulatory_pending",
        "transaction:cornerstone_equity",
    ):
        if expected_fact not in official_framework:
            raise RuntimeError(f"Westinghouse official framework parsing regression: {expected_fact} missing from {official_framework}")
    wec_a = _wec_state_key("웨스팅하우스 지분 5~10% 인수…의결권 가능", "한국경제")
    wec_b = _wec_state_key("웨스팅하우스 지분 5∼10% 협의, 의결권 행사 가능", "뉴시스")
    if wec_a != wec_b:
        raise RuntimeError(f"Westinghouse same-event semantic dedupe regression: {wec_a} != {wec_b}")
    alpha_state = _wec_state_key("韓 웨스팅하우스 지분 투자 7+α 타진 중…이사회 진입 어려울 듯", "한국경제")
    if "stake:7+alpha" not in alpha_state or "governance:board_limited" not in alpha_state:
        raise RuntimeError(f"Westinghouse alpha-stake parsing regression: {alpha_state}")
    split_state = _wec_state_key("웨스팅하우스 지분율 20% 요구에 미국은 7% 고수", "연합뉴스")
    if "stake_korea_request:20" not in split_state or "stake_us_offer:7" not in split_state:
        raise RuntimeError(f"Westinghouse bilateral-stake parsing regression: {split_state}")
    if _is_material_smr("[특징주] SMR 관련주 급등", "언론사"):
        raise RuntimeError("SMR market-reaction filter regression")
    if not _is_material_smr("SMR 특별법·시행령 11일 시행…민관 공동출자 지원", "정책브리핑"):
        raise RuntimeError("SMR policy-state filter regression")
    law_a = _smr_state_key("SMR 특별법 11일 시행, 정부는 2035년까지 경수형 상용화 목표", False)
    law_b = _smr_state_key("SMR 개발·상용화 속도 낸다…SMR 특별법·시행령 오늘 시행", False)
    if law_a != law_b:
        raise RuntimeError("SMR same-event article dedupe regression")
    budget_a = _smr_state_key("SMR 실증 예산 1,000억원 확정", True)
    budget_b = _smr_state_key("SMR 실증 예산 2,000억원 확정", True)
    if budget_a == budget_b:
        raise RuntimeError("SMR budget-state change regression")
    reported_only = [
        {"official": False, "published_utc": "2026-09-20T06:00:00+00:00", "title": "언론 보도"},
    ]
    if _select_smr_state_candidate(reported_only) is not None:
        raise RuntimeError("SMR reported-only evidence must not trigger alert regression")
    mixed_evidence = [
        {
            "official": False,
            "published_utc": "2026-09-20T06:00:00+00:00",
            "title": "새 기사",
            "event_family": "budget",
        },
        {
            "official": True,
            "published_utc": "2026-09-20T05:30:00+00:00",
            "title": "SMR 실증 예산안 1,000억원 정부안 확정",
            "event_family": "budget",
        },
    ]
    selected = _select_smr_state_candidate(mixed_evidence)
    if not selected or not selected.get("official"):
        raise RuntimeError("SMR official-state selection regression")
    support_only = [
        {
            "official": True,
            "published_utc": "2026-09-20T06:10:00+00:00",
            "title": "SMR 특별법 시행…표준설계인가·건설허가 지원체계 마련",
            "event_family": "standard_design_approval",
        }
    ]
    if _select_smr_state_candidate(support_only) is not None:
        raise RuntimeError("SMR support-only wording must not become approval-state alert")
    schedule_change = [
        {
            "official": True,
            "published_utc": "2026-09-20T06:20:00+00:00",
            "title": "i-SMR 표준설계인가 2028년 신청 예정",
            "event_family": "standard_design_approval",
        }
    ]
    if _select_smr_state_candidate(schedule_change) is None:
        raise RuntimeError("SMR official approval-schedule change must remain alertable")


def _wec_status(title: str, outlet: str = "") -> str:
    low = title.lower()
    if any(term in low for term in ("사실과 다르", "공식 부인", "부인", "denies", "not true")):
        return "공식 부인·정정" if _is_official_outlet(outlet) or "공식" in low else "부인 보도"
    if any(term in low for term in ("non-binding", "nonbinding", "비구속")) and any(term in low for term in ("definitive agreement", "final negotiation", "최종 계약", "본계약")):
        return "공식 프레임워크·최종계약 미체결"
    if any(term in low for term in ("계약", "합의", "agreement", "contract")):
        return "계약·합의 단계"
    if any(term in low for term in ("loi", "mou", "양해각서", "term sheet", "텀시트")):
        return "LOI·MOU·텀시트 단계"
    if any(term in low for term in ("실사", "due diligence")):
        return "실사 단계"
    if any(term in low for term in ("협상 개시", "협상 착수", "본협상", "우선협상")):
        return "협상 단계"
    if any(term in low for term in ("취득", "매각", "인수 확정", "투자 확정")):
        return "지분 거래 확정 신호"
    if any(term in low for term in ("cfius", "nrc", "승인", "인가")):
        return "규제·승인 단계"
    if any(term in low for term in ("사업권", "설계권", "조달권", "시공권", "입찰 제한", "지식재산권")):
        return "사업권·지식재산 조건 변화"
    if any(term in low for term in ("지분율", "인수가격", "매각가격", "출자액", "투자금")) or _has_numeric_terms(title):
        return "지분율·가격 등 거래조건 변화"
    if _is_official_outlet(outlet):
        return "공식 입장 변화"
    return "새 물질적 조건 확인"


def _wec_numbers(title: str) -> tuple[str, ...]:
    found = re.findall(r"\d[\d,.]*(?:\s*)?(?:%|퍼센트|억달러|달러|억원|조원|원)", title, flags=re.I)
    return tuple(dict.fromkeys(re.sub(r"\s+", "", value) for value in found))[:6]


def _wec_state_key(title: str, outlet: str = "") -> str:
    facts = _wec_state_facts(title, outlet)
    return "|".join(facts) if facts else "no-concrete-state"


def _wec_fact_slot(fact: str) -> str:
    if fact.startswith("stake:"):
        return "stake_current"
    if fact.startswith("stake_range:"):
        return "stake_range"
    if fact.startswith("stake_korea_request:"):
        return "stake_korea_request"
    if fact.startswith("stake_us_offer:"):
        return "stake_us_offer"
    if fact.startswith("governance:board"):
        return "board"
    if fact.startswith("governance:voting"):
        return "voting"
    if fact.startswith("status:"):
        return "status"
    if fact.startswith("stage:"):
        return "stage"
    if fact.startswith(("price:", "pricing:")):
        return "pricing"
    if fact.startswith("approval:due_diligence"):
        return "due_diligence"
    if fact.startswith("approval:regulatory"):
        return "regulatory_approval"
    if fact.startswith("approval:corporate"):
        return "corporate_approval"
    if fact.startswith("transaction:"):
        return "transaction_type"
    return fact


def _wec_merge_state(previous_key: str, current_key: str) -> tuple[bool, str]:
    previous_facts = [x for x in (previous_key or "").split("|") if x and x != "no-concrete-state"]
    current_facts = [x for x in (current_key or "").split("|") if x and x != "no-concrete-state"]

    previous_by_slot = {_wec_fact_slot(fact): fact for fact in previous_facts}
    current_by_slot = {_wec_fact_slot(fact): fact for fact in current_facts}

    changed = any(previous_by_slot.get(slot) != fact for slot, fact in current_by_slot.items())
    merged = dict(previous_by_slot)
    merged.update(current_by_slot)
    merged_key = "|".join(sorted(merged.values())) if merged else "no-concrete-state"
    return changed, merged_key


def collect_westinghouse_stake_items(now: dt.datetime) -> list[dict]:
    rows: list[dict] = []
    seen_story: set[str] = set()

    for source in WEC_OFFICIAL_DIRECT_SOURCES:
        try:
            raw = fetch_text(source["url"])
        except Exception as exc:
            print(f"westinghouse_official_error={source['name']} {exc}")
            continue
        body = clean_text(raw)
        low = body.lower()
        if "westinghouse" not in low or not any(term in low for term in ["5% and 10%", "5% to 10%", "5%~10%", "5-10%", "potential equity investment", "cornerstone equity investment"]):
            continue
        published = parse_date(body) or now
        if (now - published).total_seconds() / 3600 > WEC_MAX_SOURCE_AGE_HOURS:
            continue
        normalized_parts = [f"{source['name']} 공식 한국 Westinghouse 지분투자"]
        if any(term in low for term in ["5% and 10%", "5% to 10%", "5%~10%", "5-10%"]):
            normalized_parts.append("지분 5~10%")
        if "cornerstone equity investment" in low:
            normalized_parts.append("cornerstone equity investment")
        elif "potential equity investment" in low:
            normalized_parts.append("potential equity investment")
        if "non-binding" in low or "nonbinding" in low:
            normalized_parts.append("terms non-binding")
        if "subject to definitive agreements" in low or "definitive agreements" in low or "final negotiations" in low:
            normalized_parts.append("definitive agreements pending")
        if "due diligence" in low:
            normalized_parts.append("due diligence")
        if "corporate approvals" in low or "corporate approval" in low:
            normalized_parts.append("corporate approvals")
        if "regulatory approvals" in low or "regulatory approval" in low:
            normalized_parts.append("regulatory approvals")
        normalized = " ".join(normalized_parts)
        state_text = normalized
        story_key = f"official|{source['name'].lower()}|2026-09-30|westinghouse-equity-framework"
        if story_key in seen_story:
            continue
        seen_story.add(story_key)
        pub_utc = published.astimezone(UTC)
        rows.append({
            "kind": "westinghouse_stake",
            "source": source["name"],
            "title": normalized,
            "link": source["url"],
            "published_kst": pub_utc.astimezone(KST).isoformat(timespec="seconds"),
            "published_utc": pub_utc.isoformat(timespec="seconds"),
            "state_key": _wec_state_key(state_text, source["name"]),
            "status": _wec_status(state_text, source["name"]),
            "matched": ["westinghouse", "stake", "korea", "official", "5~10", "non-binding"],
            "official": True,
        })

    for source_name, query in WEC_RSS_QUERIES:
        try:
            root = ET.fromstring(fetch_text(_google_news_url(query)))
        except Exception as exc:
            print(f"westinghouse_rss_error={source_name} {exc}")
            continue
        for node in root.findall(".//item"):
            title = _clean_rss_title(node.findtext("title") or "")
            link = clean_text(node.findtext("link") or "")
            source_node = node.find("source")
            outlet = clean_text(source_node.text if source_node is not None and source_node.text else source_name)
            pub_text = clean_text(node.findtext("pubDate") or "")
            if not title or not link or not _is_material_westinghouse(title, outlet):
                continue
            try:
                published = parsedate_to_datetime(pub_text)
                if published.tzinfo is None:
                    published = published.replace(tzinfo=UTC)
                published = published.astimezone(UTC)
            except Exception:
                published = now.astimezone(UTC)
            if (now.astimezone(UTC) - published).total_seconds() / 3600 > WEC_MAX_SOURCE_AGE_HOURS:
                continue
            story_key = f"{title.lower()}|{outlet.lower()}"
            if story_key in seen_story:
                continue
            seen_story.add(story_key)
            rows.append({
                "kind": "westinghouse_stake", "source": outlet or source_name, "title": title[:500], "link": link,
                "published_kst": published.astimezone(KST).isoformat(timespec="seconds"), "published_utc": published.isoformat(timespec="seconds"),
                "state_key": _wec_state_key(title, outlet), "status": _wec_status(title, outlet), "matched": ["westinghouse", "stake", "korea"],
                "official": _is_official_outlet(outlet),
            })
    rows.sort(key=lambda item: item.get("published_utc", ""), reverse=True)
    return rows[:20]


def _is_smr_official_outlet(outlet: str) -> bool:
    low = (outlet or "").lower()
    return any(term.lower() in low for term in SMR_OFFICIAL_OUTLETS)


def _is_material_smr(text: str, outlet: str = "") -> bool:
    low = text.lower()
    if not any(term in low for term in SMR_CORE):
        return False
    if any(term in low for term in SMR_COMMENTARY_OR_MARKET):
        return any(term in low for term in SMR_STRONG)
    if _is_smr_official_outlet(outlet):
        return any(term in low for term in SMR_MATERIAL)
    return any(term in low for term in SMR_STRONG)


def _smr_status(text: str) -> str:
    low = text.lower()
    # 구체 인허가·계약 상태를 일반적인 "건설"보다 먼저 판별한다.
    if "표준설계인가" in low or "표준설계승인" in low:
        return "표준설계인가"
    if "건설허가" in low:
        return "건설허가"
    if "핵연료 공급계약" in low or ("핵연료" in low and "계약" in low):
        return "핵연료 공급망·계약"
    if ("주기기" in low or "epc" in low) and any(term in low for term in ("발주", "계약", "수주", "우선협상", "선정")):
        return "주기기·EPC 발주"
    if "특별법" in low and ("시행" in low or "시행령" in low):
        return "특별법·시행령 시행"
    if "기본계획" in low or "시행계획" in low:
        return "기본계획·시행계획"
    if "상세설계" in low and ("착수" in low or "2027" in low):
        return "상세설계 착수 일정"
    if "공동출자" in low or "공동 출자" in low or "spc" in low or "특수목적법인" in low:
        return "민관 공동출자·사업화 구조"
    if "연구개발특구" in low or "특구" in low:
        return "SMR 연구개발특구"
    if "예산" in low or "지원금" in low:
        return "예산·재정지원"
    if "실증" in low:
        return "실증 지원"
    if "상용화" in low or "건설" in low:
        return "상용화·건설 일정"
    return "SMR 정책 상태변화"


def _smr_signals(text: str) -> list[str]:
    low = text.lower()
    found = [term for term in SMR_SIGNALS if term.lower() in low]
    years = re.findall(r"20(?:2\d|3\d)(?:년대|년)?", text)
    return list(dict.fromkeys(found + years))[:12]


def _smr_event_family(text: str) -> str:
    status = _smr_status(text)
    return {
        "특별법·시행령 시행": "law_decree",
        "기본계획·시행계획": "basic_plan",
        "상세설계 착수 일정": "detailed_design",
        "민관 공동출자·사업화 구조": "joint_venture",
        "SMR 연구개발특구": "special_zone",
        "예산·재정지원": "budget",
        "실증 지원": "demonstration",
        "핵연료 공급망·계약": "nuclear_fuel",
        "표준설계인가": "standard_design_approval",
        "건설허가": "construction_permit",
        "주기기·EPC 발주": "epc_major_equipment",
        "상용화·건설 일정": "commercialization",
    }.get(status, "other")


def _smr_material_facts(text: str, family: str) -> list[str]:
    """기사 문구가 아니라 실제 상태를 바꾸는 구조화 사실만 상태키에 넣는다."""
    low = text.lower()
    facts: list[str] = []

    # 동일 법 시행을 기사별 목표연도·매체 표현 차이로 다시 알리지 않는다.
    if family == "law_decree":
        return ["effective"]

    stage_terms = [
        ("공포", "promulgated"),
        ("시행", "effective"),
        ("수립 착수", "planning_started"),
        ("착수", "started"),
        ("신청", "applied"),
        ("접수", "filed"),
        ("공모", "tender_open"),
        ("우선협상", "preferred_bidder"),
        ("선정", "selected"),
        ("지정", "designated"),
        ("의결", "approved"),
        ("승인", "approved"),
        ("인가", "approved"),
        ("허가", "permitted"),
        ("체결", "contracted"),
        ("계약", "contracted"),
        ("확정", "confirmed"),
        ("편성", "budgeted"),
        ("배정", "allocated"),
    ]
    for needle, label in stage_terms:
        if needle in low and label not in facts:
            facts.append(label)

    money = re.findall(
        r"\d[\d,.]*(?:\s*)?(?:조원|억원|만원|원|억\s*원|조\s*원|억달러|만달러|달러)",
        text,
        flags=re.I,
    )
    facts.extend(f"money:{re.sub(r'\s+', '', value)}" for value in dict.fromkeys(money))

    quantities = re.findall(r"\d[\d,.]*(?:\s*)?(?:기|MW|GW|MWe|GWe)", text, flags=re.I)
    facts.extend(f"qty:{re.sub(r'\s+', '', value)}" for value in dict.fromkeys(quantities))

    if family in {"special_zone", "demonstration", "construction_permit", "commercialization"}:
        regions = [
            "부산", "기장", "경주", "울산", "대전", "세종", "충북", "충남", "전북", "전남",
            "경북", "경남", "강원", "제주", "서울", "인천", "광주", "대구",
        ]
        facts.extend(f"region:{region}" for region in regions if region in text)

    if family in {"basic_plan", "detailed_design", "standard_design_approval", "construction_permit", "commercialization"}:
        years = re.findall(r"20(?:2\d|3\d)(?:년대|년)?", text)
        facts.extend(f"year:{year}" for year in dict.fromkeys(years))

    return facts or ["state_present"]


def _smr_state_key(text: str, official: bool) -> str:
    # official/reported, 기사 제목, 매체, URL은 증거 수준일 뿐 사건 상태 식별자에 넣지 않는다.
    family = _smr_event_family(text)
    facts = _smr_material_facts(text, family)
    return f"{family}|{'|'.join(facts)}"


def collect_smr_policy_items(now: dt.datetime) -> list[dict]:
    rows: list[dict] = []
    seen_story: set[str] = set()

    for source in SMR_OFFICIAL_SOURCES:
        try:
            raw = fetch_text(source["url"])
        except Exception as exc:
            print(f"smr_official_error={source['name']} {exc}")
            continue
        title = title_from_text(raw, source["name"])
        body = clean_text(raw)
        text = f"{title} {body}"
        published = parse_date(body)
        if not _is_material_smr(text, source["name"]):
            continue
        if published and (now - published).total_seconds() / 3600 > MAX_SOURCE_AGE_HOURS:
            continue
        pub_utc = published.astimezone(UTC) if published else now.astimezone(UTC)
        rows.append({
            "kind": "smr_policy", "source": source["name"], "title": title[:500], "link": source["url"],
            "published_kst": pub_utc.astimezone(KST).isoformat(timespec="seconds"), "published_utc": pub_utc.isoformat(timespec="seconds"),
            "status": _smr_status(text), "event_family": _smr_event_family(text),
            "state_key": _smr_state_key(text, True), "signals": _smr_signals(text), "official": True,
        })

    for source_name, query in SMR_RSS_QUERIES:
        try:
            root = ET.fromstring(fetch_text(_google_news_url(query)))
        except Exception as exc:
            print(f"smr_rss_error={source_name} {exc}")
            continue
        for node in root.findall(".//item"):
            title = _clean_rss_title(node.findtext("title") or "")
            link = clean_text(node.findtext("link") or "")
            source_node = node.find("source")
            outlet = clean_text(source_node.text if source_node is not None and source_node.text else source_name)
            pub_text = clean_text(node.findtext("pubDate") or "")
            if not title or not link or not _is_material_smr(title, outlet):
                continue
            try:
                published = parsedate_to_datetime(pub_text)
                if published.tzinfo is None:
                    published = published.replace(tzinfo=UTC)
                published = published.astimezone(UTC)
            except Exception:
                published = now.astimezone(UTC)
            if (now.astimezone(UTC) - published).total_seconds() / 86400 > 30:
                continue
            story_key = f"{title.lower()}|{outlet.lower()}"
            if story_key in seen_story:
                continue
            seen_story.add(story_key)
            official = _is_smr_official_outlet(outlet)
            rows.append({
                "kind": "smr_policy", "source": outlet or source_name, "title": title[:500], "link": link,
                "published_kst": published.astimezone(KST).isoformat(timespec="seconds"), "published_utc": published.isoformat(timespec="seconds"),
                "status": _smr_status(title), "event_family": _smr_event_family(title),
                "state_key": _smr_state_key(title, official), "signals": _smr_signals(title), "official": official,
            })

    def score(item: dict) -> tuple[str, int, int]:
        return (item.get("published_utc", ""), 1 if item.get("official") else 0, len(item.get("signals") or []))

    rows.sort(key=score, reverse=True)
    return rows[:20]


def _is_actionable_smr_state(item: dict) -> bool:
    """단순 언급·법 설명이 아니라 실제 단계/일정/금액이 움직인 공식 상태만 통과시킨다."""
    family = str(item.get("event_family") or "")
    title = str(item.get("title") or "")
    low = title.lower()

    if family == "law_decree":
        return True

    # 정책·제도 문서가 인가/허가/계약을 '지원한다'고 설명한 것만으로
    # 인가·허가·계약 완료 상태로 오인하지 않는다.
    support_only = any(term in low for term in ("지원", "근거", "절차", "제도", "촉진", "지원체계"))
    actual_verbs = any(
        term in low
        for term in (
            "확정", "의결", "공고", "공모", "착수", "신청", "접수", "체결", "서명",
            "선정", "지정", "설립", "출자액", "지분", "주주", "배정", "편성",
            "획득", "발급", "취득", "완료", "가동", "착공", "수주", "발주",
        )
    )
    has_schedule = bool(re.search(r"20(?:2\d|3\d)(?:년대|년)?", title)) and any(
        term in low for term in ("일정", "목표", "예정", "계획", "착수")
    )
    has_money = bool(
        re.search(r"\d[\d,.]*\s*(?:조원|억원|만원|원|억\s*원|조\s*원|억달러|만달러|달러)", title, re.I)
    )

    if family == "basic_plan":
        return any(term in low for term in ("수립 착수", "수립에 착수", "수립 완료", "수립 확정", "기본계획 확정", "기본계획 의결")) or has_schedule

    if family == "detailed_design":
        return any(term in low for term in ("상세설계 착수", "상세설계 계약", "상세설계 용역", "사업자 선정", "공모")) or has_schedule

    if family == "joint_venture":
        return any(term in low for term in ("법인 설립", "spc 설립", "특수목적법인 설립", "출자 확정", "출자액", "지분", "주주")) or (has_money and actual_verbs)

    if family == "special_zone":
        if any(term in low for term in ("지정 추진", "지정 검토", "지정 계획", "지정 예정")) and not has_schedule:
            return False
        return any(term in low for term in ("특구 지정", "특구 선정", "후보지 선정", "지정 공고", "공모")) and (actual_verbs or has_schedule)

    if family == "budget":
        return has_money and any(term in low for term in ("예산안", "편성", "배정", "확정", "의결", "정부안", "국회"))

    if family == "demonstration":
        return any(term in low for term in ("실증 착수", "실증부지", "실증 부지", "사업자 선정", "공모", "협약", "계약")) and (actual_verbs or has_money or has_schedule)

    if family == "nuclear_fuel":
        return any(term in low for term in ("공급계약 체결", "공급 계약 체결", "공급사 선정", "핵연료 계약 확정", "핵연료 공급 계약")) and not any(
            term in low for term in ("계약 검토", "계약 추진", "계약 계획")
        )

    if family == "standard_design_approval":
        # '표준설계인가 지원/절차'는 상태 변화가 아니다. 신청·접수·획득 또는
        # 공식 일정 변경처럼 실제 시간표가 움직였을 때만 통과한다.
        return bool(
            re.search(
                r"표준설계(?:인가|승인).{0,24}(?:신청|접수|획득|발급|취득|완료|확정|받았|받음|일정|목표|예정)",
                title,
            )
            or re.search(
                r"(?:신청|접수|획득|발급|취득|완료|확정).{0,24}표준설계(?:인가|승인)",
                title,
            )
        ) and (actual_verbs or has_schedule)

    if family == "construction_permit":
        return bool(
            re.search(
                r"건설허가.{0,24}(?:신청|접수|획득|발급|취득|완료|확정|받았|받음|일정|목표|예정)",
                title,
            )
            or re.search(
                r"(?:신청|접수|획득|발급|취득|완료|확정).{0,24}건설허가",
                title,
            )
        ) and (actual_verbs or has_schedule)

    if family == "epc_major_equipment":
        return any(term in low for term in ("발주 공고", "입찰 공고", "우선협상", "사업자 선정", "수주", "계약 체결", "epc 계약", "주기기 계약")) and not any(
            term in low for term in ("발주 검토", "발주 계획", "계약 검토", "계약 추진")
        )

    if family == "commercialization":
        return any(term in low for term in ("착공", "건설 착수", "상용운전", "상업운전", "가동", "부지 확정", "사업자 선정", "일정 확정", "목표 변경")) or has_schedule

    # 분류되지 않은 상태는 보수적으로 차단한다.
    if support_only and not (actual_verbs or has_schedule or has_money):
        return False
    return actual_verbs or has_schedule or has_money


def _select_smr_state_candidate(family_items: list[dict]) -> dict | None:
    """기사 자체가 아니라 공식 확인된 사건 상태만 알림 후보로 선택한다."""
    if not SMR_REQUIRE_OFFICIAL_CONFIRMATION:
        return next((item for item in family_items if _is_actionable_smr_state(item)), None)
    for item in family_items:
        if bool(item.get("official")) and _is_actionable_smr_state(item):
            return item
    return None


def _self_test_smr_event_state_model() -> None:
    repeated_law_articles = [
        "SMR 특별법·시행령 시행…민관 합동 상용화 착수",
        "SMR 개발·상용화 속도 낸다…SMR 특별법·시행령 오늘 시행",
    ]
    for title in repeated_law_articles:
        if _smr_event_family(title) != "law_decree":
            raise RuntimeError("SMR law/decree family regression")
        if _smr_state_key(title, False) != "law_decree|effective":
            raise RuntimeError("SMR repeated-law semantic dedupe regression")

    # 기사 출처는 증거일 뿐이다. 비공식 재보도만으로는 상태 전이 후보가 될 수 없다.
    reported = {
        "event_family": "law_decree",
        "title": repeated_law_articles[0],
        "official": False,
    }
    if _select_smr_state_candidate([reported]) is not None:
        raise RuntimeError("SMR article-only state-change gate regression")

    # 반대로 공식 기본계획의 실제 착수·일정 변화는 계속 통과해야 한다.
    official_change = {
        "event_family": "basic_plan",
        "title": "SMR 기본계획 수립 착수, 2027년 확정 목표",
        "official": True,
    }
    if _select_smr_state_candidate([official_change]) is None:
        raise RuntimeError("SMR official event-state gate regression")


def _bwrx_stage(text: str) -> str | None:
    low = clean_text(text).lower()
    if not (("bwrx-300" in low or "bwrx 300" in low) and ("clinch river" in low or "tva" in low)):
        return None

    # 공식 프로젝트 페이지에는 향후 절차 설명으로 commissioning/fuel loading/
    # construction start 같은 단어가 함께 등장할 수 있다. 단어 존재만으로 현재
    # 단계로 승격하지 않고 '실행 완료/착수'를 뜻하는 동사 결합만 인정한다.
    checks = [
        ("commercial_operation", (
            "begins commercial operation", "began commercial operation",
            "entered commercial operation", "is now commercially operating",
            "상업운전 개시", "상업 운전을 개시", "상업운전 시작",
        )),
        ("commissioning", (
            "commissioning has begun", "commissioning began", "commissioning started",
            "begins commissioning", "entered commissioning",
            "grid synchronization completed", "connected to the grid",
            "시운전 착수", "시운전 시작", "계통연계 완료", "계통병입",
        )),
        ("fuel_load", (
            "fuel loading has begun", "fuel loading began", "fuel loading started",
            "begins fuel loading", "initial fuel loading",
            "연료장전 착수", "연료장전 시작", "초기 연료장전",
        )),
        ("operating_license_issued", (
            "operating license issued", "operating license granted", "operating license approved",
            "운영허가 발급", "운영허가 승인", "운전허가 발급",
        )),
        ("construction_start", (
            "construction starts", "construction started", "construction has started",
            "begins construction", "broke ground", "breaks ground",
            "실제 착공", "착공했다", "건설 착수", "건설을 시작",
        )),
        ("major_equipment_order", (
            "purchase order issued", "major equipment order placed",
            "long-lead equipment order placed", "reactor pressure vessel ordered",
            "주기기 본발주", "장주기 기자재 본발주", "구매주문 발행",
        )),
        ("capital_approval", (
            "final investment decision approved", "board approves construction",
            "board approved construction", "board authorizes construction",
            "final capital approval granted", "최종투자결정 승인",
            "이사회 건설 승인", "최종 자본승인",
        )),
        ("operating_license_application", (
            "operating license application submitted", "operating license application filed",
            "operating license application received", "operating license application accepted",
            "운영허가 신청", "운영허가 접수", "운전허가 신청",
        )),
        ("construction_permit_issued", (
            "construction permit issued", "construction permit granted",
            "approves construction permit", "approved construction permit",
            "건설허가 발급", "건설허가 승인",
        )),
    ]
    for stage, terms in checks:
        if any(term in low for term in terms):
            return stage
    return None


def _is_bwrx_official_source(source: str, link: str = "") -> bool:
    blob = f"{source} {link}".lower()
    return any(term in blob for term in (
        "nuclear regulatory commission", "nrc.gov", "tennessee valley authority",
        "tva.com", "ge vernova", "ge hitachi", "gevernova.com",
    ))


def collect_bwrx_us_items(now: dt.datetime) -> list[dict]:
    rows: list[dict] = [dict(BWRX_FIXED_BASELINE)]

    # 공식 페이지 직접 확인. 오래된 페이지 문구가 남아도 기존 허가 기준선보다 낮은 단계는 승격되지 않는다.
    for source, url in (
        ("NRC", BWRX_NRC_RELEASE),
        ("NRC", BWRX_NRC_PROJECT),
        ("TVA", BWRX_TVA_MEDIA),
        ("TVA", BWRX_TVA_PROJECT),
    ):
        try:
            raw = fetch_text(url)
            body = clean_text(raw)
        except Exception as exc:
            print(f"bwrx_official_error={source} {type(exc).__name__}")
            continue
        stage = _bwrx_stage(body)
        if not stage:
            continue
        rows.append({
            "kind": "bwrx300_us",
            "stage": stage,
            "rank": BWRX_STAGE_RANK[stage],
            "status": BWRX_STAGE_LABELS[stage],
            "published_utc": now.astimezone(UTC).isoformat(timespec="seconds"),
            "published_kst": now.isoformat(timespec="seconds"),
            "title": f"TVA Clinch River BWRX-300 · {BWRX_STAGE_LABELS[stage]}",
            "source": source,
            "link": url,
            "official": True,
        })

    # 공식기관 RSS 노출을 보조 탐색면으로 사용하되 비공식 기사만으로 상태를 올리지 않는다.
    for source_name, query in BWRX_RSS_QUERIES:
        try:
            root = ET.fromstring(fetch_text(_google_news_url(query)))
        except Exception as exc:
            print(f"bwrx_rss_error={source_name} {type(exc).__name__}")
            continue
        for node in root.findall(".//item"):
            title = _clean_rss_title(node.findtext("title") or "")
            link = clean_text(node.findtext("link") or "")
            source_node = node.find("source")
            outlet = clean_text(source_node.text if source_node is not None and source_node.text else "")
            if not title or not _is_bwrx_official_source(outlet, link):
                continue
            stage = _bwrx_stage(title)
            if not stage:
                continue
            pub_text = clean_text(node.findtext("pubDate") or "")
            try:
                published = parsedate_to_datetime(pub_text)
                if published.tzinfo is None:
                    published = published.replace(tzinfo=UTC)
                published = published.astimezone(UTC)
            except Exception:
                published = now.astimezone(UTC)
            rows.append({
                "kind": "bwrx300_us",
                "stage": stage,
                "rank": BWRX_STAGE_RANK[stage],
                "status": BWRX_STAGE_LABELS[stage],
                "published_utc": published.isoformat(timespec="seconds"),
                "published_kst": published.astimezone(KST).isoformat(timespec="seconds"),
                "title": title,
                "source": outlet or source_name,
                "link": link,
                "official": True,
            })

    rows.sort(key=lambda x: (int(x.get("rank") or 0), str(x.get("published_utc") or "")), reverse=True)
    return rows


def _hanul4_stage(text: str) -> str | None:
    normalized = clean_text(text)
    low = normalized.lower()
    compact = re.sub(r"\s+", "", low)
    if not ("한울4호기" in compact or "hanul4" in compact or "hanulunit4" in compact):
        return None

    # 가장 높은 실제 운전단계를 먼저 판정한다.
    full_terms = ("100%출력", "전출력도달", "100%전출력", "정상운전출력도달")
    resume_terms = ("발전재개", "계통병입", "계통연결")
    if any(term in compact for term in full_terms):
        if re.search(r"(?:100%출력|전출력|정상운전출력).{0,10}(?:예정|목표|전망|기대|계획|예상)", compact):
            return None
        return "full_power"
    if any(term in compact for term in resume_terms):
        if re.search(r"(?:발전재개|계통병입|계통연결).{0,10}(?:예정|목표|전망|기대|계획|예상|준비)", compact):
            return None
        return "generation_resumed"

    # '승인 검토/예정/가능'을 실제 승인으로 오인하지 않는다.
    if "재가동승인" in compact:
        pending = any(term in compact for term in (
            "승인검토", "승인예정", "승인가능", "승인전망", "승인기대",
            "승인할수", "승인할것", "승인할예정",
        ))
        if not pending:
            return "restart_approved"

    if any(term in compact for term in ("원자로자동정지", "자동정지", "재정지")):
        return "automatic_trip"
    return None


def _hanul4_explicit_output_ramp(text: str) -> bool:
    normalized = clean_text(text)
    compact = re.sub(r"\s+", "", normalized)
    reactor_match = "한울원자력4호기" in compact or "한울4호기" in compact
    ramp_match = any(
        term in compact
        for term in (
            "출력을올리고있습니다",
            "출력을올리고있다",
            "출력상승중",
            "출력상승하고있",
        )
    )
    return reactor_match and ramp_match


def _hanul4_measurement_time(text: str) -> dt.datetime | None:
    normalized = clean_text(text)
    match = re.search(
        r"측정시간\s*(20\d{2})[-./년]\s*(\d{1,2})[-./월]\s*(\d{1,2})(?:일)?\s+"
        r"(\d{1,2}):(\d{2})(?::(\d{2}))?",
        normalized,
    )
    if not match:
        return None
    try:
        return dt.datetime(
            int(match.group(1)),
            int(match.group(2)),
            int(match.group(3)),
            int(match.group(4)),
            int(match.group(5)),
            int(match.group(6) or 0),
            tzinfo=KST,
        )
    except ValueError:
        return None


def _hanul4_main_is_fresh(text: str, now: dt.datetime) -> bool:
    measured = _hanul4_measurement_time(text)
    if measured is None:
        return False
    age = (now.astimezone(KST) - measured).total_seconds() / 3600
    return -0.25 <= age <= HANUL4_KHNP_MAIN_FRESH_HOURS


def _hanul4_live_status(text: str) -> str | None:
    normalized = clean_text(text)
    # 호기별 표에 명시된 상태를 최우선으로 사용한다. 페이지 다른 영역의
    # 오래된 설명 문구가 동시에 남아 있어도 '정비/정지'를 '운전'으로 덮지 않는다.
    patterns = (
        r"한울\s*(?:원자력\s*)?4호기\s*(운전|정비|정지)\s*4호기",
        r"한울\s*(?:원자력\s*)?4호기\s*(운전|정비|정지)\b",
    )
    for pattern in patterns:
        match = re.search(pattern, normalized, re.I)
        if match:
            return match.group(1)
    if _hanul4_explicit_output_ramp(normalized):
        return "운전"
    return None


def _hanul4_operating_verified(
    status_main: str | None,
    main_status: str | None,
    main_ramp: bool,
    main_fresh: bool,
) -> bool:
    # '운전' 승격은 단일 표면만으로 확정하지 않는다.
    # 본사 호기별 행이 '운전'이고 한울본부의 최신 공식 표면에서도
    # 동일 '운전' 또는 해당 4호기의 명시적 출력상승이 함께 확인돼야 한다.
    if status_main != "운전" or not main_fresh:
        return False
    return main_status == "운전" or main_ramp


def _hanul4_official_source(outlet: str, link: str = "") -> bool:
    low = f"{outlet} {link}".lower()
    return (
        any(term.lower() in low for term in HANUL4_OFFICIAL_OUTLETS)
        or "nssc.go.kr" in low
        or "khnp.co.kr" in low
    )


def _hanul4_trusted_source(outlet: str) -> bool:
    low = (outlet or "").lower()
    return any(term.lower() in low for term in HANUL4_TRUSTED_OUTLETS)


def _hanul4_source_key(outlet: str, link: str = "") -> str:
    low = f"{outlet} {link}".lower()
    aliases = (
        (("연합뉴스", "yna.co.kr"), "연합뉴스"),
        (("뉴시스", "newsis.com"), "뉴시스"),
        (("뉴스1", "news1.kr"), "뉴스1"),
        (("이데일리", "edaily.co.kr"), "이데일리"),
        (("전기신문", "electimes.com"), "전기신문"),
        (("파이낸셜뉴스", "fnnews.com"), "파이낸셜뉴스"),
        (("머니투데이", "mt.co.kr"), "머니투데이"),
        (("서울경제", "sedaily.com"), "서울경제"),
        (("한국경제", "hankyung.com"), "한국경제"),
        (("전자신문", "etnews.com"), "전자신문"),
        (("원자력안전위원회", "nssc.go.kr"), "원자력안전위원회"),
        (("한국수력원자력", "한수원", "khnp.co.kr"), "한국수력원자력"),
    )
    for tokens, canonical in aliases:
        if any(token in low for token in tokens):
            return canonical
    return (outlet or link or "unknown").strip().lower()


def _hanul4_parse_pub(pub_text: str, now: dt.datetime) -> dt.datetime | None:
    try:
        published = parsedate_to_datetime(pub_text)
        if published.tzinfo is None:
            published = published.replace(tzinfo=UTC)
        return published.astimezone(UTC)
    except Exception:
        return None




def _hanul4_power_observation(raw: str, now: dt.datetime) -> dict | None:
    """Only the unit #4 generator row's own timestamp is power evidence.

    The branch front page also contains weather/radiation timestamps; those
    do not date the operational banner or a past output-ramp sentence.
    """
    text = clean_text(raw)
    section = re.search(r"Power Output\b(.*?)(?:Cause of Error|Weather\b|Atmospheric Stability|$)", text, re.I | re.S)
    if not section or "output of generator" not in section.group(1).lower():
        return None
    rows = re.findall(
        r"(?<![\w#])#4\s+([\d,]+(?:\.\d+)?)\s+(20\d{2}-\d{2}-\d{2})\s+(\d{2}:\d{2})(?::(\d{2}))?(?=\s|$)",
        section.group(1),
    )
    if len(rows) != 1:
        return None
    value, day, clock, sec = rows[0]
    try:
        mw = float(value.replace(",", ""))
        measured = dt.datetime.fromisoformat(f"{day}T{clock}:{sec or '00'}").replace(tzinfo=KST)
    except (ValueError, OverflowError):
        return None
    age = (now.astimezone(KST) - measured).total_seconds() / 3600
    if not 0 <= mw <= 1200 or not -0.25 <= age <= HANUL4_KHNP_MAIN_FRESH_HOURS:
        return None
    return {"output_mwe": mw, "output_measured_kst": measured.isoformat(timespec="seconds"),
            "output_source": HANUL4_KHNP_POWER}


def _hanul4_restore_october_history(seen: dict, now: dt.datetime) -> dict:
    previous = seen.get("hanul4_operation_state") or dict(HANUL4_FIXED_BASELINE)
    cycle = str(previous.get("cycle_started_utc") or (
        previous.get("published_utc") if previous.get("stage") == "automatic_trip"
        else HANUL4_FIXED_BASELINE["cycle_started_utc"]
    ))
    # Repair only the already verified 2026-08-19 outage cycle, never a later trip.
    # A historical baseline is an observed fact, NOT a Telegram send receipt.
    if (cycle == HANUL4_FIXED_BASELINE["cycle_started_utc"]
            and int(previous.get("rank", 0)) < HANUL4_STAGE_RANK["full_power"]
            and now.astimezone(UTC) >= dt.datetime.fromisoformat(HANUL4_OCTOBER_FULL_UTC)):
        history = seen.setdefault("hanul4_history_reconciliation", {})
        history.setdefault("prior_state", dict(previous))
        history.update({
            "cycle_started_utc": cycle,
            "generation_resumed_kst": "2026-10-08T00:13:00+09:00",
            "full_power_kst": "2026-10-09T11:22:00+09:00",
            "sources": [HANUL4_KHNP_NPP, HANUL4_OCTOBER_RESUME_SOURCE, HANUL4_OCTOBER_FULL_SOURCE],
            "delivery_status": "과거 단계의 별도 발송 성공 미확인; 재발송 아닌 사실 기준선 복원",
            "reconciled_at_kst": now.astimezone(KST).isoformat(timespec="seconds"),
        })
        previous = {
            **previous, "kind": "domestic_reactor_operation", "reactor": "한울4호기",
            "stage": "full_power", "rank": HANUL4_STAGE_RANK["full_power"],
            "status": "2026-10-09 11:22 100% 출력 도달(과거 확인 사실)",
            "cycle_started_utc": cycle, "published_utc": HANUL4_OCTOBER_FULL_UTC,
            "published_kst": "2026-10-09T11:22:00+09:00",
            "published_time_basis": "사건 실제 발생시각; 10월 9일 한수원 발표와 독립 보도 확인",
            "title": "한울4호기 발전재개 및 정상운전 출력 도달",
            "source": "한수원 열린원전운영정보·울진군 원전환경감시센터·연합뉴스",
            "link": HANUL4_KHNP_NPP, "secondary_link": HANUL4_OCTOBER_FULL_SOURCE,
            "official": True, "verified": True, "evidence_count": 3,
            "verification": "공식 운영소식·환경감시센터 발전재개 기록·한수원 발표 인용 보도 대조",
            "trigger": "historical_fact_reconciliation_not_delivery",
            "state_model_version": HANUL4_STATE_MODEL_VERSION,
            "correction_note": "10월 8일 발전재개·10월 9일 전출력 도달을 복원; 12월 11일 조회는 신규 재가동일이 아님",
            "live_status_verification": "현재 호기 출력행 별도 재조회 전; 기존 관측 기록은 유지",
        }
        print("hanul4_historical_baseline_reconciled=true stage=full_power no_replay=true")
    seen["hanul4_operation_state"] = previous
    seen["hanul4_operation_state_model_version"] = HANUL4_STATE_MODEL_VERSION
    return previous


def _hanul4_delivery_title(item: dict) -> str:
    cycle = dt.datetime.fromisoformat(str(item["cycle_started_utc"])).astimezone(KST)
    stage_label = {
        "automatic_trip": "자동정지", "restart_approved": "재가동 승인",
        "operating_status": "운전 상태 확인", "generation_resumed": "발전재개",
        "full_power": "100% 출력 도달",
    }[str(item["stage"])]
    return f"{HANUL4_TITLE_PREFIX}{stage_label} ({cycle:%Y-%m-%d %H:%M})"


def _hanul4_receipt(title: str, sent: dict) -> tuple[str, dict | None]:
    # A success in a different alert lane, or a partial message, is not this event's receipt.
    partial = False
    for row in sent.values():
        if not isinstance(row, dict) or row.get("route") != "westinghouse" or row.get("title") != title:
            continue
        mid = row.get("message_id")
        if type(mid) is not int or mid <= 0:
            continue
        if "part_index" in row:
            partial = True
            continue
        ids = row.get("message_ids")
        stamp = row.get("sent_at_utc")
        if isinstance(ids, list) and ids and all(type(x) is int and x > 0 for x in ids) and mid == ids[-1] and stamp:
            return "confirmed", {"message_ids": ids, "sent_at_utc": stamp, "title": title}
    return ("partial" if partial else "missing"), None


def _hanul4_process(seen: dict, alerts: list[dict], now: dt.datetime) -> list[dict]:
    previous = _hanul4_restore_october_history(seen, now)
    items = collect_hanul4_operation_items(now)
    _sync_hanul4_live_observation(previous, items, now)
    try:
        sent = json.loads((DATA_DIR / "khs_telegram_delivery_seen.json").read_text(encoding="utf-8"))["sent"]
        if not isinstance(sent, dict):
            raise ValueError("invalid delivery map")
    except (OSError, ValueError, KeyError, TypeError):
        print("hanul4_delivery_receipts=unavailable; event send held")
        return items

    pending = seen.get("hanul4_pending_event")
    if isinstance(pending, dict):
        item = pending.get("candidate")
        if not isinstance(item, dict) or pending.get("title") != _hanul4_delivery_title(item):
            print("hanul4_pending_event_invalid=true; automatic retry held")
            return items
        status, receipt = _hanul4_receipt(pending["title"], sent)
        if status != "confirmed":
            # Common sender does not persist an intent before a request. If an
            # attempted event survives without a complete receipt, do not replay it.
            print(f"hanul4_delivery_unconfirmed=true status={status} automatic_retry=false")
            return items
        previous = {**item, "delivery_receipt": receipt, "state_model_version": HANUL4_STATE_MODEL_VERSION}
        seen["hanul4_operation_state"] = previous
        seen["hanul4_pending_event"] = None
        _sync_hanul4_live_observation(previous, items, now)
        print(f"hanul4_confirmed_after_telegram_ack=true stage={previous['stage']}")

    candidate = _select_hanul4_transition(previous, items)
    if not candidate:
        return items
    candidate["trigger"] = "verified_domestic_reactor_operation_pending_telegram_ack"
    candidate["first_seen_kst"] = now.isoformat(timespec="seconds")
    title = _hanul4_delivery_title(candidate)
    status, receipt = _hanul4_receipt(title, sent)
    if status == "confirmed":
        seen["hanul4_operation_state"] = {**candidate, "delivery_receipt": receipt, "state_model_version": HANUL4_STATE_MODEL_VERSION}
        print(f"hanul4_reconciled_existing_receipt=true stage={candidate['stage']}")
        return items
    if status == "partial":
        print("hanul4_delivery_partial=true automatic_retry=false")
        return items
    if alerts:
        print(f"hanul4_delivery_deferred_for_isolation=true stage={candidate['stage']}")
        return items
    # Only Hanul's own complete receipt can advance its alerted event stage.
    # Preserve other alert lanes and the common send/commit code.
    seen["hanul4_pending_event"] = {"candidate": candidate, "title": title, "attempted_at_kst": now.isoformat(timespec="seconds")}
    alerts.append(candidate)
    print(f"hanul4_operation_state_change=true stage={candidate['stage']} pending_telegram_ack=true")
    return items


def collect_hanul4_operation_items(now: dt.datetime) -> list[dict]:
    # 재가동 승인은 정부 공식 보도자료로 고정한다. 실제 운전·발전재개·100% 출력은
    # 사업자 KHNP의 최신 상태/운영소식과 분리해 단계별로 확인한다.
    rows: list[dict] = [dict(HANUL4_VERIFIED_APPROVAL)]
    live_status = None
    live_source = None

    # Do not use the branch's radiation/weather measurement to timestamp the
    # operational banner. A specific generator row is the corroboration.
    from concurrent.futures import ThreadPoolExecutor
    def get_surface(pair):
        name, url = pair
        try:
            body, failure = shared_fetch_text(url, "KHS-Hanul4-watch contact=github-actions",
                                               timeout=8, attempts=1)
            if failure or not body:
                raise RuntimeError(failure or "empty response")
            return name, body
        except Exception as exc:
            print(f"hanul4_khnp_status_error={name} {type(exc).__name__}")
            return name, ""
    surfaces = (("branch", HANUL4_KHNP_MAIN), ("corporate", HANUL4_KHNP_STATUS_MAIN),
                ("generator", HANUL4_KHNP_POWER))
    with ThreadPoolExecutor(max_workers=3) as executor:
        bodies = dict(executor.map(get_surface, surfaces))
    status_main = _hanul4_live_status(bodies["corporate"]) if bodies["corporate"] else None
    main_status = _hanul4_live_status(bodies["branch"]) if bodies["branch"] else None
    power = _hanul4_power_observation(bodies["generator"], now) if bodies["generator"] else None
    operating_verified = bool(power and power["output_mwe"] > 0 and status_main == "운전")
    stopped_verified = bool(power and power["output_mwe"] == 0 and status_main in {"정비", "정지"})
    live_status = status_main if operating_verified or stopped_verified else None
    live_source = HANUL4_KHNP_STATUS_MAIN if live_status else None
    source_state = "checked" if live_status and bodies["branch"] else ("partial" if any(bodies.values()) else "unknown")
    print(f"hanul4_source_status={source_state} status_main={status_main or 'none'} "
          f"branch_status={main_status or 'none'} power_row_fresh={str(bool(power)).lower()} "
          f"output_mwe={power['output_mwe'] if power else 'unknown'} resolved={live_status or '미확인'}")
    if operating_verified:
        measured = dt.datetime.fromisoformat(power["output_measured_kst"])
        rows.append({
            "kind": "domestic_reactor_operation", "reactor": "한울4호기",
            "stage": "operating_status", "rank": HANUL4_STAGE_RANK["operating_status"],
            "status": "한수원 운전 상태·발전기 출력 확인",
            "published_utc": measured.astimezone(UTC).isoformat(timespec="seconds"),
            "published_kst": measured.isoformat(timespec="seconds"),
            "published_time_basis": "발전기 출력 측정시각; 실제 운전 전환시각 아님",
            "title": "한울4호기 운전 표시 및 호기별 발전기 출력 확인",
            "source": "한국수력원자력 본사 운영현황·호기별 발전기 출력",
            "link": HANUL4_KHNP_STATUS_MAIN, "secondary_link": HANUL4_KHNP_POWER,
            "official": True, "verified": True, "evidence_count": 2,
            "live_status": "운전", "live_status_source": HANUL4_KHNP_STATUS_MAIN,
            "live_status_verified": True, **power,
            "verification": "운전 표시와 해당 #4 발전기 출력 및 그 행의 측정시각을 대조; 실제 전환시각은 미확인",
        })

    # 원안위 보도자료 목록도 직접 확인한다. 검색엔진·언론 색인보다 늦더라도
    # 공식 원문이 올라오면 동일 restart_approved 단계의 증거등급만 올리고
    # 같은 승인 사실을 Telegram으로 재발송하지 않는다.
    try:
        nssc_body = clean_text(fetch_text(HANUL4_NSSC_PRESS_LIST))
        nssc_compact = re.sub(r"\s+", "", nssc_body)
        if "한울4호기" in nssc_compact and "재가동승인" in nssc_compact:
            rows.append({
                "kind": "domestic_reactor_operation",
                "reactor": "한울4호기",
                "stage": "restart_approved",
                "rank": HANUL4_STAGE_RANK["restart_approved"],
                "status": HANUL4_STAGE_LABELS["restart_approved"],
                "published_utc": HANUL4_VERIFIED_APPROVAL["published_utc"],
                "published_kst": HANUL4_VERIFIED_APPROVAL["published_kst"],
                "title": "원자력안전위원회 보도자료 목록에서 한울4호기 재가동 승인 확인",
                "source": "원자력안전위원회",
                "link": HANUL4_NSSC_PRESS_LIST,
                "official": True,
                "verified": True,
                "evidence_count": 1,
            })
    except Exception as exc:
        print(f"hanul4_nssc_direct_error={type(exc).__name__}")

    # 뉴스 RSS는 보조 탐색면이다. 승인/재정지는 공식 1차자료 또는 독립 신뢰매체
    # 2곳으로 교차검증할 수 있지만 발전재개·100% 출력 같은 실제 운전단계는
    # KHNP/원안위 등 공식 출처가 확인된 경우에만 상태 전이 후보로 채택한다.
    support: dict[str, list[dict]] = {}
    for source_name, query in HANUL4_RSS_QUERIES:
        try:
            root = ET.fromstring(fetch_text(_google_news_url(query)))
        except Exception as exc:
            print(f"hanul4_rss_error={source_name} {type(exc).__name__}")
            continue
        for node in root.findall(".//item"):
            title = _clean_rss_title(node.findtext("title") or "")
            link = clean_text(node.findtext("link") or "")
            source_node = node.find("source")
            outlet = clean_text(source_node.text if source_node is not None and source_node.text else source_name)
            stage = _hanul4_stage(title)
            if not title or not link or not stage:
                continue
            published = _hanul4_parse_pub(clean_text(node.findtext("pubDate") or ""), now)
            if published is None:
                print("hanul4_rss_date_invalid=true")
                continue
            age = (now.astimezone(UTC) - published).total_seconds() / 86400
            if not -0.01 <= age <= 14:
                continue
            # An explicitly dated old report in a new index entry is not a new event.
            if stage == "automatic_trip" and re.search(r"(?:8\s*월\s*19\s*일|2026[-./]08[-./]19)", title) and published > dt.datetime.fromisoformat(HANUL4_OCTOBER_FULL_UTC):
                print("hanul4_old_trip_reindex_suppressed=true")
                continue
            support.setdefault(stage, []).append({
                "title": title,
                "link": link,
                "source": outlet or source_name,
                "published": published,
                "official": _hanul4_official_source(outlet, (source_node.attrib.get("url") or "") if source_node is not None else ""),
                "trusted": _hanul4_trusted_source(outlet),
            })

    for stage, evidence in support.items():
        source_keys = {
            _hanul4_source_key(item.get("source") or "", item.get("link") or "")
            for item in evidence
            if item.get("trusted") or item.get("official")
        }
        official_rows = [item for item in evidence if item.get("official")]
        trusted_rows = [item for item in evidence if item.get("trusted")]

        if stage in {"generation_resumed", "full_power"}:
            if not official_rows:
                continue
        elif not official_rows and len(source_keys) < 2:
            continue

        best = max(
            official_rows or trusted_rows or evidence,
            key=lambda item: item.get("published") or now.astimezone(UTC),
        )
        source_names = []
        for item in sorted(evidence, key=lambda x: str(x.get("source") or "")):
            key = _hanul4_source_key(item.get("source") or "", item.get("link") or "")
            if key not in source_names and (item.get("official") or item.get("trusted")):
                source_names.append(key)
        rows.append({
            "kind": "domestic_reactor_operation",
            "reactor": "한울4호기",
            "stage": stage,
            "rank": HANUL4_STAGE_RANK[stage],
            "status": HANUL4_STAGE_LABELS[stage],
            "published_utc": best["published"].isoformat(timespec="seconds"),
            "published_kst": best["published"].astimezone(KST).isoformat(timespec="seconds"),
            "title": best["title"],
            "source": "·".join(source_names[:3]) + (" 교차확인" if not official_rows else ""),
            "link": best["link"],
            "official": bool(official_rows),
            "verified": True,
            "verification": (
                "공식기관 발행 제목 확인; 원문 사건 시각 별도 확인 필요"
                if official_rows
                else "독립 신뢰매체 2곳 이상 제목 교차확인; 원문 사건 시각 별도 확인 필요"
            ),
            "evidence_count": len(source_keys),
            "published_time_basis": "RSS 게시·노출 시각; 실제 사건 시각과 구별",
        })

    # 모든 후보에 현재 KHNP 운영상태를 함께 붙여 '승인'과 '실제 가동'을 섞지 않는다.
    for item in rows:
        item.setdefault("live_status", live_status or "미확인")
        item.setdefault("live_status_source", live_source or HANUL4_KHNP_STATUS_MAIN)
        item.setdefault("live_status_verified", bool(live_status))
        if power and live_status:
            for key, value in power.items():
                item.setdefault(key, value)

    # 같은 단계는 가장 신뢰도가 높은 최신 증거 1건만 유지한다.
    dedup: dict[str, dict] = {}
    for item in rows:
        stage = str(item.get("stage") or "")
        prev = dedup.get(stage)
        score = (
            1 if item.get("official") else 0,
            1 if item.get("verified") else 0,
            int(item.get("evidence_count") or 0),
            str(item.get("published_utc") or ""),
        )
        if prev is None:
            dedup[stage] = item
            continue
        prev_score = (
            1 if prev.get("official") else 0,
            1 if prev.get("verified") else 0,
            int(prev.get("evidence_count") or 0),
            str(prev.get("published_utc") or ""),
        )
        if score > prev_score:
            dedup[stage] = item

    return sorted(
        dedup.values(),
        key=lambda x: (str(x.get("published_utc") or ""), int(x.get("rank") or 0)),
        reverse=True,
    )


def _sync_hanul4_live_observation(previous: dict, items: list[dict], now: dt.datetime) -> bool:
    # 현재 호기 상태는 단계 전이와 별개로 같은 state 객체에 보존한다.
    # 공식 조회 실패/미확인은 직전 확정값을 지우지 않는다.
    observed = next(
        (
            item for item in items
            if item.get("live_status_verified") is True and str(item.get("live_status") or "") in {"운전", "정비", "정지"}
        ),
        None,
    )
    if not observed:
        return False

    status = str(observed.get("live_status") or "")
    source = str(observed.get("live_status_source") or HANUL4_KHNP_STATUS_MAIN)
    if (
        str(previous.get("live_status") or "") == status
        and str(previous.get("live_status_source") or "") == source
        and previous.get("live_status_verification") == "해당 호기 발전기 출력행의 측정시각 및 운전표시 대조"
    ):
        return False

    changed = str(previous.get("live_status") or "") != status
    previous["live_status"] = status
    previous["live_status_source"] = source
    previous["live_status_verified"] = True
    if changed or not previous.get("live_status_first_confirmed_kst"):
        previous["live_status_first_confirmed_kst"] = str(observed.get("output_measured_kst") or now.astimezone(KST).isoformat(timespec="seconds"))
    previous["live_status_verification"] = "해당 호기 발전기 출력행의 측정시각 및 운전표시 대조"
    for key in ("output_mwe", "output_measured_kst", "output_source"):
        if key in observed:
            previous[key] = observed[key]
    print(
        "hanul4_live_status_state_sync=true "
        f"status={status} source={source}"
    )
    return True


def _select_hanul4_transition(previous: dict, items: list[dict]) -> dict | None:
    prev_stage = str(previous.get("stage") or "automatic_trip")
    prev_rank = int(
        previous.get("rank")
        if previous.get("rank") is not None
        else HANUL4_STAGE_RANK.get(prev_stage, 0)
    )
    prev_pub = str(previous.get("published_utc") or HANUL4_FIXED_BASELINE["published_utc"])
    cycle_started = str(
        previous.get("cycle_started_utc")
        or (
            prev_pub
            if prev_stage == "automatic_trip"
            else HANUL4_FIXED_BASELINE["cycle_started_utc"]
        )
    )

    # 재정지는 순위가 낮아져도 가장 중요한 실패 이벤트다.
    trip_candidates = [
        item for item in items
        if item.get("stage") == "automatic_trip"
        and str(item.get("published_utc") or "") > prev_pub
        and prev_stage != "automatic_trip"
        and bool(item.get("verified"))
    ]
    if trip_candidates:
        selected = dict(max(trip_candidates, key=lambda x: str(x.get("published_utc") or "")))
        selected["cycle_started_utc"] = str(selected.get("published_utc") or "")
        return selected

    # 중간 단계를 건너뛰지 않는다. 같은 재가동 사이클에서 공식 증거의
    # 게시 시각이 관측 시각보다 앞설 수 있으므로 prev_pub보다 늦다는 조건 대신
    # cycle_started_utc 이후인지와 정확히 다음 rank인지로 판정한다.
    target_rank = prev_rank + 1
    if target_rank > max(HANUL4_STAGE_RANK.values()):
        return None

    forward: list[dict] = []
    for item in items:
        stage = str(item.get("stage") or "")
        rank = int(
            item.get("rank")
            if item.get("rank") is not None
            else HANUL4_STAGE_RANK.get(stage, -1)
        )
        published = str(item.get("published_utc") or "")
        if not item.get("verified"):
            continue
        if rank != target_rank:
            continue
        if published <= cycle_started:
            continue
        candidate = dict(item)
        candidate["cycle_started_utc"] = cycle_started
        forward.append(candidate)

    if not forward:
        return None

    return max(
        forward,
        key=lambda x: (
            1 if x.get("official") else 0,
            int(x.get("evidence_count") or 0),
            str(x.get("published_utc") or ""),
        ),
    )


def _self_test_hanul4_operating_event_model() -> None:
    if _hanul4_stage("원안위, 한울 4호기 재가동 승인…자동정지 49일 만") != "restart_approved":
        raise RuntimeError("Hanul4 restart-approval parser regression")
    if _hanul4_stage("한울4호기 재가동 승인 검토 예정") is not None:
        raise RuntimeError("Hanul4 restart-approval pending false-positive regression")
    if _hanul4_stage("한울4호기 발전재개 및 계통병입") != "generation_resumed":
        raise RuntimeError("Hanul4 generation-resumed parser regression")
    if _hanul4_stage("한울4호기 100% 출력 도달") != "full_power":
        raise RuntimeError("Hanul4 full-power parser regression")
    if _hanul4_stage("한울4호기 원자로 자동정지") != "automatic_trip":
        raise RuntimeError("Hanul4 automatic-trip parser regression")
    if _hanul4_live_status("한울 4호기 정비 4호기") != "정비":
        raise RuntimeError("Hanul4 live-maintenance parser regression")
    if _hanul4_live_status("한울 4호기 운전 4호기") != "운전":
        raise RuntimeError("Hanul4 live-operating parser regression")
    live_ramp_fixture = "한울 원자력 4호기는 현재 계획예방정비를 완료하고 출력을 올리고 있습니다."
    if _hanul4_live_status(live_ramp_fixture) != "운전":
        raise RuntimeError("Hanul4 live-output-ramp parser regression")
    if not _hanul4_explicit_output_ramp(live_ramp_fixture):
        raise RuntimeError("Hanul4 explicit-output-ramp evidence regression")
    mixed_fixture = (
        "한울 4호기 정비 4호기 "
        "한울 원자력 4호기는 현재 계획예방정비를 완료하고 출력을 올리고 있습니다."
    )
    if _hanul4_live_status(mixed_fixture) != "정비":
        raise RuntimeError("Hanul4 explicit unit-status priority regression")
    fresh_main_fixture = live_ramp_fixture + " 한울원자력본부 측정시간 2026-10-07 19:55:00"
    stale_main_fixture = live_ramp_fixture + " 한울원자력본부 측정시간 2026-08-11 00:03:00"
    too_old_main_fixture = live_ramp_fixture + " 한울원자력본부 측정시간 2026-10-07 17:30:00"
    fixture_now = dt.datetime(2026, 10, 7, 20, 0, tzinfo=KST)
    if not _hanul4_main_is_fresh(fresh_main_fixture, fixture_now):
        raise RuntimeError("Hanul4 fresh-main timestamp regression")
    if _hanul4_main_is_fresh(stale_main_fixture, fixture_now):
        raise RuntimeError("Hanul4 stale-main timestamp false-positive regression")
    if _hanul4_main_is_fresh(too_old_main_fixture, fixture_now):
        raise RuntimeError("Hanul4 two-hour freshness-window regression")
    if not _hanul4_operating_verified("운전", "운전", False, True):
        raise RuntimeError("Hanul4 dual-official operating verification regression")
    if not _hanul4_operating_verified("운전", None, True, True):
        raise RuntimeError("Hanul4 fresh-ramp operating verification regression")
    if _hanul4_operating_verified("운전", None, False, True):
        raise RuntimeError("Hanul4 single-surface operating false-positive regression")
    if _hanul4_operating_verified("정비", "운전", True, True):
        raise RuntimeError("Hanul4 maintenance false-positive operating regression")
    if _hanul4_operating_verified("운전", "운전", True, False):
        raise RuntimeError("Hanul4 stale-main operating false-positive regression")

    sync_state = {"stage": "restart_approved", "live_status": "미확인"}
    sync_item = {
        **HANUL4_VERIFIED_APPROVAL,
        "live_status": "정비",
        "live_status_source": HANUL4_KHNP_STATUS_MAIN,
        "live_status_verified": True,
    }
    if not _sync_hanul4_live_observation(sync_state, [sync_item], fixture_now):
        raise RuntimeError("Hanul4 live-status state sync regression")
    if sync_state.get("live_status") != "정비":
        raise RuntimeError("Hanul4 live-status persisted value regression")
    unchanged = dict(sync_state)
    unknown_item = {**HANUL4_VERIFIED_APPROVAL, "live_status": "미확인"}
    if _sync_hanul4_live_observation(sync_state, [unknown_item], fixture_now):
        raise RuntimeError("Hanul4 unknown live-status must not overwrite confirmed state")
    if sync_state != unchanged:
        raise RuntimeError("Hanul4 unknown live-status overwrote confirmed state")

    approval = dict(HANUL4_VERIFIED_APPROVAL)
    operating = {
        **approval,
        "stage": "operating_status",
        "rank": HANUL4_STAGE_RANK["operating_status"],
        "published_utc": "2026-10-07T06:00:00+00:00",
    }
    resumed = {
        **approval,
        "stage": "generation_resumed",
        "rank": HANUL4_STAGE_RANK["generation_resumed"],
        "published_utc": "2026-10-07T06:10:00+00:00",
    }
    selected = _select_hanul4_transition(HANUL4_FIXED_BASELINE, [resumed, operating, approval])
    if not selected or selected.get("stage") != "restart_approved":
        raise RuntimeError(f"Hanul4 sequential-stage regression: {selected}")

    # 같은 사이클 안에서는 후속 공식 증거의 게시시각이 직전 상태 관측시각보다
    # 앞서도 정확한 다음 단계면 놓치지 않는다.
    previous_operating = {
        **operating,
        "published_utc": "2026-10-07T07:00:00+00:00",
        "cycle_started_utc": HANUL4_FIXED_BASELINE["cycle_started_utc"],
    }
    delayed_resumed = {
        **resumed,
        "published_utc": "2026-10-07T06:10:00+00:00",
    }
    selected_delayed = _select_hanul4_transition(previous_operating, [delayed_resumed])
    if not selected_delayed or selected_delayed.get("stage") != "generation_resumed":
        raise RuntimeError(f"Hanul4 delayed-evidence transition regression: {selected_delayed}")

    # 다음 rank가 빠졌는데 더 높은 단계만 보이면 절대 건너뛰지 않는다.
    previous_approval = {
        **approval,
        "cycle_started_utc": HANUL4_FIXED_BASELINE["cycle_started_utc"],
    }
    if _select_hanul4_transition(previous_approval, [resumed]) is not None:
        raise RuntimeError("Hanul4 skipped-intermediate-stage false-positive regression")

    # 새 재정지 이후에는 이전 사이클의 오래된 증거를 재사용하지 않는다.
    post_retrip = {
        **HANUL4_FIXED_BASELINE,
        "published_utc": "2026-10-07T10:00:00+00:00",
        "cycle_started_utc": "2026-10-07T10:00:00+00:00",
    }
    stale_approval = {
        **approval,
        "published_utc": "2026-10-07T09:59:59+00:00",
    }
    if _select_hanul4_transition(post_retrip, [stale_approval]) is not None:
        raise RuntimeError("Hanul4 previous-cycle evidence reuse regression")

    # Regression for the December 11 false transition and exact unit measurement.
    dec_now = dt.datetime(2026, 12, 11, 9, 40, tzinfo=KST)
    power_fixture = "Hanul Power Output Output of Generator(MWe) Time of Inspection #3 1,048 2026-12-11 09:39 #4 1,049 2026-12-11 09:39 #5 1,057 2026-12-11 09:39 Cause of Error Weather"
    power = _hanul4_power_observation(power_fixture, dec_now)
    assert power and power["output_mwe"] == 1049 and power["output_measured_kst"].startswith("2026-12-11T09:39")
    assert not _hanul4_power_observation(power_fixture.replace("2026-12-11 09:39", "2026-10-08 09:39"), dec_now)
    assert not _hanul4_power_observation("한울4호기 출력을 올리고 있습니다. 측정시간 2026-12-11 09:39", dec_now)
    assert not _hanul4_power_observation(power_fixture.replace("#4 1,049", "Shin#4 1,049"), dec_now)
    assert _hanul4_stage("한울4호기 100% 출력 도달 예정") is None
    assert _hanul4_stage("한울4호기 발전재개 예정") is None
    assert _hanul4_parse_pub("invalid", dec_now) is None
    stale_state = {"hanul4_operation_state": {**approval, "cycle_started_utc": HANUL4_FIXED_BASELINE["cycle_started_utc"], "live_status": "운전"}}
    restored = _hanul4_restore_october_history(stale_state, dec_now)
    assert restored["stage"] == "full_power"
    assert stale_state["hanul4_history_reconciliation"]["prior_state"]["stage"] == "restart_approved"
    assert _select_hanul4_transition(restored, [{**operating, "published_utc": "2026-12-11T00:40:00+00:00"}]) is None
    new_trip = {**HANUL4_FIXED_BASELINE, "published_utc": "2026-12-12T00:00:00+00:00"}
    selected_trip = _select_hanul4_transition(restored, [new_trip])
    assert selected_trip and selected_trip["stage"] == "automatic_trip"
    after = {"hanul4_operation_state": {**new_trip, "cycle_started_utc": new_trip["published_utc"]}}
    assert _hanul4_restore_october_history(after, dec_now)["stage"] == "automatic_trip"
    title = _hanul4_delivery_title(selected_trip)
    part = {"route": "westinghouse", "title": title, "message_id": 101, "part_index": 1}
    assert _hanul4_receipt(title, {"p": part})[0] == "partial"
    parent = {"route": "westinghouse", "title": title, "message_id": 101,
              "message_ids": [101], "sent_at_utc": "2026-12-12T00:01:00Z"}
    assert _hanul4_receipt(title, {"a": parent})[0] == "confirmed"
    assert _hanul4_receipt(title, {"a": {**parent, "route": "policy"}})[0] == "missing"
    print("hanul4_history_power_row_receipt_regression=passed")

    # 실제 Telegram nuclear lane의 필수 필드와도 호환되는지 회귀검사한다.
    if "korea.kr" not in HANUL4_RESTART_APPROVAL_PRIMARY:
        raise RuntimeError("Hanul4 official approval source regression")
    if HANUL4_KHNP_STATUS_MAIN != "https://www.khnp.co.kr/main/index.do":
        raise RuntimeError("Hanul4 corporate status source regression")
    sample = dict(HANUL4_VERIFIED_APPROVAL)
    sample["live_status"] = "정비"
    sample["live_status_source"] = HANUL4_KHNP_MAIN
    rendered = "\n".join(_render_hanul4_operation(sample, 1, now_kst()))
    if "약 1,050MWe" in rendered or "약 1,050 MWe" in rendered:
        raise RuntimeError("Hanul4 approximate-capacity regression")
    if HANUL4_FACILITY_CAPACITY_LABEL not in rendered:
        raise RuntimeError("Hanul4 KHNP facility-capacity label regression")
    if HANUL4_NSSC_CAPACITY_LABEL not in rendered:
        raise RuntimeError("Hanul4 NSSC electric-capacity label regression")
    for marker in (
        "- 핵심 변화:", "- 숫자:", "- 한국 기업·매출 연결:",
        "- 병목·실패모드:", "- 출처:",
    ):
        if marker not in rendered:
            raise RuntimeError(f"Hanul4 Telegram contract regression: missing {marker}")

    try:
        from scripts.khs_policy_telegram_formatter import (
            format_policy_message,
            validate_final_policy_message,
        )
    except ModuleNotFoundError:
        from khs_policy_telegram_formatter import (
            format_policy_message,
            validate_final_policy_message,
        )
    title, body = format_policy_message(
        "국내 원전 운전·재가동 웹감시: 확인된 상태 변화",
        rendered,
    )
    errors = validate_final_policy_message(title, body)
    if errors:
        raise RuntimeError(f"Hanul4 Telegram formatter regression: {errors}")


def _render_hanul4_operation(item: dict, idx: int, now: dt.datetime) -> list[str]:
    stage = str(item.get("stage") or "")
    label = HANUL4_STAGE_LABELS.get(stage, item.get("status") or "운전 상태 변화")
    live_status = str(item.get("live_status") or "미확인")
    verification_label = "공식" if item.get("official") else "교차확인"

    if stage == "restart_approved":
        return [
            f"## {idx}. [{verification_label}] 한울 4호기 재가동",
            f"- 핵심 변화: {label}. 규제 관문은 통과했지만 재가동 승인 ≠ 실제 발전재개입니다.",
            f"- 숫자: 8월 19일 자동정지 → 10월 7일 재가동 승인(49일) · 설비용량 한수원 {HANUL4_FACILITY_CAPACITY_LABEL}, 원안위 PSR 전기출력 {HANUL4_NSSC_CAPACITY_LABEL} · 현재 한국수력원자력 실시간 상태 {live_status}.",
            "- 한국 기업·매출 연결: 한국수력원자력의 기존 한울4호기 운전 복귀 이슈이며 신규 원전 수주가 아닙니다. 발전재개·계통병입과 출력상승이 확인돼야 실제 공급 회복으로 봅니다.",
            "- 정지 원인: 발전기 차단기 단로기 접속부 전기적 결함과 원자로출력급감발계통(RPCS) 미작동이 복합 작용했습니다. RPCS 계측기 내부 이물질 유입 영향도 확인됐습니다.",
            "- 조치: 고장 기기 교체·건전성 시험과 설비 관리체계 개선 등 종합 재발방지대책 확인 후 원안위가 재가동을 승인했습니다.",
            "- 병목·실패모드: 승인 뒤에도 RPCS·발전기 차단기 계통 이상 재발, 출력상승 시험 이상, 계통병입 지연이 생기면 전력공급 정상화가 늦어질 수 있습니다.",
            f"- 출처: [{item.get('source')}]({item.get('link')}) · {item.get('published_kst')}",
            f"- 운영상태 확인: [한국수력원자력]({item.get('live_status_source') or HANUL4_KHNP_MAIN})",
            f"- 설비용량 확인: [한국수력원자력 시설현황]({HANUL4_KHNP_FACILITY}) / [원안위 한울3·4호기 PSR]({HANUL4_NSSC_CAPACITY_SOURCE})",
            "- 다음 확인: 한국수력원자력 실시간 '운전' 전환 → 발전재개/계통병입 시각 → 출력상승 → 100% 출력 도달 → 재발방지대책 이행",
            "",
        ]

    if stage == "operating_status":
        change = "한울4호기 운전 표시와 해당 호기 발전기 출력을 확인했습니다."
        caveat = "조회·측정시각은 실제 운전 전환시각이 아닙니다. 발전재개 시각·100% 도달 여부는 별도 공식 발표로 확인합니다."
    elif stage == "generation_resumed":
        change = "한울4호기 발전재개·계통병입 관련 공식기관 발표 제목이 확인됐습니다."
        caveat = "발전재개는 100% 출력 복귀와 다르므로 이후 출력상승을 별도로 추적합니다."
    elif stage == "full_power":
        change = "한울4호기 100% 출력 도달 관련 공식기관 발표 제목이 확인됐습니다."
        caveat = "향후에는 동일 고장 재발과 원안위 재발방지대책 이행 여부를 추적합니다."
    else:
        change = "한울4호기 신규 정지 관련 발표·교차보도가 감지됐습니다."
        caveat = "원인 확인 전에는 기존 8월 고장 재발로 단정하지 않습니다."

    output_text = "호기별 발전기 출력 최신 측정값 미확인"
    if type(item.get("output_mwe")) in (int, float) and item.get("output_measured_kst"):
        mw = item["output_mwe"]
        output_text = f"발전기 출력 {mw:,.1f}MWe (설비용량 1,050MWe 대비 {mw/1050*100:.1f}%, 원자로 열출력률과 별개) · 측정 {item['output_measured_kst']}"
    event_time_basis = str(item.get("published_time_basis") or "원문 사건 발생시각 별도 확인")
    timeline = (f"- 타임라인: {event_time_basis} · {item.get('published_kst') or '미확인'}; 조회 {now:%Y-%m-%d %H:%M KST}.")
    next_line = {
        "automatic_trip": "정지 원인 조사 → 실제 재가동 승인 → 발전재개·출력 회복.",
        "operating_status": "발전재개 공식 발표 및 계통병입 시각 → 출력상승·전출력 도달.",
        "generation_resumed": "출력상승 및 100% 도달 공식 확인.",
        "full_power": "신규 정지·재정지 및 재발방지대책 이행 확인; 기존 전출력 도달 반복 발송 금지.",
    }.get(stage, "공식 후속 상태 변화 확인.")
    return [
        f"## {idx}. [{verification_label}] 한울 4호기 운전상태",
        f"- 핵심 변화: {change}",
        f"- 숫자: 설비용량 한수원 {HANUL4_FACILITY_CAPACITY_LABEL}, 원안위 PSR 전기출력 {HANUL4_NSSC_CAPACITY_LABEL} · 현재 운영상태 {live_status}.",
        f"- 실제 출력: {output_text}",
        timeline,
        f"- 확인 수준: {item.get('verification') or '공식자료 확인 수준 미표시'}",
        "- 한국 기업·매출 연결: 기존 발전설비의 전력판매·가동률 영향입니다. 신규 수주·별도 기자재 매출은 확인되지 않았습니다.",
        "- 시장 영향: 실제 공급 회복은 발전량·판매량 개선 요인, 실제 신규 정지는 반대 방향입니다. 기존 정상운전 재확인은 신규 호재가 아닙니다.",
        f"- 단계 구분: {caveat}",
        "- 병목·실패모드: 발전기 차단기·RPCS 계통 재고장, 출력상승 시험 이상, 재발방지대책 미이행이 확인되면 재정지 위험이 있습니다.",
        f"- 출처: [{item.get('source')}]({item.get('link')}) · {item.get('published_kst')}",
        f"- 설비용량 확인: [한국수력원자력 시설현황]({HANUL4_KHNP_FACILITY}) / [원안위 한울3·4호기 PSR]({HANUL4_NSSC_CAPACITY_SOURCE})",
        f"- 출력 원문: [한수원 호기별 발전기 출력]({HANUL4_KHNP_POWER})",
        f"- 다음 확인: {next_line}",
        "",
    ]


def _self_test_bwrx_us_event_model() -> None:
    permit = _bwrx_stage("TVA Clinch River BWRX-300 construction permit issued by NRC")
    if permit != "construction_permit_issued":
        raise RuntimeError(f"BWRX construction-permit regression: {permit}")

    application = _bwrx_stage("TVA Clinch River BWRX-300 operating license application submitted to NRC")
    if application != "operating_license_application":
        raise RuntimeError(f"BWRX operating-license application regression: {application}")

    start = _bwrx_stage("TVA Clinch River BWRX-300 construction started after board approval")
    if start != "construction_start":
        raise RuntimeError(f"BWRX construction-start regression: {start}")

    operation = _bwrx_stage("TVA Clinch River BWRX-300 begins commercial operation")
    if operation != "commercial_operation":
        raise RuntimeError(f"BWRX commercial-operation regression: {operation}")

    # 허가 '신청 검토' 문구는 허가 발급으로 오인하지 않는다.
    if _bwrx_stage("NRC reviews TVA Clinch River BWRX-300 construction permit application") is not None:
        raise RuntimeError("BWRX permit-application false-positive regression")

    # 프로젝트 소개 페이지의 향후 milestone 목록은 현재 실행단계가 아니다.
    generic = (
        "TVA Clinch River BWRX-300 project milestones include future construction, "
        "fuel loading, commissioning and commercial operation."
    )
    if _bwrx_stage(generic) is not None:
        raise RuntimeError("BWRX generic-future-milestone false-positive regression")


def _render_bwrx_us(item: dict, idx: int, now: dt.datetime) -> list[str]:
    stage = str(item.get("stage") or "")
    label = BWRX_STAGE_LABELS.get(stage, item.get("status") or "상태 변화")
    return [
        f"## {idx}. [확정] TVA Clinch River BWRX-300",
        f"- 핵심 변화: {label}",
        "- 현재 기준: 300MW급 BWRX-300 · NRC 건설허가(CPAR-2)는 이미 발급됐지만 건설허가 ≠ 실제 착공 ≠ 운영허가입니다.",
        "- 매출 연결: GE Vernova Hitachi의 노형·주기기와 TVA의 실제 자본집행·본발주가 확인돼야 공급망 매출이 구체화됩니다. 한국 기업의 Clinch River 직접수주는 별도 확인 전에는 확정하지 않습니다.",
        "- 병목·실패모드: TVA 최종 자본승인, 장주기 기자재 발주, 실제 착공, NRC 운영허가, 시운전·연료장전 순으로 남아 있으며 한 단계 지연되면 상업운전 시간표도 밀립니다.",
        f"- 출처: [{item.get('source') or '공식자료'}]({item.get('link') or BWRX_NRC_PROJECT}) · {item.get('published_kst') or item.get('published_utc') or '확인 불가'}",
        "- 다음 확인: TVA 자본승인/FID → 주기기·장주기 본발주 → 착공 → 운영허가 신청·발급 → 연료장전·시운전 → 상업운전",
        "",
    ]



def _temelin_fold(value: str) -> str:
    value = unicodedata.normalize("NFKD", clean_text(value)).casefold()
    # Remove Czech combining accents, then recompose Hangul jamo into Korean syllables.
    folded = "".join(x for x in value if not unicodedata.combining(x))
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", folded))


def _temelin_official_publisher(url: str) -> bool:
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")
    except (ValueError, TypeError):
        return False
    approved = (
        "motir.go.kr", "korea.kr", "mpo.gov.cz", "cez.cz", "gov.cz",
        "khnp.co.kr", "khnpcesko.cz", "sujb.gov.cz", "commission.europa.eu", "ec.europa.eu",
        "europarl.europa.eu", "consilium.europa.eu", "eur-lex.europa.eu",
    )
    return any(host == x or host.endswith("." + x) for x in approved)



def _czech_direct_case_body_ok(stage: str, raw: str) -> bool:
    body = _temelin_fold(raw)
    compact = re.sub(r"[^0-9a-z가-힣]+", "", body)
    if len(body) < 350:
        return False
    if stage == "dukovany_cooperation_ended_transition":
        return all(x in compact for x in (
            "두코바니", "공동협력협약", "1120", "종료", "1126",
            "신규시공사", "후속조치", "착수", "1210", "이행점검협의체",
        )) and ("20261126" in compact or "26일" in body or "11.26" in body)
    if stage == "dukovany_bidder_candidates_named":
        return all(x in compact for x in (
            "dukovan", "khnp", "hyundaiengineeringconstruction", "samsungct",
            "nejpravdepodobnejsi", "kandidat",
        ))
    return False


def _czech_recovery_items(now: dt.datetime, already_known: set[str]) -> tuple[list[dict], int, int]:
    # Finite recovery window fits inside the existing eight-day receipt retention.
    # No article gets promoted solely because its URL is known: validate live body.
    from concurrent.futures import ThreadPoolExecutor
    cases = [
        spec for spec in CZECH_DIRECT_CASES
        if spec["stage"] not in already_known
        and dt.timedelta(0) <= now.astimezone(UTC) - dt.datetime.fromisoformat(spec["published"])
        <= dt.timedelta(hours=CZECH_DIRECT_RECOVERY_HOURS)
    ]

    def fetch_case(spec):
        stage = spec["stage"]
        for name, url in spec["sources"]:
            try:
                raw, error = shared_fetch_text(
                    url, "KHS-Czech-nuclear-watch contact=github-actions",
                    timeout=8, attempts=1,
                    response_validator=lambda body: None if _czech_direct_case_body_ok(stage, body)
                    else "Czech nuclear event identity/body mismatch",
                )
                if not error and raw and _czech_direct_case_body_ok(stage, raw):
                    return {
                        "kind": "temelin_large_nuclear", "stage": stage,
                        "status": TEMELIN_STAGES[stage], "title": spec["title"],
                        "source": name, "link": url, "publisher_url": url,
                        "published_utc": spec["published"],
                        "published_kst": spec["published_label"],
                        "official": spec["official"], "verified": True,
                        "verification": "공식 원문 본문 직접 검증" if spec["official"]
                        else "직접 인터뷰 또는 실명 발언 인용 본문 검증; 후보 단계",
                    }
            except Exception:
                continue
        return None

    if not cases:
        return [], 0, 0
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(fetch_case, cases))
    found = [item for item in results if item is not None]
    for spec, item in zip(cases, results):
        print(f"czech_direct_recovery stage={spec['stage']} verified={str(item is not None).lower()}")
    return found, len(found), len(cases) - len(found)


def _czech_delivery_receipts(sent: dict) -> tuple[dict[str, dict], set[str]]:
    """Only complete receipts (or all confirmed parts) close an event.

    Part acknowledgments come from the existing chat.id/message_id validator.
    A partial set is not success and blocks an automatic whole-message resend.
    """
    confirmed: dict[str, dict] = {}
    partial: dict[tuple[str, str, int], dict[int, int]] = {}
    titles = {CZECH_TITLE_PREFIX + label: stage for stage, label in TEMELIN_STAGES.items()}
    if not isinstance(sent, dict):
        return confirmed, set()
    for row in sent.values():
        if not isinstance(row, dict) or row.get("route") != "westinghouse":
            continue
        stage = titles.get(str(row.get("title") or "").strip())
        msg = row.get("message_id")
        sent_at = str(row.get("sent_at_utc") or "")
        if not stage or type(msg) is not int or msg <= 0 or not sent_at:
            continue
        try:
            at = dt.datetime.fromisoformat(sent_at.replace("Z", "+00:00"))
            if at.tzinfo is None or at.astimezone(UTC) <= TEMELIN_CUTOFF_UTC:
                continue
        except (TypeError, ValueError):
            continue
        if "part_index" in row:
            index, count = row.get("part_index"), row.get("part_count")
            digest = str(row.get("parent_digest") or "")
            if digest and type(index) is int and type(count) is int and 1 <= index <= count <= 20:
                partial.setdefault((stage, digest, count), {})[index] = msg
            continue
        ids = row.get("message_ids")
        if isinstance(ids, list) and ids and all(type(x) is int and x > 0 for x in ids):
            confirmed[stage] = {"stage": stage, "status": TEMELIN_STAGES[stage],
                                "message_ids": ids, "sent_at_utc": sent_at,
                                "verification": "지정 경로의 전체 Telegram 전송 영수증"}
    held = set()
    for (stage, _digest, count), parts in partial.items():
        if stage in confirmed:
            continue
        if set(parts) == set(range(1, count + 1)):
            confirmed[stage] = {"stage": stage, "status": TEMELIN_STAGES[stage],
                                "message_ids": [parts[i] for i in range(1, count + 1)],
                                "verification": "모든 Telegram 메시지 부분의 성공 영수증 확인"}
        else:
            held.add(stage)
    return confirmed, held - set(confirmed)


def _czech_reconcile_receipts(events: dict) -> tuple[bool, set[str]]:
    path = DATA_DIR / "khs_telegram_delivery_seen.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        sent = data["sent"]
        if not isinstance(sent, dict):
            raise ValueError("invalid sent map")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"czech_delivery_receipts=unavailable error={type(exc).__name__}; Czech send held")
        return False, set()
    confirmed, held = _czech_delivery_receipts(sent)
    for stage, receipt in confirmed.items():
        if stage not in events:
            events[stage] = receipt
            print(f"czech_confirmed_after_telegram_ack=true stage={stage}")
    for stage in sorted(held):
        print(f"czech_delivery_partial_hold=true stage={stage}")
    return True, held


def _dukovany_additional_stage(title: str) -> str | None:
    t = _temelin_fold(title)[:400]
    if not any(x in t for x in ("두코바니", "dukovan")):
        return None
    if any(x in t for x in ("테믈린", "temelin", "냉각탑", "chladic", "cooling tower",
                              "예정", "계획", "검토", "추진", "가능성", "전망", "후보",
                              "planned", "plans", "expects", "expected", "will ", "could",
                              "planuje", "pripravuje", "mohly", "mohl", "ma byt", "chce ")):
        return None
    if any(x in t for x in ("1~4호기", "1·4호기", "기존 원전", "기존 호기",
                            "1. - 4.", "1. – 4.", "stávajících", "stavajicich", "provozu")):
        return None
    new_contractor = any(x in t for x in (
        "신규 시공사", "새 시공사", "new construction contractor", "new construction supplier",
        "noveho stavebniho dodavatele", "novy stavebni dodavatel", "noveho dodavatele stavebnich prac",
    ))
    new_project = any(x in t for x in (
        "5·6호기", "5, 6호기", "신규 원전", "신규 5", "새 원전", "신규 호기",
        "new nuclear units", "new nuclear blocks", "nove jaderne bloky", "novych jadernych bloku",
        "dukovany ii", "dukovany 5", "두코바니 5",
    ))
    if new_contractor:
        if any(x in t for x in ("사전설명회 개최", "입찰설명회 개최", "briefing held",
                                "informacni setkani probehlo")):
            return "dukovany_prebid_briefing_held"
        if any(x in t for x in ("zahajila vyberove rizeni", "zahajeno vyberove rizeni",
                                "vypsala tendr", "vyhlasen tendr")):
            return "dukovany_new_tender"
        if any(x in t for x in ("vybrala noveho", "dodavatel byl vybran")):
            return "dukovany_contractor_selected"
        if any(x in t for x in ("podepsala smlouvu", "uzavrela smlouvu", "smlouva podepsana")):
            return "dukovany_construction_contract_signed"
    if new_project:
        if any(x in t for x in ("건설허가 신청서 제출", "건설허가 신청서 접수", "건설허가 신청 완료",
                                "construction permit application submitted", "podala zadost o povoleni k vystavbe")):
            return "dukovany_permit_application_submitted"
        if any(x in t for x in ("건설허가 발급", "건설허가 승인 완료", "construction permit granted",
                                "construction permit issued", "vydal povoleni k vystavbe")):
            return "dukovany_construction_permit_issued"
    return None



def _temelin_milestone(title: str) -> str | None:
    extra = _dukovany_additional_stage(title)
    if extra:
        return extra
    text = _temelin_fold(title)[:300]
    # 두코바니 시공사 변경은 테믈린 3·4호기의 실제 수주와 별개의 사건이다.
    # 단순 조달 계획, 결렬, 정부 독려, 시공 계약 협의가 확정으로 승격되지 않게 한다.
    if ("두코바니" in text or "dukovany" in text) and not (
        "테믈린" in text or "temelin" in text
    ):
        if any(x in text for x in ("검토", "계획", "예정", "전망", "추진", "고려",
                                    "기대", "논의", "협상", "결렬", "종료", "우려",
                                    "may ", "plan", "expect", "talks", "negotiat",
                                    "could", "propos", "consider", "to select")):
            return None
        if re.search(r"(?:new|신규|새).{0,35}(?:construction contractor|시공사|construction consortium).{0,45}(?:selected|선정 확정|선정 완료)", text) or re.search(r"(?:두코바니|dukovany).{0,75}(?:신규 시공사 선정 완료|새 시공사 선정 완료)", text):
            return "dukovany_contractor_selected"
        if re.search(r"(?:두코바니|dukovany).{0,90}(?:new construction contract signed|신규 시공계약 체결|새 시공계약 체결)", text):
            return "dukovany_construction_contract_signed"
        if re.search(r"(?:두코바니|dukovany).{0,90}(?:신규 시공사 입찰 공고|새 시공사 입찰 개시|new construction contractor tender launched)", text):
            return "dukovany_new_tender"
        return None
    if ("industrial accelerator act" in text or "산업가속화법" in text) and (
        "nuclear" in text or "원전" in text or "jader" in text
    ):
        return "eu_iaa_enacted" if (
            any(x in text for x in ("enters into force", "entered into force", "official journal", "최종 발효"))
            and not any(x in text for x in ("proposed", "proposal", "예정", "검토", "would"))
        ) else None
    if "테믈린" not in text and "temelin" not in text:
        return None
    if any(x in text for x in ("smr", "small modular", "rolls-royce", "롤스로이스")):
        return None
    # 테믈린 1·2호기 가동/정비나 '대형원전' 일반 기사는 후보가 아니다.
    if not (re.search(r"3\s*(?:[·./,&-]|and|및|a)\s*4", text)
            or any(x in text for x in ("대형원전", "대형 원전", "new nuclear units", "nove bloky",
            "two new blocks", "dva nove bloky", "two new nuclear units"))):
        return None
    # 단순 회의·계획·기대·추정은 수주 확정 단계로 올리지 않는다.
    if any(x in text for x in (
        "검토", "추진 여부", "기대", "계획", "예상", "전망", "가능성", "논의", "협력", "촉구", "요구", "주장",
        "예정", "우선협상 가능", "consider", "proposed", "planned", "expects", "may ",
        "possible", "could", "potential", "option included", "선택권 포함",
    )):
        return None
    rules = (
        ("option_ended", r"(?:테믈린|temelin).{0,85}(?:옵션|선택권|option).{0,30}(?:만료|취소|철회|expired|cancelled)"),
        ("construction_started", r"(?:테믈린|temelin).{0,85}(?:실제 착공|착공 개시|construction started|broke ground)"),
        ("equipment_order", r"(?:테믈린|temelin).{0,85}(?:주기기|원자로|증기발생기|기자재|equipment).{0,35}(?:본발주|발주 확정|order placed)"),
        ("construction_license", r"(?:테믈린|temelin).{0,85}(?:건설허가 발급|건설허가 승인|construction permit issued|construction license granted)"),
        ("financing_closed", r"(?:테믈린|temelin).{0,85}(?:금융 종결|자금조달 확정|financing closed|financial close)"),
        ("epc_signed", r"(?:테믈린|temelin).{0,85}(?:epc|건설 본계약|건설계약).{0,30}(?:체결|서명|signed|executed)"),
        ("option_exercised", r"(?:테믈린|temelin).{0,85}(?:선택권|옵션|option).{0,25}(?:행사|발동|exercised|activated)"),
        ("government_decision", r"(?:테믈린|temelin).{0,85}(?:건설 최종 결정|건설 승인|construction approved)"),
        ("government_decision", r"(?:government|vlada).{0,75}(?:approved construction|approves construction|schvalila vystavbu).{0,75}(?:temelin|테믈린)"),
        ("government_decision", r"(?:government|vlada).{0,85}(?:temelin|테믈린).{0,45}(?:approved|schvalila).{0,30}(?:construction|vystavbu|건설)"),
    )
    for stage, pattern in rules:
        if re.search(pattern, text):
            return stage
    # 문장의 순서가 뒤집힌 국제 발표도 처리한다.
    if re.search(r"(?:signs|signed|체결).{0,60}epc.{0,65}(?:테믈린|temelin)", text):
        if "dukovany" not in text and "두코바니" not in text:
            return "epc_signed"
    if re.search(r"(?:exercised|행사|uplatnil|uplatnila).{0,60}(?:option|선택권|옵션|opci).{0,70}(?:테믈린|temelin)", text):
        return "option_exercised"
    if re.search(r"(?:podepsali|uzavreli).{0,80}(?:smlouvu|epc).{0,60}(?:temelin|테믈린)", text):
        return "epc_signed"
    return None


def collect_temelin_milestones(now: dt.datetime, already_known: set[str] | None = None) -> list[dict]:
    from concurrent.futures import ThreadPoolExecutor
    candidates: dict[str, dict] = {}
    failures = 0
    successes = 0

    def fetch_query(pair):
        source_name, query = pair
        try:
            rss, failure = shared_fetch_text(
                _google_news_url(query),
                "KHS-Temelin-nuclear-watch contact=github-actions",
                timeout=8, attempts=1,
            )
            if failure is not None or not rss:
                raise RuntimeError(failure or "empty RSS response")
            root = ET.fromstring(rss)
            if root.tag.split("}")[-1].lower() != "rss" or root.find("channel") is None:
                raise ValueError("not a Google News RSS document")
            return source_name, root, ""
        except Exception as exc:
            return source_name, None, type(exc).__name__

    # Bound Czech collection latency without changing other watchers or shared fetch code.
    with ThreadPoolExecutor(max_workers=5) as executor:
        results = list(executor.map(fetch_query, TEMELIN_OFFICIAL_QUERIES))
    for source_name, root, error in results:
        if root is None:
            failures += 1
            print(f"temelin_rss_error source={source_name} error={error}")
            continue
        successes += 1
        for node in root.findall(".//item"):
            source_node = node.find("source")
            publisher_url = (source_node.attrib.get("url") or "") if source_node is not None else ""
            if not _temelin_official_publisher(publisher_url):
                continue
            title = _clean_rss_title(node.findtext("title") or "")
            stage = _temelin_milestone(title)
            if not stage:
                continue
            published_text = (node.findtext("pubDate") or "").strip()
            if not published_text:
                continue
            try:
                published = parsedate_to_datetime(published_text)
                if published.tzinfo is None:
                    continue
                published = published.astimezone(UTC)
            except (TypeError, ValueError, IndexError, OverflowError):
                continue
            if published <= TEMELIN_CUTOFF_UTC or published > now.astimezone(UTC) + dt.timedelta(minutes=10):
                continue
            if now.astimezone(UTC) - published > dt.timedelta(days=30):
                continue
            item = {
                "kind": "temelin_large_nuclear", "stage": stage,
                "status": TEMELIN_STAGES[stage], "title": title,
                "source": clean_text(source_node.text) or source_name,
                "publisher_url": publisher_url,
                "link": clean_text(node.findtext("link") or ""),
                "published_utc": published.isoformat(timespec="seconds"),
                "published_kst": published.astimezone(KST).isoformat(timespec="seconds"),
                "official": True, "verified": False,
                "verification": "공식기관 발행 RSS 제목 확인; 개별 원문·계약조건 검증 전",
            }
            current = candidates.get(stage)
            if not current or item["published_utc"] > current["published_utc"]:
                candidates[stage] = item
    direct, direct_ok, direct_failures = _czech_recovery_items(now, already_known or set())
    for item in direct:
        candidates[item["stage"]] = item
    total_failures = failures + direct_failures
    total_successes = successes + direct_ok
    state = "unknown" if not total_successes else ("partial" if total_failures else "checked")
    print(f"temelin_source_status={state} rss_successes={successes} rss_failures={failures} "
          f"direct_verified={direct_ok} direct_failures={direct_failures}")
    print(f"temelin_official_stage_candidates={len(candidates)} rss_failures={failures}")
    return sorted(candidates.values(), key=lambda item: item["published_utc"])


def _self_test_temelin_milestones() -> None:
    examples = (
        ("두코바니 계약에 테믈린 3·4호기 선택권 포함", None),
        ("두코바니 다음은 테믈린…김정관, 체코서 원전 추가 수주전", None),
        ("테믈린 3·4호기 건설 여부 검토", None),
        ("체코 정부, 테믈린 3·4호기 건설 최종 결정", "government_decision"),
        ("체코 정부, 테믈린 3·4호기 옵션 행사", "option_exercised"),
        ("ČEZ, 테믈린 3·4호기 EPC 본계약 체결", "epc_signed"),
        ("ČEZ, 테믈린 3·4호기 건설허가 발급", "construction_license"),
        ("ČEZ, 테믈린 3·4호기 실제 착공", "construction_started"),
        ("Czech government approved construction of Temelin units 3 and 4", "government_decision"),
        ("Vláda schválila výstavbu Temelín 3 a 4", "government_decision"),
        ("ČEZ uplatnila opci na Temelín 3 a 4", "option_exercised"),
        ("KHNP signs EPC contract for Temelin units 3 and 4", "epc_signed"),
        ("ČEZ signs early works contract for Temelin SMR with Rolls-Royce", None),
        ("Industrial Accelerator Act nuclear enters into force", "eu_iaa_enacted"),
        ("Commission proposed Industrial Accelerator Act for nuclear", None),
        ("두코바니 5·6호기 EPC 계약 체결", None),
        ("김정관 장관 다음주 체코 방문 계획 없음(10.21 헤럴드경제 정부 정정)", None),
        ("두코바니 기존 시공사 협상 결렬·대우 두산 협상 종료", None),
        ("두코바니 원전 새로운 시공사 선정 예정", None),
        ("두코바니 새 시공사 선정 완료", "dukovany_contractor_selected"),
        ("두코바니 신규 시공계약 체결", "dukovany_construction_contract_signed"),
        ("두코바니 신규 시공사 입찰 공고", "dukovany_new_tender"),
        ("Dukovany new construction contractor selected", "dukovany_contractor_selected"),
        ("Dukovany new construction contractor tender launched", "dukovany_new_tender"),
        ("Dukovany negotiations with existing consortium ended", None),
    )
    if _temelin_fold("테믈린") != "테믈린":
        raise RuntimeError("Temelin Korean Hangul recomposition regression")
    if _temelin_fold("Temelín") != "temelin":
        raise RuntimeError("Temelin Czech accent-folding regression")
    for headline, want in examples:
        got = _temelin_milestone(headline)
        if got != want:
            raise RuntimeError(f"Temelin stage regression {headline!r}: {got!r} != {want!r}")
    if not _temelin_official_publisher("https://mpo.gov.cz"):
        raise RuntimeError("Temelin official source whitelist regression")
    if _temelin_official_publisher("https://mpo.gov.cz.fake.example"):
        raise RuntimeError("Temelin official source spoofing regression")
    assert TEMELIN_OPTION_TENOR_YEARS == 5
    assert TEMELIN_OPTION_REACTOR_DESIGN == "APR1000"
    assert TEMELIN_OPTION_EXPECTED_NET_MW_PER_UNIT == 1000
    if TEMELIN_HISTORICAL_BASELINE["option_2025"]["option_tenor_years"] != 5:
        raise RuntimeError("Temelin 5-year option baseline regression")

    assert _temelin_milestone("두코바니 신규 시공사 입찰 사전설명회 개최") == "dukovany_prebid_briefing_held"
    assert _temelin_milestone("두코바니 신규 시공사 입찰 사전설명회 개최 예정") is None
    assert _temelin_milestone("두코바니 신규 5·6호기 건설허가 신청서 제출") == "dukovany_permit_application_submitted"
    assert _temelin_milestone("두코바니 신규 원전 건설허가 발급") == "dukovany_construction_permit_issued"
    assert _temelin_milestone("두코바니 냉각탑 입찰 공고") is None
    assert _temelin_milestone("KHNP zahajila vyberove rizeni na noveho stavebniho dodavatele pro Dukovany") == "dukovany_new_tender"
    assert _temelin_official_publisher("https://www.khnpcesko.cz/")
    assert not _temelin_official_publisher("https://khnpcesko.cz.invalid/")
    sample = ("2026-11-26 산업통상부 한수원 두코바니 원전 시공분야 공동협력 협약 종료 "
              "(11.20일) 이후 11.26일 점검. 신규 시공사 선정 후속조치에 착수. "
              "12.10일 이행점검 협의체 개최 예정. ") * 4
    assert _czech_direct_case_body_ok("dukovany_cooperation_ended_transition", sample)
    assert not _czech_direct_case_body_ok("dukovany_cooperation_ended_transition", "11월 26일 원전 점검")
    sample = ("KHNP Dukovanech Hyundai Engineering & Construction Samsung C&T "
              "nejvaznejsimi kandidaty nejpravdepodobnejsimi uchazeci. ") * 4
    assert _czech_direct_case_body_ok("dukovany_bidder_candidates_named", sample)
    stage = "dukovany_cooperation_ended_transition"
    title = CZECH_TITLE_PREFIX + TEMELIN_STAGES[stage]
    receipt = {"route": "westinghouse", "title": title, "message_id": 101,
               "sent_at_utc": "2026-11-29T13:00:00Z", "parent_digest": "case",
               "part_index": 1, "part_count": 2}
    confirmed, held = _czech_delivery_receipts({"one": receipt})
    assert not confirmed and held == {stage}
    confirmed, held = _czech_delivery_receipts({"one": receipt, "two": {
        **receipt, "part_index": 2, "message_id": 102}})
    assert confirmed[stage]["message_ids"] == [101, 102] and not held
    confirmed, held = _czech_delivery_receipts({"other": {
        "route": "policy", "title": title, "message_id": 101,
        "message_ids": [101], "sent_at_utc": "2026-11-29T13:00:00Z"}})
    assert not confirmed and not held
    print("czech_transition_recovery_and_receipts_regression=passed")
    _self_test_poland_epc_milestones()


def _render_temelin_milestone(item: dict, idx: int) -> list[str]:
    stage = item["stage"]
    if stage == "dukovany_cooperation_ended_transition":
        return [
            f"## {idx}. [공식자료 확인·누락 복구] 체코 두코바니",
            "- 핵심 변화: 10월 29일 시공계약 협상 종료 → 11월 20일 대우건설·두산에너빌리티 컨소시엄과 시공분야 공동협력 협약 종료 공식화 → 11월 26일 산업부 회의에서 후속 조치 착수 확인.",
            "- 현재 판정: 기존 체코 발주처-한수원 EPC 본계약 해지 아님. 신규 시공사 선정·본계약·별도 기자재 수주는 아직 확정 전.",
            "- 다음 일정: 12월 10일 제4차 한·체코 이행점검 협의체 개최 예정. 기존 2027년 4월 건설허가 신청·2027년 7월 신규 시공사 선정 목표·2029년 11월 착공 목표 유지.",
            "- 한국 기업: 한수원·한전기술·한전원자력연료·한전KPS 참여. 두산에너빌리티의 시공 협상과 별도 주기기 계약을 구분.",
            f"- 출처: [{item['source']}]({item['link']}) · {item['published_kst']}",
            "- 기존 시공사 선정 일정·발주사 협의·입찰 개시·선정·시공계약을 별도로 확인.",
            "",
        ]
    if stage == "dukovany_bidder_candidates_named":
        return [
            f"## {idx}. [한수원 직접 발언 보도·수주 미확정] 체코 두코바니",
            "- 핵심 변화: 한수원 최일경 부사장이 체코 공영방송 인터뷰에서 현대건설과 삼성물산을 유력 시공 후보로 제시.",
            "- 현재 판정: 관심·후보 단계이며 입찰 참여·컨소시엄 구성·선정·계약·매출은 미확정. 2027년 7월까지 시공사 문제 해결 목표.",
            "- 투자 의미: 시공사 경쟁 및 공사비·책임 분담이 핵심이며, 기존 한수원-체코 발주처 EPC 및 기자재 계약과 별개.",
            f"- 출처: [{item['source']}]({item['link']}) · {item['published_kst']}",
            "- 다음 확인: 사전설명회 실제 개최 → 입찰 공고 → 참여 업체 확정 → 낙찰·선정 → 계약 공시.",
            "",
        ]
    if stage.startswith("dukovany_"):
        return [
            f"## {idx}. [공식기관 발행제목 확인] 체코 두코바니 시공계약 후속 변화",
            f"- 핵심 변화: {TEMELIN_STAGES[stage]}에 해당하는 공식기관 발행 제목이 확인됐습니다. 개별 원문·계약·허가 문서 확인 전입니다. 기존 체코 발주처-KHNP EPC 전체 계약의 해지는 아닙니다.",
            "- 숫자: 두코바니 5·6호기 총 2기. 신규 시공사 계약금액·공급범위·원가·마진은 개별 계약서 확인 전 미확정입니다.",
            "- 한국 기업·매출 연결: 한국수력원자력·대우건설·두산에너빌리티의 시공사 역할과 실제 기자재 공급계약은 분리합니다. 새 계약 당사자 확인 전 특정 기업 수주로 계산하지 않습니다.",
            "- 병목·실패모드: 시공사 재선정, 건설비 협상, 현지화 비중, 체코 허가·부지공사 일정이 지연될 수 있습니다. 테믈린 3·4호기 선택권 행사와 혼동하지 않습니다.",
            f"- 출처: [{item['source']}]({item['link']}) · {item['published_kst']} · [발행기관]({item['publisher_url']})",
            "- 과거 공식 기준선: [한수원 2026년 10월 29일 협상 종료](https://www.khnpcesko.cz/blog/khnp-ukoncila-jednani-o-smlouve-na-stavebni-prace-pro-projekt-dukovany-bez-dosaz) / [산업통상부 11월 3일 후속 관리](https://english.motir.go.kr/eng/article/EATCLdfa319ada/2774/view)",
            "- 다음 확인: 신규 시공사 공식 선정 → 시공계약 금액·범위 → 체코 건설허가 → 부지 정지·착공 → 실제 기성·대금 회수",
            "",
        ]
    return [
        f"## {idx}. [공식기관 발행제목 확인] 체코 테믈린 3·4호기",
        f"- 핵심 변화: {TEMELIN_STAGES[stage]}. 공식기관이 새 단계에 해당하는 발표 제목을 공개했습니다. 실제 계약 조건은 원문·계약서로 별도 확인합니다.",
        f"- 숫자: 후속 대형원전 선택권 2기·기간 5년. 행사 시 후보 노형 {TEMELIN_OPTION_REACTOR_DESIGN}, 순전기출력 약 {TEMELIN_OPTION_EXPECTED_NET_MW_PER_UNIT:,}MW/기(부지별 달라질 수 있음), 2기 합계 약 {2*TEMELIN_OPTION_EXPECTED_NET_MW_PER_UNIT:,}MW. 테믈린 별도 확정 계약금액·신규 수주액은 미확정입니다.",
        "- 한국 기업·매출 연결: 두코바니 팀코리아는 한국수력원자력·한국전력기술·두산에너빌리티·대우건설·한전원자력연료·한전KPS입니다. 테믈린 3·4호기 신규 계약은 아직 별도로 확인해야 하며, 신규 계약·공급품목·고객 확인 뒤 해당 기업 매출로 분류합니다.",
        "- 병목·실패모드: 체코 최종 투자결정, 2025년 선택권 행사, 자금조달, 현지 공급망 비중, EU 산업가속화법안 제3국 조달요건, 인허가가 결정적입니다. 테믈린 Rolls-Royce SMR는 별개 사업입니다.",
        f"- 출처: [{item['source']}]({item['link']}) · {item['published_kst']} · [발행기관]({item['publisher_url']})",
        f"- 과거 공식 기준선: [체코 정부 2025년 계약]({TEMELIN_OPTION_SOURCE}) / [ČEZ 5년 선택권·APR1000 조건]({TEMELIN_CEZ_SOURCE}) / [2026년 10월 20일 장관 협의]({TEMELIN_MEETING_SOURCE})",
        "- 다음 확인: 건설 결정 → 옵션 행사 → EPC 본계약 → 금융·허가 → 기자재 본발주 → 착공. EU 원산지·조달 예외 별도 검증",
        "",
    ]




def _poland_epc_official_publisher(url: str) -> bool:
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")
    except (ValueError, TypeError):
        return False
    hosts = ("pej.pl", "gov.pl", "paa.gov.pl", "westinghousenuclear.com", "bechtel.com")
    return any(host == base or host.endswith("." + base) for base in hosts)


def _poland_epc_stage(title: str) -> str | None:
    title = _temelin_fold(title)[:340]
    # 계약 당사자·현장 또는 폴란드 최초 원전의 명시적인 문맥이 필수다.
    is_poland = any(x in title for x in (
        "poland", "polsk", "pej", "lubiatowo", "kopalino",
        "폴란드", "초대형 폴란드 원전",
    ))
    is_project = any(x in title for x in (
        "nuclear", "jadrow", "elektrown", "원전", "ap1000", "westinghouse",
        "bechtel", "epc",
    ))
    if not (is_poland and is_project):
        return None

    # 2026년 말→2027년 1분기 목표 변경은 이미 확인된 과거 기준선이다.
    # 그 이후의 명시적 추가 연기만 별도 사건으로 인정한다.
    late = any(x in title for x in (
        "2028", "second half of 2027", "2027 h2", "2027 q2", "2027 q3",
        "2027 q4", "2nd quarter 2027", "3rd quarter 2027",
        "2027년 하반기", "2027년 2분기", "2027년 3분기", "2027년 4분기",
        "drugiej polowie 2027", "ii kwartale 2027", "iii kwartale 2027",
    ))
    shift = any(x in title for x in (
        "delay", "postpon", "defer", "push back", "przesunie",
        "opozn", "odloz", "지연", "연기", "늦춰",
    ))
    if "epc" in title and late and shift:
        return "epc_signing_delayed_again"

    if (
        any(x in title for x in ("negotiations collapsed", "negotiations terminated",
                                 "talks ended", "zerwan", "zakonczono negocjacje",
                                 "협상 결렬", "협상 종료"))
        and any(x in title for x in ("epc", "westinghouse", "bechtel"))
    ):
        return "epc_negotiations_terminated"

    # 계획·기대·주요 상업조건·선행작업 계약을 전체 EPC 계약 체결로 오인하지 않는다.
    if any(x in title for x in (
        "expected", "expects", "planned", "planning", "plans to", "scheduled",
        "targeted", "forecast", "to be poured", "would", "set to sign", "to sign",
        "will sign", "aims to", "may sign", "due to sign", "prepar",
        "negotiat", "talks", "terms", "framework", "preliminary",
        "conditional", "main commercial", "early works",
        "podpisanie", "planuje", "planowane", "planowan", "negocj", "warunki handlowe",
        "uzgodnil", "wstepn", "warunkow", "przygotow",
        "예상", "계획", "예정", "검토", "협상", "합의", "조건부", "본계약 추진",
    )):
        return None

    # '허가 신청'이나 부지 준비 공사 허가는 원자력시설 건설허가가 아니다.
    construction_licence = any(x in title for x in (
        "nuclear construction licence", "nuclear construction license",
        "nuclear construction permit",
        "nuclear plant construction permit", "zezwolenie na budowe obiektu jadrowego",
        "원자력시설 건설허가",
    ))
    granted = any(x in title for x in (
        "issued", "granted", "approved", "wydano", "udzielono", "otrzymal",
        "발급", "승인",
    ))
    if construction_licence and granted:
        return "nuclear_construction_license"

    if any(x in title for x in ("financial close", "financing closed", "financial closing",
                                "zamkniecie finansowania", "금융 종결", "금융조달 종결")):
        return "financing_closed"

    if any(x in title for x in ("first nuclear concrete poured", "first nuclear concrete",
                                "pierwszy beton jadrowy", "원자로 첫 콘크리트 타설")):
        return "first_nuclear_concrete"

    firm_order = any(x in title for x in (
        "firm orders placed", "unconditional purchase orders", "manufacturing orders placed",
        "production orders signed", "bezwarunkowe zamowienie",
        "확정 제작발주", "본제작 발주",
    ))
    if firm_order and any(x in title for x in ("reactor", "ap1000", "원자로", "jadrow", "원전")):
        return "firm_long_lead_order"

    signed = (
        bool(re.search(r"(?:\bsign\b|signs|signed|executed|concluded|podpisano|podpisala|"
                       r"zawarto|zawar[a-z]+).{0,85}(?:epc|"
                       r"engineering procurement construction|kontrakt|umow)", title))
        or bool(re.search(r"(?:epc|kontrakt epc|umow[a-z ]{0,15}epc).{0,85}"
                          r"(?:signed|executed|podpisan|zawart|체결)", title))
        or bool(re.search(r"(?:epc|건설 본계약).{0,45}(?:정식 체결|체결 완료)", title))
    )
    if signed and any(x in title for x in (
        "epc", "engineering procurement construction", "건설 본계약",
    )):
        return "epc_signed"
    return None


def collect_poland_epc_items(now: dt.datetime) -> list[dict]:
    candidates: dict[str, dict] = {}
    failures = 0
    successes = 0
    now_utc = now.astimezone(UTC)
    direct_successes = 0
    for source_name, feed_url in POLAND_EPC_DIRECT_FEEDS:
        try:
            feed, error = shared_fetch_text(
                feed_url, "KHS-Poland-AP1000-official-feed contact=github-actions",
                timeout=7, attempts=1,
            )
            if error is not None or not feed:
                raise RuntimeError(error or "empty official feed")
            root = ET.fromstring(feed)
            if not root.findall(".//item"):
                raise ValueError("official feed contains no RSS items")
            direct_successes += 1
            successes += 1
        except Exception as exc:
            failures += 1
            print(f"poland_epc_direct_source_error source={source_name} error={type(exc).__name__}")
            continue
        for node in root.findall(".//item"):
            title = clean_text(node.findtext("title") or "")
            stage = _poland_epc_stage(title)
            link = clean_text(node.findtext("link") or "")
            if not stage or not _poland_epc_official_publisher(link):
                continue
            try:
                published = parsedate_to_datetime(str(node.findtext("pubDate") or "").strip())
                if published.tzinfo is None:
                    continue
                published = published.astimezone(UTC)
            except (ValueError, TypeError, OverflowError, IndexError):
                continue
            if (
                published <= POLAND_EPC_CUTOFF_UTC
                or published > now_utc + dt.timedelta(minutes=10)
                or now_utc - published > dt.timedelta(hours=72)
            ):
                continue
            event = {
                "kind": "poland_ap1000_epc",
                "stage": stage, "status": POLAND_EPC_STAGES[stage],
                "title": title, "source": source_name,
                "publisher_url": feed_url, "link": link,
                "published_utc": published.isoformat(timespec="seconds"),
                "published_kst": published.astimezone(KST).isoformat(timespec="seconds"),
                "official_publisher_title": True, "official_direct_feed": True,
                "verified": False,
                "verification": "웨스팅하우스 공식 RSS 원문 제목·일시 직접 조회; 개별 계약서 확인 전",
            }
            current = candidates.get(stage)
            if current is None or (
                bool(event.get("official_direct_feed")), event["published_utc"]
            ) > (
                bool(current.get("official_direct_feed")), current["published_utc"]
            ):
                candidates[stage] = event

    for source_name, query in POLAND_EPC_QUERIES:
        try:
            body, error = shared_fetch_text(
                _google_news_url(query),
                "KHS-Poland-AP1000-EPC-watch contact=github-actions",
                timeout=7, attempts=1,
            )
            if error is not None or not body:
                raise RuntimeError(error or "empty RSS")
            root = ET.fromstring(body)
            successes += 1
        except Exception as exc:
            failures += 1
            print(f"poland_epc_rss_error source={source_name} error={type(exc).__name__}")
            continue
        for node in root.findall(".//item"):
            source_node = node.find("source")
            publisher_url = (
                str(source_node.attrib.get("url") or "")
                if source_node is not None else ""
            )
            if not _poland_epc_official_publisher(publisher_url):
                continue
            title = _clean_rss_title(node.findtext("title") or "")
            stage = _poland_epc_stage(title)
            if not stage:
                continue
            try:
                published = parsedate_to_datetime(
                    str(node.findtext("pubDate") or "").strip()
                )
                if published.tzinfo is None:
                    continue
                published = published.astimezone(UTC)
            except (ValueError, TypeError, OverflowError, IndexError):
                continue
            if (
                published <= POLAND_EPC_CUTOFF_UTC
                or published > now_utc + dt.timedelta(minutes=10)
                or now_utc - published > dt.timedelta(hours=72)
            ):
                continue
            event = {
                "kind": "poland_ap1000_epc",
                "stage": stage, "status": POLAND_EPC_STAGES[stage],
                "title": title,
                "source": clean_text(source_node.text) or source_name,
                "publisher_url": publisher_url,
                "link": clean_text(node.findtext("link") or ""),
                "published_utc": published.isoformat(timespec="seconds"),
                "published_kst": published.astimezone(KST).isoformat(timespec="seconds"),
                "official_publisher_title": True,
                "verified": False,
                "verification": "공식 발행자로 표시된 뉴스 RSS 제목 확인; 원문·최종 계약조건 직접 검증 전",
            }
            current = candidates.get(stage)
            if current is None or (
                not current.get("official_direct_feed")
                and event["published_utc"] > current["published_utc"]
            ):
                candidates[stage] = event
    status = "unknown" if successes == 0 else ("partial" if failures else "checked")
    print(
        f"poland_epc_source_status={status} direct_feeds_ok={direct_successes} successful_queries={successes} "
        f"failed_queries={failures} event_candidates={len(candidates)}"
    )
    # 실패한 원천 조회를 '공식 신규 발표 없음'으로 간주하지 않는다.
    return sorted(candidates.values(), key=lambda x: (
        POLAND_EPC_PRIORITY.get(x["stage"], 0), x["published_utc"]
    ), reverse=True)


def _poland_epc_confirmed_receipts(sent: dict) -> dict[str, dict]:
    confirmed: dict[str, dict] = {}
    if not isinstance(sent, dict):
        return confirmed
    for row in sent.values():
        if not isinstance(row, dict) or row.get("route") != "westinghouse":
            continue
        try:
            message_id = int(row.get("message_id") or 0)
        except (TypeError, ValueError):
            continue
        if message_id <= 0:
            continue
        title = str(row.get("title") or "").strip()
        sent_at = str(row.get("sent_at_utc") or "")
        if not title.startswith(POLAND_EPC_TITLE_PREFIX) or not sent_at:
            continue
        try:
            at = dt.datetime.fromisoformat(sent_at.replace("Z", "+00:00"))
            if at.tzinfo is None or at.astimezone(UTC) <= POLAND_EPC_CUTOFF_UTC:
                continue
        except (ValueError, TypeError):
            continue
        for stage, label in POLAND_EPC_STAGES.items():
            if title == POLAND_EPC_TITLE_PREFIX + label:
                before = confirmed.get(stage) or {}
                if sent_at > str(before.get("sent_at_utc") or ""):
                    confirmed[stage] = {
                        "status": label,
                        "route": "westinghouse",
                        "message_id": message_id,
                        "sent_at_utc": sent_at,
                        "evidence": "Telegram delivery_seen confirmed receipt",
                    }
                break
    return confirmed


def _poland_epc_reconcile_confirmed(seen: dict) -> int:
    path = DATA_DIR / "khs_telegram_delivery_seen.json"
    try:
        delivered = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print("poland_epc_delivery_state=missing; confirmed stages not advanced")
        return 0
    except (OSError, json.JSONDecodeError) as exc:
        print(f"poland_epc_delivery_state=unreadable error={type(exc).__name__}")
        return 0
    confirmed = _poland_epc_confirmed_receipts(delivered.get("sent"))
    if not confirmed:
        return 0
    records = seen.setdefault("poland_epc_confirmed_stages", {})
    created = 0
    for stage, receipt in confirmed.items():
        if stage not in records:
            records[stage] = receipt
            created += 1
    if created:
        print(f"poland_epc_confirmed_after_telegram_ack={created}")
    return created


def _self_test_poland_epc_milestones() -> None:
    fixtures = (
        ("Poland expects deal with US consortium for $50 billion nuclear plant", None),
        ("Westinghouse-Bechtel and PEJ Agree on Main Commercial Terms to Deliver First Polish Nuclear Power Plant", None),
        ("PEJ and Westinghouse Begin Long-Lead Item Procurement Process for Poland's First Nuclear Power Plant", None),
        ("PEJ signed preparatory engineering contract for Poland AP1000", None),
        ("Poland PEJ signs EPC contract with Westinghouse and Bechtel", "epc_signed"),
        ("Poland PEJ and Bechtel Sign EPC contract with Westinghouse", "epc_signed"),
        ("Poland PEJ first nuclear concrete planned for 2028", None),
        ("PEJ and Westinghouse executed EPC contract for Polish AP1000 plant", "epc_signed"),
        ("Poland PEJ EPC contract signing postponed to second half of 2027", "epc_signing_delayed_again"),
        ("PEJ Poland nuclear construction permit issued by PAA", "nuclear_construction_license"),
        ("PEJ Poland AP1000 plant financial close achieved", "financing_closed"),
        ("PEJ Poland nuclear plant first nuclear concrete poured", "first_nuclear_concrete"),
        ("Poland PEJ AP1000 reactor firm orders placed for long-lead equipment", "firm_long_lead_order"),
        ("Westinghouse signs AP1000 EPC contract in Bulgaria", None),
        ("Poland's Pomerania PEJ submits application for nuclear construction permit", None),
    )
    for title, want in fixtures:
        got = _poland_epc_stage(title)
        if got != want:
            raise RuntimeError(f"Poland EPC classification regression {title!r}: {got!r} != {want!r}")
    if not _poland_epc_official_publisher("https://pej.pl/") or not _poland_epc_official_publisher("https://bechtel.com/"):
        raise RuntimeError("Poland EPC official publisher allowlist regression")
    if _poland_epc_official_publisher("https://bechtel.com.attacker.invalid"):
        raise RuntimeError("Poland EPC publisher spoof regression")
    title = POLAND_EPC_TITLE_PREFIX + POLAND_EPC_STAGES["epc_signed"]
    raw = {
        "valid": {"route": "westinghouse", "title": title, "message_id": 2301,
                  "sent_at_utc": "2026-11-21T00:00:00+00:00"},
        "no_ack": {"route": "westinghouse", "title": POLAND_EPC_TITLE_PREFIX +
                   POLAND_EPC_STAGES["financing_closed"], "message_id": None,
                   "sent_at_utc": "2026-11-21T00:00:00+00:00"},
        "wrong_route": {"route": "policy", "title": POLAND_EPC_TITLE_PREFIX +
                        POLAND_EPC_STAGES["nuclear_construction_license"],
                        "message_id": 2302, "sent_at_utc": "2026-11-21T00:00:00+00:00"},
    }
    got = _poland_epc_confirmed_receipts(raw)
    if set(got) != {"epc_signed"} or got["epc_signed"]["message_id"] != 2301:
        raise RuntimeError("Poland EPC receipt-only seen-state regression")


def _render_poland_epc(item: dict, idx: int) -> list[str]:
    stage = str(item["stage"])
    return [
        f"## {idx}. [공식 발행자 제목·원문 검증 전] 폴란드 첫 AP1000 원전",
        f"- 이번 변화: {POLAND_EPC_STAGES[stage]} — {item['title']}",
        "- 기존 기준선: 2026-09-23 EPC 주요 상업조건 합의 → 10-08 장기 제작 기자재 조달 착수 → 11월 PEJ의 2027년 서명 전망. 이번 보도는 별도 EPC 본계약 체결 사실과 구분합니다.",
        "- 규모: AP1000 3기 · 발전용량 총 3,750MW · 2036/2037/2038년 순차 가동 목표. 전체 사업비를 웨스팅하우스의 확정 수주·매출로 계산하지 않습니다.",
        "- 확정 구분: 계약서·발주금액·핵심 원자력 기자재 발주·건설허가·현지 공급사 선정은 각각 별도의 사건입니다. 공식 발행자로 표기된 RSS 제목에 근거한 최초 경보이므로 원문 세부조건 검증이 필요합니다.",
        "- 한국기업 영향: 한국 원전 관련주에 곧바로 확정 매출을 배정할 수 없으며, 폴란드 PEJ–미국 컨소시엄 계약과 체코·한국 사업은 구별합니다.",
        f"- 출처: [{item['source']}]({item['link']}) · {item['published_kst']} · [발행기관]({item['publisher_url']})",
        "- 다음 확인: 발주처·원청 공식 계약서와 최종 총액 → 현지 공급·장기 제작 기자재 본발주 → 원자력시설 건설허가 → 첫 콘크리트 → 전력공급. 조건부 발주는 확정 제작발주와 분리합니다.",
        "",
    ]

def load_seen() -> dict:
    if not SEEN_PATH.exists():
        return {"seen": {}, "updated_at_kst": ""}
    try:
        return json.loads(SEEN_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"seen": {}, "updated_at_kst": ""}


def save_seen(seen: dict, now: dt.datetime) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    seen["updated_at_kst"] = now.isoformat(timespec="seconds")
    SEEN_PATH.write_text(json.dumps(seen, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _render_direct(item: dict, idx: int, now: dt.datetime) -> list[str]:
    ko_title = "미국, Westinghouse AP1000 원전·AI 전력 정책 지원 신호"
    if "80" in " ".join(item["matched"]):
        ko_title = "미국, Westinghouse 원전 건설 대형 지원 신호"
    source_label = SOURCE_LABELS.get(item["source"], item["source"])
    evidence = ", ".join(dict.fromkeys(TERM_LABELS.get(term, term) for term in item["matched"]))
    numeric = [
        TERM_LABELS.get(term, term)
        for term in item["matched"]
        if re.search(r"\d|\$", str(term))
    ]
    numbers_text = " · ".join(dict.fromkeys(numeric)) if numeric else "신규 확정 금액·기수는 원문 추가 확인 필요"
    return [
        f"## {idx}. [확정] {ko_title}",
        f"- 핵심 변화: 미국 공식자료에서 {evidence} 관련 원전 정책 지원 신호가 확인됐습니다.",
        f"- 숫자: {numbers_text}",
        "- 한국 기업·매출 연결: 이 공식자료만으로 한국 기업의 신규 수주·매출은 확정되지 않았습니다. Westinghouse 프로젝트별 사업권·기자재 계약이 확인돼야 실제 매출로 연결됩니다.",
        "- 병목·실패모드: DOE·NRC 일정, 프로젝트별 최종 발주, 현지조달 조건, 사업권·지식재산 조건이 늦어지면 정책 신호가 실제 수주로 전환되는 시점도 밀릴 수 있습니다.",
        f"- 출처: [{source_label}]({item['link']}) · {item['published_kst']}",
        "- 다음 확인: DOE/NRC 후속 일정 · 프로젝트별 발주 · 한국 공급망 계약 공시",
        "",
    ]


def _render_westinghouse_stake(item: dict, idx: int, now: dt.datetime) -> list[str]:
    status = item.get("status") or "추가 확인 필요"
    official = bool(item.get("official")) or _is_official_outlet(str(item.get("source") or ""))
    final = status in {"지분 거래 확정 신호"}
    label = "확정" if final else ("공식·미종결" if official else "보도")
    numbers = _wec_numbers(item.get("title") or "")
    numbers_text = " · ".join(numbers) if numbers else "지분율·가격·출자액 미확정"
    if official and status == "공식 프레임워크·최종계약 미체결":
        return [
            f"## {idx}. [{label}] 한국의 Westinghouse 지분 참여",
            "- 핵심 변화: Westinghouse/Brookfield·Cameco 공식자료에서 한국의 Westinghouse 지분 5~10% 투자가 프레임워크 조건으로 직접 확인됐습니다.",
            "- 숫자: 지분 5~10% · 다만 투자금액·최종 취득지분·종결일은 아직 미확정",
            "- 확정 수준: 프레임워크 조건은 공식 확인됐지만 비구속이며, 최종계약·실사·회사 승인·규제 승인이 남아 있습니다.",
            "- 한국 기업·매출 연결: 지분투자 자체와 AP1000 설계·조달·시공·기자재 수주는 별개입니다. 개별 사업권·공급계약이 나와야 한국 기업 매출로 승격합니다.",
            "- 병목·실패모드: 최종협상에서 지분율·가격·거버넌스 권리가 바뀌거나 거래가 종결되지 않을 수 있습니다.",
            f"- 출처: [{item['source']}]({item['link']}) · {item['published_kst']}",
            "- 다음 확인: 최종계약 체결 → 실사 완료 → 회사·규제 승인 → 지분 취득 종결 → 사업권·조달권 별도 계약",
            "",
        ]
    unconfirmed = status not in {"계약·합의 단계", "지분 거래 확정 신호", "공식 부인·정정"}
    return [
        f"## {idx}. [{'보도' if unconfirmed else '확정'}] 한국의 Westinghouse 지분 참여",
        f"- 핵심 변화: {item['title']}",
        f"- 숫자: {numbers_text}",
        "- 한국 기업·매출 연결: 한국전력·한국수력원자력 등의 지분 참여가 확정되더라도 지분투자와 AP1000 설계·조달·시공·기자재 매출은 별개입니다. 사업권·조달권이 계약에 포함돼야 실적 연결이 구체화됩니다.",
        "- 병목·실패모드: 지분율·가격·경영참여권·사업권·CFIUS/NRC 승인 조건이 남아 있습니다. 조건 협상이 지연되면 투자 집행과 후속 원전 수주 시간표도 밀릴 수 있습니다.",
        f"- 출처: [{item['source']}]({item['link']}) · {item['published_kst']}",
        "- 다음 확인: 공식 발표 → LOI/MOU → 실사 → 지분율·가격 → 사업권·규제 승인",
        "",
    ]


def _render_smr_policy(item: dict, idx: int, now: dt.datetime) -> list[str]:
    status = item.get("status") or "SMR 정책 상태변화"
    official = bool(item.get("official"))
    if status == "특별법·시행령 시행":
        change_text = "SMR 특별법·시행령 시행으로 연구개발→실증·사업화, 민관협력, 연구개발특구 지원체계가 실제 시행 단계로 이동했습니다."
        source_label = "과학기술정보통신부·정책브리핑"
        source_url = SMR_OFFICIAL_SOURCES[0]["url"]
        source_time = "2026-09-11"
    else:
        change_text = item.get("title") or status
        source_label = item.get("source") or "원문"
        source_url = item.get("link") or SMR_OFFICIAL_SOURCES[0]["url"]
        source_time = item.get("published_kst") or "확인 불가"

    # Company linkage is context, not a direct award from the SMR Special Act.
    # Official sources checked in 2026-09:
    # - Hyundai E&C: TerraPower Natrium follow-on 8-unit EPC priority.
    # - HD Hyundai: target capacity for 2-3 primary Natrium components per year.
    # - Doosan Enerbility: NuScale/X-energy reactor-module forging/equipment manufacturing base.
    return [
        f"## {idx}. [{'확정' if official or status == '특별법·시행령 시행' else '보도'}] 국내 SMR 정책 상태변화",
        f"- 핵심 변화: {change_text}",
        "- 숫자: 기본계획 5년 주기 · 2027년 상세설계 착수 · 2030년대 비경수형 SMR 건설 착수 · 2035년 경수형 SMR 상용화 목표",
        "- 한국 기업·매출 연결: 현대건설은 TerraPower Natrium 후속 8기 EPC 우선권, HD현대는 주기기 연 2~3기 생산체계 목표, 두산에너빌리티는 NuScale·X-energy 원자로 모듈 제작 기반이 있습니다. 다만 특별법 시행 자체의 신규 수주·매출액은 아직 미확정입니다.",
        "- 병목·실패모드: 실제 예산액, 민관 SPC 출자사·지분, 특구·실증부지, 인허가 일정이 확정되지 않으면 제도 시행이 실제 발주·수주·매출 인식으로 이어지는 시점이 늦어질 수 있습니다.",
        f"- 근거·교차검증: [{source_label}]({source_url}) · {source_time}",
        "- 다음 확인: 제1차 기본계획 · 2027년 상세설계 예산 · SPC 출자구조 · 특구/실증부지 · 기업별 수주 공시",
        "",
    ]


def render(alerts: list[dict], now: dt.datetime) -> str:
    # The Telegram title already names this watch. Avoid repeating a second
    # banner. For the common single-event case, also drop the redundant item
    # heading so the first five body lines are the decision fields themselves.
    lines: list[str] = []
    for idx, item in enumerate(alerts, 1):
        kind = item.get("kind")
        if kind == "westinghouse_stake":
            block = _render_westinghouse_stake(item, idx, now)
        elif kind == "smr_policy":
            block = _render_smr_policy(item, idx, now)
        elif kind == "bwrx300_us":
            block = _render_bwrx_us(item, idx, now)
        elif kind == "domestic_reactor_operation":
            block = _render_hanul4_operation(item, idx, now)
        elif kind == "temelin_large_nuclear":
            block = _render_temelin_milestone(item, idx)
        elif kind == "poland_ap1000_epc":
            block = _render_poland_epc(item, idx)
        else:
            block = _render_direct(item, idx, now)
        if len(alerts) == 1 and block and block[0].startswith("## 1. "):
            block = block[1:]
        lines.extend(block)
    lines.append(f"- 조회: {now:%Y-%m-%d %H:%M KST}")
    return "\n".join(lines).rstrip() + "\n"


def clear_outputs() -> None:
    for path in (ALERT_PATH, TITLE_PATH, ALERTS_JSON_PATH):
        if path.exists():
            path.unlink()


def main() -> int:
    _self_test_material_filter()
    _self_test_smr_event_state_model()
    _self_test_bwrx_us_event_model()
    _self_test_hanul4_operating_event_model()
    _self_test_temelin_milestones()
    now = now_kst()
    seen = load_seen()
    initial_seen_snapshot = json.dumps(seen, ensure_ascii=False, sort_keys=True)
    seen_map = seen.setdefault("seen", {})
    alerts: list[dict] = []

    # 운영 검증용 1회 모드: 기존 nuclear 워처/상태파일/Telegram 경로는 그대로 쓰되
    # 한울4호기 외 다른 원전·Westinghouse·SMR 이벤트는 수집하지 않는다.
    # 평상시 스케줄에는 이 환경변수가 없으므로 기존 동작에는 영향이 없다.
    hanul4_only = os.getenv("KHS_HANUL4_ONLY", "false").lower() == "true"
    if hanul4_only:
        hanul4_items = _hanul4_process(seen, alerts, now)

        if not alerts:
            current_seen_snapshot = json.dumps(seen, ensure_ascii=False, sort_keys=True)
            if current_seen_snapshot != initial_seen_snapshot:
                save_seen(seen, now)
                print("nuclear_policy_state_persisted_without_alert=true")
            clear_outputs()
            print(f"nuclear_policy_alerts=0 hanul4_only=true hanul4_candidates={len(hanul4_items)}")
            return 0

        OUT_DIR.mkdir(exist_ok=True)
        ALERT_PATH.write_text(render(alerts, now), encoding="utf-8")
        ALERTS_JSON_PATH.write_text(json.dumps(alerts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        TITLE_PATH.write_text(_hanul4_delivery_title(alerts[0]) + "\n", encoding="utf-8")
        save_seen(seen, now)
        print(
            f"nuclear_policy_alerts={len(alerts)} "
            f"hanul4_only=true hanul4_candidates={len(hanul4_items)}"
        )
        return 0

    direct_items = collect_direct_items(now)
    for item in direct_items:
        if item["fingerprint"] in seen_map:
            continue
        alerts.append(item)
        seen_map[item["fingerprint"]] = {
            "title": item["title"], "source": item["source"], "link": item["link"], "first_seen_kst": now.isoformat(timespec="seconds")
        }

    stake_items = collect_westinghouse_stake_items(now)
    if WEC_EQUITY_ALERTS_DELEGATED_TO_US_INVESTMENT:
        # 단일 소유권: 지분/거버넌스 알림은 대미투자 watcher만 송출한다.
        # 여기서는 같은 기사나 RSS가 다시 나타나도 alert 후보로 만들지 않는다.
        print(
            "westinghouse_equity_alert_delegated_to_us_investment=true "
            f"support_candidates={len(stake_items)}"
        )
        stake_items = []
    previous_state = seen.get("westinghouse_issue_state") or {}
    previous_model_version = int(seen.get("westinghouse_state_model_version") or 0)

    # 상태 파일이 손실·초기화됐거나 새 모델로 전환되는 경우,
    # 현재까지 공개된 가장 최신 사건상태를 기준선으로 흡수하고 과거 기사를 소급 발송하지 않는다.
    if previous_model_version < WEC_STATE_MODEL_VERSION or not previous_state:
        historical_candidates = []
        for candidate in stake_items:
            try:
                candidate_dt = dt.datetime.fromisoformat(
                    str(candidate.get("published_utc") or "").replace("Z", "+00:00")
                ).astimezone(UTC)
            except Exception:
                continue
            if candidate_dt <= WEC_STATE_MODEL_CUTOFF_UTC:
                historical_candidates.append(candidate)

        baseline = historical_candidates[0] if historical_candidates else dict(WEC_FIXED_BASELINE)
        seen["westinghouse_issue_state"] = {
            "state_key": baseline.get("state_key") or WEC_FIXED_BASELINE["state_key"],
            "status": baseline.get("status") or WEC_FIXED_BASELINE["status"],
            "title": baseline.get("title") or WEC_FIXED_BASELINE["title"],
            "source": baseline.get("source") or WEC_FIXED_BASELINE["source"],
            "link": baseline.get("link") or WEC_FIXED_BASELINE["link"],
            "published_utc": baseline.get("published_utc") or WEC_FIXED_BASELINE["published_utc"],
            "first_seen_kst": now.isoformat(timespec="seconds"),
        }
        seen["westinghouse_state_model_version"] = WEC_STATE_MODEL_VERSION
        previous_state = seen["westinghouse_issue_state"]
        print(
            "westinghouse_state_baselined=true "
            f"state_key={previous_state.get('state_key')} "
            f"published_utc={previous_state.get('published_utc')}"
        )

    # 전환 기준시각 이후의 후보만 새 이벤트 후보로 인정한다.
    latest_stake = None
    for candidate in stake_items:
        try:
            candidate_dt = dt.datetime.fromisoformat(
                str(candidate.get("published_utc") or "").replace("Z", "+00:00")
            ).astimezone(UTC)
        except Exception:
            continue
        if candidate_dt > WEC_STATE_MODEL_CUTOFF_UTC:
            latest_stake = candidate
            break

    if latest_stake:
        previous_published = str(previous_state.get("published_utc") or "")
        current_published = str(latest_stake.get("published_utc") or "")
        is_newer = not previous_published or current_published > previous_published
        changed, merged_state_key = _wec_merge_state(
            str(previous_state.get("state_key") or ""),
            str(latest_stake.get("state_key") or ""),
        )
        if is_newer and changed:
            latest_stake["trigger"] = "topic_event_state_change"
            alerts.append(latest_stake)
            seen["westinghouse_issue_state"] = {
                "state_key": merged_state_key,
                "status": latest_stake["status"],
                "title": latest_stake["title"],
                "source": latest_stake["source"],
                "link": latest_stake["link"],
                "published_utc": latest_stake["published_utc"],
                "first_seen_kst": now.isoformat(timespec="seconds"),
            }

    smr_items = collect_smr_policy_items(now)
    previous_states = seen.setdefault("smr_policy_states", {})
    seen["smr_state_model_version"] = SMR_STATE_MODEL_VERSION

    # 기존 단일 상태를 새 모델의 법 시행 기준선으로 승계한다.
    # 과거 상태 파일까지 사라진 경우에도 이미 시행된 법·시행령은 고정 기준선으로 복구한다.
    legacy_smr = seen.get("smr_policy_state") or {}
    if "law_decree" not in previous_states:
        if legacy_smr.get("status") == "특별법·시행령 시행":
            previous_states["law_decree"] = {
                "state_key": "law_decree|effective",
                "status": "특별법·시행령 시행",
                "published_utc": legacy_smr.get("published_utc") or "",
                "title": legacy_smr.get("title") or "",
                "source": legacy_smr.get("source") or "",
                "link": legacy_smr.get("link") or "",
                "first_seen_kst": legacy_smr.get("first_seen_kst") or now.isoformat(timespec="seconds"),
                "official": True,
            }
        else:
            previous_states["law_decree"] = {
                **SMR_FIXED_EVENT_BASELINES["law_decree"],
                "first_seen_kst": now.isoformat(timespec="seconds"),
            }

    # 기사 수가 아니라 사건축별 상태 연속선을 비교한다.
    items_by_family: dict[str, list[dict]] = {}
    for item in smr_items:
        family = item.get("event_family") or _smr_event_family(item.get("title") or "")
        if family == "other":
            continue
        items_by_family.setdefault(family, []).append(item)

    for family, family_items in items_by_family.items():
        latest_smr = _select_smr_state_candidate(family_items)
        if not latest_smr:
            print(
                f"smr_state_pending_official family={family} "
                f"evidence_items={len(family_items)}"
            )
            continue
        previous_smr = previous_states.get(family) or {}

        # 저장된 상태가 아직 없는 사건축은 전환 시점 이전의 가장 최근 자료를
        # 자동 기준선으로 삼는다. 따라서 전환 이후 새 기사가 같은 사실을 반복해도
        # 기사 자체가 신규 알림을 만들지 않는다.
        if not previous_smr:
            historical_baseline = None
            for candidate in family_items:
                candidate_published = str(candidate.get("published_utc") or "")
                try:
                    candidate_dt = dt.datetime.fromisoformat(candidate_published.replace("Z", "+00:00")).astimezone(UTC)
                except Exception:
                    continue
                if candidate_dt <= SMR_STATE_MODEL_CUTOFF_UTC:
                    historical_baseline = candidate
                    break
            if historical_baseline:
                previous_smr = {
                    "state_key": historical_baseline["state_key"],
                    "status": historical_baseline["status"],
                    "published_utc": historical_baseline["published_utc"],
                }

        previous_published = str(previous_smr.get("published_utc") or "")
        current_published = str(latest_smr.get("published_utc") or "")
        is_newer = not previous_published or current_published > previous_published
        changed = latest_smr["state_key"] != previous_smr.get("state_key")

        if not previous_smr:
            try:
                published_dt = dt.datetime.fromisoformat(current_published.replace("Z", "+00:00")).astimezone(UTC)
            except Exception:
                published_dt = now.astimezone(UTC)
            if published_dt <= SMR_STATE_MODEL_CUTOFF_UTC:
                continue

        if is_newer and changed:
            latest_smr["trigger"] = "topic_event_state_change"
            alerts.append(latest_smr)
            previous_states[family] = {
                "state_key": latest_smr["state_key"],
                "status": latest_smr["status"],
                "title": latest_smr["title"],
                "source": latest_smr["source"],
                "link": latest_smr["link"],
                "published_utc": latest_smr["published_utc"],
                "official": bool(latest_smr.get("official")),
                "first_seen_kst": now.isoformat(timespec="seconds"),
            }

    # 미국 BWRX-300은 2026-09 건설허가를 이미 알림한 기준선으로 고정하고,
    # 그 이후 실제 실행단계가 공식적으로 상승할 때만 새 알림을 만든다.
    seen["bwrx300_us_state_model_version"] = BWRX_US_STATE_MODEL_VERSION
    previous_bwrx = seen.get("bwrx300_us_state") or {}

    # v1/v2에서 NRC 프로젝트 소개 페이지의 미래 'commissioning' 문구를
    # 실제 시운전으로 오인해 저장한 상태를 복구한다. 실제 실행 증거가 없는
    # 저장값은 2026-09-29 건설허가 발급 기준선으로 되돌리고 재발송하지 않는다.
    previous_bwrx_model_version = int(seen.get("bwrx300_us_state_model_version") or 0)
    stored_stage = str(previous_bwrx.get("stage") or "")
    stored_link = str(previous_bwrx.get("link") or "")
    if (
        previous_bwrx_model_version < BWRX_US_STATE_MODEL_VERSION
        and stored_stage in {"commissioning", "fuel_load", "commercial_operation"}
        and stored_link == BWRX_NRC_PROJECT
    ):
        seen["bwrx300_us_state"] = {
            **BWRX_FIXED_BASELINE,
            "first_seen_kst": previous_bwrx.get("first_seen_kst") or now.isoformat(timespec="seconds"),
            "correction_note": "프로젝트 소개 페이지의 미래 milestone 문구 오인 상태 자동 교정",
        }
        milestones = seen.setdefault("bwrx300_us_milestones", {})
        milestones.pop("commissioning", None)
        milestones.pop("fuel_load", None)
        milestones.pop("commercial_operation", None)
        previous_bwrx = seen["bwrx300_us_state"]
        print("bwrx300_false_future_milestone_state_corrected=true")

    seen["bwrx300_us_state_model_version"] = BWRX_US_STATE_MODEL_VERSION
    if not previous_bwrx:
        seen["bwrx300_us_state"] = {
            **BWRX_FIXED_BASELINE,
            "first_seen_kst": now.isoformat(timespec="seconds"),
        }
        previous_bwrx = seen["bwrx300_us_state"]
        print("bwrx300_us_baseline_restored=construction_permit_issued")

    bwrx_items = collect_bwrx_us_items(now)
    latest_bwrx = bwrx_items[0] if bwrx_items else None
    if latest_bwrx:
        prev_rank = int(previous_bwrx.get("rank") or BWRX_STAGE_RANK.get(str(previous_bwrx.get("stage") or ""), 0))
        new_rank = int(latest_bwrx.get("rank") or 0)
        if new_rank > prev_rank and bool(latest_bwrx.get("official")):
            latest_bwrx["trigger"] = "official_bwrx300_execution_stage_change"
            alerts.append(latest_bwrx)
            seen["bwrx300_us_state"] = {
                **latest_bwrx,
                "first_seen_kst": now.isoformat(timespec="seconds"),
            }

    # 한울4호기 운전상태는 규제 승인과 실제 발전재개를 분리해 추적한다.
    hanul4_items = _hanul4_process(seen, alerts, now)

    # 기존 nuclear 상태파일 안에만 테믈린 대형원전 후속사업 기준선을 저장한다.
    # 두코바니 2025 선택권과 2026/10/20 장관 발언은 소급 신호가 아니다.
    seen["temelin_large_nuclear_model_version"] = TEMELIN_MODEL_VERSION
    temelin_events = seen.setdefault("temelin_large_nuclear_events", {})
    for baseline_key, baseline in TEMELIN_HISTORICAL_BASELINE.items():
        temelin_events.setdefault(baseline_key, dict(baseline))
    czech_delivery_ready, czech_held = _czech_reconcile_receipts(temelin_events)
    temelin_candidates = collect_temelin_milestones(now, set(temelin_events) | czech_held)
    pending_czech = next((item for item in temelin_candidates
                          if item["stage"] not in temelin_events and item["stage"] not in czech_held), None)
    if pending_czech and czech_delivery_ready and not alerts:
        # Separate title/event receipt; unrelated successful sends cannot consume this key.
        pending_czech["trigger"] = "czech_nuclear_milestone_pending_telegram_ack"
        alerts.append(pending_czech)
        print(f"czech_alert_pending_ack=true stage={pending_czech['stage']}")
    elif pending_czech:
        print(f"czech_alert_deferred=true stage={pending_czech['stage']} delivery_ready={czech_delivery_ready}")

    # 폴란드 EPC 단계는 기존 원전 정책 워처에서만 감시한다.
    # 다른 알림 후보가 있는 실행에서는 섞어 전송하지 않고 다음 실행으로 이월한다.
    # 성공 응답의 route/message_id가 전용 발송 이력에 남은 뒤에만 상태를 확정한다.
    _poland_epc_reconcile_confirmed(seen)
    poland_candidates = collect_poland_epc_items(now)
    poland_confirmed = seen.get("poland_epc_confirmed_stages") or {}
    pending_poland = next(
        (item for item in poland_candidates if item["stage"] not in poland_confirmed),
        None,
    )
    if pending_poland and not alerts:
        pending_poland["trigger"] = "official_publisher_poland_ap1000_epc_milestone"
        alerts.append(pending_poland)
        print(f"poland_epc_alert_pending_ack=true stage={pending_poland['stage']}")
    elif pending_poland:
        print(f"poland_epc_deferred_for_isolated_delivery=true stage={pending_poland['stage']}")

    if not alerts:
        # 기준선 복구·상태모델 전환 같은 내부 상태 변화는 알림이 없어도 반드시 저장한다.
        current_seen_snapshot = json.dumps(seen, ensure_ascii=False, sort_keys=True)
        if current_seen_snapshot != initial_seen_snapshot:
            save_seen(seen, now)
            print("nuclear_policy_state_persisted_without_alert=true")
        clear_outputs()
        print(f"nuclear_policy_alerts=0 direct={len(direct_items)} westinghouse_material={len(stake_items)} smr_material={len(smr_items)}")
        return 0

    OUT_DIR.mkdir(exist_ok=True)
    ALERT_PATH.write_text(render(alerts, now), encoding="utf-8")
    ALERTS_JSON_PATH.write_text(json.dumps(alerts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if all(item.get("kind") == "smr_policy" for item in alerts):
        TITLE_PATH.write_text("한국 SMR 특별법·i-SMR 웹감시: 공식 상태 변화\n", encoding="utf-8")
    elif len(alerts) == 1 and alerts[0].get("kind") == "domestic_reactor_operation":
        TITLE_PATH.write_text(_hanul4_delivery_title(alerts[0]) + "\n", encoding="utf-8")
    elif len(alerts) == 1 and alerts[0].get("kind") == "temelin_large_nuclear":
        TITLE_PATH.write_text(CZECH_TITLE_PREFIX + TEMELIN_STAGES[alerts[0]["stage"]] + "\n", encoding="utf-8")
    elif len(alerts) == 1 and alerts[0].get("kind") == "poland_ap1000_epc":
        TITLE_PATH.write_text(POLAND_EPC_TITLE_PREFIX + POLAND_EPC_STAGES[alerts[0]["stage"]] + "\n", encoding="utf-8")
    else:
        TITLE_PATH.write_text("원전·Westinghouse·SMR 웹감시: 물질적 상태 변화\n", encoding="utf-8")
    # 폴란드 신규 단계는 발송 전 선반영 금지. 위 확정 상태는 다음 실행에서
    # 실제 Telegram 전송 영수증을 읽은 뒤에만 nuclear seen에 추가된다.
    save_seen(seen, now)
    print(
        f"nuclear_policy_alerts={len(alerts)} "
        f"westinghouse_material={len(stake_items)} smr_material={len(smr_items)} "
        f"hanul4_candidates={len(hanul4_items)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
