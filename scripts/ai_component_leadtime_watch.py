from __future__ import annotations

import copy
import html
import json
import pathlib
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

try:
    from googlenewsdecoder import gnewsdecoder
except Exception:  # pragma: no cover
    gnewsdecoder = None

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "data" / "rubin_hbm_watch_state.json"
PENDING_PATH = ROOT / "out" / "rubin_hbm_pending_state.json"
ALERT_PATH = ROOT / "out" / "rubin_hbm_alert.md"

UA = "Mozilla/5.0 (compatible; khs-watch/2.0; +https://github.com/qedgwangju-dot/khs-watch)"
BASELINE_DATE = "2026-09-21"
BASELINE = {
    "as_of": BASELINE_DATE,
    "source": "https://insights.trendforce.com/p/weekly-radar-002",
    "components": {
        "GPU": {"status": "Balanced", "current": "30-40", "balanced": "30-40"},
        "DRAM": {"status": "Very Tight", "current": "20", "balanced": "8"},
        "NAND(eSSD)": {"status": "Tight", "current": "16", "balanced": "8"},
        "HDD": {"status": "Very Tight", "current": "50", "balanced": "16"},
        "ABF": {"status": "Very Tight", "current": "48-56", "balanced": "12"},
        "MLCC": {"status": "Tight", "current": "32", "balanced": "12"},
    },
    "signals": {
        "GPU": "Rubin 사양 조정 → Blackwell보다 리드타임 장기화 가능성",
        "DRAM": "미국 CSP의 2027년 서버 증설 대비 RDIMM 수요 증가",
        "NAND(eSSD)": "수요 증가 → 공급사가 기업용 SSD로 생산능력 재배분, 전체 공급은 여전히 부족",
        "HDD": "에이전틱 AI 수요 급증 → 2027년 말까지 리드타임 개선 제한",
        "ABF": "2027년 일본 Low-CTE 유리섬유 천 증설로 소재 병목 완화 가능, 기판 생산능력은 예약 포화",
        "MLCC": "신학기 수요 부진 → 저가 범용 유통가격 하락, 고급 소비자용 가격은 안정",
    },
    "seen_urls": ["https://insights.trendforce.com/p/weekly-radar-002"],
}

# TrendForce Weekly Radar 004 (2026-10-05) exact table lock.
# The seven row values below are transcribed from the user-provided TrendForce original screenshot.
# This lock only applies to Weekly Radar 004 and prevents partial HTML/search-index parsing from
# silently carrying an older weekly value into the current snapshot.
WEEKLY_004_LOCK = {
    "as_of": "2026-10-05",
    "source": "https://insights.trendforce.com/p/weekly-radar-004",
    "source_kind": "TrendForce Weekly Radar 004 / 사용자 제공 원본 캡처 직접 판독",
    "components": {
        "CPU": {"status": "Tight", "current": "25-30", "balanced": "16-20"},
        "GPU": {"status": "Balanced", "current": "30-40", "balanced": "30-40"},
        "DRAM": {"status": "Very Tight", "current": "20", "balanced": "8"},
        "NAND(eSSD)": {"status": "Tight", "current": "16", "balanced": "8"},
        "HDD": {"status": "Very Tight", "current": "50", "balanced": "16"},
        "ABF": {"status": "Very Tight", "current": "48-56", "balanced": "12"},
        "MLCC": {"status": "Tight", "current": "35", "balanced": "12"},
    },
    "signals": {
        "CPU": "AI 추론 부하가 서버 CPU 수요를 지지하며 공급 제약이 지속",
        "GPU": "Blackwell은 2026년 주력 출하·수요 1H27 연장, Rubin은 시스템 테스트·검증 이슈로 4Q26~1Q27부터 점진 램프",
        "DRAM": "4Q26 계약가격 협상에서 인상 신호가 이어지고 미국 CSP 수요가 견조",
        "NAND(eSSD)": "DRAM 부족이 일부 NAND 업체의 기업용 SSD 지원 능력까지 제약",
        "HDD": "HDD 50주 병목 → TrendForce는 시장 완화가 빨라도 2027년 말이라고 전망. Toshiba 공식은 10/2 증설 nearline HDD 라인 첫 출하와 FY2027 생산능력 약 2배 목표를 확인",
        "ABF": "수급 격차가 단기간 닫히기 어렵고 3Q26~4Q27 장기계약 가격은 분기당 10~15% 인상 전망",
        "MLCC": "저가 소비자용은 둔화하지만 AI용 고급 0805는 부족해 수요 양극화",
    },
}



# Separate manufacturer's quoted order backlog from the TrendForce MLCC
# industry composite (35 weeks on 2026-10-19). Never overwrite that composite.
MLCC_VENDOR_VERSION = 2
MLCC_VENDOR_URL = "https://www.digitimes.com.tw/tech/dt/n/shwnws.asp?id=772371"
MLCC_OFFICIAL_LTA_URL = "https://sem.samsung.com/kr/newsroom/news/view.do?id=10501"
PH_GOV_MLCC_TIMING_URL = "https://pco.gov.ph/news_releases/samsungs-over-php50-b-investment-is-first-beneficiary-of-create-more-presidential-approval/"
PH_NEWS_MLCC_TIMING_URL = "https://en.sedaily.com/finance/2026/08/02/samsung-electro-mechanics-fast-tracks-philippine-mlcc-plant"
MLCC_OFFICIAL_Q2_URL = "https://www.sem.samsung.com/kr/newsroom/news/view.do?id=10461"
MLCC_OFFICIAL_FCBGA_URL = "https://www.sem.samsung.com/global/newsroom/news/view.do?id=10562"
CASPA_ORIGINAL_URL = "https://newsletter.chipstrat.com/p/my-conversation-with-dylan-patel"
CASPA_VIDEO_URL = "https://www.youtube.com/watch?v=NXv0qvam9yg"
CASPA_PANEL_CONTEXT_VERSION = 2
CASPA_AGENDA_URL = "https://caspaceosummit.com/agenda/"
SHARON_SEC_URL = "https://www.sec.gov/Archives/edgar/data/2068385/000149315226037203/forms-1a.htm"
MLCC_VENDOR_QUERIES = (
    "삼성전기 MLCC 납기 52주 61주 2026",
    "Samsung Electro Mechanics MLCC lead time weeks 2026 supply",
)
MLCC_VENDOR_HOSTS = ("digitimes.com.tw", "heraldcorp.com", "reuters.com",
                     "thelec.net", "trendforce.com", "sem.samsung.com")
MLCC_VENDOR_BASELINE = {
    "version": 2, "as_of": "2026-10-23", "manufacturer": "삼성전기",
    "maker_weeks": 52, "channel_max_weeks": 61,
    "scope": "manufacturer_order_vs_selected_distribution",
    "evidence": "신뢰 언론보도; 삼성전기 공식 납기표 아님",
    "source_url": MLCC_VENDOR_URL, "industry_reference_weeks": 35,
    "industry_reference_date": "2026-10-19",
    "sep_prior_claim": "30주 이상(정확한 직전값 공개되지 않음)",
    "official_2027_lta_krw": 1_072_200_000_000,
    "official_lta_url": MLCC_OFFICIAL_LTA_URL,
    "q2_2026_component_revenue_eok": 16494,
    "q2_2026_sales_eok": 34572,
    "q2_2026_op_profit_eok": 4404,
    "h1_2026_utilization_pct_reported": 91,
    "q3_earnings_expected": "2026-10-28",
    "philippines_factory": {
        "official_government_goal": "2027-07",
        "official_scope": "전장용 MLCC 신설시설",
        "source_url": PH_GOV_MLCC_TIMING_URL,
        "later_report_earliest": "2027-Q1말",
        "later_report_source": PH_NEWS_MLCC_TIMING_URL,
        "ai_grade_customer_mass_production_verified": False,
    },
}
CASPA_PANEL_BASELINE = {
    "version": 2, "as_of": "2026-10-23", "source_url": CASPA_ORIGINAL_URL,
    "video_url": CASPA_VIDEO_URL,
    "video_verification_level": "event and moderator's transcript corroborated; video full audiovisual comparison not independently certified",
    "bottleneck_ranking": ["패키지기판·PCB 소재", "메모리", "광결합·레이저"],
    "power_constraint_exists": True,
    "power_on_site_generation_partial_workaround_not_universal": True,
    "supply_relief_initial_2027_then_more_2028_2029": True,
    "hbm_3_4x_denominator_same_capacity_with_wafer_budget_fixed": True,
    "memory_total_output_decline_unconditional": False,
    "hyperscaler_offtake_mitigates_risk_not_automatic_credit_guarantee": True,
    "neocloud_debt_risk_not_eliminated_by_offtake": True,
    "nvidia_can_gain_absolute_profit_despite_losing_component_spend_share": True,
    "source_kind": "2026-10-23 CASPA participant statements; not company guidance",
    "kind": "panel_opinion_not_signed_purchase_order",
    "wafer_hbm_relative_ddr5_min": 3, "wafer_hbm_relative_ddr5_max": 4,
    "dc_2024_1gw_usd_bn": 40, "dc_2026_1gw_usd_bn_over": 60,
    "dc_components_without_design_margin_usd_bn": 20,
    "capital_yield_example_pct": "13~15",
    "sharon_nvidia_40k_gpu_72mw_sec_verified": True,
    "sharon_sec_url": SHARON_SEC_URL,
}

# 2026-10-19 Weekly Radar 006: exact seven-row source image supplied by user.
# Values and labels are evidence from that screenshot, NOT parsed from prose.
# This issue-specific lock must never override Weekly Radar 007 or newer.
WEEKLY_006_LOCK = {
    "as_of": "2026-10-19",
    "source": "https://insights.trendforce.com/p/weekly-radar-006",
    "source_kind": "TrendForce Weekly Radar 006 / 사용자 제공 원본 이미지 직접 판독",
    "components": {
        "CPU": {"status": "Tight", "current": "25-30", "balanced": "16-20"},
        "GPU": {"status": "Balanced", "current": "30-40", "balanced": "30-40"},
        "DRAM": {"status": "Very Tight", "current": "20", "balanced": "8"},
        "NAND(eSSD)": {"status": "Tight", "current": "16", "balanced": "8"},
        "HDD": {"status": "Very Tight", "current": "50", "balanced": "16"},
        "ABF": {"status": "Very Tight", "current": "48-56", "balanced": "12"},
        "MLCC": {"status": "Tight", "current": "35", "balanced": "12"},
    },
}




# Weekly Radar 006 official narrative, separate from the image's seven numeric rows.
WEEKLY_006_HDD_OUTLOOK = (
    "HDD 현재 50주 / 균형 16주 · 대형 클라우드 고객은 "
    "2028년 장기계약 체결 후에도 공급 부족을 예상 (TrendForce 10/19)"
)

# Previous confirmed Week 005 checkpoint (saved 2026-10-19 14:01 KST).
# Referenced only for issue 006 correction; NOT a generic baseline for future issues.
# GitHub historical source: ece7bb88ce9c64050dc9910b12a4e729ff041d60.
WEEKLY_005_ARCHIVED_COMPONENTS = {
    "CPU": {"status": "Tight", "current": "25-30", "balanced": "16-20"},
    "GPU": {"status": "Balanced", "current": "30-40", "balanced": "30-40"},
    "DRAM": {"status": "Very Tight", "current": "20", "balanced": "8"},
    "NAND(eSSD)": {"status": "Tight", "current": "16", "balanced": "8"},
    "HDD": {"status": "Very Tight", "current": "50", "balanced": "16"},
    "ABF": {"status": "Very Tight", "current": "48-56", "balanced": "12"},
    "MLCC": {"status": "Tight", "current": "35", "balanced": "12"},
}


# 2026-11-02 Weekly Radar 008. Three current-lead changes are verified in
# the publisher's summary; balances for those rows remain from prior table.
# Other four rows are prior verified values carried forward, not new reads.
WEEKLY_008_LOCK = {
    "as_of":"2026-11-02",
    "source":"https://insights.trendforce.com/p/weekly-radar-008",
    "components":{
        "CPU":{"status":"Tight","current":"25-30","balanced":"16-20"},
        "GPU":{"status":"Tightening","current":"30-45","balanced":"30-40"},
        "DRAM":{"status":"Very Tight","current":"19","balanced":"8"},
        "NAND(eSSD)":{"status":"Tight","current":"16","balanced":"8"},
        "HDD":{"status":"Very Tight","current":"50","balanced":"16"},
        "ABF":{"status":"Very Tight","current":"48-56","balanced":"12"},
        "MLCC":{"status":"Tight","current":"38","balanced":"12"},
    },
    "directly_confirmed_current":["GPU","DRAM","MLCC"],
    "balanced_levels_carried":["GPU","DRAM","MLCC"],
}
# 2026-11-09: user-supplied TrendForce-branded table, read directly from the
# image. The publisher's corresponding article was not independently retrieved.
# Never claim this is an independently fetched official Weekly Radar 009 page.
WEEKLY_009_IMAGE_LOCK = {
    "as_of": "2026-11-09",
    "source": "user-provided:trendforce:2026-11-09",
    "source_kind": "사용자 제공 TrendForce 2026-11-09 캡처 직접 판독; 발행사 본문 독립 확인 전",
    "components": {
        "CPU": {"status": "Tight", "current": "25-30", "balanced": "16-20"},
        "GPU": {"status": "Tightening", "current": "30-45", "balanced": "30-40"},
        "DRAM": {"status": "Very Tight", "current": "18", "balanced": "8"},
        "NAND(eSSD)": {"status": "Tight", "current": "16", "balanced": "8"},
        "HDD": {"status": "Very Tight", "current": "50", "balanced": "16"},
        "ABF": {"status": "Very Tight", "current": "48-56", "balanced": "12"},
        "MLCC": {"status": "Tight", "current": "38", "balanced": "12"},
    },
}

# Verified 2026-11-16 public issue: the issuer's summary confirms the
# Very Tight MLCC tier, and its public social posting (accessible via indexed
# republication) specifies 40 weeks vs 12 weeks balanced. The previous 38
# weeks and six unchanged rows are from the supplied Meritz note and the
# existing 2026-11-09 checkpoint; full paywalled table was not accessed.
WEEKLY_010_MLCC_LOCK = {
    "as_of": "2026-11-16",
    "source": "https://insights.trendforce.com/p/weekly-radar-010",
    "source_kind": (
        "TrendForce 11/16 공개 요약에서 Very Tight 확인·공개 SNS 전재에서 40주/12주 확인. "
        "기타 6개는 제공 메모·직전 저장값 기준; 유료 상세표 직접 대조 전"
    ),
    "mlcc": {"status": "Very Tight", "current": "40", "balanced": "12"},
}


# 2026-11-23: seven rows read from the user's TrendForce-branded original
# screenshot. The publisher's public Weekly Radar 011 independently says all
# statuses are unchanged; the full subscriber table has not been read here.
# A source-access failure at runtime must remain a visible separate status.
WEEKLY_011_IMAGE_LOCK = {
    "as_of": "2026-11-23",
    "source": "https://insights.trendforce.com/p/weekly-radar-011",
    "source_kind": (
        "사용자 제공 TrendForce 2026-11-23 표 7개 행 직접 판독; "
        "TrendForce Weekly Radar 011 공개 요약에서 모든 상태 유지 확인; "
        "유료 원문 표 전체 직접 열람 전"
    ),
    "components": {
        "CPU": {"status": "Tight", "current": "25-30", "balanced": "16-20"},
        "GPU": {"status": "Tightening", "current": "30-45", "balanced": "30-40"},
        "DRAM": {"status": "Very Tight", "current": "18", "balanced": "8"},
        "NAND(eSSD)": {"status": "Tight", "current": "16", "balanced": "8"},
        "HDD": {"status": "Very Tight", "current": "50", "balanced": "16"},
        "ABF": {"status": "Very Tight", "current": "48-56", "balanced": "12"},
        "MLCC": {"status": "Very Tight", "current": "40", "balanced": "12"},
    },
    "policy_context": {
        "source": "https://www.bis.gov/press-release/bis-issues-rule-addressing-remote-access-american-super-intelligence-technology",
        "official_rule_announced": "2026-11-16",
        "official_rule_effective": "2026-11-19",
        "weekly_011_analysis_date": "2026-11-23",
        "affected_supply_demand_watch": ["CPU", "DRAM", "NAND(eSSD)"],
        "scope": "advanced_computing_export_and_remote_access_controls_not_blanket_cpu_dram_ssd_ban",
        "potential_allocation_change": "trendforce_risk_not_confirmed_component_shipment_change",
        "requires_new_metric_evidence_to_alert": True,
    },
}


TOSHIBA_HDD_OFFICIAL = {
    "as_of": "2026-10-02",
    "source": "https://toshiba.semicon-storage.com/ap-en/company/news/news-topics/2026/10/storage-20261002-1.html",
    "expanded_nearline_line_first_shipment": True,
    "fy2027_capacity_target_vs_fy2025": "nearly_double",
    "scope_note": (
        "Toshiba 공식자료는 Laguna Technopark 증설 nearline HDD 라인의 생산·첫 출하 시작과 "
        "FY2027 생산능력 약 2배 목표를 확인한다. TrendForce의 'late 2027 relief'는 시장 전체 "
        "리드타임 정상화 전망으로 분리하며, Toshiba 라인이 2027년 말까지 전혀 가동되지 않는다는 뜻으로 해석하지 않는다."
    ),
}

NAND_2027_DIVERGENCE_OFFICIAL = {
    "as_of": "2026-07-30",
    "source": "https://www.trendforce.com/presscenter/news/20260730-13158.html",
    "general_nand_supply_easing_2h27_expected": True,
    "enterprise_storage_primary_growth_engine": True,
    "scope_note": (
        "TrendForce는 전체 NAND Flash 수급이 신규 생산능력과 공정 전환으로 2H27부터 완화될 수 있다고 본다. "
        "동시에 기업용 SSD는 AI 서버 수요의 핵심 성장축으로 남는다. 따라서 현재 기업용 SSD 제약을 "
        "전체 NAND가 2027년 말까지 동일하게 부족하다는 주장으로 확대하지 않는다."
    ),
}

UBS_PROJECT_LEADTIME_BASELINE = {
    "as_of": "2026-09",
    "source_kind": "사용자 제공 UBS 차트",
    "source_caption": "Company reports, UBS, P Equity Research, as of Sep 2026",
    "metric": "company-reported project lead time",
    "unit": "months",
    "directly_comparable_to_component_delivery_lead_time": False,
    "segments": {
        "Foundry": {"min_months": 36, "max_months": 48},
        "Semicap equipment": {"min_months": 12, "max_months": 24},
        "Adv. packaging / substrates": {"min_months": 12, "max_months": 18},
        "Storage systems": {"min_months": 12, "max_months": 24},
        "GPUs / AI accelerators": {"min_months": 6, "max_months": 12},
        "Memory (HBM / DRAM)": {"min_months": 6, "max_months": 12},
        "Optical transceivers / networking": {"min_months": 3, "max_months": 9},
        "CPUs": {"min_months": 3, "max_months": 6},
        "Servers": {"min_months": 1, "max_months": 2},
    },
}

UBS_COMPONENT_SEGMENT = {
    "CPU": "CPUs",
    "GPU": "GPUs / AI accelerators",
    "DRAM": "Memory (HBM / DRAM)",
    "NAND(eSSD)": "Storage systems",
    "HDD": "Storage systems",
    "ABF": "Adv. packaging / substrates",
}

SEARCHES = [
    ("trendforce_feed", ""),
    (
        "google_news",
        'TrendForce ("lead time" OR "lead times" OR "리드타임") (CPU OR ABF OR MLCC OR HDD OR DRAM OR NAND OR GPU) "AI infrastructure"',
    ),
    ("bing_web", 'site:insights.trendforce.com/p/weekly-radar TrendForce "Weekly Radar"'),
    ("bing_web", 'site:x.com/trendforce "lead time" "AI infrastructure" ABF MLCC'),
    ("bing_web", 'site:trendforce.com TrendForce "lead time" CPU ABF DRAM NAND HDD MLCC GPU'),
    ("bing_web", '"current vs balanced lead times" TrendForce'),
    ("bing_web", '"TrendForce" CPU GPU DRAM NAND HDD ABF MLCC 리드타임'),
    ("bing_web", '"TrendForce" "Weekly Radar" CPU GPU DRAM NAND HDD ABF MLCC'),
    ("google_news", 'TrendForce ("NAND controller" OR "SSD controller") (DRAM shortage OR DRAM tightness) enterprise SSD'),
    ("bing_web", 'site:trendforce.com ("NAND controller" OR "SSD controller") DRAM enterprise SSD shortage'),
]

ALIASES = {
    "CPU": ("server CPUs", "server CPU", "CPU"),
    "GPU": ("GPU",),
    "DRAM": ("DRAM",),
    "NAND(eSSD)": ("NAND", "eSSD", "enterprise SSD"),
    "HDD": ("HDD", "hard disk"),
    "ABF": ("ABF substrates", "ABF substrate", "ABF"),
    "MLCC": ("MLCCs", "MLCC"),
}

STATUS_KO = {
    "Very Tight": "심각한 공급 부족",
    "Tight": "공급 제약",
    "Balanced": "균형",
    "Tightening": "공급 악화 중",
}

STATUS_SEVERITY = {"Balanced": 0, "Tightening": 0.5, "Tight": 1, "Very Tight": 2}

REVENUE_PATHS = {
    "CPU": "에이전틱 AI·가상머신·도구 호출 증가 → 서버 CPU 주문·출하 → FC-BGA·RDIMM·스토리지 동반 수요 → 서버 매출",
    "GPU": "AI 가속기 출하 → 첨단패키징·HBM·기판·전력·냉각 동반 수요 → 시스템 매출",
    "DRAM": "서버·RDIMM 수요 → 출하량·평균판매단가·제품 혼합 개선 → 메모리 매출·마진",
    "NAND(eSSD)": "기업용 SSD 수요 → NAND 생산능력 재배분 → eSSD 출하·평균판매단가 → 스토리지 매출",
    "HDD": "에이전틱 AI 데이터·로그·장기보관 증가 → nearline HDD 용량·출하 → 스토리지 매출",
    "ABF": "GPU·ASIC·CPU 대형·고다층화 → FC-BGA/ABF 유효 생산능력 소모 → 고부가 기판 출하·제품 혼합 개선",
    "MLCC": "AI 서버·네트워크 전력밀도 상승 → 고용량·고신뢰성 MLCC 탑재량 증가 → 고부가 부품 매출",
}

COMPANY_WATCH = {
    "CPU": "AMD·Intel·Arm·서버 ODM/OEM — 서버 CPU·에이전틱 AI 오케스트레이션 수요",
    "GPU": "NVIDIA·AMD — AI 가속기 수요축",
    "DRAM": "삼성전자·SK하이닉스·Micron — 서버 DRAM/RDIMM",
    "NAND(eSSD)": "삼성전자·SK하이닉스/Solidigm·Micron — 기업용 SSD/NAND",
    "HDD": "Seagate·Western Digital — nearline HDD",
    "ABF": "삼성전기·Ibiden·Unimicron·Nan Ya PCB — 고성능 FC-BGA/ABF 기판",
    "MLCC": "삼성전기·Murata·Taiyo Yuden — 고용량·고신뢰성 MLCC",
}

FAILURE_MODES = {
    "CPU": ("수요는 늘어도 웨이퍼·기판·후공정 공급이 따라오지 못해 주문이 실제 서버 출하로 연결되지 않는 경로", "CPU 리드타임·ASP·OEM 주문·FC-BGA 가동률", "6~12개월"),
    "GPU": ("사양 변경·플랫폼 전환 지연", "샘플→양산 일정·랙 출하", "6~12개월"),
    "DRAM": ("선주문 이후 실제 서버 출하가 따라오지 않아 재고가 다시 쌓이는 경로", "RDIMM 가격·재고·출하", "6~12개월"),
    "NAND(eSSD)": ("eSSD로 생산능력을 옮겼지만 실제 수요가 둔화돼 가격과 가동률이 동시에 꺾이는 경로", "기업용 SSD 가격·가동률·재고", "6~12개월"),
    "HDD": ("대용량 드라이브 수율·생산능력 확대가 지연돼 납기만 길어지는 경로", "출하 EB·리드타임·고객 재고", "6~12개월"),
    "ABF": ("T-glass·압합장비·휨·수율·고객 인증이 증설 속도를 따라오지 못하는 경로", "리드타임·SAP 가동률·수율·고객 승인", "12~24개월"),
    "MLCC": ("범용 수요 약세가 AI용 고사양 가격 방어보다 커져 제품 혼합 효과가 약화되는 경로", "고사양/범용 가격·BB비율·가동률", "6~12개월"),
}

WEEK = r"(\d{1,2}(?:\s*[-–—~]\s*\d{1,2})?)\s*(?:weeks?|w|주)\b"


def fetch(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def clean_text(value: str) -> str:
    value = html.unescape(value or "")
    value = re.sub(r"<(script|style|svg|noscript)[^>]*>.*?</\1>", " ", value, flags=re.I | re.S)
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def normalize_week(value: str) -> str:
    return re.sub(r"\s*[-–—~]\s*", "-", (value or "").strip())


def parse_pubdate(value: str) -> datetime | None:
    try:
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(ZoneInfo("Asia/Seoul"))
    except Exception:
        return None


def google_news_url(query: str) -> str:
    q = urllib.parse.quote(query)
    return f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"


def bing_rss_url(query: str) -> str:
    q = urllib.parse.quote(query)
    return f"https://www.bing.com/search?format=rss&q={q}"


def read_rss(kind: str, query: str) -> list[dict]:
    if kind == "trendforce_feed":
        url = "https://insights.trendforce.com/feed"
    elif kind == "google_news":
        url = google_news_url(query)
    else:
        url = bing_rss_url(query)
    root = ET.fromstring(fetch(url))
    out: list[dict] = []
    for item in root.findall("./channel/item"):
        title = clean_text(item.findtext("title") or "")
        link = clean_text(item.findtext("link") or "")
        desc = clean_text(item.findtext("description") or "")
        pub = clean_text(item.findtext("pubDate") or "")
        dt = parse_pubdate(pub)
        if title and link:
            out.append(
                {
                    "kind": kind,
                    "title": title,
                    "link": link,
                    "description": desc,
                    "published_at_kst": dt.isoformat(timespec="seconds") if dt else "",
                }
            )
    return out


def decode_google_news(link: str) -> str:
    if "news.google.com" not in (link or ""):
        return link
    if gnewsdecoder is None:
        return ""
    try:
        result = gnewsdecoder(link, interval=0.2)
        if isinstance(result, dict) and result.get("status"):
            decoded = str(result.get("decoded_url") or "").strip()
            if decoded.startswith("http") and "news.google.com" not in decoded:
                return decoded
    except Exception:
        pass
    return ""


def candidate_url(item: dict) -> str:
    if item.get("kind") == "google_news":
        return decode_google_news(item.get("link") or "")
    return item.get("link") or ""


def is_trendforce_source(url: str, text: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    low = text.lower()
    return (
        host == "trendforce.com" or host.endswith(".trendforce.com")
        or (host.endswith("x.com") and "/trendforce" in url.lower())
        or "trendforce" in low
    )


def is_relevant(text: str) -> bool:
    low = text.lower()
    component_hits = sum(1 for aliases in ALIASES.values() if any(a.lower() in low for a in aliases))
    lead_hit = any(k in low for k in ("lead time", "lead times", "balanced lead", "current lead", "리드타임", "납기"))
    weekly_phrase = (
        "six ai infrastructure components" in low
        or "seven ai infrastructure components" in low
        or "current vs balanced" in low
        or "we track cpu, gpu, dram, nand, hdd, abf, and mlcc" in low
    )
    return lead_hit and (component_hits >= 2 or weekly_phrase)


def article_text(url: str) -> str:
    if not url:
        return ""
    host = (urlparse(url).hostname or "").lower()
    if host.endswith("x.com"):
        return ""
    try:
        raw = fetch(url, timeout=18).decode("utf-8", errors="ignore")
        return clean_text(raw)[:24000]
    except Exception:
        return ""


def status_from_exact(value: str) -> str:
    low = (value or "").lower()
    if "very tight" in low or "severe shortage" in low or "심각한 공급 부족" in value or "심각한 부족" in value:
        return "Very Tight"
    if "tightening" in low or "공급 악화 중" in value:
        return "Tightening"
    if re.search(r"\btight\b", low) or "constrained supply" in low or "공급 제약" in value:
        return "Tight"
    if "balanced" in low or "균형" in value:
        return "Balanced"
    return ""


def extract_structured_row(text: str, alias: str) -> dict:
    # 표가 실제 텍스트로 노출된 경우에만 사용한다.
    # 컴포넌트명 뒤에 상태→현재 납기→균형 납기가 연속해서 붙은 경우만 인정한다.
    pattern = (
        rf"\b{re.escape(alias)}\b"
        rf"(?:\s+substrates?)?\s*[:|\-]?\s*"
        rf"(Very\s+Tight|Tightening|Tight|Balanced)\s*"
        rf"{WEEK}\s*{WEEK}"
    )
    m = re.search(pattern, text, re.I)
    if not m:
        return {}
    return {
        "status": status_from_exact(m.group(1)),
        "current": normalize_week(m.group(2)),
        "balanced": normalize_week(m.group(3)),
    }


def extract_labeled_narrative(text: str, alias: str) -> dict:
    # 영문 원문과 국내 재전달 문구를 모두 읽되, 숫자는 alias 이후 문맥에서만 채택한다.
    positions = [m for m in re.finditer(re.escape(alias), text, re.I)]
    best: dict = {}
    for m in positions:
        chunk = text[m.start() : min(len(text), m.end() + 420)]
        entry: dict[str, str] = {}

        b = re.search(
            rf"(?:balanced(?:\s+market|\s+lead\s+time|\s+lead\s+times)?|균형(?:\s*리드타임|\s*수준)?)"
            rf"[^.\n]{{0,120}}?{WEEK}",
            chunk,
            re.I,
        )
        if b:
            entry["balanced"] = normalize_week(b.group(1))

        c = re.search(
            rf"(?:current(?:\s+lead\s+time|\s+lead\s+times)?|리드타임(?:은|는|:)?|납기(?:는|:)?|현재(?:\s*리드타임)?)"
            rf"[^.\n]{{0,80}}?{WEEK}",
            chunk,
            re.I,
        )
        if c:
            entry["current"] = normalize_week(c.group(1))

        # 상태는 표의 구조화 행 또는 "X는 Very Tight/Tight/Balanced"처럼
        # 부품명과 상태가 직접 연결된 명시 문구에서만 갱신한다.
        # "balanced lead time" 같은 벤치마크 문구를 상태로 오인하지 않는다.

        if len(entry) > len(best):
            best = entry
    return best


def extract_group_statuses(text: str) -> dict[str, str]:
    # 예: "DRAM·HDD·ABF는 심각한 공급 부족, NAND eSSD·MLCC는 공급 제약 상태"
    token = r"(?:CPU|GPU|DRAM|NAND(?:\s*\(eSSD\)|\s+eSSD)?|eSSD|HDD|ABF|MLCC)"
    group = rf"({token}(?:\s*[·,/＋+&]\s*{token})*)"
    out: dict[str, str] = {}

    for m in re.finditer(
        rf"{group}\s*(?:은|는|이|가|is|are|remain)?\s*"
        r"(심각한 공급 부족|심각한 부족|공급 제약(?: 상태)?|균형(?: 상태)?|공급 악화 중|Very\s+Tight\b|Tightening\b|Tight\b|Balanced\b|severe shortage\b|constrained supply\b)",
        text,
        re.I,
    ):
        status = status_from_exact(m.group(2))
        names = m.group(1)
        for name, aliases in ALIASES.items():
            if any(re.search(re.escape(a), names, re.I) for a in aliases):
                out[name] = status

    # 예: "균형 상태인 품목은 GPU뿐"처럼 상태와 품목군이 문법적으로 직접 연결된 경우만 인정한다.
    # 쉼표 뒤의 다음 상태군을 앞 상태가 덮어쓰지 않도록 임의 거리 매칭은 사용하지 않는다.
    for m in re.finditer(
        r"(심각한 공급 부족|공급 제약|균형|공급 악화 중|Very\s+Tight\b|Tightening\b|Tight\b|Balanced\b)"
        r"(?:\s+상태)?(?:인)?\s+품목(?:은|이|으로는)?\s*"
        rf"{group}",
        text,
        re.I,
    ):
        status = status_from_exact(m.group(1))
        names = m.group(2)
        for name, aliases in ALIASES.items():
            if any(re.search(re.escape(a), names, re.I) for a in aliases):
                out[name] = status
    return out


def extract_components(text: str) -> dict:
    result: dict[str, dict] = {}
    normalized = text.replace("–", "-").replace("—", "-")
    for name, aliases in ALIASES.items():
        best: dict = {}
        for alias in aliases:
            structured = extract_structured_row(normalized, alias)
            if structured:
                best = structured
                break
            narrative = extract_labeled_narrative(normalized, alias)
            if len(narrative) > len(best):
                best = narrative
        if best.get("current") or best.get("balanced") or best.get("status"):
            result[name] = best

    for name, status in extract_group_statuses(normalized).items():
        result.setdefault(name, {})["status"] = status
    return result


def extract_signals(text: str, source_url: str = "") -> dict[str, str]:
    low = (text or "").lower()
    signals: dict[str, str] = {}

    if (
        "cpu" in low
        and ("25" in low and "30" in low)
        and any(k in low for k in ("agentic", "agent", "csp", "server cpu"))
    ):
        signals["CPU"] = "에이전틱 AI·CSP 인하우스 설계 확대로 서버 CPU 조달 압력이 부각"

    if "rubin" in low and ("specification" in low or "adjustment" in low or "사양 조정" in text):
        signals["GPU"] = "Rubin 사양 조정 → Blackwell보다 리드타임 장기화 가능성"

    if "rdimm" in low and "2027" in low and any(k in low for k in ("demand", "pick up", "수요")):
        signals["DRAM"] = "미국 CSP의 2027년 서버 증설 대비 RDIMM 수요 증가"

    if (
        "dram" in low
        and any(k in low for k in ("enterprise ssds", "enterprise ssd", "essd"))
        and any(k in low for k in (
            "limiting some nand suppliers",
            "nand suppliers' ability",
            "nand suppliers’ ability",
            "support enterprise ssd",
            "dram shortage",
            "dram tightness",
            "dram 공급 부족",
        ))
    ):
        signals["NAND(eSSD)"] = "DRAM 공급 부족 → 일부 NAND 공급사의 기업용 SSD 솔루션 지원 능력 제약"
    elif (
        any(k in low for k in ("enterprise ssds", "enterprise ssd", "essd"))
        and any(k in low for k in ("reallocat", "capacity toward", "생산능력 재배분", "캐파 재배분"))
    ):
        signals["NAND(eSSD)"] = "수요 증가 → 공급사가 기업용 SSD로 생산능력 재배분, 전체 공급은 여전히 부족"

    if (
        "hdd" in low
        and ("50 weeks" in low or "50w" in low or "50주" in text)
        and ("late 2027" in low or "2027년 말" in text)
    ):
        signals["HDD"] = "HDD 50주 병목 → 공급 완화는 빨라도 2027년 말"
    elif "hdd" in low and "agentic ai" in low:
        if "late 2027" in low or "2027년 말" in text:
            signals["HDD"] = "에이전틱 AI 수요 급증 → 2027년 말까지 리드타임 개선 제한"
        else:
            signals["HDD"] = "에이전틱 AI 수요 증가 → HDD 공급 압박 지속"

    if (
        "abf" in low
        and any(k in low for k in ("low-cte", "low cte"))
        and any(k in low for k in ("glass fiber", "유리섬유"))
    ):
        signals["ABF"] = "2027년 일본 Low-CTE 유리섬유 천 증설로 소재 병목 완화 가능, 기판 생산능력은 예약 포화"

    if "mlcc" in low and any(k in low for k in ("back-to-school", "신학기")):
        signals["MLCC"] = "신학기 수요 부진 → 저가 범용 유통가격 하락, 고급 소비자용 가격은 안정"

    if source_url.rstrip("/").endswith("weekly-radar-002"):
        for name, value in BASELINE["signals"].items():
            signals.setdefault(name, value)

    if source_url.rstrip("/").endswith("weekly-radar-004"):
        # Weekly Radar 004's table is image-led. Keep the directly read screenshot narrative
        # as the source-specific fallback when the HTML/index exposes only partial row text.
        for name, value in WEEKLY_004_LOCK["signals"].items():
            signals.setdefault(name, value)

    if source_url.rstrip("/") == WEEKLY_006_LOCK["source"]:
        # The 2028 outlook is narrative evidence, not a change to 50-week lead time.
        signals["HDD"] = WEEKLY_006_HDD_OUTLOOK

    return signals


def extract_nand_controller_direct_constraint(text: str) -> bool:
    """Only confirm a DRAM-caused controller bottleneck when one sentence states it directly."""
    if not text:
        return False
    sentences = re.split(r"(?<=[.!?])\s+|[\n\r]+", clean_text(text))
    for sentence in sentences:
        low = sentence.lower()
        controller_hit = any(k in low for k in (
            "nand controller", "ssd controller", "enterprise ssd controller",
            "낸드 컨트롤러", "ssd 컨트롤러", "기업용 ssd 컨트롤러",
        ))
        dram_hit = any(k in low for k in (
            "dram shortage", "dram tightness", "dram supply shortage", "dram constraint",
            "dram 공급 부족", "dram 부족", "dram 공급 제약",
        ))
        causal_hit = any(k in low for k in (
            "constrain", "constraining", "limit", "limiting", "restrict", "bottleneck", "shortage",
            "제약", "제한", "병목", "부족",
        ))
        if controller_hit and dram_hit and causal_hit:
            return True
    return False


def canonical_component(entry: dict) -> tuple[str, str, str]:
    return (
        str(entry.get("status") or ""),
        str(entry.get("current") or ""),
        str(entry.get("balanced") or ""),
    )


def changed_components(old: dict, new: dict) -> list[str]:
    changed = []
    for name, new_entry in new.items():
        old_entry = old.get(name) or {}
        if canonical_component(old_entry) != canonical_component(new_entry):
            changed.append(name)
    return changed


def midpoint_week(value: str) -> float | None:
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", value or "")]
    if not nums:
        return None
    return sum(nums) / len(nums)


def ratio_value(current: str, balanced: str) -> float | None:
    c = midpoint_week(current)
    b = midpoint_week(balanced)
    if c is None or b in (None, 0):
        return None
    return c / b


def biggest_current_change(old: dict, new: dict) -> tuple[str, float] | None:
    ranked: list[tuple[float, str, float]] = []
    for name, new_entry in new.items():
        old_entry = old.get(name) or {}
        before = midpoint_week(str(old_entry.get("current") or ""))
        after = midpoint_week(str(new_entry.get("current") or ""))
        if before is None or after is None or before == after:
            continue
        ranked.append((abs(after - before), name, after - before))
    if not ranked:
        return None
    ranked.sort(reverse=True)
    _, name, delta = ranked[0]
    return name, delta


def bottleneck_ranking(components: dict) -> list[tuple[float, str, dict]]:
    ranked: list[tuple[float, str, dict]] = []
    for name, entry in components.items():
        ratio = ratio_value(str(entry.get("current") or ""), str(entry.get("balanced") or ""))
        if ratio is not None:
            ranked.append((ratio, name, entry))
    ranked.sort(reverse=True)
    return ranked


def memory_storage_chain_state(
    components: dict,
    signals: dict,
    nand_controller_direct_constraint_confirmed: bool = False,
) -> dict:
    """Track the DRAM -> enterprise-SSD -> HDD storage bottleneck as a causal chain.

    TrendForce Weekly Radar 004 says DRAM tightness limits some NAND suppliers'
    ability to support enterprise SSD solutions. It does not, by itself, establish
    a separate NAND-controller shipment shortage, so that claim is kept false
    unless a future direct source explicitly confirms it.
    """
    dram = components.get("DRAM") or {}
    nand = components.get("NAND(eSSD)") or {}
    hdd = components.get("HDD") or {}
    dram_ratio = ratio_value(str(dram.get("current") or ""), str(dram.get("balanced") or ""))
    nand_ratio = ratio_value(str(nand.get("current") or ""), str(nand.get("balanced") or ""))
    hdd_ratio = ratio_value(str(hdd.get("current") or ""), str(hdd.get("balanced") or ""))

    nand_signal = str((signals or {}).get("NAND(eSSD)") or "")
    hdd_signal = str((signals or {}).get("HDD") or "")
    dram_to_essd = (
        ("DRAM 공급 부족" in nand_signal or "DRAM 부족" in nand_signal)
        and "기업용 SSD" in nand_signal
    )
    hdd_late_2027 = (
        ("2027년 말" in hdd_signal or "2028년" in hdd_signal)
        and ("50주" in hdd_signal or str(hdd.get("current") or "") == "50")
    )
    active = bool(
        str(dram.get("status") or "") == "Very Tight"
        and (dram_ratio or 0) >= 2.0
        and str(nand.get("status") or "") in {"Tight", "Very Tight"}
        and (nand_ratio or 0) >= 1.5
        and str(hdd.get("status") or "") == "Very Tight"
        and (hdd_ratio or 0) >= 2.5
        and dram_to_essd
        and hdd_late_2027
    )
    return {
        "version": 3,
        "active": active,
        "dram_lead_ratio": round(dram_ratio, 3) if dram_ratio is not None else None,
        "nand_essd_lead_ratio": round(nand_ratio, 3) if nand_ratio is not None else None,
        "hdd_lead_ratio": round(hdd_ratio, 3) if hdd_ratio is not None else None,
        "dram_to_enterprise_ssd_constraint_confirmed": dram_to_essd,
        "hdd_relief_late_2027_or_later": hdd_late_2027,
        "hdd_relief_is_market_normalization_outlook": hdd_late_2027,
        "toshiba_expanded_nearline_line_first_shipment_confirmed": bool(TOSHIBA_HDD_OFFICIAL["expanded_nearline_line_first_shipment"]),
        "toshiba_fy2027_capacity_nearly_double_target": TOSHIBA_HDD_OFFICIAL["fy2027_capacity_target_vs_fy2025"] == "nearly_double",
        "toshiba_official_source": TOSHIBA_HDD_OFFICIAL["source"],
        "nand_general_supply_easing_2h27_expected": bool(NAND_2027_DIVERGENCE_OFFICIAL["general_nand_supply_easing_2h27_expected"]),
        "enterprise_storage_primary_growth_engine": bool(NAND_2027_DIVERGENCE_OFFICIAL["enterprise_storage_primary_growth_engine"]),
        "nand_2027_divergence_source": NAND_2027_DIVERGENCE_OFFICIAL["source"],
        "nand_essd_divergence_guard_enabled": True,
        "nand_controller_direct_constraint_detection_enabled": True,
        "nand_controller_direct_constraint_confirmed": bool(nand_controller_direct_constraint_confirmed),
        "scope_note": (
            "확인 범위는 DRAM 부족이 일부 NAND 공급사의 기업용 SSD 솔루션 지원 능력을 제약한다는 것. "
            "NAND 컨트롤러 출하 자체의 직접 병목은 별도 확인 전까지 확정하지 않음. "
            "전체 NAND Flash는 2H27부터 수급 완화 가능성이 있어 기업용 SSD 병목과 분리함. "
            "HDD 2027년 말 이후·2028년 공급 제약 전망은 시장 전체 조달 전망이며 Toshiba 증설 라인 첫 출하 사실과 별도 관리."
        ),
    }


def build_memory_storage_chain_alert(chain: dict, components: dict, source_url: str) -> str:
    dram = components.get("DRAM") or {}
    nand = components.get("NAND(eSSD)") or {}
    hdd = components.get("HDD") or {}
    lines = [
        "<b>🔗 메모리·스토리지 연쇄 병목 감시 추가</b>",
        "",
        "TrendForce 10/5 기준으로 개별 부품이 아니라 DRAM→기업용 SSD→HDD의 연쇄 병목을 기존 알림에서 함께 추적합니다.",
        f"• <b>DRAM:</b> {html.escape(fmt_week(dram.get('current')))} / 균형 {html.escape(fmt_week(dram.get('balanced')))} · {chain.get('dram_lead_ratio', 0):.1f}배 · {html.escape(fmt_status(dram))}",
        f"• <b>기업용 SSD:</b> {html.escape(fmt_week(nand.get('current')))} / 균형 {html.escape(fmt_week(nand.get('balanced')))} · DRAM 부족이 일부 NAND 공급사의 eSSD 솔루션 지원 능력을 제약",
        f"• <b>HDD:</b> {html.escape(fmt_week(hdd.get('current')))} / 균형 {html.escape(fmt_week(hdd.get('balanced')))} · {chain.get('hdd_lead_ratio', 0):.1f}배 · TrendForce 시장 전망상 정상화는 빨라도 2027년 말",
        f"• <b>Toshiba 공식:</b> 10/2 Laguna 증설 nearline HDD 라인 첫 출하 완료 · FY2027 생산능력은 FY2025 대비 약 2배 목표",
        "",
        "<b>정확도 경계</b>",
        "• TrendForce 확인 범위는 ‘DRAM 부족 → 일부 NAND 공급사의 기업용 SSD 솔루션 지원 제약’입니다.",
        (
            "• <b>NAND 컨트롤러:</b> DRAM 부족이 컨트롤러 출하를 직접 제약한다는 문장이 공식 원문에서 확인됐습니다."
            if chain.get("nand_controller_direct_constraint_confirmed")
            else "• <b>NAND 컨트롤러 출하가 DRAM 때문에 직접 제한된다는 주장은 이번 원문에서 확인되지 않아 알림 확정조건에 넣지 않았습니다.</b>"
        ),
        "• <b>NAND 전체 수급:</b> TrendForce는 신규 생산능력·공정 전환으로 2H27부터 완화 가능성을 봅니다. 기업용 SSD 병목을 전체 NAND의 2027년 말까지 동일한 부족으로 확대하지 않습니다.",
        "• Toshiba는 이미 증설 라인에서 첫 출하를 시작했습니다. 따라서 ‘2027년 말’은 개별 Toshiba 라인의 미가동 시점이 아니라 시장 전체 리드타임 정상화 전망으로만 추적합니다.",
        "",
        "<b>다음 확인</b>",
        "• DRAM 리드타임·서버 DRAM 가격 / eSSD 리드타임·가격·출하 / HDD 리드타임·증설 가동시점이 함께 꺾이는지 확인",
    ]
    if source_url:
        lines.append(f'• <a href="{html.escape(source_url, quote=True)}">TrendForce 원문</a>')
    lines.append(f'• <a href="{html.escape(TOSHIBA_HDD_OFFICIAL["source"], quote=True)}">Toshiba 공식 HDD 증설·첫 출하</a>')
    lines.append(f'• <a href="{html.escape(NAND_2027_DIVERGENCE_OFFICIAL["source"], quote=True)}">TrendForce 2027 NAND 수급 전망</a>')
    return "\n".join(lines).strip() + "\n"



def supply_component_direction(before: dict, after: dict) -> str:
    """Count real lead-time moves, or explicitly confirmed status-tier moves.

    A balanced-market baseline adjustment alone never counts as an actual
    delivery lead-time improvement. Unknown statuses cannot become zero.
    When explicit status and lead time contradict, hold direction for review.
    """
    a = midpoint_week(str(before.get("current") or ""))
    b = midpoint_week(str(after.get("current") or ""))
    before_level = STATUS_SEVERITY.get(str(before.get("status") or ""))
    after_level = STATUS_SEVERITY.get(str(after.get("status") or ""))
    current_move = (1 if b > a + 0.05 else -1 if b < a - 0.05 else 0) if a is not None and b is not None else 0
    status_move = ((1 if after_level > before_level else -1 if after_level < before_level else 0)
                   if before_level is not None and after_level is not None else 0)
    if current_move and status_move and current_move != status_move:
        return "uncertain"
    move = current_move or status_move
    return "worse" if move > 0 else "better" if move < 0 else "same"


def supply_direction_details(old: dict, new: dict) -> dict[str, list[str]]:
    details: dict[str, list[str]] = {"worse": [], "better": [], "uncertain": []}
    for name in ("CPU", "GPU", "DRAM", "NAND(eSSD)", "HDD", "ABF", "MLCC"):
        if name not in old or name not in new:
            continue  # Newly monitored component is not a week-over-week change.
        before, after = old[name] or {}, new[name] or {}
        direction = supply_component_direction(before, after)
        if direction == "same":
            continue
        a, b = str(before.get("current") or ""), str(after.get("current") or "")
        before_mid, after_mid = midpoint_week(a), midpoint_week(b)
        if a != b and before_mid is not None and after_mid is not None:
            move = after_mid - before_mid
            a_parts, b_parts = a.split("-"), b.split("-")
            if len(a_parts)==len(b_parts)==2 and a_parts[0]==b_parts[0]:
                high_delta = float(b_parts[1])-float(a_parts[1])
                movement = f"{fmt_week(a)}→{fmt_week(b)} (상한 {abs(high_delta):g}주 {'연장' if high_delta>0 else '단축'})"
            else:
                movement = f"{fmt_week(a)}→{fmt_week(b)} ({abs(move):g}주 {'연장' if move > 0 else '단축'})"
        else:
            movement = f"납기 {fmt_week(b)} 유지" if a and a == b else "납기 비교 불충분"
        before_status = fmt_status(before)
        after_status = fmt_status(after)
        if before_status != after_status:
            movement += f", 상태 {before_status}→{after_status}"
        details[direction].append(f"{name}: {movement}")
    return details


def supply_direction(old: dict, new: dict) -> tuple[str, int, int]:
    details = supply_direction_details(old, new)
    worse, better = len(details["worse"]), len(details["better"])
    if worse > better:
        return "↗ 병목 확대", worse, better
    if better > worse:
        return "↘ 병목 완화", worse, better
    return "→ 변화 제한", worse, better


def focus_components(changed: list[str], signal_names: list[str], components: dict, limit: int = 4) -> list[str]:
    out: list[str] = []
    ranked = bottleneck_ranking(components)

    # 가장 강한 병목은 변화 여부와 무관하게 항상 투자판단 초점에 남긴다.
    if ranked:
        strongest_name = ranked[0][1]
        if strongest_name in components:
            out.append(strongest_name)

    for name in [*changed, *signal_names]:
        if name in components and name not in out:
            out.append(name)
        if len(out) >= limit:
            return out[:limit]

    for _, name, _ in ranked:
        if name not in out:
            out.append(name)
        if len(out) >= limit:
            break
    return out[:limit]


def source_tier(url: str, text: str = "") -> int:
    host = (urlparse(url).hostname or "").lower()
    if host == "trendforce.com" or host.endswith(".trendforce.com"):
        return 3
    if host.endswith("x.com") and "/trendforce" in url.lower():
        return 2
    if "trendforce" in (text or "").lower():
        return 1
    return 0


def candidate_sort_key(item: dict) -> tuple[int, str, int]:
    # Source quality first; within the same source tier the newest Weekly Radar
    # must beat an older issue even if the older page exposes more table fields.
    return (
        source_tier(str(item.get("direct_url") or ""), str(item.get("full_text") or "")),
        str(item.get("published_at_kst") or ""),
        int(item.get("score") or 0),
    )


def source_score(url: str, components: dict, text: str) -> int:
    host = (urlparse(url).hostname or "").lower()
    score = len(components) * 10
    # 공식 원문이 일부 필드만 노출하더라도 2차 재인용보다 항상 우선한다.
    if host == "trendforce.com" or host.endswith(".trendforce.com"):
        score += 1000
    elif host.endswith("x.com") and "/trendforce" in url.lower():
        score += 900
    elif "trendforce" in text.lower():
        score += 100
    if "current vs balanced" in text.lower():
        score += 20
    if "weekly radar" in text.lower():
        score += 20
    return score


def load_json(path: pathlib.Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_json(path: pathlib.Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def repair_bad_initial_state(previous: dict) -> dict:
    # 2026-09-15 최초 배포 검증 중 서문에 있던 '56W'를 GPU 값으로 오인한 상태를 자동 복구한다.
    comps = previous.get("components") or {}
    if (
        str(previous.get("source") or "").endswith("/weekly-radar-001")
        and str((comps.get("GPU") or {}).get("current") or "") == "56"
    ):
        fixed = copy.deepcopy(BASELINE)
        fixed["seen_urls"] = list(previous.get("seen_urls") or [])
        return fixed
    return previous


def repair_weekly_002_state(previous: dict) -> tuple[dict, list[str]]:
    # Weekly Radar 002 공식 표(사용자 제공 TrendForce 원본 캡처) 기준 상태를 잠근다.
    # 2026-09-22 배포본에서 "균형 리드타임" 문구를 공급 상태로 잘못 읽은 회귀를 복구한다.
    if not str(previous.get("source") or "").rstrip("/").endswith("weekly-radar-002"):
        return previous, []
    comps = previous.get("components") or {}
    expected = BASELINE["components"]
    repaired = copy.deepcopy(previous)
    repaired.setdefault("components", {})
    changed: list[str] = []
    for name, exp in expected.items():
        cur = dict(repaired["components"].get(name) or {})
        # 숫자는 Weekly Radar 002 기준값과 일치할 때만 상태를 강제 복구한다.
        if (
            str(cur.get("current") or "") == str(exp.get("current") or "")
            and str(cur.get("balanced") or "") == str(exp.get("balanced") or "")
            and str(cur.get("status") or "") != str(exp.get("status") or "")
        ):
            cur["status"] = exp["status"]
            repaired["components"][name] = cur
            changed.append(name)
    repaired["signals"] = copy.deepcopy(BASELINE.get("signals") or repaired.get("signals") or {})
    return repaired, changed


def repair_weekly_004_state(previous: dict) -> tuple[dict, list[str], list[str]]:
    """Lock Weekly Radar 004 to the seven rows directly visible in the provided TrendForce table."""
    if not str(previous.get("source") or "").rstrip("/").endswith("weekly-radar-004"):
        return previous, [], []

    repaired = copy.deepcopy(previous)
    repaired.setdefault("components", {})
    component_changes: list[str] = []
    for name, expected in WEEKLY_004_LOCK["components"].items():
        current = dict(repaired["components"].get(name) or {})
        if canonical_component(current) != canonical_component(expected):
            repaired["components"][name] = copy.deepcopy(expected)
            component_changes.append(name)

    old_signals = dict(repaired.get("signals") or {})
    signal_changes = [
        name for name, value in WEEKLY_004_LOCK["signals"].items()
        if str(old_signals.get(name) or "") != str(value)
    ]
    repaired["signals"] = copy.deepcopy(WEEKLY_004_LOCK["signals"])
    repaired["as_of"] = WEEKLY_004_LOCK["as_of"]
    repaired["source"] = WEEKLY_004_LOCK["source"]
    return repaired, component_changes, signal_changes




def mlcc_vendor_trusted_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == x or host.endswith("." + x) for x in MLCC_VENDOR_HOSTS)


def mlcc_vendor_new_fact(item: dict) -> dict | None:
    url = str(item.get("direct_url") or item.get("link") or "")
    if not mlcc_vendor_trusted_url(url):
        return None
    published = str(item.get("published_at_kst") or "")[:10]
    if not published or published < "2026-10-25":
        return None  # Historical syndicated 52-week baseline is not a fresh event.
    title = clean_text(str(item.get("title") or ""))
    text = (title + " " + clean_text(str(item.get("description") or ""))).lower()
    if "mlcc" not in text and "적층세라믹" not in text and "積層陶瓷" not in text:
        return None
    if not any(x in text for x in ("samsung electro", "semco", "삼성전기", "三星電機", "三星电机")):
        return None
    if not any(x in text for x in ("lead time", "납기", "리드타임", "交期", "delivery wait")):
        return None
    vals = [int(x) for x in re.findall(r"(?<!\d)(\d{2,3})\s*(?:weeks?\b|w\b|주|週)", text)
            if 15 <= int(x) <= 120]
    if not vals:
        return None
    # Reporting both 52 and 61 means maker 52 / distribution peak 61.
    if 52 in vals and 61 in vals:
        return None  # Already covered by baseline, no time-series revision.
    channel = any(x in text for x in ("distributor", "distribution", "유통", "通路", "代理"))
    return {"scope": "channel" if channel else "maker", "weeks": vals[0],
            "as_of": published, "url": url, "title": title}


def mlcc_vendor_update(previous: dict, incoming: list[dict]) -> tuple[dict, list[dict]]:
    record = copy.deepcopy(previous or {})
    events = []
    existing_version = int(record.get("version") or 0)
    if existing_version == 0:
        record = copy.deepcopy(MLCC_VENDOR_BASELINE)
        events.append({"kind": "initial"})
    elif existing_version < MLCC_VENDOR_VERSION:
        # Preserve the already-reported 52/61-week baseline and its delivery
        # identity; migrate only the additional government timeline evidence.
        record["version"] = MLCC_VENDOR_VERSION
        record["philippines_factory"] = copy.deepcopy(MLCC_VENDOR_BASELINE["philippines_factory"])
        events.append({"kind": "philippines_timing_correction"})
    seen = set(record.get("seen_facts") or [])
    for item in sorted(incoming, key=lambda x: x.get("published_at_kst") or ""):
        obs = mlcc_vendor_new_fact(item)
        if not obs:
            continue
        key = f"{obs['scope']}|{obs['weeks']}|{obs['as_of']}"
        if key in seen:
            continue
        seen.add(key)
        field = "maker_weeks" if obs["scope"] == "maker" else "channel_max_weeks"
        old_value = int(record.get(field) or 0)
        if abs(obs["weeks"] - old_value) < 4:
            continue
        record[field] = obs["weeks"]
        record["as_of"] = obs["as_of"]
        events.append({"kind": "revision", "before": old_value, **obs})
    record["seen_facts"] = sorted(seen)[-120:]
    return record, events


def mlcc_vendor_notice(event: dict, record: dict, industry: dict) -> str:
    if event["kind"] == "philippines_timing_correction":
        return "\n".join([
            "<b>MLCC 증설 일정 정정 — 필리핀 정부 공식</b>",
            "• 필리핀 정부 2025년 발표: 전장용 MLCC 신설시설 <b>2027년 7월까지 상업가동 목표</b>.",
            "• 2026년 8월 업계보도: 이르면 <b>2027년 1분기 말</b> 신공장 가동 예상.",
            "• 따라서 '2027년 이후에야 가동'을 확정 일정으로 쓰지 않습니다.",
            "• 2027년 가동 목표와 AI용 세부규격 양산·고객 인증·실제 출하는 별도 확인합니다.",
            "• 삼성전기 52주 및 일부 유통 61주 보도와 TrendForce 산업 35주 지표는 변경하지 않음.",
            "• 다음 확인: 10월 28일 3분기 실적, 필리핀 공장 시운전·제품별 생산·양품률.",
            f'• <a href="{PH_GOV_MLCC_TIMING_URL}">필리핀 정부 발표</a>'
            f' / <a href="{PH_NEWS_MLCC_TIMING_URL}">2026년 8월 조기 가동 보도</a>',
        ])
    if event["kind"] == "revision":
        label = "삼성전기 제조사" if event["scope"] == "maker" else "일부 유통 채널"
        a, b = event["before"], event["weeks"]
        return "\n".join([
            "<b>MLCC 업체별 납기 추가 변화 — 보도 단계</b>",
            f"• {label}: <b>{a}주 → {b}주 ({abs(b-a)}주 {'연장' if b>a else '단축'})</b>",
            "• 산업 통계와 제조사·유통 제품 납기를 동일 시계열로 합산하지 않음.",
            f'• <a href="{html.escape(event["url"],quote=True)}">신규 보도</a>',
        ])
    industry_current = str((industry.get("MLCC") or {}).get("current") or "미확인").replace("-", "~")
    return "\n".join([
        "<b>MLCC 납기 악화 — 삼성전기 제조사·유통 별도 추적</b>",
        "• 2026년 10월 삼성전기 주문 납기 <b>52주</b> (DIGITIMES 보도).",
        "• 일부 유통 채널 제품은 최장 <b>61주</b> (같은 제조사 전체 제품 아님).",
        f"• TrendForce 10/19 산업 지표: <b>{html.escape(industry_current)}주</b> (산업 공통 평균 범위).",
        "• 중요: 35주→52주를 산업 리드타임 악화(+17주)로 계산하지 않음.",
        "• 9월 '30주 이상'도 정확한 직전값이 없어 +22주 확정 계산 금지.",
        "• 삼성전기 공식: AI 서버용 MLCC <b>1조 722억원</b> 2027년 1~12월 공급계약.",
        "• 2Q26 컴포넌트 매출 1조6,494억원(분기), 전사 매출 3조4,572억원·영업이익 4,404억원.",
        "• 상반기 가동률 91%는 보도치. 제품별 생산·고객 단가와 다름.",
        "• 필리핀 정부 전장용 MLCC 신공장 상업가동 목표는 2027년 7월까지; AI용 세부제품 양산은 별도 검증.",
        "• 세종·베트남 설비투자 6조7,800억원은 <b>FC-BGA 기판용</b>, MLCC와 분리.",
        "• 다음 확인: 10/28 3분기 잠정실적, MLCC 평균판매단가·생산능력·필리핀 공장 일정.",
        f'• <a href="{MLCC_VENDOR_URL}">납기 보도</a>'
        f' / <a href="{MLCC_OFFICIAL_LTA_URL}">공식 공급계약</a>',
    ])


def usd_bn_krw_text(bn: float, rate: float | None) -> str:
    if rate is None or not (800 <= float(rate) <= 2500):
        return ""
    eok = round(bn * 1_000_000_000 * float(rate) / 100_000_000)
    jo, rem = divmod(eok, 10000)
    return f"약 {jo}조{rem:,}억원" if jo else f"약 {rem:,}억원"


def caspa_panel_update(previous: dict, fx: dict) -> tuple[dict, str]:
    old_version = int((previous or {}).get("version") or 0)
    if old_version >= CASPA_PANEL_CONTEXT_VERSION:
        return previous, ""
    if old_version == 1:
        # Migration of a delivered 10/25 baseline: only material corrections,
        # no replay of 1GW cost estimates or previous initial notification.
        record = copy.deepcopy(previous)
        for key, value in CASPA_PANEL_BASELINE.items():
            if key not in record:
                record[key] = copy.deepcopy(value)
        record["version"] = CASPA_PANEL_CONTEXT_VERSION
        note = [
            "<b>CASPA 2026 병목 발언 후속 검증 — 기존 알림 보강</b>",
            "• <b>판단:</b> 패키지기판·PCB 소재 → 메모리 → CPO 레이저·광섬유 결합은 Dylan Patel의 산업 병목 순위 전망입니다. 모든 프로젝트의 실측 순위는 아닙니다.",
            "• <b>전력:</b> 여전히 중요한 제약. 터빈·왕복동 엔진·연료전지로 일부 우회할 수 있으나 계통접속·인허가·전원 인가가 없어지는 것은 아닙니다.",
            "• <b>HBM:</b> 일반 DDR5와 동일 저장 용량 대비 웨이퍼 사용량 3~4배라는 발표자 비교. 총 메모리 생산량 감소는 웨이퍼 총투입이 고정될 때의 조건부 해석입니다.",
            "• <b>클린룸:</b> 2027년 일부 공급 가능, 2028~2029년 확대라는 전망. 2028년 이전 일괄 증설 불가로 단정하지 않습니다.",
            "• <b>금융:</b> 네오클라우드는 신용도 높은 장기 이용계약이 필요할 수 있으나 차입금리 13~15% 사례처럼 계약만으로 금융 위험이 사라지지 않습니다.",
            "• <b>가치 배분:</b> 메모리·기판·광학 공급사의 협상력이 좋아져도 NVIDIA 절대이익 감소가 필연적이지 않습니다.",
            "• <b>알림 구분:</b> 발언·전망 / 공식 투자·공급계약 / 실제 출하·단가·현금흐름을 각각 독립 추적합니다.",
            f'• <a href="{CASPA_VIDEO_URL}">CASPA 영상</a> / <a href="{CASPA_ORIGINAL_URL}">사회자 공개 대담록</a>',
        ]
        return record, "\n".join(note)
    record = copy.deepcopy(CASPA_PANEL_BASELINE)
    rate = (fx or {}).get("rate")
    a, b, c = [usd_bn_krw_text(x, rate) for x in (40, 60, 20)]
    lines = [
        "<b>CASPA 2026 반도체 공급·금융 병목 검증 알림</b>",
        "• 10월 23일 Dylan Patel·Stacy Rasgon 대담. 계약 공시가 아닌 발언·전망.",
        "• 전력은 큰 제약이나 현장 발전이 일부 우회 가능. 기판·메모리·CPO를 산업 관점의 최우선 공급 병목으로 지목.",
        "• 신규 클린룸 공급은 2027년 일부, 2028~2029년 확대 전망. 증설 완전 불가능 주장 아님.",
        "• 장기 이용계약은 자금조달의 필요조건일 수 있으나 과잉증설·손실을 원천 차단하지 않음.",
        "• 공급사 협상력 강화와 NVIDIA의 절대이익 증가가 동시에 가능.",
        "• 기판·PCB 소재, HBM, 광학 연결이 주요 병목. 자금조달과 전력 접속은 별도 제약.",
        "• HBM의 웨이퍼 사용량은 DDR5 같은 용량 대비 <b>3~4배</b>; 전달문 '34배'는 원문 오기.",
        "• 네오클라우드 금융비용 13~15%는 대담에서 제시한 일부 사례이지 산업 전체 일률 금리 아님.",
        "• NVIDIA·Sharon AI 수익배분과 신용지원 협력은 SEC 공시 확인. 최대 4만 GPU/72MW는 계획.",
        "• 차세대 반도체 장비는 소재·밸브·질량유량제어기·PCB까지 병목 전이 가능.",
    ]
    if a and b and c:
        lines.append(f"• 1GW 전체 구축비 추정: 400억달러({a})→600억달러 이상({b} 이상).")
        lines.append(f"• 설계업체 마진 제외 부품비 추정 200억달러({c}); 건설·전력 포함 총비와 분모가 다름.")
        lines.append(f"• 환율: 1달러={float(rate):,.2f}원 (기존 검증 환율 기준, 보조 추산).")
    else:
        lines.append("• 외화 구축비 추정치는 환율 검증 실패로 이번 Telegram 원화 계산에서 제외.")
    lines += [
        "• 수익배분율·GPU당 3.50달러는 대담 진술이며 계약상 정산단위 공개자료와 미대조.",
        "• 다음 확인: 수주→발주→클린룸 설치·수율, 금융 종결·차입비용·실제 전원 인가.",
        f'• <a href="{CASPA_VIDEO_URL}">공식 발표 영상</a> / <a href="{CASPA_ORIGINAL_URL}">진행자 공개 원문</a>'
        f' / <a href="{SHARON_SEC_URL}">Sharon AI SEC 공시</a>',
    ]
    return record, "\n".join(lines)



def repair_weekly_008_state(previous: dict) -> tuple[dict,list[str]]:
    if str(previous.get("source") or "").rstrip("/") != WEEKLY_008_LOCK["source"]:
        return previous, []
    fixed=copy.deepcopy(previous)
    fixed.setdefault("components",{})
    changed=[]
    for name,value in WEEKLY_008_LOCK["components"].items():
        if canonical_component(fixed["components"].get(name) or {}) != canonical_component(value):
            fixed["components"][name]=copy.deepcopy(value)
            changed.append(name)
    fixed["as_of"]=WEEKLY_008_LOCK["as_of"]
    fixed["verified_weekly_issue"]="weekly-radar-008-text"
    return fixed,changed


def build_weekly_008_correction_alert(names: list[str]) -> str:
    previous=WEEKLY_006_LOCK["components"]
    corrected=WEEKLY_008_LOCK["components"]
    details=supply_direction_details(previous,corrected)
    worse,better=details["worse"],details["better"]
    lines=[
        "<b>TrendForce 11/2 리드타임 정정·비교 기준 복구</b>",
        "• <b>악화 "+str(len(worse))+"개 ("+"; ".join(html.escape(x) for x in worse)+")</b>",
        "• <b>완화 "+str(len(better))+"개 ("+"; ".join(html.escape(x) for x in better)+")</b>",
        "• GPU: 30~40주→30~45주(상한 +5주), Balanced→Tightening(공급 악화 중).",
        "• DRAM: 20주→19주(-1주), Very Tight 유지; 균형 납기 8주.",
        "• MLCC: 35주→38주(+3주), Tight 유지; 균형 납기 12주.",
        "• 기존 DRAM·MLCC 균형 38주는 MLCC 현재 납기 38주를 잘못 채택한 오류로 정정.",
        "• 나머지 네 품목의 기존 납기는 유지; 해당 주차 신규 수치로 주장하지 않음.",
        "• 확인값·직전 유지값을 분리하고 기준월이 다른 납기를 합산하지 않음.",
        f'• <a href="{WEEKLY_008_LOCK["source"]}">TrendForce 11/2 원문</a>',
    ]
    return "\n".join(lines)+"\n"

def repair_weekly_006_state(previous: dict) -> tuple[dict, list[str]]:
    """Repair the one mislabeled 10/19 issue without changing any other vintage."""
    if str(previous.get("source") or "").rstrip("/") != WEEKLY_006_LOCK["source"]:
        return previous, []
    fixed = copy.deepcopy(previous)
    fixed.setdefault("components", {})
    changed: list[str] = []
    for name, expected in WEEKLY_006_LOCK["components"].items():
        original = fixed["components"].get(name) or {}
        if canonical_component(original) != canonical_component(expected):
            fixed["components"][name] = copy.deepcopy(expected)
            changed.append(name)
    fixed["as_of"] = WEEKLY_006_LOCK["as_of"]
    fixed["source"] = WEEKLY_006_LOCK["source"]
    fixed["image_verified_issue"] = "weekly-radar-006"
    fixed.setdefault("signals", {})
    fixed["signals"]["HDD"] = WEEKLY_006_HDD_OUTLOOK
    return fixed, changed


def build_weekly_006_correction_alert(before: dict, after: dict, changed: list[str]) -> str:
    """One-off factual correction, emitted only when stored 006 values were wrong."""
    direction, worse, better = supply_direction(WEEKLY_005_ARCHIVED_COMPONENTS, after)
    lines = [
        "<b>AI 부품 리드타임 정정 — 10월 19일</b>",
        "",
        "기존 알림의 ‘완화 1개’는 HDD 공급 상태를 잘못 판독한 결과입니다.",
        "• <b>정정된 전주 대비: 악화 0개 (없음) / 완화 0개 (없음)</b>"
        if worse == 0 and better == 0 else
        f"• <b>전주 대비: 악화 {worse}개 / 완화 {better}개</b>",
    ]
    for name in changed:
        old = before.get(name) or {}
        new = after.get(name) or {}
        lines.append(
            f"• <b>{html.escape(name)}:</b> 저장 오류 {html.escape(fmt_status(old))} → "
            f"정정 {html.escape(fmt_status(new))}, 현재 {html.escape(fmt_week(new.get('current')))}"
            f" / 균형 {html.escape(fmt_week(new.get('balanced')))}"
        )
    lines += [
        "• HDD: 지난주 Very Tight·50주 → 이번 주 Very Tight·50주. <b>완화 아님</b>.",
        "• 별도 전망: 대형 고객은 2028년 장기계약 이후에도 HDD 공급 부족을 예상. 납기 감소와 구분.",
        "",
        "<b>10월 19일 이미지 기준 7개 품목</b>",
    ]
    lines.extend(_compact_status_groups(after))
    lines += [
        "",
        "• 잘못된 원인: 원문 내 부분 문구를 주간 공급 상태로 오인해 이전 심각 상태를 덮어씀.",
        "• 방지: 7개 행 직접 대조, 출처 미확인 상태 변경 차단, 악화·완화 품목명과 납기 변화 표시.",
        f'• <a href="{html.escape(WEEKLY_006_LOCK["source"], quote=True)}">TrendForce Weekly Radar 006</a>',
    ]
    return "\n".join(lines).strip() + "\n"


def merge_verified_weekly_components(previous: dict, extracted: dict) -> tuple[dict, dict[str, set[str]]]:
    """Never infer a direction from status-only snippets with no same-issue lead times."""
    merged = copy.deepcopy(previous)
    evidence: dict[str, set[str]] = {}
    for name, entry in extracted.items():
        if name not in ALIASES:
            continue
        record = dict(merged.get(name) or {})
        full_row = all(entry.get(k) for k in ("status", "current", "balanced"))
        accepted: set[str] = set()
        for key in ("status", "current", "balanced"):
            value = entry.get(key)
            if not value:
                continue
            if (key == "status" and record.get("status")
                    and str(record["status"]) != str(value) and not full_row):
                continue
            record[key] = value
            accepted.add(key)
        if accepted:
            merged[name] = record
            evidence[name] = accepted
    return merged, evidence


def build_weekly_004_correction_alert(
    old: dict,
    corrected: dict,
    component_names: list[str],
    signal_names: list[str],
) -> str:
    lines = [
        "<b>⚠️ AI 부품 리드타임 감시 — 10/5 원본 표 재대조</b>",
        "",
        "TrendForce Weekly Radar 004 원본 표와 저장값을 다시 대조해 파서 누락·이월값을 바로잡았습니다.",
    ]

    if "DRAM" in component_names:
        before = old.get("DRAM") or {}
        after = corrected.get("DRAM") or {}
        lines.append(
            f"• <b>DRAM 상태 정정:</b> {html.escape(fmt_status(before))} → {html.escape(fmt_status(after))} "
            f"(현재 {html.escape(fmt_week(after.get('current')))} / 균형 {html.escape(fmt_week(after.get('balanced')))})"
        )
    if "MLCC" in component_names:
        before = old.get("MLCC") or {}
        after = corrected.get("MLCC") or {}
        old_mid = midpoint_week(str(before.get("current") or ""))
        new_mid = midpoint_week(str(after.get("current") or ""))
        delta = "" if old_mid is None or new_mid is None else f" · {new_mid-old_mid:+.0f}주"
        lines.append(
            f"• <b>MLCC 최신값:</b> {html.escape(fmt_week(before.get('current')))} → "
            f"{html.escape(fmt_week(after.get('current')))}{delta} / 균형 {html.escape(fmt_week(after.get('balanced')))}"
        )

    other = [name for name in component_names if name not in {"DRAM", "MLCC"}]
    for name in other:
        lines.append(f"• <b>{html.escape(name)}:</b> {html.escape(fmt_entry(corrected.get(name) or {}))}")

    lines += ["", "<b>10/5 확정 표 — 7개 품목</b>"]
    lines.extend(_compact_status_groups(corrected))

    if signal_names:
        lines += ["", "<b>원인·시간표 업데이트</b>"]
        for name in ("CPU", "GPU", "DRAM", "NAND(eSSD)", "HDD", "ABF", "MLCC"):
            if name in signal_names:
                lines.append(f"• <b>{html.escape(name)}:</b> {html.escape(WEEKLY_004_LOCK['signals'][name])}")

    lines += [
        "",
        "• 교차검증: TrendForce 공식 Weekly Radar 004는 DRAM 20주/균형 8주·Very Tight를 명시하고, "
        "9/30 공식 메모리 자료는 4Q26 서버 DRAM·기업용 SSD의 공급 제약을 별도로 확인합니다.",
        f'• <a href="{html.escape(WEEKLY_004_LOCK["source"], quote=True)}">TrendForce 원문</a>',
    ]
    return "\n".join(lines).strip() + "\n"


def build_status_correction_alert(old: dict, corrected: dict, names: list[str], source_url: str) -> str:
    lines = [
        "<b>⚠️ AI 부품 리드타임 감시 — 상태 정정</b>",
        "",
        "직전 알림에서 균형 리드타임 문구를 공급 상태로 잘못 읽은 항목을 정정합니다.",
    ]
    for name in names:
        old_status = fmt_status(old.get(name) or {})
        new_status = fmt_status(corrected.get(name) or {})
        lines.append(f"• <b>{html.escape(name)}</b>: {html.escape(old_status)} → {html.escape(new_status)}")
    lines += ["", "<b>정정 후 6개 품목 상태</b>"]
    for name in ("GPU", "DRAM", "NAND(eSSD)", "HDD", "ABF", "MLCC"):
        entry = corrected.get(name) or {}
        lines.append(
            f"• <b>{html.escape(name)}</b> | 현재 {html.escape(fmt_week(entry.get('current')))} | "
            f"균형 {html.escape(fmt_week(entry.get('balanced')))} | 상태 {html.escape(fmt_status(entry))}"
        )
    if source_url:
        safe_url = html.escape(source_url, quote=True)
        lines.append(f'• <a href="{safe_url}">TrendForce 원문</a>')
    return "\n".join(lines).strip() + "\n"


def fmt_week(value: str) -> str:
    value = str(value or "확인 불가").replace("-", "~")
    return value if value == "확인 불가" else value + "주"


def fmt_status(entry: dict) -> str:
    status = str(entry.get("status") or "")
    return STATUS_KO.get(status, status or "상태 미확인")


def fmt_entry(entry: dict) -> str:
    return f"현재 {fmt_week(entry.get('current'))} / 균형 {fmt_week(entry.get('balanced'))} / 상태 {fmt_status(entry)}"


def fmt_change(old_entry: dict, new_entry: dict) -> str:
    parts = []
    old_current = str(old_entry.get("current") or "")
    new_current = str(new_entry.get("current") or "")
    if old_current != new_current:
        parts.append(f"{fmt_week(old_current)} → {fmt_week(new_current)}")

    old_balanced = str(old_entry.get("balanced") or "")
    new_balanced = str(new_entry.get("balanced") or "")
    if old_balanced != new_balanced:
        parts.append(f"균형 {fmt_week(old_balanced)} → {fmt_week(new_balanced)}")

    old_status = fmt_status(old_entry)
    new_status = fmt_status(new_entry)
    if old_status != new_status:
        parts.append(f"상태 {old_status} → {new_status}")
    return ", ".join(parts) if parts else "동일"


def evidence_note(name: str, evidence: dict[str, set[str]] | None, field: str) -> str:
    if evidence is None:
        return ""
    fields = evidence.get(name) or set()
    if field in fields:
        return ""
    return " (직전 확정값 유지·이번 주 직접 판독 미확인)"


def _compact_metric(name: str, entry: dict) -> str:
    current = fmt_week(entry.get("current"))
    balanced = fmt_week(entry.get("balanced"))
    ratio = ratio_value(str(entry.get("current") or ""), str(entry.get("balanced") or ""))
    ratio_text = f"{ratio:.1f}배" if ratio is not None else "격차 확인 불가"
    return f"{name} {current}/{balanced} ({ratio_text})"


def _compact_status_groups(components: dict) -> list[str]:
    groups = [
        ("심각", "Very Tight"),
        ("제약", "Tight"),
        ("악화 중", "Tightening"),
        ("균형", "Balanced"),
    ]
    rows = []
    for label, status in groups:
        names = []
        for name in ("CPU", "GPU", "DRAM", "NAND(eSSD)", "HDD", "ABF", "MLCC"):
            entry = components.get(name) or {}
            if str(entry.get("status") or "") == status:
                names.append(_compact_metric(name, entry))
        if names:
            rows.append(f"• <b>{label}:</b> " + " · ".join(html.escape(x) for x in names))
    return rows


def build_alert(
    old: dict,
    new: dict,
    changed: list[str],
    source_url: str,
    published: str,
    signal_only: bool,
    signals: dict[str, str] | None = None,
    changed_signals: list[str] | None = None,
    evidence: dict[str, set[str]] | None = None,
) -> str:
    signals = signals or {}
    changed_signals = changed_signals or []
    ranked = bottleneck_ranking(new or old)
    strongest = ranked[0] if ranked else None
    direction, worse_count, better_count = supply_direction(old, new)
    added = [name for name in changed if name not in old and name in new]

    lines = [
        "<b>🚨 AI 부품 리드타임 변화</b>",
        "",
        "<b>핵심 변화</b>",
    ]

    if added:
        for name in added:
            entry = new.get(name) or {}
            lines.append(
                f"• <b>신규 추적 {html.escape(name)}:</b> "
                f"{html.escape(fmt_week(entry.get('current')))} / 균형 {html.escape(fmt_week(entry.get('balanced')))} / "
                f"{html.escape(fmt_status(entry))}"
            )

    existing_changes = [name for name in changed if name in old]
    details = supply_direction_details(old, new)
    if worse_count or better_count:
        worse_label = (f"악화 {worse_count}개 (" + "; ".join(details["worse"]) + ")"
                       if worse_count else "악화 0개 (없음)")
        better_label = (f"완화 {better_count}개 (" + "; ".join(details["better"]) + ")"
                        if better_count else "완화 0개 (없음)")
        lines.append(
            f"• <b>전주 대비:</b> {html.escape(direction)} — "
            + html.escape(worse_label + " / " + better_label)
        )
    elif not added:
        lines.append("• <b>전주 대비:</b> 납기·공급 상태 변화 없음 (악화 0개 / 완화 0개, 해당 없음)")
    if details["uncertain"]:
        lines.append(
            "• <b>방향 판정 보류:</b> " + html.escape("; ".join(details["uncertain"]))
        )

    if strongest:
        ratio, name, entry = strongest
        lines.append(
            f"• <b>최대 병목:</b> {html.escape(name)} "
            f"{html.escape(fmt_week(entry.get('current')))} / 균형 {html.escape(fmt_week(entry.get('balanced')))} "
            f"({ratio:.1f}배)"
        )

    if evidence is not None:
        directly_read = [
            name for name in ("CPU", "GPU", "DRAM", "NAND(eSSD)", "HDD", "ABF", "MLCC")
            if {"status", "current", "balanced"} <= (evidence.get(name) or set())
        ]
        carried = [
            name for name in ("CPU", "GPU", "DRAM", "NAND(eSSD)", "HDD", "ABF", "MLCC")
            if name in (new or old) and name not in directly_read
        ]
        if directly_read:
            lines.append("• 이번 주 직접 확인: " + ", ".join(html.escape(x) for x in directly_read))
        if carried:
            lines.append("• 이전 확정값 유지: " + ", ".join(html.escape(x) for x in carried))

    lines += ["", "<b>현재 숫자</b>"]
    lines.extend(_compact_status_groups(new or old))

    # 새로 바뀐 품목의 UBS 구조 시간축만 붙인다. 주문→납기와 프로젝트 시간축은 절대 같은 지표로 취급하지 않는다.
    structural_rows = []
    for name in changed:
        segment = UBS_COMPONENT_SEGMENT.get(name)
        if not segment:
            continue
        row = (UBS_PROJECT_LEADTIME_BASELINE["segments"] or {}).get(segment) or {}
        if row:
            structural_rows.append(
                f"{name} {float(row['min_months']):g}~{float(row['max_months']):g}개월"
            )
    if structural_rows:
        lines += [
            "",
            "<b>구조 시간축</b>",
            "• UBS 프로젝트 기준: " + " · ".join(html.escape(x) for x in structural_rows)
            + " <i>(부품 주문→납기와 직접 비교 금지)</i>",
        ]

    lines += ["", "<b>미래 재평가</b>"]
    signal_names = []
    for name in [*changed_signals, *added]:
        if name in signals and name not in signal_names:
            signal_names.append(name)
    if strongest and strongest[1] in signals and strongest[1] not in signal_names:
        signal_names.append(strongest[1])
    if signal_names:
        for name in signal_names[:3]:
            lines.append(f"• <b>{html.escape(name)}:</b> {html.escape(signals[name])}")
    else:
        lines.append("• 새 원인·시간표 변화 없음")

    lines += ["", "<b>관련 기업</b>"]
    company_names = []
    for name in [*added, *existing_changes]:
        if name not in company_names:
            company_names.append(name)
    if strongest and strongest[1] not in company_names:
        company_names.append(strongest[1])
    if not company_names and strongest:
        company_names.append(strongest[1])
    for name in company_names[:3]:
        watch = COMPANY_WATCH.get(name)
        if watch:
            lines.append(f"• <b>{html.escape(name)}:</b> {html.escape(watch)}")

    lines += ["", "<b>역풍·다음 확인</b>"]
    checks = []
    for name in company_names[:2]:
        failure, indicator, risk_window = FAILURE_MODES.get(
            name, ("공급능력·수율·고객 채택 지연", "리드타임·가격·가동률", "6~12개월")
        )
        checks.append(
            f"{name}: {indicator} ({risk_window})"
        )
    if checks:
        lines.append("• " + " / ".join(html.escape(x) for x in checks))
    else:
        lines.append("• 리드타임·가격·신규수주·가동률")

    if signal_only:
        lines.append("• 일부 값은 이번 주 직접 판독되지 않아 이전 확정값을 유지했습니다.")

    if source_url:
        safe_url = html.escape(source_url, quote=True)
        lines += ["", f'• <a href="{safe_url}">TrendForce 원문</a>']

    return "\n".join(lines).strip() + "\n"

def weekly_009_image_upgrade(
    prior: dict,
    latest_as_of: str,
    latest_source: str,
    latest_components: dict,
    today_kst: str,
) -> dict | None:
    """One-shot 11/9 image intake, including recovery from partial publisher HTML.

    A new weekly issue's date/title does not prove its embedded image rows
    were parsed. If the collector merely carried 11/2 rows into a 11/9
    issue, repair only the exact unchanged 11/2 rows. Never overwrite a
    differing verified row or a later issue.
    """
    lock = WEEKLY_009_IMAGE_LOCK
    if today_kst < lock["as_of"]:
        return None
    prior_date = str(prior.get("as_of") or "")
    prior_source = str(prior.get("source") or "").rstrip("/")
    current_source = str(latest_source or "").rstrip("/")
    old_source = WEEKLY_008_LOCK["source"]
    weekly_009_url = "https://insights.trendforce.com/p/weekly-radar-009"
    if prior_date == WEEKLY_008_LOCK["as_of"] and prior_source == old_source:
        if (str(latest_as_of), current_source) not in {
            (WEEKLY_008_LOCK["as_of"], old_source),
            (lock["as_of"], weekly_009_url),
        }:
            return None
    elif prior_date == lock["as_of"] and prior_source == weekly_009_url:
        if (str(latest_as_of), current_source) != (lock["as_of"], weekly_009_url):
            return None
    else:
        return None
    # Strictly recognize a carry-forward of the whole 11/2 table.
    # A single conflicting independently observed metric holds the promotion.
    if any(
        canonical_component(latest_components.get(name) or {})
        != canonical_component(expected)
        for name, expected in WEEKLY_008_LOCK["components"].items()
    ):
        return None
    return copy.deepcopy(lock)


def build_weekly_009_image_alert(previous: dict, current: dict, correction: bool = False) -> str:
    """One new factual DRAM change; shorter lead time is NOT supply normalization."""
    old = previous["DRAM"]
    new = current["DRAM"]
    assert (str(old["current"]), str(new["current"])) == ("19", "18")
    assert old["status"] == new["status"] == "Very Tight"
    lines = [
        ("<b>AI 부품 리드타임 정정 — 2026년 11월 9일</b>" if correction
         else "<b>AI 부품 리드타임 갱신 — 2026년 11월 9일</b>"),
        "",
        ("• 이전 11월 9일 알림·상태에서 기존 19주가 이월된 부분을 정정합니다."
         if correction else "• 11월 9일 원본 표에서 확인한 신규 변화입니다."),
        "<b>확인된 신규 변화</b>",
        "• <b>DRAM:</b> 19주 → 18주(1주 단축), 균형 수준 8주 대비 2.25배.",
        "• <b>공급 상태:</b> DRAM은 Very Tight(극심한 공급 부족) 유지. "
        "<b>납기 단축은 수급 정상화 또는 수요 둔화 확정이 아닙니다.</b>",
        "• 다른 6개 품목의 납기와 7개 품목의 공급 상태는 직전 11월 2일 기준과 동일.",
        "",
        "<b>11월 9일 현재 7개 품목</b>",
    ]
    lines.extend(_compact_status_groups(current))
    lines += [
        "",
        "• <b>근거:</b> 사용자 제공 TrendForce 11월 9일 표 직접 판독. "
        "같은 날짜의 발행사 본문은 아직 독립 확인 전.",
        "• <b>후속 확인:</b> 서버 DRAM(RDIMM) 실제 출하·계약가격·재고와 "
        "향후 주간 납기 및 수급 등급을 함께 확인.",
    ]
    return "\n".join(lines).strip() + "\n"


def weekly_010_mlcc_upgrade(
    prior: dict, latest_as_of: str, latest_components: dict, today_kst: str,
    issue_verified: bool = False,
) -> dict | None:
    """Apply only if the current issuer Weekly Radar 010 was newly observed."""
    if not issue_verified:
        return None
    lock = WEEKLY_010_MLCC_LOCK
    if not lock["as_of"] <= today_kst <= "2026-11-27":
        return None
    if str(prior.get("as_of") or "") != "2026-11-09":
        return None
    if str(latest_as_of or "") != "2026-11-09":
        return None
    old = {"status": "Tight", "current": "38", "balanced": "12"}
    previous_mlcc = (prior.get("components") or {}).get("MLCC") or {}
    current_mlcc = (latest_components or {}).get("MLCC") or {}
    if (canonical_component(previous_mlcc) != canonical_component(old)
            or canonical_component(current_mlcc) != canonical_component(old)):
        return None
    changed = copy.deepcopy(latest_components)
    changed["MLCC"] = copy.deepcopy(lock["mlcc"])
    return {
        "as_of": lock["as_of"], "source": lock["source"],
        "source_kind": lock["source_kind"], "components": changed,
    }


def build_weekly_010_mlcc_alert(previous: dict, current: dict) -> str:
    assert canonical_component(previous["MLCC"]) == ("Tight", "38", "12")
    assert canonical_component(current["MLCC"]) == ("Very Tight", "40", "12")
    lines = [
        "<b>🚨 AI 서버 핵심 부품 공급 부족 악화 — TrendForce 11/16</b>",
        "",
        "<b>이번 주 신규 변화: MLCC 1개 품목</b>",
        "• <b>MLCC 납기: 38주 → 40주(+2주).</b>",
        "• <b>수급: Tight(공급 제약) → Very Tight(극심한 공급 부족).</b>",
        "• 균형 수준 12주 대비 <b>3.33배</b>. AI 고용량 수요 증가와 범용 제품 수요 둔화를 구별.",
        "• 다른 6개 품목은 메리츠 제공 메모상 전주 동일; 유료 상세표 전량 직접 확인 전까지 직전 저장값 이월.",
        "",
        "<b>7개 부품 현황</b>",
    ]
    for name in ("CPU", "GPU", "DRAM", "NAND(eSSD)", "HDD", "ABF", "MLCC"):
        entry = current.get(name) or {}
        kind = "신규 확인" if name == "MLCC" else "기존값 유지"
        lines.append(
            f"• {html.escape(name)}: {html.escape(fmt_week(entry.get('current')))}"
            f" / 균형 {html.escape(fmt_week(entry.get('balanced')))}"
            f" / {html.escape(fmt_status(entry))} ({kind})"
        )
    lines += [
        "",
        "• <b>매출 해석:</b> 업계 납기 악화가 개별 업체의 확정 가격 인상·신규 계약을 의미하지는 않음.",
        "• <b>추적:</b> 고용량 MLCC 단가·계약·실제 출하·생산능력·가동률과 다음 주 공급 상태.",
        "• <b>출처 구분:</b> TrendForce 공개 Weekly Radar 010에서 MLCC Very Tight 확인, "
        "40주/균형 12주는 발행사 SNS 공개 문구 전재·제공 메모를 대조; "
        "다른 6개는 기존 저장값·메리츠 메모 기준.",
        '<a href="https://insights.trendforce.com/p/weekly-radar-010">TrendForce 11/16 공식 공개 요약</a>',
        '<a href="https://www.trendforce.com/research/download/RP261113ML">TrendForce 11/13 MLCC 보고서 공개 요약</a>',
    ]
    return "\n".join(lines).strip() + "\n"



def weekly_011_summary_verified(text: str) -> bool:
    low = text.lower()
    return all(marker in low for marker in (
        "weekly radar 011", "every status unchanged", "export rules", "dram", "essd"
    ))


def weekly_011_source_probe() -> dict:
    """Check the original public publisher summary without treating a cache miss as success."""
    url = WEEKLY_011_IMAGE_LOCK["source"]
    try:
        raw = fetch(url, timeout=15)
        text = clean_text(raw.decode("utf-8", errors="replace"))
    except Exception as exc:
        return {"status": "lookup_failed", "error_type": type(exc).__name__, "url": url}
    if weekly_011_summary_verified(text):
        return {"status": "verified_public_summary", "url": url}
    return {"status": "content_incomplete", "url": url}


def complete_publisher_weekly_rows(url: str, body: str) -> dict:
    """Only a publisher's directly retrieved complete structured table proves an unchanged numeric week."""
    parsed = urlparse(url)
    if (parsed.hostname != "insights.trendforce.com"
            or not re.fullmatch(r"/p/weekly-radar-\d+/?", parsed.path)):
        return {}
    rows = {}
    for name, aliases in ALIASES.items():
        for alias in aliases:
            row = extract_structured_row(body, alias)
            if all(row.get(field) for field in ("status", "current", "balanced")):
                rows[name] = row
                break
    return rows if set(rows) == set(ALIASES) else {}


def weekly_011_unchanged_update(previous: dict, today_kst: str) -> dict | None:
    """Promote the supplied seven-row table without a duplicated no-change alert."""
    lock = WEEKLY_011_IMAGE_LOCK
    if not lock["as_of"] <= today_kst <= "2026-12-07":
        return None
    if str(previous.get("as_of") or "") != WEEKLY_010_MLCC_LOCK["as_of"]:
        return None
    previous_components = previous.get("components") or {}
    if set(previous_components) != set(lock["components"]):
        return None
    if any(
        canonical_component(previous_components.get(name) or {})
        != canonical_component(expected)
        for name, expected in lock["components"].items()
    ):
        # Never silently overwrite a real new/contradictory weekly reading.
        return None
    return {
        "as_of": lock["as_of"],
        "source": lock["source"],
        "source_kind": lock["source_kind"],
        "components": copy.deepcopy(lock["components"]),
        "policy_context": copy.deepcopy(lock["policy_context"]),
    }




# Company-specific optical supply/capital signals are not TrendForce industry
# lead-time observations. Keep their state under this collector, and let the
# existing Rubin delivery transaction promote it only after acknowledgement.
OPTICAL_EVENT_SOURCES = {
    "smtc|2026-11-23|fy27q3|capacity-pullin": {
        "date": "2026-11-23",
        "official": (
            "https://www.semtech.com/company/press/semtech-announces-third-quarter-of-fiscal-year-2027-results",
            "https://investors.semtech.com/news/semtech-announces-third-quarter-of-fiscal-year-2027-results/1d4bfc37-9eae-49e8-ad80-a5796d2d0c56",
            "https://www.sec.gov/Archives/edgar/data/88941/000008894126000045/smtc-10252026x8k991.htm",
        ),
        "official_markers": (("semtech",), ("fiscal year 2027",), ("59.3",), ("58.9",), ("64.3",), ("photonics",)),
        "corroboration": (
            "https://www.fool.com/earnings/call-transcripts/2026/11/24/semtech-smtc-q3-2027-earnings-call-transcript/",
            "https://www.marketbeat.com/earnings/reports/2026-11-23-semtech-co-stock/",
            "https://www.thestockobserver.com/2026/11/24/what-semtech-smtc-said-on-its-q3-earnings-call.html",
        ),
        "corroboration_markers": (
            ("pull in", "pull-in", "pulling in"),
            ("foundry capacity is not a limitation", "foundry capacity is not a constraint"),
            ("testers", "tester"),
            ("lead time", "lead-time"),
            ("three to four", "three- to four", "3 to 4", "3-4", "3x to 4x", "threefold"),
            ("photonics",),
        ),
    },
    "aaoi|2026-11-24|800g-laser|min-purchase-no-capital": {
        "date": "2026-11-24",
        "official": (
            "https://investors.ao-inc.com/2026-11-24-AOI-Announces-Multi-Year-Long-Term-Agreement-with-Tier-1-Hyperscale-Datacenter-Customer",
        ),
        "official_markers": (
            ("800g",), ("laser diodes",), ("1.5 billion", "1.5bn"), ("0.7 billion", "700 million", "0.7bn"),
            ("no commitment of capital",), ("2 million",), ("2030",), ("2027",), ("2028",), ("2029",),
            ("10 billion",), ("not guaranteed",),
        ),
        "corroboration": (
            "https://www.semiconductor-today.com/news_items/2026/nov/aoi-241126.shtml",
            "https://ca.investing.com/news/stock-market-news/aoi-secures-22b-supply-deal-with-hyperscale-customer-93CH-4977986",
        ),
        "corroboration_markers": (
            ("800g",), ("laser diodes",), ("1.5bn", "1.5 billion"), ("0.7bn", "0.7 billion"),
            ("no commitment of capital", "no capital commitment"),
        ),
    },
}
OPTICAL_FOLLOWUP_QUERIES = (
    'site:investors.ao-inc.com (800G OR laser OR transceiver) ("purchase commitments" OR "capital commitment" OR "production capacity" OR "qualification")',
    '("Semtech" OR SMTC) ("photonics" OR FiberEdge) ("pull in" OR "lead time" OR testers OR "capacity") earnings call transcript',
)


def optical_source_body(url: str) -> str:
    # Full text: the critical earnings Q&A often occurs after the first 24k characters.
    return clean_text(fetch(url, timeout=15).decode("utf-8", errors="replace"))


def optical_evidence_group(urls: tuple, markers: tuple, read_body) -> dict:
    bodies = []
    usable = []
    failures = []
    for url in urls:
        try:
            body = read_body(url)
            if not isinstance(body, str) or not body.strip():
                failures.append(url)
                continue
            low = re.sub(r"\s+", " ", body.lower())
            low = low.replace("–", "-").replace("—", "-")
            bodies.append(low)
            usable.append(url)
        except Exception:
            failures.append(url)
        joined = "\n".join(bodies)
        if all(any(marker in joined for marker in group) for group in markers):
            return {"status": "verified", "sources": usable, "failed_sources": failures}
    return {"status": "content_incomplete" if usable else "lookup_failed",
            "sources": usable, "failed_sources": failures}


def optical_fx_ready(fx: dict) -> bool:
    try:
        return 800 <= float(fx.get("rate")) <= 2500 and bool(fx.get("date"))
    except (TypeError, ValueError):
        return False


def optical_event_notice(key: str, evidence: dict, fx: dict) -> str:
    refs = evidence["official"]["sources"][:1] + evidence["corroboration"]["sources"][:2]
    links = " / ".join(f'<a href="{html.escape(url, quote=True)}">근거 {i+1}</a>' for i, url in enumerate(refs))
    if key.startswith("smtc|"):
        return "\n".join([
            "<b>광통신 공급 병목 선행경보 — 셈텍 11/23 실적발표</b>",
            "• 고객이 기존 납기보다 빠른 납품을 요청; 산업 평균 납기 변화는 아님.",
            "• 광소자 생산능력: 2026년 말 3~4배, 2027년 말 추가 3~4배 확대 계획(전사 생산능력 아님).",
            "• 파운드리 생산능력 제약은 완화됐으나 일부 검사장비의 납기는 길며 회계연도 2028년 계획에 맞춰 확보 추진.",
            "• 조정 매출총이익률 59.3%→58.9%(전망, -0.4%p); 매각 예정 사업 제외 64.3%(+0.3%p). 증설 초기 비용과 14주 분기 인건비를 구분.",
            "• 수요 강세와 고정비 부담이 병존. 다음 확인: 검사장비 반입·양품 생산능력·실제 출하·매출총이익률.",
            links,
        ])
    rate = float(fx["rate"])
    def amount(bn: float, usd: str) -> str:
        return f"{usd}({usd_bn_krw_text(bn, rate)})"
    return "\n".join([
        "<b>광통신 증설·자금 부담 경보 — AAOI 11/24 장기공급계약</b>",
        f"• 두 번째 대형 클라우드 고객, 2026.12~2030.12; 최소 구매약정 {amount(2.2, '22억달러')}.",
        f"• 2027년 800G 광트랜시버 {amount(1.5, '15억달러')}; 2028~2029년 레이저 다이오드 {amount(0.7, '7억달러')}.",
        f"• 고객 자본 지원 약정 없음; 공급사가 인증 촉진 일회성 비용 {amount(0.002, '200만달러')} 부담.",
        f"• 고객 예상 수요 {amount(10, '100억달러')} 초과는 미보장 전망; 최소 구매약정과 구분. 계약 조건에 따른 물량 감소 가능.",
        "• 미국산 제품 2027년 1분기부터 출하·연중 확대 약정; 2028년 일부 레이저의 CPO 적용 예상. 실제 설비투자·수율·고객 승인·출하·현금회수 별도 추적.",
        f"• 원화 환산: 1달러={rate:,.2f}원, {html.escape(str(fx['date']))} 기준.",
        links,
    ])


def optical_followup_kind(company: str, title: str, body: str) -> str:
    """Only narrow, explicit new supply/capital milestones, never generic sector news."""
    low = body.lower().split("forward-looking statements", 1)[0]
    heading = title.lower()
    if company == "aaoi":
        if not any(x in low for x in ("transceiver", "laser diode", "optical")):
            return ""
        if any(x in heading for x in ("long-term agreement", "long term agreement", "supply agreement")) and \
                "no commitment of capital" in low and "minimum" in low and "purchase" in low:
            return "new_lta_no_capital"
        if any(x in heading for x in ("amends", "terminates", "cancels", "reduces", "additional purchase commitment")) and \
                any(x in low for x in ("purchase commitment", "supply agreement", "long-term agreement")):
            return "contract_change"
        if any(x in heading for x in ("begins production", "commences production", "starts shipments", "delays production", "delays expansion")) and \
                any(x in low for x in ("manufacturing capacity", "production capacity", "qualification", "shipment")):
            return "capacity_milestone"
    if company == "smtc" and "earnings" in heading and "photonics" in low:
        if ("pull in" in low or "pull-in" in low) and "lead time" in low and "testers" in low and "capacity" in low:
            return "pullin_tester"
    return ""


def optical_followup_candidate(item: dict, today: str) -> tuple:
    url = str(item.get("direct_url") or item.get("link") or "")
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    if parsed.scheme != "https":
        return ()
    if host == "investors.ao-inc.com":
        company = "aaoi"
    elif host in ("www.fool.com", "www.marketbeat.com", "www.earningswhispers.com") and \
            ("semtech" in path or "/smtc/" in path):
        company = "smtc"
    else:
        return ()
    # Require a dated source URL, not a refreshed RSS date on an old story.
    match = re.search(r"(?<!\d)(20\d{2})[-/](\d{2})[-/](\d{2})(?!\d)", path)
    if not match:
        return ()
    issue = "-".join(match.groups())
    if not ("2026-11-25" < issue <= today):
        return ()
    return company, issue, f"https://{host}{parsed.path.rstrip('/')}"


def optical_leadtime_update(previous: dict, today: str, fx: dict, read_body=None, read_feed=None) -> tuple[dict, list[str]]:
    read_body = read_body or optical_source_body
    read_feed = read_feed or read_rss
    record = copy.deepcopy(previous or {})
    seen = set(record.get("seen_event_keys") or [])
    health = copy.deepcopy(record.get("source_health") or {})
    alerts = []
    for key, spec in OPTICAL_EVENT_SOURCES.items():
        if key in seen or today < spec["date"]:
            continue
        official = optical_evidence_group(spec["official"], spec["official_markers"], read_body)
        corroboration = optical_evidence_group(spec["corroboration"], spec["corroboration_markers"], read_body)
        evidence = {"official": official, "corroboration": corroboration, "checked_date": today}
        health[key] = evidence
        if official["status"] != "verified" or corroboration["status"] != "verified":
            continue
        if key.startswith("aaoi|") and not optical_fx_ready(fx):
            evidence["status"] = "fx_unavailable"
            continue
        evidence["status"] = "verified"
        alerts.append(optical_event_notice(key, evidence, fx))
        seen.add(key)  # Candidate only; shared delivery checkpoint owns promotion.
    feed_ok = 0
    feed_failed = 0
    article_failed = 0
    checked_urls = set()
    checked_dates = set()
    followup_labels = {
        "new_lta_no_capital": "신규 장기공급계약에 고객 자본 지원 미약정 명시",
        "contract_change": "공급계약 변경·추가 구매약정 확인 대상",
        "capacity_milestone": "생산·출하·증설 일정의 명시적 변경",
        "pullin_tester": "고객 조기 납품 요청과 검사장비 납기 제약 동시 확인",
    }
    for query in OPTICAL_FOLLOWUP_QUERIES:
        try:
            items = read_feed("bing_web", query)
            feed_ok += 1
        except Exception:
            feed_failed += 1
            continue
        for item in items[:10]:
            candidate = optical_followup_candidate(item, today)
            if not candidate:
                continue
            company, issue, url = candidate
            if url in checked_urls or len(checked_urls) >= 6:
                continue
            checked_urls.add(url)
            try:
                body = read_body(url)
                if not body:
                    raise ValueError("empty source")
            except Exception:
                article_failed += 1
                continue
            title = clean_text(str(item.get("title") or ""))
            kind = optical_followup_kind(company, title, body)
            if not kind:
                continue
            key = f"{company}|{issue}|{kind}"
            checked_dates.add(key)
            if key in seen:
                continue
            # Repeated unchanged pull-in/tester commentary is not a new numeric
            # lead-time observation; the known event already established that signal.
            if kind == "pullin_tester":
                continue
            name = "AAOI" if company == "aaoi" else "셈텍"
            alerts.append("\n".join([
                f"<b>광통신 후속 선행경보 — {name} {issue}</b>",
                f"• {followup_labels[kind]}; 계약 단계·실제 출하·현금부담은 원문 기준 추가 확인.",
                "• 산업 평균 납기 수치와 합산하지 않음.",
                f'• <a href="{html.escape(url, quote=True)}">직접 확인한 발표</a>',
            ]))
            seen.add(key)
    record["seen_event_keys"] = sorted(seen)
    record["source_health"] = health
    record["followup_health"] = {
        "checked_date": today, "feed_success": feed_ok, "feed_failure": feed_failed,
        "article_failure": article_failed, "candidate_count": len(checked_urls),
        "status": "lookup_failed" if not feed_ok else "partial" if feed_failed or article_failed else "checked",
    }
    return record, alerts



# Model-specific NVIDIA procurement reports and consumer allocation rumors
# have different scopes from the seven-component TrendForce weekly benchmark.
GPU_REPORT_DATE = "2026-11-25"
GPU_REPORT_SOURCES = {
    "new_orders": (
        "https://www.trendforce.com/news/2026/11/25/news-nvidia-b300-lead-times-reportedly-hit-40-weeks-rtx-60-may-face-delays-as-memory-supply-tightens/",
        "https://wccftech.com/nvidia-faces-booming-demand-despite-woes-as-b300-lead-times-reportedly-stretch-to-40-weeks-for-new-orders-gb300-buyers-now-face-14-to-26-weeks-says-report/",
        "https://ww2.money-link.com.tw/realtimenews/NewsContent.aspx?PU=1002&SN=6371041001",
    ),
    "gaming_allocation": (
        "https://videocardz.com/newz/nvidia-reportedly-cuts-gaming-gpu-supply-by-another-20-30-for-q4",
        "https://wccftech.com/nvidia-notifies-board-partners-of-20-30-reduction-in-gaming-gpu-supply/",
    ),
}
GPU_OFFICIAL_CONTEXT = "https://investor.nvidia.com/news/press-release-details/2026/NVIDIA-Expands-Commitments-With-Supply-Chain-Partners-to-Support-AI-Infrastructure-Buildout/default.aspx"
GPU_FOLLOWUP_QUERIES = (
    'site:trendforce.com/news NVIDIA (B300 OR GB300 OR Rubin) "new orders" "lead times"',
    'site:trendforce.com/news NVIDIA ("gaming GPU" OR GeForce) (allocation OR supply) (GDDR7 OR "supply reduction")',
)


def gpu_normal_text(body: str) -> str:
    return re.sub(r"\s+", " ", clean_text(body).lower()).translate(
        str.maketrans({"–": "-", "—": "-", "～": "-", "−": "-", "至": "-"}))


def gpu_seed_matches(kind: str, body: str) -> bool:
    low = gpu_normal_text(body)
    if kind == "new_orders":
        # Only accept the known paired ranges, explicitly new orders, and
        # Commercial Times attribution; a maximum in a headline is insufficient.
        if not any(x in low for x in ("commercial times", "china times", "工商時報", "工商时报")):
            return False
        if not (
            re.search(r"\bnew\s+(?:(?:b300|gb300)\s+(?:gpu\s+)?)?orders?\b", low)
            or any(x in low for x in ("新訂單", "新订单", "新單"))
        ):
            return False
        # The English report puts the GB300 name after the range; the
        # Taiwanese copy uses Chinese units on both ends. Do not let the
        # GB300 suffix match the standalone B300 model.
        unit = r"(?:weeks?|周|週)"
        sep = rf"\s*(?:{unit}\s*)?(?:-|to|and)\s*"
        b300 = r"(?<![a-z0-9])b300(?![a-z0-9])"
        gb300 = r"(?<![a-z0-9])gb300(?![a-z0-9])"
        b_range = rf"(?<!\d)26{sep}40\s*{unit}"
        gb_range = rf"(?<!\d)14{sep}26\s*{unit}"
        # Do not attribute a neighbouring model's range to this model.
        model_gap = rf"(?:(?!{b300}|{gb300})[^.!?。；;])"
        b_match = re.search(rf"{b300}{model_gap}{{0,100}}?{b_range}", low)
        gb_match = (
            re.search(rf"{gb300}{model_gap}{{0,85}}?{gb_range}", low)
            or re.search(rf"{gb_range}\s+(?:for|on)\s+(?:the\s+)?{gb300}", low)
        )
        return bool(b_match and gb_match)
    if kind == "gaming_allocation":
        return (
            "board channels" in low
            and bool(re.search(r"\b20\s*%?\s*(?:-|to)\s*30\s*%", low))
            and any(x in low for x in ("gaming gpu", "consumer/gaming gpu", "consumer and gaming gpu"))
            and any(x in low for x in ("cut", "reduc", "fewer"))
            and "november" in low and "january" in low
        )
    return False


def gpu_seed_evidence(kind: str, read_body) -> dict:
    failed, incomplete = [], []
    for url in GPU_REPORT_SOURCES[kind]:
        try:
            body = read_body(url)
            if not isinstance(body, str) or not body.strip():
                raise ValueError("empty source")
        except Exception:
            failed.append(url)
            continue
        if gpu_seed_matches(kind, body):
            return {"status": "report_verified", "source": url, "failed_sources": failed,
                    "incomplete_sources": incomplete,
                    "origin": "Commercial Times / Taiwan ODM" if kind == "new_orders" else "Board Channels via VideoCardz",
                    "official_numeric_confirmation": False}
        incomplete.append(url)
    return {"status": "content_incomplete" if incomplete else "lookup_failed",
            "failed_sources": failed, "incomplete_sources": incomplete}


def gpu_seed_notice(kind: str, proof: dict) -> str:
    url = html.escape(proof["source"], quote=True)
    if kind == "new_orders":
        return "\n".join([
            "<b>GPU 모델별 공급망 납기 경보 — 11/25 대만 ODM 보도</b>",
            "• 신규 주문: B300 26~40주 / GB300 14~26주. 서로 다른 제품·공급계약 기준.",
            "• DGX Station용 GB300 약 26주, RTX Pro 서버·워크스테이션용 26주 이상(공급망 추정).",
            "• 최근 두 분기 신규 프로젝트의 다수는 2027년 2~3분기 이후 인도 예상; 기존 일부 주문은 정상 출하 보도.",
            "• 서버 DRAM 우선 생산에 따른 GDDR7 제약, RTX 60의 기존 2027년 말 양산 목표 지연 가능성. 확정 연기 아님.",
            "• 엔비디아 모델별 공식 납기 아님; TrendForce 11/23 산업 GPU 30~45주와 별도 관리.",
            f'• <a href="{url}">수치 보도(공상시보 인용)</a> / <a href="{GPU_OFFICIAL_CONTEXT}">11/17 공식 공급망 확대 발표(납기 수치 별도)</a>',
        ])
    return "\n".join([
        "<b>게이밍 GPU 공급 배분 선행경보 — 11/25 공급망 보도</b>",
        "• 회계연도 4분기(2026.11~2027.01) 공급 배정량 20~30% 추가 축소 보도.",
        "• Board Channels에서 유래한 동일 보도 계열; 엔비디아 공식 확인, 모델·적용 지역·비교 분모 미확인.",
        "• CEO 복귀와의 인과관계 미확인. 게이밍 GPU 배정량 감소를 전체 GPU 출하 감소로 계산하지 않음.",
        "• 다음 확인: 보드 파트너 배정·GDDR7 공급·실제 소비자용 출하·가격 및 재고.",
        f'• <a href="{url}">공급망 보도</a>',
    ])


def gpu_followup_ranges(body: str) -> dict:
    """Conservative follow-up: paired explicit new-order ranges, not mixed
    product/old-new numbers or undated headlines. Ambiguous bodies stay pending."""
    low = gpu_normal_text(body)
    if not re.search(r"\bnew\s+(?:(?:b300|gb300)\s+(?:gpu\s+)?)?orders?\b", low) or not re.search(r"\bnvidia\b", low):
        return {}
    if not any(x in low for x in ("commercial times", "china times", "taiwanese odm", "supply chain sources", "supply-chain sources")):
        return {}
    # No previous/historical ranges allowed in the same matched clause.
    result = {}
    for name in ("B300", "GB300"):
        matches = set()
        pattern = rf"\b{name.lower()}\b(?P<context>[^.!?;]{{0,85}}?)\b(?P<a>\d{{1,2}})\s*(?:-|to)\s*(?P<b>\d{{1,2}})\s*weeks?\b"
        for m in re.finditer(pattern, low):
            # "ranges from 26 to 40 weeks" introduces one current range;
            # a preceding old/from-to comparison remains disallowed.
            ctx = re.sub(r"\bfrom\s*$", "", m.group("context"))
            if re.search(r"\b(?:gb300|b300|dgx station|previously|prior|old|formerly|from)\b", ctx):
                continue
            a,b = int(m.group("a")),int(m.group("b"))
            if 1 <= a <= b <= 99:
                matches.add((a,b))
        if len(matches) != 1:
            return {}
        result[name] = list(next(iter(matches)))
    return result


def gpu_followup_url(item: dict, today: str) -> tuple:
    raw = str(item.get("direct_url") or item.get("link") or "")
    parsed = urlparse(raw)
    if parsed.scheme != "https" or parsed.hostname not in ("www.trendforce.com", "trendforce.com"):
        return ()
    match = re.match(r"/news/(20\d{2})/(\d{2})/(\d{2})/", parsed.path)
    if not match:
        return ()
    date = "-".join(match.groups())
    if not GPU_REPORT_DATE < date <= today:
        return ()
    return date, f"https://{parsed.hostname}{parsed.path.rstrip('/')}/"


def gpu_report_update(previous: dict, today: str, read_body=None, read_feed=None) -> tuple[dict, list[str]]:
    read_body = read_body or optical_source_body
    read_feed = read_feed or read_rss
    record = copy.deepcopy(previous or {})
    seen = set(record.get("seen_event_keys") or [])
    health = copy.deepcopy(record.get("source_health") or {})
    metrics = copy.deepcopy(record.get("observations") or {})
    alerts = []
    if today < GPU_REPORT_DATE:
        return record, alerts
    for kind in GPU_REPORT_SOURCES:
        key = f"nvidia|{GPU_REPORT_DATE}|{kind}"
        if key in seen:
            continue
        proof = gpu_seed_evidence(kind, read_body)
        proof["checked_date"] = today
        health[key] = proof
        if proof["status"] != "report_verified":
            continue
        if kind == "new_orders":
            metrics[kind] = {"as_of": GPU_REPORT_DATE, "B300": [26,40], "GB300": [14,26],
                             "scope": "new_orders", "source": proof["source"],
                             "official_numeric_confirmation": False}
        else:
            metrics[kind] = {"as_of": GPU_REPORT_DATE, "cut_pct": [20,30],
                             "period": "2026-11/2027-01", "scope": "gaming_allocation_report",
                             "source": proof["source"], "official_numeric_confirmation": False}
        alerts.append(gpu_seed_notice(kind, proof))
        seen.add(key)  # pending state only; existing delivery transaction promotes after acknowledgement.
    ok = failed = body_failed = incomplete = 0
    urls = {}
    for query in GPU_FOLLOWUP_QUERIES:
        try:
            items = read_feed("bing_web", query)
            ok += 1
        except Exception:
            failed += 1
            continue
        for item in items[:12]:
            candidate = gpu_followup_url(item, today)
            if candidate:
                date,url = candidate
                urls[url] = date
    prior = metrics.get("new_orders") or {}
    if prior and f"nvidia|{GPU_REPORT_DATE}|new_orders" in seen:
        # Process chronologically; never advance a metric from stale or
        # incomplete data, and collapse syndicated repetitions by value.
        for url,date in sorted(urls.items(), key=lambda x:(x[1],x[0]))[-6:]:
            if date <= str(prior.get("as_of") or ""):
                continue
            try:
                body = read_body(url)
                if not body:
                    raise ValueError("empty")
            except Exception:
                body_failed += 1
                continue
            current = gpu_followup_ranges(body)
            if not current:
                incomplete += 1
                continue
            before = {n:prior.get(n) for n in ("B300","GB300")}
            if current == before:
                continue
            fingerprint = "|".join(f"{n}:{'-'.join(map(str,current[n]))}" for n in ("B300","GB300"))
            key = f"nvidia|{date}|new_orders|{fingerprint}"
            if key in seen:
                continue
            def span(v):
                return "~".join(map(str,v))+"주" if isinstance(v,list) else "미확인"
            alerts.append("\n".join([
                f"<b>GPU 모델별 신규 주문 납기 후속 변화 — {date} 공급망 보도</b>",
                *[f"• {n}: {span(before[n])} → {span(current[n])}" for n in current if current[n]!=before[n]],
                "• 신규 주문의 보도상 범위 비교; 공식 납기·산업 평균·실제 출하와 분리.",
                f'• <a href="{html.escape(url, quote=True)}">후속 보도</a>',
            ]))
            seen.add(key)
            prior = {"as_of":date,**current,"scope":"new_orders","source":url,"official_numeric_confirmation":False}
            metrics["new_orders"] = prior
    record["seen_event_keys"] = sorted(seen)
    record["source_health"] = health
    record["observations"] = metrics
    record["followup_health"] = {
        "checked_date":today,"feed_success":ok,"feed_failure":failed,
        "article_failure":body_failed,"content_incomplete":incomplete,"candidate_count":len(urls),
        "status":"lookup_failed" if not ok else "partial" if failed or body_failed or incomplete else "checked",
    }
    return record, alerts



# Equipment and upstream components use months, not the weekly ABF product clock.
FCBGA_EQUIPMENT_DATE = "2026-11-25"
FCBGA_EQUIPMENT_SOURCES = (
    "https://www.etnews.com/20261125000352",
    "https://en.etnews.com/20261126200009",
    "https://www.trendforce.com/news/2026/11/26/news-fc-bga-equipment-lead-times-reportedly-jump-fivefold-to-30-months-amid-surging-ai-substrate-demand/",
)
FCBGA_EQUIPMENT_QUERIES = (
    'site:etnews.com "FC-BGA" 장비 납기 개월',
    'site:trendforce.com/news "FC-BGA" equipment "lead times" months',
)


def fcbga_equipment_pair(body: str) -> tuple:
    """Accept only explicit before/after month pairs for some FC-BGA production equipment."""
    low = clean_text(body).lower()
    clauses = re.split(r"(?<=[.!?。！？；;])\s*", low)
    num = r"(?:\d{1,2}|six)"
    month = r"\s*months?\b"
    approx = r"(?:around|about|approximately|roughly|nearly|up to|as much as)?\s*"
    patterns = (
        rf"\bfrom\s+{approx}(?P<a>{num}){month}[^.!?;]{{0,100}}?\bto\s+{approx}(?P<b>{num}){month}",
        rf"(?<!\w)(?P<a>{num}){month}[^.!?;]{{0,125}}?\bnow\b[^.!?;]{{0,70}}?(?P<b>{num}){month}",
        r"(?<!\d)(?P<a>\d{1,2})\s*개월\s*(?:안팎|가량|정도)?\s*(?:이면\s*)?(?:납품받을\s*수\s*있던\s*장비를|에서|대비)\s*(?:약|최대|현재)?\s*(?P<b>\d{1,2})\s*개월[^.!?。;]{0,55}(?:기다려|늘어|늘었|증가|줄어|줄었|감소|단축|연장|걸린)",
    )
    found = set()
    for i, clause in enumerate(clauses):
        if not re.search(r"\bequipment\b|장비", clause):
            continue
        if re.search(r"japanese.{0,45}components|일본산.{0,35}부품|서보모터|servo motors?|controllers?|드라이버|정밀모터", clause):
            continue
        if re.search(r"expected to|may (?:rise|reach|increase|decrease)|could (?:rise|reach|increase|decrease)|전망|예상|가능성", clause):
            continue
        context = " ".join(clauses[max(0,i-1):i+1])
        if not (re.search(r"fc\s*[-–]?\s*bga", context)
                and re.search(r"\b(?:some|certain)\b|일부", context)
                and re.search(r"lead times?|납기|납품받", context)
                and re.search(r"substrate|기판", context)):
            continue
        for pattern in patterns:
            for m in re.finditer(pattern, clause):
                a,b = (6 if v == "six" else int(v) for v in (m["a"], m["b"]))
                if 1 <= a <= 99 and 1 <= b <= 99 and a != b:
                    found.add((a,b))
    return next(iter(found)) if len(found)==1 else ()


def fcbga_parts_months(body: str) -> int | None:
    low = clean_text(body).lower()
    if not re.search(r"fc\s*[-–]?\s*bga", low):
        return None
    found = set()
    for clause in re.split(r"(?<=[.!?。！？；;])\s*", low):
        if not (re.search(r"japanese(?:-made)?[^.!?;]{0,60}components|일본산[^.!?;]{0,35}부품", clause)
                and re.search(r"readily available|immediate purchase|당장 구매|즉시 구매|바로 구매", clause)
                and re.search(r"procure|wait|기다려|조달", clause)):
            continue
        if re.search(r"expected to|may (?:rise|reach|increase)|could (?:rise|reach|increase)|전망|예상|가능성", clause):
            continue
        for m in re.finditer(r"(?<!\w)(\d{1,2}|six)\s*months?\b|(?<!\d)(\d{1,2})\s*개월|(반년)", clause):
            v = next(x for x in m.groups() if x is not None)
            n = 6 if v in ("six", "반년") else int(v)
            if 1 <= n <= 99:
                found.add(n)
    return next(iter(found)) if len(found)==1 else None


def fcbga_equipment_url(raw: str, today: str) -> tuple:
    parsed=urlparse(raw)
    if parsed.scheme!="https" or parsed.username or parsed.password:
        return ()
    host=parsed.hostname
    if host in ("www.etnews.com","etnews.com","en.etnews.com"):
        m=re.fullmatch(r"/(20\d{2})(\d{2})(\d{2})\d{6}/?", parsed.path)
    elif host in ("www.trendforce.com","trendforce.com"):
        m=re.fullmatch(r"/news/(20\d{2})/(\d{2})/(\d{2})/[^/]+/?", parsed.path)
    else:
        return ()
    if not m:
        return ()
    date="-".join(m.groups())
    return (date, f"https://{host}{parsed.path}") if FCBGA_EQUIPMENT_DATE<=date<=today else ()


def fcbga_equipment_update(previous: dict, today: str, read_body=None, read_feed=None) -> tuple[dict,list[str]]:
    read_body=read_body or optical_source_body
    read_feed=read_feed or read_rss
    record=copy.deepcopy(previous or {})
    seen=set(record.get("seen_event_keys") or [])
    obs=copy.deepcopy(record.get("observations") or {})
    evidence=copy.deepcopy(record.get("seed_evidence") or {})
    alerts=[]
    if today<FCBGA_EQUIPMENT_DATE:
        return record, alerts
    eq="fcbga|2026-11-25|equipment|6-to-30-months"
    part="fcbga|2026-11-25|japanese-parts|immediate-to-6-months"
    missing={eq,part}-seen
    if missing:
        failed=[]; incomplete=[]
        for url in FCBGA_EQUIPMENT_SOURCES:
            try:
                body=read_body(url)
                if not isinstance(body,str) or not body.strip():
                    raise ValueError("empty source")
            except Exception:
                failed.append(url); continue
            low=clean_text(body).lower()
            matched=False
            link=f'<a href="{html.escape(url,quote=True)}">보도 근거</a> (전자신문 원출처 계열)'
            if eq in missing and fcbga_equipment_pair(body)==(6,30):
                obs["equipment"]={"as_of":FCBGA_EQUIPMENT_DATE,"normal_months":6,"reported_months":30,"scope":"some_fcbga_production_equipment","source":url,"official_numeric_confirmation":False}
                lines=["<b>FC-BGA 생산장비 납기 급등 — 11/25 전자신문 보도</b>", "• 일부 가공장비: 약 6개월 → 약 30개월(+24개월, 5배). 전체 장비 평균·기판 납기 아님."]
                if all(re.search(p,low) for p in (r"letters of intent|\blois?\b|구매의향서",r"advance payments?|선수금|선급금")):
                    lines.append("• 구매의향서·선급금으로 장비 선점 시도. 정식 발주·공급 확약·실제 장비 인도와 구분.")
                if all(re.search(p,low) for p in (r"bonding|접합",r"cutting|절단",r"metallization|금속화")):
                    lines.append("• 접합·절단·금속화 장비군 공급 제약; 개별 모델의 30개월 납기는 미확인.")
                lines.extend(["• 후속 확인: 장비 반입·검수·양산 일정. 기존 발주분에 신규 보도 납기를 일괄 적용하지 않음.",link])
                alerts.append("\n".join(lines)); seen.add(eq); missing.remove(eq); evidence[eq]=url; matched=True
            if part in missing and fcbga_parts_months(body)==6:
                obs["japanese_parts"]={"as_of":FCBGA_EQUIPMENT_DATE,"prior":"immediate_purchase","reported_months":6,"scope":"unspecified_japanese_parts_for_fcbga_equipment","source":url,"official_numeric_confirmation":False}
                lines=["<b>FC-BGA 상류 부품 조달 병목 — 동일 보도</b>","• 일부 일본산 장비 부품: 즉시 구매 가능 → 약 6개월 조달. 완성 장비 30개월과 별도."]
                if all(re.search(p,low) for p in (r"precision motors?|정밀모터",r"servo motors?|서보모터",r"controllers?|컨트롤러")):
                    lines.append("• 정밀모터·구동부품·서보모터·제어기 등; 특정 부품사·계약·부품별 납기 미확인.")
                alerts.append("\n".join(lines+[link])); seen.add(part); missing.remove(part); evidence[part]=url; matched=True
            if not matched: incomplete.append(url)
            if not missing: break
        record["seed_health"]={"checked_date":today,"failed_sources":failed,"incomplete_sources":incomplete,"status":"verified" if not missing else "partial" if {eq,part}&seen else "content_incomplete" if incomplete else "lookup_failed"}
    ok=failed=bad=0; urls={}
    for query in FCBGA_EQUIPMENT_QUERIES:
        try:
            items=read_feed("bing_web",query); ok+=1
        except Exception:
            failed+=1; continue
        for item in items[:10]:
            candidate=fcbga_equipment_url(str(item.get("link") or ""),today)
            if candidate:
                date,url=candidate
                if date>FCBGA_EQUIPMENT_DATE and url not in FCBGA_EQUIPMENT_SOURCES:
                    urls[url]=date
    candidates={}
    for url,date in sorted(urls.items(),key=lambda x:(x[1],x[0]))[-6:]:
        if not any(date>str(v.get("as_of","")) for v in obs.values()): continue
        try:
            body=read_body(url)
            if not isinstance(body,str) or not body.strip(): raise ValueError("empty source")
        except Exception:
            bad+=1; continue
        pair=fcbga_equipment_pair(body); months=fcbga_parts_months(body)
        if not pair and not months: bad+=1; continue
        for kind,value in (("equipment",pair),("japanese_parts",months)):
            if value and kind in obs and date>obs[kind]["as_of"]:
                candidates.setdefault((date,kind),{})[value]=url
    for (date,kind),values in sorted(candidates.items()):
        if len(values)!=1: bad+=1; continue
        value,url=next(iter(values.items())); prior=obs[kind]; new=value[1] if kind=="equipment" else value
        if new==prior["reported_months"]: continue
        if kind=="equipment" and value[0] not in (prior["reported_months"],prior["normal_months"]): bad+=1; continue
        key=f"fcbga|{date}|{kind}|{new}-months"
        if key in seen: continue
        label="일부 기판 가공장비" if kind=="equipment" else "일부 일본산 장비 부품"
        alerts.append("\n".join([f"<b>FC-BGA 공급망 후속 납기 보도 — {date}</b>",f'• {label}: 직전 확인 보도 약 {prior["reported_months"]}개월 → 이번 보도 약 {new}개월.', "• 동일 모델·부품·공급사·계약 기준 확인 전. 산업 평균 기판 납기와 합산하지 않음.",f'<a href="{html.escape(url,quote=True)}">후속 보도</a>']))
        obs[kind]={**prior,"as_of":date,"reported_months":new,"source":url}; seen.add(key)
    record["seen_event_keys"]=sorted(seen); record["observations"]=obs; record["seed_evidence"]=evidence
    record["followup_health"]={"checked_date":today,"feed_success":ok,"feed_failure":failed,"candidate_count":len(urls),"article_failure_or_ambiguous":bad,"status":"lookup_failed" if not ok else "partial" if failed or bad else "checked"}
    # Candidate keys only: existing receipt transaction promotes them after acknowledgement.
    return record,alerts


# Supplier-channel observations: separate from TrendForce industry/model ranges.
UPSTATION_SOURCE = "https://ai.upstation.io/"
UPSTATION_REQUIRED = {
    ("nvidia_quote", "2026-10-13"), ("quick_ship", "2026-10-16"),
    ("price_direction", "2026-10-22"), ("oem_deposit", "2026-11-03"),
}


def upstation_events(body: str, today: str) -> tuple[list[dict], int]:
    low = clean_text(body).lower().translate(str.maketrans({"–":"-", "—":"-", "‑":"-"}))
    parts = re.split(r"(?<!\d)(20\d{2}-\d{2}-\d{2})\s*:\s*", low)
    found = {}
    def add(kind, date, value, published):
        if "2026-10-01" <= date <= published <= today:
            key = (kind, date)
            item = {"kind":kind, "date":date, "published":published, "value":value}
            found.setdefault(key, {})[json.dumps(value, sort_keys=True)] = item
    for i in range(1,len(parts)-1,2):
        published, note = parts[i], parts[i+1][:3600]
        if not "2026-10-01" <= published <= today:
            continue
        heading = note[:100]
        if heading.startswith(("hgx lead times", "nvidia quick-ship", "nvidia gpu order terms")):
            for m in re.finditer(r"nvidia quoted (?:about )?(\d{1,2}) weeks? for b300 and (\d{1,2})\s*-\s*(\d{1,2}) weeks? for b200 on (20\d{2}-\d{2}-\d{2})",note):
                b300, lo, hi = map(int,m.groups()[:3])
                if 1<=b300<=99 and 1<=lo<=hi<=99:
                    add("nvidia_quote",m[4],{"B300_weeks":b300,"B200_weeks":[lo,hi]},published)
            if ("8-12 week b300 band is gone for new orders" in note and
                re.search(r"suppliers said on 2026-10-16 that lead times had been 30-32 weeks since nvidia closed the quick-ship lane",note)):
                add("quick_ship","2026-10-16",{"status":"closed","prior_weeks":[8,12],"reported_weeks":[30,32]},published)
            if re.search(r"\bnvidia (?:has )?reopened (?:the )?quick-ship lane for b300\b",note):
                add("quick_ship",published,{"status":"reopened"},published)
            if re.search(r"\bnvidia (?:has )?closed (?:the )?quick-ship lane for b300\b",note):
                add("quick_ship",published,{"status":"closed"},published)
            for m in re.finditer(r"\bnvidia (?:has moved oems to|(?:now )?requires oems to pay) (?:about |approximately )?(\d{1,3})\s*% upfront on gpu orders\b",note):
                pct=int(m[1])
                if 0<=pct<=100:
                    add("oem_deposit",published,{"pct":pct,"scope":"nvidia_gpu_orders_to_oems"},published)
        elif heading.startswith("price direction:"):
            m=re.search(r"(?:a )?system builder reported (?:large |significant )?b200 and b300 price (increases|decreases) across the industry the week of (20\d{2}-\d{2}-\d{2})",note)
            if m:
                direction="up" if m[1]=="increases" else "down"
                value={"direction":direction,"scope":"system_builder_report"}
                if "an oem priced q2 2027 b300 lots slightly higher on material costs" in note:
                    value["q2_2027_material_cost_quote"]=True
                if m[2]!="2026-10-22" or value.get("q2_2027_material_cost_quote"):
                    add("price_direction",m[2],value,published)
    conflicts=sum(len(values)>1 for values in found.values())
    events=[next(iter(values.values())) for values in found.values() if len(values)==1]
    return sorted(events,key=lambda item:(item["date"],item["kind"])),conflicts


def upstation_notice(item: dict, prior: dict | None) -> str:
    d,v=item["date"],item["value"]
    prefix=f"• {d}: "
    kind=item["kind"]
    if kind=="nvidia_quote":
        return prefix+f'공급망 조사상 NVIDIA 견적 B300 약 {v["B300_weeks"]}주, B200 {v["B200_weeks"][0]}~{v["B200_weeks"][1]}주.'
    if kind=="quick_ship":
        if v.get("reported_weeks"):
            return prefix+"공급업체는 신속 출하 경로 종료, 기존 8~12주 → 30~32주라고 설명. 당초 2027년 1월 종료 예정이라는 안내와 실제 경로 종료 보고를 구분."
        return prefix+("B300 신속 출하 경로 재개 보도." if v["status"]=="reopened" else "B300 신속 출하 경로 종료 보도.")
    if kind=="price_direction":
        line=prefix+"시스템 제조업체의 B200·B300 가격 "+("상승" if v["direction"]=="up" else "하락")+" 보고; 인상률·전체 시장 평균 미공개."
        if v.get("q2_2027_material_cost_quote"):
            line+=" 일부 OEM 2027년 2분기 B300 출하분 원재료비 반영 상향 견적."
        return line
    old=prior.get("value",{}).get("pct") if prior else None
    amount=f"약 {v['pct']}%" if old is None else f"약 {old}% → 약 {v['pct']}%"
    return prefix+f"NVIDIA→OEM GPU 주문 선급금 {amount} (UpStation 조사, 모든 최종 고객 결제조건 아님)."


def upstation_update(previous: dict, today: str, read_body=None) -> tuple[dict,list[str]]:
    record=copy.deepcopy(previous or {})
    history=copy.deepcopy(record.get("history") or {})
    latest=copy.deepcopy(record.get("latest") or {})
    if today<"2026-11-30":
        return record,[]
    read_body=read_body or optical_source_body
    try:
        body=read_body(UPSTATION_SOURCE)
        if not isinstance(body,str) or not body.strip():
            raise ValueError("empty source")
    except Exception as exc:
        record["source_health"]={"status":"lookup_failed","checked_date":today,"error_type":type(exc).__name__}
        return record,[]
    events,conflicts=upstation_events(body,today)
    lines=[]
    for item in events:
        kind,date,v=item["kind"],item["date"],item["value"]
        key=f"upstation|{kind}|{date}"
        old=history.get(key)
        if old:
            if old["value"]!=v: conflicts+=1
            continue
        prior=latest.get(kind)
        # Backfill missing historical facts without rolling back the newest signal.
        if prior and date<=prior["date"]:
            if (kind,date) in UPSTATION_REQUIRED:
                history[key]=item
                lines.append(upstation_notice(item,None))
            continue
        history[key]=item
        latest[kind]=item
        if not prior or prior["value"]!=v:
            lines.append(upstation_notice(item,prior))
    missing=sorted(f"{kind}|{date}" for kind,date in UPSTATION_REQUIRED if f"upstation|{kind}|{date}" not in history)
    record["history"]=history
    record["latest"]=latest
    record["source_health"]={"status":"content_incomplete" if not events else "partial" if missing or conflicts else "checked","checked_date":today,"events_found":len(events),"missing_baseline_events":missing,"conflicts":conflicts,"source":UPSTATION_SOURCE}
    if not lines:
        return record,[]
    notice=["<b>B300 조달 조건·납기 선행경보 — UpStation 날짜별 조사 보강</b>",*lines,"• 공급업체 견적·조사 기준(공식 계약조건 아님). 산업 평균/11월 25일 TrendForce 신규 주문 납기와 분리; 특정 재고·배정 물량은 더 빠를 수 있음.",f'<a href="{UPSTATION_SOURCE}">UpStation 날짜별 시장 메모</a>']
    # The shared delivery transaction promotes the candidate history only after acknowledgement.
    return record,["\n".join(notice)]



def main(include_optical_signals: bool = False, image_report: bool = False) -> None:
    now = datetime.now(ZoneInfo("Asia/Seoul"))
    state = load_json(STATE_PATH)
    pending = load_json(PENDING_PATH)
    # An isolated/rerun invocation may not have the earlier Rubin collector's
    # pending file. Preserve the full existing production state in that case;
    # do not overwrite Telegram receipts or unrelated HBM modules with {}.
    # When upstream has already created pending, its updated values take priority.
    if not pending and state:
        pending = copy.deepcopy(state)
    raw_previous = repair_bad_initial_state(state.get("ai_component_leadtime") or copy.deepcopy(BASELINE))
    raw_previous_components = copy.deepcopy(raw_previous.get("components") or BASELINE["components"])
    weekly_002_previous, repaired_status_names = repair_weekly_002_state(raw_previous)
    weekly_002_components = copy.deepcopy(weekly_002_previous.get("components") or BASELINE["components"])
    weekly_004_previous, repaired_004_components, repaired_004_signals = repair_weekly_004_state(weekly_002_previous)
    before_006 = copy.deepcopy(weekly_004_previous.get("components") or BASELINE["components"])
    after_006, repaired_006_components = repair_weekly_006_state(weekly_004_previous)
    previous, repaired_008_components = repair_weekly_008_state(after_006)
    previous_components = previous.get("components") or BASELINE["components"]
    seen_urls = set(previous.get("seen_urls") or [])

    candidates: list[dict] = []
    errors: list[str] = []
    source_health = {"rss_success_count": 0, "rss_failure_count": 0,
                     "primary_feed_status": "not_checked", "source_observation": "not_checked"}
    cutoff = now - timedelta(days=21)
    official_011_body_verified = False

    for kind, query in SEARCHES:
        try:
            items = read_rss(kind, query)
        except Exception as exc:
            source_health["rss_failure_count"] += 1
            if kind == "trendforce_feed":
                source_health["primary_feed_status"] = "lookup_failed"
            errors.append(f"{kind}: {type(exc).__name__}: {exc}")
            continue
        source_health["rss_success_count"] += 1
        if kind == "trendforce_feed":
            source_health["primary_feed_status"] = "checked"
        for item in items:
            direct = candidate_url(item)
            if not direct:
                continue
            base_text = f"{item.get('title','')} {item.get('description','')}"
            if not is_trendforce_source(direct, base_text):
                continue
            dt = None
            if item.get("published_at_kst"):
                try:
                    dt = datetime.fromisoformat(item["published_at_kst"])
                except Exception:
                    pass
            if dt is not None and dt < cutoff:
                continue
            body = article_text(direct)
            if (direct.split("?")[0].rstrip("/") == WEEKLY_011_IMAGE_LOCK["source"]
                    and weekly_011_summary_verified(body)):
                official_011_body_verified = True
            full_text = clean_text(f"{base_text} {body}")
            is_official_010 = (
                direct.split("?")[0].rstrip("/") == WEEKLY_010_MLCC_LOCK["source"]
                and "mlcc" in full_text.lower()
                and "very tight" in full_text.lower()
            )
            if not is_relevant(full_text) and not is_official_010:
                continue
            # A complete publisher table takes priority over loosely matched teaser/prose statuses.
            publisher_rows = complete_publisher_weekly_rows(direct, body)
            components = copy.deepcopy(publisher_rows) if publisher_rows else extract_components(full_text)
            if (direct.split("?")[0].rstrip("/") == WEEKLY_011_IMAGE_LOCK["source"]
                    and not publisher_rows):
                # The free teaser contains narrative and partial numbers, not the
                # complete structured table. Do not infer a new per-part lead time
                # from a generic "up to 56 weeks" reference or emit a signal-only
                # alert for the unchanged official week.
                components = {}
            if direct.rstrip("/").endswith("weekly-radar-003"):
                cpu = components.setdefault("CPU", {})
                cpu.setdefault("status", "Tight")
                cpu.setdefault("current", "25-30")
                cpu.setdefault("balanced", "16-20")
            if direct.rstrip("/").endswith("weekly-radar-004"):
                # The 10/5 source is image-led; use the directly transcribed seven-row table
                # instead of allowing a partial HTML/index parse to inherit stale prior values.
                components = copy.deepcopy(WEEKLY_004_LOCK["components"])
            if direct.rstrip("/") == WEEKLY_006_LOCK["source"]:
                # The 10/19 screenshot shows all seven complete rows. Narrative snippets
                # must NOT downgrade HDD from Very Tight to Tight while 50 weeks holds.
                components = copy.deepcopy(WEEKLY_006_LOCK["components"])
            if direct.rstrip("/") == WEEKLY_008_LOCK["source"]:
                components = copy.deepcopy(WEEKLY_008_LOCK["components"])
            signals = extract_signals(full_text, direct)
            if direct.split("?")[0].rstrip("/") == WEEKLY_011_IMAGE_LOCK["source"]:
                signals = {}  # policy interpretation is stored as context, not a new lead-time delta
            candidates.append(
                {
                    **item,
                    "direct_url": direct,
                    "full_text": full_text,
                    "components": components,
                    "publisher_complete_rows": publisher_rows,
                    "signals": signals,
                    "nand_controller_direct_constraint": extract_nand_controller_direct_constraint(full_text),
                    "score": source_score(direct, components, full_text) + len(signals) * 3,
                }
            )

    candidates.sort(key=candidate_sort_key, reverse=True)
    best = candidates[0] if candidates else None

    previous_signals = previous.get("signals") or BASELINE.get("signals") or {}
    latest_components = copy.deepcopy(previous_components)
    latest_signals = copy.deepcopy(previous_signals)
    latest_source = previous.get("source") or BASELINE["source"]
    latest_source_kind = str(previous.get("source_kind") or "")
    latest_as_of = previous.get("as_of") or BASELINE_DATE
    previous_chain = previous.get("memory_storage_chain") or {}
    controller_direct_confirmed = bool(previous_chain.get("nand_controller_direct_constraint_confirmed"))
    notify_text = ""
    if repaired_status_names:
        notify_text = build_status_correction_alert(
            raw_previous_components,
            weekly_002_components,
            repaired_status_names,
            str(weekly_002_previous.get("source") or BASELINE["source"]),
        )
    if repaired_004_components or repaired_004_signals:
        correction = build_weekly_004_correction_alert(
            weekly_002_components,
            weekly_004_previous.get("components") or BASELINE["components"],
            repaired_004_components,
            repaired_004_signals,
        )
        notify_text = (notify_text.rstrip() + "\n\n" + correction.strip()).strip() + "\n" if notify_text else correction
    if repaired_006_components:
        correction = build_weekly_006_correction_alert(before_006, after_006.get("components") or BASELINE["components"], repaired_006_components)
        notify_text = (notify_text.rstrip() + "\n\n" + correction.strip()).strip() + "\n" if notify_text else correction
    if repaired_008_components:
        fix = build_weekly_008_correction_alert(repaired_008_components)
        notify_text = (notify_text.rstrip()+"\n\n"+fix.strip()).strip()+"\n" if notify_text else fix
    new_seen = set(seen_urls)

    if best:
        url = best.get("direct_url") or ""
        published = best.get("published_at_kst") or ""
        if url:
            new_seen.add(url)
        extracted = best.get("components") or {}
        extracted_signals = best.get("signals") or {}
        candidate_controller_direct = bool(best.get("nand_controller_direct_constraint"))
        merged, evidence = merge_verified_weekly_components(previous_components, extracted)

        merged_signals = copy.deepcopy(previous_signals)
        merged_signals.update({k: v for k, v in extracted_signals.items() if v})
        changed = changed_components(previous_components, merged)
        changed_signals = [
            name for name, value in extracted_signals.items()
            if value and str(previous_signals.get(name) or "") != str(value)
        ]
        published_date = published[:10] if published else ""
        previous_as_of = str(previous.get("as_of") or BASELINE_DATE)
        is_new_url = bool(url and url not in seen_urls)
        is_new_release = bool(published_date and published_date > previous_as_of)
        if candidate_controller_direct and (is_new_url or is_new_release):
            controller_direct_confirmed = True
        exact_weekly_signal = (
            "current vs balanced" in (best.get("full_text") or "").lower()
            or "six ai infrastructure components" in (best.get("full_text") or "").lower()
            or "weekly radar" in (best.get("title") or "").lower()
        )

        # A new report title/date is not a newly parsed numeric table.
        # Keep the last verified numeric as_of so a later recovered image
        # from the SAME weekly issue can still promote real current leads.
        if is_new_release and changed:
            fresh_alert = build_alert(
                previous_components,
                merged,
                changed,
                url,
                published,
                signal_only=False,
                signals=merged_signals,
                changed_signals=[
                    name for name in ("CPU", "GPU", "DRAM", "NAND(eSSD)", "HDD", "ABF", "MLCC")
                    if name in extracted_signals
                ],
                evidence=evidence,
            )
            notify_text = (notify_text.rstrip() + "\n\n" + fresh_alert.strip()).strip() + "\n" if notify_text else fresh_alert
            latest_components = merged
            latest_signals = merged_signals
            latest_source = url or latest_source
            latest_as_of = published_date
            latest_source_kind = (
                "발행사 직접 조회 전체 구조화 표"
                if best.get("publisher_complete_rows") == merged
                else "이번 주 확인 가능한 제공 텍스트에서 변경 항목 추출; 전체 표 직접 확인 여부 미확인"
            )
        elif (is_new_release and not changed and not changed_signals
              and best.get("publisher_complete_rows") == previous_components):
            # Complete unchanged future issues advance the numeric vintage silently;
            # a teaser/partial table can never impersonate a complete observation.
            latest_as_of = published_date
            latest_source = url
            latest_source_kind = "발행사 직접 조회 전체 구조화 표 7개 품목 일치; 신규 수치 변화 없음"
        elif is_new_release and is_new_url and exact_weekly_signal and changed_signals:
            # Distinct material narrative, but not an independently checked
            # current lead-time table. Notify once; keep the numeric baseline.
            fresh_alert = build_alert(
                previous_components,
                merged,
                [],
                url,
                published,
                signal_only=True,
                signals=extracted_signals,
                changed_signals=[
                    name for name in ("CPU", "GPU", "DRAM", "NAND(eSSD)", "HDD", "ABF", "MLCC")
                    if name in extracted_signals
                ],
                evidence=evidence,
            )
            notify_text = (notify_text.rstrip() + "\n\n" + fresh_alert.strip()).strip() + "\n" if notify_text else fresh_alert
            latest_signals = merged_signals
            # Preserve latest_as_of and latest_source until metric evidence is found.
        # A headline alone, with neither new numeric facts nor distinct
        # material signals, does not generate a repetitive status-only alert.

    # This user-provided image is stronger evidence for its 7 visible rows
    # than an old 11/2 article, but never an excuse to fabricate a live URL.
    image_update = weekly_009_image_upgrade(
        previous, latest_as_of, latest_source, latest_components,
        now.date().isoformat(),
    )
    if image_update is not None:
        image_alert = build_weekly_009_image_alert(
            previous_components, image_update["components"],
            correction=(str(previous.get("as_of") or "") == WEEKLY_009_IMAGE_LOCK["as_of"]),
        )
        notify_text = (
            notify_text.rstrip() + "\n\n" + image_alert.strip()
        ).strip() + "\n" if notify_text else image_alert
        latest_components = image_update["components"]
        latest_as_of = image_update["as_of"]
        latest_source = image_update["source"]
        latest_source_kind = image_update["source_kind"]

    # If the same week's full publisher table becomes readable, reconcile all
    # seven complete rows before promoting its URL, without a second alert.
    if best and latest_source == WEEKLY_009_IMAGE_LOCK["source"]:
        candidate_url_value = str(best.get("direct_url") or "")
        publisher_rows = best.get("components") or {}
        if (
            source_tier(candidate_url_value) == 3
            and "/weekly-radar-" in candidate_url_value
            and str(best.get("published_at_kst") or "")[:10] == WEEKLY_009_IMAGE_LOCK["as_of"]
            and all(
                all((publisher_rows.get(name) or {}).get(field) for field in ("status", "current", "balanced"))
                and canonical_component(publisher_rows[name]) == canonical_component(expected)
                for name, expected in WEEKLY_009_IMAGE_LOCK["components"].items()
            )
        ):
            latest_source = candidate_url_value
            latest_source_kind = "발행사 해당 주차 원문 7개 행과 사용자 제공 이미지 일치"

    # The free public Weekly Radar 010 summary is qualitative. Upgrade the
    # separately verified 40-week MLCC reading without reclassifying other rows.
    issuer_010_verified = any(
        row.get("direct_url", "").split("?")[0].rstrip("/") == WEEKLY_010_MLCC_LOCK["source"]
        and "very tight" in str(row.get("full_text") or "").lower()
        for row in candidates
    )
    mlcc_010 = weekly_010_mlcc_upgrade(
        previous, latest_as_of, latest_components, now.date().isoformat(),
        issue_verified=issuer_010_verified,
    )
    if mlcc_010 is not None:
        notice = build_weekly_010_mlcc_alert(previous_components, mlcc_010["components"])
        notify_text = (
            notify_text.rstrip() + "\n\n" + notice.strip()
        ).strip() + "\n" if notify_text else notice
        latest_components = mlcc_010["components"]
        latest_as_of = mlcc_010["as_of"]
        latest_source = mlcc_010["source"]
        latest_source_kind = mlcc_010["source_kind"]
        new_seen.add(latest_source)

    # User-supplied table is an exact seven-row observation. Record its dated
    # unchanged snapshot and separate policy context without a Telegram
    # notification. Independently report issuer-page access or failure.
    official_011_probe = {"status": "not_checked"}
    unchanged_011 = weekly_011_unchanged_update(
        previous, now.date().isoformat()
    )
    # A historical screenshot may never undo a newer numeric observation made
    # earlier in this same run, including an actually changed 011 table.
    if (unchanged_011 is not None
            and latest_as_of == previous.get("as_of")
            and latest_components == previous_components):
        latest_components = unchanged_011["components"]
        latest_source = unchanged_011["source"]
        latest_as_of = unchanged_011["as_of"]
        latest_source_kind = unchanged_011["source_kind"]
        new_seen.add(latest_source)
    else:
        unchanged_011 = None
    # Retry a failed publisher lookup even after the screenshot has advanced
    # the numeric snapshot; never erase a successful verification timestamp.
    prior_probe = (previous.get("source_health") or {}).get("weekly_011_publisher") or {}
    prior_verified = prior_probe.get("last_verified_at_kst")
    if (not prior_verified and prior_probe.get("status") == "verified_public_summary"):
        prior_verified = prior_probe.get("checked_at_kst") or previous.get("last_checked_at_kst")
    if (latest_as_of == WEEKLY_011_IMAGE_LOCK["as_of"]
            and WEEKLY_011_IMAGE_LOCK["as_of"] <= now.date().isoformat() <= "2026-12-07"):
        if official_011_body_verified:
            official_011_probe = {"status": "verified_public_summary",
                                  "url": WEEKLY_011_IMAGE_LOCK["source"]}
        else:
            official_011_probe = weekly_011_source_probe()
        official_011_probe["checked_at_kst"] = now.isoformat(timespec="seconds")
        if official_011_probe["status"] == "verified_public_summary":
            prior_verified = official_011_probe["checked_at_kst"]
    if prior_verified:
        official_011_probe["last_verified_at_kst"] = prior_verified
    source_health["weekly_011_publisher"] = official_011_probe
    source_health["source_observation"] = (
        "lookup_failed" if source_health["rss_success_count"] == 0
        and official_011_probe["status"] != "verified_public_summary"
        else "partial" if source_health["rss_failure_count"]
        or official_011_probe["status"] in {"lookup_failed", "content_incomplete"}
        else "checked"
    )

    latest_chain = memory_storage_chain_state(
        latest_components,
        latest_signals,
        nand_controller_direct_constraint_confirmed=controller_direct_confirmed,
    )
    if (
        latest_chain.get("active")
        and (
            not previous_chain.get("active")
            or int(previous_chain.get("version") or 0) < int(latest_chain.get("version") or 1)
            or (
                latest_chain.get("nand_controller_direct_constraint_confirmed")
                and not previous_chain.get("nand_controller_direct_constraint_confirmed")
            )
        )
        and str(latest_source or "").rstrip("/").endswith("weekly-radar-004")
    ):
        chain_alert = build_memory_storage_chain_alert(latest_chain, latest_components, str(latest_source or ""))
        notify_text = (notify_text.rstrip() + "\n\n" + chain_alert.strip()).strip() + "\n" if notify_text else chain_alert

    vendor_items = []
    for query in MLCC_VENDOR_QUERIES:
        try:
            for item in read_rss("google_news", query)[:12]:
                url = candidate_url(item)
                if url and mlcc_vendor_trusted_url(url):
                    vendor_items.append({**item, "direct_url": url})
        except Exception as exc:
            errors.append("mlcc_vendor_source:" + type(exc).__name__)
    vendor_state, vendor_events = mlcc_vendor_update(
        previous.get("mlcc_vendor_watch") or {}, vendor_items,
    )
    for ev in vendor_events:
        block = mlcc_vendor_notice(ev, vendor_state, latest_components)
        notify_text = (notify_text.rstrip() + "\n\n" + block).strip() if notify_text else block
    caspa_state, caspa_notice = caspa_panel_update(
        previous.get("caspa_panel_watch") or {},
        pending.get("usdkrw") or state.get("usdkrw") or {},
    )
    if caspa_notice:
        notify_text = (notify_text.rstrip() + "\n\n" + caspa_notice).strip() if notify_text else caspa_notice

    optical_state = copy.deepcopy(previous.get("optical_supply_capital_watch") or {})
    if include_optical_signals:
        optical_state, optical_alerts = optical_leadtime_update(
            optical_state, now.date().isoformat(),
            pending.get("usdkrw") or state.get("usdkrw") or {},
        )
        for block in optical_alerts:
            notify_text = (notify_text.rstrip() + "\n\n" + block).strip() if notify_text else block

    gpu_state = copy.deepcopy(previous.get("gpu_model_supply_watch") or {})
    if include_optical_signals:
        gpu_state, gpu_alerts = gpu_report_update(gpu_state, now.date().isoformat())
        for block in gpu_alerts:
            notify_text = (notify_text.rstrip() + "\n\n" + block).strip() if notify_text else block

    equipment_state = copy.deepcopy(previous.get("fcbga_equipment_watch") or {})
    if include_optical_signals:
        equipment_state, equipment_alerts = fcbga_equipment_update(equipment_state, now.date().isoformat())
        for block in equipment_alerts:
            notify_text = (notify_text.rstrip() + "\n\n" + block).strip() if notify_text else block

    upstation_state = copy.deepcopy(previous.get("upstation_procurement_watch") or {})
    if include_optical_signals:
        upstation_state, upstation_alerts = upstation_update(upstation_state, now.date().isoformat())
        for block in upstation_alerts:
            notify_text = (notify_text.rstrip() + "\n\n" + block).strip() if notify_text else block

    pending["ai_component_leadtime"] = {
        "as_of": latest_as_of,
        "source": latest_source,
        "source_kind": latest_source_kind,
        "components": latest_components,
        "signals": latest_signals,
        "memory_storage_chain": latest_chain,
        "ubs_project_leadtime_baseline": copy.deepcopy(UBS_PROJECT_LEADTIME_BASELINE),
        "seen_urls": sorted(new_seen)[-120:],
        "last_checked_at_kst": now.isoformat(timespec="seconds"),
        "candidate_count": len(candidates),
        "source_health": source_health,
        "latest_weekly_issue": {
            "issue_date": latest_as_of,
            "source": latest_source,
            "metric_change_count": len(changed_components(previous_components, latest_components)),
            "source_kind": latest_source_kind,
        },
        "policy_context": (
            copy.deepcopy(WEEKLY_011_IMAGE_LOCK["policy_context"])
            if latest_as_of == WEEKLY_011_IMAGE_LOCK["as_of"]
            else copy.deepcopy(previous.get("policy_context") or {})
        ),
        "mlcc_vendor_watch": vendor_state,
        "caspa_panel_watch": caspa_state,
        **({"optical_supply_capital_watch": optical_state} if optical_state else {}),
        **({"gpu_model_supply_watch": gpu_state} if gpu_state else {}),
        **({"fcbga_equipment_watch": equipment_state} if equipment_state else {}),
        **({"upstation_procurement_watch": upstation_state} if upstation_state else {}),
        "image_verified_issue": ("weekly-radar-011-user-image-unchanged" if (
                                     latest_as_of == WEEKLY_011_IMAGE_LOCK["as_of"]
                                     and all(canonical_component(latest_components.get(name) or {})
                                                 == canonical_component(expected)
                                             for name, expected in WEEKLY_011_IMAGE_LOCK["components"].items()))
                                 else "weekly-radar-010-mlcc-public" if (
                                     latest_as_of == WEEKLY_010_MLCC_LOCK["as_of"]
                                     and canonical_component(latest_components.get("MLCC") or {}) == ("Very Tight", "40", "12"))
                                 else "weekly-radar-009-user-image" if (
                                     latest_as_of == WEEKLY_009_IMAGE_LOCK["as_of"]
                                     and (latest_source == WEEKLY_009_IMAGE_LOCK["source"]
                                          or "사용자 제공 이미지 일치" in latest_source_kind)
                                 )
                                 else "weekly-radar-008-text" if latest_source.rstrip("/") == WEEKLY_008_LOCK["source"]
                                 else "weekly-radar-006" if latest_source.rstrip("/") == WEEKLY_006_LOCK["source"] else ""),
        "errors": errors[-10:],
    }
    if image_report:
        from leadtime_photo import REPORT_FILE, make_spec, remember_history
        target = pending["ai_component_leadtime"]
        target["photo_numeric_history"] = remember_history(previous, target)
        sidecar = PENDING_PATH.parent / REPORT_FILE
        sidecar.unlink(missing_ok=True)
        if notify_text:
            write_json(sidecar, make_spec(previous, target, notify_text))
    write_json(PENDING_PATH, pending)

    if notify_text and not image_report:
        existing = ALERT_PATH.read_text(encoding="utf-8").strip() if ALERT_PATH.exists() else ""
        merged_alert = (existing + "\n\n" + notify_text.strip()).strip() if existing else notify_text.strip()
        ALERT_PATH.write_text(merged_alert + "\n", encoding="utf-8")

    print(
        "ai_component_leadtime_watch=true "
        f"candidates={len(candidates)} notify={str(bool(notify_text)).lower()} "
        f"source={best.get('direct_url') if best else 'none'} "
        f"weekly_issue={latest_as_of} source_health={source_health['source_observation']} "
        f"publisher_011={official_011_probe['status']}"
    )


if __name__ == "__main__":
    main(include_optical_signals=True, image_report=True)
