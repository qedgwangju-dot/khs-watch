from __future__ import annotations

import copy
import html
import io
import json
import os
import pathlib
import re
import socket
import zipfile
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

try:
    from googlenewsdecoder import gnewsdecoder
except Exception:
    gnewsdecoder = None

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "data" / "us_ai_grid_bottleneck_state.json"
PENDING_PATH = ROOT / "out" / "us_ai_grid_bottleneck_pending_state.json"
ALERT_PATH = ROOT / "out" / "us_ai_grid_bottleneck_alert.txt"
TRANSFORMER_REPORT_PATH = ROOT / "out" / "us_transformer_import_report.json"
KOREA_EXPORT_REPORT_PATH = ROOT / "out" / "korea_export_photo_specs.json"
STATUS_PATH = ROOT / "out" / "us_ai_grid_bottleneck_status.md"

UA = "Mozilla/5.0 (compatible; khs-watch/1.1; +https://github.com/qedgwangju-dot/khs-watch)"


# Source-backed one-time upgrade. Dates are part of the evidence, not alert dates.
# The MS 49 GW projection and Nadella remark are historical context, not new events.
POWER_UPGRADE_KEY = "reuters-used-turbines-2026-11-09-v1"
POWER_UPGRADE_SOURCES = {
    "reuters": "https://live.euronext.com/en/financial-news/analysis-ai-power-rush-sends-data-centres-hunting-used-turbines-and-jet-engines",
    "gev": "https://www.gevernova.com/news/ge-vernova-reports-strong-third-quarter-2026-financial-performance",
    "morgan": "https://www.morganstanley.com/insights/articles/powering-ai-energy-market-outlook-2026",
    "fortune": "https://fortune.com/2026/11/07/data-center-restrictions-power-grid-ai-race-serhiy-tokarev/",
    "proenergy": "https://www.proenergyservices.com/2026/04/proenergy-to-deliver-major-generating-equipment-to-power-crusoe-ai-factories/",
}
DISCOVERY_HEALTH: dict = {}


def power_upgrade(previous: dict, now: datetime) -> tuple[dict, str]:
    """Emit a separately identified leading-risk alert once, never a fictitious new deal."""
    previous = copy.deepcopy(previous or {})
    keys = set(previous.get("sent_fact_keys") or [])
    if POWER_UPGRADE_KEY in keys or not (datetime(2026, 11, 9).date()
                                         <= now.date() <= datetime(2026, 12, 9).date()):
        return previous, ""
    rate, rate_date = usdkrw_rate()
    repaired = usd_text(1_300_000, rate)
    details = [
        "<b>⚡ 미국 AI 전력·가스터빈 공급 병목 — 선행경보 / 시점 정정</b>",
        "",
        "• <b>신규 보고(11/9 로이터):</b> 중고·재생 가스터빈과 퇴역 항공기 엔진의 발전용 개조 수요 확대. 미국 신규 가스터빈 납기 평균 약 6년은 업계 추정치.",
        f"• <b>시장가격(계약가 아님):</b> 재생 정비 설비 MW당 {repaired}; 상태 양호한 중고품 150만~170만달러/MW, 신규품 200만~250만달러/MW. 설비 종류·상태별 가격 분리.",
        "• <b>GE 버노바 공식(10/28):</b> 가스발전 장비 확정 수주잔고+제작 슬롯 예약 116→122GW(+6GW). 확정 수주 64GW/예약 58GW이며 전체가 확정 계약 아님. 2026년 말 목표 125→130GW 이상.",
        "• <b>실제 계약(4/16 발표):</b> ProEnergy가 Crusoe 데이터센터용 PE6000 13대×50MW=650MW 공급계약을 발표. 11월에 신규 체결된 계약 아님.",
        "• <b>과거 전망(2/27):</b> 모건스탠리 2028년 미국 데이터센터 수요 74GW·전력 접근 부족분 약 49GW. 기존 다른 기준의 부족분 33GW와 직접 비교 금지.",
        "• <b>과거 배경:</b> 포춘(11/7) 대형변압기 납기 팬데믹 전 약 50주→2년 이상, 나델라의 GPU 미설치 발언은 2025년 발언 재인용.",
        "• <b>실패 위험:</b> 중고 설비의 정비이력·잔여 수명·상시 운전 신뢰성, 대기배출·가스 인허가, 계통 접속, 발전·송변전 공정 지연.",
        "• <b>확정경보 기준 유지:</b> 구매·복원·설치·성능검수·전원 인가·실제 가동을 구분하며, 사재기 기사만으로 새 가동용량을 확정하지 않음.",
        "• <b>다음 확인:</b> 실제 계약·물량·납기·설비 등록과 허가, 신규 가스터빈 제작 슬롯 및 고객 전원 인가 일정.",
    ]
    if rate is not None:
        details.append(f"• 환산: 1달러={rate:,.2f}원({html.escape(rate_date)} 자료일, 실제 계약환율 아님).")
    else:
        details.append("• 환율 조회 실패: 원화 환산값 미확인.")
    for key, label in (("reuters", "로이터 11/9"), ("gev", "GE 10/28 공식"),
                       ("morgan", "모건스탠리 2/27"), ("fortune", "포춘 11/7"),
                       ("proenergy", "ProEnergy 4/16 공식")):
        details.append(f'• <a href="{POWER_UPGRADE_SOURCES[key]}">{label}</a>')
    previous["sent_fact_keys"] = sorted(keys | {POWER_UPGRADE_KEY})
    previous["latest_evidence"] = {
        "event_key": POWER_UPGRADE_KEY, "event_date": "2026-11-09",
        "stage": "industry_leading_warning_not_new_operating_capacity",
        "GE_2026Q3_firm_backlog_gw": 64, "GE_2026Q3_slot_reservations_gw": 58,
        "GE_2026Q3_combined_gw": 122, "MS_2026_02_27_gap_2028_gw": 49,
        "sources": POWER_UPGRADE_SOURCES,
    }
    return previous, "\n".join(details).strip() + "\n"


# Separate Korean FOB exports from U.S. Census importer-country data.  Reported
# article basket is not the same as the U.S. all-liquid 850421/22/23 basket.
KOREA_EXPORT_VERSION = 1
KOREA_EXPORT_FETCH_REVISION = 3
KOREA_EXPORT_ALERT_LAYOUT_VERSION = 2
KOREA_EXPORT_HS6 = ("850422", "850423", "850434")
KOREA_EXPORT_REFERENCE = {
    "month": "2026-09",
    "status": "reported_provisional_not_officially_reconciled",
    "source_kind": "아이뉴스24 2026-10-06 보도; 머니레시피 보조 확인",
    "source_url": "https://v.daum.net/v/BM1bxtjJvW",
    "secondary_url": "https://moneyrecipe.blog/export-statistics/transformer-large/",
    "reported_scope_codes": list(KOREA_EXPORT_HS6),
    "scope_confirmed_with_customs": False,
    "monthly_usd": 278_000_000,
    "yoy_pct": 54.8,
    "mom_pct": 12.7,
    "unit_price_yoy_pct": 0.8,
    "unit_price_mom_pct": -15.8,
    "rolling_12m_usd": 2_355_000_000,
    "rolling_12m_yoy_pct": 16.4,
    "caution": (
        "850422는 650kVA 초과 10,000kVA 이하, 850423만 10,000kVA 초과 "
        "액체절연 변압기, 850434는 기타 500kVA 초과. 보도 묶음은 전부 "
        "10,000kVA 초과가 아니며 국내 기업별 매출·미국 수입통계와 동치가 아님."
    ),
}
KOREA_EXPORT_API_URL = "https://apis.data.go.kr/1220000/nitemtrade/getNitemtradeList"
KOREA_EXPORT_API_DOC = "https://www.data.go.kr/data/15100475/openapi.do"
KOREA_EXPORT_BASELINE = {
    "version": KOREA_EXPORT_VERSION,
    "reference": KOREA_EXPORT_REFERENCE,
    "baseline_notified": False,
    "official_us_by_month": {},
    "latest_official_us_month": "",
    "last_attempt_day": "",
    "last_attempt_at_kst": "",
    "fetch_revision": 0,
    "last_checked_at_kst": "",
    "last_status": "not_checked",
    "last_error_kind": "",
    "source_blocker_notified": False,
}

TRANSFORMER_IMPORT_VERSION = 1
TRANSFORMER_PRIMARY_HS6 = ("850423",)
TRANSFORMER_LIQUID_HS6 = ("850421", "850422", "850423")
TRANSFORMER_OTHER_LARGE_HS6 = ("850434",)
COUNTRY_NAMES = {
    "1220": "캐나다",
    "2010": "멕시코",
    "3510": "브라질",
    "4210": "네덜란드",
    "4280": "독일",
    "4330": "오스트리아",
    "4370": "헝가리",
    "4419": "스위스",
    "4700": "스페인",
    "4759": "이탈리아",
    "4791": "크로아티아",
    "4890": "튀르키예",
    "5330": "인도",
    "5490": "태국",
    "5520": "베트남",
    "5700": "중국",
    "5800": "한국",
    "5830": "대만",
    "5880": "일본",
}
TRANSFORMER_IMPORT_BASELINE = {
    "version": TRANSFORMER_IMPORT_VERSION,
    "source": {
        "kind": "U.S. Census Bureau Port HS6 monthly general imports",
        "layout": "https://www.census.gov/foreign-trade/reference/products/layouts/dporths6i.html",
        "data_products": "https://www.census.gov/foreign-trade/data/dataproducts.html",
        "country_codes": "https://www.census.gov/foreign-trade/schedules/c/countrycodes.html",
    },
    "scope": {
        "primary": "HS 850423 액체절연 변압기, 10,000kVA 초과",
        "liquid_total": "HS 850421~850423 액체절연 변압기 전체",
        "other_large_context": "HS 850434 기타 변압기, 500kVA 초과",
        "bps_guard": "HTS는 전압·Covered Foreign Entity 여부를 직접 식별하지 못하므로 HS 수입통계를 EO 14421 적용 물량과 동일시하지 않음",
    },
    "policy": {
        "eo": "Executive Order 14421",
        "date": "2026-08-26",
        "whitehouse": "https://www.whitehouse.gov/presidential-actions/2026/08/declaring-a-national-emergency-to-secure-the-united-states-bulk-power-system/",
        "doe": "https://www.energy.gov/ceser/declaring-national-emergency-secure-united-states-bulk-power-system-executive-order",
        "interpretation": "전면 수입금지가 아니라 DOE가 Covered Foreign Entity 연계와 국가안보 위험을 판단한 거래를 금지·제한할 수 있는 표적형 조치",
        "causality_guard": "2026-08은 8월 26일 시행 후 월말 5일뿐이므로 정책효과 월로 판정하지 않음. 2026-09 이후 연속 월별 구조 변화와 실제 DOE 조치·기업 수주를 함께 확인",
    },
    "historical_context": {
        "source_kind": "Critical Materials Atlas의 U.S. Census API 재계산치; 경향 확인용 보조자료",
        "source": "https://criticalmaterialsatlas.org/grid-trade",
        "liquid_transformers_850421_23": {
            "2020": {"china_share_pct": 2.8},
            "2021": {"china_share_pct": 0.7, "korea_share_pct": 10.0},
        },
    },
    "latest_month": "",
    "history": {},
    "last_checked_at_kst": "",
    "last_error": "",
}

BASELINE = {
    "as_of": "2026-09-27",
    "metrics": {
        "dc_electricity_2024_twh": 192.0,
        "dc_electricity_2030_twh": 649.0,
        "dc_electricity_2030_low_twh": 521.0,
        "dc_electricity_2030_high_twh": 843.0,
        "dc_share_2030_pct": 11.8,
        "transformer_avg_lead_weeks": 120.0,
        "large_transformer_low_weeks": 80.0,
        "large_transformer_high_weeks": 210.0,
        "queue_projects": 8200.0,
        "queue_gw": 2060.0,
        "transmission_345kv_plus_miles_2024": 888.0,
        "bushing_lead_low_weeks_secondary": 135.0,
        "bushing_lead_high_weeks_secondary": 145.0,
        "ms_it_power_2025_gw": 9.19,
        "ms_it_power_2026_gw": 17.96,
        "ms_it_power_2027_gw": 35.46,
        "ms_it_power_2028_gw": 52.31,
        "ms_it_power_2029_gw": 78.57,
        "ms_new_power_need_2026_2028_gw": 97.0,
        "ms_under_construction_gw": 21.0,
        "ms_grid_available_gw": 19.0,
        "ms_gross_gap_gw": 57.0,
        "ms_mitigation_gw": 24.0,
        "ms_residual_gap_gw": 33.0,
        "cw_padmount_transformer_low_weeks": 68.0,
        "cw_padmount_transformer_high_weeks": 113.0,
        "cw_generator_low_weeks": 60.0,
        "cw_generator_high_weeks": 100.0,
        "cw_mv_switchgear_low_weeks": 38.0,
        "cw_mv_switchgear_high_weeks": 63.0,
        "cw_lv_switchgear_low_weeks": 36.0,
        "cw_lv_switchgear_high_weeks": 60.0,
        "cw_ups_low_weeks": 36.0,
        "cw_ups_high_weeks": 42.0,
    },
    "sources": {
        "dc_demand": {
            "url": "https://escholarship.org/uc/item/33m6w3x0",
            "kind": "Lawrence Berkeley National Laboratory 공식 보고서",
        },
        "queue": {
            "url": "https://emp.lbl.gov/queues",
            "kind": "Lawrence Berkeley National Laboratory 공식",
        },
        "transformer": {
            "url": "https://www.nerc.com/globalassets/programs/rapa/ra/nerc_sra_2025.pdf",
            "kind": "NERC 2025 Summer Reliability Assessment",
        },
        "transmission": {
            "url": "https://www.cleanenergygrid.org/new-report-reveals-u-s-transmission-buildout-lagging-far-behind-national-needs/",
            "kind": "ACEG/Grid Strategies 공개자료",
        },
        "bushing": {
            "url": "",
            "kind": "사용자 제공 2차 기준선·공식 원천 확인 전",
        },
        "cw_equipment_2026": {
            "url": "https://www.cushmanwakefield.com/en/united-states/insights/data-center-development-cost-guide",
            "kind": "Cushman & Wakefield 2026 Data Center Development Cost Guide / 사용자 제공 현대차증권 도표 교차기준",
        },
        "jll_equipment_2026": {
            "url": "https://www.jll.com/content/dam/jllcom/en/global/documents/reports/research-reports/26-research-global-data-center-outlook-new.pdf",
            "kind": "JLL 2026 Global Data Center Outlook 교차검증",
        },
    },
    "seen_urls": [],
    "last_checked_at_kst": "",
}

SEARCHES = [
    ("google", '"AI data center" "refurbished gas turbines" "jet engines"'),
    ("google", '"data centres" "used gas turbines" Reuters 2026'),
    ("google", '"GE Vernova" "gas equipment" "slot reservations" 2026'),
    ("google", '"ProEnergy" Crusoe PE6000 gas turbine 2026'),
    ("google", '"data center" "used gas turbine" signed contract MW'),
    ("google", '"AI factory" "aeroderivative" purchase contract MW'),
    ("google", '"power transformer" "50 weeks" "two years" Fortune'),
    ("google", '"Morgan Stanley" "49 GW" "74 GW" 2028 data center'),
    ("google", 'site:lbl.gov OR site:escholarship.org "data center" 2030 649 TWh electricity'),
    ("google", 'site:emp.lbl.gov queues 2025 interconnection 8200 2060 GW'),
    ("google", 'site:nerc.com transformer lead times 120 weeks 80 210'),
    ("google", 'site:energy.gov large power transformer lead time 36 60 months'),
    ("google", '"power transformer" lead time data center 2026 Reuters'),
    ("google", '"generator step-up" transformer lead time 2026'),
    ("google", '"transformer bushing" lead time weeks 2026 high voltage'),
    ("google", 'site:cushmanwakefield.com 2026 data center transformer generator switchgear UPS lead time'),
    ("google", 'site:jll.com 2026 data center equipment lead time transformer generator switchgear UPS PDU chiller'),
    ("google", '"medium voltage switchgear" "lead time" data center 2026'),
    ("google", '"low voltage switchgear" "lead time" data center 2026'),
    ("google", '"UPS" "lead time" data center 2026'),
    ("google", '"data center" generator lead time 2026 Caterpillar Cummins Rolls-Royce'),
    ("google", 'site:eaton.com 2026 data center switchgear factory production'),
    ("google", 'site:se.com 2026 data center switchgear supply capacity agreement'),
    ("google", '"345 kV" transmission miles 2026 United States'),
    ("google", 'site:ferc.gov data center large load interconnection transmission 2026'),
    ("google", 'site:nerc.com large load data center reliability guideline 2026'),
    ("google", 'site:pjm.com data center large load interconnection 2026'),
    ("google", 'site:misoenergy.org large load data center interconnection 2026'),
    ("google", 'site:ercot.com large load data center interconnection 2026'),
    ("google", 'site:whitehouse.gov "bulk-power system" transformer "Executive Order 14421"'),
    ("google", 'site:energy.gov "bulk-power system" transformer "Covered Foreign Entity"'),
    ("google", 'site:federalregister.gov "bulk-power system" transformer foreign equipment 2026'),
    ("google", 'Hitachi Energy transformer factory United States 2026'),
    ("google", 'GE Vernova transformer factory expansion United States 2026'),
    ("google", 'Siemens Energy transformer capacity expansion United States 2026'),
    ("google", 'LS ELECTRIC data center transformer order United States 2026'),
    ("google", 'Hyosung Heavy Industries US transformer data center 2026'),
    ("google", 'HD Hyundai Electric US transformer data center 2026'),
    ("google", '"모건스탠리" data center 78.57 GW 2029 97 GW power shortfall'),
    ("google", '"모건스탠리" data center power 57 GW 33 GW 2026 2028'),
]

OFFICIAL_DOMAINS = (
    "lbl.gov", "escholarship.org", "emp.lbl.gov", "nerc.com", "energy.gov", "ferc.gov",
    "pjm.com", "misoenergy.org", "ercot.com", "hitachienergy.com", "gevernova.com",
    "siemens-energy.com", "ls-electric.com", "hyosungheavyindustries.com",
    "hd-hyundaielectric.com", "eaton.com", "se.com", "abb.com", "vertiv.com",
    "cat.com", "cummins.com", "rolls-royce.com", "cushmanwakefield.com", "jll.com",
    "whitehouse.gov", "federalregister.gov", "commerce.gov",
    "hyosung.com", "hyundai-electric.com", "lsholdings.com",
    "morganstanley.com", "proenergyservices.com",
)

TRUSTED_DOMAINS = (
    "reuters.com", "utilitydive.com", "datacenterdynamics.com", "cleanenergygrid.org",
    "woodmac.com", "spglobal.com", "bloomberg.com", "ft.com",
    "finance.yahoo.com", "investing.com", "credaily.com", "datacenterscouts.com",
    "fortune.com", "live.euronext.com",
)

MATERIAL_TERMS = (
    "transformer", "bushing", "transmission", "interconnection", "grid", "substation",
    "energization", "energized", "large load", "data center", "datacenter",
    "switchgear", "generator", "ups", "pdu", "power distribution", "electrical equipment",
    "bulk-power system", "covered foreign entity", "executive order 14421",
    "변압기", "부싱", "송전", "계통", "변전소", "전원", "배전반", "발전기", "무정전전원",
    "gas turbine", "jet engine", "aeroderivative", "refurbished turbine",
    "ai factory", "ai factories", "crusoe",
)


def fetch(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def clean_text(value: str) -> str:
    value = html.unescape(value or "")
    value = re.sub(r"<(script|style|svg|noscript)[^>]*>.*?</\1>", " ", value, flags=re.I | re.S)
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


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


def _rss_entries(raw: bytes, kind: str) -> list[dict]:
    root = ET.fromstring(raw)
    out = []
    for item in root.findall("./channel/item"):
        title = clean_text(item.findtext("title") or "")
        link = clean_text(item.findtext("link") or "")
        desc = clean_text(item.findtext("description") or "")
        dt = parse_pubdate(clean_text(item.findtext("pubDate") or ""))
        if title and link:
            out.append({
                "kind": kind, "title": title, "link": link,
                "description": desc,
                "published_at_kst": dt.isoformat(timespec="seconds") if dt else "",
            })
    return out


def read_rss(kind: str, query: str) -> list[dict]:
    """Retain the existing Google RSS route as a fallback."""
    return _rss_entries(fetch(google_news_url(query), timeout=12), kind)


def bing_news_url(query: str) -> str:
    """Unversioned public Bing RSS; fail closed if its URL format changes."""
    params = urllib.parse.urlencode({"q": query, "format": "rss", "setmkt": "en-US"})
    return "https://www.bing.com/news/search?" + params


def read_bing_rss(kind: str, query: str) -> list[dict]:
    req = urllib.request.Request(
        bing_news_url(query),
        headers={"User-Agent": "Mozilla/5.0 (compatible; NewsMonitoring/1.0)"}
    )
    with urllib.request.urlopen(req, timeout=10) as response:
        return _rss_entries(response.read(), kind)


def gdelt_recent_articles(query: str) -> list[dict]:
    """GDELT official DOC article index; 'seendate' is not publication date."""
    params = urllib.parse.urlencode({
        "query": query, "mode": "artlist", "format": "json",
        "maxrecords": 12, "timespan": "2d", "sort": "datedesc",
    })
    raw = json.loads(fetch("https://api.gdeltproject.org/api/v2/doc/doc?" + params, timeout=15))
    if not isinstance(raw, dict):
        return []
    result = []
    for item in (raw.get("articles") or [])[:12]:
        url = str(item.get("url") or "").strip()
        title = clean_text(item.get("title") or "")
        if not title or not url:
            continue
        result.append({
            "kind": "gdelt", "title": title, "link": url, "description": "",
            "published_at_kst": "",  # Indexing time is not a verified publish timestamp.
            "index_seen_utc": str(item.get("seendate") or ""),
        })
    return result


def decode_google_news(link: str) -> str:
    if "news.google.com" not in (link or ""):
        return link
    if gnewsdecoder is None:
        return ""
    try:
        result = gnewsdecoder(link, interval=0.15)
        if isinstance(result, dict) and result.get("status"):
            decoded = str(result.get("decoded_url") or "").strip()
            if decoded.startswith("http") and "news.google.com" not in decoded:
                return decoded
    except Exception:
        pass
    return ""


def direct_url(item: dict) -> str:
    link = str(item.get("link") or "").strip()
    parsed = urllib.parse.urlparse(link)
    host = (parsed.hostname or "").lower()
    if host == "bing.com" or host.endswith(".bing.com"):
        if parsed.path.lower() != "/news/apiclick.aspx":
            return ""
        target = (urllib.parse.parse_qs(parsed.query).get("url") or [""])[0]
        parsed = urllib.parse.urlparse(target)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return ""
        return target if "bing.com" not in (parsed.hostname or "").lower() else ""
    if host == "news.google.com":
        return decode_google_news(link)
    if parsed.scheme in ("http", "https") and parsed.hostname:
        return link
    return ""


def article_text(url: str) -> str:
    if not url:
        return ""
    try:
        return clean_text(fetch(url, timeout=18).decode("utf-8", errors="ignore"))[:36000]
    except Exception:
        return ""


def load_json(path: pathlib.Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_json(path: pathlib.Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def source_rank(url: str) -> int:
    host = host_of(url)
    if any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS):
        return 3
    if any(host == d or host.endswith("." + d) for d in TRUSTED_DOMAINS):
        return 2
    return 1


def num(value: str) -> float | None:
    try:
        return float(str(value).replace(",", ""))
    except Exception:
        return None


def parse_metrics(text: str) -> dict:
    low = text.lower()
    out: dict[str, float] = {}

    m = re.search(r"2030[^.]{0,180}?(\d{3})\s*TWh", text, re.I)
    if m and "data center" in low:
        v = num(m.group(1))
        if v and 300 <= v <= 1200:
            out["dc_electricity_2030_twh"] = v

    m = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%[^.]{0,100}?(?:U\.?S\.?\s+electricity|total.*electricity)", text, re.I)
    if m and "2030" in text and "data center" in low:
        v = num(m.group(1))
        if v and 5 <= v <= 30:
            out["dc_share_2030_pct"] = v

    m = re.search(r"(?:lead times? for transformers|transformer lead times?)[^.]{0,140}?(?:averag(?:e|ing)|average)[^.]{0,60}?(\d{2,3})\s*weeks", text, re.I)
    if m:
        v = num(m.group(1))
        if v and 30 <= v <= 300:
            out["transformer_avg_lead_weeks"] = v

    m = re.search(r"large transformer lead times?[^.]{0,120}?(\d{2,3})\s*[-–]\s*(\d{2,3})\s*weeks", text, re.I)
    if m:
        lo, hi = num(m.group(1)), num(m.group(2))
        if lo and hi and 30 <= lo < hi <= 400:
            out["large_transformer_low_weeks"] = lo
            out["large_transformer_high_weeks"] = hi

    m = re.search(r"(?:GSU|generator step[- ]up)[^.]{0,150}?(\d{2,3})\s*weeks", text, re.I)
    if m:
        v = num(m.group(1))
        if v and 40 <= v <= 350:
            out["gsu_lead_weeks"] = v

    m = re.search(r"(?:bushing|bushings)[^.]{0,140}?(\d{2,3})\s*[-–]\s*(\d{2,3})\s*weeks", text, re.I)
    if m:
        lo, hi = num(m.group(1)), num(m.group(2))
        if lo and hi and 20 <= lo < hi <= 350:
            out["bushing_lead_low_weeks_secondary"] = lo
            out["bushing_lead_high_weeks_secondary"] = hi

    equipment_patterns = {
        "cw_padmount_transformer": [
            r"pad[- ]mounted transformers?[^.]{0,120}?(\d{2,3})\s*(?:to|[-–])\s*(\d{2,3})\s*weeks",
        ],
        "cw_generator": [
            r"generators?[^.]{0,120}?(\d{2,3})\s*(?:to|[-–])\s*(\d{2,3})\s*weeks",
        ],
        "cw_mv_switchgear": [
            r"(?:medium[- ]voltage|MV) switchgear[^.]{0,120}?(\d{2,3})\s*(?:to|[-–])\s*(\d{2,3})\s*weeks",
        ],
        "cw_lv_switchgear": [
            r"(?:low[- ]voltage|LV) switchgear[^.]{0,120}?(\d{2,3})\s*(?:to|[-–])\s*(\d{2,3})\s*weeks",
        ],
        "cw_ups": [
            r"(?:UPS systems?|uninterruptible power supplies?)[^.]{0,120}?(\d{2,3})\s*(?:to|[-–])\s*(\d{2,3})\s*weeks",
        ],
    }
    for prefix, patterns in equipment_patterns.items():
        for pat in patterns:
            m = re.search(pat, text, re.I)
            if not m:
                continue
            lo, hi = num(m.group(1)), num(m.group(2))
            if lo and hi and 4 <= lo < hi <= 180:
                out[prefix + "_low_weeks"] = lo
                out[prefix + "_high_weeks"] = hi
                break

    if "interconnection" in low or "queue" in low:
        m = re.search(r"(?:about|approximately|roughly)?\s*([0-9,]{4,6})\s+(?:projects|active projects)", text, re.I)
        if m:
            v = num(m.group(1))
            if v and 1000 <= v <= 50000:
                out["queue_projects"] = v
        m = re.search(r"([0-9,]{3,5}(?:\.\d+)?)\s*GW", text, re.I)
        if m:
            v = num(m.group(1))
            if v and 500 <= v <= 10000:
                out["queue_gw"] = v

    if "345" in text and ("mile" in low or "transmission" in low):
        m = re.search(r"(\d{2,4}(?:,\d{3})?)\s*(?:miles?|mi)[^.]{0,100}?(?:345\s*kV|345-kV|345 kV)", text, re.I)
        if not m:
            m = re.search(r"(?:345\s*kV|345-kV|345 kV)[^.]{0,100}?(\d{2,4}(?:,\d{3})?)\s*(?:miles?|mi)", text, re.I)
        if m:
            v = num(m.group(1))
            if v and 50 <= v <= 5000:
                out["transmission_345kv_plus_miles_latest"] = v

    if ("morgan stanley" in low and ("data center" in low or "datacenter" in low)
            and not ("49 gw" in low and "2028" in low and "shortfall" in low)):
        year_patterns = {
            2025: "ms_it_power_2025_gw",
            2026: "ms_it_power_2026_gw",
            2027: "ms_it_power_2027_gw",
            2028: "ms_it_power_2028_gw",
            2029: "ms_it_power_2029_gw",
        }
        # Total data-center electrical demand is not the same denominator as IT load.
        # Do not overwrite the older IT series with the 74 GW total-demand projection.
        if re.search(r"\bIT[ -](?:power|load|demand|capacity)\b", text, re.I):
            for year, key_name in year_patterns.items():
                m = re.search(rf"{year}[^.]{{0,120}}?([0-9]{{1,3}}(?:\.[0-9]+)?)\s*GW", text, re.I)
                if not m:
                    m = re.search(rf"([0-9]{{1,3}}(?:\.[0-9]+)?)\s*GW[^.]{{0,120}}?{year}", text, re.I)
                if m:
                    v = num(m.group(1))
                    if v and 0.1 <= v <= 200:
                        out[key_name] = v

        semantic_patterns = [
            (
                "ms_new_power_need_2026_2028_gw",
                [
                    r"(?:2026\s*(?:to|through|[-–])\s*2028|2026[^.]{0,40}2028)[^.]{0,180}?([0-9]{1,3}(?:\.[0-9]+)?)\s*GW[^.]{0,100}?(?:power|electricity|demand|require|need)",
                    r"(?:require|need|demand)[^.]{0,120}?([0-9]{1,3}(?:\.[0-9]+)?)\s*GW[^.]{0,120}?(?:2026\s*(?:to|through|[-–])\s*2028|2026[^.]{0,40}2028)",
                ],
                40, 160,
            ),
            (
                "ms_under_construction_gw",
                [
                    r"([0-9]{1,3}(?:\.[0-9]+)?)\s*GW[^.]{0,100}?(?:under construction|being built|construction)",
                    r"(?:under construction|being built|construction)[^.]{0,100}?([0-9]{1,3}(?:\.[0-9]+)?)\s*GW",
                ],
                5, 80,
            ),
            (
                "ms_grid_available_gw",
                [
                    r"([0-9]{1,3}(?:\.[0-9]+)?)\s*GW[^.]{0,120}?(?:grid capacity|grid.*available|available.*grid)",
                    r"(?:grid capacity|grid.*available|available.*grid)[^.]{0,120}?([0-9]{1,3}(?:\.[0-9]+)?)\s*GW",
                ],
                5, 80,
            ),
            (
                "ms_gross_gap_gw",
                [
                    r"([0-9]{1,3}(?:\.[0-9]+)?)\s*GW[^.]{0,120}?(?:initial|potential)?\s*(?:gap|shortfall|deficit)",
                    r"(?:initial|potential)?\s*(?:gap|shortfall|deficit)[^.]{0,120}?([0-9]{1,3}(?:\.[0-9]+)?)\s*GW",
                ],
                10, 120,
            ),
            (
                "ms_residual_gap_gw",
                [
                    r"([0-9]{1,3}(?:\.[0-9]+)?)\s*GW[^.]{0,120}?(?:residual|remaining)[^.]{0,50}?(?:gap|shortfall|deficit)",
                    r"(?:residual|remaining)[^.]{0,80}?(?:gap|shortfall|deficit)[^.]{0,120}?([0-9]{1,3}(?:\.[0-9]+)?)\s*GW",
                ],
                5, 100,
            ),
        ]
        for key_name, patterns, lo, hi in semantic_patterns:
            for pat in patterns:
                m = re.search(pat, text, re.I)
                if not m:
                    continue
                v = num(m.group(1))
                if v is not None and lo <= v <= hi:
                    out[key_name] = v
                    break

    return out


def pct_change(new: float, old: float) -> float:
    return (new / old - 1.0) * 100.0 if old else 0.0


def material_metric_changes(old: dict, new: dict) -> list[dict]:
    rules = {
        "dc_electricity_2030_twh": ("2030 데이터센터 전력수요", "pct", 10.0),
        "dc_share_2030_pct": ("2030 미국 전력 비중", "pp", 1.5),
        "transformer_avg_lead_weeks": ("변압기 평균 납기", "abs", 10.0),
        "large_transformer_high_weeks": ("대형변압기 최장 납기", "abs", 10.0),
        "gsu_lead_weeks": ("발전기 승압용 변압기 납기", "abs", 10.0),
        "bushing_lead_high_weeks_secondary": ("초고압 부싱 납기", "abs", 10.0),
        "cw_padmount_transformer_high_weeks": ("데이터센터 지상형 변압기 최장 납기", "abs", 8.0),
        "cw_generator_high_weeks": ("데이터센터 발전기 최장 납기", "abs", 8.0),
        "cw_mv_switchgear_high_weeks": ("데이터센터 중압배전반 최장 납기", "abs", 6.0),
        "cw_lv_switchgear_high_weeks": ("데이터센터 저압배전반 최장 납기", "abs", 6.0),
        "cw_ups_high_weeks": ("데이터센터 UPS 최장 납기", "abs", 6.0),
        "queue_projects": ("계통연결 대기 프로젝트", "pct", 10.0),
        "queue_gw": ("계통연결 대기 용량", "pct", 10.0),
        "transmission_345kv_plus_miles_latest": ("345kV+ 송전선 연간 준공", "pct", 25.0),
        "ms_it_power_2029_gw": ("모건스탠리 2029 데이터센터 IT 전력", "pct", 10.0),
        "ms_new_power_need_2026_2028_gw": ("모건스탠리 2026~2028 신규 전력 필요량", "abs", 10.0),
        "ms_gross_gap_gw": ("모건스탠리 1차 전력 부족분", "abs", 5.0),
        "ms_residual_gap_gw": ("모건스탠리 대체전원 반영 후 부족분", "abs", 5.0),
    }
    out = []
    for key, (label, mode, threshold) in rules.items():
        if key not in old or key not in new:
            continue
        before = float(old[key]); after = float(new[key])
        if mode == "pp":
            delta = after - before
        elif mode == "abs":
            delta = after - before
        else:
            delta = pct_change(after, before)
        if abs(delta) >= threshold:
            out.append({"key": key, "label": label, "mode": mode, "before": before, "after": after, "delta": delta})
    return out


def structural_event(text: str, url: str) -> str:
    low = text.lower()
    if source_rank(url) < 2:
        return ""
    # A dated, quantified, supplier-issued deal is different from secondary
    # market price commentary or a non-binding expression of interest.
    if (source_rank(url) >= 3
            and any(t in low for t in ("gas turbine", "aeroderivative", "jet engine"))
            and any(t in low for t in ("data center", "data centre", "ai factory", "ai factories", "crusoe"))
            and re.search(r"\b\d{1,4}(?:[.,]\d+)?\s*(?:mw|gw)\b", low)
            and any(t in low for t in ("signed", "awarded", "contracted", "firm order", "purchased", "delivered", "announced today a contract", "contract to deliver"))
            and not any(t in low for t in ("not signed", "unsigned", "no contract", "proposal only"))):
        return "미국 AI 데이터센터용 가스터빈·항공기 엔진 전환 설비 확정 공급·구매계약"
    if any(k in low for k in ("new factory", "new plant", "breaks ground", "expansion", "expand capacity", "capacity expansion")) and "transformer" in low:
        return "변압기 생산능력 증설·신공장 일정 변화"
    if any(k in low for k in ("production begins", "production starts", "opens new", "new factory", "new plant", "capacity expansion")) and any(k in low for k in ("switchgear", "ups", "generator")):
        return "데이터센터 전력기기 생산능력·생산개시 변화"
    if "supply capacity agreement" in low and "data center" in low and any(k in low for k in ("switchgear", "ups", "power")):
        return "데이터센터 전력기기 장기 공급능력 계약"
    if any(k in low for k in ("energization delayed", "energization delay", "power-on delayed", "utility upgrade", "energized")) and any(k in low for k in ("data center", "datacenter")):
        return "데이터센터 전원 인가 일정 변화"
    if any(k in low for k in ("large load", "data center")) and any(k in low for k in ("interconnection rule", "tariff", "queue reform", "reliability guideline", "ferc order")):
        return "대형부하·데이터센터 계통접속 규칙 변화"
    if "transmission" in low and any(k in low for k in ("approved", "construction", "in service", "energized")) and any(k in low for k in ("345 kv", "500 kv", "765 kv")):
        return "345kV+ 송전망 승인·착공·준공 변화"
    if "bulk-power system" in low and any(k in low for k in ("covered foreign entity", "prohibit", "prohibition", "restrict", "restriction", "prequalification", "vendor")):
        return "미국 BPS 외국산 전력기기 규제·공급사 심사 변화"
    if any(k in low for k in ("transformer", "power transformer", "substation transformer")) and any(k in low for k in ("contract", "order", "award", "supply agreement", "수주", "공급계약")) and any(k in low for k in ("united states", "u.s.", "north america", "미국", "북미")):
        return "북미 변압기 신규 수주·공급계약 변화"
    return ""


def format_metric(key: str, value: float) -> str:
    if key.endswith("_twh"):
        return f"{value:,.0f}TWh"
    if key.endswith("_pct"):
        return f"{value:.1f}%"
    if "weeks" in key:
        return f"{value:,.0f}주"
    if key == "queue_projects":
        return f"{value:,.0f}개"
    if key == "queue_gw":
        return f"{value:,.0f}GW"
    if "miles" in key:
        return f"{value:,.0f}마일"
    if key.endswith("_gw") or "_gw" in key:
        return f"{value:,.2f}GW" if abs(value - round(value)) > 1e-6 else f"{value:,.0f}GW"
    return f"{value:,.1f}"


def build_alert(changes: list[dict], events: list[dict], state: dict) -> str:
    m = state.get("metrics") or {}
    lines = [
        "<b>⚡ AI 데이터센터 전력기기·전원 병목 변화</b>",
        "",
        "<b>변화</b>",
    ]
    for ch in changes[:6]:
        suffix = "%p" if ch["mode"] == "pp" else ("주" if ch["mode"] == "abs" and "납기" in ch["label"] else "%")
        lines.append(
            f"• <b>{html.escape(ch['label'])}</b>: "
            f"{html.escape(format_metric(ch['key'], ch['before']))} → "
            f"{html.escape(format_metric(ch['key'], ch['after']))} "
            f"({ch['delta']:+.1f}{suffix})"
        )
    for ev in events[:4]:
        lines.append(f"• <b>구조 변화:</b> {html.escape(ev['event'])}")
        if ev.get("url"):
            lines.append(f'  <a href="{html.escape(ev["url"], quote=True)}">원문</a>')
    if not changes and not events:
        lines.append("• 의미 있는 신규 변화 없음")

    lines += [
        "",
        "<b>현재 병목</b>",
        f"• 지상형 변압기 {float(m.get('cw_padmount_transformer_low_weeks') or 0):.0f}~{float(m.get('cw_padmount_transformer_high_weeks') or 0):.0f}주"
        f" / 발전기 {float(m.get('cw_generator_low_weeks') or 0):.0f}~{float(m.get('cw_generator_high_weeks') or 0):.0f}주",
        f"• 중압배전반 {float(m.get('cw_mv_switchgear_low_weeks') or 0):.0f}~{float(m.get('cw_mv_switchgear_high_weeks') or 0):.0f}주"
        f" / 저압배전반 {float(m.get('cw_lv_switchgear_low_weeks') or 0):.0f}~{float(m.get('cw_lv_switchgear_high_weeks') or 0):.0f}주"
        f" / UPS {float(m.get('cw_ups_low_weeks') or 0):.0f}~{float(m.get('cw_ups_high_weeks') or 0):.0f}주",
        f"• 대형변압기 별도 기준 {float(m.get('large_transformer_low_weeks') or 0):.0f}~{float(m.get('large_transformer_high_weeks') or 0):.0f}주"
        f" / 계통대기 {float(m.get('queue_projects') or 0):,.0f}개·{float(m.get('queue_gw') or 0):,.0f}GW",
        "",
        "<b>의미</b>",
        "• 건물·GPU가 준비돼도 변압기→배전반→발전기→UPS→계통접속 중 가장 늦은 장비가 실제 전원 인가 시점을 결정합니다.",
        "",
        "<b>관련 기업</b>",
        "• 변압기: Hitachi Energy·GE Vernova·Siemens Energy / 효성중공업·HD현대일렉트릭·LS ELECTRIC",
        "• 배전반·UPS: Schneider Electric·Eaton·ABB·Vertiv·LS ELECTRIC",
        "• 발전기: Caterpillar·Cummins·Rolls-Royce mtu",
        "",
        "<b>다음 확인</b>",
        "• 납기 범위 변화 / 생산개시·증설 / 대형 공급계약 / 데이터센터 전원 인가일",
    ]

    urls = []
    for ev in events:
        url = str(ev.get("url") or "")
        if url and url not in urls:
            urls.append(url)
    if urls:
        lines += ["", "<b>원문</b>"]
        for url in urls[:3]:
            lines.append(f'• <a href="{html.escape(url, quote=True)}">근거 원문</a>')

    return "\n".join(lines).strip() + "\n"

def discover(now: datetime, seen_urls: set[str]) -> tuple[list[dict], list[dict]]:
    """Combine publisher URLs from independent indexes without asserting source availability."""
    metric_obs: list[dict] = []
    events: list[dict] = []
    cutoff = now - timedelta(days=90)
    event_cutoff = now - timedelta(days=3)
    local_seen = set()
    fetch_budget = 22
    fetched = 0
    DISCOVERY_HEALTH.clear()
    DISCOVERY_HEALTH.update(
        rss_ok=0, rss_failed=0, urls_resolved=0, pages_opened=0,
        bing_ok=0, bing_failed=0, google_ok=0, gdelt_ok=0, gdelt_failed=0,
        news_candidates=0,
    )
    pivot = (now.toordinal() * 12 + now.hour // 2) % len(SEARCHES)
    ordered = SEARCHES[pivot:] + SEARCHES[:pivot]

    def examine(items: list[dict]) -> None:
        nonlocal fetched
        attempted_this_query = 0
        for item in items[:12]:
            url = direct_url(item)
            if not url:
                continue
            DISCOVERY_HEALTH["urls_resolved"] += 1
            if url in local_seen:
                continue
            local_seen.add(url)
            pub = item.get("published_at_kst") or ""
            try:
                dt = datetime.fromisoformat(pub) if pub else None
            except Exception:
                dt = None
            if dt and dt < cutoff:
                continue
            base = clean_text(f"{item.get('title','')} {item.get('description','')}")
            if not any(term in base.lower() for term in MATERIAL_TERMS):
                continue
            DISCOVERY_HEALTH["news_candidates"] += 1
            if fetched >= fetch_budget or attempted_this_query >= 2:
                continue
            attempted_this_query += 1
            fetched += 1
            body = article_text(url)
            if not body:
                # A search snippet alone cannot confirm a sale, contract, or shipment.
                continue
            DISCOVERY_HEALTH["pages_opened"] += 1
            text = clean_text(f"{base} {body}")
            metrics = parse_metrics(text)
            if metrics:
                metric_obs.append({
                    "url": url, "published_at_kst": pub, "metrics": metrics,
                    "rank": source_rank(url), "title": item.get("title") or "",
                })
            # Limit newly reindexed older stories after a feed recovery.
            # GDELT's first-seen time is not an actual publication timestamp.
            if url not in seen_urls and dt and event_cutoff <= dt <= now + timedelta(hours=3):
                ev = structural_event(base, url)
                # A verified supplier release may put the signed MW amount in
                # its article body, not the indexed headline/summary. Never
                # apply the body fallback to a secondary-market rumour.
                if not ev and source_rank(url) >= 3:
                    body_deal = structural_event(body[:12000], url)
                    if body_deal == "미국 AI 데이터센터용 가스터빈·항공기 엔진 전환 설비 확정 공급·구매계약":
                        ev = body_deal
                if ev:
                    events.append({
                        "event": ev, "url": url, "published_at_kst": pub,
                        "title": item.get("title") or "", "rank": source_rank(url),
                    })

    bing_blocked = False
    for kind, query in ordered:
        items = []
        if not bing_blocked:
            try:
                items = read_bing_rss(kind, query)
                DISCOVERY_HEALTH["bing_ok"] += 1
                DISCOVERY_HEALTH["rss_ok"] += 1
            except Exception:
                bing_blocked = True
                DISCOVERY_HEALTH["bing_failed"] += 1
        if not items:
            try:
                items = read_rss(kind, query)
                DISCOVERY_HEALTH["google_ok"] += 1
                DISCOVERY_HEALTH["rss_ok"] += 1
            except Exception:
                DISCOVERY_HEALTH["rss_failed"] += 1
                continue
        examine(items)

    # Independent publisher URL index if search feeds did not yield readable bodies.
    if not DISCOVERY_HEALTH["pages_opened"]:
        subjects = (
            '"gas turbine" "data center"',
            '"power transformer" "data center"',
            '"interconnection" "data center"',
        )
        query = subjects[(now.toordinal() + now.hour) % len(subjects)]
        try:
            indexed = gdelt_recent_articles(query)
            DISCOVERY_HEALTH["gdelt_ok"] += 1
            examine(indexed)
        except Exception:
            DISCOVERY_HEALTH["gdelt_failed"] += 1

    metric_obs.sort(key=lambda x: (x["rank"], x.get("published_at_kst") or ""), reverse=True)
    events.sort(key=lambda x: (x["rank"], x.get("published_at_kst") or ""), reverse=True)
    return metric_obs, events


def merge_verified_metrics(previous: dict, observations: list[dict]) -> tuple[dict, list[str]]:
    latest = copy.deepcopy(previous)
    evidence = []
    claimed = set()
    for obs in observations:
        if obs["rank"] < 2:
            continue
        for key, value in (obs.get("metrics") or {}).items():
            if key in claimed:
                continue
            if key.startswith("bushing_") and obs["rank"] < 3:
                continue
            latest[key] = value
            claimed.add(key)
            evidence.append(obs["url"])
    return latest, list(dict.fromkeys(evidence))


def month_shift(year: int, month: int, delta: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta
    return total // 12, total % 12 + 1


def month_key(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def census_port_hs6_zip_url(year: int, month: int) -> str:
    yy = year % 100
    return (
        f"https://www.census.gov/trade/downloads/{year}/Port/im_hs6_m/"
        f"PORTHS6MM{yy:02d}{month:02d}.ZIP"
    )


def parse_fixed_int(value: str) -> int:
    value = (value or "").strip()
    if not value:
        return 0
    return int(value)


def parse_census_port_hs6_zip(raw: bytes, year: int, month: int) -> dict:
    target = set(TRANSFORMER_LIQUID_HS6 + TRANSFORMER_OTHER_LARGE_HS6)
    totals: dict[str, dict[str, int]] = {code: {} for code in target}
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        suffixes = (
            f"PORTHS6MM{year % 100:02d}{month:02d}.TXT",
            f"DPORTHS6I{year % 100:02d}{month:02d}.TXT",
        )
        names = [
            name for name in zf.namelist()
            if any(name.upper().endswith(sfx) for sfx in suffixes)
        ]
        if not names:
            names = [
                name for name in zf.namelist()
                if name.upper().endswith(".TXT")
                and any(k in name.upper() for k in ("PORTHS6MM", "DPORTHS6I"))
            ]
        if not names:
            raise ValueError(f"Census Port HS6 import data file not found in ZIP; names={zf.namelist()[:20]}")
        with zf.open(names[0]) as fh:
            for raw_line in fh:
                line = raw_line.decode("ascii", errors="ignore").rstrip("\r\n")
                commodity = line[0:6]
                if commodity not in target:
                    continue
                if len(line) < 35 or not line[6:10].isdigit() or not line[20:35].strip().isdigit():
                    raise ValueError("malformed target Census record")
                cty_code = line[6:10]
                rec_year = parse_fixed_int(line[14:18])
                rec_month = parse_fixed_int(line[18:20])
                if rec_year != year or rec_month != month:
                    continue
                value_mo = parse_fixed_int(line[20:35])
                if value_mo < 0:
                    raise ValueError("negative Census import value")
                totals[commodity][cty_code] = totals[commodity].get(cty_code, 0) + value_mo

    missing = [code for code in TRANSFORMER_LIQUID_HS6 if not totals[code] or sum(totals[code].values()) <= 0]
    if missing:
        raise ValueError("incomplete Census liquid-transformer HS6 scope: " + ",".join(missing))
    return totals


def summarize_trade_scope(totals: dict[str, dict[str, int]], codes: tuple[str, ...]) -> dict:
    by_country: dict[str, int] = {}
    for code in codes:
        for cty, value in (totals.get(code) or {}).items():
            by_country[cty] = by_country.get(cty, 0) + int(value)
    world = sum(by_country.values())
    if world <= 0:
        return {"world_usd": 0, "china_usd": 0, "korea_usd": 0, "china_share_pct": 0.0, "korea_share_pct": 0.0, "top_origins": []}
    china = by_country.get("5700", 0)
    korea = by_country.get("5800", 0)
    top = sorted(by_country.items(), key=lambda kv: kv[1], reverse=True)[:6]
    return {
        "world_usd": world,
        "china_usd": china,
        "korea_usd": korea,
        "china_share_pct": china / world * 100.0,
        "korea_share_pct": korea / world * 100.0,
        "top_origins": [
            {
                "cty_code": cty,
                "name": COUNTRY_NAMES.get(cty, f"국가코드 {cty}"),
                "usd": value,
                "share_pct": value / world * 100.0,
            }
            for cty, value in top
        ],
    }


def fetch_transformer_trade_month(year: int, month: int) -> dict:
    url = census_port_hs6_zip_url(year, month)
    raw = fetch(url, timeout=60)
    totals = parse_census_port_hs6_zip(raw, year, month)
    return {
        "month": month_key(year, month),
        "source_url": url,
        "source_kind": "U.S. Census Bureau Port HS6 monthly general imports",
        "primary_850423": summarize_trade_scope(totals, TRANSFORMER_PRIMARY_HS6),
        "liquid_850421_23": summarize_trade_scope(totals, TRANSFORMER_LIQUID_HS6),
        "other_large_850434": summarize_trade_scope(totals, TRANSFORMER_OTHER_LARGE_HS6),
    }


def trade_share_delta(current: dict, previous: dict, field: str) -> float | None:
    if not current or not previous:
        return None
    return float(current.get(field) or 0.0) - float(previous.get(field) or 0.0)


def trade_substitution_signal(current: dict, previous: dict) -> bool:
    ch = trade_share_delta(current, previous, "china_share_pct")
    kr = trade_share_delta(current, previous, "korea_share_pct")
    return ch is not None and kr is not None and ch <= -1.0 and kr >= 1.0


def transformer_policy_effect_status(latest_month: str, history: dict) -> str:
    if not latest_month:
        return "수입통계 미확보"
    if latest_month <= "2026-08":
        return "정책효과 판단 보류 — EO 14421 시행은 2026년 8월 26일이라 8월 수입과 인과관계를 단정하지 않음"
    keys = sorted(k for k in history if k >= "2026-09")
    if len(keys) >= 2:
        k1, k2 = keys[-2], keys[-1]
        y2, m2 = map(int, k2.split("-"))
        if k2 != latest_month or month_key(*month_shift(y2, m2, -1)) != k1:
            return "정책 이후 수입구조 추적 중 — 연속 기준월 자료 부족, 정책 인과관계 미확정"
        y1, m1 = map(int, k1.split("-"))
        py, pm = month_shift(y1, m1, -1)
        prev0 = history.get(month_key(py, pm), {}).get("liquid_850421_23") or {}
        cur1 = history.get(k1, {}).get("liquid_850421_23") or {}
        cur2 = history.get(k2, {}).get("liquid_850421_23") or {}
        if trade_substitution_signal(cur1, prev0) and trade_substitution_signal(cur2, cur1):
            return "중국↓·한국↑ 대체 패턴이 2개월 연속 관찰됨 — 정책과 방향은 일치하지만 DOE 개별 조치·기업 수주 확인 전 인과관계는 미확정"
    return "정책 이후 수입구조 추적 중 — 최소 2개월 연속 중국↓·한국↑와 실제 DOE 조치·기업 수주를 함께 확인"


def census_zip_404_status(now: datetime, year: int, month: int) -> str:
    """A missing ZIP alone is not proof that no report was published."""
    try:
        page = fetch("https://www.census.gov/foreign-trade/schedule.html", timeout=15).decode("utf-8", errors="replace")
        target = datetime(year, month, 1).strftime("%B %Y")
        for table in re.findall(r"<table\b[^>]*>.*?</table>", page, flags=re.I | re.S):
            plain = html.unescape(re.sub(r"<[^>]+>", " ", table))
            if "Statistical Month" not in " ".join(plain.split()):
                continue
            for row in re.findall(r"<tr\b[^>]*>.*?</tr>", table, flags=re.I | re.S):
                cells = [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", c)).split()) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, flags=re.I | re.S)]
                if len(cells) >= 2 and cells[0] == target:
                    release = datetime.strptime(cells[1], "%B %d, %Y").replace(hour=8, minute=30, tzinfo=ZoneInfo("America/New_York"))
                    return "scheduled_pending" if now < release else "release_due_zip_404"
            # Only the first (FT900) schedule, not advance-goods or steel.
            break
    except Exception:
        pass
    return "zip_404_release_unconfirmed"


def update_transformer_import_watch(now: datetime, previous: dict) -> tuple[dict, list[dict]]:
    latest = copy.deepcopy(previous or TRANSFORMER_IMPORT_BASELINE)
    if int(latest.get("version") or 0) < TRANSFORMER_IMPORT_VERSION:
        latest = copy.deepcopy(TRANSFORMER_IMPORT_BASELINE)
    latest.setdefault("history", {})
    events: list[dict] = []
    history = latest["history"]
    prior_latest = str(latest.get("latest_month") or "")

    if prior_latest:
        y, m = map(int, prior_latest.split("-"))
        candidates = [month_shift(y, m, 1)]
    else:
        candidates = [
            month_shift(now.year, now.month, -1),
            month_shift(now.year, now.month, -2),
            month_shift(now.year, now.month, -3),
        ]

    new_month: dict | None = None
    errors = []
    pending_month = ""
    for y, m in candidates:
        key = month_key(y, m)
        if key in history:
            continue
        try:
            new_month = fetch_transformer_trade_month(y, m)
            history[key] = new_month
            latest["latest_month"] = key
            pending_month = ""
            break
        except Exception as e:
            if getattr(e, "code", None) == 404:
                pending_month = key
                release_status = census_zip_404_status(now, y, m)
                if release_status != "scheduled_pending":
                    errors.append(f"{key}: {release_status}")
                continue
            errors.append(f"{key}: {type(e).__name__}: {str(e)[:180]}")

    if new_month and not prior_latest:
        cy, cm = map(int, new_month["month"].split("-"))
        for delta in (-1, -2, -12):
            y, m = month_shift(cy, cm, delta)
            key = month_key(y, m)
            if key in history:
                continue
            try:
                history[key] = fetch_transformer_trade_month(y, m)
            except Exception as e:
                errors.append(f"{key}: {type(e).__name__}")

    latest["history"] = {k: history[k] for k in sorted(history)[-18:]}
    latest["pending_month"] = pending_month
    latest["last_checked_at_kst"] = now.isoformat(timespec="seconds")
    latest["last_error"] = "; ".join(errors[-5:])

    if new_month:
        kind = "bootstrap" if not prior_latest else "monthly_release"
        events.append({"type": kind, "month": new_month["month"], "source_url": new_month["source_url"]})
    return latest, events


def usdkrw_rate() -> tuple[float | None, str]:
    try:
        raw = json.loads(fetch("https://api.frankfurter.app/latest?from=USD&to=KRW", timeout=12).decode("utf-8"))
        rate = float((raw.get("rates") or {}).get("KRW"))
        date = str(raw.get("date") or "")
        if 500 <= rate <= 3000:
            return rate, date
    except Exception:
        pass
    return None, ""


def usd_text(value: float, rate: float | None) -> str:
    usd_m = float(value) / 1_000_000.0
    if rate is None:
        return f"{usd_m:,.1f}백만달러"
    krw_eok = float(value) * rate / 100_000_000.0
    if krw_eok >= 10000:
        jo = int(krw_eok // 10000)
        rem = int(round(krw_eok - jo * 10000))
        won = f"약 {jo}조{rem:,}억원" if rem else f"약 {jo}조원"
    else:
        won = f"약 {krw_eok:,.0f}억원"
    return f"{usd_m:,.1f}백만달러({won})"


def build_transformer_import_alert(event: dict, trade_state: dict, rate_info=None) -> str:
    history = trade_state.get("history") or {}
    key = str(event.get("month") or trade_state.get("latest_month") or "")
    current = history.get(key) or {}
    if not current:
        return ""
    y, m = map(int, key.split("-"))
    py, pm = month_shift(y, m, -1)
    yy, ym = month_shift(y, m, -12)
    prev = history.get(month_key(py, pm)) or {}
    yoy = history.get(month_key(yy, ym)) or {}
    cur_large = current.get("primary_850423") or {}
    cur_liquid = current.get("liquid_850421_23") or {}
    prev_liquid = prev.get("liquid_850421_23") or {}
    yoy_liquid = yoy.get("liquid_850421_23") or {}
    prev_large = prev.get("primary_850423") or {}
    ch_large_mom = trade_share_delta(cur_large, prev_large, "china_share_pct")
    kr_large_mom = trade_share_delta(cur_large, prev_large, "korea_share_pct")
    ch_mom = trade_share_delta(cur_liquid, prev_liquid, "china_share_pct")
    kr_mom = trade_share_delta(cur_liquid, prev_liquid, "korea_share_pct")
    ch_yoy = trade_share_delta(cur_liquid, yoy_liquid, "china_share_pct")
    kr_yoy = trade_share_delta(cur_liquid, yoy_liquid, "korea_share_pct")
    rate, rate_date = usdkrw_rate() if rate_info is None else rate_info
    top = cur_liquid.get("top_origins") or []
    top_text = " / ".join(f"{x['name']} {float(x['share_pct']):.1f}%" for x in top[:4])
    policy_status = transformer_policy_effect_status(key, history)

    lines = [
        "<b>⚡ 미국 변압기 수입구조 월간 추적 — Census 공식값</b>",
        "",
        f"• <b>기준월:</b> {key} / U.S. Census Port HS6 일반수입·원산지 기준",
        f"• <b>대형 액체절연 변압기 HS 850423:</b> 중국 {float(cur_large.get('china_share_pct') or 0):.1f}%·{usd_text(float(cur_large.get('china_usd') or 0), rate)} / 한국 {float(cur_large.get('korea_share_pct') or 0):.1f}%·{usd_text(float(cur_large.get('korea_usd') or 0), rate)}",
        f"• <b>액체절연 전체 HS 850421~850423:</b> 중국 {float(cur_liquid.get('china_share_pct') or 0):.1f}%·{usd_text(float(cur_liquid.get('china_usd') or 0), rate)} / 한국 {float(cur_liquid.get('korea_share_pct') or 0):.1f}%·{usd_text(float(cur_liquid.get('korea_usd') or 0), rate)}",
    ]
    if ch_large_mom is not None and kr_large_mom is not None:
        lines.append(f"• <b>HS 850423 전월 대비:</b> 중국 {ch_large_mom:+.1f}%p / 한국 {kr_large_mom:+.1f}%p")
    if ch_mom is not None and kr_mom is not None:
        lines.append(f"• <b>HS 850421~850423 전월 대비:</b> 중국 {ch_mom:+.1f}%p / 한국 {kr_mom:+.1f}%p")
        if ch_mom <= -1.0 and kr_mom >= 1.0:
            if ch_large_mom is not None and kr_large_mom is not None and not (ch_large_mom <= -1.0 and kr_large_mom >= 1.0):
                lines.append("• <b>현재 판정:</b> 액체절연 전체에서는 중국↓·한국↑가 보이지만, 10,000kVA 초과 HS 850423에서는 같은 대체 패턴이 확인되지 않아 ‘대형변압기 한국 대체’로 확대해석하지 않습니다.")
            else:
                lines.append("• <b>현재 판정:</b> 중국↓·한국↑ 대체 방향이 관찰됐지만 한 달 자료만으로 구조적 전환이나 정책 인과관계를 확정하지 않습니다.")
    if ch_yoy is not None and kr_yoy is not None:
        lines.append(f"• <b>전년동월 대비 점유율:</b> 중국 {ch_yoy:+.1f}%p / 한국 {kr_yoy:+.1f}%p")
    if top_text:
        lines.append(f"• <b>상위 원산지:</b> {html.escape(top_text)}")
    lines += [
        "",
        "<b>정책 판정</b>",
        f"• {html.escape(policy_status)}",
        "• EO 14421은 모든 중국산 변압기의 일괄 금지가 아닙니다. HTS 통계에는 전압·Covered Foreign Entity·DOE 개별 위험판정이 없어 수입감소를 정책효과로 자동 승격하지 않습니다.",
        "",
        "<b>한국 업체 실적 연결</b>",
        "• 중국 비중↓ + 한국 비중↑가 연속 확인되고 효성중공업·HD현대일렉트릭·LS ELECTRIC의 북미 신규수주·수주잔고·가격·가동률이 함께 증가할 때 실적 전환 신뢰도를 높입니다.",
        "",
        f'• <a href="{html.escape(str(current.get("source_url") or ""), quote=True)}">U.S. Census 원자료</a>',
        f'• <a href="{html.escape(str((trade_state.get("policy") or {}).get("whitehouse") or ""), quote=True)}">EO 14421 원문</a>',
    ]
    if rate is not None:
        lines.append(f"• 환율 기준: 1달러={rate:,.2f}원, {html.escape(rate_date or '최신 확인값')}")
    return "\n".join(lines).strip() + "\n"



def parse_korea_kcs_hs6_response(xml_bytes: bytes, hs6: str, ym: str, country: str = "US") -> dict:
    """Fail closed on bad API response, missing period, mixed six/ten-digit levels."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ValueError("kcs_invalid_xml") from exc
    code = (root.findtext(".//resultCode") or "").strip()
    if code != "00":
        raise ValueError("kcs_result_" + (code or "missing"))
    rows = []
    for item in root.findall(".//item"):
        h = (item.findtext("hsCd") or "").strip().replace(".", "")
        period = (item.findtext("year") or "").strip().replace(".", "").replace("-", "")
        cty = (item.findtext("statCd") or "").strip().upper()
        if not h.startswith(hs6) or period != ym or cty != country:
            continue
        if len(h) not in (6, 10):
            continue
        usd = int((item.findtext("expDlr") or "0").replace(",", ""))
        weight = int((item.findtext("expWgt") or "0").replace(",", ""))
        if usd < 0 or weight < 0:
            raise ValueError("negative_official_export_amount")
        rows.append((h, usd, weight))
    # Both parent HS6 totals and HSK10 child codes can appear.  Never double-count.
    six = [x for x in rows if x[0] == hs6]
    ten = [x for x in rows if len(x[0]) == 10]
    if six:
        if len(six) != 1:
            raise ValueError("ambiguous_official_hs6_duplicate")
        selected = six
    elif ten:
        ids = [x[0] for x in ten]
        if len(set(ids)) != len(ids):
            raise ValueError("ambiguous_official_hsk10_duplicate")
        selected = ten
    else:
        raise LookupError("no_official_row_for_period")
    return {
        "hs6": hs6, "month": ym[:4] + "-" + ym[4:],
        "country": country, "export_usd": sum(x[1] for x in selected),
        "net_weight_kg": sum(x[2] for x in selected),
        "level": "HS6" if six else "HSK10_SUM",
    }


def fetch_korea_kcs_hs6_month(hs6: str, ym: str, country: str = "US") -> dict:
    secret = os.environ.get("KCS_DATA_GO_SERVICE_KEY", "").strip()
    if not secret:
        raise PermissionError("kcs_service_key_missing")
    # Public Data Portal keys are sometimes stored URL-encoded.
    secret = urllib.parse.unquote(secret)
    params = {
        "serviceKey": secret, "strtYymm": ym, "endYymm": ym,
        "hsSgn": hs6, "cntyCd": country,
    }
    req = urllib.request.Request(
        KOREA_EXPORT_API_URL + "?" + urllib.parse.urlencode(params),
        headers={"User-Agent": UA},
    )
    # The URL can contain a credential; never log req.full_url or HTTPError.url.
    with urllib.request.urlopen(req, timeout=14) as result:
        payload = result.read(800_000)
    if len(payload) >= 800_000:
        raise ValueError("kcs_truncated_response")
    return parse_korea_kcs_hs6_response(payload, hs6, ym, country)


def assemble_korea_export_month(observations: list[dict], ym: str) -> dict:
    required = set(KOREA_EXPORT_HS6)
    by_code: dict[str, dict] = {}
    for row in observations:
        h = row.get("hs6")
        if h not in required or row.get("month") != ym:
            raise ValueError("kcs_wrong_scope_or_period")
        if h in by_code:
            raise ValueError("kcs_duplicate_hs")
        if row.get("country") != "US":
            raise ValueError("kcs_wrong_destination")
        by_code[h] = row
    if set(by_code) != required:
        raise ValueError("kcs_incomplete_hs_basket")
    usd = sum(by_code[h]["export_usd"] for h in required)
    kg = sum(by_code[h]["net_weight_kg"] for h in required)
    if usd <= 0 or kg <= 0:
        raise LookupError("kcs_no_complete_us_export_value_or_weight")
    return {
        "month": ym, "destination": "US",
        "source_kind": "관세청 국가·품목별 수출통계, 미국향 FOB 신고금액 및 순중량",
        "source_url": KOREA_EXPORT_API_DOC,
        "hs_codes": list(KOREA_EXPORT_HS6),
        "export_usd": usd, "net_weight_kg": kg, "average_usd_per_kg": usd / kg,
        "by_hs": {h: {"usd": by_code[h]["export_usd"], "kg": by_code[h]["net_weight_kg"]}
                  for h in sorted(required)},
    }


def korea_export_growth(current: dict, earlier: dict) -> dict | None:
    if not current or not earlier or current.get("hs_codes") != earlier.get("hs_codes"):
        return None
    if current.get("destination") != earlier.get("destination"):
        return None
    if not all(earlier.get(k, 0) > 0 and current.get(k, 0) > 0
               for k in ("export_usd", "net_weight_kg")):
        return None
    value = (current["export_usd"] / earlier["export_usd"] - 1) * 100
    weight = (current["net_weight_kg"] / earlier["net_weight_kg"] - 1) * 100
    price = (current["average_usd_per_kg"] / earlier["average_usd_per_kg"] - 1) * 100
    # Algebraic unit-value identity: 1+value=(1+weight)*(1+price).
    if abs((1 + weight / 100) * (1 + price / 100) - (1 + value / 100)) > 1e-8:
        raise ArithmeticError("kcs_unit_value_reconciliation")
    return {"value_pct": value, "weight_pct": weight, "unit_value_pct": price}


def korea_claim_implied_weight_growth(value_change: float, unit_change: float) -> float:
    if unit_change <= -100:
        raise ValueError("zero_or_negative_unit_value")
    return ((1 + value_change / 100) / (1 + unit_change / 100) - 1) * 100


def kcs_error_category(exc: Exception) -> str:
    """Only stable, credential-free error categories are written to state."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403):
            return "kcs_http_access_denied"
        if exc.code in (429, 500, 502, 503, 504):
            return "kcs_http_retryable"
        return "kcs_http_error"
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", None)
        if isinstance(reason, socket.gaierror):
            return "kcs_dns_unavailable"
        if isinstance(reason, (socket.timeout, TimeoutError)):
            return "kcs_network_timeout"
        return "kcs_network_unavailable"
    if isinstance(exc, PermissionError):
        return "kcs_key_missing"
    if isinstance(exc, ValueError):
        error_code = str(exc)
        if error_code in ("kcs_result_20", "kcs_result_21"):
            return "kcs_service_access_denied"
        if error_code == "kcs_result_30":
            return "kcs_key_unregistered"
        if error_code == "kcs_result_31":
            return "kcs_key_expired"
        if error_code in ("kcs_result_22", "kcs_result_23"):
            return "kcs_http_retryable"
        return "kcs_invalid_response"
    if isinstance(exc, LookupError):
        return "kcs_no_official_rows"
    return "kcs_unexpected_error"


def kcs_retry_due(now: datetime, previous: dict, key_available: bool, force: bool = False) -> bool:
    if not key_available:
        return previous.get("last_status") != "kcs_key_missing"
    if force:
        return True
    if previous.get("fetch_revision") != KOREA_EXPORT_FETCH_REVISION:
        return True
    if previous.get("last_status") == "kcs_key_missing":
        return True
    if previous.get("last_attempt_day") != now.strftime("%Y-%m-%d"):
        return True
    # The watcher runs every two hours. Recheck an unpublished latest month on
    # that cadence, while keeping daily backoff for an already verified month.
    # Transient upstream failures also remain retryable after 90 minutes.
    retryable = (
        previous.get("last_status") == "month_unpublished"
        or previous.get("last_error_kind") in (
            "kcs_dns_unavailable", "kcs_network_timeout", "kcs_network_unavailable",
            "kcs_http_retryable",
        )
    )
    if not retryable:
        return False
    try:
        past = datetime.fromisoformat(str(previous["last_attempt_at_kst"]))
        return (now - past).total_seconds() >= 90 * 60
    except (ValueError, KeyError, TypeError):
        return True


def record_kcs_connection_recovery(now: datetime, latest: dict, events: list[dict]) -> None:
    """A verified prior month proves API access, even if the latest month has no rows."""
    if latest.get("last_status") not in ("verified", "month_unpublished"):
        return
    history = latest.get("official_us_by_month") or {}
    if not history:
        return
    if not latest.get("source_blocker_notified"):
        return
    latest["source_blocker_notified"] = False
    if latest.get("connection_restored_notified"):
        return
    try:
        fetched_at = datetime.fromisoformat(str(latest.get("last_attempt_at_kst") or ""))
        recent = 0 <= (now - fetched_at).total_seconds() <= 24 * 3600
    except (ValueError, TypeError):
        recent = False
    if recent:
        latest["connection_restored_notified"] = True
        events.append({
            "kind": "kcs_connection_restored",
            "month": str(latest.get("latest_official_us_month") or sorted(history)[-1]),
        })


def update_korea_export_watch(now: datetime, previous: dict) -> tuple[dict, list[dict]]:
    latest = copy.deepcopy(previous) if int(previous.get("version") or 0) >= KOREA_EXPORT_VERSION else copy.deepcopy(KOREA_EXPORT_BASELINE)
    latest.setdefault("official_us_by_month", {})
    events = []
    if not latest.get("baseline_notified"):
        events.append({"kind": "article_reference", "month": "2026-09"})
        latest["baseline_notified"] = True

    today = now.strftime("%Y-%m-%d")
    key_available = bool(os.environ.get("KCS_DATA_GO_SERVICE_KEY", "").strip())
    # A deliberate GitHub Actions re-run must actually recheck credentials.
    # Ordinary runs use daily backoff only after a verified or nonretryable state.
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1").strip()
    forced_by_rerun = attempt.isdecimal() and int(attempt) > 1
    if not kcs_retry_due(now, latest, key_available, force=forced_by_rerun):
        # Migration guard: a prior access-denied state is still a material
        # operator blocker even if this attempt is throttled for the same day.
        denied = {
            "kcs_http_access_denied", "kcs_service_access_denied",
            "kcs_key_unregistered", "kcs_key_expired",
        }
        if (key_available and latest.get("last_error_kind") in denied
                and not latest.get("source_blocker_notified")):
            latest["last_status"] = "kcs_access_denied"
            latest["source_blocker_notified"] = True
            latest["connection_restored_notified"] = False
            y, m = month_shift(now.year, now.month, -1)
            events.append({"kind": "kcs_access_blocker", "month": month_key(y, m)})
        record_kcs_connection_recovery(now, latest, events)
        schedule_korea_export_layout_upgrade(latest, events)
        return latest, events
    latest["last_checked_at_kst"] = now.isoformat(timespec="seconds")
    if not key_available:
        latest["last_status"] = "kcs_key_missing"
        latest["last_error_kind"] = "kcs_key_missing"
        return latest, events
    latest["last_attempt_day"] = today
    latest["last_attempt_at_kst"] = now.isoformat(timespec="seconds")
    latest["fetch_revision"] = KOREA_EXPORT_FETCH_REVISION

    y, m = month_shift(now.year, now.month, -1)
    months = [
        month_key(y, m),
        month_key(*month_shift(y, m, -1)),
        month_key(*month_shift(y, m, -12)),
    ]
    errors = []
    valid = {}
    for month in months:
        ym = month.replace("-", "")
        observations = []
        for code in KOREA_EXPORT_HS6:
            try:
                observations.append(fetch_korea_kcs_hs6_month(code, ym))
            except Exception as exc:
                # Do not surface credential-bearing URL or potentially sensitive raw payloads.
                errors.append(kcs_error_category(exc))
                break
        if len(observations) != len(KOREA_EXPORT_HS6):
            continue
        try:
            snap = assemble_korea_export_month(observations, month)
            valid[month] = snap
        except (ValueError, LookupError):
            errors.append("incomplete_or_invalid_official_month")

    store = latest["official_us_by_month"]
    for month, snap in valid.items():
        before = store.get(month)
        store[month] = snap
        if month < "2026-09":
            continue  # Earlier periods are comparisons, not new news.
        if not before:
            events.append({"kind": "official_us_month", "month": month})
        elif (abs(snap["export_usd"] - before["export_usd"]) >= 1_000_000
              or abs(snap["net_weight_kg"] / before["net_weight_kg"] - 1) >= 0.01):
            events.append({"kind": "official_us_revision", "month": month})
    latest["official_us_by_month"] = {k: store[k] for k in sorted(store)[-18:]}
    if store:
        latest["latest_official_us_month"] = sorted(store)[-1]
    access_denied = {
        "kcs_http_access_denied", "kcs_service_access_denied",
        "kcs_key_unregistered", "kcs_key_expired",
    }
    if month_key(y, m) in valid:
        latest["last_status"] = "verified"
        latest["source_blocker_notified"] = False
    elif any(err in access_denied for err in errors):
        latest["last_status"] = "kcs_access_denied"
    elif "kcs_no_official_rows" in errors and len(set(errors)) == 1:
        latest["last_status"] = "month_unpublished"
    elif errors:
        latest["last_status"] = "kcs_upstream_unavailable"
    else:
        latest["last_status"] = "no_data"
    latest["last_error_kind"] = errors[0] if errors else ""
    if latest["last_status"] == "kcs_access_denied" and not previous.get("source_blocker_notified"):
        latest["source_blocker_notified"] = True
        latest["connection_restored_notified"] = False
        events.append({"kind": "kcs_access_blocker", "month": month_key(y, m)})
    record_kcs_connection_recovery(now, latest, events)
    schedule_korea_export_layout_upgrade(latest, events)
    return latest, events



def validate_korea_export_snapshot(snapshot: dict, expected_month: str) -> None:
    """Require one exact U.S./HS basket and lossless by-HS totals before display."""
    if not isinstance(snapshot, dict):
        raise ValueError("kcs_alert_snapshot_missing")
    if snapshot.get("month") != expected_month or snapshot.get("destination") != "US":
        raise ValueError("kcs_alert_wrong_period_or_destination")
    if snapshot.get("hs_codes") != list(KOREA_EXPORT_HS6):
        raise ValueError("kcs_alert_wrong_hs_basket")
    by_hs = snapshot.get("by_hs") or {}
    if set(by_hs) != set(KOREA_EXPORT_HS6):
        raise ValueError("kcs_alert_incomplete_hs_data")
    dollars = snapshot.get("export_usd")
    kg = snapshot.get("net_weight_kg")
    if type(dollars) is not int or type(kg) is not int or dollars <= 0 or kg <= 0:
        raise ValueError("kcs_alert_invalid_total")
    for code in KOREA_EXPORT_HS6:
        piece = by_hs[code]
        if not isinstance(piece, dict):
            raise ValueError("kcs_alert_invalid_hs_row")
        for key in ("usd", "kg"):
            if type(piece.get(key)) is not int or piece[key] < 0:
                raise ValueError("kcs_alert_invalid_hs_row")
    if sum(by_hs[c]["usd"] for c in KOREA_EXPORT_HS6) != dollars:
        raise ValueError("kcs_alert_value_sum_mismatch")
    if sum(by_hs[c]["kg"] for c in KOREA_EXPORT_HS6) != kg:
        raise ValueError("kcs_alert_weight_sum_mismatch")
    avg = snapshot.get("average_usd_per_kg")
    if avg is not None and abs(float(avg) - dollars / kg) > 0.000001:
        raise ValueError("kcs_alert_unit_value_mismatch")


def korea_export_tonnes(kg: int) -> str:
    return f"{kg / 1000:,.3f}톤"


def korea_export_dollars(usd: int, rate: float | None) -> str:
    """Two-decimal million-USD display; KRW only when exchange rate was fetched."""
    if type(usd) is not int or usd < 0:
        raise ValueError("kcs_alert_invalid_usd")
    label = f"{usd / 1_000_000:,.2f}백만달러"
    if rate is not None:
        label += f"(약 {usd * rate / 100_000_000:,.0f}억원)"
    return label


def korea_export_direction(delta: float, growth_pct: float, unit_text: str) -> str:
    if delta > 0:
        return f"{unit_text} 증가 (+{growth_pct:.1f}%)"
    if delta < 0:
        return f"{unit_text} 감소 ({growth_pct:.1f}%)"
    return f"{unit_text} 변동 없음 (0.0%)"


def korea_export_readable_alert(event: dict, data: dict, us_imports: dict, rate_info=None) -> str:
    month = str(event.get("month") or "")
    history = data.get("official_us_by_month") or {}
    current = history.get(month)
    validate_korea_export_snapshot(current, month)
    y, m = map(int, month.split("-"))
    py, pm = month_shift(y, m, -1)
    yy, ym = month_shift(y, m, -12)
    prev_month, year_month = month_key(py, pm), month_key(yy, ym)
    prev, last_year = history.get(prev_month), history.get(year_month)
    if prev is not None:
        validate_korea_export_snapshot(prev, prev_month)
    if last_year is not None:
        validate_korea_export_snapshot(last_year, year_month)

    rate, rate_day = usdkrw_rate() if rate_info is None else rate_info
    lines = [
        f"<b>한국→미국 변압기 수출 | {y}년 {m}월</b>",
        "관세청 미국향 통관 원자료 · HS 850422·850423·850434",
        "",
        "<b>1. 수출 중량(순중량)</b>",
        f"이번 달: <b>{korea_export_tonnes(current['net_weight_kg'])}</b> ({current['net_weight_kg']:,}kg)",
    ]
    if prev:
        diff = current["net_weight_kg"] - prev["net_weight_kg"]
        change = (current["net_weight_kg"] / prev["net_weight_kg"] - 1) * 100
        lines += [
            f"전월 {korea_export_tonnes(prev['net_weight_kg'])} → 이번 달 {korea_export_tonnes(current['net_weight_kg'])}",
            "<b>전월보다 " + korea_export_direction(
                diff, change, korea_export_tonnes(abs(diff))
            ) + "</b>",
        ]
    else:
        lines.append("전월 중량 증감: 비교 원자료 미확인")
    if last_year:
        diff = current["net_weight_kg"] - last_year["net_weight_kg"]
        change = (current["net_weight_kg"] / last_year["net_weight_kg"] - 1) * 100
        lines.append(
            f"전년동월 {korea_export_tonnes(last_year['net_weight_kg'])} 대비 <b>"
            + korea_export_direction(diff, change, korea_export_tonnes(abs(diff)))
            + "</b>"
        )
    else:
        lines.append("전년동월 중량 증감: 비교 원자료 미확인")

    lines += [
        "",
        "<b>2. 수출금액(FOB)</b>",
        "이번 달: <b>" + korea_export_dollars(current["export_usd"], rate) + "</b>",
    ]
    if prev:
        diff = current["export_usd"] - prev["export_usd"]
        change = (current["export_usd"] / prev["export_usd"] - 1) * 100
        lines += [
            f"전월 {korea_export_dollars(prev['export_usd'], rate)} → 이번 달 {korea_export_dollars(current['export_usd'], rate)}",
            "<b>전월보다 " + korea_export_direction(
                diff, change, korea_export_dollars(abs(diff), rate)
            ) + "</b>",
        ]
    else:
        lines.append("전월 금액 증감: 비교 원자료 미확인")
    if last_year:
        diff = current["export_usd"] - last_year["export_usd"]
        change = (current["export_usd"] / last_year["export_usd"] - 1) * 100
        lines.append(
            f"전년동월 {korea_export_dollars(last_year['export_usd'], rate)} 대비 <b>"
            + korea_export_direction(diff, change, korea_export_dollars(abs(diff), rate))
            + "</b>"
        )
    else:
        lines.append("전년동월 금액 증감: 비교 원자료 미확인")

    lines += ["", "<b>3. 중량당 수출금액</b>"]
    cur_unit = current["export_usd"] / current["net_weight_kg"]
    if prev:
        prior_unit = prev["export_usd"] / prev["net_weight_kg"]
        d = cur_unit - prior_unit
        pct = (cur_unit / prior_unit - 1) * 100
        lines.append(
            f"전월 {prior_unit:.2f} → 이번 달 {cur_unit:.2f}달러/kg · "
            + korea_export_direction(d, pct, f"{abs(d):.2f}달러/kg")
        )
    if last_year:
        prior_unit = last_year["export_usd"] / last_year["net_weight_kg"]
        d = cur_unit - prior_unit
        pct = (cur_unit / prior_unit - 1) * 100
        lines.append(
            f"전년동월 {prior_unit:.2f} → 이번 달 {cur_unit:.2f}달러/kg · "
            + korea_export_direction(d, pct, f"{abs(d):.2f}달러/kg")
        )
    lines.append("※ 중량당 금액은 품목 혼합의 영향을 받으며 개별 계약단가가 아님.")

    if prev:
        lines += ["", "<b>4. 품목별 전월 수출 중량·금액 변화</b>"]
        names = {
            "850422": "액체절연 중형",
            "850423": "액체절연 10,000kVA 초과",
            "850434": "기타 500kVA 초과",
        }
        for code in KOREA_EXPORT_HS6:
            a, b = current["by_hs"][code], prev["by_hs"][code]
            kg_diff, usd_diff = a["kg"] - b["kg"], a["usd"] - b["usd"]
            kg_change = (a["kg"] / b["kg"] - 1) * 100 if b["kg"] > 0 else None
            kg_view = (korea_export_direction(kg_diff, kg_change, korea_export_tonnes(abs(kg_diff)))
                       if kg_change is not None else "전월 분모 0으로 증감률 계산 불가")
            usd_change = (a["usd"] / b["usd"] - 1) * 100 if b["usd"] > 0 else None
            usd_view = (korea_export_direction(usd_diff, usd_change, korea_export_dollars(abs(usd_diff), rate))
                        if usd_change is not None else "전월 분모 0으로 증감률 계산 불가")
            lines += [
                f"HS {code} ({names[code]})",
                f"  중량 {kg_view} / 금액 {usd_view}",
            ]
    us_period = str(us_imports.get("latest_month") or "미확인")
    lines += [
        "",
        "• 이 통계는 순중량이지 변압기 대수·정격용량·기업별 매출이 아닙니다.",
        "• 미국 수입통계 최신월: " + html.escape(us_period)
        + ". 관세청 FOB와 미국 원산지별 수입은 기간·평가·범위가 달라 직접 대조하지 않습니다.",
        "• 기업 실적: HD현대일렉트릭·효성중공업·LS ELECTRIC의 "
        "수주→납품→검수→매출인식→현금회수를 별도 추적합니다. 미국 현지 생산은 국내 수출에서 제외됩니다.",
        "• 실패 가능성(6~12개월): 공장 증설·시험·인증·검수 지연으로 "
        "수주 증가가 실제 출하·마진으로 이어지지 않는 경우.",
        f'• <a href="{KOREA_EXPORT_API_DOC}">관세청 API</a>'
        f' / <a href="{html.escape(str((data.get("reference") or KOREA_EXPORT_REFERENCE).get("source_url") or ""), quote=True)}">보도 원문(집계범위 별도)</a>',
    ]
    if rate is not None:
        lines.append(f"• 원화 환산: 1달러={rate:,.2f}원 ({html.escape(rate_day)} 기준)")
    else:
        lines.append("• 원화 환산: 환율 원자료 조회 실패로 생략")
    message = "\n".join(lines).strip() + "\n"
    if len(message) > 3400:
        raise ValueError("kcs_alert_message_too_long")
    return message


def schedule_korea_export_layout_upgrade(state: dict, events: list[dict]) -> None:
    """A single reformatted notice only; never reinterpret the first official release."""
    if int(state.get("alert_layout_version") or 0) >= KOREA_EXPORT_ALERT_LAYOUT_VERSION:
        return
    if state.get("last_status") != "verified":
        return
    month = str(state.get("latest_official_us_month") or "")
    if month != "2026-09":
        return
    if any(e.get("kind") in ("official_us_month", "official_us_revision") for e in events):
        state["alert_layout_version"] = KOREA_EXPORT_ALERT_LAYOUT_VERSION
        return
    history = state.get("official_us_by_month") or {}
    if month not in history:
        return
    validate_korea_export_snapshot(history[month], month)
    state["alert_layout_version"] = KOREA_EXPORT_ALERT_LAYOUT_VERSION
    events.append({"kind": "official_us_format_upgrade", "month": month})


def build_korea_export_alert(event: dict, data: dict, us_imports: dict, rate_info=None) -> str:
    if event.get("kind") in ("official_us_month", "official_us_revision", "official_us_format_upgrade"):
        return korea_export_readable_alert(event, data, us_imports, rate_info)
    if event.get("kind") == "kcs_connection_restored":
        months = sorted((data.get("official_us_by_month") or {}).keys())
        verified = ", ".join(months[-3:]) if months else "없음"
        return (
            "<b>관세청 미국향 변압기 수출통계 API 연결 확인</b>\n"
            f"• 공식 조회 성공 기준월: {html.escape(verified)}. "
            "HS 850422·850423·850434의 미국향 수출금액·순중량을 실제로 받았습니다.\n"
            + ("• 최신 대상월 원자료는 아직 완전한 품목별 조회 결과가 없어 보도 수치를 공식 확정값으로 처리하지 않습니다.\n"
               if data.get("last_status") == "month_unpublished" else
               "• 확인된 공식 기준월과 보도 집계범위를 분리하고, 확인되지 않은 수치는 공식값으로 처리하지 않습니다.\n")
            + "• 기존 2시간 간격 조회를 유지하며, 공식 월별 수치 확보 후 알립니다.\n"
            f'• <a href="{KOREA_EXPORT_API_DOC}">관세청 공식 API</a>\n'
        )
    if event.get("kind") == "kcs_access_blocker":
        return (
            "<b>한국 변압기 수출통계 검증 장애 — 접근 권한 확인 필요</b>\n"
            "• 관세청 품목별·국가별 수출입실적(GW) API에서 접근 거부 응답을 확인했습니다. "
            "기존 공공데이터 인증키는 전달되지만 이 서비스 이용 권한 또는 접속 제한이 확인되지 않습니다.\n"
            "• 필요한 조치: 공공데이터포털에서 '관세청_품목별 국가별 수출입실적(GW)' 활용신청·승인·키 등록·만료 및 서버 접근 제한을 확인하세요.\n"
            f"• 미검증 대상월: {html.escape(str(event.get('month') or '미확인'))} 미국향 HS 850422·850423·850434 실제 수출액·중량. "
            "기사의 2억7,800만 달러는 전 세계 수출 보도 수치로만 유지합니다.\n"
            "• 원자료가 확인될 때만 최초 공식 수치 알림을 전송하며, 같은 장애의 중복 알림은 차단합니다.\n"
            f'• <a href="{KOREA_EXPORT_API_DOC}">공공데이터포털 API 활용신청</a>\n'
        )
    claim = data.get("reference") or KOREA_EXPORT_REFERENCE
    rate, rate_day = usdkrw_rate() if rate_info is None else rate_info
    lines = [
        "<b>한국 중대형 변압기 수출·미국향 출하 검증</b>",
        f"• 구분: {'기사 기준선 신규 등록' if event['kind'] == 'article_reference' else '관세청 원자료 미국향 변압기 수출'}",
        "• 품목: HS 850422·850423·850434(보도 분류 기준). HS 850423은 10,000kVA 초과 액체절연 제품이며 다른 두 품목에는 중형 제품도 포함.",
    ]
    if event["kind"] == "article_reference":
        yoy_qty = korea_claim_implied_weight_growth(claim["yoy_pct"], claim["unit_price_yoy_pct"])
        mom_qty = korea_claim_implied_weight_growth(claim["mom_pct"], claim["unit_price_mom_pct"])
        lines.extend([
            f"• 2026년 9월 수출액: {usd_text(claim['monthly_usd'], rate)} / 전년동월 +{claim['yoy_pct']:.1f}% / 전월 +{claim['mom_pct']:.1f}% (기사 잠정치, 공식 HS 원자료 미대조).",
            f"• 수출단가: 전년동월 +{claim['unit_price_yoy_pct']:.1f}%, 전월 {claim['unit_price_mom_pct']:+.1f}% / 동일 분모 가정 환산 물량 변화: 전년 +{yoy_qty:.1f}%, 전월 +{mom_qty:.1f}%.",
            f"• 최근 12개월 수출액: {usd_text(claim['rolling_12m_usd'], rate)} / 증가율 +{claim['rolling_12m_yoy_pct']:.1f}% (기사 기준선).",
            "• 위 숫자는 기업별 매출, 제품 대수, 미국향 단독 실적이 아님. 공식 API 접근·품목범위가 확인되기 전까지 '공식 확정'으로 표시하지 않음.",
        ])
    month = event["month"]
    official = (data.get("official_us_by_month") or {}).get(month)
    if official and event["kind"] != "article_reference":
        lines.append(f"• 관세청 {month} 미국향 3개 HS 합계: {usd_text(official['export_usd'], rate)}, 순중량 {official['net_weight_kg']:,.0f}kg, 중량당 수출단가 {official['average_usd_per_kg']:.2f}달러/kg.")
        y, m = map(int, month.split("-"))
        history = data.get("official_us_by_month") or {}
        for delta, label in [(-1, "전월 대비"), (-12, "전년동월 대비")]:
            yy, mm = month_shift(y, m, delta)
            comparison = korea_export_growth(official, history.get(month_key(yy, mm)) or {})
            if comparison:
                lines.append(f"• {label}: 수출액 {comparison['value_pct']:+.1f}%, 순중량 {comparison['weight_pct']:+.1f}%, 단가 {comparison['unit_value_pct']:+.1f}%.")
        lines.append("• 관세청 미국향 FOB 수출과 U.S. Census 원산지 기준 수입은 도착시차·평가기준·품목범위가 달라 직접 합산·동일월 일치 판정 금지.")
    else:
        lines.append(f"• 관세청 미국향 검증상태: {html.escape(str(data.get('last_status') or '확인 전'))}; 값 확인 전 0달러로 대체하지 않음.")
    us_period = us_imports.get("latest_month") or "미확인"
    lines.extend([
        f"• 미국 원산지별 변압기 수입 최신 기준월: {us_period}. 서로 다른 기준월의 중국↓·한국↑와 한국 수출↑를 동일 사건으로 단정하지 않음.",
        "• 실적 연결: HD현대일렉트릭·효성중공업·LS ELECTRIC의 북미 수주잔고 → 실제 납품 → 검수·매출인식 → 현금회수 순으로 확인. 미국 현지공장 생산은 한국 수출에 포함되지 않음.",
        "• 실패 경로: 계약수주 증가에도 설비 증설·시험·인증 또는 검수 지연으로 출하·마진이 개선되지 않는 경우(위험 6~12개월).",
        f'• <a href="{html.escape(claim["source_url"], quote=True)}">기사 원문</a> / <a href="{KOREA_EXPORT_API_DOC}">관세청 통계 API 명세</a>',
    ])
    if rate is not None:
        lines.append(f"• 환율: 1달러={rate:,.2f}원({html.escape(rate_day)} 기준)")
    return "\n".join(lines).strip() + "\n"


def news_collection_outage(previous: dict, health: dict, now: datetime) -> tuple[dict, str]:
    """Separate persistent source blackout from a legitimately quiet news day."""
    previous = copy.deepcopy(previous or {})
    unreadable = (int(health.get("pages_opened") or 0) == 0
                  and int(health.get("news_candidates") or 0) == 0
                  and int(health.get("urls_resolved") or 0) == 0)
    # Some relevant article URLs can be decoded while publishers block bodies;
    # this also constitutes lost live confirmation, not an absence of events.
    if int(health.get("pages_opened") or 0) == 0 and int(health.get("rss_ok") or 0) >= 1:
        unreadable = True
    if not unreadable:
        previous["consecutive_failures"] = 0
        previous["alerted"] = False
        previous["last_success_at_kst"] = now.isoformat(timespec="seconds")
        return previous, ""
    previous["consecutive_failures"] = int(previous.get("consecutive_failures") or 0) + 1
    previous["last_failure_at_kst"] = now.isoformat(timespec="seconds")
    if previous["consecutive_failures"] < 2 or previous.get("alerted"):
        return previous, ""
    previous["alerted"] = True
    return previous, (
        "<b>미국 AI 전력망 감시 — 원천 수집 장애(운영 경보)</b>\n"
        "• 연속 2회 이상 기사 본문을 확보하지 못했습니다. "
        "이는 '산업 변화 없음'이 아니라 원천자료 검증 공백입니다.\n"
        "• Bing·Google 뉴스 원문 접근, GDELT 보조 색인, RSS 상태와 "
        "기사 본문 접근 실패 원인을 점검해야 합니다.\n"
        "• 정상 자료 수집이 복구되면 중복 경보를 해제하고 이후 신규 장애만 알립니다.\n"
    )


def main() -> None:
    now = datetime.now(ZoneInfo("Asia/Seoul"))
    TRANSFORMER_REPORT_PATH.unlink(missing_ok=True)
    KOREA_EXPORT_REPORT_PATH.unlink(missing_ok=True)
    state = load_json(STATE_PATH) or copy.deepcopy(BASELINE)
    previous_metrics = copy.deepcopy(state.get("metrics") or BASELINE["metrics"])
    for k, v in BASELINE["metrics"].items():
        previous_metrics.setdefault(k, v)
    seen_urls = set(state.get("seen_urls") or [])

    observations, events = discover(now, seen_urls)
    new_metrics, evidence_urls = merge_verified_metrics(previous_metrics, observations)
    changes = material_metric_changes(previous_metrics, new_metrics)
    transformer_imports, trade_events = update_transformer_import_watch(
        now,
        state.get("transformer_imports") or {},
    )
    korean_exports, export_events = update_korea_export_watch(
        now, state.get("korea_transformer_exports") or {},
    )

    latest = copy.deepcopy(state)
    latest["metrics"] = new_metrics
    latest["transformer_imports"] = transformer_imports
    latest["korea_transformer_exports"] = korean_exports
    latest["seen_urls"] = sorted(seen_urls | {x.get("url") for x in observations + events if x.get("url")})[-300:]
    latest["last_checked_at_kst"] = now.isoformat(timespec="seconds")
    latest["metric_observation_count"] = len(observations)
    latest["event_count"] = len(events)
    latest["latest_evidence_urls"] = evidence_urls[-20:]
    latest["discovery_health"] = dict(DISCOVERY_HEALTH)
    power_state, power_notice = power_upgrade(state.get("power_squeeze_alerts") or {}, now)
    latest["power_squeeze_alerts"] = power_state
    collection_state, outage_notice = news_collection_outage(
        state.get("news_collection_outage") or {}, DISCOVERY_HEALTH, now
    )
    latest["news_collection_outage"] = collection_state

    write_json(PENDING_PATH, latest)

    notify = bool(changes or events or trade_events or export_events or power_notice or outage_notice)
    if notify:
        ALERT_PATH.parent.mkdir(parents=True, exist_ok=True)
        blocks = []
        if power_notice:
            blocks.append(power_notice.strip())
        if outage_notice:
            blocks.append(outage_notice.strip())
        if changes or events:
            blocks.append(build_alert(changes, events, latest).strip())
        for trade_event in trade_events:
            rate_info = usdkrw_rate()
            block = build_transformer_import_alert(trade_event, transformer_imports, rate_info).strip()
            if block:
                write_json(TRANSFORMER_REPORT_PATH, {"month": trade_event["month"], "notice": block, "trade_state": transformer_imports, "rate": rate_info[0], "rate_date": rate_info[1]})
                blocks.append(block)
        export_specs = []
        prior_export = state.get("korea_transformer_exports") or {}
        for export_event in export_events:
            rate_info = usdkrw_rate()
            block = build_korea_export_alert(export_event, korean_exports, transformer_imports, rate_info).strip()
            if not block:
                raise ValueError("empty Korea export event")
            month = export_event["month"]
            export_specs.append({
                "kind": export_event["kind"], "month": month,
                "history": korean_exports.get("official_us_by_month") or {},
                "before": (prior_export.get("official_us_by_month") or {}).get(month),
                "reference": korean_exports.get("reference") or KOREA_EXPORT_REFERENCE,
                "prior_episode": {k: prior_export.get(k) for k in ("last_attempt_at_kst", "last_status", "source_blocker_notified", "connection_restored_notified")},
                "status": korean_exports.get("last_status"),
                "import_month": transformer_imports.get("latest_month"),
                "notice": block, "rate": rate_info[0], "rate_date": rate_info[1],
            })
            blocks.append(block)
        if export_specs:
            write_json(KOREA_EXPORT_REPORT_PATH, export_specs)
        ALERT_PATH.write_text("\n\n".join(blocks).strip() + "\n", encoding="utf-8")
    else:
        ALERT_PATH.unlink(missing_ok=True)

    STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATUS_PATH.write_text(
        "# 미국 AI 전력망 병목 감시\n\n"
        f"- 확인시각: {now.isoformat(timespec='seconds')}\n"
        f"- 지표 관측: {len(observations)}개\n"
        f"- 구조 이벤트: {len(events)}개\n"
        f"- 중요 변화: {len(changes)}개\n"
        f"- 변압기 수입 월간 이벤트: {len(trade_events)}개\n"
        f"- 변압기 최신 기준월: {transformer_imports.get('latest_month') or '확인 불가'}\n"
        f"- 다음 공개 대기월: {transformer_imports.get('pending_month') or '없음'}\n"
        f"- 변압기 원자료 오류: {transformer_imports.get('last_error') or '없음'}\n"
        f"- 한국 변압기 수출 확인상태: {korean_exports.get('last_status') or '미확인'}\n"
        f"- 한국 변압기 수출 확인월: {korean_exports.get('latest_official_us_month') or '미확인'}\n"
        f"- 한국 변압기 수출 이벤트: {len(export_events)}개\n"
        f"- 웹 수집 건강도: RSS 성공 {DISCOVERY_HEALTH.get('rss_ok',0)} / 실패 {DISCOVERY_HEALTH.get('rss_failed',0)}, 링크 복원 {DISCOVERY_HEALTH.get('urls_resolved',0)}, 기사 본문 {DISCOVERY_HEALTH.get('pages_opened',0)}\n"
        f"- 대체 수집: Bing 성공 {DISCOVERY_HEALTH.get('bing_ok',0)}·실패 {DISCOVERY_HEALTH.get('bing_failed',0)}, GDELT 성공 {DISCOVERY_HEALTH.get('gdelt_ok',0)}·실패 {DISCOVERY_HEALTH.get('gdelt_failed',0)}\n"
        f"- 자료 공백: {'있음(신규 사건 없음과 구별)' if DISCOVERY_HEALTH.get('pages_opened',0) == 0 else '없음'}\n"
        f"- 전력·터빈 선행경보: {'예' if power_notice else '아니오'}\n"
        f"- 원천 수집 연속 장애: {collection_state.get('consecutive_failures',0)}회 / {'알림' if outage_notice else '신규 알림 없음'}\n"
        f"- 알림: {'예' if notify else '아니오'}\n",
        encoding="utf-8",
    )

    print(
        "us_ai_grid_bottleneck_watch=true "
        f"observations={len(observations)} events={len(events)} changes={len(changes)} "
        f"transformer_trade_events={len(trade_events)} transformer_latest={transformer_imports.get('latest_month') or 'none'} "
        f"korea_export_events={len(export_events)} korea_export_status={korean_exports.get('last_status') or 'none'} "
        f"rss_ok={DISCOVERY_HEALTH.get('rss_ok',0)} pages_opened={DISCOVERY_HEALTH.get('pages_opened',0)} "
        f"power_notice={str(bool(power_notice)).lower()} notify={str(notify).lower()}"
    )


if __name__ == "__main__":
    main()
