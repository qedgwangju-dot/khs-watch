# Follow-up candidate processing trigger: EU diesel reserve policy
# China refined fuel export suspension/resumption watch
#!/usr/bin/env python3
"""이란·호르무즈 지정학 완화와 시장 확인 조건을 감시한다.

외부 패키지 없이 GitHub Actions에서 실행한다. 뉴스는 Google News RSS에서
신뢰 매체의 제목을 교차 확인하고, 시장 값은 Yahoo Finance 차트 엔드포인트를
사용한다. Telegram 전송은 워크플로가 담당하며 이 스크립트는 전송용 파일과
확정 후 반영할 상태 파일을 만든다.
"""

from __future__ import annotations

import argparse
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
import email.utils
import hashlib
import html
import json
import math
import os
import pathlib
import re
import time
import threading
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
UTC = dt.timezone.utc
OUT_DIR = pathlib.Path("out")
STATE_PATH = pathlib.Path("data/iran_hormuz_market_turn_state.json")
TITLE_PATH = OUT_DIR / "iran_hormuz_market_turn_title.txt"
BODY_PATH = OUT_DIR / "iran_hormuz_market_turn_alert.md"
ALERT_JSON_PATH = OUT_DIR / "iran_hormuz_market_turn_alert.json"
SUMMARY_PATH = OUT_DIR / "iran_hormuz_market_turn_watch.md"
PENDING_STATE_PATH = OUT_DIR / "iran_hormuz_market_turn_pending_state.json"
TELEGRAM_CONFIRMED_PATH = OUT_DIR / "iran_hormuz_market_turn_telegram_confirmed.json"

YAHOO_BASES = (
    "https://query1.finance.yahoo.com/v8/finance/chart",
    "https://query2.finance.yahoo.com/v8/finance/chart",
)
RUSSIA_DIESEL_OFAC_GL135_URL = "https://ofac.treasury.gov/recent-actions/20261009_33"
RUSSIA_DIESEL_LICENSE_SOURCE = "미국 재무부 해외자산통제국(OFAC)"
RUSSIA_DIESEL_REUTERS_URL = "https://www.reuters.com/business/energy/trump-says-russia-immediately-supply-300000-tons-diesel-fuel-2026-10-09/"
RUSSIA_DIESEL_IEA_REFINERY_URL = "https://www.iea.org/commentaries/russian-refining-sector-struggles-amid-intensifying-ukrainian-attacks"
CHINA_REUTERS_20261009_URL = "https://live.euronext.com/en/financial-news/china-resume-october-fuel-exports-after-holiday-pause-sources-say"
CHINA_REUTERS_20261009_MIRRORS = (
    CHINA_REUTERS_20261009_URL,
    "https://www.brecorder.com/news/40443419/china-to-resume-october-fuel-exports-after-a-brief-halt-four-trade-sources-say",
)
HORMUZ_7DAY_XINHUA_URL = "https://english.news.cn/20261009/b23dc5dd06f242e991ad5dfe3eed727c/c.html"
CHINA_REUTERS_FIXED_OBSERVED = dt.datetime(2026,10,9,3,27,tzinfo=UTC)
HORMUZ_XINHUA_FIXED_OBSERVED = dt.datetime(2026,10,9,1,11,tzinfo=UTC)
HISTORICAL_DIRECT_MAX_HOURS = 36
MMA_OIL_ISAIAS_OCT7_URL = "https://www.bsee.gov/newsroom/latest-news/statements-and-releases/press-releases/mma-monitors-gulf-response-isaias"
MMA_OIL_ISAIAS_OCT8_URL = "https://www.bsee.gov/newsroom/latest-news/statements-and-releases/press-releases/mma-monitors-gulf-response-isaias2"
MMA_OIL_ISAIAS_OCT9_URL = "https://www.bsee.gov/newsroom/latest-news/statements-and-releases/press-releases/mma-monitors-gulf-response-isaias3"
MMA_ISAIAS_NEWS_INDEX_URL = "https://www.bsee.gov/newsroom/news-items"
MMA_ISAIAS_VERIFIED_START_URLS = (
    MMA_OIL_ISAIAS_OCT7_URL,
    MMA_OIL_ISAIAS_OCT8_URL,
    MMA_OIL_ISAIAS_OCT9_URL,
)
ARAMCO_OFFICIAL_RSS_URL = "https://www.aramco.com/api/v1/com/rss/news?sc_lang=en"
SAUDI_BYPASS_STRATEGY_URL = "https://www.argaam.com/en/article/articledetail/id/1943047"
SAUDI_BYPASS_REPORT_DATE = dt.date(2026, 10, 11)
SAUDI_10M_MINISTER_REPORT_URL = "https://www.argaam.com/en/article/articledetail/id/1943269"
SAUDI_10M_MINISTER_REPORT_DATE = dt.date(2026, 10, 12)
OPEC_WOO2026_URL = "https://www.opec.org/speech-detail/394-18-june-2026.html"
# Baseline published 18 June 2026; NOT a new investment commitment or alert trigger.
OPEC_WOO2026_ENERGY_GROWTH_PCT = 23
OPEC_WOO2026_OIL_INVESTMENT_USD_TRILLION = 17.7
EIA_REFINING_WEEKLY_URL = "https://www.eia.gov/dnav/pet/pet_pri_spt_s1_w.htm"
EIA_REFINING_SOURCE = "미국 에너지정보청(EIA)"
EIA_STOCKS_URL = "https://www.eia.gov/dnav/pet/pet_stoc_wstk_dcu_NUS_W.htm"
IEA_OCT15_URL = "https://www.iea.org/news/iea-governing-board-statement-on-energy-markets-and-security"
# Official IEA page returns HTTP 403 to GitHub Actions. These independent news
# republications are cross-checked and always labeled as secondary reports.
IEA_OCT15_REPORT_URLS = (
    ("로이터(IEA 성명 인용)",
     "https://live.euronext.com/en/financial-news/iea-speed-oil-stocks-release-including-over-20-million-barrels-diesel"),
    ("로이터(IEA 성명 인용)",
     "https://www.miningweekly.com/article/iea-to-speed-up-oil-stocks-release-including-over-20m-barrels-of-diesel-2026-10-16"),
    ("더내셔널(IEA 성명 인용)",
     "https://www.thenationalnews.com/business/energy/2026/10/15/iea-oil-supply-pledge-to-exceed-target-as-it-boosts-release-of-remaining-stocks/"),
)
DOE_OCT22_REFINERY_URL = ("https://www.energy.gov/articles/"
    "energy-department-use-defense-production-act-funding-restart-american-refinery-and-expand")
DOE_OCT22_REFINERY_SOURCE = "미국 에너지부(DOE)"
DOE_OCT22_REFINERY_EVENT_ID = "us_dpa_refinery_funding_oct22:2026-10-22-program"
DELEK_TYLER_TRANSCRIPT_URL = "https://rollcall.com/factbase/trump/transcript/donald-trump-speech-jd-vance-midterm-political-rally-tyler-texas-october-13-2026/"
DELEK_DPA_MEMO_URL = "https://www.whitehouse.gov/presidential-actions/2026/04/presidential-determination-pursuant-to-section-303-of-the-defense-production-act-of-1950-as-amended-on-domestic-petroleum-production-refining-and-logistics-capacity/"
EIA_STOCKS_SOURCE = "미국 에너지정보청(EIA) 주간재고"
IEA_OCT15_SOURCE = "국제에너지기구(IEA) 이사회"
DELEK_VANCE_SOURCE = "JD Vance 부통령 연설 속기록"
# Only distinct weekly observations and material changes can trigger a message.
EIA_REFINING_MIN_ABS_WEEKLY_MOVE_USD = 5.0
EIA_REFINING_MIN_LEVEL_USD = 40.0

KPLER_STS_URL = (
    "https://www.kpler.com/blog/"
    "saudi-export-rerouting-amid-gulf-of-oman-sts-bottlenecks-amplify-vlcc-intensity-of-meg-flows"
)
KPLER_PREWAR_EXPORT_URL = (
    "https://www.kpler.com/blog/"
    "explainer-how-mideast-gulf-crude-exports-returned-to-pre-war-levels"
)
TANKERTRACKERS_PUBLIC_TELEGRAM_URL = "https://t.me/s/tankertrackers"
TANKERTRACKERS_EXPECTED_SCOPE = (
    "iran", "iraq", "kuwait", "qatar", "saudi arabia", "uae", "oman",
)
# Provider comparison: Iran included, seven countries, crude only, monthly 2026.
# Do not reuse Kpler's ex-Iran/condensate scope or 7-day route observations.
EU_DIESEL_RESERVE_URL = (
    "https://www.euronews.com/2026/10/01/"
    "releasing-strategic-reserves-is-a-possibility-eu-energy-chief-tells-euronews-as-diesel-squ"
)
MIDEAST_EXPORT_SNAPSHOT_URLS = (
    "https://www.reuters.com/business/energy/"
    "mideast-oil-exports-rebound-september-saudi-arabia-boosts-shipments-2026-09-28/",
    "https://in.marketscreener.com/news/"
    "mideast-oil-exports-rebound-in-september-as-saudi-arabia-boosts-shipments-ce785addd888f724",
)
SAUDI_NOVEMBER_OSP_URLS = (
    "https://boereport.com/2026/10/04/saudi-arabia-unexpectedly-cuts-oil-prices-to-asia/amp/",
    "https://www.argaam.com/en/article/articledetail/id/1941273",
)
MIDEAST_PRODUCT_GAP_URLS = (
    "https://getnews.co.kr/news/articleView.html?idxno=882308",
    "https://www.moneycontrol.com/news/business/"
    "mideast-crude-oil-flows-hit-98-of-pre-war-level-jpmorgan-says-14041480.html",
    "https://www.businesstimes.com.sg/companies-markets/energy-commodities/"
    "jpmorgan-and-goldman-see-middle-east-oil-flows-near-pre-war-levels/",
)

VENEZUELA_20261017_REUTERS_URL = (
    "https://www.reuters.com/business/energy/"
    "venezuela-expects-nearly-76-billion-oil-investment-over-five-years-acting-2026-10-17/"
)
VENEZUELA_20261017_SOURCE_URLS = (
    VENEZUELA_20261017_REUTERS_URL,
    "https://finance.yahoo.com/energy/articles/venezuela-expects-nearly-76-billion-225220894.html",
    "https://www.investing.com/news/commodities-news/venezuela-expects-nearly-76-billion-in-oil-investment-over-five-years-acting-president-says-4955647",
    "https://bluewaterhealthyliving.com/news/world-news/venezuela-expects-nearly-76-billion-in-oil-investment-over-five-years-acting-president-says/",
)
VENEZUELA_OFFICIAL_61_URL = (
    "https://mppre.gob.ve/publicacion/"
    "8447-venezuela-impulsa-105-acuerdos-estrategicos-y-estima-captar-12-mil-millones-de-dolares-en-financiamiento"
)
VENEZUELA_SOURCE_REUTERS = "Reuters (2026-10-17)"
VENEZUELA_SOURCE_MINISTRY = "베네수엘라 외교부 (2026-10-09)"
VENEZUELA_PLAN_STORY_TIME = dt.datetime(2026,10,17,22,52,tzinfo=UTC)
VENEZUELA_PLAN_EVENT_ID = "venezuela_oil_investment:2026-10-17-plan-76b-250rig-17fields"

# Oct 13 company-published implementation evidence is older than the Oct 17
# $76bn government investment projection. Never conflate arrived vs purchased
# equipment or country-wide plan vs NABEP's self-reported company capital.
VENEZUELA_NABEP_20261013_EVENT_ID = "venezuela_nabep_equipment:2026-10-13-two-arrived-eleven-deploying-sixty-purchased"
VENEZUELA_NABEP_EVENT_DATE = dt.datetime(2026,10,13,16,5,tzinfo=UTC)
VENEZUELA_NABEP_COMPANY_URLS = (
    "https://www.prnewswire.com/news-releases/nabep-boosts-operations-with-new-workover-and-drilling-rigs-302907314.html",
    "https://www.newswire.ca/news-releases/nabep-boosts-operations-with-new-workover-and-drilling-rigs-883673877.html",
)
VENEZUELA_NABEP_TRADE_URLS = (
    "https://www.worldoil.com/news/2026/10/13/nabep-adds-workover-drilling-rigs-in-venezuela-as-it-targets-1-mmbpd/",
    "https://drillingcontractor.org/nabep-adds-drilling-and-workover-rigs-for-venezuela-production-push-80336",
)
VENEZUELA_NABEP_COMPANY_SOURCE = "NABEP 공식 보도자료 (10월 13일)"
VENEZUELA_NABEP_TRADE_SOURCE = "World Oil·Drilling Contractor (10월 13~14일)"
# Dated observed 2026-10-16 FX; never presented as live.
VENEZUELA_20261016_KRW_PER_USD = 1333.64

NEWS_QUERIES = (
    '"Venezuela" "76 billion" oil 250 rigs 17 fields when:3d',
    '"PDVSA" "oil investment" 250 rigs 17 fields when:3d',
    '"Venezuela" oil drilling rig purchase funding disbursed production when:3d',
    '"NABEP" "drilling rigs" "workover rigs" Venezuela when:7d',
    '"NABEP" "drilling rigs arrived" "Oct. 7" when:7d',
    '"NABEP" "60 rigs" "30 steam boilers" when:7d',
    '"Zulia" 400000 barrels oil field Venezuela verified when:3d',
    '베네수엘라 석유 투자 760억달러 250기 17개 유전 when:3d',
    'Iran ceasefire agreement OR Iran truce agreement OR "US Iran ceasefire" when:3d',
    'US ends attacks Iran OR US halts strikes Iran OR US ceases military operations Iran when:3d',
    '"Strait of Hormuz reopens" OR "shipping resumes" Hormuz OR "traffic returns to normal" Hormuz when:3d',
    '"Gulf oil exports" recover OR "Middle East oil exports" rebound OR "Saudi crude shipments" September when:3d',
    '"Middle East oil exports" "highest level since" Iran war Kpler when:3d',
    '"Middle East crude exports" Kpler September highest since war when:3d',
    '"16.328 million barrels per day" Middle East exports Kpler when:3d',
    '"Hormuz" "9.719 million bpd" Kpler September when:3d',
    '"Saudi Arabia ramps up Gulf oil exports" OR "Aramco to boost Gulf exports" when:7d',
    '"Saudi Arabia unexpectedly cuts oil prices to Asia" Aramco OSP when:7d',
    '"Arab Light" OSP Asia Oman Dubai Saudi Aramco when:7d',
    '"Saudi Aramco sets" crude OSP Asia when:7d',
    '사우디 아람코 아시아 원유 공식판매가격 OSP when:7d',
    '"Gulf of Oman" STS record OR "ship-to-ship" Oman Saudi crude when:7d',
    'Kpler "Gulf of Oman" STS bottlenecks VLCC when:7d',
    'Kpler "pre-war levels" Middle East Gulf crude excluding Iran when:7d',
    '"40% bypass Hormuz" Kpler crude when:7d',
    '"16.5 mbd" "excluding Iran" Kpler when:7d',
    '"Hormuz" "9.9 mbd" Kpler when:7d',
    '"Hormuz oil shipments" six-month high OR "record oil" Hormuz when:7d',
    '"East-West Pipeline" 3.5 million barrels per day Saudi when:3d',
    '"East-West Pipeline" pumping 3.5 million bpd Yanbu when:3d',
    '"East-West Pipeline" 4 million bpd Yanbu Saudi when:3d',
    '"Saudi Arabia builds additional pipelines" alternative Hormuz minister when:7d',
    '"Saudi Arabia" alternative oil pipeline international participation when:7d',
    '"Saudi Aramco" fourth fifth crude export route feasibility study when:7d',
    '"Saudi" "pipeline" "total capacity" "10 million" when:7d',
    '"Saudi Arabia" bypass pipeline tender EPC construction award when:7d',
    '사우디 호르무즈 우회 신규 송유관 국제 참여 설계 발주 when:7d',
    '"East-West Pipeline" 80% capacity Saudi when:3d',
    '"East-West Pipeline" 6 million barrels Saudi when:3d',
    '"Saudi Arabia Hikes Oil Flow on Key Pipeline to Over 80% Capacity" when:3d',
    '"Yanbu" crude loadings resume East-West Pipeline when:3d',
    '"Middle East crude exports" September Kpler Reuters when:3d',
    '"Hormuz" "80% of prewar" oil flows Kpler when:3d',
    '"Middle East crude" 98% pre-war JPMorgan when:3d',
    '"17.5 million barrels" JPMorgan Middle East oil when:3d',
    '"product flows" 58% diesel gasoline JPMorgan Middle East when:3d',
    'JP모건 중동 원유 수출 98% 정제유 58% when:3d',
    '"diesel export ban" Trump White House when:3d',
    '"diesel export restrictions" voluntary US when:3d',
    '"diesel export ban" considering Trump when:3d',
    '"still considering diesel export ban" Trump Reuters when:3d',
    '미국 디젤 수출 금지 검토 백악관 when:3d',
    '"Trump" "Putin" "300,000" "diesel" Russia when:3d',
    '"Russian diesel" "General License 135" OFAC when:3d',
    '"Novak" "lift restrictions" diesel exports Russia when:3d',
    '"Russian diesel" "cargoes loaded" tanker when:3d',
    'Russia diesel cargo Primorsk IMO tracking actual loaded when:3d',
    'Russian diesel exports actual loadings Novorossiysk Primorsk S&P Kpler when:3d',
    'Russia refineries diesel output recovery IEA throughput October 2026 when:7d',
    'Russia diesel exports customs vessel arrivals US port October 2026 when:3d',
    '트럼프 러시아 경유 30만톤 50만톤 100만톤 합의 제재 완화 when:3d',
    '"strategic reserves" diesel EU energy chief Jorgensen when:3d',
    '"50 million barrels" diesel EU reserves France when:3d',
    '"Europe weighs" diesel stocks release when:3d',
    'EU 경유 전략비축유 방출 검토 요르겐센 when:3d',
    '"G7 agrees to release" 100mn barrels diesel crude when:1d',
    '"100 million barrels" G7 diesel crude Financial Times when:1d',
    '"Europe agrees to release diesel reserves immediately" Trump when:1d',
    '"Trump" Europe diesel reserves immediately AP when:1d',
    'G7 디젤 원유 1억배럴 방출 트럼프 즉시 방출 when:1d',
    '"Chinese refiners suspend" fuel exports PetroChina when:3d',
    '"China" fuel exports resume PetroChina October 7 when:7d',
    '"China to resume October fuel exports" "four trade sources" when:3d',
    '"China" "3.7 million metric tons" fuel exports when:3d',
    '"China" "fuel shipments loaded" October 2026 when:3d',
    '"Araghchi" "seven-day plan" US views Hormuz when:3d',
    '아라그치 호르무즈 7일 이내 재개방 미국 의견 검토 when:3d',
    'Isaias oil production shut in MMA Gulf of Mexico when:3d',
    '"China" refined product exports suspended Beijing green light when:7d',
    '"China" gasoline jet fuel cargoes cancelled PetroChina when:7d',
    '중국 정유사 정제품 수출 중단 페트로차이나 when:7d',
    '"Gulf crude" India 1.52 million bpd Kpler September when:7d',
    '"Saudi Arabia resumes oil exports" Yanbu East-West Pipeline when:3d',
    '"East-West pipeline starts exports" Saudi Yanbu when:3d',
    '"overseas shipments have now resumed" Saudi East-West Pipeline when:3d',
)

TRUSTED_SOURCE_ALIASES = (
    "reuters",
    "associated press",
    "ap news",
    "bloomberg",
    "bbc",
    "financial times",
    "the wall street journal",
    "wall street journal",
    "the new york times",
    "new york times",
    "cnn",
    "nbc news",
    "abc news",
    "cbs news",
    "the guardian",
    "al jazeera",
    "france 24",
    "afp",
    "the white house",
    "white house",
    "u.s. department of state",
    "us department of state",
    "u.s. department of defense",
    "us department of defense",
    "u.s. central command",
    "us central command",
    "centcom",
    "international maritime organization",
    "ukmto",
    "iranian foreign ministry",
    "iran ministry of foreign affairs",
    "연합뉴스",
    "로이터",
    "ap통신",
    "블룸버그",
    "bbc 코리아",
    "business times",
    "moneycontrol",
    "livemint",
    "mint",
    "news1",
    "newsis",
    "뉴시스",
    "euronews",
    "interfax",
    "tass",
    "미국 재무부",
    "ofac",
    "xinhua",
    "anadolu agency",
    "tasnim",
    "irna",
    "boe report",
    "argaam",
    "marketscreener",
    "s&p global",
    "platts",
    "kpler",
    "vortexa",
    "saudi ministry of energy",
    "ministry of energy saudi arabia",
    "saudi aramco",
    "aramco",
)

NEGATIVE_OR_TENTATIVE_PHRASES = (
    "ceasefire hopes",
    "truce hopes",
    "peace hopes",
    "hopes for",
    "in hope of",
    "could agree",
    "may agree",
    "might agree",
    "possible agreement",
    "proposed ceasefire",
    "ceasefire proposal",
    "calls for ceasefire",
    "seeks ceasefire",
    "talks continue",
    "talks resume",
    "negotiations continue",
    "considering",
    "reportedly considering",
    "hold off",
    "held off",
    "pause attacks",
    "pause strikes",
    "temporarily halt",
    "temporary halt",
    "for now",
    "not yet",
    "no agreement",
    "deal elusive",
    "휴전 기대",
    "합의 기대",
    "협상 재개",
    "협상 중",
    "공격 보류",
    "일시 중단",
    "검토 중",
    "가능성",
)

EVENT_LABELS = {
    "ceasefire": "미국·이란의 최종 휴전·합의",
    "us_attack_end": "미국의 대이란 공격 중단 공식화",
    "hormuz_normalization": "호르무즈 해협의 실질적 통행 정상화",
    "oil_flow_recovery": "중동 원유 수출·호르무즈 물류 회복",
    "sts_reroute_expansion": "걸프오브오만 STS 우회 물류 급증·병목",
    "ex_iran_crude_prewar_recovery": "이란 제외 걸프 원유 수출 전쟁 전 100% 회복",
    "tankertrackers_7country_crude_mtd": "TankerTrackers 중동 7개국 월중 원유 수출 회복",
    "saudi_asia_osp_change": "사우디 아시아 원유 공식판매가격(OSP) 변화",
    "eia_refining_crack_watch": "미국 공식 현물 정제마진·가격 병목 변화",
    "eia_weekly_stock_balance": "EIA 미국 원유·정제품·전략비축유 재고",
    "iea_oct15_reserve_execution": "IEA 잔여 비축유·경유 방출 우선집행",
    "delek_tyler_dpa": "Delek 타일러 정유공장 DPA 증설 발표",
    "us_dpa_refinery_funding_oct22": "미국 DPA 정유시설 지원 최대 1억5,000만 달러",
    "venezuela_oil_investment": "베네수엘라 5년 석유투자 예상·실행 단계",
    "venezuela_nabep_equipment": "베네수엘라 NABEP 장비 도착·보수·투자 이행",
    "east_west_pipeline_recovery": "사우디 East-West Pipeline 실물 회복",
    "saudi_bypass_investment": "사우디 호르무즈 우회 신규 송유관 투자 단계 변화",
    "regional_export_recovery": "중동 원유 수출 회복 단계 상향",
    "crude_product_divergence": "중동 원유 98% 회복·정제품 병목",
    "us_diesel_export_policy": "미국 디젤 수출정책 단계 변화",
    "russia_diesel_supply_transition": "러시아 경유 합의·제재·실제 공급 검증",
    "eu_diesel_reserve_policy": "EU 경유 전략비축유 방출 단계 변화",
    "g7_reserve_release_agreement": "G7 경유·원유 전략비축유 방출 합의",
    "china_fuel_export_policy": "중국 정제품 수출정책 단계 변화",
    "hormuz_7day_diplomacy": "호르무즈 7일 이내 재개방 제안·미국 의견 검토",
    "us_gulf_isaias_shutin": "미국 허리케인 해상 원유 생산중단 변화",
    "india_gulf_import_recovery": "인도 걸프산 원유 유입 회복",
}
DATA_PROVIDER_ALIASES = ("kpler", "vortexa", "jodi")


@dataclass(frozen=True)
class NewsItem:
    title: str
    source: str
    link: str
    published_utc: str
    published_epoch: float
    event_kind: str


@dataclass(frozen=True)
class SymbolSpec:
    symbol: str
    label: str
    unit: str


@dataclass(frozen=True)
class Quote:
    symbol: str
    label: str
    unit: str
    price: float
    previous_close: float
    change: float
    change_pct: float
    timestamp_utc: str
    timestamp_epoch: float


SYMBOLS = {
    "us2y": SymbolSpec("^UST2Y", "미국 2년물 국채금리", "%"),
    "dxy": SymbolSpec("DX-Y.NYB", "달러인덱스", ""),
    "wti": SymbolSpec("CL=F", "WTI", "달러/배럴"),
    "brent": SymbolSpec("BZ=F", "Brent", "달러/배럴"),
    "usdkrw": SymbolSpec("KRW=X", "원·달러", "원/달러"),
}


def now_utc() -> dt.datetime:
    return dt.datetime.now(UTC)


def normalize_text(value: str) -> str:
    value = html.unescape(value or "")
    value = unicodedata.normalize("NFKC", value)
    value = re.sub(r"\s+", " ", value).strip().lower()
    return value


def _source_name_ko(source: str) -> str:
    low = normalize_text(source)
    mappings = (
        ("jpmorgan via bloomberg", "JP모건·블룸버그"),
        ("tankertrackers", "TankerTrackers"),
        ("bnn bloomberg", "BNN 블룸버그"),
        ("bloomberg", "블룸버그"),
        ("reuters", "로이터"),
        ("베네수엘라 외교부", "베네수엘라 외교부"),
        ("xinhua", "신화통신"),
        ("anadolu agency", "아나돌루통신"),
        ("mma", "미 해양광물관리청"),
        ("financial times", "파이낸셜타임스"),
        ("associated press", "AP"),
        ("ap news", "AP"),
        ("business times", "비즈니스타임스"),
        ("livemint", "라이브민트"),
        ("moneycontrol", "머니컨트롤"),
        ("interfax", "인터팍스"),
        ("ofac", "미국 재무부(OFAC)"),
        ("euronews", "유로뉴스"),
        ("boe report", "BOE Report"),
        ("argaam", "아르가암"),
        ("newsis", "뉴시스"),
        ("뉴시스", "뉴시스"),
        ("news1", "뉴스1"),
        ("marketscreener", "마켓스크리너"),
    )
    for key, label in mappings:
        if key in low:
            return label
    return source


def _news_title_ko(row: NewsItem) -> str:
    title = html.unescape(str(row.title or "")).strip()
    if not title:
        return EVENT_LABELS.get(row.event_kind, "관련 보도")
    if re.search(r"[가-힣]", title) and not re.search(r"[A-Za-z]{5,}", title):
        return title

    low = normalize_text(title)
    kind = row.event_kind

    if kind == "china_fuel_export_policy":
        stage = _china_fuel_export_stage(title)
        if stage == "planned_resume":
            return "중국, 10월 정제품 수출 재개 예정…Reuters 관계자 보도·실제 선적 미확인"
        if stage == "approval_reported":
            return "중국 10월 수출 승인 물량 보도…실제 선적 미확인"
        if stage == "physical_resumed":
            return "중국 정제품 실제 출항·선적 재개 확인"
        if stage == "resumption_reported":
            return "중국 정제품 수출 재개 보도…실제 출항 확인 필요"
        if stage == "cargo_cancelled":
            return "중국 정유사, 10월 정제품 수출 중단…PetroChina 일부 휘발유·항공유 화물 취소"
        if stage == "resumed":
            return "중국, 정제품 수출 재개·허용"
        if stage == "extended":
            return "중국, 정제품 수출 중단·제한 연장"
        if stage == "restricted":
            return "중국, 정제품 수출 제한"
        return "중국 정유사, 10월 정제품 수출 중단"

    if kind == "hormuz_7day_diplomacy":
        return "이란 외무장관, 호르무즈 7일 이내 개방 제안의 미국 답변 검토"
    if kind == "us_gulf_isaias_shutin":
        return "미국 해양광물관리청, 허리케인 Isaias 해상 원유생산 중단 집계"
    if kind == "g7_reserve_release_agreement":
        stage = _g7_reserve_stage(title)
        labels = {
            "release_started": "G7·IEA, 경유·원유 전략비축유 실제 방출 시작",
            "agreed_100m": "G7, 경유·원유 전략비축유 1억 배럴 방출 합의",
            "immediate_diesel": "트럼프, 유럽이 비축 경유를 즉시 방출하기로 합의했다고 발표",
            "proposal_100m": "유럽·IEA, 경유 5,000만 배럴+원유 5,000만 배럴 방출안 논의",
        }
        return labels.get(stage, "G7 경유·원유 전략비축유 방출 합의 보도")

    if kind == "eu_diesel_reserve_policy":
        stage = _eu_diesel_reserve_stage(title)
        labels = {
            "released": "EU 회원국, 경유 전략비축유 실제 방출",
            "approved": "EU 회원국, 경유 전략비축유 방출 승인",
            "proposal_50m": "유럽, 경유 전략비축유 5,000만 배럴 방출안 논의",
            "considering": "EU 에너지 책임자, 경유 전략비축유 방출 검토",
            "coordinating": "EU·IEA, 경유 전략비축유 공동대응 협의",
            "rejected": "EU, 경유 전략비축유 추가 방출안 보류·거부",
        }
        return labels.get(stage, "EU 경유 전략비축유 방출정책 변화")

    if kind == "russia_diesel_supply_transition":
        stage = _russian_diesel_supply_stage(title)
        labels = {
            "us_license_issued": "미국 OFAC, 러시아산 경유 거래 허용 일반허가 제135호 발급",
            "deal_announced": "트럼프, 러시아 경유 단계별 공급 합의 발표…실제 선적 미확인",
            "russian_ban_lifting_reported": "러시아 정부, 경유 수출 제한 조기 완화 방침 발표",
            "shipment_verified": "러시아산 경유 실제 선적·출항 물량 복수 검증",
        }
        return labels.get(stage, "러시아 경유 공급정책 변화 · 실제 물량 검증 필요")

    if kind == "us_diesel_export_policy":
        stage = _diesel_policy_stage(title)
        labels = {
            "effective": "미국, 디젤 수출 금지·제한 시행",
            "announced": "미국, 디젤 수출금지 발표",
            "supports": "미국 대통령, 디젤 수출금지 방안 지지·요구",
            "considering": "백악관, 미국 디젤 수출금지 여부 검토",
            "voluntary": "미국 정부, 정유사 자발적 디젤 수출 제한 논의",
            "denied": "백악관, 미국 디젤 수출금지 검토 보도 부인",
            "withdrawn": "미국, 디젤 수출금지 계획 철회",
        }
        return labels.get(stage, "미국 디젤 수출정책 변화")

    if kind == "saudi_bypass_investment":
        return _saudi_bypass_stage_label(_saudi_bypass_stage(title))

    if kind == "eia_refining_crack_watch":
        return "미국 에너지정보청, WTI·휘발유·경유 현물가격으로 계산한 정제마진 변화"
    if kind == "eia_weekly_stock_balance":
        return "미국 EIA 상업용 원유·휘발유·증류유·전략비축유 재고 변화"
    if kind == "iea_oct15_reserve_execution":
        return "IEA, 기존 3월 약정의 잔여 비축유 신속 방출과 경유 우선 집행"
    if kind == "delek_tyler_dpa":
        return "JD Vance, Delek 타일러 정유공장 DPA 활용 증설계획 발표"
    if kind == "us_dpa_refinery_funding_oct22":
        return "미국 에너지부, 전국 정유시설 DPA 지원금 최대 1억5,000만 달러 발표"
    if kind == "venezuela_nabep_equipment":
        return "NABEP, 시추장비 2기 도착·유정보수장비 11기 배치 중·별도 장비 60기 구매 발표"
    if kind == "venezuela_oil_investment":
        stage = _venezuela_investment_stage(title)
        if stage == "plan_announced":
            return "베네수엘라, 5년간 약 760억 달러 석유 투자 예상·250기 시추계획 발표"
        if stage == "official_agreements_context":
            return "베네수엘라 정부, PDVSA 61건 협정 체결·44건 추가 협상 발표"
        return "베네수엘라 유전 투자 후속 이행 단계 보도"

    if kind == "crude_product_divergence":
        return "JP모건, 중동 원유 흐름은 전쟁 전 수준에 근접했지만 정제품 회복은 지연"

    if kind == "regional_export_recovery":
        return "중동 원유 수출, 전쟁 이후 최고 수준으로 회복"

    if kind == "oil_flow_recovery":
        if "prices settle down" in low or "prices fall" in low or "prices decline" in low:
            return "중동 원유 수출 회복 조짐에 국제유가 하락"
        return "중동 원유 수출·호르무즈 물류 회복"

    if kind == "sts_reroute_expansion":
        return "오만만 선박 간 이송 급증·VLCC 병목 심화"

    if kind == "tankertrackers_7country_crude_mtd":
        return "TankerTrackers, 이란 포함 중동 7개국 원유 수출 월중 집계"

    if kind == "ex_iran_crude_prewar_recovery":
        return "Kpler, 이란 제외 걸프 원유 수출 16.5 Mbd로 전쟁 전 수준 회복"

    if kind == "saudi_asia_osp_change":
        return "Saudi Aramco, 11월 아시아 Arab Light 공식판매가격을 Oman/Dubai 대비 배럴당 5달러 할인으로 인하"

    if kind == "east_west_pipeline_recovery":
        if "80% capacity" in low or "over 80% capacity" in low or "above 80% capacity" in low:
            return "사우디 East-West Pipeline, 최대 수송능력의 80% 이상으로 회복"
        if any(term in low for term in ("yanbu", "loadings resume", "exports resume", "resumes oil exports")):
            return "사우디 East-West Pipeline 복구 후 Yanbu 원유 선적 재개"
        return "사우디 East-West Pipeline 유량 회복"

    if kind == "india_gulf_import_recovery":
        return "인도, 걸프산 원유 수입 회복"

    if kind == "ceasefire":
        return "미국·이란 최종 휴전 합의"
    if kind == "us_attack_end":
        return "미국, 대이란 공격 중단 공식화"
    if kind == "hormuz_normalization":
        return "호르무즈 해협 실질 통행 정상화"

    return EVENT_LABELS.get(kind, "관련 보도")


def finite_number(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def fetch_bytes(url: str, timeout: int = 20, attempts: int = 3) -> bytes:
    headers = {
        "Accept": "application/rss+xml, application/xml, text/xml, application/json;q=0.9, */*;q=0.8",
        "User-Agent": "Mozilla/5.0 iran-hormuz-market-turn-alert/1.0",
    }
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(0.5 * (2**attempt))
    raise RuntimeError(f"요청 실패: {url} · {last_error}")


def fetch_json(url: str) -> dict:
    try:
        return json.loads(fetch_bytes(url).decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"JSON 해석 실패: {url} · {exc}") from exc


def source_is_trusted(source: str) -> bool:
    low = normalize_text(source)
    return any(alias in low for alias in TRUSTED_SOURCE_ALIASES)


def _venezuela_investment_stage(title: str) -> str:
    low = normalize_text(title)
    if not any(v in low for v in ("venezuela", "venezuelan", "pdvsa", "베네수엘라")):
        return "unclassified"
    # Historical official count is supporting context, not the fresh $76B story.
    if "pdvsa" in low and "61 agreements" in low and "44" in low:
        return "official_agreements_context"
    if ("76 billion" in low or "$76bn" in low or "760억" in low) and any(
        v in low for v in ("oil", "petrol", "석유", "원유")
    ):
        return "plan_announced"
    # Follow-up Reuters/official reports are explicitly only reports until independently audited.
    if any(v in low for v in ("funding disbursed", "financing closed", "자금 집행 시작", "금융조달 완료")):
        return "funding_reported"
    if any(v in low for v in ("rigs delivered", "rigs deployed", "rig begins drilling", "시추장비 인도", "시추장비 현장 투입")):
        return "rig_arrival_reported"
    if "zulia" in low and any(v in low for v in ("400,000 barrels per day", "400000 bpd", "40만 배럴")) and any(
        v in low for v in ("produces", "production reached", "actual", "실제 생산", "생산 확인")
    ):
        return "output_reported"
    return "unclassified"


def classify_event(title: str) -> str | None:
    low = normalize_text(title)
    if not low:
        return None
    if _venezuela_investment_stage(title) not in ("unclassified", "official_agreements_context"):
        return "venezuela_oil_investment"

    # New capital programme is separate from EXISTING East-West pipeline flow.
    if _saudi_bypass_investment_headline(title):
        return "saudi_bypass_investment"

    # Importing Russian diesel is a different policy from banning US diesel exports.
    russian_context = any(term in low for term in (
        "russia", "russian", "putin", "novak", "러시아", "푸틴", "노박"
    ))
    russian_diesel = any(term in low for term in (
        "diesel", "gasoil", "경유", "디젤"
    ))
    russian_transition = any(term in low for term in (
        "diesel deal", "agreed to supply", "to supply", "russia to immediately supply", "trump says russia", "russia will supply", "trump strikes deal", "supply russian diesel",
        "deliver russian diesel", "russian diesel imports",
        "general license 135", "general licence 135", "ofac 135",
        "lift diesel export restrictions", "lifting diesel export restrictions",
        "lift restrictions on diesel exports", "russian diesel exports resume",
        "diesel shipments loaded", "diesel cargoes loaded", "diesel tanker departed", "diesel cargo departed",
        "러시아 경유 공급 합의", "러시아 경유 수입 허용", "러시아산 경유 제재",
        "러시아 경유 수출 규제 해제", "러시아 경유 실제 선적",
        "러 경유 공급 합의", "러 경유 공급", "러 경유 제재"
    ))
    if russian_context and russian_diesel and russian_transition:
        return "russia_diesel_supply_transition"

    diesel_policy_context = any(
        term in low
        for term in (
            "diesel export ban", "diesel-export ban", "diesel export restriction",
            "diesel-export restriction", "diesel export cap", "diesel-export cap",
            "디젤 수출 금지", "디젤 수출 제한", "경유 수출 금지", "경유 수출 제한",
        )
    )
    us_policy_actor = any(
        term in low
        for term in (
            "white house", "trump", "u.s.", "united states", "energy secretary",
            "백악관", "트럼프", "미국", "에너지장관",
        )
    )
    if diesel_policy_context and us_policy_actor:
        return "us_diesel_export_policy"

    g7_release_agreement = (
        (
            any(term in low for term in ("g7", "group of seven", "주요 7개국"))
            and any(term in low for term in ("diesel", "crude", "oil", "경유", "원유"))
            and any(term in low for term in ("release", "agrees", "agreed", "방출", "합의"))
            and any(term in low for term in ("100 million", "100mn", "1억", "50 million", "5,000만"))
        )
        or (
            any(term in low for term in ("europe agrees", "european countries have agreed", "유럽이", "유럽 국가"))
            and any(term in low for term in ("diesel reserves", "diesel oil reserves", "비축 경유", "경유 비축"))
            and any(term in low for term in ("immediately", "immediate", "즉시", "방출"))
        )
    )
    if g7_release_agreement:
        return "g7_reserve_release_agreement"

    eu_reserve_context = (
        any(term in low for term in ("eu", "europe", "european", "jorgensen", "jørgensen", "유럽연합", "유럽", "요르겐센"))
        and any(term in low for term in ("diesel", "gasoil", "경유", "디젤"))
        and any(term in low for term in ("strategic reserve", "strategic diesel reserve", "strategic fuel reserve", "strategic stock", "emergency stock", "emergency reserve", "reserve release", "stock release", "비축유", "전략비축", "비축"))
        and any(term in low for term in ("release", "releasing", "consider", "considering", "discuss", "weigh", "proposal", "방출", "검토", "논의", "협의"))
    )
    if eu_reserve_context:
        return "eu_diesel_reserve_policy"

    china_context = any(term in low for term in ("china", "chinese", "beijing", "petrochina", "sinopec", "zhejiang petrochemical", "중국", "베이징", "페트로차이나", "시노펙"))
    china_product_export_context = any(term in low for term in (
        "fuel exports", "oil product exports", "refined product exports",
        "gasoline exports", "diesel exports", "jet fuel exports",
        "product shipments", "fuel shipments",
        "정제품 수출", "석유제품 수출", "경유 수출", "휘발유 수출", "항공유 수출",
    ))
    china_policy_change = any(term in low for term in (
        "set to resume", "to resume", "will resume", "expected to resume", "resumption", "재개 예정",
        "resumption delayed", "resumption postponed", "재개 연기",
        "suspend", "suspended", "suspension", "halt", "halts", "halted",
        "cancel", "cancels", "cancelled", "canceled", "no green light",
        "restrict", "restriction", "curb", "curbs",
        "resume", "resumes", "resumed", "reopen", "restart", "allow", "permits", "permitting",
        "중단", "보류", "취소", "제한", "재개", "허용", "승인",
    ))
    if china_context and china_product_export_context and china_policy_change:
        return "china_fuel_export_policy"

    if (
        any(v in low for v in ("araghchi","아라그치"))
        and any(v in low for v in ("7-day","seven-day","7일"))
        and any(v in low for v in ("hormuz","호르무즈"))
        and any(v in low for v in ("review","proposal","response","views","검토","제안","답변"))
    ):
        return "hormuz_7day_diplomacy"

    jpmorgan_recovery_context = (
        ("jpmorgan" in low or "jp모건" in low or "jp 모건" in low)
        and any(term in low for term in ("middle east", "mideast", "중동"))
        and any(term in low for term in ("98% of pre-war", "98% of prewar", "98% 복구", "98% 회복", "17.5 million"))
    )
    product_gap_context = (
        any(term in low for term in ("product flows", "refined product", "diesel and gasoline", "정제유", "정제품"))
        and any(term in low for term in ("58%", "3 million", "3.0 mbd"))
    )
    if jpmorgan_recovery_context or product_gap_context:
        return "crude_product_divergence"

    if any(phrase in low for phrase in NEGATIVE_OR_TENTATIVE_PHRASES):
        return None

    has_iran = "iran" in low or "이란" in low
    has_us = any(term in low for term in ("u.s.", "us ", "united states", "america", "미국"))

    ceasefire_phrases = (
        "agree to ceasefire",
        "agreed to ceasefire",
        "ceasefire agreed",
        "cease-fire agreed",
        "ceasefire agreement",
        "cease-fire agreement",
        "truce agreed",
        "truce agreement",
        "final agreement signed",
        "final deal signed",
        "peace deal signed",
        "ceasefire takes effect",
        "cease-fire takes effect",
        "최종 휴전 합의",
        "휴전 합의 체결",
        "휴전에 합의",
        "평화협정 체결",
        "최종 합의 체결",
    )
    if has_iran and any(phrase in low for phrase in ceasefire_phrases):
        return "ceasefire"

    attack_end_phrases = (
        "ends attacks on iran",
        "ends strikes on iran",
        "halts attacks on iran",
        "halts strikes on iran",
        "stops attacks on iran",
        "stops strikes on iran",
        "ceases attacks on iran",
        "ceases military operations against iran",
        "military operations against iran have ended",
        "officially ends iran strikes",
        "대이란 공격 종료",
        "이란 공격 공식 중단",
        "이란 공습 공식 종료",
        "대이란 군사작전 종료",
    )
    if has_iran and has_us and any(phrase in low for phrase in attack_end_phrases):
        return "us_attack_end"

    saudi_osp_context = (
        any(term in low for term in ("saudi", "aramco", "사우디", "아람코"))
        and any(term in low for term in ("official selling price", "osp", "oil prices to asia", "crude prices to asia", "공식판매가격", "아시아 원유 가격"))
        and any(term in low for term in ("cut", "cuts", "raise", "raises", "set", "sets", "slash", "slashed", "인하", "인상", "책정"))
    )
    if saudi_osp_context:
        return "saudi_asia_osp_change"

    ex_iran_prewar_context = (
        any(term in low for term in ("excluding iran", "outside iran", "이란 제외"))
        and any(term in low for term in ("middle east gulf", "mideast gulf", "gulf crude", "걸프 원유"))
        and any(term in low for term in ("pre-war level", "prewar level", "pre-war levels", "전쟁 전 수준", "전쟁 이전 수준"))
        and any(term in low for term in ("16.5", "100%"))
    )
    if ex_iran_prewar_context:
        return "ex_iran_crude_prewar_recovery"

    regional_export_phrases = (
        "middle east crude exports", "mideast oil exports", "middle east oil exports",
        "highest since the war", "highest since the iran war", "highest since february",
        "80% of prewar", "80% of pre-war", "prewar oil flow", "pre-war oil flow",
        "중동 원유 수출", "전쟁 이전 대비", "전쟁 전 대비",
    )
    if any(term in low for term in regional_export_phrases):
        has_volume = re.search(
            r"\b(?:[1-9]|1[0-9]|2[0-9])(?:\.[0-9]+)?\s*(?:million\s+(?:barrels\s+per\s+day|bpd)|mbd)\b",
            low,
            flags=re.I,
        ) is not None
        has_recovery_context = any(term in low for term in (
            "highest since", "rebound", "recover", "recovered", "prewar", "pre-war",
            "전쟁 이전", "전쟁 전", "전쟁 후 최고", "snapshot"
        ))
        if has_volume and has_recovery_context:
            return "regional_export_recovery"

    india_import_phrases = (
        "gulf crude imports to india", "gulf arrivals", "gulf oil supplies to india",
        "india imports from middle east", "india's middle east imports", "인도 걸프산", "인도 중동산",
    )
    if any(term in low for term in india_import_phrases) and any(
        term in low for term in ("1.52", "recover", "recovered", "surge", "rise", "회복", "증가")
    ):
        return "india_gulf_import_recovery"

    if (
        any(term in low for term in ("saudi", "saudi arabia", "aramco", "사우디", "아람코"))
        and any(term in low for term in ("pipeline", "송유관"))
        and any(term in low for term in ("80% capacity", "over 80% capacity", "above 80% capacity", "80% 이상", "80% 넘"))
    ):
        return "east_west_pipeline_recovery"

    pipeline_export_resume_phrases = (
        "resumes oil exports",
        "resume oil exports",
        "starts exports after repairs",
        "starts exports",
        "export shipments resume",
        "shipments have now resumed",
        "overseas shipments have now resumed",
        "crude loadings resume",
        "loadings resume",
        "yanbu exports resume",
        "yanbu oil exports resume",
        "수출 재개",
        "선적 재개",
    )
    if (
        any(term in low for term in ("east-west pipeline", "east west pipeline", "yanbu", "petroline", "동서 송유관"))
        and any(term in low for term in pipeline_export_resume_phrases)
    ):
        return "east_west_pipeline_recovery"

    pipeline_recovery_phrases = (
        "east-west pipeline",
        "east west pipeline",
        "petroline",
        "yanbu pipeline",
        "동서 송유관",
        "east–west pipeline",
    )
    pipeline_rate_terms = (
        "million barrels per day", "million bpd", "mbd", "barrels per day",
        "pumping", "flow", "flows", "transport", "throughput", "수송", "송유",
    )
    pipeline_recovery_terms = (
        "restart", "restarted", "resumes", "resumed", "recovery", "hits", "reaches",
        "rises to", "back to", "building up", "increase", "재가동", "회복", "증가",
    )
    if (
        any(term in low for term in pipeline_recovery_phrases)
        and any(term in low for term in pipeline_rate_terms)
        and any(term in low for term in pipeline_recovery_terms)
    ):
        return "east_west_pipeline_recovery"

    flow_recovery_phrases = (
        "ramps up gulf oil exports",
        "boost gulf exports",
        "oil shipments hit six-month high",
        "oil shipments hit a six-month high",
        "highest during the iran war",
        "highest since the iran war",
        "exports recover",
        "exports recovered",
        "export recovery",
        "oil flows rise",
        "oil flows through the strait",
        "middle east exports",
        "gulf oil exports",
        "saudi crude shipments",
        "사우디 원유 수출 회복",
        "걸프 원유 수출 회복",
        "호르무즈 원유 통과 증가",
    )
    if any(phrase in low for phrase in flow_recovery_phrases) and any(
        term in low for term in ("oil", "crude", "barrel", "export", "shipment", "원유", "석유", "수출")
    ):
        return "oil_flow_recovery"

    sts_phrases = (
        "ship-to-ship",
        "ship to ship",
        "sts bottleneck",
        "sts volumes",
        "sts activity",
        "sts transfers",
        "lightering",
        "shuttle trades",
        "gulf of oman",
        "sohar",
        "오만만",
        "선박 간 이송",
    )
    sts_change = (
        "record", "surge", "surged", "rises", "rose", "capacity", "bottleneck",
        "rerouting", "reroute", "boost", "increase", "급증", "기록", "병목", "우회",
    )
    if any(term in low for term in sts_phrases) and any(term in low for term in sts_change):
        return "sts_reroute_expansion"

    hormuz_phrases = (
        "strait of hormuz reopens",
        "hormuz strait reopens",
        "shipping resumes through the strait of hormuz",
        "shipping resumes in the strait of hormuz",
        "traffic returns to normal in the strait of hormuz",
        "hormuz traffic returns to normal",
        "normal transit resumes through hormuz",
        "full passage restored through hormuz",
        "navigation restored in hormuz",
        "호르무즈 해협 통항 정상화",
        "호르무즈 해협 운항 재개",
        "호르무즈 해협 선박 통행 정상화",
        "호르무즈 해협 재개방",
    )
    if ("hormuz" in low or "호르무즈" in low) and any(phrase in low for phrase in hormuz_phrases):
        return "hormuz_normalization"
    return None


def parse_rss(payload: bytes, current: dt.datetime, max_age_hours: int) -> list[NewsItem]:
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise RuntimeError(f"RSS 해석 실패: {exc}") from exc

    cutoff = current.timestamp() - max_age_hours * 3600
    results: list[NewsItem] = []
    for node in root.findall(".//item"):
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        source_node = node.find("source")
        source = (source_node.text if source_node is not None and source_node.text else "").strip()
        if not source and " - " in title:
            source = title.rsplit(" - ", 1)[-1].strip()
        published_raw = (node.findtext("pubDate") or "").strip()
        try:
            published = email.utils.parsedate_to_datetime(published_raw)
            if published.tzinfo is None:
                published = published.replace(tzinfo=UTC)
            published = published.astimezone(UTC)
        except (TypeError, ValueError, OverflowError):
            continue
        if published.timestamp() < cutoff or published.timestamp() > current.timestamp() + 600:
            continue
        event_kind = classify_event(title)
        if not event_kind or not source_is_trusted(source):
            continue
        results.append(
            NewsItem(
                title=title,
                source=source,
                link=link,
                published_utc=published.isoformat().replace("+00:00", "Z"),
                published_epoch=published.timestamp(),
                event_kind=event_kind,
            )
        )
    return results


def google_news_url(query: str) -> str:
    params = urllib.parse.urlencode({"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    return f"https://news.google.com/rss/search?{params}"


def _visible_text(raw_html: str) -> str:
    text = re.sub(r"(?is)<script\b.*?</script>|<style\b.*?</style>", " ", raw_html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _saudi_total_pipeline_target_mbd(title: str) -> float | None:
    text = normalize_text(title)
    # A "10 Mbd expansion" alone is ambiguous: new total or +10 Mbd?
    patterns = (
        r"(?:total|combined|overall|aggregate)\s+(?:oil\s+)?(?:pipeline\s+)?(?:transport\s+)?capacity\s+(?:to|of|at)\s+([0-9]+(?:\.[0-9]+)?)\s*(?:million\s+barrels\s+(?:per|a)\s+day|mbd)",
        r"송유관\s*최종\s*총(?:수송)?용량\s*(?:하루|일일)?\s*([0-9]+(?:\.[0-9]+)?)\s*(?:백만\s*배럴|mbd)",
    )
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.I)
        if match:
            total = float(match.group(1))
            if 7.0 < total <= 25.0:
                return total
    return None


def _saudi_bypass_investment_headline(title: str) -> bool:
    text = normalize_text(title)
    if not any(term in text for term in ("saudi", "aramco", "사우디", "아람코")):
        return False
    if not any(term in text for term in ("pipeline", "pipelines", "송유관")):
        return False
    route_context = any(term in text for term in (
        "hormuz", "bypass", "alternative route", "new export route",
        "additional pipelines", "fourth and fifth", "호르무즈", "우회",
        "대체 송유관", "신규 수출 경로",
    ))
    material_step = any(term in text for term in (
        "develop", "build", "plan", "project", "study", "tender",
        "invite", "participation", "finance", "investment", "award",
        "construction", "expand", "capacity", "commission", "new", "target",
        "개발", "신설", "증설", "설계", "국제 참여", "투자", "발주", "착공", "계약",
    ))
    return route_context and material_step


def _saudi_bypass_stage(title: str) -> str:
    if not _saudi_bypass_investment_headline(title):
        return "unclassified"
    text = normalize_text(title)

    if "minister target total 10 mbd" in text and "2-3 years" in text:
        return "minister_target_reported"
    if _saudi_total_pipeline_target_mbd(title) is not None:
        return "target_total_confirmed"

    # Do not use broad "operating" / "completed" alone: the older
    # 7-Mbd East-West pipeline is already operating.
    if any(term in text for term in (
        "new bypass pipeline commissioned", "new bypass route commissioned",
        "new alternative pipeline inaugurated", "신규 우회 송유관 준공",
    )):
        return "commissioned"
    if any(term in text for term in (
        "construction starts on new", "construction begins on new",
        "breaks ground on new", "신규 우회 송유관 착공",
    )):
        return "construction_started"
    if any(term in text for term in (
        "contract awarded", "awards pipeline contract", "epc contract signed",
        "신규 우회 송유관 계약 체결", "송유관 건설 계약 낙찰",
    )):
        return "contract_awarded"
    if any(term in text for term in (
        "tender issued", "bidding opened", "invites bids for new",
        "신규 우회 송유관 입찰 공고",
    )):
        return "tender_issued"
    if any(term in text for term in (
        "feasibility study", "feasibility work underway",
        "front-end engineering", "fourth and fifth crude export route",
        "신규 우회 송유관 타당성 조사", "기본설계 착수",
    )):
        return "feasibility"
    if any(term in text for term in (
        "seeking international participation", "seeks international participation",
        "invites foreign partners", "inviting international investors",
        "seeking foreign investment", "국제 참여 모색",
        "해외 투자자 참여 모집",
    )):
        return "partners_sought"
    if any(term in text for term in (
        "developing additional pipelines", "builds additional pipelines",
        "building alternative pipelines", "plans new bypass pipelines",
        "developing additional pipeline routes",
        "호르무즈 우회 송유관 추가 개발", "대체 송유관 개발",
        "신규 우회 송유관 추진",
    )):
        return "strategy_announced"
    return "unclassified"


def _saudi_bypass_stage_label(stage: str) -> str:
    return {
        "strategy_announced": "사우디, 호르무즈 우회 송유관 추가 개발 방침",
        "partners_sought": "사우디, 신규 우회 송유관에 국제 참여 모색",
        "minister_target_reported": "사우디 장관, 총용량 하루 1,000만 배럴·2~3년 목표 발표(사업 미확정)",
        "feasibility": "사우디, 신규 우회 송유관 타당성 조사·기본설계",
        "target_total_confirmed": "사우디, 신규 송유관 최종 총수송능력 공식 확인",
        "tender_issued": "사우디, 신규 우회 송유관 입찰 공고",
        "contract_awarded": "사우디, 신규 우회 송유관 계약 체결",
        "construction_started": "사우디, 신규 우회 송유관 착공",
        "commissioned": "사우디, 신규 우회 송유관 준공·전원 인가",
    }.get(stage, "사우디 신규 우회 송유관 단계 미확인")


def _saudi_bypass_first_party_proof(row: NewsItem) -> bool:
    source = normalize_text(row.source)
    allowed_sources = ("saudi ministry of energy", "saudi aramco", "saudi press agency")
    if not any(s == source for s in allowed_sources):
        return False
    parsed = urllib.parse.urlparse(row.link)
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme == "https"
        and any(host == domain or host.endswith("." + domain) for domain in
                ("energy.gov.sa", "aramco.com", "spa.gov.sa"))
    )


def _aramco_official_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and (
        host == "aramco.com" or host.endswith(".aramco.com")
    )


def parse_aramco_bypass_official_rss(
    payload: bytes,
    current: dt.datetime,
    max_age_days: int = 14,
) -> list[NewsItem]:
    """List candidate articles directly on the first-party Aramco RSS.

    A Google News link or headline copied onto another site never qualifies
    as official contract/commissioning evidence.
    """
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise RuntimeError("Aramco 공식 RSS 형식 오류") from exc

    rows: list[NewsItem] = []
    max_items = 80
    for item in root.findall(".//item")[:max_items]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not title or not _aramco_official_url(link):
            continue
        low = normalize_text(title)
        if not any(word in low for word in ("pipeline", "pipelines", "hormuz", "송유관")):
            continue

        raw_date = (item.findtext("pubDate") or "").strip()
        try:
            when = email.utils.parsedate_to_datetime(raw_date)
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
            when = when.astimezone(UTC)
        except (ValueError, TypeError, OverflowError):
            continue
        if when > current + dt.timedelta(minutes=15):
            continue
        if current - when > dt.timedelta(days=max_age_days):
            continue

        if not _saudi_bypass_investment_headline(title):
            continue
        stage = _saudi_bypass_stage(title)
        if stage == "unclassified":
            continue
        rows.append(NewsItem(
            title=title, source="Saudi Aramco", link=link,
            published_utc=when.isoformat().replace("+00:00", "Z"),
            published_epoch=when.timestamp(), event_kind="saudi_bypass_investment",
        ))
    return rows


def fetch_aramco_bypass_official_news(current: dt.datetime) -> list[NewsItem]:
    rss_bytes=fetch_bytes(ARAMCO_OFFICIAL_RSS_URL,timeout=16,attempts=2)
    candidates=parse_aramco_bypass_official_rss(rss_bytes,current)
    confirmed=[]
    for row in candidates[:8]:
        if not _saudi_bypass_first_party_proof(row):
            continue
        try:
            official_html=fetch_bytes(row.link,timeout=15,attempts=1).decode("utf-8","replace")
        except Exception:
            continue

        visible=normalize_text(_visible_text(official_html))
        # The article itself must corroborate exactly this project and stage:
        # a legitimate host alone is insufficient.
        if not _saudi_bypass_investment_headline(visible):
            continue
        page_stage=_saudi_bypass_stage(visible)
        headline_stage=_saudi_bypass_stage(row.title)
        if page_stage != headline_stage:
            continue
        if page_stage=="target_total_confirmed":
            headline_value=_saudi_total_pipeline_target_mbd(row.title)
            page_value=_saudi_total_pipeline_target_mbd(visible)
            if headline_value is None or page_value != headline_value:
                continue

        confirmed.append(row)
    return confirmed


def parse_saudi_10m_minister_report(raw_html: str, current: dt.datetime) -> NewsItem:
    visible=_visible_text(raw_html)
    low=normalize_text(visible)
    markers=("abdulaziz bin salman", "10 million", "three years", "1.2 million", "gas pipeline")
    if not all(x in low for x in markers):
        raise RuntimeError("사우디 장관 1,000만 배럴 보도 날짜·목표·가스관 전환 검증 실패")
    published=dt.datetime.combine(SAUDI_10M_MINISTER_REPORT_DATE,dt.time(),tzinfo=UTC)
    if published>current+dt.timedelta(days=1):
        raise RuntimeError("미래 발표 자료 제외")
    title="Saudi Hormuz alternative pipeline minister target total 10 Mbd in 2-3 years; interim 1.2 Mbd gas pipeline conversion"
    if _saudi_bypass_stage(title)!="minister_target_reported":
        # Synthetic attribution still must satisfy classification logic.
        raise RuntimeError("장관 목표 단계 판정 실패")
    return NewsItem(title,"Argaam",SAUDI_10M_MINISTER_REPORT_URL,
                    published.isoformat().replace("+00:00","Z"),
                    published.timestamp(),"saudi_bypass_investment")


def parse_saudi_bypass_strategy_source(raw_html: str, current: dt.datetime) -> NewsItem:
    text = _visible_text(raw_html)
    low = normalize_text(text)
    # Article must contain the particular minister's attributed statement.
    if not all(marker in low for marker in (
        "11/10/2026", "abdulaziz bin salman", "developing additional pipelines",
        "bypass the strait of hormuz",
    )):
        raise RuntimeError("Argaam 10월 11일 장관 발언 원문·날짜 검증 실패")
    headline = (
        "Saudi Arabia developing additional pipelines as alternative routes bypassing Hormuz"
    )
    if _saudi_bypass_stage(headline) != "strategy_announced":
        raise RuntimeError("신규 송유관 발언 계획 단계 판정 실패")

    # Original publication date, never the current poll time.
    # Source has date precision only, so public alert prints only the date.
    published = dt.datetime.combine(SAUDI_BYPASS_REPORT_DATE, dt.time(), tzinfo=UTC)
    if published > current + dt.timedelta(days=1):
        raise RuntimeError("출처 일자가 미래이므로 제외")
    return NewsItem(
        title=headline,
        source="Argaam",
        link=SAUDI_BYPASS_STRATEGY_URL,
        published_utc=published.isoformat().replace("+00:00", "Z"),
        published_epoch=published.timestamp(),
        event_kind="saudi_bypass_investment",
    )


def _build_saudi_bypass_investment_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None,
) -> str:
    stages = {_saudi_bypass_stage(row.title) for row in news_rows}
    stages.discard("unclassified")
    if len(stages) != 1:
        raise RuntimeError("송유관 신규 투자 단계 혼재 · 전송 차단")
    stage = next(iter(stages))
    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[확인된 단계]",
        _saudi_bypass_stage_label(stage),
        "기존 가동      East-West Pipeline · 최근 발표 580만 배럴/일(10월 6일)",
        "기존 명목능력  하루 700만 배럴 · 최신 실제 가동량과 구분",
    ]
    if stage == "minister_target_reported":
        if not any(row.source=="Argaam" and row.link==SAUDI_10M_MINISTER_REPORT_URL for row in news_rows):
            raise RuntimeError("사우디 1,000만 배럴 목표 원문 확인 실패")
        lines += [
            "장관 목표      하루 총 1,000만 배럴 · 기존 명목 700만보다 +300만 배럴/일",
            "일정          2~3년 목표(2028~2029년) · 공식 착공/완공 확정 아님",
            "단기 전환     가스관 전환 시 7~8주 안에 +120만 배럴/일 가능성",
            "복귀 제약     2027년 5월 전후 가스 운송 복귀 필요",
            "투자 주체     국제 운영·설계·자금 참여 모색 · 확정 수주 업체 없음",
        ]
    if stage == "target_total_confirmed":
        candidates={_saudi_total_pipeline_target_mbd(row.title) for row in news_rows}
        candidates.discard(None)
        if len(candidates)!=1 or not any(_saudi_bypass_first_party_proof(row) for row in news_rows):
            raise RuntimeError("공식 최종 총용량 확인 실패 · 전송 차단")
        total = next(iter(candidates))
        lines.append(f"새 총용량      {total:.1f}백만 배럴/일 · 기존 7.0보다 +{total-7.0:.1f}")
    else:
        lines.append("신규 목표      1,000만 배럴/일·2~3년설은 총용량/증분·기산일 공식 미확인")
    lines += [
        "",
        "[의미]",
        "호르무즈 대체 물류축 증설은 신규 투자 논의이지 계약·착공·완공이 아닙니다.",
        "→ 신규 송유관·펌프·밸브·자동제어·안전·소방·원격관제 발주가 실제 매출 경로입니다.",
        "→ 송유관 유량 증가와 Yanbu 실제 선박 선적량, 전원 인가 시점을 분리합니다.",
        "",
        "[다음 검증]",
        "계획          공식 최종/순증설 용량 · 노선 km · 일정 기산일 · 사업비",
        "사업          사업주체 · 조달공고 · 설계·조달·시공 수주처 · 참여 지분",
        "가동          기존 580만→700만 배럴/일 · 신규선 시험·실제 선적",
        "역풍          허가·토지·폭발/누출·보험·펌프 전력·항만 수용량",
        "",
        "[근거]",
    ]
    for row in news_rows[:2]:
        if row.source == "Argaam" and row.link == SAUDI_BYPASS_STRATEGY_URL:
            lines.append("아르가암 · 2026-10-11 장관 발언 전달(기사 날짜만 확인)")
        else:
            published=dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).astimezone(KST)
            lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d} · {_news_title_ko(row)}")
        if row.link:
            lines.append(f"원문: {row.link}")
    lines += [
        "",
        "[주의]",
        "OPEC 2050년 에너지 +23%와 석유 투자 17조7,000억 달러는 2026년 6월 발표된 세계 전망입니다.",
        "사우디 신규 사업비·확정 수주액이 아니며, 같은 전망을 반복해 신규 알림하지 않습니다.",
    ]
    return "\n".join(lines).strip() + "\n"


def parse_eu_diesel_reserve_snapshot(raw_html: str, current: dt.datetime) -> NewsItem:
    text = _visible_text(raw_html)
    low = normalize_text(text)
    required = (
        any(term in low for term in ("energy commissioner", "dan jørgensen", "dan jorgensen"))
        and "diesel" in low
        and any(term in low for term in ("strategic reserves", "emergency oil-reserve", "emergency stocks", "strategic stocks"))
        and any(term in low for term in ("possibility", "discuss", "release", "releasing"))
    )
    if not required:
        raise RuntimeError("EU diesel reserve interview markers not found")
    title = "EU energy chief considers release of strategic diesel reserves"
    return NewsItem(
        title=title,
        source="Euronews",
        link=EU_DIESEL_RESERVE_URL,
        published_utc=current.isoformat().replace("+00:00", "Z"),
        published_epoch=current.timestamp(),
        event_kind="eu_diesel_reserve_policy",
    )


def parse_saudi_osp_snapshot(
    raw_html: str,
    current: dt.datetime,
    source_url: str,
    source_name: str,
) -> NewsItem:
    text = _visible_text(raw_html)

    month_match = re.search(
        r"(November|December|January|February|March|April|May|June|July|August|September|October)\s+(?:Arab\s+Light|crude|oil)",
        text,
        flags=re.I,
    )
    if not month_match:
        month_match = re.search(
            r"(November|December|January|February|March|April|May|June|July|August|September|October)\s+(?:delivery|loadings?)",
            text,
            flags=re.I,
        )
    delivery_month = month_match.group(1).title() if month_match else "November"

    # Prefer the Reuters-style prose because it contains both current and monthly changes.
    light = re.search(
        r"Arab\s+Light.*?(?:OSP|official\s+selling\s+price).*?Asia.*?"
        r"(?:at\s+)?\$?([0-9.]+)\s+a\s+barrel\s+below.*?"
        r"(?:down|cut)\s+\$?([0-9.]+)\s+from\s+the\s+previous\s+month",
        text,
        flags=re.I | re.S,
    )
    if not light:
        light = re.search(
            r"Arab\s+Light.*?(?:Asia|East\s+Asia).*?\$?([0-9.]+)\s+(?:a\s+barrel\s+)?below",
            text,
            flags=re.I | re.S,
        )

    # Exact current differentials also appear in the OSP tables.
    table_values = re.search(
        r"(?:NOVEMBER|November).*?(?:SUPER\s+LIGHT|Super\s+Light).*?(-?[0-9.]+).*?"
        r"(?:EXTRA\s+LIGHT|Extra\s+Light).*?(-?[0-9.]+).*?"
        r"(?:LIGHT|Light).*?(-?[0-9.]+).*?"
        r"(?:MEDIUM|Average|Medium).*?(-?[0-9.]+).*?"
        r"(?:HEAVY|Heavy).*?(-?[0-9.]+)",
        text,
        flags=re.I | re.S,
    )

    if table_values:
        super_light = float(table_values.group(1))
        extra_light = float(table_values.group(2))
        asia_light = float(table_values.group(3))
        asia_medium = float(table_values.group(4))
        asia_heavy = float(table_values.group(5))
    else:
        super_light = -3.35 if "-3.35" in text else None
        extra_light = -4.50 if "-4.50" in text else None
        asia_light = -5.00 if ("$5" in text and ("below" in text.lower() or "-5.00" in text)) else None
        asia_medium = -6.00 if "-6.00" in text else None
        asia_heavy = -7.35 if "-7.35" in text else None

    if light and len(light.groups()) >= 2:
        asia_light = -abs(float(light.group(1)))
        light_delta = -abs(float(light.group(2)))
    else:
        light_delta = -3.0 if ("down $3" in text.lower() or "drop from the previous month" in text.lower() or "down us$3" in text.lower()) else None

    heavy_cut = re.search(
        r"(?:Arab\s+Medium\s+and\s+Arab\s+Heavy|heavier\s+grades).*?(?:cut|cuts|reduced).*?\$?([0-9.]+)\s+a\s+barrel",
        text,
        flags=re.I | re.S,
    )
    heavy_delta = -abs(float(heavy_cut.group(1))) if heavy_cut else (-5.0 if "change" in text.lower() and "-5.00" in text else None)

    eu_raise = re.search(
        r"(?:raised|raise).*?(?:northwest|north-west)\s+Europe.*?\$?([0-9.]+)\s+a\s+barrel"
        r"|(?:northwest|north-west)\s+Europe.*?(?:raised|raise).*?\$?([0-9.]+)\s+a\s+barrel",
        text,
        flags=re.I | re.S,
    )
    europe_delta = None
    if eu_raise:
        raw_europe_delta = eu_raise.group(1) or eu_raise.group(2)
        europe_delta = abs(float(raw_europe_delta)) if raw_europe_delta is not None else None
    elif "northwest europe" in text.lower() and "0.85" in text:
        europe_delta = 3.0
    us_unchanged = "unchanged" in text.lower() and ("united states" in text.lower() or "u.s." in text.lower() or "north america" in text.lower())

    if asia_light is None:
        raise RuntimeError("Saudi Asia Arab Light OSP not found")

    widest = "june 2020" in text.lower()
    title = (
        f"Saudi OSP {delivery_month} Asia: Super Light {super_light if super_light is not None else 0:.2f}; "
        f"Extra Light {extra_light if extra_light is not None else 0:.2f}; "
        f"Arab Light {asia_light:.2f}"
        + (f" MoM {light_delta:.2f}" if light_delta is not None else "")
        + f"; Arab Medium {asia_medium if asia_medium is not None else 0:.2f}"
        + (f" MoM {heavy_delta:.2f}" if heavy_delta is not None else "")
        + f"; Arab Heavy {asia_heavy if asia_heavy is not None else 0:.2f}"
        + (f" MoM {heavy_delta:.2f}" if heavy_delta is not None else "")
        + (f"; NW Europe MoM +{europe_delta:.2f}" if europe_delta is not None else "")
        + ("; US unchanged" if us_unchanged else "")
        + ("; widest Asia Light discount since June 2020" if widest else "")
    )

    return NewsItem(
        title=title,
        source=source_name,
        link=source_url,
        published_utc=current.isoformat().replace("+00:00", "Z"),
        published_epoch=current.timestamp(),
        event_kind="saudi_asia_osp_change",
    )


def fetch_saudi_osp_snapshots(current: dt.datetime) -> list[NewsItem]:
    items: list[NewsItem] = []
    errors: list[str] = []
    source_names = ("Reuters via BOE Report", "Saudi Aramco via Argaam")
    for url, source_name in zip(SAUDI_NOVEMBER_OSP_URLS, source_names):
        try:
            raw = fetch_bytes(url, timeout=25, attempts=2).decode("utf-8", errors="replace")
            items.append(parse_saudi_osp_snapshot(raw, current, url, source_name))
        except Exception as exc:
            errors.append(f"{source_name}: {type(exc).__name__}: {exc}")
    if not items:
        raise RuntimeError(" | ".join(errors))
    return items


def _extract_saudi_osp_metrics(news_rows: list[NewsItem]) -> dict[str, float | str | None]:
    text = " ".join(str(row.title or "") for row in news_rows)

    def val(pattern: str) -> float | None:
        m = re.search(pattern, text, flags=re.I)
        return float(m.group(1)) if m else None

    month_match = re.search(r"Saudi\s+OSP\s+([A-Za-z]+)\s+Asia", text, flags=re.I)
    delivery_month = month_match.group(1).title() if month_match else None
    return {
        "delivery_month": delivery_month,
        "asia_super_light": val(r"Super\s+Light\s+(-?[0-9.]+)"),
        "asia_extra_light": val(r"Extra\s+Light\s+(-?[0-9.]+)"),
        "asia_light": val(r"Arab\s+Light\s+(-?[0-9.]+)"),
        "asia_light_delta": val(r"Arab\s+Light\s+-?[0-9.]+\s+MoM\s+(-?[0-9.]+)"),
        "asia_medium": val(r"Arab\s+Medium\s+(-?[0-9.]+)"),
        "asia_medium_delta": val(r"Arab\s+Medium\s+-?[0-9.]+\s+MoM\s+(-?[0-9.]+)"),
        "asia_heavy": val(r"Arab\s+Heavy\s+(-?[0-9.]+)"),
        "asia_heavy_delta": val(r"Arab\s+Heavy\s+-?[0-9.]+\s+MoM\s+(-?[0-9.]+)"),
        "europe_delta": val(r"NW\s+Europe\s+MoM\s+\+?([0-9.]+)"),
        "us_unchanged": 1.0 if "US unchanged" in text else 0.0,
        "widest_since_2020": 1.0 if "widest Asia Light discount since June 2020" in text else 0.0,
    }


_TANKER_2026_MONTHS = (
    ("january", "jan", "1월"), ("february", "feb", "2월"),
    ("march", "mar", "3월"), ("april", "apr", "4월"),
    ("may", "5월"), ("june", "jun", "6월"),
    ("july", "jul", "7월"), ("august", "aug", "8월"),
    ("september", "sep", "sept", "9월"),
    ("october", "oct", "10월"),
    ("november", "nov", "11월"),
    ("december", "dec", "12월"),
)


def _is_tankertrackers_direct_message(row: NewsItem) -> bool:
    if row.source != "TankerTrackers" or row.event_kind != "tankertrackers_7country_crude_mtd":
        return False
    p = urllib.parse.urlparse(row.link)
    return bool(
        p.scheme == "https" and p.hostname == "t.me"
        and p.username is None and p.password is None and p.port in (None, 443)
        and re.fullmatch(r"/tankertrackers/[1-9][0-9]*", p.path)
        and not p.query and not p.fragment
    )


def _extract_tankertrackers_7country_metrics(
    rows: list[NewsItem],
) -> dict[str, float | int | str] | None:
    for row in sorted(rows, key=lambda r: r.published_epoch, reverse=True):
        if not _is_tankertrackers_direct_message(row):
            continue
        pattern = (
            r"TankerTrackers 2026 seven-country crude MTD month=(10|11|12); "
            r"jan=([0-9]{1,2}\.[0-9]{3}); "
            r"feb=([0-9]{1,2}\.[0-9]{3}); "
            r"sep=([0-9]{1,2}\.[0-9]{3}); "
            r"(?:prev=([0-9]{1,2}\.[0-9]{3}); )?"
            r"latest=([0-9]{1,2}\.[0-9]{3}); "
            r"scope=iran,iraq,kuwait,qatar,saudi arabia,uae,oman"
        )
        match = re.fullmatch(pattern, row.title)
        if not match:
            continue
        month = int(match.group(1))
        jan, feb, sep, latest = (
            float(match.group(2)), float(match.group(3)),
            float(match.group(4)), float(match.group(6))
        )
        prev = float(match.group(5)) if match.group(5) else (sep if month == 10 else None)
        if prev is None:
            continue
        if not (5.0 <= jan <= 35.0 and 5.0 <= feb <= 35.0
                and 0.0 < sep <= 35.0 and 0.0 < prev <= 35.0
                and 0.0 < latest <= 35.0):
            continue
        pub = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC)
        # Do not label a partial October reading as a completed full-month rate.
        if pub.year != 2026 or month != pub.month:
            continue
        return {
            "month": month, "jan_mbd": jan, "feb_mbd": feb,
            "sep_mbd": sep, "prev_mbd": prev, "latest_mbd": latest,
            "published_utc": pub.isoformat(timespec="seconds"),
            "origin_link": row.link,
        }
    return None


def parse_tankertrackers_seven_country_mtd(
    raw_html: str, current: dt.datetime,
) -> NewsItem:
    """Parse author-owned public Telegram posts only, without OCR or news extrapolation.

    Fail closed for photo-only, wrong-country, stale, unverified or 7-day-only posts.
    Source observation cut-off is not independently known; use month-to-date label.
    """
    if not current.tzinfo:
        raise ValueError("시간대 없는 조회는 허용하지 않습니다")
    matches = list(re.finditer(
        r'<div\b[^>]*\bdata-post=["\x27]tankertrackers/([1-9][0-9]*)["\x27][^>]*>',
        raw_html, flags=re.I,
    ))
    candidates: list[NewsItem] = []
    for i, item in enumerate(matches):
        block = raw_html[item.start():matches[i+1].start() if i+1 < len(matches) else len(raw_html)]
        time_match = re.search(r'<time\b[^>]*\bdatetime=["\x27]([^"\x27]+)["\x27]', block, re.I)
        if not time_match:
            continue
        try:
            published = dt.datetime.fromisoformat(time_match.group(1).replace("Z","+00:00")).astimezone(UTC)
        except (ValueError, TypeError):
            continue
        age_hours = (current.astimezone(UTC) - published).total_seconds() / 3600.0
        if age_hours < -0.17 or age_hours > 72.0 or published.year != 2026:
            continue
        month = published.month
        if month < 10:
            continue

        # Require text content from this single author post, never neighboring posts.
        text_match = re.search(
            r'<div\b[^>]*class=["\x27][^"\x27]*tgme_widget_message_text\b[^"\x27]*["\x27][^>]*>(.*?)</div\s*>',
            block, flags=re.I | re.S,
        )
        if not text_match:
            continue
        text = _visible_text(text_match.group(1))
        low = normalize_text(text)
        if not ("2026" in low and "crude" in low and "export" in low and "middle east" in low):
            continue
        # Exact fixed 7-country scope. The author's 10-country weekly series is *not* comparable.
        if not all(re.search(r"\b" + re.escape(c) + r"\b",low) for c in TANKERTRACKERS_EXPECTED_SCOPE):
            continue
        if re.search(r"\b(israel|syria|yemen|bahrain|egypt|sudan)\b",low):
            continue
        if any(term in low for term in ("7 complete days", "week-on-week", "7-day average", "last 7 days")):
            continue
        readings: list[float] = []
        valid = True
        for names in _TANKER_2026_MONTHS[:month]:
            alternatives = "|".join(re.escape(name) for name in names)
            m = re.search(
                rf"(?<![\w])(?:{alternatives})\s*[:：=\-]?\s*([0-9]{{1,2}}\.[0-9]{{3}})(?![0-9])",
                low,
            )
            if not m:
                valid = False
                break
            n = float(m.group(1))
            if not (0.0 < n < 35.0 and math.isfinite(n)):
                valid = False
                break
            readings.append(n)
        if not valid:
            continue
        title = (
            f"TankerTrackers 2026 seven-country crude MTD month={month}; "
            f"jan={readings[0]:.3f}; feb={readings[1]:.3f}; "
            f"sep={readings[8]:.3f}; prev={readings[-2]:.3f}; "
            f"latest={readings[-1]:.3f}; "
            "scope=iran,iraq,kuwait,qatar,saudi arabia,uae,oman"
        )
        candidates.append(NewsItem(
            title=title, source="TankerTrackers",
            link=f"https://t.me/tankertrackers/{item.group(1)}",
            published_utc=published.isoformat().replace("+00:00","Z"),
            published_epoch=published.timestamp(),
            event_kind="tankertrackers_7country_crude_mtd",
        ))
    if not candidates:
        raise RuntimeError("TankerTrackers 공식 게시물 내 2026년 7개국 월간 원유 수출 숫자·시점 검증 불가(이미지만 게시했거나 접근 제한)")
    best = max(candidates, key=lambda r: r.published_epoch)
    if _extract_tankertrackers_7country_metrics([best]) is None:
        raise RuntimeError("TankerTrackers 원천·국가범위·월중 수치 내부 검증 불일치")
    return best


def _build_tankertrackers_seven_country_alert_body(
    rows: list[NewsItem],
    oil: Quote | None, current: dt.datetime, fx: Quote | None,
) -> str:
    m = _extract_tankertrackers_7country_metrics(rows)
    if m is None:
        raise RuntimeError("TankerTrackers 원문 확인 실패 · Telegram 전송 차단")
    v = float(m["latest_mbd"])
    feb = float(m["feb_mbd"])
    prev = float(m["prev_mbd"])
    month = int(m["month"])
    jan_feb_avg = (float(m["jan_mbd"]) + feb) / 2.0
    ratio_feb = v / feb * 100.0
    ratio_avg = v / jan_feb_avg * 100.0
    delta = v - prev
    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[현재 숫자]",
        f"{month}월 잠정      {v:.3f}백만 배럴/일 · 중동 7개국·이란 포함",
        f"2월 비교      {feb:.3f}백만 배럴/일 대비 {ratio_feb:.1f}%",
        f"전쟁 전 평균  1~2월 평균 대비 {ratio_avg:.1f}%",
        f"{month-1}월 비교      {prev:.3f} → {v:.3f}백만 배럴/일 · 하루 {delta*100:+,.1f}만 배럴 변화",
        "집계 범위     이란·이라크·쿠웨이트·카타르·사우디·UAE·오만",
    ]
    if oil is not None and fx is not None:
        lines.append(f"시장 참고     Brent {oil.price:.2f}달러/배럴 · 원·달러 {fx.price:,.2f}원")
    lines.extend([
        "",
        "[핵심]",
        "10월은 월말 확정치가 아닌 게시 시점의 월중 잠정 수치입니다.",
        "→ 원유 수출량 회복과 호르무즈 항로 정상화·경유/항공유 공급 회복은 별개입니다.",
        "",
        "[다음 확인]",
        "실물          중동 7개국 동일 범위·최종 10월 월평균·수정치",
        "항로          호르무즈 실제 통과량 · 오만만 이송 · 홍해 우회 · 보험·VLCC",
        "정제품        중동 정제품 수출·중국/러시아 경유 물량 · 정제마진",
        "",
        "[근거]",
        f"TankerTrackers 공식 계정 · 게시 시각 {m['published_utc']} · 집계 마감일 별도 확인",
        f"원문: {m['origin_link']}",
        "",
        "[주의]",
        "이번 회복률은 2월 단일월/1~2월 평균의 두 비교입니다. Kpler의 이란 제외·콘덴세이트 자료와 섞지 않습니다.",
        "글/표에서 직접 확인된 숫자만 사용하며, 이미지 전용 게시물은 검증 없이 OCR·추정해 발송하지 않습니다.",
    ])
    return "\n".join(lines).strip() + "\n"


def parse_kpler_prewar_export_snapshot(raw_html: str, current: dt.datetime) -> NewsItem:
    text = _visible_text(raw_html)

    current_match = re.search(
        r"At\s+least\s+([0-9.]+)\s*mbd\s+left\s+the\s+region\s+between\s+1\s+and\s+28\s+September",
        text,
        flags=re.I,
    )
    prewar_match = re.search(
        r"matching\s+the\s+pre-war\s+average\s+excluding\s+Iran",
        text,
        flags=re.I,
    )
    bypass_match = re.search(
        r"([0-9.]+)%\s+of\s+the\s+region['’]s\s+crude\s+now\s+leaves\s+without\s+crossing\s+Hormuz",
        text,
        flags=re.I,
    )
    prewar_bypass_match = re.search(
        r"against\s+([0-9.]+)%\s+before\s+the\s+war",
        text,
        flags=re.I,
    )
    hormuz_match = re.search(
        r"([0-9.]+)%\s+physically\s+crossed\s+Hormuz,\s*([0-9.]+)\s*mbd",
        text,
        flags=re.I,
    )
    sts_match = re.search(
        r"more\s+than\s+([0-9.]+)%\s+of\s+the\s+crude\s+crossing\s+the\s+strait\s+changed\s+tankers",
        text,
        flags=re.I,
    )

    if not (current_match and prewar_match and bypass_match and prewar_bypass_match and hormuz_match):
        raise RuntimeError("Kpler pre-war export snapshot metrics not found")

    current_mbd = float(current_match.group(1))
    bypass_pct = float(bypass_match.group(1))
    prewar_bypass_pct = float(prewar_bypass_match.group(1))
    hormuz_pct = float(hormuz_match.group(1))
    hormuz_mbd = float(hormuz_match.group(2))
    sts_pct = float(sts_match.group(1)) if sts_match else None

    title = (
        f"Kpler Gulf crude excluding Iran {current_mbd:.1f} Mbd, 100% pre-war average; "
        f"Hormuz {hormuz_mbd:.1f} Mbd {hormuz_pct:.0f}%; "
        f"bypass {bypass_pct:.0f}% vs pre-war {prewar_bypass_pct:.0f}%"
        + (f"; STS over {sts_pct:.0f}%" if sts_pct is not None else "")
    )
    return NewsItem(
        title=title,
        source="Kpler",
        link=KPLER_PREWAR_EXPORT_URL,
        published_utc=current.isoformat().replace("+00:00", "Z"),
        published_epoch=current.timestamp(),
        event_kind="ex_iran_crude_prewar_recovery",
    )


def _extract_ex_iran_prewar_metrics(news_rows: list[NewsItem]) -> dict[str, float | None]:
    text = " ".join(normalize_text(row.title) for row in news_rows)

    def grab(pattern: str) -> float | None:
        m = re.search(pattern, text, flags=re.I)
        return float(m.group(1)) if m else None

    current_mbd = grab(r"excluding\s+iran\s+([0-9]+(?:\.[0-9]+)?)\s+mbd")
    recovery_pct = grab(r"([0-9]+(?:\.[0-9]+)?)%\s+pre-war")
    hormuz_mbd = grab(r"hormuz\s+([0-9]+(?:\.[0-9]+)?)\s+mbd")
    hormuz_pct = grab(r"hormuz\s+[0-9]+(?:\.[0-9]+)?\s+mbd\s+([0-9]+(?:\.[0-9]+)?)%")
    bypass_pct = grab(r"bypass\s+([0-9]+(?:\.[0-9]+)?)%")
    prewar_bypass_pct = grab(r"pre-war\s+([0-9]+(?:\.[0-9]+)?)%")
    sts_pct = grab(r"sts\s+over\s+([0-9]+(?:\.[0-9]+)?)%")

    return {
        "current_mbd": current_mbd,
        "recovery_pct": recovery_pct,
        "hormuz_mbd": hormuz_mbd,
        "hormuz_pct": hormuz_pct,
        "bypass_pct": bypass_pct,
        "prewar_bypass_pct": prewar_bypass_pct,
        "sts_pct": sts_pct,
    }


def _eia_weekly_table_values(
    text: str,
    start_label: str,
    end_label: str,
    expected_count: int,
) -> list[float]:
    a = text.find(start_label)
    if a < 0:
        raise RuntimeError(f"EIA 주간표에서 품목 행을 찾지 못함: {start_label}")
    b = text.find(end_label, a + len(start_label))
    if b < 0:
        raise RuntimeError(f"EIA 주간표에서 행 경계를 찾지 못함: {end_label}")
    segment = text[a + len(start_label):b]
    raw = re.findall(r"(?<![0-9])([0-9]{1,4}\.[0-9]{2,3})(?![0-9])", segment)
    if len(raw) != expected_count:
        raise RuntimeError(f"EIA 주간표 기간·값 개수 불일치: {start_label} {len(raw)} vs {expected_count}")
    vals = [float(v) for v in raw]
    if not all(math.isfinite(v) for v in vals):
        raise RuntimeError(f"EIA 주간표에 비정상 숫자 존재: {start_label}")
    return vals


def _eia_refining_spread(wti_barrel: float, gas_gallon: float, diesel_gallon: float) -> float:
    if not (15 <= wti_barrel <= 350 and 0.25 <= gas_gallon <= 20 and 0.25 <= diesel_gallon <= 20):
        raise ValueError("EIA 가격 범위가 비정상: 원유/휘발유/경유 단위 확인 필요")
    # (2 gasoline barrels + 1 diesel barrel - 3 crude barrels) / 3 crude barrels;
    # gasoline and diesel are $/gallon and WTI is $/barrel (42 gallons per barrel).
    return ((2 * gas_gallon + diesel_gallon) * 42.0 / 3.0) - wti_barrel


def parse_eia_weekly_refining_snapshot(raw_html: str, current: dt.datetime) -> NewsItem:
    """Official EIA weekly NYH conventional gasoline, NYH ULSD, WTI spot proxy.

    Not the same as Bloomberg's futures-based WTI 3-2-1, and not realized profit.
    All inputs must come from the same EIA date columns.
    """
    visible = _visible_text(raw_html)
    if not all(marker in visible for marker in (
        "Spot Prices", "WTI - Cushing, Oklahoma",
        "Conventional Gasoline", "Ultra-Low-Sulfur No. 2 Diesel Fuel",
    )):
        raise RuntimeError("EIA 공식 현물표 헤더·품목 확인 실패")

    dates_part = visible.split("WTI - Cushing, Oklahoma", 1)[0]
    stamp_strings = re.findall(r"(?<!\d)(\d{2}/\d{2}/\d{2})(?!\d)", dates_part)
    if len(stamp_strings) < 2 or len(stamp_strings) > 10:
        raise RuntimeError("EIA 주간표 기준일 2개 이상 확인 불가")
    dates = [dt.datetime.strptime(d, "%m/%d/%y").replace(tzinfo=UTC) for d in stamp_strings]
    if any(dates[i] >= dates[i + 1] for i in range(len(dates) - 1)):
        raise RuntimeError("EIA 주간표 기준일 중복·역순")
    now_date = current.astimezone(UTC).date()
    last_date = dates[-1].date()
    if last_date > now_date + dt.timedelta(days=1):
        raise RuntimeError("EIA 주간표 기준일이 미래")
    age_days = (now_date - last_date).days
    if age_days > 14:
        raise RuntimeError(f"EIA 주간 현물값 {age_days}일 경과 · 오래된 수치 발송 금지")

    n = len(dates)
    wti = _eia_weekly_table_values(visible, "WTI - Cushing, Oklahoma", "Brent - Europe", n)
    conventional = visible.split("Conventional Gasoline", 1)[1].split("RBOB Regular Gasoline", 1)[0]
    gas = _eia_weekly_table_values(conventional, "New York Harbor, Regular", "U.S. Gulf Coast, Regular", n)
    distillate = visible.split("Ultra-Low-Sulfur No. 2 Diesel Fuel", 1)[1].split("Kerosene-Type Jet Fuel", 1)[0]
    diesel = _eia_weekly_table_values(distillate, "New York Harbor", "U.S. Gulf Coast", n)

    last_spread = _eia_refining_spread(wti[-1], gas[-1], diesel[-1])
    prev_spread = _eia_refining_spread(wti[-2], gas[-2], diesel[-2])
    move = last_spread - prev_spread
    if max(last_spread, prev_spread) < EIA_REFINING_MIN_LEVEL_USD:
        raise RuntimeError("EIA 정제마진 고마진 구간이 아니어서 알림 제외")
    if abs(move) < EIA_REFINING_MIN_ABS_WEEKLY_MOVE_USD:
        raise RuntimeError(f"EIA 정제마진 주간 변동 {move:+.2f}달러 · 의미 있는 변화 기준 미충족")
    if not (math.isfinite(last_spread) and math.isfinite(prev_spread) and math.isfinite(move)):
        raise RuntimeError("EIA 정제마진 계산 결과 비정상")

    title = (
        f"EIA weekly refining proxy {last_date.isoformat()}; "
        f"latest {last_spread:.2f} USD/bbl; previous {prev_spread:.2f} USD/bbl; "
        f"delta {move:+.2f} USD/bbl; WTI {wti[-1]:.2f} USD/bbl; "
        f"NYH regular gasoline {gas[-1]:.3f} USD/gal; "
        f"NYH ULSD {diesel[-1]:.3f} USD/gal"
    )
    return NewsItem(
        title=title,
        source=EIA_REFINING_SOURCE,
        link=EIA_REFINING_WEEKLY_URL,
        published_utc=current.isoformat().replace("+00:00", "Z"),
        published_epoch=current.timestamp(),
        event_kind="eia_refining_crack_watch",
    )


def _extract_eia_refining_metrics(rows: list[NewsItem]) -> dict[str, float | str] | None:
    for row in rows:
        if row.event_kind != "eia_refining_crack_watch" or row.source != EIA_REFINING_SOURCE or row.link != EIA_REFINING_WEEKLY_URL:
            continue
        pattern = (
            r"EIA weekly refining proxy (\d{4}-\d{2}-\d{2}); "
            r"latest ([+-]?\d+\.\d{2}) USD/bbl; previous ([+-]?\d+\.\d{2}) USD/bbl; "
            r"delta ([+-]\d+\.\d{2}) USD/bbl; WTI (\d+\.\d{2}) USD/bbl; "
            r"NYH regular gasoline (\d+\.\d{3}) USD/gal; NYH ULSD (\d+\.\d{3}) USD/gal"
        )
        m = re.fullmatch(pattern, row.title)
        if not m:
            continue
        latest, previous, delta = float(m.group(2)), float(m.group(3)), float(m.group(4))
        if not all(math.isfinite(v) for v in (latest, previous, delta)):
            continue
        if abs((latest - previous) - delta) > 0.025:
            continue
        return {
            "week": m.group(1),
            "latest": latest, "previous": previous, "move": delta,
            "wti": float(m.group(5)), "gas": float(m.group(6)), "diesel": float(m.group(7)),
        }
    return None


def _build_eia_refining_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None
) -> str:
    m = _extract_eia_refining_metrics(news_rows)
    if m is None:
        raise RuntimeError("EIA 공식 지표 숫자 불일치 · Telegram 전송 차단")
    latest, previous, move = float(m["latest"]), float(m["previous"]), float(m["move"])
    direction = "확대" if move > 0 else "축소"
    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[현재 숫자]",
        f"주간 기준      {m['week']} · EIA 현물 3-2-1 유사 지표",
        f"정제마진      {latest:.2f}달러/배럴 · 전주 {previous:.2f}달러 · {move:+.2f}달러 {direction}",
        f"입력 가격     WTI {float(m['wti']):.2f}달러/배럴 · 휘발유 {float(m['gas']):.3f}달러/갤런 · 경유 {float(m['diesel']):.3f}달러/갤런",
    ]
    if fx is not None:
        lines.append(f"원화 환산     약 {latest * fx.price:,.0f}원/배럴 · 원·달러 {fx.price:,.2f}원")
    lines.extend([
        "",
        "[핵심]",
        "원유 가격과 정제품 가격의 차이를 분리해 추적합니다. 정제마진은 곧바로 영업이익이 아닙니다.",
        (
            "→ 가격차 확대는 정유사의 잠재적인 가공수익에 우호적이지만 운임·에너지·가동률·재고평가를 확인해야 합니다."
            if move > 0 else
            "→ 아직 고마진이더라도 주간 차이 축소는 정유사의 추가 이익 증가세가 둔화될 조기 경보입니다."
        ),
        "",
        "[한국 전이]",
        "정유          S-OIL·SK에너지·GS칼텍스·HD현대오일뱅크: 아시아 실제 정제마진·원가 확인",
        "역방향        항공·운송: 항공유·경유 가격 상승 시 비용 부담",
        "",
        "[다음 체크]",
        "미국          EIA 다음 주 현물가격·정유 가동률·휘발유/중간유분 재고",
        "해외          싱가포르 경유·항공유 정제마진 · 중국 수출 재개 · 중동 정제시설 복구",
        "정책          G7 비축유 실제 방출량 · 미국 디젤 수출 제한 여부",
        "",
        "[근거]",
        f"{EIA_REFINING_SOURCE} · 기준 {m['week']} · 공식 현물가격 주간표",
        f"원문: {EIA_REFINING_WEEKLY_URL}",
        "",
        "[주의]",
        "공식 WTI·뉴욕항 일반휘발유·초저유황경유의 동일 주간 현물가격으로 재계산한 유사 3-2-1입니다.",
        "Bloomberg 선물 3-2-1·Shell 회사별 정제마진과 다른 지표이며, 영업비·수율·재고손익을 차감하지 않았습니다.",
        "6주 내역만으로 '52주 신고가'나 '사상 최고'를 단정하지 않습니다.",
    ])
    return "\n".join(lines).strip() + "\n"


def parse_venezuela_reuters_plan(raw_html: str, current: dt.datetime, source_url: str) -> NewsItem:
    """Verify Reuters full article before emitting the attributed *plan* stage."""
    if source_url not in VENEZUELA_20261017_SOURCE_URLS:
        raise RuntimeError("미승인 베네수엘라 Reuters 링크")
    low = normalize_text(_visible_text(raw_html))
    anchors = (
        "venezuela", "rodriguez", "76 billion", "five years",
        "250 rigs", "17 oil fields", "61 agreements",
    )
    if not all(v in low for v in anchors) or "reuters" not in low:
        raise RuntimeError("Reuters 발표 핵심 7가지·기사 작성자 확인 불가")
    if not any(x in low for x in ("expects", "expect", "nearly", "almost")):
        raise RuntimeError("이미 투자 확정된 것으로 잘못 해석할 위험")
    zulia_present = (
        "zulia" in low and "70,000" in low
        and "370,000" in low and "400,000" in low
    )
    title = (
        "Venezuela oil expects 76 billion over five years; 250 rigs planned, "
        "17 oil fields, 61 agreements; investment not paid"
        + ("; Zulia self-reported 70000 to 370000 bpd target 400000" if zulia_present else "")
    )
    return NewsItem(
        title,VENEZUELA_SOURCE_REUTERS,source_url,
        VENEZUELA_PLAN_STORY_TIME.isoformat(),VENEZUELA_PLAN_STORY_TIME.timestamp(),
        "venezuela_oil_investment",
    )


def parse_venezuela_government_agreements(raw_html: str, current: dt.datetime) -> NewsItem:
    low = normalize_text(_visible_text(raw_html))
    anchors = ("pdvsa", "61 acuerdos", "44", "105", "delcy")
    if not all(v in low for v in anchors):
        raise RuntimeError("베네수엘라 외교부 협정 61건·추가 44건 원문 직접 확인 실패")
    stamp = dt.datetime(2026,10,9,15,tzinfo=UTC)
    return NewsItem(
        "Venezuela PDVSA signed 61 agreements and 44 others negotiating; "
        "supporting context only, not confirmation of 76 billion funding",
        VENEZUELA_SOURCE_MINISTRY,VENEZUELA_OFFICIAL_61_URL,
        stamp.isoformat(),stamp.timestamp(),"venezuela_oil_investment"
    )


def _nabep_milestone_numbers(title: str) -> tuple[int,int,int,int,int] | None:
    """Exact Oct-13 milestone signature, not equipment commissioned count."""
    match = re.fullmatch(
        r"Venezuela NABEP Oct2026 disclosed rig milestone: "
        r"drilling (\d+) arrived; workover (\d+) deploying; "
        r"other rigs (\d+) purchased; steam boilers (\d+) purchased; "
        r"heavy machines (\d+) purchased; self-reported capital USD1bn; "
        r"company-reported output over 200000 bpd", title
    )
    if not match:
        return None
    return tuple(int(x) for x in match.groups())


def parse_nabep_oct13_equipment_release(
    raw_html: str, source_url: str, publisher: str
) -> NewsItem:
    if publisher == VENEZUELA_NABEP_COMPANY_SOURCE:
        if source_url not in VENEZUELA_NABEP_COMPANY_URLS:
            raise RuntimeError("미승인 NABEP 원문")
    elif publisher == VENEZUELA_NABEP_TRADE_SOURCE:
        if source_url not in VENEZUELA_NABEP_TRADE_URLS:
            raise RuntimeError("미승인 독립 석유 전문매체")
    else:
        raise RuntimeError("미승인 장비공급 기사 발행자")
    text = normalize_text(_visible_text(raw_html))
    required = (
        any(z in text for z in ("nabep", "north american blue energy")),
        "workover" in text and ("11" in text or "eleven" in text) and "550" in text,
        "drilling" in text and ("two" in text or "2" in text) and "1,500" in text,
        ("october 7" in text or "oct. 7" in text or "7 october" in text),
        "60 rigs" in text and "30 steam boilers" in text and "70" in text,
        ("200,000" in text or "200000" in text),
        ("$1 billion" in text or "us$1 billion" in text or "us$1.0 billion" in text),
    )
    if not all(required):
        raise RuntimeError("NABEP 2기 도착·11기 배치·60기 구매·10억 달러·20만 배럴 원문 검증 실패")
    canonical = (
        "Venezuela NABEP Oct2026 disclosed rig milestone: "
        "drilling 2 arrived; workover 11 deploying; other rigs 60 purchased; "
        "steam boilers 30 purchased; heavy machines 70 purchased; "
        "self-reported capital USD1bn; company-reported output over 200000 bpd"
    )
    return NewsItem(
        canonical,publisher,source_url,
        VENEZUELA_NABEP_EVENT_DATE.isoformat(),VENEZUELA_NABEP_EVENT_DATE.timestamp(),
        "venezuela_nabep_equipment",
    )


def _nabep_milestone_evidence(rows: list[NewsItem]) -> bool:
    company = [
        r for r in rows if r.source == VENEZUELA_NABEP_COMPANY_SOURCE
        and r.link in VENEZUELA_NABEP_COMPANY_URLS
        and _nabep_milestone_numbers(r.title) == (2,11,60,30,70)
    ]
    trade = [
        r for r in rows if r.source == VENEZUELA_NABEP_TRADE_SOURCE
        and r.link in VENEZUELA_NABEP_TRADE_URLS
        and _nabep_milestone_numbers(r.title) == (2,11,60,30,70)
    ]
    return bool(company and trade)


def fetch_nabep_equipment_milestone() -> list[NewsItem]:
    rows=[]
    errors=[]
    groups=(
        (VENEZUELA_NABEP_COMPANY_URLS,VENEZUELA_NABEP_COMPANY_SOURCE),
        (VENEZUELA_NABEP_TRADE_URLS,VENEZUELA_NABEP_TRADE_SOURCE),
    )
    for urls, source in groups:
        for url in urls:
            try:
                html_page=fetch_bytes(url,timeout=7,attempts=1).decode("utf-8","replace")
                item=parse_nabep_oct13_equipment_release(html_page,url,source)
                rows.append(item)
                break
            except Exception as exc:
                errors.append(f"{source} {urllib.parse.urlparse(url).hostname}: {type(exc).__name__}")
    if not _nabep_milestone_evidence(rows):
        raise RuntimeError("NABEP 원문+전문매체 검증 실패: "+" | ".join(errors))
    return rows


def _build_nabep_oct13_alert_body(
    rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None
) -> str:
    if not _nabep_milestone_evidence(rows):
        raise RuntimeError("NABEP 장비 도착 근거 2종 미확인 · Telegram 송출 차단")
    parts=[
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[현재 숫자]",
        "자료 기준      2026년 10월 13일 NABEP 기업 발표·석유 전문매체 보도",
        "시추장비      1,500마력 2기 · 10월 7일 현장 도착(가동 여부 별도)",
        "유정보수장비  550마력 11기 · 배치 중(전량 가동 확정 아님)",
        "별도 구매     시추·보수장비 60기 · 증기보일러 30기 · 중장비 70대",
        "회사 주장     자체투자 약 10억 달러 · 원유 생산 하루 20만 배럴 초과",
    ]
    if fx is not None:
        parts.append(f"원화 환산     기업 자체투자 주장 약 {fx.price/1000:.4f}조원 · 환율 {fx.price:,.2f}원/달러")
    else:
        parts.append(
            f"원화 환산     기업 자체투자 주장 약 1조 3,336억원"
            f" · 10월 16일 관측 환율 {VENEZUELA_20261016_KRW_PER_USD:,.2f}원/달러 기준"
        )
    parts.extend([
        "",
        "[핵심]",
        "이것은 17개 유전·시추장비 250기 계획 전체가 이미 집행됐다는 증거가 아닙니다.",
        "→ 2기 도착·11기 배치 중·60기 구매는 서로 다른 단계이며 합산하지 않습니다.",
        "→ 760억 달러 5년 정부 투자 예상액과 NABEP의 자체투자 10억 달러 주장은 별도 기준입니다.",
        "",
        "[다음 확인]",
        "장비          2기 현장 실제 시추 개시 · 11기 정비 가동률 · 60기 구매분 인도",
        "자금          10억 달러 외부 감사·계약대금·추가 시추/설비투자 발주",
        "물량          NABEP 20만 배럴/일 독립 추적 · PDVSA 전체 생산·수출 물량",
        "역풍          전력·희석제·송유관·인허가·보험 병목, 설비 정지·교체비",
        "",
        "[근거]",
    ])
    for r in rows[:2]:
        stamp=dt.datetime.fromtimestamp(r.published_epoch,tz=UTC).astimezone(KST)
        parts.append(f"{r.source} · 자료 {stamp:%m-%d %H:%M KST}")
        parts.append(f"원문: {r.link}")
    parts.extend([
        "",
        "[주의]",
        "구매/도착/배치/시추 가동은 서로 다릅니다. 250기 대비 이행률을 임의 계산하지 않습니다.",
        "장비·자체투자·생산량은 기업 발표를 전문매체가 전달한 수치로, 감사 완료 물량은 아닙니다.",
    ])
    return "\n".join(parts).strip()+"\n"


def fetch_venezuela_reuters_plan(current: dt.datetime) -> NewsItem:
    errors=[]
    for url in VENEZUELA_20261017_SOURCE_URLS:
        try:
            page=fetch_bytes(url,timeout=7,attempts=1).decode("utf-8","replace")
            return parse_venezuela_reuters_plan(page,current,url)
        except Exception as exc:
            errors.append(f"{urllib.parse.urlparse(url).hostname}: {type(exc).__name__}")
    raise RuntimeError("Reuters 본문·재게시 직접 검증 실패: "+" | ".join(errors))


def _venezuela_has_verified_reuters(rows: list[NewsItem]) -> bool:
    for r in rows:
        if r.source != VENEZUELA_SOURCE_REUTERS or r.link not in VENEZUELA_20261017_SOURCE_URLS:
            continue
        if ("76 billion" in r.title and "250 rigs planned" in r.title
                and "17 oil fields" in r.title and "61 agreements" in r.title):
            return True
    return False


def _venezuela_has_official_61(rows: list[NewsItem]) -> bool:
    return any(
        r.source == VENEZUELA_SOURCE_MINISTRY
        and r.link == VENEZUELA_OFFICIAL_61_URL
        and "61 agreements and 44 others negotiating" in r.title
        for r in rows
    )


def _venezuela_plan_summary(rows: list[NewsItem]) -> dict:
    if not (_venezuela_has_verified_reuters(rows) and _venezuela_has_official_61(rows)):
        raise RuntimeError("베네수엘라 투자 Reuters·정부 근거 부족: 발송 차단")
    r=next(r for r in rows if r.source==VENEZUELA_SOURCE_REUTERS)
    return {"amount_usd":76000000000, "years":5, "rigs_planned":250,
            "fields":17, "agreements":61, "zulia_claim": "Zulia self-reported" in r.title,
            "source_link":r.link}


def _build_venezuela_oil_plan_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None
) -> str:
    stage_set={_venezuela_investment_stage(r.title) for r in news_rows}
    stage_set.discard("official_agreements_context")
    stage_set.discard("unclassified")
    if len(stage_set)!=1:
        raise RuntimeError("베네수엘라 상이한 투자단계 혼합")
    stage=next(iter(stage_set))
    lines=[
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[한눈에]",
    ]
    if stage=="plan_announced":
        d=_venezuela_plan_summary(news_rows)
        lines.extend([
            "판정          정부 예상 투자계획 발표 · 자금 집행 확정 아님",
            "투자          5년간 약 760억 달러 · 연평균 단순 152억 달러",
            "미국 협정     17개 유전 · 시추장비 250기 투입 계획(발주·가동 미확인)",
            "계약          PDVSA 61건 기존 협정 · 개별 발주·투자 집행 미확인",
        ])
        historic=VENEZUELA_20261016_KRW_PER_USD
        historic_krw=76000000000*historic
        lines.append(
            f"원화 환산     약 {int(historic_krw//1e12)}조 "
            f"{int((historic_krw%1e12)//1e8):,}억원"
            f" · 10월 16일 기준 {historic:,.2f}원/달러 (실시간 환율 아님)"
        )
        if d["zulia_claim"]:
            lines.append("술리아주      7만→37만 배럴/일 · 정부 주장/증가 기간 미공개")
            lines.append("연말 목표     40만 배럴/일 · 목표치(실제 관측 아님)")
        lines.extend([
            "",
            "[핵심]",
            "중동 공급차질 대응의 장기 대체 경로지만 760억 달러가 당장 석유시장에 투입된 것은 아닙니다.",
            "→ 투자계획·협정 체결과 신규 시추장비 발주·실제 생산·수출은 서로 다른 단계입니다.",
            "",
            "[다음 확인]",
            "자금          계약별 금융조달·투자 확정·실제 지출 증빙",
            "제재          미 재무부(OFAC) 일반허가 49B 조건과 개별 허가 여부",
            "장비          250기 실제 발주·통관·시추 개시/가동 대수",
            "물량          PDVSA·독립자료 생산량·선적량, 술리아주 40만 목표 이행",
            "실적          Chevron·SLB 등 공개 수주·설비투자·실제 매출",
            "",
            "[위험]",
            "정전·송유관·희석제·정유·유조선/보험 병목으로 허가 후에도 생산·수출이 지연될 수 있습니다.",
        ])
    else:
        lines.extend([
            f"투자단계      {stage} · 보도 단계(현금집행·장비 가동은 별도 확인)",
            "",
            "[다음 확인]",
            "발표기관·계약 상대방·발주번호·실제 장비 수·생산물량·선적 도착 증빙",
        ])
    if oil is not None:
        direction="상승" if oil.change>0 else "하락" if oil.change<0 else "보합"
        lines.append(f"Brent         {oil.price:.2f}달러/배럴 · {oil.change_pct:+.2f}% {direction}")
    lines.extend(["","[근거]"])
    for r in news_rows[:3]:
        publish=dt.datetime.fromtimestamp(r.published_epoch,tz=UTC).astimezone(KST)
        lines.append(f"{_source_name_ko(r.source)} · 자료 {publish:%m-%d %H:%M KST}")
        if r.link:
            lines.append(f"원문: {r.link}")
    lines.extend([
        "",
        "[주의]",
        "Reuters가 전한 대통령 발언과 정부의 기존 61건 협정은 서로 다른 확인 범위입니다.",
        "Chevron·SLB의 기존 별도 사업을 이번 250기 확정 납품계약으로 간주하지 않습니다.",
    ])
    return "\n".join(lines).strip()+"\n"


def parse_doe_oct22_refinery_program(raw_html: str, current: dt.datetime) -> NewsItem:
    if current.astimezone(UTC).date() < dt.date(2026, 10, 22):
        raise RuntimeError("발표일 이전의 정책 사건은 조회 불가")
    low = normalize_text(_visible_text(raw_html))
    needed = ("october 22, 2026", "up to $150 million", "defense production act",
              "title iii", "refining", "$1 billion", "selection process is ongoing")
    if not all(x in low for x in needed):
        raise RuntimeError("DOE 지원한도·기존 예산·기업선정 진행중 원문 검증 실패")
    stamp = dt.datetime(2026, 10, 22, 12, tzinfo=UTC)
    return NewsItem(
        "DOE Oct22 $150m DPA III nationwide refinery support; "
        "prior $1 billion funding; selection ongoing; recipients unannounced",
        DOE_OCT22_REFINERY_SOURCE, DOE_OCT22_REFINERY_URL,
        stamp.isoformat().replace("+00:00","Z"), stamp.timestamp(),
        "us_dpa_refinery_funding_oct22",
    )


def _doe_oct22_first_party(rows: list[NewsItem]) -> bool:
    return any(
        r.event_kind == "us_dpa_refinery_funding_oct22"
        and r.source == DOE_OCT22_REFINERY_SOURCE
        and r.link == DOE_OCT22_REFINERY_URL
        and "selection ongoing; recipients unannounced" in r.title
        and "$150m" in r.title
        for r in rows
    )


def parse_delek_tyler_dpa_remarks(raw_html: str, current: dt.datetime) -> NewsItem:
    low=normalize_text(_visible_text(raw_html))
    if not ("delek" in low and "tyler" in low and "defense production act" in low
            and ("expand the refinery" in low or "going to expand" in low)
            and "military spec" in low):
        raise RuntimeError("Delek 부통령 발언의 증설·법률·군수연료 직접 확인 실패")
    stamp=dt.datetime(2026,10,13,20,tzinfo=UTC)
    return NewsItem(
        "Delek Tyler DPA announced October 13; exact budget, added daily capacity and commissioning unknown",
        DELEK_VANCE_SOURCE, DELEK_TYLER_TRANSCRIPT_URL,
        stamp.isoformat(),stamp.timestamp(),"delek_tyler_dpa"
    )


def parse_iea_oct15_statement(raw_html: str, current: dt.datetime) -> NewsItem:
    low=normalize_text(_visible_text(raw_html))
    markers=("15 october 2026","march 2026 collective action",
             "330 million barrels","100 million barrels",
             "20 million barrels of diesel","as soon as possible","400 million barrels")
    if not all(v in low for v in markers):
        raise RuntimeError("IEA 이사회 날짜·기존 3월약정·실행량·잔여량·경유량 검증 실패")
    stamp=dt.datetime(2026,10,15,15,tzinfo=UTC)
    return NewsItem(
        "IEA official 15 October 2026: released approximately 330 million barrels; "
        "remaining around 100 million barrels of March 2026 action to be accelerated; "
        "over 20 million barrels diesel as soon as possible; not a new extra 100 million",
        IEA_OCT15_SOURCE,IEA_OCT15_URL,stamp.isoformat(),stamp.timestamp(),"iea_oct15_reserve_execution"
    )


def parse_iea_oct15_secondary_report(
    raw_html: str, current: dt.datetime, source: str, source_url: str
) -> NewsItem:
    """Secondary evidence of a dated IEA statement when official site blocks bots.

    Do not claim direct official-site retrieval. A Reuters report plus an
    independently authored The National report are necessary for confirmation.
    """
    allowed = dict(IEA_OCT15_REPORT_URLS)
    if source not in allowed and source not in ("로이터(IEA 성명 인용)",):
        raise RuntimeError("IEA 대체 출처가 허용되지 않음")
    if (source, source_url) not in IEA_OCT15_REPORT_URLS:
        raise RuntimeError("IEA 대체 URL·발행자 불일치")
    text = normalize_text(_visible_text(raw_html))
    markers = (
        ("international energy agency" in text or "iea" in text),
        ("oct 15" in text or "october 15" in text or "15 october" in text
         or "thursday" in text),
        ("330 million" in text or "330-million" in text),
        ("20 million" in text or "20-million" in text),
        ("diesel" in text),
        ("march" in text),
        ("release" in text),
    )
    if not all(markers):
        raise RuntimeError("IEA 대체 기사에서 날짜·3.3억·경유 2천만·3월 약정 검증 실패")
    # National confirms the extra crucial remaining amount explicitly.
    if source.startswith("더내셔널") and not (
        "100 million" in text or "100-million" in text
    ):
        raise RuntimeError("IEA 잔여 1억 배럴 수치가 독립 기사에 없음")
    if current < dt.datetime(2026, 10, 15, 15, tzinfo=UTC):
        raise RuntimeError("IEA 발표 이전 데이터로 알림 생성 금지")
    stamp = dt.datetime(2026, 10, 15, 15, tzinfo=UTC)
    return NewsItem(
        "IEA 15 October 2026 Reuters and The National corroborate: "
        "330 million barrels released; around 100 million barrels outstanding "
        "from March action; over 20 million barrels diesel priority; not an extra 100 million",
        source, source_url, stamp.isoformat(), stamp.timestamp(),
        "iea_oct15_reserve_execution",
    )


def _iea_reprints_cross_checked(rows: list[NewsItem]) -> bool:
    accepted = {
        row.source
        for row in rows
        if (row.source, row.link) in IEA_OCT15_REPORT_URLS
        and row.event_kind == "iea_oct15_reserve_execution"
        and row.title.startswith("IEA 15 October 2026 Reuters and The National corroborate:")
    }
    return "로이터(IEA 성명 인용)" in accepted and "더내셔널(IEA 성명 인용)" in accepted


def _eia_stock_row(text: str, label: str, n: int=6) -> list[int]:
    token=r"\d{1,3}(?:,\d{3})+"
    pattern=rf"(?<![A-Za-z]){re.escape(label)}\s+((?:{token}\s+){{{n-1}}}{token})(?=\s|$)"
    match=re.search(pattern,text,flags=re.I)
    if not match:
        raise RuntimeError(f"EIA 주간 기준일과 행의 {n}개 수치 불일치: {label}")
    result=[int(x.replace(",","")) for x in re.findall(token,match.group(1))]
    if len(result)!=n: raise RuntimeError("EIA 주간 관측치 부족")
    return result


class NoMaterialStockChange(RuntimeError):
    """The official table was read successfully but no alert condition changed."""


def _eia_weekly_release_window(text: str, week: dt.date, current: dt.datetime) -> None:
    """A weekly observation is not stale merely because its Friday is 8+ days old."""
    today = current.astimezone(ZoneInfo("America/New_York")).date()
    age = (today - week).days
    release = re.search(r"(?<!Next )Release Date:\s*(\d{1,2}/\d{1,2}/\d{4})", text, re.I)
    next_release = re.search(r"Next Release Date:\s*(\d{1,2}/\d{1,2}/\d{4})", text, re.I)
    if release or next_release:
        if not (release and next_release):
            raise RuntimeError("EIA 발표일/차기 발표일 불완전 · 기간 초과 확인 불가")
        published = dt.datetime.strptime(release.group(1), "%m/%d/%Y").date()
        following = dt.datetime.strptime(next_release.group(1), "%m/%d/%Y").date()
        if not (1 <= (published-week).days <= 10 and 1 <= (following-published).days <= 10
                and published <= today <= following and 0 <= age <= 17):
            raise RuntimeError(f"EIA 주간재고 자료 기간 초과·발표 일정 불일치: {week}/{published}/{following}")
    elif not 0 <= (current.astimezone(UTC).date()-week).days <= 7:
        # Legacy fixtures/no publication metadata: do not extend the old TTL.
        raise RuntimeError(f"EIA 주간재고 자료 기간 초과·지연값 경보 금지: {age}일")


def parse_eia_weekly_stock_balance(raw_html: str, current: dt.datetime) -> NewsItem:
    txt=_visible_text(raw_html)
    anchor="Total Crude Oil and Petroleum Products (Incl. SPR)"
    if anchor not in txt: raise RuntimeError("EIA 원유·정제품 공식표 식별 실패")
    date_strings=re.findall(r"(?<!\d)\d{2}/\d{2}/\d{2}(?!\d)",txt.split(anchor,1)[0])
    if len(date_strings)!=6: raise RuntimeError("EIA 기준일 열 6개 확인 실패")
    dates=[dt.datetime.strptime(x,"%m/%d/%y").date() for x in date_strings]
    if any((dates[i+1]-dates[i]).days!=7 for i in range(5)):
        raise RuntimeError("EIA 발표 주간 날짜 간격 불일치")
    _eia_weekly_release_window(txt, dates[-1], current)
    com=_eia_stock_row(txt,"Commercial Crude Oil (Excl. Lease Stock)")
    sp=_eia_stock_row(txt,"SPR")
    crude_total=_eia_stock_row(txt,"Crude Oil (Including SPR)")
    gas=_eia_stock_row(txt,"Total Motor Gasoline")
    dist=_eia_stock_row(txt,"Distillate Fuel Oil")
    if any(abs(com[i]+sp[i]-crude_total[i])>1 for i in (-1,-2)):
        raise RuntimeError("EIA 상업용 원유·전략비축유 합계 검산 실패")
    if not (200000<com[-1]<800000 and 100000<gas[-1]<500000
            and 20000<dist[-1]<300000 and 0<sp[-1]<800000):
        raise RuntimeError("EIA 주간재고 수치 범위 검산 실패")
    c_change = com[-1]-com[-2]
    g_change = gas[-1]-gas[-2]
    d_change = dist[-1]-dist[-2]
    previous_dist_change = dist[-2]-dist[-3]
    material_draw = c_change <= -5000 or d_change <= -2000
    material_reversal = (
        abs(d_change) >= 1500 and d_change * previous_dist_change < 0
        and abs(g_change) >= 2500
    )
    # Treat synchronized major inventory builds as bearish surplus pressure.
    # This is distinct from a week-on-week distillate sign reversal or an SPR release.
    material_joint_build = (
        (c_change >= 3000 and g_change >= 3000)
        or (g_change >= 4000 and d_change >= 1500)
    )
    # A new official weekly SPR draw or refill is its own physical supply
    # signal, not contingent on commercial crude/gasoline/distillate thresholds.
    # The existing immutable week-end key still limits it to one alert/week.
    spr_change = sp[-1] - sp[-2]
    if not (material_draw or material_reversal or material_joint_build or spr_change != 0):
        raise NoMaterialStockChange("EIA 재고 경보 변화 임계치 미충족")
    title=(f"EIA stocks week {dates[-1].isoformat()} kbar;"
           f" commercial {com[-1]} delta {com[-1]-com[-2]:+d};"
           f" gasoline {gas[-1]} delta {gas[-1]-gas[-2]:+d};"
           f" distillate {dist[-1]} delta {dist[-1]-dist[-2]:+d};"
           f" SPR {sp[-1]} delta {sp[-1]-sp[-2]:+d}")
    return NewsItem(title,EIA_STOCKS_SOURCE,EIA_STOCKS_URL,
                    current.isoformat().replace("+00:00","Z"),current.timestamp(),"eia_weekly_stock_balance")


def _eia_stock_metrics(rows: list[NewsItem]) -> dict[str,int|str] | None:
    pat=(r"EIA stocks week (\d{4}-\d{2}-\d{2}) kbar;"
         r" commercial (\d+) delta ([+-]\d+);"
         r" gasoline (\d+) delta ([+-]\d+);"
         r" distillate (\d+) delta ([+-]\d+);"
         r" SPR (\d+) delta ([+-]\d+)")
    for r in rows:
        if r.source!=EIA_STOCKS_SOURCE or r.link!=EIA_STOCKS_URL: continue
        match=re.fullmatch(pat,r.title)
        if not match: continue
        z=[int(match.group(i)) for i in range(2,10)]
        if min(z[0],z[2],z[4],z[6])<0:continue
        return dict(week=match.group(1),commercial=z[0],c_delta=z[1],
                    gasoline=z[2],g_delta=z[3],distillate=z[4],d_delta=z[5],
                    spr=z[6],spr_delta=z[7])
    return None


def _build_doe_oct22_funding_body(rows: list[NewsItem], oil: Quote | None,
                                  current: dt.datetime, fx: Quote | None) -> str:
    if not _doe_oct22_first_party(rows):
        raise RuntimeError("DOE 공식 원문 검증 실패 · 메시지 차단")
    ceiling="1억5,000만 달러"
    base="10억 달러"
    if fx is not None:
        ceiling+=f"(약 {round(fx.price*150_000_000/100_000_000):,}억원)"
        base+=f"(약 {round(fx.price*1_000_000_000/100_000_000):,}억원)"
    else:
        ceiling+="(원화 환산 최신 환율 확인 불가)"
        base+="(원화 환산 최신 환율 확인 불가)"
    lines=[
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),"",
        "[예산·정책]",
        "새 발표    2026-10-22 · DPA 제303조 기반 정유·저장·물류 지원",
        f"사업 상한  최대 {ceiling}",
        f"재원       기존 에너지 관련 국비 {base} · 추가로 중복 합산 금지",
        "수혜기업   아직 선정 중 · 시설별 금액·실제 지급 미확정",
        "",
        "[핵심]",
        "이번 전국 프로그램 예산을 10월 13일 Delek 타일러 공장의 확정 수령액으로 볼 수 없습니다.",
        "→ 금액 배정→시설 허가·시공→생산량 증가→실제 매출은 별개 단계입니다.",
        "",
        "[다음 확인]",
        "정부       DOE 수혜시설·기업 선정·개별 지원액·정부 구매약정",
        "설비       증설 용량·건설/전력·안전/소방·설치·검수 일정",
        "운영       가동률·연료별 생산량·장기 유지보수 계약 여부",
        "",
        "[근거]",
        "미국 에너지부 · 2026-10-22 공식자료",
        f"원문: {DOE_OCT22_REFINERY_URL}",
    ]
    if fx is not None:
        lines.insert(7,f"환율       달러당 {fx.price:,.2f}원 · 시장데이터 신선도 통과")
    return "\n".join(lines).strip()+"\n"


def _build_delek_dpa_body(rows: list[NewsItem], oil: Quote | None,
                          current: dt.datetime, fx: Quote | None) -> str:
    lines=[
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),"",
        "[한눈에]","사업          Delek 타일러 정유공장, 명목 정제능력 7만5,000배럴/일",
        "단계          부통령, 국방물자생산법(DPA)을 통한 증설계획 발표",
        "미확정        증설예산·신규 용량·착공·완공·군수연료 공급계약",
        "","[수익구조]","기존          휘발유·경유·항공유 판매 중",
        "미래          실제 증설 처리량×제품가격과 정제마진·장기 정비수익",
        "","[다음 확인]",
        "정부          DPA 제303조 실제 지원금·정부 구매약정",
        "기업          Delek 공시·증설 투자결정·환경 및 안전허가",
        "공정          조달→건설→시운전→실제 상업생산·품질 검수",
        "","[주의]",
        "수백만 갤런이라는 발언에는 생산기간이 없어 일간 증산량으로 바꿀 수 없습니다.",
        "국방물자생산법 활용 계획은 착공 완료 또는 국고지원금 지급과 다릅니다.",
        "","[근거]",
        "부통령 발언 속기록 · 2026-10-13",
        f"원문: {DELEK_TYLER_TRANSCRIPT_URL}",
        "백악관 DPA 제303조 기존 결정 · 2026-04-20",
        f"원문: {DELEK_DPA_MEMO_URL}"
    ]
    return "\n".join(lines)+"\n"


def _build_iea_reserve_body(rows: list[NewsItem], oil: Quote | None,
                            current: dt.datetime, fx: Quote | None) -> str:
    lines=[
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),"",
        "[한눈에]","3월 기존 약정      총 4억 배럴(원래 계획)",
        "기집행             약 3억3,000만 배럴",
        "잔여               약 1억 배럴 · 신속 집행 합의",
        "경유               2,000만 배럴 초과 · 조속히 공급",
        "","[핵심]",
        "이번 잔여 1억 배럴은 기존 3월 약정의 미방출 물량입니다.",
        "경유 2,000만 배럴 초과를 별도 신규 2,000만 배럴로 더하지 않습니다.",
        "일부 회원국의 기존 계획 초과 방출로 최종 합계는 4억 배럴을 넘어설 전망입니다.",
        "","[다음 확인]",
        "집행               IEA 국가별 방출 결정·실제 공급일·배정 물량",
        "제품               경유 재고·유럽 경유 가격·아시아 정제마진",
        "역풍               방출지연·연료규격·보험·운송 병목",
        "","[근거]","IEA 이사회 공식 성명 · 2026-10-15",
        f"원문: {IEA_OCT15_URL}"
    ]
    if not any(r.source == IEA_OCT15_SOURCE and r.link == IEA_OCT15_URL for r in rows):
        lines.extend([
            "조회 구분       IEA 공식 사이트 자동접근 제한(403) · 로이터와 더내셔널 보도로 수치 교차확인",
            "주의             공식문서를 직접 수집한 실행으로 표기하지 않음",
        ])
        for row in rows:
            if (row.source, row.link) in IEA_OCT15_REPORT_URLS:
                lines.extend([f"{row.source} · 2026-10-15", f"원문: {row.link}"])
    return "\n".join(lines)+"\n"


def _build_eia_stock_body(rows: list[NewsItem], oil: Quote | None,
                          current: dt.datetime, fx: Quote | None) -> str:
    m=_eia_stock_metrics(rows)
    if m is None: raise RuntimeError("EIA 원자료 검증 실패 · 알림 생성 중단")
    def mm(k): return int(m[k])/1000.0
    # The EIA reference period is the week-end, not the publication date.
    # A large joint crude/gasoline inventory build is not a direct measure of demand.
    joint_build = int(m["c_delta"]) >= 3000 and int(m["g_delta"]) >= 3000
    lines=[
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),"",
        "[현재 숫자]",f"기준               {m['week']} · 단위 백만 배럴",
        f"전략비축유         {mm('spr')-mm('spr_delta'):.3f} → {mm('spr'):.3f} · 전주 {mm('spr_delta'):+.3f} ({100*mm('spr_delta')/(mm('spr')-mm('spr_delta')):+.2f}%)",
        f"상업용 원유        {mm('commercial')-mm('c_delta'):.3f} → {mm('commercial'):.3f} · 전주 {mm('c_delta'):+.3f}",
        f"휘발유             {mm('gasoline')-mm('g_delta'):.3f} → {mm('gasoline'):.3f} · 전주 {mm('g_delta'):+.3f}",
        f"증류유             {mm('distillate')-mm('d_delta'):.3f} → {mm('distillate'):.3f} · 전주 {mm('d_delta'):+.3f}",
        "","[핵심]",
        "상업용 원유 재고와 전략비축유는 다른 계정입니다. 증류유는 경유·난방유 포함.",
        "상업용 원유 감소만으로 모든 정제품 부족을 확정하지 않습니다.",
        *(
            ["전략비축유 감소는 시장 완충 여력 축소 신호입니다. 재고 순감소는 실제 총방출량과 다릅니다.",
             "방출 종료로 추가 공급이 줄거나 비축유 반환·재매입이 늘면 유가 상승 요인이 될 수 있습니다. 생산 증가·수요 둔화는 반대 요인입니다.",
             "한국은 유가 상승 시 원유 수입비·항공/운송비·물가 부담 확대 가능. 정유사는 제품별 정제마진을 별도 확인합니다."]
            if int(m["spr_delta"]) < 0 else
            ["전략비축유 순증가는 비상 대응 여력 회복 신호입니다. 신규 매입인지 기존 계약 반환인지는 별도 확인합니다."]
            if int(m["spr_delta"]) > 0 else []
        ),
        *(
            [
                "상업용 원유·휘발유 재고 동반 증가가 확인됐습니다. 정제품 재고와 분리해 해석합니다.",
                "대폭 재고 증가가 곧바로 수요 급감 확정은 아닙니다. 정제 투입·수입·수출과 함께 확인해야 합니다.",
            ] if joint_build else []
        ),
        "","[다음 확인]",
        "본업               원유 생산·수입·정유시설 가동률·가공물량",
        "정제품             경유·휘발유 재고와 제품별 정제마진",
        "정부               실제 전략비축유 방출·IEA 집행량",
        "","[근거]",f"EIA 주간 공식 재고 · 원문: {EIA_STOCKS_URL}"
    ]
    return "\n".join(lines)+"\n"


def parse_kpler_sts_snapshot(raw_html: str, current: dt.datetime) -> NewsItem:
    text = _visible_text(raw_html)
    record = re.search(
        r"September\s+(\d{1,2})\s+to\s+date\s+currently\s+tracking\s+at\s+a\s+record\s+([0-9.]+)\s*Mbd",
        text,
        flags=re.I,
    )
    since_war = re.search(
        r"average\s+of\s+([0-9.]+)\s*Mbd\s+since\s+the\s+US-Iran\s+war",
        text,
        flags=re.I,
    )
    baseline = re.search(
        r"from\s+just\s+([0-9.]+)\s*Mbd\s+in\s+2025",
        text,
        flags=re.I,
    )
    vlcc = re.search(
        r"3\s*Mbd\s+of\s+Saudi\s+crude.*?between\s+(\d+)\s+and\s+(\d+)\s+additional\s+VLCCs",
        text,
        flags=re.I,
    )
    if not record or not since_war or not baseline:
        raise RuntimeError("Kpler STS snapshot metrics not found")
    day = int(record.group(1))
    record_mbd = float(record.group(2))
    since_war_mbd = float(since_war.group(1))
    baseline_mbd = float(baseline.group(1))
    year = current.astimezone(KST).year
    source_date = dt.date(year, 9, day)
    if source_date > current.astimezone(KST).date() + dt.timedelta(days=1):
        raise RuntimeError(f"Kpler STS source date in future: {source_date}")
    vlcc_text = f"; Saudi 3 Mbd requires {vlcc.group(1)}-{vlcc.group(2)} additional VLCCs" if vlcc else ""
    title = (
        f"Kpler Gulf of Oman STS record {record_mbd:.1f} Mbd as of {source_date.isoformat()}; "
        f"since-war average {since_war_mbd:.1f} Mbd; 2025 average {baseline_mbd:.2f} Mbd"
        f"{vlcc_text}"
    )
    return NewsItem(
        title=title,
        source="Kpler",
        link=KPLER_STS_URL,
        published_utc=current.isoformat().replace("+00:00", "Z"),
        published_epoch=current.timestamp(),
        event_kind="sts_reroute_expansion",
    )


def parse_mideast_export_snapshot(raw_html: str, current: dt.datetime, source_url: str) -> NewsItem:
    text = _visible_text(raw_html)

    current_patterns = (
        r"rebounded\s+in\s+September\s+to\s+([0-9.]+)\s+million\s+barrels\s+per\s+day",
        r"rebounded\s+in\s+September\s+to\s+([0-9.]+)\s+million\s+bpd",
        r"Middle\s+East\s+crude\s+exports.*?([0-9.]+)\s+million\s+(?:barrels\s+per\s+day|bpd)",
    )
    hormuz_patterns = (
        r"Strait\s+of\s+Hormuz.*?(?:about|approximately)?\s*([0-9.]+)\s+million\s+bpd",
        r"exports\s+via\s+the\s+Strait\s+of\s+Hormuz.*?([0-9.]+)\s+million\s+bpd",
    )
    feb_patterns = (
        r"from\s+([0-9.]+)\s+million\s+bpd\s+in\s+February",
        r"below\s+the\s+([0-9.]+)\s+million\s+bpd.*?February",
        r"([0-9.]+)\s+million\s+bpd\s+in\s+February",
    )
    saudi_patterns = (
        r"Saudi\s+Arabia.*?ship\s+about\s+([0-9.]+)\s+million\s+bpd",
        r"Saudi\s+Arabia.*?exports.*?([0-9.]+)\s+million\s+bpd",
    )
    ras_patterns = (
        r"Ras\s+Tanura.*?about\s+([0-9.]+)\s+million\s+bpd",
        r"Ras\s+Tanura.*?([0-9.]+)\s+million\s+bpd",
    )

    def first_number(patterns: tuple[str, ...]) -> float | None:
        for pattern in patterns:
            match = re.search(pattern, text, flags=re.I | re.S)
            if match:
                return float(match.group(1))
        return None

    current_mbd = first_number(current_patterns)
    hormuz_mbd = first_number(hormuz_patterns)
    feb_mbd = first_number(feb_patterns)
    saudi_mbd = first_number(saudi_patterns)
    ras_mbd = first_number(ras_patterns)

    if current_mbd is None or hormuz_mbd is None or feb_mbd is None:
        raise RuntimeError(
            f"regional export snapshot metrics missing current={current_mbd} "
            f"hormuz={hormuz_mbd} feb={feb_mbd}"
        )
    if not (5.0 <= current_mbd <= 25.0 and 2.0 <= hormuz_mbd <= 20.0 and 10.0 <= feb_mbd <= 30.0):
        raise RuntimeError(
            f"regional export snapshot out of range current={current_mbd} "
            f"hormuz={hormuz_mbd} feb={feb_mbd}"
        )
    if current_mbd > feb_mbd * 1.25:
        raise RuntimeError(
            f"regional export snapshot implausible current={current_mbd} feb={feb_mbd}"
        )

    gap_mbd = feb_mbd - current_mbd
    recovery_pct = current_mbd / feb_mbd * 100.0 if feb_mbd else 0.0
    extras = []
    if saudi_mbd is not None:
        extras.append(f"Saudi {saudi_mbd:.3f} Mbd")
    if ras_mbd is not None:
        extras.append(f"RasTanura {ras_mbd:.3f} Mbd")
    extra_text = "; " + "; ".join(extras) if extras else ""

    title = (
        f"Middle East crude exports snapshot {current_mbd:.3f} Mbd; "
        f"Hormuz {hormuz_mbd:.3f} Mbd; February {feb_mbd:.3f} Mbd; "
        f"gap {gap_mbd:.3f} Mbd; recovery {recovery_pct:.1f}%"
        f"{extra_text}; preliminary Kpler data may revise"
    )
    return NewsItem(
        title=title,
        source="Reuters/Kpler",
        link=source_url,
        published_utc=current.isoformat().replace("+00:00", "Z"),
        published_epoch=current.timestamp(),
        event_kind="regional_export_recovery",
    )


def fetch_mideast_export_snapshot(current: dt.datetime) -> NewsItem:
    errors: list[str] = []
    for url in MIDEAST_EXPORT_SNAPSHOT_URLS:
        try:
            raw = fetch_bytes(url, timeout=25, attempts=2).decode("utf-8", errors="replace")
            return parse_mideast_export_snapshot(raw, current, url)
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}: {exc}")
    raise RuntimeError(" | ".join(errors))


def _historical_direct_loaders(current: dt.datetime) -> tuple[tuple[str, object], ...]:
    """Do not refetch immutable event articles after their evidence window expires.

    They remain discoverable through live news searches when *new* developments occur.
    Prevents old mirror failures from making every hourly run slower/noisier.
    """
    if current.tzinfo is None:
        raise ValueError("시간대 없는 역사적 이벤트 조회 금지")
    observed_now = current.astimezone(UTC)

    def active(observed: dt.datetime) -> bool:
        elapsed = (observed_now - observed).total_seconds()
        return 0 <= elapsed <= HISTORICAL_DIRECT_MAX_HOURS * 3600

    sources: list[tuple[str, object]] = []
    if active(CHINA_REUTERS_FIXED_OBSERVED):
        sources.append(("중국 Reuters 거래 관계자 보도",
                        lambda: fetch_china_reuters_resumption(current)))
    if active(HORMUZ_XINHUA_FIXED_OBSERVED):
        sources.append(("호르무즈 신화통신·타스님 인용 보도",
                        lambda: parse_hormuz_xinhua_review(
                            fetch_bytes(HORMUZ_7DAY_XINHUA_URL,timeout=16,attempts=2)
                            .decode("utf-8","replace"),current)))
    return tuple(sources)


def fetch_news(current: dt.datetime) -> tuple[list[NewsItem], list[str]]:
    max_age_hours = int(os.getenv("IRAN_HORMUZ_MAX_NEWS_AGE_HOURS", "72"))
    items: list[NewsItem] = []
    errors: list[str] = []
    # Preserve the same complete search set, source TTL and output ordering,
    # while bounding wall-clock exposure to slow/blocked Google RSS requests.
    def _one_news_feed(query: str) -> tuple[list[NewsItem], str | None]:
        try:
            parsed = parse_rss(fetch_bytes(google_news_url(query), timeout=4, attempts=1), current, max_age_hours)
            return parsed, None
        except Exception as exc:
            return [], f"Google 뉴스 검색 {query[:65]}: {type(exc).__name__}: {str(exc)[:130]}"
    with ThreadPoolExecutor(max_workers=6) as pool:
        for rows, failure in pool.map(_one_news_feed, NEWS_QUERIES):
            items.extend(rows)
            if failure:
                errors.append(failure)

    # Previously published NABEP equipment milestone; one alert per factual
    # dated event. Do not re-stamp Oct-13 corporate claims as today's production.
    equipment_age=(current.astimezone(UTC)-VENEZUELA_NABEP_EVENT_DATE).total_seconds()
    equipment_sent=VENEZUELA_NABEP_20261013_EVENT_ID in (load_state().get("alerted_events") or {})
    if 0 <= equipment_age <= 14*86400 and not equipment_sent:
        try:
            items.extend(fetch_nabep_equipment_milestone())
        except Exception as exc:
            errors.append(f"베네수엘라 NABEP 장비 구매·현장 도착 교차 검증: {exc}")

    # For the fresh Reuters-reported plan, require its full story plus separately
    # dated government documentation of PDVSA's prior 61 agreements.
    # Do not turn old source publication time into the current execution time.
    plan_elapsed=(current.astimezone(UTC)-VENEZUELA_PLAN_STORY_TIME).total_seconds()
    plan_sent=VENEZUELA_PLAN_EVENT_ID in (load_state().get("alerted_events") or {})
    if 0 <= plan_elapsed <= 72*3600 and not plan_sent:
        try:
            items.append(fetch_venezuela_reuters_plan(current))
        except Exception as exc:
            errors.append(f"베네수엘라 Reuters 본문: {exc}")
        try:
            ministry=fetch_bytes(VENEZUELA_OFFICIAL_61_URL,timeout=8,attempts=1).decode("utf-8","replace")
            items.append(parse_venezuela_government_agreements(ministry,current))
        except Exception as exc:
            errors.append(f"베네수엘라 PDVSA 61건 공식 원문: {type(exc).__name__}: {exc}")

    # Optional first-party sources must never block the existing hourly monitor.
    # All three loaders run concurrently in daemon threads, with a shared wall
    # clock budget. A slow DNS read or anti-bot response cannot cancel Actions.
    extra_official=(
        ("미 에너지부 10월 22일 정유시설 자금지원",DOE_OCT22_REFINERY_URL,
         parse_doe_oct22_refinery_program,DOE_OCT22_REFINERY_EVENT_ID),
        ("EIA 주간 원유·정제품 재고",EIA_STOCKS_URL,parse_eia_weekly_stock_balance,None),
        ("IEA 10월 15일 비축유 집행",IEA_OCT15_URL,parse_iea_oct15_statement,
         "iea_oct15_reserve_execution:2026-10-15-330-100-20plus"),
        ("Delek 부통령 증설 발표",DELEK_TYLER_TRANSCRIPT_URL,parse_delek_tyler_dpa_remarks,
         "delek_tyler_dpa:2026-10-13-announcement"),
    )
    already=load_state().get("alerted_events") or {}
    results={}
    workers=[]
    def optional_worker(description,source_url,parser):
        try:
            page=fetch_bytes(source_url,timeout=7,attempts=1).decode("utf-8",errors="replace")
            results[description]=(parser(page,current),None)
        except NoMaterialStockChange:
            results[description]=(None,None)
        except Exception as exc:
            results[description]=(None,f"{type(exc).__name__}: {exc}")
    for description,source_url,parser,stable_id in extra_official:
        if stable_id and stable_id in already:
            continue
        thread=threading.Thread(
            target=optional_worker,args=(description,source_url,parser),daemon=True)
        thread.start()
        workers.append((description,thread))
    deadline=time.monotonic()+15.0
    for description,thread in workers:
        thread.join(max(0.0,deadline-time.monotonic()))
        if thread.is_alive():
            errors.append(f"{description}: 원천 조회 15초 전체 제한 초과 · 기존 감시 계속")
            continue
        row,error=results.get(description,(None,"응답 결과 없음"))
        if row is not None:
            items.append(row)
        elif error is not None:
            errors.append(f"{description}: {error}")
        else:
            print(f"official_source_no_material_change={description}",flush=True)

    # Only attempt secondary corroboration while the dated IEA action remains
    # unreported and the first-party IEA website is inaccessible.
    iea_event_id = "iea_oct15_reserve_execution:2026-10-15-330-100-20plus"
    if (iea_event_id not in already
        and not any(row.source == IEA_OCT15_SOURCE for row in items)):
        secondaries = {}
        def iea_mirror_worker(source, url):
            try:
                raw = fetch_bytes(url, timeout=7, attempts=1).decode("utf-8", "replace")
                secondaries[url] = (parse_iea_oct15_secondary_report(
                    raw, current, source, url), None)
            except Exception as exc:
                secondaries[url] = (None, f"{type(exc).__name__}: {exc}")
        mirror_threads = []
        for source, url in IEA_OCT15_REPORT_URLS:
            thread = threading.Thread(
                target=iea_mirror_worker, args=(source, url), daemon=True
            )
            thread.start()
            mirror_threads.append((source, url, thread))
        mirror_deadline = time.monotonic() + 11.0
        for source, url, thread in mirror_threads:
            thread.join(max(0.0, mirror_deadline - time.monotonic()))
            if thread.is_alive():
                errors.append(f"IEA 대체 기사 {source}: 11초 제한 초과")
                continue
            row, issue = secondaries.get(url, (None, "기사 응답 결과 없음"))
            if row is not None:
                items.append(row)
            elif issue:
                errors.append(f"IEA 대체 기사 {source}: {issue}")

    try:
        tanker_html = fetch_bytes(TANKERTRACKERS_PUBLIC_TELEGRAM_URL,timeout=12,attempts=1).decode("utf-8",errors="replace")
        items.append(parse_tankertrackers_seven_country_mtd(tanker_html,current))
    except Exception as exc:
        errors.append(f"TankerTrackers 월중 7개국 공식계정: {type(exc).__name__}: {exc}")

    try:
        eia_html = fetch_bytes(EIA_REFINING_WEEKLY_URL, timeout=22, attempts=2).decode("utf-8", errors="replace")
        items.append(parse_eia_weekly_refining_snapshot(eia_html, current))
    except Exception as exc:
        errors.append(f"EIA refinery 3-2-1 official: {type(exc).__name__}: {exc}")

    try:
        items.extend(fetch_aramco_bypass_official_news(current))
    except Exception as exc:
        errors.append(f"사우디 Aramco 공식 RSS: {type(exc).__name__}: {exc}")

    direct_sources=(
        ("사우디 장관 1,000만 배럴·2~3년 목표", lambda: parse_saudi_10m_minister_report(
            fetch_bytes(SAUDI_10M_MINISTER_REPORT_URL,timeout=18,attempts=2).decode("utf-8","replace"),current)),
        ("사우디 신규 우회 송유관 장관 발언", lambda: parse_saudi_bypass_strategy_source(
            fetch_bytes(SAUDI_BYPASS_STRATEGY_URL,timeout=18,attempts=2).decode("utf-8","replace"),current)),
        ("OFAC 러시아 경유 일반허가 제135호", lambda: parse_ofac_russian_diesel_license(
            fetch_bytes(RUSSIA_DIESEL_OFAC_GL135_URL,timeout=18,attempts=2).decode("utf-8","replace"), current)),
        ("허리케인 공식 MMA 중단율", lambda: fetch_mma_isaias_snapshot(current)),
    )
    for desc, loader in (*direct_sources,*_historical_direct_loaders(current)):
        try:
            items.append(loader())
        except Exception as exc:
            errors.append(f"{desc}: {type(exc).__name__}: {exc}")

    try:
        items.extend(fetch_saudi_osp_snapshots(current))
    except Exception as exc:
        errors.append(f"Saudi OSP direct: {type(exc).__name__}: {exc}")

    try:
        eu_html = fetch_bytes(EU_DIESEL_RESERVE_URL).decode("utf-8", errors="replace")
        items.append(parse_eu_diesel_reserve_snapshot(eu_html, current))
    except Exception as exc:
        errors.append(f"Euronews EU diesel reserve direct: {type(exc).__name__}: {exc}")

    try:
        kpler_prewar_html = fetch_bytes(KPLER_PREWAR_EXPORT_URL).decode("utf-8", errors="replace")
        items.append(parse_kpler_prewar_export_snapshot(kpler_prewar_html, current))
    except Exception as exc:
        errors.append(f"Kpler pre-war export direct: {type(exc).__name__}: {exc}")

    try:
        kpler_html = fetch_bytes(KPLER_STS_URL).decode("utf-8", errors="replace")
        items.append(parse_kpler_sts_snapshot(kpler_html, current))
    except Exception as exc:
        errors.append(f"Kpler STS direct: {type(exc).__name__}: {exc}")

    try:
        items.append(fetch_mideast_export_snapshot(current))
    except Exception as exc:
        errors.append(f"Reuters/Kpler regional direct: {type(exc).__name__}: {exc}")

    try:
        items.append(fetch_jpmorgan_product_gap_snapshot(current))
    except Exception as exc:
        errors.append(f"JPMorgan crude/product direct: {type(exc).__name__}: {exc}")

    unique: dict[tuple[str, str, str], NewsItem] = {}
    for item in items:
        key = (normalize_text(item.source), normalize_text(item.title), item.event_kind)
        unique[key] = item
    return sorted(unique.values(), key=lambda item: item.published_epoch, reverse=True), errors


def confirm_events(items: list[NewsItem], minimum_sources: int = 2) -> list[tuple[str, list[NewsItem]]]:
    by_kind: dict[tuple[str,str], list[NewsItem]] = {}
    for item in items:
        if item.event_kind == "venezuela_oil_investment":
            stage=_venezuela_investment_stage(item.title)
            if stage=="unclassified":
                continue
            if stage=="official_agreements_context":
                stage="plan_announced"
        elif item.event_kind == "china_fuel_export_policy":
            stage=_china_fuel_export_stage(item.title)
        elif item.event_kind == "russia_diesel_supply_transition":
            stage=_russian_diesel_supply_stage(item.title)
            if stage == "unclassified":
                continue
        elif item.event_kind == "hormuz_7day_diplomacy":
            stage=_hormuz_7day_stage(item.title)
        elif item.event_kind == "saudi_bypass_investment":
            stage=_saudi_bypass_stage(item.title)
            if stage == "unclassified":
                continue
        else:
            stage="all"
        by_kind.setdefault((item.event_kind,stage),[]).append(item)

    candidates: list[tuple[float, str, list[NewsItem]]] = []
    for (kind,stage), rows in by_kind.items():
        if kind == "us_dpa_refinery_funding_oct22" and not _doe_oct22_first_party(rows):
            continue
        if kind == "venezuela_nabep_equipment" and not _nabep_milestone_evidence(rows):
            continue
        if kind == "venezuela_oil_investment":
            if stage=="plan_announced" and not (
                _venezuela_has_verified_reuters(rows)
                and _venezuela_has_official_61(rows)
            ):
                continue
            if stage!="plan_announced":
                # Independent published corroboration required for follow-up
                # reports; they remain "reported", not physically verified.
                known={normalize_text(r.source) for r in rows}
                if len(known)<2:
                    continue
        if kind == "saudi_bypass_investment" and stage in (
            "target_total_confirmed", "tender_issued",
            "contract_awarded", "construction_started", "commissioned",
        ) and not any(_saudi_bypass_first_party_proof(row) for row in rows):
            continue
        if kind=="china_fuel_export_policy" and stage=="physical_resumed" and not _china_physical_shipment_evidence(rows):
            continue
        if kind=="russia_diesel_supply_transition" and stage=="shipment_verified" and not _russian_physical_shipment_confirmed(rows):
            continue
        if kind=="russia_diesel_supply_transition" and stage=="us_license_issued" and not any(_russian_license_is_official(r) for r in rows):
            continue
        source_rows: dict[str, NewsItem] = {}
        for row in sorted(
            rows,
            key=lambda item: (
                kind == "china_fuel_export_policy" and stage == "planned_resume"
                and _china_resumption_volume([item]) is not None,
                item.published_epoch,
            ),
            reverse=True,
        ):
            publisher=normalize_text(row.source)
            if kind in ("china_fuel_export_policy","hormuz_7day_diplomacy","russia_diesel_supply_transition","venezuela_oil_investment"):
                if ("reuters" in publisher or "reuters" in normalize_text(row.title)
                    or "marketscreener" in publisher or "euronext" in publisher):
                    publisher="reuters"
                elif "anadolu" in publisher or "aa.com.tr" in row.link:
                    publisher="anadolu"
                elif "xinhua" in publisher:
                    publisher="xinhua"
                elif "associated press" in publisher or publisher in ("ap","ap news"):
                    publisher="associated press"
            source_rows.setdefault(publisher, row)
        selected = list(source_rows.values())
        if kind == "venezuela_oil_investment" and stage == "plan_announced":
            # Keep both original, independently scoped records even when newer
            # syndicated Reuters headlines outnumber the 3-slot display limit.
            original = next((r for r in rows if _venezuela_has_verified_reuters([r])), None)
            government = next((r for r in rows if _venezuela_has_official_61([r])), None)
            if original is None or government is None:
                continue
            selected = [original, government] + [
                r for r in selected if r != original and r != government
            ][:1]

        has_primary_data = kind in ("oil_flow_recovery", "sts_reroute_expansion") and any(
            any(alias in normalize_text(row.source) for alias in DATA_PROVIDER_ALIASES)
            for row in selected
        )
        regional_primary = kind in (
            "regional_export_recovery",
            "india_gulf_import_recovery",
            "ex_iran_crude_prewar_recovery",
        ) and any(
            "kpler" in normalize_text(row.source)
            for row in selected
        )
        tanker_primary = kind == "tankertrackers_7country_crude_mtd" and (
            _extract_tankertrackers_7country_metrics(selected) is not None
        )
        if kind == "tankertrackers_7country_crude_mtd" and not tanker_primary:
            continue
        broker_snapshot = kind == "crude_product_divergence" and any(
            "jpmorgan via bloomberg" in normalize_text(row.source)
            for row in selected
        )
        eu_primary_interview = kind == "eu_diesel_reserve_policy" and any(
            "euronews" in normalize_text(row.source)
            for row in selected
        )
        saudi_minister_direct = (
            kind == "saudi_bypass_investment"
            and stage == "strategy_announced"
            and any(row.source == "Argaam" and row.link == SAUDI_BYPASS_STRATEGY_URL
                    for row in selected)
        )
        saudi_minister_report = kind=="saudi_bypass_investment" and stage=="minister_target_reported" and any(
            row.source=="Argaam" and row.link==SAUDI_10M_MINISTER_REPORT_URL for row in selected
        )
        saudi_official_advanced = (
            kind == "saudi_bypass_investment"
            and stage in ("target_total_confirmed", "tender_issued", "contract_awarded",
                          "construction_started", "commissioned")
            and any(_saudi_bypass_first_party_proof(row) for row in selected)
        )
        pipeline_cross_checked = kind == "east_west_pipeline_recovery" and len(selected) >= minimum_sources
        osp_cross_checked = kind == "saudi_asia_osp_change" and len(selected) >= minimum_sources
        china_report=kind=="china_fuel_export_policy" and stage=="planned_resume" and any(
            ("reuters" in normalize_text(row.source) or row.link==CHINA_REUTERS_20261009_URL)
            and "four trade" in normalize_text(row.title) for row in selected
        )
        hormuz_primary=kind=="hormuz_7day_diplomacy" and stage=="reviewing_us_views" and any(
            row.source=="Xinhua" and row.link==HORMUZ_7DAY_XINHUA_URL
            for row in selected
        )
        mma_primary=kind=="us_gulf_isaias_shutin" and _extract_mma_isaias_data(selected) is not None
        russian_ofac_primary=kind=="russia_diesel_supply_transition" and stage=="us_license_issued" and any(
            _russian_license_is_official(row) for row in selected
        )
        new_official_primary=any(
            kind == k and row.source == source and row.link == url
            for row in selected
            for k,source,url in (
                ("eia_weekly_stock_balance",EIA_STOCKS_SOURCE,EIA_STOCKS_URL),
                ("iea_oct15_reserve_execution",IEA_OCT15_SOURCE,IEA_OCT15_URL),
                ("delek_tyler_dpa",DELEK_VANCE_SOURCE,DELEK_TYLER_TRANSCRIPT_URL),
            )
        )
        iea_secondary_cross_checked = (
            kind == "iea_oct15_reserve_execution"
            and _iea_reprints_cross_checked(selected)
        )
        if kind == "iea_oct15_reserve_execution" and not (
            new_official_primary or iea_secondary_cross_checked
        ):
            # Two arbitrary article names must never be treated as confirmation.
            continue
        doe_primary = kind == "us_dpa_refinery_funding_oct22" and _doe_oct22_first_party(selected)
        eia_primary = kind == "eia_refining_crack_watch" and any(
            row.source == EIA_REFINING_SOURCE
            and row.link == EIA_REFINING_WEEKLY_URL
            and _extract_eia_refining_metrics([row]) is not None
            for row in selected
        )
        pipeline_bloomberg_material = kind == "east_west_pipeline_recovery" and any(
            "bloomberg" in normalize_text(row.source)
            and ("80% capacity" in normalize_text(row.title) or "6 million" in normalize_text(row.title))
            for row in selected
        )

        if len(selected) >= minimum_sources or has_primary_data or regional_primary or tanker_primary or broker_snapshot or eu_primary_interview or pipeline_cross_checked or pipeline_bloomberg_material or osp_cross_checked or eia_primary or doe_primary or china_report or hormuz_primary or mma_primary or russian_ofac_primary or saudi_minister_direct or saudi_minister_report or saudi_official_advanced or new_official_primary or iea_secondary_cross_checked:
            candidates.append((max(row.published_epoch for row in selected), kind, selected))

    candidates.sort(key=lambda value: value[0], reverse=True)
    return [
        (kind, selected[:3] if kind == "venezuela_oil_investment"
              else sorted(selected, key=lambda item: item.published_epoch, reverse=True)[:3])
        for _, kind, selected in candidates
    ]


def confirm_event(items: list[NewsItem], minimum_sources: int = 2) -> tuple[str, list[NewsItem]] | None:
    events = confirm_events(items, minimum_sources)
    return events[0] if events else None


def last_finite_point(timestamps: list, closes: list) -> tuple[float, float] | None:
    for timestamp, close in reversed(list(zip(timestamps, closes))):
        ts_value = finite_number(timestamp)
        close_value = finite_number(close)
        if ts_value is not None and close_value is not None:
            return ts_value, close_value
    return None


def parse_yahoo_payload(payload: dict, spec: SymbolSpec) -> Quote:
    chart = payload.get("chart") or {}
    results = chart.get("result") or []
    if not results:
        error = chart.get("error") or {}
        raise RuntimeError(f"{spec.symbol} 데이터 없음: {error.get('description', 'unknown')}")
    result = results[0]
    meta = result.get("meta") or {}
    timestamps = result.get("timestamp") or []
    quote_rows = (result.get("indicators") or {}).get("quote") or []
    closes = quote_rows[0].get("close", []) if quote_rows else []
    last_point = last_finite_point(timestamps, closes)

    price = finite_number(meta.get("regularMarketPrice"))
    if price is None and last_point:
        price = last_point[1]
    previous_close = (
        finite_number(meta.get("regularMarketPreviousClose"))
        or finite_number(meta.get("previousClose"))
    )
    timestamp = finite_number(meta.get("regularMarketTime"))
    if timestamp is None and last_point:
        timestamp = last_point[0]
    if price is None or previous_close is None or previous_close == 0 or timestamp is None:
        raise RuntimeError(f"{spec.symbol} 핵심 값 누락")

    observed = dt.datetime.fromtimestamp(timestamp, tz=UTC)
    change = price - previous_close
    return Quote(
        symbol=spec.symbol,
        label=spec.label,
        unit=spec.unit,
        price=price,
        previous_close=previous_close,
        change=change,
        change_pct=(change / previous_close) * 100,
        timestamp_utc=observed.isoformat().replace("+00:00", "Z"),
        timestamp_epoch=timestamp,
    )


def fetch_quote(spec: SymbolSpec) -> Quote:
    params = urllib.parse.urlencode(
        {
            "interval": os.getenv("IRAN_HORMUZ_YAHOO_INTERVAL", "5m"),
            "range": os.getenv("IRAN_HORMUZ_YAHOO_RANGE", "5d"),
            "includePrePost": "true",
            "events": "div,splits",
        }
    )
    parsed: list[Quote] = []
    errors: list[str] = []
    for base in YAHOO_BASES:
        url = f"{base}/{urllib.parse.quote(spec.symbol, safe='')}?{params}"
        try:
            parsed.append(parse_yahoo_payload(fetch_json(url), spec))
        except Exception as exc:
            errors.append(str(exc))

    if len(parsed) != 2:
        raise RuntimeError(
            f"{spec.symbol} 2개 Yahoo 엔드포인트 교차검증 실패: {' | '.join(errors)}"
        )

    first, second = parsed
    price_gap = abs(first.price - second.price) / max(abs(first.price), abs(second.price), 1e-9)
    prev_gap = abs(first.previous_close - second.previous_close) / max(
        abs(first.previous_close), abs(second.previous_close), 1e-9
    )
    time_gap = abs(first.timestamp_epoch - second.timestamp_epoch)
    if price_gap > 0.002 or prev_gap > 0.002 or time_gap > 300:
        raise RuntimeError(
            f"{spec.symbol} Yahoo 불일치 "
            f"price={price_gap:.3%} prev={prev_gap:.3%} time={time_gap:.0f}s"
        )
    return first


def age_minutes(quote: Quote, current: dt.datetime) -> float:
    return max(0.0, (current.timestamp() - quote.timestamp_epoch) / 60.0)


def quote_is_fresh(quote: Quote, current: dt.datetime, max_age_minutes: int) -> bool:
    return age_minutes(quote, current) <= max_age_minutes


def market_confirms(us2y: Quote, dxy: Quote) -> bool:
    return us2y.price < us2y.previous_close and dxy.price < dxy.previous_close



# 기존 이란·호르무즈 경로를 사용하는 유가-미국채 교차 신호.
# 변경 전(2026-10-26) 관측치는 신규 알림으로 재발송하지 않는다.
OIL_RATE_START_DAY = dt.date(2026, 10, 26)
OIL_RATE_TREASURY_URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView"


def parse_treasury_ten_year_rows(raw_html: str) -> dict[dt.date, float]:
    parsed: dict[dt.date, float] = {}
    column = None
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr\s*>", raw_html, re.I | re.S):
        cells = [
            re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", cell))).strip()
            for cell in re.findall(r"<(?:td|th)\b[^>]*>(.*?)</(?:td|th)\s*>", tr, re.I | re.S)
        ]
        if not cells:
            continue
        names = [re.sub(r"[\s.]+", "", x).lower() for x in cells]
        if "date" in names and "10yr" in names:
            column = names.index("10yr")
        elif column is not None and len(cells) > column and re.fullmatch(r"\d{2}/\d{2}/\d{4}", cells[0]):
            date = dt.datetime.strptime(cells[0], "%m/%d/%Y").date()
            value = finite_number(cells[column])
            if value is None or not 0 < value < 15:
                continue
            if date in parsed and abs(parsed[date] - value) > 0.001:
                raise RuntimeError("동일 기준일 미국 10년물 금리 원문 충돌")
            parsed[date] = value
    if not parsed:
        raise RuntimeError("미국 재무부 공식 10년물 표 해석 실패")
    return parsed


def parse_treasury_xml_rows(raw: bytes) -> dict[dt.date, float]:
    import xml.etree.ElementTree as ET
    root=ET.fromstring(raw)
    local=lambda tag: tag.rsplit("}",1)[-1].upper()
    rows={}
    for e in root.iter():
        if local(e.tag)!="PROPERTIES": continue
        fields={local(c.tag):(c.text or "").strip() for c in e}
        if not fields.get("NEW_DATE") or not fields.get("BC_10YEAR"): continue
        day=dt.date.fromisoformat(fields["NEW_DATE"][:10])
        val=finite_number(fields["BC_10YEAR"])
        if val is None or not 0<val<15: continue
        if day in rows and abs(rows[day]-val)>.001: raise RuntimeError("Treasury XML conflicting row")
        rows[day]=val
    if not rows: raise RuntimeError("Treasury XML 10년물 원문 해석 실패")
    return rows


def fetch_us_treasury_ten_year_pair(current: dt.datetime) -> dict:
    today = current.astimezone(ZoneInfo("America/New_York")).date()
    def monthly(year: int, month: int) -> dict:
        url = (f"{OIL_RATE_TREASURY_URL}?type=daily_treasury_yield_curve"
               f"&field_tdr_date_value={year}{month:02d}")
        try:
            rows=parse_treasury_ten_year_rows(fetch_bytes(url,timeout=8,attempts=1).decode("utf-8",errors="replace"))
            rows={k:v for k,v in rows.items() if (k.year,k.month)==(year,month)}
            if rows: return rows
        except (RuntimeError,ValueError,OSError): pass
        try:
            xml_url=("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
                     f"?data=daily_treasury_yield_curve&field_tdr_date_value_month={year}{month:02d}")
            rows=parse_treasury_xml_rows(fetch_bytes(xml_url,timeout=8,attempts=1))
            rows={k:v for k,v in rows.items() if (k.year,k.month)==(year,month)}
            if rows:
                print("oil_treasury_official_xml_fallback=ok",flush=True)
                return rows
        except Exception as exc:
            print("oil_treasury_official_xml_fallback="+type(exc).__name__,flush=True)
        annual=f"{OIL_RATE_TREASURY_URL}?type=daily_treasury_yield_curve&field_tdr_date_value={year}"
        rows=parse_treasury_ten_year_rows(fetch_bytes(annual,timeout=8,attempts=1).decode("utf-8",errors="replace"))
        rows={k:v for k,v in rows.items() if (k.year,k.month)==(year,month)}
        if not rows: raise RuntimeError("Treasury official month missing")
        print("oil_treasury_official_annual_fallback=ok",flush=True)
        return rows
    values = monthly(today.year, today.month)
    if today.day <= 5:
        last_month = today.replace(day=1) - dt.timedelta(days=1)
        try:
            values.update(monthly(last_month.year, last_month.month))
        except (RuntimeError, ValueError, OSError):
            pass
    ordered = sorted(x for x in values if x <= today)
    if len(ordered) < 2:
        raise RuntimeError("미국 10년물 금리 직전 거래일 불명")
    day, prev = ordered[-1], ordered[-2]
    return {"date": day.isoformat(), "prev_date": prev.isoformat(),
            "yield": values[day], "prev_yield": values[prev]}


def parse_daily_brent_yahoo(payload: dict, target_date: str | None = None) -> dict:
    result = (payload.get("chart", {}).get("result") or [None])[0]
    if result is None:
        raise RuntimeError("Brent 선물 종가 자료 없음")
    tzname = (result.get("meta") or {}).get("exchangeTimezoneName") or "UTC"
    try:
        tz = ZoneInfo(tzname)
    except (KeyError, ValueError) as exc:
        raise RuntimeError("Brent 선물 거래소 시간대 불명") from exc
    stamps = result.get("timestamp") or []
    q = (result.get("indicators") or {}).get("quote") or []
    closes = q[0].get("close") or [] if q else []
    values: dict[dt.date, float] = {}
    for stamp, close in zip(stamps, closes):
        t, p = finite_number(stamp), finite_number(close)
        if t is not None and p is not None and 25 < p < 250:
            date = dt.datetime.fromtimestamp(t, tz=UTC).astimezone(tz).date()
            values[date] = p
    # ICE may already publish a partial candle for the following trading day.
    # Select the oil session matching the latest *published Treasury* date.
    if target_date is not None:
        limit = dt.date.fromisoformat(target_date)
        days = sorted(x for x in values if x <= limit)
    else:
        days = sorted(values)
    if len(days) < 2:
        raise RuntimeError("Brent 종가 비교 거래일 부족")
    day, prev = days[-1], days[-2]
    return {"date": day.isoformat(), "prev_date": prev.isoformat(),
            "price": values[day], "prev_price": values[prev]}


def fetch_brent_daily_verified(target_date: str | None = None) -> dict:
    params = urllib.parse.urlencode({"interval": "1d", "range": "10d", "includePrePost": "false"})
    values = []
    for host in YAHOO_BASES:
        endpoint = f"{host}/BZ%3DF?{params}"
        payload = json.loads(fetch_bytes(endpoint, timeout=8, attempts=1).decode("utf-8"))
        values.append(parse_daily_brent_yahoo(payload, target_date=target_date))
    a, b = values
    if a["date"] != b["date"] or a["prev_date"] != b["prev_date"]:
        raise RuntimeError("Brent 동일 제공자 두 조회경로 거래일 불일치")
    for key in ("price", "prev_price"):
        if abs(a[key] / b[key] - 1) > 0.002:
            raise RuntimeError("Brent 두 조회경로 종가 불일치")
    return a


def detect_oil_treasury_risk_signal(brent: dict, treasury: dict, state: dict,
                                    current: dt.datetime) -> dict | None:
    if brent["date"] != treasury["date"] or brent["prev_date"] != treasury["prev_date"]:
        return None  # 날짜가 다른 금리·유가를 묶지 않는다.
    observation = dt.date.fromisoformat(brent["date"])
    ny = current.astimezone(ZoneInfo("America/New_York"))
    if observation < OIL_RATE_START_DAY or not 0 <= (ny.date() - observation).days <= 2:
        return None
    if observation == ny.date() and ny.hour < 17:
        return None  # 장중 잠정 일봉을 종가로 오인하지 않음.
    price, prev = float(brent["price"]), float(brent["prev_price"])
    y10, prior_y10 = float(treasury["yield"]), float(treasury["prev_yield"])
    if not (25 < price < 250 and 25 < prev < 250 and 0 < y10 < 15 and 0 < prior_y10 < 15):
        return None
    oil_pct, yield_bp = (price / prev - 1) * 100, (y10 - prior_y10) * 100
    regime = None
    if oil_pct >= 2.0 and yield_bp <= -10.0:
        regime = "안전자산선호"
    elif price >= 100.0 and yield_bp >= 10.0:
        for key, raw in (state.get("alerted_events") or {}).items():
            if not (str(key).startswith("oil_treasury_regime:") and str(key).endswith(":안전자산선호")):
                continue
            stamp = _parse_kst_timestamp(raw)
            if stamp is not None and 0 <= (current.astimezone(KST) - stamp).total_seconds() <= 14 * 86400:
                regime = "금리반등"
                break
    if regime is None:
        return None
    return {"regime": regime, "date": observation.isoformat(),
            "event_id": f"oil_treasury_regime:{observation.isoformat()}:{regime}",
            "brent_usd": price, "brent_pct": oil_pct,
            "us10y_pct": y10, "us10y_bp": yield_bp}


def oil_treasury_risk_alert_text(signal: dict, current: dt.datetime,
                                 fx: Quote | None) -> str:
    if signal["regime"] == "안전자산선호":
        diagnosis = "유가 상승에도 미국 국채금리가 하락했습니다. 에너지 물가 우려보다 안전자산 매수세가 강했을 가능성이 있습니다."
        reverse = "프랑스 재정불안·AI 주식 급락이 진정된 뒤 국채금리가 반등하는지 확인합니다."
    else:
        diagnosis = "최근 확인된 유가 상승·금리 하락 신호 이후 미국 국채금리가 반등했습니다."
        reverse = "안전자산 매수세 되돌림과 에너지 물가 우려 재확대를 구분해야 합니다."
    krw = (f" · 원화 약 {round(signal['brent_usd'] * fx.price):,}원/배럴"
           if fx is not None else " · 원화 환산 최신값 확인 불가")
    return "\n".join([
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"), "",
        "[현재 숫자]",
        f"미국 거래일         {signal['date']}",
        f"ICE Brent 추종 선물  {signal['brent_usd']:.2f}달러/배럴{krw} · 전일 {signal['brent_pct']:+.2f}%",
        f"미국 10년물 공식금리 {signal['us10y_pct']:.3f}% · 전일 {signal['us10y_bp']:+.1f}bp",
        "", "[핵심]", diagnosis, reverse,
        "유가·금리의 동시 움직임은 확인 사실이지만 구체적인 매수 주체와 프랑스·AI 영향은 별도 확인이 필요합니다.",
        "", "[다음 확인]",
        "프랑스 10년물과 독일 10년물 금리차, 미 국채 2년물·실질금리·기대인플레이션",
        "AI 관련주와 나스닥, 선박 공격·중동 실제 원유 수출·정제품 수출·운임·보험",
        "", "[주의]",
        "Brent 선물가격은 실물 현물거래 가격과 다릅니다.",
        "배럴당 27달러 위험 프리미엄은 산정 주체·방식이 검증되지 않아 확정값으로 사용하지 않습니다.",
        "", "[근거]",
        f"미 재무부: {OIL_RATE_TREASURY_URL}",
        "Yahoo Finance BZ=F 일봉(동일 제공자 두 조회경로 대조)",
    ]).strip() + "\n"


def enhance_physical_oil_alert(kind: str, body: str, oil: Quote | None) -> str:
    physical = ("oil_flow_recovery", "ex_iran_crude_prewar_recovery",
                "regional_export_recovery", "crude_product_divergence",
                "tankertrackers_7country_crude_mtd")
    if kind not in physical or oil is None or oil.symbol != "BZ=F":
        return body
    if oil.price < 100.0 or oil.change_pct < 2.0:
        return body
    return body.rstrip() + "\n\n" + "\n".join([
        "[원유 물량·가격 괴리]",
        f"Brent 선물 {oil.price:.2f}달러/배럴 · 전일 {oil.change_pct:+.2f}%",
        "원유 수출 회복과 가격 상승의 병존을 확인하되 물량 기준일과 시장가격 기준일은 별도로 표시합니다.",
        "정제품 부족·유조선 공격·우회 운임·보험료가 남아 있어 원유 수출 회복만으로 정상화로 판단하지 않습니다.",
        "미래 공급 차질을 예상한 선제 구매는 가능성이지 확인된 실제 주문량은 아닙니다.",
        "배럴당 27달러 위험 프리미엄은 출처·산식 미확인으로 확정 가격에서 제외합니다.",
    ]) + "\n"


def maybe_create_oil_treasury_signal(current: dt.datetime, state: dict) -> bool:
    if current.astimezone(ZoneInfo("America/New_York")).date() < OIL_RATE_START_DAY:
        return False
    try:
        t = fetch_us_treasury_ten_year_pair(current)
        b = fetch_brent_daily_verified(t["date"])
        signal = detect_oil_treasury_risk_signal(b, t, state, current)
    except (RuntimeError, ValueError, KeyError, TypeError, OSError, json.JSONDecodeError) as exc:
        print(f"oil_treasury_source_diagnostic={type(exc).__name__}: {str(exc)[:240]}", flush=True)
        return False  # 신규 시장 신호 수집 실패가 기존 원유 감시를 막지 않음.
    if signal is None or event_recently_alerted(state, signal["event_id"], current):
        return False
    fx = None
    try:
        q = fetch_quote(SYMBOLS["usdkrw"])
        if quote_is_fresh(q, current, 240):
            fx = q
    except Exception as exc:
        print(f"oil_treasury_fx_diagnostic={type(exc).__name__}", flush=True)
    title = ("유가 상승·미 국채금리 하락 동시 감지"
             if signal["regime"] == "안전자산선호"
             else "유가 고공행진 중 미 국채금리 반등 감지")
    market = {"brent_usd": b["price"], "brent_date": b["date"],
              "us10y_pct": t["yield"], "us10y_date": t["date"],
              "usdkrw": asdict(fx) if fx else None}
    alert = {"event_kind": "oil_treasury_regime", "event_id": signal["event_id"],
             "created_at_kst": current.astimezone(KST).isoformat(timespec="seconds"),
             "signal": signal, "market": market}
    pending = build_pending_state(state, signal["event_id"],
                                  "oil_treasury_regime", current, market)
    TITLE_PATH.write_text(title + "\n", encoding="utf-8")
    BODY_PATH.write_text(oil_treasury_risk_alert_text(signal, current, fx), encoding="utf-8")
    ALERT_JSON_PATH.write_text(json.dumps(alert, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    PENDING_STATE_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_summary(["# 이란·호르무즈 시장 전환 감시",
                   f"새 시장 신호: {signal['regime']}",
                   f"두 공식/시장 지표 비교 거래일: {signal['date']}",
                   "결과: Telegram 실제 전송 조건 충족"])
    return True

def load_state(path: pathlib.Path = STATE_PATH) -> dict:
    if not path.exists():
        return {"last_alert_at_kst": None, "last_event_kind": None, "last_event_id": None}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {"last_alert_at_kst": None, "last_event_kind": None, "last_event_id": None}


def event_id(kind: str, rows: list[NewsItem]) -> str:
    combined = " ".join(normalize_text(row.title) for row in rows)
    if kind == "venezuela_nabep_equipment":
        if not _nabep_milestone_evidence(rows):
            raise ValueError("NABEP 장비 도착 원문·전문매체 동시 검증 필수")
        return VENEZUELA_NABEP_20261013_EVENT_ID
    if kind == "venezuela_oil_investment":
        stages = {_venezuela_investment_stage(row.title) for row in rows}
        stages.discard("official_agreements_context")
        stages.discard("unclassified")
        if len(stages) != 1:
            raise ValueError("베네수엘라 투자: 계획·이행단계 뉴스 혼합 또는 단계 불명확")
        stage = next(iter(stages))
        if stage == "plan_announced":
            if not (_venezuela_has_verified_reuters(rows) and _venezuela_has_official_61(rows)):
                raise ValueError("760억 달러 Reuters 본문과 61건 정부 원문 모두 필요")
            return VENEZUELA_PLAN_EVENT_ID
        # Later credible reports are not automatically called funded/operational.
        published = dt.datetime.fromtimestamp(max(row.published_epoch for row in rows),tz=UTC).strftime("%Y-%m")
        basis = f"{kind}|{stage}|{published}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "us_dpa_refinery_funding_oct22":
        if not _doe_oct22_first_party(rows):
            raise ValueError("DOE 원문 검증 없는 정책자금 사건 거부")
        return DOE_OCT22_REFINERY_EVENT_ID

    if kind in ("eia_weekly_stock_balance","iea_oct15_reserve_execution","delek_tyler_dpa"):
        approved = {
            "eia_weekly_stock_balance": (EIA_STOCKS_SOURCE,EIA_STOCKS_URL),
            "iea_oct15_reserve_execution": (IEA_OCT15_SOURCE,IEA_OCT15_URL),
            "delek_tyler_dpa": (DELEK_VANCE_SOURCE,DELEK_TYLER_TRANSCRIPT_URL),
        }
        source, url = approved[kind]
        direct_verified = any(r.source==source and r.link==url for r in rows)
        if not direct_verified:
            if kind != "iea_oct15_reserve_execution" or not _iea_reprints_cross_checked(rows):
                raise ValueError("공식 직접조회 또는 독립 보도 2곳 확인 없는 사건 ID 생성 거부")
        if kind=="eia_weekly_stock_balance":
            m=_eia_stock_metrics(rows)
            if not m: raise ValueError("주간 원자료 누락")
            return f"{kind}:{m['week']}"
        return (f"{kind}:2026-10-15-330-100-20plus" if kind=="iea_oct15_reserve_execution"
                else f"{kind}:2026-10-13-announcement")

    if kind == "saudi_bypass_investment":
        stages = {_saudi_bypass_stage(row.title) for row in rows}
        stages.discard("unclassified")
        if len(stages) != 1:
            raise ValueError("신규 송유관 투자 단계가 섞이거나 불명확함")
        stage = next(iter(stages))
        if stage in ("contract_awarded", "construction_started", "commissioned", "target_total_confirmed"):
            if not any(_saudi_bypass_first_party_proof(row) for row in rows):
                raise ValueError("계약·착공·용량 확정은 사우디 공식 원문 없이는 불가")
        if stage == "target_total_confirmed":
            totals = {_saudi_total_pipeline_target_mbd(row.title) for row in rows}
            totals.discard(None)
            if len(totals) != 1:
                raise ValueError("신규 송유관의 총용량과 순증설 구분 불명확")
            basis = f"{kind}|{stage}|total_{next(iter(totals)):.1f}"
        else:
            basis = f"{kind}|{stage}|Saudi_2026"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "tankertrackers_7country_crude_mtd":
        metrics = _extract_tankertrackers_7country_metrics(rows)
        if metrics is None:
            raise ValueError("TankerTrackers 7개국 월중 수출 원문 직접 검증 불가")
        latest = float(metrics["latest_mbd"])
        feb = float(metrics["feb_mbd"])
        bucket = math.floor(latest / 0.5)
        pct_bucket = math.floor((latest / feb * 100.0) / 5.0)
        basis = (
            f"{kind}|2026-{int(metrics['month']):02d}|scope_iran_iraq_kuwait_qatar_saudi_uae_oman|"
            f"volume_{bucket}|vs_feb_{pct_bucket}"
        )
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "eia_refining_crack_watch":
        metrics = _extract_eia_refining_metrics(rows)
        if not metrics:
            raise ValueError("EIA 정제마진 수치가 없어 중복키를 만들 수 없습니다")
        obs = str(metrics["week"])
        latest = float(metrics["latest"])
        previous = float(metrics["previous"])
        # Same observation and same material $5/bbl band -> same alert even if a feed is republished.
        bucket = math.floor(latest / 5.0)
        direction = "up" if latest > previous else "down" if latest < previous else "flat"
        basis = f"{kind}|week_{obs}|bucket_{bucket}|{direction}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "russia_diesel_supply_transition":
        stages = {_russian_diesel_supply_stage(row.title) for row in rows}
        stages.discard("unclassified")
        if len(stages) != 1:
            raise ValueError("러시아 경유 단계 혼재: 별도 사건으로 나눠야 합니다")
        stage = next(iter(stages))
        if stage == "us_license_issued" and not any(_russian_license_is_official(row) for row in rows):
            raise ValueError("OFAC 공식 확인 없이 제재 허가 사건 식별 불가")
        if stage == "shipment_verified":
            fp = _russian_shipment_fingerprint(rows)
            if fp is None:
                raise ValueError("기준일·물량·복수 출처 검증 없이 실물 사건 생성 불가")
            basis = f"{kind}|physical_{fp[0]}|IMO_{fp[2]}|qty50k_{fp[1]}"
        else:
            basis = f"{kind}|2026-10-09|{stage}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "us_diesel_export_policy":
        stage = _diesel_policy_stage(combined)
        basis = f"{kind}|{stage}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "g7_reserve_release_agreement":
        stage = _g7_reserve_stage(combined)
        basis = f"{kind}|{stage}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "eu_diesel_reserve_policy":
        stage = _eu_diesel_reserve_stage(combined)
        basis = f"{kind}|{stage}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "china_fuel_export_policy":
        stage = _china_fuel_export_stage(rows)
        period = _china_policy_period(rows)
        if stage == "planned_resume":
            # A news reprint or revised permit quantity does not change physical stage.
            basis = f"{kind}|{period}|{stage}"
        else:
            basis = f"{kind}|{period}|{stage}|quantity_na"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "hormuz_7day_diplomacy":
        stage = _hormuz_7day_stage(rows)
        basis = f"{kind}|2026-10|{stage}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "us_gulf_isaias_shutin":
        m = _extract_mma_isaias_data(rows)
        if m is None:
            raise ValueError("MMA 검증 숫자 없이 사건 식별 불가")
        band = int(float(m["oil_pct"]) // 5) * 5
        basis = f"{kind}|{m['date']}|pct_{band}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "saudi_asia_osp_change":
        metrics = _extract_saudi_osp_metrics(rows)
        month = str(metrics.get("delivery_month") or "unknown")
        light = float(metrics.get("asia_light") or 0.0)
        light_delta = float(metrics.get("asia_light_delta") or 0.0)
        medium = float(metrics.get("asia_medium") or 0.0)
        heavy = float(metrics.get("asia_heavy") or 0.0)
        basis = (
            f"{kind}|{month}|light_{light:.2f}|delta_{light_delta:.2f}|"
            f"medium_{medium:.2f}|heavy_{heavy:.2f}"
        )
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "ex_iran_crude_prewar_recovery":
        metrics = _extract_ex_iran_prewar_metrics(rows)
        crude = float(metrics.get("current_mbd") or 0.0)
        bypass = float(metrics.get("bypass_pct") or 0.0)
        hormuz = float(metrics.get("hormuz_mbd") or 0.0)
        sts = float(metrics.get("sts_pct") or 0.0)
        crude_band = round(crude * 2.0) / 2.0 if crude else 0.0
        bypass_band = int(bypass // 5 * 5) if bypass else 0
        hormuz_band = round(hormuz * 2.0) / 2.0 if hormuz else 0.0
        sts_band = int(sts // 10 * 10) if sts else 0
        basis = (
            f"{kind}|crude_{crude_band:.1f}|bypass_{bypass_band}|"
            f"hormuz_{hormuz_band:.1f}|sts_{sts_band}"
        )
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "crude_product_divergence":
        metrics = _extract_crude_product_gap_metrics(rows)
        crude_pct = float(metrics.get("crude_pct") or 0.0)
        product_pct = float(metrics.get("product_pct") or 0.0)
        crude_band = int(crude_pct // 5 * 5) if crude_pct else 0
        product_band = int(product_pct // 5 * 5) if product_pct else 0
        basis = f"{kind}|crude_{crude_band}|products_{product_band}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "regional_export_recovery":
        values = [
            float(value)
            for value in re.findall(
                r"\b([0-9]+(?:\.[0-9]+)?)\s*(?:million\s+(?:barrels\s+per\s+day|bpd)|mbd)\b",
                combined,
                flags=re.I,
            )
        ]
        max_value = max(values) if values else 0.0
        volume_band = round(max_value * 4.0) / 4.0 if max_value > 0 else 0.0
        prewar = "prewar80" if (
            "80% of prewar" in combined or "80% of pre-war" in combined or "80% 회복" in combined
        ) else "no80"
        basis = f"{kind}|mbd_{volume_band:.2f}|{prewar}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "india_gulf_import_recovery":
        values = [
            float(value)
            for value in re.findall(
                r"\b([0-9]+(?:\.[0-9]+)?)\s*(?:mb/d|mbd|million\s+bpd|million\s+barrels\s+per\s+day)\b",
                combined,
                flags=re.I,
            )
        ]
        max_value = max(values) if values else 0.0
        volume_band = int(max_value * 4) / 4.0 if max_value > 0 else 0.0
        basis = f"{kind}|mbd_{volume_band:.2f}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind == "east_west_pipeline_recovery":
        exports_resumed = any(
            phrase in combined
            for phrase in (
                "resumes oil exports", "resume oil exports", "starts exports after repairs",
                "starts exports", "export shipments resume", "shipments have now resumed",
                "overseas shipments have now resumed", "crude loadings resume",
                "loadings resume", "yanbu exports resume", "수출 재개", "선적 재개",
            )
        )
        rates = [
            float(value)
            for value in re.findall(
                r"\b([0-9]+(?:\.[0-9]+)?)\s*(?:million\s+(?:barrels\s+per\s+day|bpd)|mbd)\b",
                combined,
                flags=re.I,
            )
        ]
        pct_values = [
            float(value)
            for value in re.findall(r"\b([0-9]+(?:\.[0-9]+)?)\s*%\s*(?:of\s+)?capacity\b", combined, flags=re.I)
        ]
        rate = max(rates) if rates else 0.0
        pct = max(pct_values) if pct_values else 0.0
        if pct >= 95.0:
            band = "capacity_95"
        elif pct >= 90.0:
            band = "capacity_90"
        elif pct >= 80.0:
            band = "capacity_80"
        elif rate >= 5.5:
            band = "5_5plus"
        elif rate >= 5.0:
            band = "5_0"
        elif rate >= 4.0:
            band = "4plus"
        elif exports_resumed:
            band = "export_resume"
        elif rate >= 3.5:
            band = "3_5"
        elif rate >= 3.0:
            band = "3_0"
        else:
            band = "restart"
        yanbu = "yanbu" if "yanbu" in combined else "no_yanbu"
        basis = f"{kind}|{band}|{yanbu}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    if kind in ("oil_flow_recovery", "sts_reroute_expansion"):
        markers = []
        marker_terms = (
            ("saudi_export_ramp", ("saudi", "aramco", "ras tanura")),
            ("hormuz_flow_high", ("hormuz", "six-month high", "record oil")),
            ("sts_record", ("ship-to-ship", "ship to ship", "sts", "gulf of oman")),
            ("sohar_reroute", ("sohar", "oman")),
            ("yanbu_restart", ("yanbu", "east-west pipeline", "east west pipeline")),
            ("vlcc_bottleneck", ("vlcc", "bottleneck", "capacity")),
        )

        def marker_match(term: str) -> bool:
            if term.isalnum() and len(term) <= 4:
                return re.search(rf"\b{re.escape(term)}\b", combined) is not None
            return term in combined

        for name, terms in marker_terms:
            if any(marker_match(term) for term in terms):
                markers.append(name)

        volumes = [
            float(value)
            for value in re.findall(r"\b([0-9]+(?:\.[0-9]+)?)\s*mbd\b", combined, flags=re.I)
        ]
        if volumes:
            max_volume = max(volumes)
            markers.append(
                f"sts_mbd_{int(max_volume)}" if kind == "sts_reroute_expansion"
                else f"flow_mbd_{int(max_volume)}"
            )
        if not markers:
            markers = [kind]
        basis = f"{kind}|{'|'.join(sorted(set(markers)))}"
        return f"{kind}:{hashlib.sha256(basis.encode('utf-8')).hexdigest()[:16]}"

    day = dt.datetime.fromtimestamp(
        max(row.published_epoch for row in rows), tz=UTC
    ).astimezone(KST).date().isoformat()
    sources = ",".join(sorted(normalize_text(row.source) for row in rows))
    digest = hashlib.sha256(f"{kind}|{day}|{sources}".encode("utf-8")).hexdigest()[:16]
    return f"{kind}:{day}:{digest}"


def _parse_kst_timestamp(raw: object) -> dt.datetime | None:
    if not raw:
        return None
    try:
        value = dt.datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=KST)
    return value.astimezone(KST)


IMMUTABLE_EVENT_PREFIXES = (
    # Published measurements: a repeated copy is not a new observation.
    "ex_iran_crude_prewar_recovery:",
    "tankertrackers_7country_crude_mtd:",
    "saudi_asia_osp_change:",
    "eia_refining_crack_watch:",
    "eia_weekly_stock_balance:",
    "iea_oct15_reserve_execution:",
    "delek_tyler_dpa:",
    "us_dpa_refinery_funding_oct22:",
    "venezuela_oil_investment:",
    "g7_reserve_release_agreement:",
    "eu_diesel_reserve_policy:",
    "crude_product_divergence:",
    "jpm_global_oil_balance:",
    "regional_export_recovery:",
    "sts_reroute_expansion:",
    "saudi_bypass_investment:",
    "russia_diesel_supply_transition:",
    "libya_oil_supply:",
    "saudi_lpg_cp:",
)


def event_recently_alerted(
    state: dict,
    current_event_id: str,
    current: dt.datetime,
    hours: int = 336,
) -> bool:
    alerted = state.get("alerted_events")
    # OFAC license and dated cargoes are factual one-time occurrences.
    # The generic 14-day news cooldown must not resend them after expiry.
    if (
        current_event_id.startswith(IMMUTABLE_EVENT_PREFIXES)
        and isinstance(alerted, dict)
        and current_event_id in alerted
    ):
        return True
    if isinstance(alerted, dict):
        previous = _parse_kst_timestamp(alerted.get(current_event_id))
        if previous is not None:
            return (current.astimezone(KST) - previous).total_seconds() < hours * 3600

        # One-time continuity of the already-delivered 2026-10 Reuters plan alert.
        # Earlier builds accidentally keyed the same plan to whether the RSS
        # headline included 3.7m tonnes. Neither must cause re-delivery.
        china_plan = "china_fuel_export_policy|2026-10|planned_resume"
        stable_plan_id = "china_fuel_export_policy:" + hashlib.sha256(
            china_plan.encode("utf-8")
        ).hexdigest()[:16]
        if current_event_id == stable_plan_id:
            for original_volume in ("3.7", "na"):
                old_basis = f"{china_plan}|quantity_{original_volume}"
                old_event_id = "china_fuel_export_policy:" + hashlib.sha256(
                    old_basis.encode("utf-8")
                ).hexdigest()[:16]
                previously_sent = _parse_kst_timestamp(alerted.get(old_event_id))
                if previously_sent and (current.astimezone(KST) - previously_sent).total_seconds() < hours * 3600:
                    return True

    if state.get("last_event_id") == current_event_id:
        previous = _parse_kst_timestamp(state.get("last_alert_at_kst"))
        if previous is None:
            return True
        return (current.astimezone(KST) - previous).total_seconds() < hours * 3600
    return False


def build_pending_state(
    state: dict,
    current_event_id: str,
    kind: str,
    current: dt.datetime,
    market: dict,
) -> dict:
    alerted = dict(state.get("alerted_events") or {})
    now_kst = current.astimezone(KST)
    cutoff = now_kst - dt.timedelta(days=45)
    cleaned: dict[str, str] = {}
    for key, raw in alerted.items():
        stamp = _parse_kst_timestamp(raw)
        if stamp is not None and (
            stamp >= cutoff or str(key).startswith(IMMUTABLE_EVENT_PREFIXES)
        ):
            cleaned[str(key)] = stamp.isoformat(timespec="seconds")
    cleaned[current_event_id] = now_kst.isoformat(timespec="seconds")
    return {
        "last_alert_at_kst": now_kst.isoformat(timespec="seconds"),
        "last_event_kind": kind,
        "last_event_id": current_event_id,
        "alerted_events": cleaned,
        "last_market": market,
    }


def select_unalerted_event(
    state: dict,
    candidates: list[tuple[str, list[NewsItem]]],
    current: dt.datetime,
) -> tuple[tuple[str, list[NewsItem], str] | None, list[str]]:
    duplicate_labels: list[str] = []
    for candidate_kind, candidate_rows in candidates:
        try:
            candidate_id = event_id(candidate_kind, candidate_rows)
        except (ValueError, RuntimeError) as exc:
            # Bad/missing evidence must not crash the entire hourly oil monitor.
            # Do not write state for an unverified event.
            print(f"candidate_validation_blocked={candidate_kind}: {type(exc).__name__}: {exc}")
            continue
        if event_recently_alerted(state, candidate_id, current):
            duplicate_labels.append(EVENT_LABELS.get(candidate_kind, candidate_kind))
            continue
        return (candidate_kind, candidate_rows, candidate_id), duplicate_labels
    return None, duplicate_labels


def clean_outputs() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for path in (
        TITLE_PATH,
        BODY_PATH,
        ALERT_JSON_PATH,
        PENDING_STATE_PATH,
        TELEGRAM_CONFIRMED_PATH,
    ):
        path.unlink(missing_ok=True)


def fmt_signed(value: float, digits: int = 2, suffix: str = "") -> str:
    sign = "+" if value > 0 else ""
    return f"{sign}{value:.{digits}f}{suffix}"


def fmt_quote_line(quote: Quote) -> str:
    if quote.symbol == "^UST2Y":
        bp = quote.change * 100
        direction = "하락" if quote.change < 0 else "상승" if quote.change > 0 else "보합"
        return (
            f"- {quote.label}: {quote.price:.3f}% (전 거래일 {quote.previous_close:.3f}%, "
            f"{fmt_signed(bp, 1, 'bp')}, {direction})"
        )
    if quote.symbol == "DX-Y.NYB":
        direction = "하락" if quote.change < 0 else "상승" if quote.change > 0 else "보합"
        return (
            f"- {quote.label}: {quote.price:.2f} (전 거래일 {quote.previous_close:.2f}, "
            f"{fmt_signed(quote.change_pct, 2, '%')}, {direction})"
        )
    if quote.symbol == "KRW=X":
        won = "원화 약세" if quote.change > 0 else "원화 강세" if quote.change < 0 else "보합"
        return (
            f"- {quote.label}: {quote.price:,.2f}원 "
            f"(전 거래일 {quote.previous_close:,.2f}원, "
            f"{fmt_signed(quote.change_pct, 2, '%')}, {won})"
        )
    direction = "하락" if quote.change < 0 else "상승" if quote.change > 0 else "보합"
    return (
        f"- {quote.label}: ${quote.price:.2f}/배럴 (전 거래일 ${quote.previous_close:.2f}, "
        f"{fmt_signed(quote.change_pct, 2, '%')}, {direction})"
    )


def _extract_kpler_sts_metrics(news_rows: list[NewsItem]) -> dict[str, object] | None:
    for row in news_rows:
        if "kpler" not in normalize_text(row.source):
            continue
        title = str(row.title or "")
        match = re.search(
            r"STS record\s+([0-9.]+)\s+Mbd\s+as of\s+(\d{4}-\d{2}-\d{2});\s*"
            r"since-war average\s+([0-9.]+)\s+Mbd;\s*"
            r"2025 average\s+([0-9.]+)\s+Mbd"
            r"(?:;\s*Saudi\s+([0-9.]+)\s+Mbd\s+requires\s+(\d+)-(\d+)\s+additional VLCCs)?",
            title,
            flags=re.I,
        )
        if not match:
            continue
        current = float(match.group(1))
        since_war = float(match.group(3))
        baseline_2025 = float(match.group(4))
        return {
            "current_mbd": current,
            "source_date": match.group(2),
            "since_war_mbd": since_war,
            "baseline_2025_mbd": baseline_2025,
            "vs_war_avg": current / since_war if since_war else None,
            "vs_2025_avg": current / baseline_2025 if baseline_2025 else None,
            "saudi_increment_mbd": float(match.group(5)) if match.group(5) else None,
            "vlcc_low": int(match.group(6)) if match.group(6) else None,
            "vlcc_high": int(match.group(7)) if match.group(7) else None,
            "link": row.link,
        }
    return None


def _extract_pipeline_rate(news_rows: list[NewsItem]) -> tuple[float | None, bool]:
    rates: list[float] = []
    yanbu = False
    for row in news_rows:
        title = str(row.title or "")
        low = normalize_text(title)
        if "yanbu" in low:
            yanbu = True
        for value in re.findall(
            r"\b([0-9]+(?:\.[0-9]+)?)\s*(?:million\s+(?:barrels\s+per\s+day|bpd)|mbd)\b",
            low,
            flags=re.I,
        ):
            try:
                rate = float(value)
            except ValueError:
                continue
            if 0.5 <= rate <= 10.0:
                rates.append(rate)
    return (max(rates) if rates else None, yanbu)


def _extract_pipeline_capacity_pct(news_rows: list[NewsItem]) -> float | None:
    text = " ".join(normalize_text(row.title) for row in news_rows)
    values = [
        float(v)
        for v in re.findall(r"\b([0-9]+(?:\.[0-9]+)?)\s*%\s*(?:of\s+)?capacity\b", text, flags=re.I)
    ]
    if not values:
        values = [
            float(v)
            for v in re.findall(r"(?:over|above|more than)\s+([0-9]+(?:\.[0-9]+)?)\s*%\s+capacity", text, flags=re.I)
        ]
    return max(values) if values else None


def _pipeline_exports_resumed(news_rows: list[NewsItem]) -> bool:
    phrases = (
        "resumes oil exports", "resume oil exports", "starts exports after repairs",
        "starts exports", "export shipments resume", "shipments have now resumed",
        "overseas shipments have now resumed", "crude loadings resume",
        "loadings resume", "yanbu exports resume", "수출 재개", "선적 재개",
    )
    text = " ".join(normalize_text(row.title) for row in news_rows)
    return any(phrase in text for phrase in phrases)


def parse_jpmorgan_product_gap_snapshot(
    raw_html: str,
    current: dt.datetime,
    source_url: str,
) -> NewsItem:
    text = _visible_text(raw_html)
    crude = re.search(
        r"(?:shipments\s+of\s+crude\s+oil.*?|crude\s+(?:oil\s+)?(?:flows|shipments).*?)"
        r"([0-9]+(?:\.[0-9]+)?)\s+million\s+barrels\s+(?:a|per)\s+day.*?"
        r"([0-9]+(?:\.[0-9]+)?)\s*%\s+of\s+pre-war",
        text, flags=re.I,
    )
    products = re.search(
        r"(?:flows|shipments)\s+of\s+(?:oil\s+)?products.*?"
        r"([0-9]+(?:\.[0-9]+)?)\s+million\s+barrels\s+(?:a|per)\s+day.*?"
        r"([0-9]+(?:\.[0-9]+)?)\s*%",
        text, flags=re.I,
    )
    if not products:
        products = re.search(
            r"products\s+such\s+as\s+diesel\s+and\s+(?:gasoline|petrol).*?"
            r"([0-9]+(?:\.[0-9]+)?)\s+million\s+barrels\s+(?:a|per)\s+day.*?"
            r"([0-9]+(?:\.[0-9]+)?)\s*%",
            text, flags=re.I,
        )
    overall = re.search(r"overall\s+figure\s+was\s+([0-9]+(?:\.[0-9]+)?)\s*%\s+of\s+2025", text, flags=re.I)
    hormuz = re.search(
        r"(?:Hormuz|Strait\s+of\s+Hormuz).*?(?:nearly|about|almost)?\s*"
        r"([0-9]+(?:\.[0-9]+)?)\s+million\s+barrels\s+(?:a|per)\s+day",
        text, flags=re.I,
    )
    if not crude or not products:
        raise RuntimeError("JPMorgan crude/product gap metrics not found")
    crude_mbd = float(crude.group(1))
    crude_pct = float(crude.group(2))
    product_mbd = float(products.group(1))
    product_pct = float(products.group(2))
    overall_pct = float(overall.group(1)) if overall else None
    hormuz_mbd = float(hormuz.group(1)) if hormuz else None
    extra = []
    if overall_pct is not None:
        extra.append(f"overall {overall_pct:.0f}% of 2025")
    if hormuz_mbd is not None:
        extra.append(f"Hormuz {hormuz_mbd:.1f} Mbd")
    suffix = "; " + "; ".join(extra) if extra else ""
    title = (
        f"JPMorgan Middle East crude/product snapshot crude {crude_mbd:.1f} Mbd "
        f"{crude_pct:.0f}% pre-war; products {product_mbd:.1f} Mbd "
        f"{product_pct:.0f}% pre-war{suffix}"
    )
    return NewsItem(
        title=title,
        source="JPMorgan via Bloomberg",
        link=source_url,
        published_utc=current.isoformat().replace("+00:00", "Z"),
        published_epoch=current.timestamp(),
        event_kind="crude_product_divergence",
    )


def fetch_jpmorgan_product_gap_snapshot(current: dt.datetime) -> NewsItem:
    errors: list[str] = []
    for url in MIDEAST_PRODUCT_GAP_URLS:
        try:
            raw = fetch_bytes(url, timeout=25, attempts=2).decode("utf-8", errors="replace")
            return parse_jpmorgan_product_gap_snapshot(raw, current, url)
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}: {exc}")
    raise RuntimeError(" | ".join(errors))


def _extract_crude_product_gap_metrics(news_rows: list[NewsItem]) -> dict[str, float | None]:
    text = " ".join(normalize_text(row.title) for row in news_rows)

    crude_pair = re.search(
        r"\bcrude\s+([0-9]+(?:\.[0-9]+)?)\s+mbd\s+([0-9]+(?:\.[0-9]+)?)%\s+pre-war",
        text,
        flags=re.I,
    )
    product_pair = re.search(
        r"\bproducts\s+([0-9]+(?:\.[0-9]+)?)\s+mbd\s+([0-9]+(?:\.[0-9]+)?)%\s+pre-war",
        text,
        flags=re.I,
    )

    def grab(pattern: str) -> float | None:
        match = re.search(pattern, text, flags=re.I)
        return float(match.group(1)) if match else None

    crude_mbd = float(crude_pair.group(1)) if crude_pair else grab(r"\bcrude\s+([0-9]+(?:\.[0-9]+)?)\s+mbd")
    crude_pct = float(crude_pair.group(2)) if crude_pair else grab(r"([0-9]+(?:\.[0-9]+)?)%\s+(?:of\s+)?pre-war")
    product_mbd = float(product_pair.group(1)) if product_pair else grab(r"\bproducts\s+([0-9]+(?:\.[0-9]+)?)\s+mbd")
    product_pct = float(product_pair.group(2)) if product_pair else None
    overall_pct = grab(r"\boverall\s+([0-9]+(?:\.[0-9]+)?)%\s+of\s+2025")
    hormuz_mbd = grab(r"\bhormuz\s+([0-9]+(?:\.[0-9]+)?)\s+mbd")
    return {
        "crude_mbd": crude_mbd, "crude_pct": crude_pct,
        "product_mbd": product_mbd, "product_pct": product_pct,
        "overall_pct": overall_pct, "hormuz_mbd": hormuz_mbd,
        "gap_pp": crude_pct - product_pct if crude_pct is not None and product_pct is not None else None,
    }


def _diesel_policy_stage(text_or_rows: str | list[NewsItem]) -> str:
    text = normalize_text(text_or_rows) if isinstance(text_or_rows, str) else " ".join(normalize_text(row.title) for row in text_or_rows)
    if any(term in text for term in ("takes effect", "effective immediately", "ban effective", "금지 시행", "시행")):
        return "effective"
    if any(term in text for term in ("denies", "denied", "rules out", "not considering", "부인", "검토하지")):
        return "denied"
    if any(term in text for term in ("withdraw", "drops plan", "abandons", "철회", "백지화")):
        return "withdrawn"
    if any(term in text for term in ("announces ban", "announced ban", "imposes ban", "90-day ban", "금지 발표", "금지 결정")):
        return "announced"
    if any(term in text for term in ("voluntary restriction", "voluntary cap", "voluntary limit", "자발적 제한", "자율 제한")):
        return "voluntary"
    if any(term in text for term in ("supports diesel export ban", "backs the idea", "called for", "지지", "요구")):
        return "supports"
    if any(term in text for term in ("considering", "weighs", "weighing", "review", "검토", "논의")):
        return "considering"
    return "policy_change"


def _build_crude_product_gap_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None,
) -> str:
    m = _extract_crude_product_gap_metrics(news_rows)
    lines = [current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"), "", "[한눈에]"]
    if m.get("crude_mbd") is not None and m.get("crude_pct") is not None:
        lines.append(f"원유          {m['crude_mbd']:.1f} Mbd · 전쟁 전의 {m['crude_pct']:.0f}%")
    if m.get("product_mbd") is not None and m.get("product_pct") is not None:
        lines.append(f"정제품        {m['product_mbd']:.1f} Mbd · 전쟁 전의 {m['product_pct']:.0f}%")
    if m.get("gap_pp") is not None:
        lines.append(f"회복 격차     {m['gap_pp']:.0f}%p · 원유 정상화 ≠ 연료시장 정상화")
    if m.get("hormuz_mbd") is not None:
        lines.append(f"호르무즈      약 {m['hormuz_mbd']:.1f} Mbd")
    if m.get("overall_pct") is not None:
        lines.append(f"전체 흐름     2025년의 {m['overall_pct']:.0f}%")
    market=[]
    if oil is not None:
        direction="↓" if oil.change<0 else "↑" if oil.change>0 else "→"
        market.append(f"Brent USD {oil.price:.2f} {oil.change_pct:+.2f}% {direction}")
    if fx is not None:
        won="약세" if fx.change>0 else "강세" if fx.change<0 else "보합"
        market.append(f"원·달러 {fx.price:,.2f}원 {fx.change_pct:+.2f}% · 원화 {won}")
    if market:
        lines.append("시장          "+" | ".join(market))
    lines.extend([
        "", "[핵심 의미]",
        "원유 자체의 부족은 크게 완화됐지만 경유·휘발유 등 정제품 회복은 훨씬 느립니다.",
        "→ 병목이 원유 물량에서 정제시설·정제품·운송·보험으로 이동하는지 확인해야 합니다.",
        "", "[한국 전이]",
        "정유          정제품 부족이 지속되면 디젤·항공유 정제마진이 원유보다 강할 수 있음",
        "항공·운송     Brent가 내려도 실제 연료비가 같은 속도로 내려가지 않을 수 있음",
        "물가·금리     정제품 가격·원·달러가 높으면 수입물가 완화가 지연될 수 있음",
        "", "[다음 체크]",
        "정제품        58% → 70% → 85% → 95% 회복 여부",
        "실물          호르무즈 약 13 Mbd 유지 · East-West Pipeline 추가 복구",
        "시장          디젤·항공유 정제마진 · VLCC 운임 · Brent · 원·달러",
        "정책          미국 디젤 수출 제한·금지 단계 변화",
        "", "[근거]",
    ])
    for row in news_rows[:3]:
        published=dt.datetime.fromtimestamp(row.published_epoch,tz=UTC).astimezone(KST)
        lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d %H:%M KST}")
        if row.link:
            lines.append(f"원문: {row.link}")
    lines.extend(["", "[주의]", "JP모건 추정치와 Kpler 선박추적치는 집계 범위·다크 플로우 포함 여부가 달라 직접 치환하지 않습니다."])
    return "\n".join(lines).strip()+"\n"


def _build_us_diesel_policy_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None,
) -> str:
    stage=_diesel_policy_stage(news_rows)
    labels={"effective":"수출 금지·제한 시행","announced":"수출 금지 발표","supports":"대통령 지지·요구","considering":"정부 검토","voluntary":"정유사 자발적 제한 논의","denied":"전면 금지 보도 부인","withdrawn":"계획 철회","policy_change":"정책 단계 변화"}
    lines=[current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),"","[한눈에]",f"미국 정책     {labels.get(stage,stage)}"]
    if oil is not None:
        direction="↓" if oil.change<0 else "↑" if oil.change>0 else "→"
        lines.append(f"Brent         USD {oil.price:.2f} · {oil.change_pct:+.2f}% {direction}")
    if fx is not None:
        won="약세" if fx.change>0 else "강세" if fx.change<0 else "보합"
        lines.append(f"원·달러       {fx.price:,.2f}원 · {fx.change_pct:+.2f}% · 원화 {won}")
    lines.extend([
        "", "[핵심 의미]",
        "이 사안은 원유 공급이 아니라 글로벌 경유 공급을 직접 바꾸는 정책 변수입니다.",
        "→ 미국 수출이 줄면 해외 디젤 공급은 타이트해질 수 있지만 미국 내 저장이 차면 정유 가동률이 낮아지는 역효과도 가능합니다.",
        "", "[한국 전이]",
        "정유          아시아 디젤 수출 스프레드 확대 가능성 확인",
        "항공·운송     글로벌 경유·항공유 가격 상승 시 비용 부담 확인",
        "물가·금리     정제품 가격 상승이 수입물가·운송비로 전이되는지 확인",
        "", "[다음 체크]",
        "정책          백악관·미 에너지부(DOE) 공식문구 · 금지/자발제한/철회 · 기간·물량",
        "미국          중간유분 수출·재고 · 정유 가동률",
        "세계          디젤·항공유 가격 · 유럽·중남미 대체조달 · 중국 수출",
        "", "[근거]",
    ])
    for row in news_rows[:3]:
        published=dt.datetime.fromtimestamp(row.published_epoch,tz=UTC).astimezone(KST)
        lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d %H:%M KST} · {_news_title_ko(row)}")
        if row.link:
            lines.append(f"원문: {row.link}")
    lines.extend(["","[주의]","검토·지지·자발 제한·금지 발표·실제 시행을 서로 다른 단계로 관리합니다."])
    return "\n".join(lines).strip()+"\n"


def _g7_reserve_stage(text_or_rows: str | list[NewsItem]) -> str:
    text = normalize_text(text_or_rows) if isinstance(text_or_rows, str) else " ".join(normalize_text(row.title) for row in text_or_rows)
    if any(term in text for term in ("release started", "releases begin", "stocks released", "actual release", "방출 시작", "실제 방출")):
        return "release_started"
    if (
        any(term in text for term in ("g7 agrees", "g7 agreed", "agrees to release", "agreed to release", "합의"))
        and any(term in text for term in ("100 million", "100mn", "1억"))
    ):
        return "agreed_100m"
    if (
        any(term in text for term in ("europe agrees", "european countries have agreed", "유럽"))
        and any(term in text for term in ("diesel", "경유"))
        and any(term in text for term in ("immediately", "immediate", "즉시"))
    ):
        return "immediate_diesel"
    if (
        any(term in text for term in ("50 million", "5,000만"))
        and any(term in text for term in ("diesel", "경유"))
        and any(term in text for term in ("crude", "원유"))
    ):
        return "proposal_100m"
    return "agreement_reported"


def _build_g7_reserve_release_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None,
) -> str:
    stage = _g7_reserve_stage(news_rows)
    labels = {
        "release_started": "실제 방출 시작",
        "agreed_100m": "경유·원유 합계 1억 배럴 방출 합의 보도",
        "immediate_diesel": "유럽 비축 경유 즉시 방출 합의 발표",
        "proposal_100m": "경유 5,000만+원유 5,000만 배럴 방출안",
        "agreement_reported": "G7 전략비축유 방출 합의 보도",
    }
    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[한눈에]",
        f"G7 상태       {labels.get(stage, stage)}",
        "구성          경유 5,000만 배럴 + IEA 원유 5,000만 배럴 제안이 합의 보도로 단계 상승",
        "시점          FT: 경유 상당 물량 첫 20일 내 · AP: 트럼프 '즉시 방출' 발표",
    ]
    if oil is not None:
        direction = "↓" if oil.change < 0 else "↑" if oil.change > 0 else "→"
        lines.append(f"Brent         USD {oil.price:.2f} · {oil.change_pct:+.2f}% {direction}")
    if fx is not None:
        won = "약세" if fx.change > 0 else "강세" if fx.change < 0 else "보합"
        lines.append(f"원·달러       {fx.price:,.2f}원 · {fx.change_pct:+.2f}% · 원화 {won}")

    lines.extend([
        "",
        "[핵심]",
        "EU의 '검토' 단계에서 G7 차원의 '합의 보도' 단계로 올라왔습니다.",
        "→ 단기 경유·원유 가격과 정제마진에는 하방 압력, 항공·운송·물가에는 완화 방향입니다.",
        "→ 다만 1억 배럴 전체가 경유라는 뜻은 아닙니다. 로이터가 전한 기존 안은 경유 5,000만+원유 5,000만 배럴입니다.",
        "",
        "[다음 확인]",
        "공식          G7·IEA 최종 성명 · 회원국별 배정 물량 · 실제 방출 시작일",
        "경유          첫 20일 실제 방출량 · 유럽 경유 선물·재고",
        "원유          IEA 5,000만 배럴 집행 여부 · Brent 반응",
        "미국          디젤 수출금지 철회·유예 보장 여부",
        "",
        "[근거]",
    ])
    for row in news_rows[:3]:
        published = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).astimezone(KST)
        lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d %H:%M KST} · {_news_title_ko(row)}")
        if row.link:
            lines.append(f"원문: {row.link}")
    lines.extend([
        "",
        "[주의]",
        "FT는 G7의 1억 배럴 합의를 보도했고, AP는 트럼프의 유럽 경유 '즉시 방출' 발표를 전했습니다.",
        "현재 확인한 공개 G7·IEA 공식문서에는 세부 배정표가 아직 보이지 않아, 실제 집행 물량·시점은 별도 확인합니다.",
    ])
    return "\n".join(lines).strip() + "\n"


def _eu_diesel_reserve_stage(text_or_rows: str | list[NewsItem]) -> str:
    text = normalize_text(text_or_rows) if isinstance(text_or_rows, str) else " ".join(normalize_text(row.title) for row in text_or_rows)
    if any(term in text for term in ("released", "release begins", "stocks released", "방출 시작", "실제 방출")):
        return "released"
    if any(term in text for term in ("approved", "agreed to release", "approve release", "방출 승인", "방출 결정")):
        return "approved"
    if "50 million" in text or "50mn" in text or "5,000만" in text:
        return "proposal_50m"
    if any(term in text for term in ("reject", "rejected", "rules out", "보류", "거부")):
        return "rejected"
    if any(term in text for term in ("coordinate", "coordinated", "coordinating", "iea", "공동대응", "협의")):
        return "coordinating"
    if any(term in text for term in ("consider", "considering", "weigh", "weighing", "discuss", "검토", "논의")):
        return "considering"
    return "policy_change"


def _build_eu_diesel_reserve_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None,
) -> str:
    stage = _eu_diesel_reserve_stage(news_rows)
    labels = {
        "released": "전략비축 경유 실제 방출",
        "approved": "전략비축 경유 방출 승인",
        "proposal_50m": "경유 5,000만 배럴 방출안 논의",
        "considering": "경유 전략비축유 방출 검토",
        "coordinating": "EU·IEA 공동 방출 협의",
        "rejected": "추가 방출 보류·거부",
        "policy_change": "전략비축유 정책 변화",
    }
    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[한눈에]",
        f"EU 정책       {labels.get(stage, stage)}",
    ]
    if oil is not None:
        direction = "↓" if oil.change < 0 else "↑" if oil.change > 0 else "→"
        lines.append(f"Brent         USD {oil.price:.2f} · {oil.change_pct:+.2f}% {direction}")
    if fx is not None:
        won = "약세" if fx.change > 0 else "강세" if fx.change < 0 else "보합"
        lines.append(f"원·달러       {fx.price:,.2f}원 · {fx.change_pct:+.2f}% · 원화 {won}")

    lines.extend([
        "",
        "[핵심]",
        "글로벌 경유 공급부족에 대응해 EU가 비축유를 시장에 풀 가능성이 커지는 단계입니다.",
        "→ 실제 방출 시 단기 경유 가격·정제마진을 낮추는 방향이지만, 비축분은 유한해 구조적 공급부족을 해결하지는 못합니다.",
        "",
        "[다음 확인]",
        "정책          EU 회원국 승인 · IEA 공동방출 규모 · 실제 방출 시작일",
        "물량          5,000만 배럴 제안 · 미국 요구 1억2,000만 배럴과의 차이",
        "시장          유럽 경유·미국 ULSD · 아시아 경유 정제마진 · Brent",
        "연결          미국 디젤 수출제한 · 중국 수출중단 · 중동 정제품 회복률",
        "",
        "[근거]",
    ])
    for row in news_rows[:3]:
        published = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).astimezone(KST)
        lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d %H:%M KST} · {_news_title_ko(row)}")
        if row.link:
            lines.append(f"원문: {row.link}")
    lines.extend([
        "",
        "[주의]",
        "EU 차원의 조율과 실제 방출 결정은 다릅니다. 최종 결정은 회원국별로 이뤄집니다.",
    ])
    return "\n".join(lines).strip() + "\n"


def _china_policy_period(rows: list[NewsItem]) -> str:
    if not rows:
        raise ValueError("중국 수출정책 사건에 원문 출처가 없습니다")
    ref=max(rows,key=lambda row:row.published_epoch)
    when=dt.datetime.fromtimestamp(ref.published_epoch,tz=UTC).astimezone(KST)
    text=normalize_text(ref.title)
    month_names={
        "january":1,"february":2,"march":3,"april":4,"may":5,"june":6,
        "july":7,"august":8,"september":9,"october":10,"november":11,"december":12
    }
    found=next((num for word,num in month_names.items() if re.search(rf"\b{word}\b",text)),None)
    kr=re.search(r"\b(1[0-2]|[1-9])월",text)
    month=found or (int(kr.group(1)) if kr else when.month)
    year=when.year
    if month < when.month-6:
        year+=1
    elif month > when.month+6:
        year-=1
    return f"{year:04d}-{month:02d}"


def _russian_diesel_supply_stage(title_or_rows: str | list[NewsItem]) -> str:
    # Stage is classified PER article; multiple unrelated articles must never be
    # concatenated to infer that an announcement means a cargo physically arrived.
    title = title_or_rows if isinstance(title_or_rows, str) else (
        title_or_rows[0].title if title_or_rows else ""
    )
    low = normalize_text(title)
    if (
        ("general license 135" in low or "general licence 135" in low or "gl135" in low)
        and ("diesel" in low or "경유" in low)
    ):
        return "us_license_issued"
    physical = (
        not any(v in low for v in (
            "will load", "plans to load", "expected to load", "may load",
            "not loaded", "no cargo loaded", "loading denied", "선적 예정",
            "선적 미확인", "미선적", "선적 계획", "선적 부인"
        ))
        and any(v in low for v in (
            "cargoes loaded", "shipments loaded", "diesel cargo departed",
            "diesel tanker departed", "verified tanker loading", "실제 선적",
            "출항 확인", "선적 물량 확인"
        ))
        and any(v in low for v in ("russia", "russian", "러시아"))
        and any(v in low for v in ("diesel", "gasoil", "경유"))
    )
    if physical:
        return "shipment_verified"
    if any(v in low for v in (
        "starting to lift restrictions", "begins lifting export restrictions",
        "lift restrictions on diesel exports", "lifting restrictions on diesel exports",
        "russian diesel export ban lifted", "수출 제한 조기 해제",
        "러시아 경유 수출 규제 해제", "러시아 경유 수출 제한 완화"
    )):
        return "russian_ban_lifting_reported"
    if (
        any(v in low for v in (
            "diesel deal", "agreed to supply", "supply over 300,000",
            "supply 300,000", "supply russian diesel", "russia to supply",
            "trump strikes deal", "trump says russia", "러시아 경유 공급 합의",
            "러 경유 공급 합의", "러 경유 공급"
        ))
        and any(v in low for v in ("diesel", "gasoil", "경유"))
    ):
        return "deal_announced"
    return "unclassified"


def _russian_license_is_official(row: NewsItem) -> bool:
    parsed = urllib.parse.urlsplit(row.link.strip())
    return (
        row.event_kind == "russia_diesel_supply_transition"
        and row.source == RUSSIA_DIESEL_LICENSE_SOURCE
        and parsed.scheme == "https"
        and parsed.hostname == "ofac.treasury.gov"
        and parsed.path == "/recent-actions/20261009_33"
        and _russian_diesel_supply_stage(row.title) == "us_license_issued"
        and "issued 2026-10-09" in normalize_text(row.title)
    )


def _russian_shipment_fingerprint(rows: list[NewsItem]) -> tuple[str, int, str] | None:
    """Confirm ONE observed cargo, not only a matching aggregate or promise.

    Requires independent reports identifying the same validated vessel IMO,
    loading port, load date and compatible physical tonnage. A confirmed
    loading is not evidence of US arrival or additional net global supply.
    """
    observed: dict[tuple[str, str, str], dict[str, list[float]]] = {}
    ports = re.compile(
        r"\b(primorsk|novorossiysk|tuapse|ust[- ]luga|vysotsk|"
        r"murmansk|kozmino|kaliningrad)\b", re.I
    )
    forbidden = (
        "will load", "plans to load", "expected to load", "may load",
        "could load", "set to load", "not loaded", "never loaded",
        "no cargo loaded", "denies loading", "unverified loading",
        "cargo loading planned", "선적 예정", "선적 계획", "선적 미확인",
        "미선적", "선적 부인", "실제 선적 아님",
    )
    for row in rows:
        if row.event_kind != "russia_diesel_supply_transition":
            continue
        title = str(row.title or "")
        low = normalize_text(title)
        if any(word in low for word in forbidden):
            continue
        if _russian_diesel_supply_stage(title) != "shipment_verified":
            continue
        url = urllib.parse.urlsplit(row.link.strip())
        host = (url.hostname or "").lower()
        if url.scheme != "https":
            continue
        if host == "kpler.com" or host.endswith(".kpler.com"):
            provider = "kpler"
        elif host == "spglobal.com" or host.endswith(".spglobal.com"):
            provider = "spglobal"
        elif host == "reuters.com" or host.endswith(".reuters.com"):
            provider = "reuters"
        elif host == "customs.gov.ru" or host.endswith(".customs.gov.ru"):
            provider = "customs"
        elif host == "bloomberg.com" or host.endswith(".bloomberg.com"):
            provider = "bloomberg"
        else:
            continue
        imo_match = re.search(r"\bIMO[\s#:\-]*([0-9]{7})\b", title, re.I)
        port_match = ports.search(title)
        date_match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", title)
        qty_match = re.search(
            r"\b([\d,]+(?:\.\d+)?)\s*(?:metric\s*)?(?:tonnes?|tons?)\b",
            title, re.I,
        )
        if not (imo_match and port_match and date_match and qty_match):
            continue
        imo = imo_match.group(1)
        checksum = sum(int(x) * w for x, w in zip(imo[:6], (7,6,5,4,3,2))) % 10
        if checksum != int(imo[-1]):
            continue
        try:
            observed_date = dt.date.fromisoformat(date_match.group(1))
            qty = float(qty_match.group(1).replace(",", ""))
            published = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).date()
        except (ValueError, OverflowError, OSError):
            continue
        if not (
            dt.date(2026,10,9) <= observed_date <= published + dt.timedelta(days=1)
            and observed_date >= published - dt.timedelta(days=7)
            and math.isfinite(qty)
            and 10000 <= qty <= 10000000
        ):
            continue
        port = port_match.group(1).lower().replace(" ","-")
        key = (observed_date.isoformat(), imo, port)
        observed.setdefault(key,{}).setdefault(provider,[]).append(qty)

    for (day,imo,port), sources in sorted(observed.items(), reverse=True):
        if len(sources) < 2 or not any(x in sources for x in ("kpler","spglobal","customs")):
            continue
        for primary in ("kpler","spglobal","customs"):
            if primary not in sources:
                continue
            for secondary in sorted(sources):
                if secondary == primary:
                    continue
                for qa in sources[primary]:
                    for qb in sources[secondary]:
                        if abs(qa-qb) <= max(2000.0, max(qa,qb)*0.05):
                            bucket = int(round(min(qa,qb)/50000))
                            if bucket >= 1:
                                return day,bucket,imo
    return None


def _russian_physical_shipment_confirmed(rows: list[NewsItem]) -> bool:
    return _russian_shipment_fingerprint(rows) is not None


def parse_ofac_russian_diesel_license(raw_html: str, current: dt.datetime) -> NewsItem:
    raw = normalize_text(_visible_text(raw_html))
    if not (
        "general license 135" in raw
        and "diesel fuel of russian federation origin" in raw
        and ("10/09/2026" in raw or "october 09, 2026" in raw or "oct 09, 2026" in raw)
    ):
        raise RuntimeError("OFAC 제135호·경유 품목·발급일 원문 교차 검증 실패")
    return NewsItem(
        title="OFAC Russia General License 135 issued 2026-10-09 authorizing Russian diesel transactions",
        source=RUSSIA_DIESEL_LICENSE_SOURCE,
        link=RUSSIA_DIESEL_OFAC_GL135_URL,
        published_utc=current.isoformat().replace("+00:00", "Z"),
        published_epoch=current.timestamp(),
        event_kind="russia_diesel_supply_transition",
    )


def _build_russia_diesel_supply_alert_body(
    rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None
) -> str:
    stages = {_russian_diesel_supply_stage(r.title) for r in rows}
    stages.discard("unclassified")
    if len(stages) != 1:
        raise RuntimeError("러시아 경유 발표·허가·실물 단계 혼재: 전송 차단")
    stage = next(iter(stages))
    if stage == "us_license_issued" and not any(_russian_license_is_official(r) for r in rows):
        raise RuntimeError("OFAC 공식 허가 검증 실패 · 전송 차단")
    if stage == "shipment_verified" and not _russian_physical_shipment_confirmed(rows):
        raise RuntimeError("선적 날짜·물량·독립 출처 근거 부족 · 전송 차단")

    labels = {
        "deal_announced": "트럼프·푸틴 공급 합의 발표 · 선적 미확인",
        "us_license_issued": "미국 OFAC 제135호 발급 · 거래 허용 확인",
        "russian_ban_lifting_reported": "러시아 수출 제한 완화 방침 보도 · 실제 선적 미확인",
        "shipment_verified": "동일 선박의 경유 선적 복수 검증 · 미국 도착·순공급은 미확인",
    }
    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"), "",
        "[한눈에]",
        f"확인 단계     {labels.get(stage, stage)}",
        "공급 발표     즉시 30만 톤 초과(약 225만 배럴)",
        "추가 계획     11월 50만 톤 · 이후 100만 톤 · 정유시설 조건부 300만 톤",
        "총 계획       480만 톤 초과(약 3,600만 배럴) · 실제 수출량 아님",
        "원천 병목     IEA 9월 분석: 러시아 경유 생산 전년 대비 약 30% 감소",
        "과거 실물     9월 24일 종료 주간 러시아 경유 해상수출 약 8만1천 톤(S&P) · 최신값 아님",
    ]
    if stage == "us_license_issued":
        lines.append("법적 조치     OFAC 제135호(10월 9일) · 경유 특정 거래 허용, 대러 제재 전면 해제 아님")
        lines.append("허가 기한     2027년 4월 7일까지(S&P 확인) · 실제 수출·미국 수입과 별개")
    if stage == "shipment_verified":
        fp = _russian_shipment_fingerprint(rows)
        assert fp is not None
        lines.append(f"실제 선적     {fp[0]} · IMO {fp[2]} · 약 {fp[1]*5:,}만 톤 구간 · 복수 출처")
        lines.append("도착·순증     선적 확인만으로 미국 도착·글로벌 추가 순공급을 확정하지 않음")
    if oil is not None:
        lines.append(f"Brent         {oil.price:.2f}달러/배럴 · {oil.change_pct:+.2f}%")
    if fx is not None:
        lines.append(f"원·달러       {fx.price:,.2f}원 · {fx.change_pct:+.2f}%")

    lines.extend([
        "",
        "[핵심]",
        "제재 완화·공급 합의만으로 러시아의 정유시설이 복구되거나 실제 경유가 시장에 도착한 것은 아닙니다.",
        "→ 약속 물량과 실제 세계 공급 순증분은 다릅니다. 기존 고객에게 가던 물량의 목적지만 바뀔 수 있습니다.",
        "→ 즉시 30만 톤 공급 약속은 9월 말 주간 수출 기준보다 크지만 그 과거 수치만으로 이행 불가능이라고 단정하지 않습니다.",
        "",
        "[한국 전이]",
        "정유          공급이 실제 늘면 경유 정제마진 축소 가능성 · 선적 확인 전 확정 금지",
        "운송          경유 가격 하락 시 비용 부담 완화 가능성 · 항공유와 별도 확인",
        "",
        "[다음 확인]",
        "러시아        정제 처리량·경유 수율·국내 재고·수출 제한 해제 시행령 원문",
        "실물          선박 IMO·출항항·선적일·실제 톤수·미국 도착·원산지 통관",
        "미국          OFAC 제135호 적용범위·만료일·실제 경유 수입 통계",
        "시장          경유 현물·선물·정제마진 3일/7일 변화 · 중국 수출·호르무즈",
        "일정          11월 3일 중간선거 전 실제 도착 확인 · 11월 약속 물량은 선거 이후 가능",
        "",
        "[근거]",
    ])
    for row in rows[:3]:
        published = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).astimezone(KST)
        lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d %H:%M KST} · {_news_title_ko(row)}")
        if row.link:
            lines.append(f"원문: {row.link}")
    lines.extend([
        "", "[주의]",
        "30만·50만·100만·300만 톤은 발표·조건부 계획이며, 수입량·실제 선적량으로 합산하지 않습니다.",
        "발표·OFAC 허가·러시아 수출제한 해제·선적·도착·글로벌 추가 공급은 서로 다른 검증 단계입니다.",
        "경유 도매가격과 도착원가 검증 전에는 거래금액·유가 인하 효과를 임의 추산하지 않습니다.",
    ])
    return "\n".join(lines).strip() + "\n"


def _china_fuel_export_stage(text_or_rows: str | list[NewsItem]) -> str:
    text = normalize_text(text_or_rows if isinstance(text_or_rows, str) else (
        text_or_rows[0].title if text_or_rows else ""
    ))
    if any(v in text for v in (
        "resumption delayed", "resume exports delayed", "resumption postponed",
        "resume plan cancelled", "cannot resume", "will not resume",
        "재개 연기", "재개 무산", "수출 재개 취소"
    )):
        return "resumption_delayed"
    planned = bool(re.search(
        r"\b(?:set to|expected to|plans? to|will|due to|to)\s+(?:re-?)?(?:resume|restart)\b",
        text, re.I
    )) or any(v in text for v in (
        "resumption expected", "재개 예정", "재개할 예정", "재개 전망", "재개 계획"
    ))
    if planned:
        return "planned_resume"
    if any(v in text for v in (
        "cargoes departed", "tankers departed", "vessel departed",
        "shipments loaded", "customs clearance confirms", "verified exports resumed",
        "선박 출항 확인", "실제 선적 재개", "선적 완료", "통관 완료"
    )):
        return "physical_resumed"
    if any(v in text for v in (
        "approved export quota", "exports approved", "approved october exports",
        "authorized exports", "수출 물량 승인", "수출 허가 보도"
    )):
        return "approval_reported"
    if any(v in text for v in (
        "resumed exports", "exports resume", "exports resumed", "resume fuel exports",
        "resumes refined fuel", "refined fuel exports resume", "수출 재개", "재개 발표"
    )):
        return "resumption_reported"
    if any(v in text for v in ("extend", "extended", "until further notice", "연장", "무기한")):
        return "extended"
    if any(v in text for v in ("cancel", "cancels", "cancelled", "canceled", "취소")):
        return "cargo_cancelled"
    if any(v in text for v in ("suspend", "suspended", "suspension", "halt", "halted", "no green light", "중단", "보류")):
        return "suspended"
    if any(v in text for v in ("restrict", "restriction", "curb", "curbs", "제한")):
        return "restricted"
    return "policy_change"


def _china_resumption_volume(rows: list[NewsItem]) -> float | None:
    for row in rows:
        match = re.search(r"approved\s+([0-9]+(?:\.[0-9]+)?)\s+million\s+metric\s+tons", normalize_text(row.title))
        if match and 0 < float(match.group(1)) <= 20:
            return float(match.group(1))
    return None


def _china_physical_shipment_evidence(rows: list[NewsItem]) -> bool:
    # Unverified headlines and repeated Reuters wire copies are not proof of shipment.
    recognized: set[str] = set()
    for row in rows:
        if _china_fuel_export_stage(row.title) != "physical_resumed":
            continue
        parsed = urllib.parse.urlparse(row.link)
        hostname = (parsed.hostname or "").lower()
        source = normalize_text(row.source)
        cargo = normalize_text(row.title)
        if not all(term in cargo for term in ("china", "fuel")) and not any(
            term in cargo for term in ("중국", "휘발유", "경유", "항공유")
        ):
            continue
        if "kpler.com" == hostname or hostname.endswith(".kpler.com"):
            recognized.add("kpler")
        elif hostname == "customs.gov.cn" or hostname.endswith(".customs.gov.cn"):
            recognized.add("customs")
        elif hostname == "reuters.com" or hostname.endswith(".reuters.com"):
            recognized.add("reuters")
        elif hostname == "bloomberg.com" or hostname.endswith(".bloomberg.com"):
            recognized.add("bloomberg")
    # Vessel tracking or official customs evidence plus independent wire reporting.
    return ("kpler" in recognized or "customs" in recognized) and len(recognized) >= 2


def _hormuz_7day_stage(text_or_rows: str | list[NewsItem]) -> str:
    text = normalize_text(text_or_rows if isinstance(text_or_rows, str) else (text_or_rows[0].title if text_or_rows else ""))
    if any(v in text for v in ("signed agreement", "proposal accepted", "합의 서명", "제안 수용 공식")):
        return "agreement_reported"
    if any(v in text for v in ("response delivered", "iran replies", "iran responded", "공식 답변 전달", "회신 전달")):
        return "iran_response_reported"
    if any(v in text for v in ("reviewing", "review", "evaluating", "검토", "검토 중")):
        return "reviewing_us_views"
    return "proposal_reported"


def _is_official_mma_isaias_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url.strip())
    return (
        parsed.scheme == "https"
        and parsed.hostname in ("www.bsee.gov", "bsee.gov")
        and not parsed.username
        and not parsed.password
        and parsed.port in (None, 443)
        and re.fullmatch(
            r"/newsroom/latest-news/statements-and-releases/press-releases/"
            r"mma-monitors-gulf-response-isaias[0-9]*",
            parsed.path,
        ) is not None
        and not parsed.query
    )


def _discover_mma_isaias_urls(index_html: str) -> list[str]:
    results = []
    for raw in re.findall(r"(?i)href\s*=\s*[\"']([^\"']+)[\"']", index_html):
        value = html.unescape(raw.strip())
        url = urllib.parse.urljoin("https://www.bsee.gov", value)
        if _is_official_mma_isaias_url(url) and url not in results:
            results.append(url)
    return results


def _mma_report_date(html_body: str) -> dt.date:
    # Publication date in the official release, not the date of a web query.
    visible = _visible_text(html_body)
    header = visible[:4000]
    m = re.search(r"\bOctober\s+(\d{1,2}),\s*2026\b", header, flags=re.I)
    if not m:
        raise RuntimeError("MMA 공식 발표일·연도 확인 불가")
    return dt.date(2026, 10, int(m.group(1)))


def _extract_mma_isaias_data(rows: list[NewsItem]) -> dict[str, float | int | str] | None:
    pattern = (
        r"MMA Isaias date=(\d{4}-\d{2}-\d{2}); oil_bpd=(\d+); "
        r"oil_pct=(\d+\.\d{2}); gas_pct=(\d+\.\d{2}); "
        r"platforms=(\d+); previous_bpd=(\d+); previous_pct=(\d+\.\d{2})"
    )
    for row in rows:
        if row.event_kind!="us_gulf_isaias_shutin" or row.source!="MMA" or not _is_official_mma_isaias_url(row.link):
            continue
        m=re.fullmatch(pattern,row.title)
        if not m:
            continue
        vals={
            "date":m.group(1),"oil_bpd":int(m.group(2)),
            "oil_pct":float(m.group(3)),"gas_pct":float(m.group(4)),
            "platforms":int(m.group(5)),"previous_bpd":int(m.group(6)),
            "previous_pct":float(m.group(7))
        }
        if not(0<=vals["oil_pct"]<=100 and 0<=vals["previous_pct"]<=100
           and 0<vals["oil_bpd"]<5_000_000 and 0<vals["previous_bpd"]<5_000_000):
            return None
        return vals
    return None


def _parse_mma_isaias_report(raw_html: str, date: str) -> dict[str, float | int]:
    text=_visible_text(raw_html)
    report_day=dt.date.fromisoformat(date)
    date_label=f"{report_day:%B} {report_day.day}, {report_day.year}"
    if "Isaias" not in text or date_label not in text or "Marine Minerals Administration" not in text:
        raise RuntimeError("MMA 공식 보고서 명칭·날짜 불일치")
    p=re.search(r"approximately\s+(\d+\.\d+)%\s+of\s+the\s+current\s+(?:daily\s+)?oil\s+production",text,re.I)
    g=re.search(r"(\d+\.\d+)%\s+of\s+the\s+current\s+(?:daily\s+)?natural\s+gas\s+production",text,re.I)
    q=re.search(r"Oil,\s*BOPD\*{0,3}\s*Shut-in\s+([\d,]+)",text,re.I)
    f=re.search(r"evacuated\s+from\s+a\s+total\s+of\s+([\d,]+)\s+production\s+platforms",text,re.I)
    if not all((p,g,q,f)):
        raise RuntimeError("MMA 중단율·물량·대피시설 값 부족")
    vals={"oil_pct":float(p.group(1)),"gas_pct":float(g.group(1)),
          "oil_bpd":int(q.group(1).replace(",","")),
          "platforms":int(f.group(1).replace(",",""))}
    if not (0<=vals["oil_pct"]<=100 and 0<=vals["gas_pct"]<=100
         and 0<vals["oil_bpd"]<5_000_000 and 0<=vals["platforms"]<=371):
        raise RuntimeError("MMA 숫자 범위 오류")
    return vals


def fetch_mma_isaias_snapshot(current: dt.datetime) -> NewsItem:
    known = list(MMA_ISAIAS_VERIFIED_START_URLS)
    try:
        index_html = fetch_bytes(MMA_ISAIAS_NEWS_INDEX_URL, timeout=13, attempts=1).decode("utf-8","replace")
        known.extend(_discover_mma_isaias_urls(index_html))
    except Exception:
        # Index outage does not replace or override already known official releases.
        pass

    candidate_urls = list(dict.fromkeys(known))
    if len(candidate_urls) > 12:
        candidate_urls = candidate_urls[-12:]
    reports: list[tuple[dt.date, dict, str]] = []
    failures = []
    for url in candidate_urls:
        if not _is_official_mma_isaias_url(url):
            continue
        try:
            page = fetch_bytes(url, timeout=16, attempts=1).decode("utf-8","replace")
            report_date = _mma_report_date(page)
            if report_date > current.astimezone(UTC).date():
                raise RuntimeError("MMA 공식 발표일이 미래")
            metrics = _parse_mma_isaias_report(page,report_date.isoformat())
            reports.append((report_date,metrics,url))
        except Exception as exc:
            failures.append(f"{url.rsplit('/',1)[-1]}:{type(exc).__name__}")
    if len(reports) < 2:
        raise RuntimeError("MMA 공식 보고서 두 날짜 비교 실패: "+", ".join(failures))

    reports.sort(key=lambda item:item[0])
    latest_date, latest, latest_url = reports[-1]
    previous_date, previous, _ = reports[-2]
    if latest_date <= previous_date:
        raise RuntimeError("MMA 관측일 중복·순서 불일치")
    age_days = (current.astimezone(UTC).date()-latest_date).days
    if age_days < 0 or age_days > 3:
        raise RuntimeError(f"MMA 신선도 실패: 최신 관측일 {age_days}일 경과·신규 발송 금지")
    # Reported 11:00 a.m. CDT (16:00 UTC); use observation date, not RSS publication time.
    observed=dt.datetime(latest_date.year,latest_date.month,latest_date.day,16,tzinfo=UTC)
    if observed>current:
        raise RuntimeError("MMA 관측 시각이 미래")

    title=(
        f"MMA Isaias date={latest_date.isoformat()}; oil_bpd={latest['oil_bpd']}; "
        f"oil_pct={latest['oil_pct']:.2f}; gas_pct={latest['gas_pct']:.2f}; "
        f"platforms={latest['platforms']}; previous_bpd={previous['oil_bpd']}; "
        f"previous_pct={previous['oil_pct']:.2f}"
    )
    return NewsItem(
        title,"MMA",latest_url,
        observed.isoformat().replace("+00:00","Z"),
        observed.timestamp(),"us_gulf_isaias_shutin"
    )


def parse_china_reuters_resumption(
    raw_html: str, current: dt.datetime, source_url: str = CHINA_REUTERS_20261009_URL
) -> NewsItem:
    observed=CHINA_REUTERS_FIXED_OBSERVED
    if not(observed<=current and (current-observed).total_seconds()<=HISTORICAL_DIRECT_MAX_HOURS*3600):
        raise RuntimeError("중국 Reuters 수출 재개 보도의 유효기간 경과")
    text=normalize_text(_visible_text(raw_html))
    if not all(v in text for v in ("china","october","fuel exports")) or not (
        ("set to resume" in text or "to resume" in text)
        and ("four traders" in text or "four trade sources" in text)
    ):
        raise RuntimeError("중국 Reuters 기사 식별·재개 예정 상태 검증 실패")
    m=re.search(r"([0-9]+(?:\.[0-9]+)?)\s+million\s+(?:metric\s+)?tons",text)
    if not m or not(0<float(m.group(1))<20):
        raise RuntimeError("중국 정제품 수출 허가 관련 보도 물량 직접 확인 실패")
    title=f"China to resume October fuel exports after holiday pause; four trade sources say; approved {float(m.group(1)):.1f} million metric tons"
    return NewsItem(title,"Reuters",source_url,
                    observed.isoformat().replace("+00:00","Z"),observed.timestamp(),
                    "china_fuel_export_policy")


def fetch_china_reuters_resumption(current: dt.datetime) -> NewsItem:
    errors: list[str] = []
    for url in CHINA_REUTERS_20261009_MIRRORS:
        try:
            raw = fetch_bytes(url, timeout=16, attempts=2).decode("utf-8","replace")
            return parse_china_reuters_resumption(raw,current,source_url=url)
        except Exception as exc:
            errors.append(f"{urllib.parse.urlparse(url).hostname}: {type(exc).__name__}")
    raise RuntimeError("원문 재게시 2곳 조회/해석 실패: " + ", ".join(errors))


def parse_hormuz_xinhua_review(raw_html: str,current: dt.datetime) -> NewsItem:
    observed=HORMUZ_XINHUA_FIXED_OBSERVED
    if not(observed<=current and (current-observed).total_seconds()<=HISTORICAL_DIRECT_MAX_HOURS*3600):
        raise RuntimeError("7일 이내 호르무즈 협상 보도 신선도 종료")
    text=normalize_text(_visible_text(raw_html))
    if not all(v in text for v in ("araghchi","seven-day plan","reviewing","hormuz")):
        raise RuntimeError("신화통신 원문 아라그치 발언 미검증")
    return NewsItem(
        "Iran Araghchi reviewing US views on seven-day plan to reopen Strait of Hormuz within seven days",
        "Xinhua",HORMUZ_7DAY_XINHUA_URL,
        observed.isoformat().replace("+00:00","Z"),observed.timestamp(),
        "hormuz_7day_diplomacy"
    )

def _build_hormuz_7day_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None
) -> str:
    stage=_hormuz_7day_stage(news_rows)
    state={
        "reviewing_us_views":"이란, 미국 측 답변 검토 중",
        "proposal_reported":"조건부 7일 이내 재개방안 전달",
        "iran_response_reported":"이란 측 회신 전달 보도",
        "agreement_reported":"합의 보도·실제 통항 미확인",
    }
    lines=[
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "", "[한눈에]",f"협상 상태     {state.get(stage,stage)}",
        "의미          조건 수용 시 7일 이내 호르무즈 재개방 제안",
        "실물          해협 실제 통항 정상화·안전은 아직 별도 확인",
    ]
    if oil is not None:
        arrow="↑" if oil.change>0 else "↓" if oil.change<0 else "→"
        lines.append(f"Brent         USD {oil.price:.2f} · {oil.change_pct:+.2f}% {arrow}")
    lines.extend([
        "", "[핵심]",
        "아라그치 이란 외무장관은 미국 의견을 검토하고 수일 내 회신할 예정이라고 밝혔습니다.",
        "→ '7일 이내 조건부 재개방'이지 '7일 동안 개방 확정'이 아닙니다.",
        "", "[다음 확인]",
        "외교          미국·이란 최종 답변 · 서명·발효 일자",
        "물류          호르무즈 실제 통과 원유·선박 수·보험·안전",
        "시장          원유가격 · 정제품 · VLCC 운임",
        "", "[근거]",
    ])
    for row in news_rows[:2]:
        d=dt.datetime.fromtimestamp(row.published_epoch,tz=UTC).astimezone(KST)
        lines.append(f"{_source_name_ko(row.source)} · {d:%m-%d %H:%M KST} · {_news_title_ko(row)}")
        if row.link: lines.append(f"원문: {row.link}")
    return "\n".join(lines).strip()+"\n"


def _build_us_gulf_isaias_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None
) -> str:
    m=_extract_mma_isaias_data(news_rows)
    if m is None: raise RuntimeError("MMA 공식 중단자료 불일치 · 발송 차단")
    current_bpd=int(m["oil_bpd"])
    previous_bpd=int(m["previous_bpd"])
    lines=[
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "", "[현재 숫자]",
        f"원유 중단     {current_bpd:,}배럴/일 · 해상 생산의 {float(m['oil_pct']):.2f}%",
        f"전날          {previous_bpd:,}배럴/일 · {float(m['previous_pct']):.2f}%",
        f"증가분        {current_bpd-previous_bpd:+,}배럴/일 · {float(m['oil_pct'])-float(m['previous_pct']):+.2f}%p",
        f"추가          가스 {float(m['gas_pct']):.2f}% 중단 · 생산시설 {int(m['platforms'])}개 대피",
    ]
    if oil is not None and fx is not None:
        exposure=current_bpd*oil.price*fx.price
        lines.append(f"가격환산      하루 중단 물량×유가 약 {exposure/1e8:,.0f}억원 · 실제 매출 손실 아님")
    lines.extend([
        "", "[핵심]",
        "안전을 위한 임시 가동 중단으로, 실제 설비 파손이나 영구 공급 감소와는 다릅니다.",
        "→ 중동 호르무즈 물류 위험과 미국 멕시코만 생산 위험은 별도 공급 병목입니다.",
        "", "[다음 확인]",
        "미국          MMA 후속 중단율 · 피해 시설 · 재가동 시점",
        "중동          실제 호르무즈 통항량 · 재개방 협상",
        "제품          정유시설 가동·항만 수출·경유 가격",
        "", "[근거]",
        f"미국 해양광물관리청(MMA) · 관측일 {m['date']} · 오전 11시(미국 중부시간) 기준",
        f"원문: {news_rows[0].link}",
        "", "[주의]",
        "사업자 신고 기반 일별 중단 추정치이며 후속 복구 숫자를 확인해야 합니다.",
    ])
    return "\n".join(lines).strip()+"\n"


def _build_china_fuel_export_policy_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None,
) -> str:
    stage = _china_fuel_export_stage(news_rows)
    labels = {
        "resumption_delayed": "수출 재개 일정 연기·무산 보도",
        "planned_resume": "재개 예정 · 실제 출항 미확인",
        "approval_reported": "승인 물량 보도 · 실제 출항 미확인",
        "physical_resumed": "선적·출항 재개 확인",
        "resumption_reported": "재개 보도 · 실제 선적 확인 필요",
        "resumed": "수출 재개·허용",
        "extended": "수출 중단·제한 연장",
        "cargo_cancelled": "기존 10월 선적 취소",
        "suspended": "홍콩·마카오 외 수출 중단",
        "restricted": "정제품 수출 제한",
        "policy_change": "정제품 수출정책 변화",
    }
    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[한눈에]",
        f"중국 정책     {labels.get(stage, stage)}",
    ]
    quota = _china_resumption_volume(news_rows)
    period = _china_policy_period(news_rows)
    if stage == "planned_resume" and quota is not None:
        lines.append(f"{period[5:]}월 승인 보도  휘발유·경유·항공유 합산 약 {quota*100:.0f}만 톤 · 관계자 전언")
        if period == "2026-10":
            lines.append("9월 비교       400만 톤 초과 예상 · 10월 승인 보도량이 더 적음")
    if oil is not None:
        direction = "↓" if oil.change < 0 else "↑" if oil.change > 0 else "→"
        lines.append(f"Brent         USD {oil.price:.2f} · {oil.change_pct:+.2f}% {direction}")
    if fx is not None:
        won = "약세" if fx.change > 0 else "강세" if fx.change < 0 else "보합"
        lines.append(f"원·달러       {fx.price:,.2f}원 · {fx.change_pct:+.2f}% · 원화 {won}")

    if stage in ("planned_resume","approval_reported","physical_resumed","resumption_reported","resumption_delayed"):
        lines.extend([
            "", "[핵심 의미]",
            "수출 재개 움직임은 아시아 제품 공급 압박을 낮출 수 있지만 실제 출항·도착 물량이 확인돼야 합니다.",
            "→ 허가·재개 예정·화물 출항은 별도 단계입니다.",
            "", "[한국 전이]",
            "정유          디젤·항공유 정제마진 조정 가능성",
            "항공·운송     실제 연료비 완화 여부 확인",
            "물가          정제품 가격·환율 전이 시차 확인",
            "", "[다음 확인]",
            "중국          월별 승인 공고 · 실제 통관·선적·도착량",
            "시장          싱가포르 경유 정제마진 · VLCC 운임",
            "역풍          호르무즈 물류 차질·미국 허리케인 해상 생산 중단",
        ])
    else:
        lines.extend([
        "",
        "[핵심 의미]",
        "원유가 회복돼도 중국이 경유·휘발유·항공유 수출을 막으면 글로벌 정제품 공급은 다시 타이트해질 수 있습니다.",
        "→ 이번 병목은 원유 부족이 아니라 정제·제품 수출정책 쪽에서 생기는 공급 충격입니다.",
        "",
        "[한국 전이]",
        "정유          아시아 디젤·항공유 정제마진 상승 시 한국 정유사의 수출 스프레드에 우호적",
        "항공·운송     연료비 하락 지연 또는 재상승 위험",
        "물가·금리     정제품 가격 상승이 수입물가·운송비로 전이되는지 확인",
        "",
        "[다음 체크]",
        (
            "중국          10월 7일 연휴 종료 뒤 수출 허용 여부 · PetroChina 취소 물량 재계약 여부"
            if period == "2026-10" else
            "중국          해당 월 정부 허가 및 PetroChina 실제 선적·통관 여부"
        ),
        "제품          디젤·항공유·휘발유 수출량 · 중국 내 재고 · 정유 가동률",
        "아시아        싱가포르 경유 정제마진 · 10~11월 스프레드 · 한국 정유사 수출마진",
        "동시 변수     러시아 디젤 수출금지 · 미국 디젤 수출제한 검토 · 중동 정제품 회복률",
        ])
    lines.extend(["", "[근거]"])
    for row in news_rows[:3]:
        published = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).astimezone(KST)
        lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d %H:%M KST} · {_news_title_ko(row)}")
        if row.link:
            lines.append(f"원문: {row.link}")
    lines.extend([
        "",
        "[주의]",
        ("Reuters 관계자 전언에 따른 재개 예정이며 승인 보도량은 실제 선적·도착량이 아닙니다."
         if stage in ("planned_resume","approval_reported","resumption_reported")
         else "현재 공개 보도는 관계자 전언 기반입니다. 중국 정부의 공개 명령문이 확인되기 전에는 공식 전면 금지로 표현하지 않습니다. 실제 선적·도착도 별도로 확인합니다."),
    ])
    return "\n".join(lines).strip() + "\n"


def _extract_regional_export_metrics(news_rows: list[NewsItem]) -> dict[str, float | None]:
    text = " ".join(normalize_text(row.title) for row in news_rows)

    snapshot = re.search(
        r"middle east crude exports snapshot\s+([0-9.]+)\s+mbd;\s*"
        r"hormuz\s+([0-9.]+)\s+mbd;\s*"
        r"february\s+([0-9.]+)\s+mbd;\s*"
        r"gap\s+([0-9.]+)\s+mbd;\s*recovery\s+([0-9.]+)%",
        text,
        flags=re.I,
    )
    if snapshot:
        return {
            "current_mbd": float(snapshot.group(1)),
            "hormuz_mbd": float(snapshot.group(2)),
            "feb_mbd": float(snapshot.group(3)),
            "gap_mbd": float(snapshot.group(4)),
            "recovery_pct": float(snapshot.group(5)),
        }

    def find_value(pattern: str):
        match = re.search(pattern, text, flags=re.I)
        return float(match.group(1)) if match else None

    current = find_value(
        r"(?:middle east|mideast).*?([0-9]+(?:\.[0-9]+)?)\s*"
        r"(?:million\s+bpd|million\s+barrels\s+per\s+day|mbd)"
    )
    feb = find_value(
        r"(?:february|prewar|pre-war).*?([0-9]+(?:\.[0-9]+)?)\s*"
        r"(?:million\s+bpd|million\s+barrels\s+per\s+day|mbd)"
    )
    hormuz = find_value(
        r"hormuz.*?([0-9]+(?:\.[0-9]+)?)\s*"
        r"(?:million\s+bpd|million\s+barrels\s+per\s+day|mbd)"
    )
    gap = feb - current if feb is not None and current is not None else None
    recovery = current / feb * 100.0 if feb and current is not None else None
    return {
        "current_mbd": current,
        "feb_mbd": feb,
        "hormuz_mbd": hormuz,
        "gap_mbd": gap,
        "recovery_pct": recovery,
    }


def _extract_india_gulf_metrics(news_rows: list[NewsItem]) -> dict[str, float | None]:
    text = " ".join(normalize_text(row.title) for row in news_rows)
    nums = [float(v) for v in re.findall(r"\b([0-9]+(?:\.[0-9]+)?)\s*(?:mb/d|mbd|million\s+bpd)", text)]
    current = max(nums) if nums else None
    return {"current_mbd": current}



def _build_east_west_pipeline_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None,
) -> str:
    rate, yanbu = _extract_pipeline_rate(news_rows)
    capacity_pct = _extract_pipeline_capacity_pct(news_rows)
    exports_resumed = _pipeline_exports_resumed(news_rows)

    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[한눈에]",
    ]
    if capacity_pct is not None:
        implied = 7.0 * capacity_pct / 100.0
        lines.append(f"East-West     최대 수송능력의 {capacity_pct:.0f}% 이상 · 최소 {implied:.1f} Mbd 수준")
    elif rate is not None:
        lines.append(f"East-West     {rate:.1f} Mbd · 7 Mbd 명목능력의 약 {rate / 7.0 * 100:.0f}%")
        lines.append(f"vs 4Mbd      약 {rate / 4.0 * 100:.0f}% 회복")
    else:
        lines.append("East-West     재가동·유량 회복 확인")
    if exports_resumed:
        lines.append("Yanbu 수출     재개 확인")
    elif yanbu:
        lines.append("Yanbu         기사 내 직접 언급 · 선적 재개 여부 추가 확인")
    else:
        lines.append("Yanbu 수출     실제 선적 별도 확인 필요")

    market = []
    if oil is not None:
        direction = "↓" if oil.change < 0 else "↑" if oil.change > 0 else "→"
        market.append(f"Brent USD {oil.price:.2f} {oil.change_pct:+.2f}% {direction}")
    if fx is not None:
        won = "약세" if fx.change > 0 else "강세" if fx.change < 0 else "보합"
        market.append(f"원·달러 {fx.price:,.2f}원 {fx.change_pct:+.2f}% · 원화 {won}")
    if market:
        lines.append("시장          " + " | ".join(market))

    lines.extend([
        "",
        "[핵심]",
        "사우디의 호르무즈 우회 공급축이 빠르게 정상화되면서 홍해를 통한 수출 여력이 크게 늘고 있습니다.",
        (
            "→ Yanbu 해외 선적 재개가 확인돼 송유관 회복이 실제 수출로 연결되기 시작했습니다."
            if exports_resumed
            else "→ 다만 송유관 내부 유량과 Yanbu 실제 선적은 다릅니다. 선적 재개 확인 전 수출 정상화로 단정하지 않습니다."
        ),
        "→ 7 Mbd 명목능력의 80%는 5.6 Mbd입니다. 80% 초과라면 최소 이 수준을 넘어선 것으로 볼 수 있습니다.",
        "",
        "[다음 확인]",
        "유량          80% → 90% → 95% · 실제 Mbd",
        "수출          Yanbu 선적량 · 홍해 수출 가능 물량 · 사우디 국내 정유 투입량",
        "위험          송유관 재공격 · Bab el-Mandeb 통항 · 보험·VLCC 운임",
        "",
        "[근거]",
    ])
    for row in news_rows[:3]:
        published = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).astimezone(KST)
        lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d %H:%M KST} · {_news_title_ko(row)}")
        if row.link:
            lines.append(f"원문: {row.link}")
    lines.extend([
        "",
        "[주의]",
        "명목 최대능력 7 Mbd와 실제 지속가능 처리량은 다를 수 있으므로, 가동률·실제 선적량을 함께 확인합니다.",
    ])
    return "\n".join(lines).strip() + "\n"


def _build_saudi_osp_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None,
) -> str:
    m = _extract_saudi_osp_metrics(news_rows)
    month = str(m.get("delivery_month") or "해당 월")
    light = m.get("asia_light")
    light_delta = m.get("asia_light_delta")
    medium = m.get("asia_medium")
    medium_delta = m.get("asia_medium_delta")
    heavy = m.get("asia_heavy")
    heavy_delta = m.get("asia_heavy_delta")
    europe_delta = m.get("europe_delta")
    widest = bool(m.get("widest_since_2020"))

    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[한눈에]",
    ]
    if light is not None:
        line = f"{month} Arab Light  Oman/Dubai 평균 대비 {float(light):+.2f}달러/배럴"
        if light_delta is not None:
            line += f" · 전월 대비 {float(light_delta):+.2f}달러"
        lines.append(line)
    if medium is not None and heavy is not None:
        medium_text = f"{float(medium):+.2f}"
        heavy_text = f"{float(heavy):+.2f}"
        if medium_delta is not None and heavy_delta is not None:
            lines.append(
                f"중·중질유      Arab Medium {medium_text} · Arab Heavy {heavy_text}달러/배럴 "
                f"· 둘 다 전월 대비 {float(medium_delta):+.0f}달러"
            )
        else:
            lines.append(f"중·중질유      Arab Medium {medium_text} · Arab Heavy {heavy_text}달러/배럴")
    if europe_delta is not None:
        lines.append(f"지역 차별화    서북유럽 전월 대비 +{float(europe_delta):.0f}달러 · 미국 동결")
    if widest:
        lines.append("역사 비교      Arab Light 아시아 할인폭 2020년 6월 이후 최대")

    if fx is not None and light is not None:
        krw_diff = abs(float(light)) * fx.price
        lines.append(f"원화 환산      Arab Light 할인폭 약 {krw_diff:,.0f}원/배럴")
    if oil is not None:
        direction = "↓" if oil.change < 0 else "↑" if oil.change > 0 else "→"
        lines.append(f"Brent         USD {oil.price:.2f} · {oil.change_pct:+.2f}% {direction}")

    lines.extend([
        "",
        "[핵심]",
        "아시아에만 큰 폭으로 가격 차등을 낮춘 것은 물량 회복 국면에서 시장점유율을 방어하고 높은 운송비를 일부 상쇄하려는 신호로 해석할 수 있습니다.",
        "→ 다만 '-5달러'는 원유의 절대가격이 아니라 Oman/Dubai 기준 대비 공식판매가격 차등입니다.",
        "→ 유럽은 인상·미국은 동결이라 글로벌 수요 붕괴 신호로 단순 해석하면 안 됩니다.",
        "",
        "[한국 전이]",
        "정유          사우디 장기계약 원유의 기준 차등 하락은 아시아 정유사 원료비에 우호적",
        "운임          높은 VLCC·보험 비용이 실제 도착원가 절감폭을 깎을 수 있음",
        "제품          실제 이익은 경유·항공유 정제마진과 제품 수출가격까지 함께 확인",
        "",
        "[다음 확인]",
        "사우디        다음 월 Arab Light·Medium·Heavy OSP와 월간 변화",
        "아시아        Oman/Dubai 현물차익 · Saudi term nomination · VLCC 운임",
        "지역차        아시아 인하가 유럽·미국으로 확산되는지 여부",
        "실물          호르무즈 통과량 · East-West Pipeline · 오만만 선박 간 이송",
        "",
        "[근거]",
    ])
    for row in news_rows[:3]:
        published = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).astimezone(KST)
        lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d %H:%M KST} · {_news_title_ko(row)}")
        if row.link:
            lines.append(f"원문: {row.link}")
    lines.extend([
        "",
        "[주의]",
        "OSP는 장기계약 원유의 벤치마크 대비 가격 차등입니다. 사우디 원유 자체를 배럴당 5달러에 판매한다는 뜻이 아닙니다.",
        "이번 11월 수치는 Reuters 보도와 Aramco 성명을 전달한 Argaam 자료를 교차 확인했습니다.",
    ])
    return "\n".join(lines).strip() + "\n"


def _build_ex_iran_prewar_alert_body(
    news_rows: list[NewsItem], oil: Quote | None, current: dt.datetime, fx: Quote | None,
) -> str:
    m = _extract_ex_iran_prewar_metrics(news_rows)
    crude = float(m.get("current_mbd") or 0.0)
    hormuz = float(m.get("hormuz_mbd") or 0.0)
    hormuz_pct = float(m.get("hormuz_pct") or 0.0)
    bypass = float(m.get("bypass_pct") or 0.0)
    prewar_bypass = float(m.get("prewar_bypass_pct") or 0.0)
    sts = m.get("sts_pct")

    prewar_hormuz_mbd = crude * (1.0 - prewar_bypass / 100.0) if crude and prewar_bypass else None
    current_bypass_mbd = crude * bypass / 100.0 if crude and bypass else None
    prewar_bypass_mbd = crude * prewar_bypass / 100.0 if crude and prewar_bypass else None
    hormuz_gap_mbd = prewar_hormuz_mbd - hormuz if prewar_hormuz_mbd is not None and hormuz else None
    bypass_gain_mbd = current_bypass_mbd - prewar_bypass_mbd if current_bypass_mbd is not None and prewar_bypass_mbd is not None else None

    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[한눈에]",
        f"이란 제외 원유  {crude:.1f} Mbd · 전쟁 전 평균의 100%",
        f"호르무즈      {hormuz:.1f} Mbd · 전체의 {hormuz_pct:.0f}%",
        f"우회          {bypass:.0f}% · 전쟁 전 {prewar_bypass:.0f}%",
    ]
    if sts is not None:
        lines.append(f"선박 간 이송  호르무즈 통과 원유의 70% 초과")
    if hormuz_gap_mbd is not None and bypass_gain_mbd is not None:
        lines.append(
            f"구조 변화     호르무즈 약 {hormuz_gap_mbd:.1f} Mbd 감소 ↔ 우회 약 {bypass_gain_mbd:.1f} Mbd 증가"
        )

    market = []
    if oil is not None:
        direction = "↓" if oil.change < 0 else "↑" if oil.change > 0 else "→"
        market.append(f"Brent USD {oil.price:.2f} {oil.change_pct:+.2f}% {direction}")
    if fx is not None:
        won = "약세" if fx.change > 0 else "강세" if fx.change < 0 else "보합"
        market.append(f"원·달러 {fx.price:,.2f}원 {fx.change_pct:+.2f}% · 원화 {won}")
    if market:
        lines.append("시장          " + " | ".join(market))

    lines.extend([
        "",
        "[핵심]",
        "원유 총량은 이란 제외 기준 전쟁 전 수준까지 회복했지만 운송 경로는 아직 정상화되지 않았습니다.",
        "→ 원유 공급 정상화와 호르무즈·운임·보험 정상화를 같은 의미로 보면 안 됩니다.",
        "",
        "[다음 확인]",
        "총량          이란 제외 16.5 Mbd 유지·상향 여부",
        "호르무즈      60% → 70% → 전쟁 전 83% 회복 여부",
        "우회          40% → 30% → 전쟁 전 17% 정상화 여부",
        "물류          선박 간 이송 비중 · VLCC 회전주기 · 보험료",
        "이란          약 1.7 Mbd 전쟁 전 수출분 복귀 여부",
        "",
        "[근거]",
    ])
    for row in news_rows[:2]:
        published = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).astimezone(KST)
        lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d %H:%M KST} · {_news_title_ko(row)}")
        if row.link:
            lines.append(f"원문: {row.link}")
    lines.extend([
        "",
        "[주의]",
        "이 수치는 이란을 제외한 걸프 원유 기준이며, Reuters의 2월 단일월 19.513 Mbd 비교와 분모가 다릅니다.",
    ])
    return "\n".join(lines).strip() + "\n"


def _build_sts_compact_alert_body(
    news_rows: list[NewsItem],
    oil: Quote | None,
    current: dt.datetime,
    fx: Quote | None,
    metrics: dict[str, object],
) -> str:
    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[한눈에]",
        "원유 공급     회복 ↑",
        "물류 효율     병목 심화 ↓",
        (
            f"GoO STS       {float(metrics['current_mbd']):.1f} Mbd · "
            f"전쟁 후 평균 {float(metrics['since_war_mbd']):.1f} · "
            f"2025 평균 {float(metrics['baseline_2025_mbd']):.2f}"
        ),
    ]
    if metrics.get("vs_war_avg") is not None and metrics.get("vs_2025_avg") is not None:
        lines.append(
            f"현재 강도     전쟁 후 평균의 {float(metrics['vs_war_avg']):.1f}배 · "
            f"2025 평균의 {float(metrics['vs_2025_avg']):.0f}배"
        )
    if metrics.get("vlcc_low") is not None:
        lines.append(
            f"VLCC 수요     Saudi +{float(metrics['saudi_increment_mbd']):.0f} Mbd 처리 시 "
            f"+{int(metrics['vlcc_low'])}~{int(metrics['vlcc_high'])}척"
        )

    market_bits: list[str] = []
    if oil is not None:
        direction = "↓" if oil.change < 0 else "↑" if oil.change > 0 else "→"
        market_bits.append(f"Brent USD {oil.price:.2f} · {oil.change_pct:+.2f}% {direction}")
    if fx is not None:
        won = "약세" if fx.change > 0 else "강세" if fx.change < 0 else "보합"
        market_bits.append(f"원·달러 {fx.price:,.2f}원 · {fx.change_pct:+.2f}% · 원화 {won}")
    if market_bits:
        lines.append("시장          " + " | ".join(market_bits))

    lines.extend([
        "",
        "[핵심 의미]",
        "원유는 회복 중이지만 정상 항로 복귀가 아니라 GoO STS 우회입니다.",
        "→ 유가 하방 가능 / VLCC 운임·물류비 상방 가능 · 수출 회복 ≠ 물류 정상화",
        "",
        "[한국 전이]",
    ])
    if oil is not None and fx is not None:
        if oil.change < 0 and fx.change <= 0:
            lines.append("현재          유가 ↓ + 원화 강세/안정 → 수입물가·에너지 원가·금리 부담 완화")
        elif oil.change < 0 and fx.change > 0:
            lines.append("현재          유가 ↓ + 원화 약세 → 수입원가 완화 효과 일부 상쇄")
        elif oil.change > 0 and fx.change > 0:
            lines.append("현재          유가 ↑ + 원화 약세 → 수입물가·금리·기업 원가 부담 확대")
        else:
            lines.append("현재          유가·환율 신호 엇갈림 → 업종별 실적 영향 차별화")
    elif oil is not None:
        lines.append("현재          유가 방향 확인 · 원·달러 검증값 부재로 국내 전이 숫자 판정 보류")
    else:
        lines.append("현재          유가·원·달러 동시 검증 부재 · 국내 전이는 정성 판단만 유지")

    if fx is not None and fx.change < 0:
        lines.append("실적          원화 강세는 달러 매출 환산에 부담 · 유가 하락은 항공·전력/가스·운송·석유화학 원가에 완화")
    elif fx is not None and fx.change > 0:
        lines.append("실적          원화 약세는 달러 매출 환산에 우호적 · 원가 민감 업종은 수입비용 부담 확인")
    else:
        lines.append("실적          달러 매출 수출기업과 항공·전력/가스·운송·석유화학 원가 민감 업종을 분리 확인")
    lines.append("다음          원·달러 → 수입물가/CPI → 국고채 금리 → 3분기 실적 가이던스")

    lines.extend([
        "",
        "[병목]",
        "핵심          Fujairah·Sohar 처리능력 · STS 슬롯/예인선/파일럿/검사 · VLCC 회전율",
        "확대 시       서인도 → 말레이시아로 이송거리 확대 · Kpler 최대 58척 시나리오",
        "",
        "[다음 체크]",
        "실물          호르무즈 통과량 · Saudi Gulf/Red Sea 선적 · GoO STS 7일 평균",
        "우회/시장     East-West 3.0→3.5→4.0 Mbd · Yanbu 선적 · VLCC 운임 · Brent · 원·달러",
        "한국          수입물가/CPI · 국고채 금리 · 3분기 기업 실적 가이던스",
        "",
        "[근거]",
    ])

    for row in news_rows[:2]:
        published = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).astimezone(KST)
        if "kpler" in normalize_text(row.source):
            lines.append(
                f"Kpler · 기준 {metrics['source_date']} · STS {float(metrics['current_mbd']):.1f} Mbd"
            )
        else:
            lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d %H:%M KST}")
        if row.link:
            lines.append(f"원문: {row.link}")

    lines.extend([
        "",
        "[주의]",
        "STS는 같은 배럴이 여러 번 이송될 수 있어 호르무즈 통과량·중동 전체 수출량과 합산하지 않습니다.",
        "정책 발언 처리: 실물 물량·통항 데이터 없이 '정상화'로 판정하지 않습니다.",
    ])
    return "\n".join(lines).strip() + "\n"


def _build_oil_flow_compact_alert_body(
    news_rows: list[NewsItem],
    oil: Quote | None,
    current: dt.datetime,
    fx: Quote | None,
) -> str:
    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[한눈에]",
        "실물          중동 원유 수출 회복 · 호르무즈 정상화는 아직 아님",
    ]

    market_bits: list[str] = []
    if oil is not None:
        direction = "↓" if oil.change < 0 else "↑" if oil.change > 0 else "→"
        market_bits.append(f"Brent USD {oil.price:.2f} · {oil.change_pct:+.2f}% {direction}")
    if fx is not None:
        won = "약세" if fx.change > 0 else "강세" if fx.change < 0 else "보합"
        market_bits.append(f"원·달러 {fx.price:,.2f}원 · {fx.change_pct:+.2f}% · 원화 {won}")
    if market_bits:
        lines.append("시장          " + " | ".join(market_bits))

    lines.extend(["", "[핵심]"])
    if oil is not None and fx is not None and oil.change > 0 and fx.change > 0:
        lines.append("원유 물량은 회복 중이지만 현재 시장가격은 반대로 상승 중입니다.")
        lines.append("→ 유가 ↑ + 원화 약세 → 한국 수입물가·에너지 원가·금리 부담 확대")
    elif oil is not None and fx is not None and oil.change < 0 and fx.change <= 0:
        lines.append("원유 회복과 시장가격 하락이 같은 방향입니다.")
        lines.append("→ 유가 ↓ + 원화 강세/안정 → 한국 수입원가·물가 부담 완화")
    elif oil is not None and fx is not None:
        lines.append("원유 회복과 유가·환율 신호가 엇갈립니다.")
        lines.append("→ 국내 영향은 원·달러와 정제품 가격까지 함께 확인")
    else:
        lines.append("원유는 다시 나오지만 정상 항로·운임까지 정상화된 것은 아닙니다.")

    lines.extend([
        "",
        "[다음 확인]",
        "실물          호르무즈 통과량 · 사우디 걸프/홍해 선적 · Yanbu·East-West Pipeline",
        "물류          오만만 선박 간 이송(STS) · VLCC 운임/가용선복 · 보험",
        "한국          원·달러 · 수입물가/CPI · 국고채 금리 · 기업 실적",
        "",
        "[근거]",
    ])
    for row in news_rows[:2]:
        published = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).astimezone(KST)
        lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d %H:%M KST}")
        if row.link:
            lines.append(f"원문: {row.link}")

    lines.extend([
        "",
        "[주의]",
        "수출 회복과 호르무즈·정제품·운임 정상화는 서로 다른 단계로 봅니다.",
    ])
    return "\n".join(lines).strip() + "\n"


def build_physical_flow_alert_body(
    kind: str,
    news_rows: list[NewsItem],
    oil: Quote | None,
    current: dt.datetime,
    fx: Quote | None = None,
) -> str:
    metrics = _extract_kpler_sts_metrics(news_rows)
    if kind == "venezuela_nabep_equipment":
        return _build_nabep_oct13_alert_body(news_rows, oil, current, fx)
    if kind == "venezuela_oil_investment":
        return _build_venezuela_oil_plan_alert_body(news_rows, oil, current, fx)
    if kind == "tankertrackers_7country_crude_mtd":
        return _build_tankertrackers_seven_country_alert_body(news_rows, oil, current, fx)
    if kind == "eia_weekly_stock_balance":
        return _build_eia_stock_body(news_rows,oil,current,fx)
    if kind == "iea_oct15_reserve_execution":
        return _build_iea_reserve_body(news_rows,oil,current,fx)
    if kind == "delek_tyler_dpa":
        return _build_delek_dpa_body(news_rows,oil,current,fx)
    if kind == "us_dpa_refinery_funding_oct22":
        return _build_doe_oct22_funding_body(news_rows,oil,current,fx)
    if kind == "eia_refining_crack_watch":
        return _build_eia_refining_alert_body(news_rows, oil, current, fx)
    if kind == "russia_diesel_supply_transition":
        return _build_russia_diesel_supply_alert_body(news_rows, oil, current, fx)
    if kind == "saudi_bypass_investment":
        return _build_saudi_bypass_investment_alert_body(news_rows, oil, current, fx)
    if kind == "crude_product_divergence":
        return _build_crude_product_gap_alert_body(news_rows, oil, current, fx)
    if kind == "g7_reserve_release_agreement":
        return _build_g7_reserve_release_alert_body(news_rows, oil, current, fx)
    if kind == "eu_diesel_reserve_policy":
        return _build_eu_diesel_reserve_alert_body(news_rows, oil, current, fx)
    if kind == "us_diesel_export_policy":
        return _build_us_diesel_policy_alert_body(news_rows, oil, current, fx)
    if kind == "china_fuel_export_policy":
        return _build_china_fuel_export_policy_alert_body(news_rows, oil, current, fx)
    if kind == "hormuz_7day_diplomacy":
        return _build_hormuz_7day_alert_body(news_rows, oil, current, fx)
    if kind == "us_gulf_isaias_shutin":
        return _build_us_gulf_isaias_alert_body(news_rows, oil, current, fx)
    if kind == "saudi_asia_osp_change":
        return _build_saudi_osp_alert_body(news_rows, oil, current, fx)
    if kind == "ex_iran_crude_prewar_recovery":
        return _build_ex_iran_prewar_alert_body(news_rows, oil, current, fx)
    if kind == "oil_flow_recovery":
        return _build_oil_flow_compact_alert_body(news_rows, oil, current, fx)
    if kind == "east_west_pipeline_recovery":
        return _build_east_west_pipeline_alert_body(news_rows, oil, current, fx)
    if kind == "sts_reroute_expansion" and metrics:
        return _build_sts_compact_alert_body(news_rows, oil, current, fx, metrics)

    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        "[한눈에]",
    ]

    pipeline_rate, pipeline_yanbu = _extract_pipeline_rate(news_rows)
    pipeline_exports_resumed = _pipeline_exports_resumed(news_rows)
    regional = _extract_regional_export_metrics(news_rows)
    india_gulf = _extract_india_gulf_metrics(news_rows)

    if kind == "regional_export_recovery":
        current_mbd = regional.get("current_mbd")
        feb_mbd = regional.get("feb_mbd")
        hormuz_mbd = regional.get("hormuz_mbd")
        gap_mbd = regional.get("gap_mbd")
        recovery_pct = regional.get("recovery_pct")
        lines.append("중동 수출     전쟁 후 최고 수준")
        if current_mbd is not None:
            lines.append(f"핵심 수치     {current_mbd:.3f} Mbd · Reuters/Kpler")
        if hormuz_mbd is not None:
            lines.append(f"호르무즈      {hormuz_mbd:.3f} Mbd")
        if feb_mbd is not None and gap_mbd is not None:
            lines.append(f"비교          2월 {feb_mbd:.3f} Mbd보다 {gap_mbd:.3f} Mbd 낮음")
        if recovery_pct is not None:
            lines.append(f"회복률        2월 대비 {recovery_pct:.1f}%")
        lines.append("해석          잠정 선박추적치는 확인이 붙으며 수정될 수 있음")
    elif kind == "india_gulf_import_recovery":
        lines.append("인도 유입     걸프산 1.52 Mbd")
        lines.append("비교          6월 1.03 → 8월 1.18 → 9월 1.52 Mbd")
        lines.append("해석          아시아 실수요처까지 물량 회복이 연결되는지 확인")
    elif kind == "east_west_pipeline_recovery":
        if pipeline_rate is not None:
            lines.append(f"East-West     {pipeline_rate:.1f} Mbd")
            lines.append(f"vs 4Mbd      약 {pipeline_rate / 4.0 * 100:.0f}% 회복")
            lines.append(f"vs 7Mbd      명목 용량의 약 {pipeline_rate / 7.0 * 100:.0f}%")
        else:
            lines.append("East-West     재가동·유량 회복 확인")
        if pipeline_exports_resumed:
            lines.append("Yanbu 수출     재개 확인")
        elif pipeline_yanbu:
            lines.append("Yanbu         기사 내 직접 언급 · 선적 재개 여부 추가 확인")
        else:
            lines.append("Yanbu 수출     실제 선적 별도 확인 필요")
    elif kind == "sts_reroute_expansion" and metrics:
        lines.append("원유 공급     회복 ↑")
        lines.append("물류 효율     병목 심화 ↓")
        lines.append(
            f"GoO STS       {float(metrics['current_mbd']):.1f} Mbd · "
            f"전쟁 후 평균 {float(metrics['since_war_mbd']):.1f} · "
            f"2025 평균 {float(metrics['baseline_2025_mbd']):.2f}"
        )
        if metrics.get("vs_war_avg") is not None and metrics.get("vs_2025_avg") is not None:
            lines.append(
                f"현재 강도     전쟁 후 평균의 {float(metrics['vs_war_avg']):.1f}배 · "
                f"2025 평균의 {float(metrics['vs_2025_avg']):.0f}배"
            )
        if metrics.get("vlcc_low") is not None:
            lines.append(
                f"VLCC 수요     Saudi +{float(metrics['saudi_increment_mbd']):.0f} Mbd 처리 시 "
                f"+{int(metrics['vlcc_low'])}~{int(metrics['vlcc_high'])}척"
            )
        lines.append(f"기준일        {metrics['source_date']} · Kpler")
    else:
        lines.append(f"변화          {EVENT_LABELS[kind]}")

    if oil is not None:
        direction = "↓" if oil.change < 0 else "↑" if oil.change > 0 else "→"
        lines.append(
            f"Brent         USD {oil.price:.2f}/배럴 · {oil.change_pct:+.2f}% {direction}"
        )
    if fx is not None:
        won = "약세" if fx.change > 0 else "강세" if fx.change < 0 else "보합"
        lines.append(
            f"원·달러       {fx.price:,.2f}원 · {fx.change_pct:+.2f}% · 원화 {won}"
        )

    lines.extend(["", "[핵심 의미]"])
    if kind == "regional_export_recovery":
        current_mbd = regional.get("current_mbd")
        feb_mbd = regional.get("feb_mbd")
        gap_mbd = regional.get("gap_mbd")
        recovery_pct = regional.get("recovery_pct")
        lines.append("중동 주요 산유국의 원유 수출이 전쟁 이후 최고 수준으로 올라왔습니다.")
        if current_mbd is not None and feb_mbd is not None and gap_mbd is not None:
            lines.append(
                f"→ 최신 Reuters/Kpler 잠정치 {current_mbd:.3f} Mbd · "
                f"2월 {feb_mbd:.3f} Mbd보다 {gap_mbd:.3f} Mbd 낮습니다."
            )
        if recovery_pct is not None:
            lines.append(
                f"→ 현재 회복률은 2월 대비 {recovery_pct:.1f}%입니다. "
                "최근 14일 선박 데이터는 확인이 붙으며 상향 수정될 수 있습니다."
            )
        lines.append("→ 따라서 고정 숫자를 재사용하지 않고 매 실행 최신 잠정치를 다시 읽습니다.")
    elif kind == "india_gulf_import_recovery":
        lines.extend([
            "걸프산 원유가 인도 같은 최종 수요처까지 다시 도착하는 흐름이 강해지고 있습니다.",
            "→ 6월 1.03 → 8월 1.18 → 9월 1.52 Mbd로 회복했습니다.",
            "→ 다만 2025 평균 2.24 Mbd보다 낮아 완전 정상화는 아닙니다.",
        ])
    elif kind == "east_west_pipeline_recovery":
        lines.extend([
            "East-West Pipeline 유량 회복은 호르무즈를 우회하는 Red Sea 공급축이 되살아나는 신호입니다.",
            "→ 3.5Mbd가 확인되면 Reuters가 언급한 전쟁 전후 우회 운송 약 4Mbd의 약 88% 수준입니다.",
            (
                "→ Yanbu 해외 선적 재개가 확인돼 송유관 회복이 실제 수출로 연결되기 시작했습니다."
                if pipeline_exports_resumed
                else "→ 다만 송유관 내부 유량과 Yanbu 실제 선적은 다릅니다. 선적 재개 확인 전 수출 정상화로 단정하지 않습니다."
            ),
        ])
    elif kind == "oil_flow_recovery":
        lines.extend([
            "원유는 다시 시장에 나오고 있습니다.",
            "다만 호르무즈가 전쟁 이전처럼 정상화됐다는 뜻은 아닙니다.",
            "→ 공급량 회복은 유가 하방, 우회 물류 지속은 운임 상방 요인입니다.",
        ])
    else:
        lines.extend([
            "원유는 다시 나오지만 정상 항로 회복이 아니라 GoO STS 우회로 빼내는 중입니다.",
            "→ 유가에는 하방 압력, VLCC 운임·물류비에는 상방 압력이 동시에 생길 수 있습니다.",
            "→ '수출 회복'과 '물류 정상화'를 같은 의미로 보면 안 됩니다.",
        ])

    lines.extend(["", "[한국 전이]"])
    if oil is not None and fx is not None:
        if oil.change < 0 and fx.change <= 0:
            lines.append("유가 ↓ + 원화 강세/안정 → 수입물가·에너지 원가·금리 부담 완화 방향")
        elif oil.change < 0 and fx.change > 0:
            lines.append("유가 ↓ 하지만 원화 약세 → 국내 수입원가 완화 속도는 느려질 수 있음")
        elif oil.change > 0 and fx.change > 0:
            lines.append("유가 ↑ + 원화 약세 → 수입물가·금리·기업 원가 부담이 동시에 커지는 조합")
        else:
            lines.append("유가·환율 신호가 엇갈림 → 국내 실적 영향은 업종별로 갈릴 가능성")
    elif oil is not None:
        lines.append("유가 방향은 확인됐지만 원·달러 검증값이 없어 국내 환율 전이는 숫자 판정 보류")
    else:
        lines.append("유가·원·달러 동시 검증이 없어 국내 전이는 정성 판단만 유지")

    lines.extend([
        "실적 시즌    달러 매출 비중이 큰 수출기업은 원화 약세가 원화 환산 매출에 우호적일 수 있음",
        "원가 민감    항공·전력/가스·운송·석유화학 등은 유가·달러 동반 상승 시 비용 부담 확대",
        "금리 경로    고유가·원화 약세가 수입물가를 끌어올리면 한국은행의 완화 여지가 줄 수 있음",
        "다음 확인    원·달러 → 수입물가/CPI → 국고채 금리 → 3분기 실적 가이던스",
    ])

    lines.extend(["", "[병목]"])
    if kind == "regional_export_recovery":
        lines.extend([
            "1) 호르무즈 실제 통과량이 회복세를 유지하는지",
            "2) Ras Tanura·Yanbu 양쪽 선적이 동시에 유지되는지",
            "3) GoO STS 비용과 VLCC 운임이 낮아지는지",
            "4) 이란·후티 공격 재개로 우회망이 다시 흔들리는지",
        ])
    elif kind == "india_gulf_import_recovery":
        lines.extend([
            "1) 인도 도착 기준 1.52 Mbd가 월말까지 유지되는지",
            "2) Iraq·UAE·Kuwait·Saudi 물량 회복이 지속되는지",
            "3) STS·운임·보험 비용이 구매단가를 다시 끌어올리는지",
            "4) 러시아산 감소를 걸프산이 얼마나 대체하는지",
        ])
    elif kind == "east_west_pipeline_recovery":
        lines.extend([
            "1) 손상 펌핑스테이션 우회·복구 안정성",
            "2) Yanbu 저장탱크 재충전",
            "3) Yanbu 실제 탱커 선적 재개",
            "4) Red Sea·Bab el-Mandeb 통항 위험",
        ])
    elif kind == "sts_reroute_expansion":
        lines.extend([
            "1) Fujairah·Sohar 육상 지원능력 한계",
            "2) STS 작업 슬롯·예인선·파일럿·검사 처리능력",
            "3) VLCC 회전율 저하",
            "4) 한계 초과 시 서인도 → 말레이시아로 이송거리 확대",
            "Kpler 시나리오: 말레이시아까지 밀리면 최대 58척 수준의 VLCC가 필요할 수 있음",
        ])
    else:
        lines.extend([
            "1) 호르무즈 실제 통과량",
            "2) Ras Tanura 선적 지속 여부",
            "3) Yanbu·East-West Pipeline 복구 속도",
            "4) 보험·VLCC 운임",
        ])

    lines.extend(["", "[다음 체크]"])
    lines.extend([
        "호르무즈 실제 통과량",
        "Saudi Gulf / Red Sea 선적량",
        "GoO STS 7일 평균과 신규 최고치",
        "East-West Pipeline 유량 3.0 → 3.5 → 4.0 Mbd",
        "Yanbu 실제 선적 재개",
        "Fujairah·Sohar 병목",
        "VLCC 운임·가용선복",
        "Brent",
        "원·달러",
        "한국 수입물가·CPI·국고채 금리",
        "3분기 기업 실적 가이던스",
    ])

    lines.extend(["", "[근거]"])
    for row in news_rows[:3]:
        published = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).astimezone(KST)
        if "kpler" in normalize_text(row.source) and metrics:
            lines.append(
                f"Kpler · STS {float(metrics['current_mbd']):.1f} Mbd 기록 · "
                f"전쟁 후 평균 {float(metrics['since_war_mbd']):.1f} · "
                f"2025 평균 {float(metrics['baseline_2025_mbd']):.2f}"
            )
        else:
            lines.append(f"{_source_name_ko(row.source)} · {published:%m-%d %H:%M KST} · {_news_title_ko(row)}")
        if row.link:
            lines.append(f"원문: {row.link}")

    lines.extend(["", "[주의]"])
    lines.append("STS는 같은 배럴이 여러 번 이송될 수 있어 호르무즈 통과량·중동 전체 수출량과 합산하지 않습니다.")
    lines.append("정책 발언 처리: 대통령·정부 발언은 참고만 하고, 실물 물량·통항 데이터 없이 '정상화'로 판정하지 않습니다.")

    return "\n".join(lines).strip() + "\n"



def build_alert_body(
    kind: str,
    news_rows: list[NewsItem],
    us2y: Quote,
    dxy: Quote,
    oil: Quote | None,
    current: dt.datetime,
) -> str:
    lines = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"),
        "",
        f"확정 사건: {EVENT_LABELS[kind]}",
        "교차 확인:",
    ]
    for row in news_rows[:3]:
        published = dt.datetime.fromtimestamp(row.published_epoch, tz=UTC).astimezone(KST)
        lines.append(f"- {_source_name_ko(row.source)} · {published:%m-%d %H:%M KST} · {_news_title_ko(row)}")
    lines.extend(
        [
            "",
            "시장 확인:",
            fmt_quote_line(us2y),
            fmt_quote_line(dxy),
        ]
    )
    if oil is not None:
        lines.append(fmt_quote_line(oil))
    lines.extend(
        [
            "",
            "주식시장 의미:",
            "- 돈 버는 능력: 유가·운임 완화 시 항공·화학·운송 원가에는 우호적이고 정유·방산 위험프리미엄에는 역풍입니다.",
            "- 할인율: 미국 2년물과 달러가 함께 내려 성장주·고베타 자산의 할인율 부담이 낮아지는 방향입니다.",
            "- 수급: 지정학적 위험회피 포지션의 되돌림과 외국인 위험자산 재유입 가능성이 커집니다.",
            "- 시간표: 합의 이행, 공격 재개 여부, 선박 통행량의 지속성을 추가 확인해야 합니다.",
            "",
            "실패 경로: 합의 파기·공격 재개·통항 재차 차질 또는 2년물·달러 반등이 나타나면 완화 신호가 되돌려질 수 있습니다.",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def write_summary(lines: list[str]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    SUMMARY_PATH.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")


def create_test_alert(current: dt.datetime) -> None:
    TITLE_PATH.write_text("이란·호르무즈 시장 전환 Telegram 연결 시험\n", encoding="utf-8")
    BODY_PATH.write_text(
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST")
        + "\n\n@hs8879887988798879_bot 연결 시험입니다. 실제 조건 알림이 아닙니다.\n",
        encoding="utf-8",
    )
    ALERT_JSON_PATH.write_text(
        json.dumps({"test_mode": True, "created_at_kst": current.astimezone(KST).isoformat()}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    write_summary(["# 이란·호르무즈 시장 전환 감시", "Telegram 연결 시험 메시지를 생성했습니다."])


def run_monitor(current: dt.datetime) -> int:
    clean_outputs()
    if os.getenv("TELEGRAM_TEST", "false").lower() == "true":
        create_test_alert(current)
        return 0

    state = load_state()
    if maybe_create_oil_treasury_signal(current, state):
        return 0
    news_items, news_errors = fetch_news(current)
    confirmed_candidates = confirm_events(news_items)
    # Audit event selection and public-source failures without Telegram secrets or token logs.
    print(f"monitor_news_count={len(news_items)} candidate_kinds={[kind for kind, _ in confirmed_candidates]}")
    for issue in news_errors:
        if any(v in issue for v in (
            "중국 Reuters", "호르무즈 신화통신", "허리케인 공식 MMA",
            "사우디 Aramco 공식 RSS", "TankerTrackers 월중 7개국",
            "IEA 10월 15일 비축유 집행", "Delek 부통령 증설 발표",
            "EIA 주간 원유·정제품 재고",
        )):
            print(f"public_source_diagnostic={issue[:300]}")
    if not confirmed_candidates:
        lines = [
            "# 이란·호르무즈 시장 전환 감시",
            current.astimezone(KST).strftime("확인 시각: %Y-%m-%d %H:%M KST"),
            f"신뢰 매체 후보 기사: {len(news_items)}건",
            "결과: 동일 사건을 확인한 신뢰 자료 2곳이 없어 알리지 않음",
        ]
        if news_errors:
            lines.append(f"조회 오류: {len(news_errors)}개 피드")
        write_summary(lines)
        return 0

    selected, duplicate_labels = select_unalerted_event(
        state, confirmed_candidates, current
    )

    if selected is None:
        write_summary(
            [
                "# 이란·호르무즈 시장 전환 감시",
                current.astimezone(KST).strftime("확인 시각: %Y-%m-%d %H:%M KST"),
                "결과: 확인된 사건은 모두 최근에 이미 알린 동일 단계여서 중복 발송하지 않음",
                *[f"- 중복: {label}" for label in duplicate_labels],
            ]
        )
        return 0

    kind, news_rows, current_event_id = selected

    market_errors: list[str] = []
    quotes: dict[str, Quote] = {}
    for key in ("us2y", "dxy", "wti", "brent", "usdkrw"):
        try:
            quotes[key] = fetch_quote(SYMBOLS[key])
        except Exception as exc:
            market_errors.append(f"{key}: {exc}")

    max_age_minutes = int(os.getenv("IRAN_HORMUZ_MARKET_MAX_AGE_MINUTES", "240"))

    physical_kinds = {
        "oil_flow_recovery",
        "sts_reroute_expansion",
        "ex_iran_crude_prewar_recovery",
        "tankertrackers_7country_crude_mtd",
        "venezuela_oil_investment",
        "venezuela_nabep_equipment",
        "saudi_asia_osp_change",
        "east_west_pipeline_recovery",
        "saudi_bypass_investment",
        "regional_export_recovery",
        "crude_product_divergence",
        "eia_refining_crack_watch",
        "eia_weekly_stock_balance",
        "iea_oct15_reserve_execution",
        "delek_tyler_dpa",
        "us_dpa_refinery_funding_oct22",
        "g7_reserve_release_agreement",
        "eu_diesel_reserve_policy",
        "us_diesel_export_policy",
        "russia_diesel_supply_transition",
        "china_fuel_export_policy",
        "hormuz_7day_diplomacy",
        "us_gulf_isaias_shutin",
        "india_gulf_import_recovery",
    }
    if kind in physical_kinds:
        oil = None
        for key in ("brent", "wti"):
            candidate = quotes.get(key)
            if candidate is not None and quote_is_fresh(candidate, current, max_age_minutes):
                oil = candidate
                break
        fx = quotes.get("usdkrw")
        if fx is not None and not quote_is_fresh(fx, current, max_age_minutes):
            fx = None
        body = build_physical_flow_alert_body(kind, news_rows, oil, current, fx)
        body = enhance_physical_oil_alert(kind, body, oil)
        if kind == "venezuela_nabep_equipment":
            title = "베네수엘라 NABEP 시추장비 도착·투자 이행"
        elif kind == "venezuela_oil_investment":
            title = "베네수엘라 5년 석유투자·실제 집행 단계"
        elif kind == "tankertrackers_7country_crude_mtd":
            title = "중동 7개국 원유수출 월중 회복·정제품 병목"
        elif kind == "eia_refining_crack_watch":
            title = "미국 정제마진·정유사 이익 병목 변화"
        elif kind == "eia_weekly_stock_balance":
            title = "미국 전략비축유·상업용 원유·정제품 주간 변화"
        elif kind == "iea_oct15_reserve_execution":
            title = "IEA 비축유 잔여 방출·경유 우선 집행"
        elif kind == "delek_tyler_dpa":
            title = "Delek 타일러 정유공장 DPA 증설 계획"
        elif kind == "us_dpa_refinery_funding_oct22":
            title = "미국 DPA 정유시설 지원금 최대 1억5,000만 달러"
        elif kind == "crude_product_divergence":
            title = "중동 원유 회복·정제품 병목 변화"
        elif kind == "g7_reserve_release_agreement":
            title = "G7 경유·원유 전략비축유 방출 합의"
        elif kind == "eu_diesel_reserve_policy":
            title = "EU 경유 전략비축유 방출 변화"
        elif kind == "us_diesel_export_policy":
            title = "미국 디젤 수출정책 변화"
        elif kind == "russia_diesel_supply_transition":
            title = "러시아 경유 공급 합의·제재·실물 검증"
        elif kind == "saudi_bypass_investment":
            title = "사우디 신규 우회 송유관 투자 단계 변화"
        elif kind == "china_fuel_export_policy":
            title = "중국 정제품 수출정책 변화"
        elif kind == "hormuz_7day_diplomacy":
            title = "호르무즈 7일 이내 재개방 제안·미국 의견 검토"
        elif kind == "us_gulf_isaias_shutin":
            title = "미국 허리케인 원유생산 임시 중단 변화"
        elif kind == "oil_flow_recovery":
            title = "중동 원유 흐름 변화"
        elif kind == "ex_iran_crude_prewar_recovery":
            title = "걸프 원유 전쟁 전 수준 회복·우회 구조 변화"
        elif kind == "saudi_asia_osp_change":
            title = "사우디 아시아 원유 공식판매가격(OSP) 변화"
        elif kind == "east_west_pipeline_recovery":
            title = "사우디 East-West Pipeline 회복"
        else:
            title = "중동 원유 흐름 회복·우회 물류 변화"
        alert = {
            "test_mode": False,
            "created_at_kst": current.astimezone(KST).isoformat(timespec="seconds"),
            "event_kind": kind,
            "event_label": EVENT_LABELS[kind],
            "event_id": current_event_id,
            "news": [asdict(row) for row in news_rows],
            "market": {
                "oil": asdict(oil) if oil else None,
                "usdkrw": asdict(fx) if fx else None,
            },
        }
        pending_state = build_pending_state(
            state, current_event_id, kind, current, alert["market"]
        )
        if kind == "eia_weekly_stock_balance":
            pending_state["alerted_events"] = {**(state.get("alerted_events") or {}), **pending_state["alerted_events"]}
        TITLE_PATH.write_text(title + "\n", encoding="utf-8")
        BODY_PATH.write_text(body, encoding="utf-8")
        ALERT_JSON_PATH.write_text(json.dumps(alert, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        PENDING_STATE_PATH.write_text(json.dumps(pending_state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        write_summary([
            "# 이란·호르무즈 시장 전환 감시",
            current.astimezone(KST).strftime("확인 시각: %Y-%m-%d %H:%M KST"),
            f"사건: {EVENT_LABELS[kind]}",
            "결과: 실물 원유 흐름 별도 Telegram 조건 충족",
        ])
        return 0

    us2y = quotes.get("us2y")
    dxy = quotes.get("dxy")
    if us2y is None or dxy is None:
        write_summary(
            [
                "# 이란·호르무즈 시장 전환 감시",
                current.astimezone(KST).strftime("확인 시각: %Y-%m-%d %H:%M KST"),
                f"사건: {EVENT_LABELS[kind]}",
                "결과: 미국 2년물 또는 달러인덱스 값을 확보하지 못해 알리지 않음",
                *market_errors,
            ]
        )
        return 0

    stale = [
        quote.label
        for quote in (us2y, dxy)
        if not quote_is_fresh(quote, current, max_age_minutes)
    ]
    if stale:
        write_summary(
            [
                "# 이란·호르무즈 시장 전환 감시",
                current.astimezone(KST).strftime("확인 시각: %Y-%m-%d %H:%M KST"),
                f"사건: {EVENT_LABELS[kind]}",
                f"결과: 시장 데이터가 오래됨({', '.join(stale)}) · 알리지 않음",
            ]
        )
        return 0

    if not market_confirms(us2y, dxy):
        write_summary(
            [
                "# 이란·호르무즈 시장 전환 감시",
                current.astimezone(KST).strftime("확인 시각: %Y-%m-%d %H:%M KST"),
                f"사건: {EVENT_LABELS[kind]}",
                fmt_quote_line(us2y),
                fmt_quote_line(dxy),
                "결과: 미국 2년물과 달러인덱스가 모두 전 거래일보다 낮지 않아 알리지 않음",
            ]
        )
        return 0

    oil = None
    for key in ("wti", "brent"):
        candidate = quotes.get(key)
        if candidate is not None and quote_is_fresh(candidate, current, max_age_minutes):
            oil = candidate
            break

    body = build_alert_body(kind, news_rows, us2y, dxy, oil, current)
    title = "이란·호르무즈 시장 전환 확인"
    alert = {
        "test_mode": False,
        "created_at_kst": current.astimezone(KST).isoformat(timespec="seconds"),
        "event_kind": kind,
        "event_label": EVENT_LABELS[kind],
        "event_id": current_event_id,
        "news": [asdict(row) for row in news_rows],
        "market": {
            "us2y": asdict(us2y),
            "dxy": asdict(dxy),
            "oil": asdict(oil) if oil else None,
        },
    }
    pending_state = build_pending_state(
        state, current_event_id, kind, current, alert["market"]
    )
    TITLE_PATH.write_text(title + "\n", encoding="utf-8")
    BODY_PATH.write_text(body, encoding="utf-8")
    ALERT_JSON_PATH.write_text(json.dumps(alert, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    PENDING_STATE_PATH.write_text(json.dumps(pending_state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_summary(
        [
            "# 이란·호르무즈 시장 전환 감시",
            current.astimezone(KST).strftime("확인 시각: %Y-%m-%d %H:%M KST"),
            f"사건: {EVENT_LABELS[kind]}",
            fmt_quote_line(us2y),
            fmt_quote_line(dxy),
            "결과: Telegram 전송 조건 충족",
        ]
    )
    return 0


def finalize_state() -> int:
    if not PENDING_STATE_PATH.exists():
        return 0
    if not TELEGRAM_CONFIRMED_PATH.exists():
        print("Telegram 전송 확인 파일이 없어 상태를 반영하지 않습니다.")
        return 0
    try:
        confirmed = json.loads(TELEGRAM_CONFIRMED_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        print("Telegram 전송 확인 파일 해석 실패")
        return 0
    if confirmed.get("status") != "confirmed":
        print("Telegram 전송이 확정되지 않아 상태를 반영하지 않습니다.")
        return 0
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(PENDING_STATE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"state_finalized=true message_id={confirmed.get('message_id')}")
    return 0



# JPMorgan global crude oil balance: dated broker estimates are not IEA facts.
# This feature adds no state file, workflow, Telegram route or schedule.
GLOBAL_OIL_SURPLUS_SOURCE_DATE = dt.date(2026, 11, 4)
GLOBAL_OIL_SURPLUS_MAX_REPORT_AGE_DAYS = 4
GLOBAL_OIL_SURPLUS_KIND = "jpm_global_oil_balance"
GLOBAL_OIL_SURPLUS_SOURCES = (
    ("Reuters", "reuters", "https://finance.yahoo.com/energy/articles/jpmorgan-says-rising-exports-weak-132755488.html"),
    ("Oil & Gas Journal", "oilgasjournal", "https://www.ogj.com/general-interest/economics-markets/news/55416618/jpmorgan-sees-global-oil-market-return-to-surplus"),
    ("MarketWatch", "marketwatch", "https://www.marketwatch.com/livecoverage/stock-market-today-dow-sp500-nasdaq-to-fall-blue-wave-midterm-ai-fall-treasury-yield-drops/card/oil-prices-tumble-yes-we-are-back-to-a-surplus-says-jpmorgan--Hr9SRSduz8l5sdzeehJN"),
)
GLOBAL_OIL_SURPLUS_QUERIES = (
    '"JPMorgan" "oil" "surplus" "million barrels" when:3d',
    '"JPMorgan" "global oil" "surplus" "bpd" when:3d',
    '"JPMorgan" "oil" "deficit" "million barrels" when:3d',
)
GLOBAL_OIL_SURPLUS_RSS_SOURCES = {
    "reuters": "reuters",
    "the wall street journal": "wsj",
    "wall street journal": "wsj",
    "bloomberg": "bloomberg",
    "oil & gas journal": "oilgasjournal",
    "s&p global commodity insights": "spglobal",
    "financial times": "ft",
}
GLOBAL_OIL_SURPLUS_IEA_OCT_URL = "https://www.iea.org/reports/oil-market-report-october-2026"
_ORIGINAL_IRAN_HORMUZ_RUN_MONITOR = run_monitor


def _oil_surplus_extract_pair(text: str) -> tuple[str, float] | None:
    """Use a value explicitly paired with its month, never a different month's value."""
    low = normalize_text(text)
    if not any(x in low for x in ("jpmorgan", "j.p. morgan", "jp morgan")):
        return None
    if not any(x in low for x in ("global oil", "world oil", "oil market", "oil surplus")):
        return None
    if not any(x in low for x in ("surplus", "excess supply", "oversupply")):
        return None
    numeric = r"([0-9]+(?:\.[0-9]+)?)\s*(?:million\s*(?:barrels\s*(?:per|a)\s*day|bpd|b/d)|mb/d|mbd|million\s*bpd)"
    # Newest observation first. Never permit a September figure to slide into
    # the October match across the intervening September month label.
    months = (("december","12"),("november","11"),("october","10"),("september","09"))
    for month, mon in months:
        patterns = (
            rf"{numeric}\s+(?:in|for|during)\s+{month}\b",
            rf"\b{month}\b.{{0,60}}?(?:surplus|oversupply).{{0,60}}?{numeric}",
            rf"\b{month}\b.{{0,60}}?{numeric}.{{0,35}}?(?:surplus|oversupply)",
            rf"(?:surplus|oversupply).{{0,75}}?{numeric}.{{0,22}}?\b{month}\b",
        )
        for expression in patterns:
            match = re.search(expression,low,flags=re.I)
            if match is not None:
                value = float(match.group(1))
                if 0.2 <= value <= 10.0:
                    return f"2026-{mon}",value
    return None

def _oil_surplus_direct_report(raw_html: str, publisher: str, url: str,
                               current: dt.datetime) -> dict:
    text = _visible_text(raw_html)
    if "jpmorgan" not in normalize_text(text) or "oil" not in normalize_text(text):
        raise RuntimeError("JPMorgan oil-balance report not identifiable")
    result = _oil_surplus_extract_pair(text)
    if result != ("2026-10", 1.4):
        raise RuntimeError("Nov 4 article does not explicitly support 2026-10 1.4 Mbd surplus")
    if not any(x in normalize_text(text) for x in ("nov. 4", "nov 4", "november 4", "november 04", "nov 04")):
        # OGJ independent source has date in web metadata but might omit text header.
        if publisher != "oilgasjournal":
            raise RuntimeError("JPMorgan report publication date not verified")
    return {
        "period": "2026-10",
        "surplus_mbd": 1.4,
        "publication_day": GLOBAL_OIL_SURPLUS_SOURCE_DATE.isoformat(),
        "publisher": publisher,
        "url": url,
        "source_type": "broker_estimate_quoted_in_media",
        "independent_of_iea": True,
    }


def _oil_surplus_rss_item(title: str, publisher: str,
                          published: dt.datetime, url: str) -> dict | None:
    key = GLOBAL_OIL_SURPLUS_RSS_SOURCES.get(normalize_text(publisher))
    if not key or not url.startswith("https://news.google.com/"):
        return None
    parsed = _oil_surplus_extract_pair(title)
    if parsed is None:
        return None
    period, value = parsed
    if published.date() <= GLOBAL_OIL_SURPLUS_SOURCE_DATE:
        return None
    return {
        "period": period, "surplus_mbd": value,
        "publication_day": published.date().isoformat(),
        "publisher": key, "url": url,
        "source_type": "RSS_headline_only",
        "independent_of_iea": True,
    }


def fetch_global_oil_surplus_reports(current: dt.datetime) -> tuple[list[dict], list[str]]:
    """Never construct a balance reading from a price change or a headline without quantities."""
    rows, failures = [], []
    age = (current.astimezone(UTC).date() - GLOBAL_OIL_SURPLUS_SOURCE_DATE).days
    if 0 <= age <= GLOBAL_OIL_SURPLUS_MAX_REPORT_AGE_DAYS:
        def _one_original(spec):
            label, publisher, url = spec
            try:
                raw = fetch_bytes(url, timeout=6, attempts=1).decode("utf-8", "replace")
                return _oil_surplus_direct_report(raw, publisher, url, current), None
            except Exception as exc:
                return None, f"{label}: {type(exc).__name__}: {str(exc)[:120]}"
        with ThreadPoolExecutor(max_workers=3) as pool:
            for row, error in pool.map(_one_original, GLOBAL_OIL_SURPLUS_SOURCES):
                if row is not None:
                    rows.append(row)
                elif error:
                    failures.append(error)
    def _one_feed(query):
        try:
            raw = fetch_bytes(google_news_url(query), timeout=4, attempts=1)
            root = ET.fromstring(raw)
            if root.tag != "rss" or root.find("channel") is None:
                raise RuntimeError("not a valid RSS channel")
            fresh = []
            for item in root.findall("./channel/item"):
                stamp = email.utils.parsedate_to_datetime(item.findtext("pubDate") or "")
                if stamp.tzinfo is None:
                    continue
                stamp = stamp.astimezone(UTC)
                if not dt.timedelta() <= current - stamp <= dt.timedelta(hours=72):
                    continue
                row = _oil_surplus_rss_item(
                    item.findtext("title") or "",
                    item.findtext("source") or "",
                    stamp, item.findtext("link") or "",
                )
                if row is not None:
                    fresh.append(row)
            return fresh, None
        except Exception as exc:
            return [], f"RSS {type(exc).__name__}: {str(exc)[:100]}"
    with ThreadPoolExecutor(max_workers=3) as pool:
        for collected, error in pool.map(_one_feed, GLOBAL_OIL_SURPLUS_QUERIES):
            rows.extend(collected)
            if error:
                failures.append(error)
    return rows, failures


def choose_global_oil_surplus_update(rows: list[dict], state: dict,
                                     current: dt.datetime) -> dict | None:
    by_claim = {}
    for r in rows:
        period = r.get("period", "")
        mbd = finite_number(r.get("surplus_mbd"))
        if not re.fullmatch(r"2026-(?:09|10|11|12)", str(period)) or mbd is None:
            continue
        if not 0.2 <= mbd <= 10:
            continue
        publication = dt.date.fromisoformat(r["publication_day"])
        if not 0 <= (current.astimezone(UTC).date()-publication).days <= 4:
            continue
        band = int(round(mbd*10))
        by_claim.setdefault((period,band),{}).setdefault(r["publisher"], r)
    candidates = []
    for (period,band), sources in by_claim.items():
        if len(sources) < 2:
            continue
        event_id=f"{GLOBAL_OIL_SURPLUS_KIND}:{period}:surplus_{band}00kbpd"
        if event_recently_alerted(state,event_id,current):
            continue
        latest=max(r["publication_day"] for r in sources.values())
        candidates.append((latest,period,band,event_id,list(sources.values())))
    if not candidates:
        return None
    _, period, band, event_id, evidence=sorted(candidates,key=lambda x:(x[0],x[2]),reverse=True)[0]
    return {"kind":GLOBAL_OIL_SURPLUS_KIND,"event_id":event_id,
            "period":period,"surplus_mbd":band/10,
            "sources":evidence[:3], "claim_source":"JPMorgan estimate via independent reporting"}


def build_global_oil_surplus_alert(item: dict, current: dt.datetime,
                                   fx: Quote | None = None) -> tuple[str,str,dict]:
    period, level = item["period"],item["surplus_mbd"]
    krw_suffix = (
        f" · 약 {round(94*fx.price):,}원/배럴(환율 {fx.price:,.2f}원/달러)"
        if fx is not None else " · 원화 환산: 검증된 최신 달러 환율 없음"
    )
    body = [
        current.astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M KST"), "",
        "[글로벌 원유 공급·수요 변화]",
        f"JP모건 추정      {period} 하루 {level:.1f}백만 배럴 공급 과잉",
        "확인 단계         독립 보도 최소 2곳의 JP모건 보고서 인용 · 실제 결산 아님",
    ]
    if period=="2026-10" and level==1.4:
        body.extend([
            "직전 비교         9월 과잉 110만 → 10월 과잉 140만 배럴/일(+30만)",
            "전년 비교         2025년 연평균 과잉 130만 배럴/일",
            "중동 수출         3월 980만 → 10월 2,070만 배럴/일",
            "중남미 원유         전년 동기 대비 공급 +150만 배럴/일",
            "글로벌 수요       전쟁 시작 이후 -330만 배럴/일(JP모건 추정)",
            "10월 원유 수입     4,490만 배럴/일 · 전년 동월 대비 +130만",
        ])
    body.extend([
        "", "[해석]",
        "실물 원유 수출 회복과 소비 감소가 동시에 공급 과잉 가능성을 높였습니다.",
        "JP모건의 원유 수급 추정과 경유·항공유 등 정제품 재고·공급 부족은 서로 별개입니다.",
        "국제에너지기구(IEA) 10월 14일 보고서는 2026년 말까지 공급 부족을 전망했습니다.",
        "→ 추정기관·기준기간의 차이가 커 글로벌 과잉을 확정 사실로 표현하지 않습니다.",
        "", "[가격·지정학적 프리미엄]",
        f"과거 JP모건 모형 추정  10월 27일 기준 Brent 적정가치 94달러/배럴{krw_suffix}",
        "이는 과거 참고 추정치이며 현재 적정가격 또는 확정 목표주가에 해당하지 않습니다.",
        "미·이란 휴전 기대와 원유 공급 과잉은 별개 요인으로 확인해야 합니다.",
        "", "[다음 확인]",
        "IEA 다음 월간 보고서와 JP모건 추정 변화·세계 육상재고·해상재고",
        "중동 실제 생산·수출, 중남미 생산, 글로벌 소비, 경유 재고·정제마진",
        "호르무즈 안전·유조선 운임·전쟁 위험보험·실제 휴전 합의 단계",
        "", "[근거 · 보도일]",
    ])
    for r in item["sources"]:
        body.append(f"{r['publisher']} · {r['publication_day']} · 원문: {r['url']}")
    body.append(f"IEA 공식 이견 · 2026-10-14 · 원문: {GLOBAL_OIL_SURPLUS_IEA_OCT_URL}")
    text="\n".join(body).strip()+"\n"
    headline = (
        "JP모건 글로벌 원유 공급 과잉 확대"
        if period=="2026-10" and level==1.4
        else "JP모건 글로벌 원유 수급 추정 변화"
    )
    return headline,text,{
        "event_kind":GLOBAL_OIL_SURPLUS_KIND,
        "event_id":item["event_id"],
        "report_period":period,
        "surplus_mbd":level,
        "provenance":"JPMorgan estimate in multiple authored media reports",
        "reported_not_official_balance":True,
        "iea_october_deficit_contrast":True,
        "fair_value_date":"2026-10-27",
        "sources":item["sources"],
    }


def _global_oil_surplus_run_monitor(current: dt.datetime) -> int:
    if os.getenv("TELEGRAM_TEST","false").lower()=="true":
        return _ORIGINAL_IRAN_HORMUZ_RUN_MONITOR(current)
    state = load_state()
    incoming, errors = fetch_global_oil_surplus_reports(current)
    selected = choose_global_oil_surplus_update(incoming,state,current)
    result = _ORIGINAL_IRAN_HORMUZ_RUN_MONITOR(current)
    if result != 0:
        return result
    if selected is None:
        print(f"oil_surplus_watch reports={len(incoming)} source_errors={len(errors)} new_signal=false")
        return result
    fx = None
    try:
        candidate = fetch_quote(SYMBOLS["usdkrw"])
        if quote_is_fresh(candidate,current,240):
            fx = candidate
    except Exception as exc:
        print(f"oil_surplus_fx_unavailable={type(exc).__name__}")
    title, body, metadata = build_global_oil_surplus_alert(selected,current,fx)
    existing_body = BODY_PATH.read_text(encoding="utf-8") if BODY_PATH.exists() else ""
    existing_title = TITLE_PATH.read_text(encoding="utf-8") if TITLE_PATH.exists() else ""
    if existing_body:
        merged_body = existing_body.rstrip()+"\n\n"+body
        # Existing Telegram send step has an absolute 4096-character HTML cap.
        if len(merged_body)>3200:
            print("oil_surplus_watch existing alert too long; preserve existing alert and defer new balance item")
            return result
        body=merged_body
        title=existing_title.strip()
        old_meta = json.loads(ALERT_JSON_PATH.read_text(encoding="utf-8"))
        metadata={**old_meta,"additional_global_oil_balance":metadata}
        pending=json.loads(PENDING_STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(pending,dict) or not isinstance(pending.get("alerted_events"),dict):
            raise RuntimeError("previous oil event pending state unavailable")
    else:
        pending=build_pending_state(
            state,selected["event_id"],GLOBAL_OIL_SURPLUS_KIND,current,
            {"global_oil_balance":metadata},
        )
    alerted=dict(pending.get("alerted_events") or {})
    alerted[selected["event_id"]]=current.astimezone(KST).isoformat(timespec="seconds")
    pending["alerted_events"]=alerted
    if not existing_body:
        pending["last_event_id"]=selected["event_id"]
        pending["last_event_kind"]=GLOBAL_OIL_SURPLUS_KIND
    pending["last_alert_at_kst"]=current.astimezone(KST).isoformat(timespec="seconds")
    TITLE_PATH.write_text(title.strip()+"\n",encoding="utf-8")
    BODY_PATH.write_text(body,encoding="utf-8")
    ALERT_JSON_PATH.write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    PENDING_STATE_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    write_summary([
        "# 이란·호르무즈 기존 경로 · 글로벌 원유 수급",
        current.astimezone(KST).strftime("확인 시각: %Y-%m-%d %H:%M KST"),
        f"JP모건 수급 보고서 관측월: {selected['period']}",
        f"수급 추정: 하루 +{selected['surplus_mbd']:.1f}백만 배럴",
        f"독립 보도원 수: {len(selected['sources'])}",
        "결과: 신규 원유 수급 추정 단계 · Telegram 실제 전송 확인 전",
    ])
    print(f"oil_surplus_alert_created=true event_id={selected['event_id']} "
          f"merged_with_existing={bool(existing_body)} telegram_sent=false",flush=True)
    return result


run_monitor = _global_oil_surplus_run_monitor

# Dated first-party oil-supply developments only. Keep this inside the existing
# Iran/Hormuz workflow and its Telegram delivery/finalization path.
_TRILATERAL_REFINED_EVENT = "trilateral_refined_supply_plan:2026-11-19"
_TRILATERAL_REFINED_AT = dt.datetime(2026, 11, 19, 10, 13, tzinfo=UTC)
_TRILATERAL_REFINED_SOURCES = (
    ("중국 주미대사관", "https://us.china-embassy.gov.cn/zgyw/202611/t20261119_12063191.htm"),
    ("신화통신", "https://www.news.cn/politics/leaders/20261119/52ee3a20593f4b3db7642db2a7ece1a7/c.html"),
)


def _parse_trilateral_refined_declaration(raw_html: str) -> bool:
    """An authored dated original, not a market headline or an enacted output quota."""
    raw = re.sub(r"\s+", "", _visible_text(raw_html))
    return (
        "中俄美元首和平宣言" in raw
        and "中国国家主席习近平" in raw
        and "俄罗斯总统普京" in raw
        and "美国总统特朗普" in raw
        and bool(re.search(r"2026(?:年|/|-|\\.)11(?:月|/|-|\\.)19", raw))
        and "三国计划增加精炼石油产品的生产和供应" in raw
        and "三国重申能源稳定流动的重要性" in raw
    )


def _trilateral_refined_update(current: dt.datetime, state: dict) -> dict | None:
    if _TRILATERAL_REFINED_EVENT in (state.get("alerted_events") or {}):
        return None
    hours = (current.astimezone(UTC) - _TRILATERAL_REFINED_AT).total_seconds() / 3600.0
    if hours < 0 or hours > 72:
        return None

    def check(spec):
        label, url = spec
        try:
            raw = fetch_bytes(url, timeout=6, attempts=1).decode("utf-8", "replace")
            matched = _parse_trilateral_refined_declaration(raw)
            return ("verified" if matched else "reachable_unmatched", label, url)
        except Exception as exc:
            print(f"trilateral_primary_source_error={label}:{type(exc).__name__}")
            return ("lookup_failed", label, url)

    with ThreadPoolExecutor(max_workers=2) as pool:
        checked = list(pool.map(check, _TRILATERAL_REFINED_SOURCES))
    verified = next((value for value in checked if value[0] == "verified"), None)
    if verified is None:
        outcome = ("lookup_failed" if all(x[0] == "lookup_failed" for x in checked)
                   else "reachable_but_declaration_not_verified")
        print(f"trilateral_first_party={outcome}; new_publication_unknown; no_alert")
        return None
    _, label, url = verified
    body = "\n".join((
        "[미국·중국·러시아 정제유 공급 확대 공동선언]",
        "공식 발표: 2026년 11월 19일 · 3국 정상 공동선언",
        "핵심: 3개국이 정제 석유제품 생산·공급을 늘릴 계획을 발표",
        "현재 단계: 공식 공동계획 발표 · 신규 생산·수출 실적은 미확인",
        "미공개: 국가별 물량·제품별 물량·증산 착수일·출하일·수출 배정량",
        "구분: 휘발유·경유 등 정제품에 관한 계획이며 원유 증산이나 휴전 완료가 아님",
        "의미: 실제 정유 가동률·정제품 수출·항만 선적이 증가하는지 후속 확인 필요",
        f"근거: {label} · 공동선언 원문",
        f"원문: {url}",
    ))
    return {"id": _TRILATERAL_REFINED_EVENT,
            "kind": "trilateral_refined_supply_plan",
            "title": "미·중·러 정제유 공급 확대 공동선언",
            "body": body, "url": url}


def _parse_tankertrackers_preparation(raw_html: str, current: dt.datetime) -> dict | None:
    """Only author-owned, fresh public posts; a prepared loading is not a cargo export."""
    posts = list(re.finditer(
        r'<div\b[^>]*\bdata-post=["\x27]tankertrackers/([1-9][0-9]*)["\x27][^>]*>',
        raw_html, flags=re.I))
    candidates = []
    for idx, entry in enumerate(posts):
        block = raw_html[entry.start():posts[idx + 1].start()
                         if idx + 1 < len(posts) else len(raw_html)]
        if "tgme_widget_message_forwarded_from" in block:
            continue
        when = re.search(r'<time\b[^>]*\bdatetime=["\x27]([^"\x27]+)', block, re.I)
        content = re.search(
            r'<div\b[^>]*class=["\x27][^"\x27]*tgme_widget_message_text\b[^"\x27]*["\x27][^>]*>(.*?)</div\s*>',
            block, re.I | re.S)
        if not (when and content):
            continue
        try:
            pub = dt.datetime.fromisoformat(when.group(1).replace("Z", "+00:00")).astimezone(UTC)
        except ValueError:
            continue
        age = (current.astimezone(UTC) - pub).total_seconds() / 3600.0
        if age < -0.17 or age > 48:
            continue
        snippet = normalize_text(_visible_text(content.group(1)))
        if not (re.search(r"\biran(?:ian)?\b|이란", snippet)
                and any(x in snippet for x in ("crude", "oil", "원유"))
                and any(x in snippet for x in ("prepar", "appears ready", "seems ready", "준비"))
                and any(x in snippet for x in ("resum", "restart", "reload", "load", "ship", "재개"))
                and not any(x in snippet for x in
                            ("not preparing", "not ready", "fake report", "false rumor"))):
            continue
        candidates.append((pub, entry.group(1), "crude" in snippet or "원유" in snippet))
    if not candidates:
        return None
    published, post_id, crude_explicit = max(candidates)
    period = published.astimezone(KST).strftime("%Y-%m")
    url = f"https://t.me/TankerTrackers/{post_id}"
    return {
        "id": f"iran_oil_loading_preparation:{period}",
        "kind": "iran_oil_loading_preparation",
        "title": "이란 석유 선적 재개 준비 정황",
        "body": "\n".join((
            "[이란 원유 선적 재개 선행경보]",
            f"관측 게시: {published.astimezone(KST).strftime('%Y년 %m월 %d일 %H:%M KST')}",
            "관측: TankerTrackers 공식 계정이 이란의 선적 재개 준비 정황을 보고",
            "단계: 선행 정황 · 실제 적재·출항·봉쇄선 통과·고객 인도는 아직 미확인",
            "품목: 원유 명시" if crude_explicit else "품목: 석유로만 명시 · 원유 여부 미확인",
            "다음 확인: 선박명·IMO·위성 적재 확인·통과 시각·독립 선박 추적 교차확인",
            f"원문: {url}",
        )),
        "url": url,
    }


def _verified_oil_supply_overlay(current: dt.datetime) -> int:
    result = _global_oil_surplus_run_monitor(current)
    if result != 0 or os.getenv("TELEGRAM_TEST", "false").lower() == "true":
        return result
    state = load_state()
    updates = []
    first = _trilateral_refined_update(current, state)
    if first:
        updates.append(first)

    prep_id = "iran_oil_loading_preparation:" + current.astimezone(KST).strftime("%Y-%m")
    if prep_id not in (state.get("alerted_events") or {}):
        try:
            raw = fetch_bytes(TANKERTRACKERS_PUBLIC_TELEGRAM_URL, timeout=6, attempts=1)
            prep = _parse_tankertrackers_preparation(
                raw.decode("utf-8", "replace"), current)
            if prep is None:
                print("iran_loading_preparation=source_reachable_no_fresh_authored_post")
            elif prep["id"] not in (state.get("alerted_events") or {}):
                updates.append(prep)
            else:
                print("iran_loading_preparation=already_reported_duplicate")
        except Exception as exc:
            print(f"iran_loading_preparation_source_failure={type(exc).__name__}")
    else:
        print("iran_loading_preparation=already_delivered_no_extra_fetch")
    if not updates:
        return result

    existing = BODY_PATH.read_text(encoding="utf-8").strip() if BODY_PATH.exists() else ""
    if existing and (not PENDING_STATE_PATH.exists() or not ALERT_JSON_PATH.exists()):
        print("oil_supply_overlay=existing_alert_missing_pending_metadata; preserve_existing")
        return result
    pending = json.loads(PENDING_STATE_PATH.read_text(encoding="utf-8")) if existing else None
    metadata = json.loads(ALERT_JSON_PATH.read_text(encoding="utf-8")) if existing else None
    title = TITLE_PATH.read_text(encoding="utf-8").strip() if existing else ""
    emitted = []
    for item in updates:
        if item["id"] in ((pending or {}).get("alerted_events") or {}):
            continue
        candidate = (existing + "\n\n" if existing else "") + item["body"]
        if len(candidate) > 3000:
            print(f"oil_supply_update_deferred_length={item['kind']}")
            continue
        existing = candidate
        emitted.append(item)
        if pending is None:
            pending = build_pending_state(
                state, item["id"], item["kind"], current, {})
            title = item["title"]
            metadata = {"test_mode": False,
                        "created_at_kst": current.astimezone(KST).isoformat(timespec="seconds"),
                        "event_kind": item["kind"], "event_id": item["id"]}
        else:
            pending.setdefault("alerted_events", {})[item["id"]] = (
                current.astimezone(KST).isoformat(timespec="seconds"))
            metadata.setdefault("additional_verified_oil_supply", []).append(
                {"event_kind": item["kind"], "event_id": item["id"], "url": item["url"]})
    if not emitted:
        return result
    BODY_PATH.write_text(existing + "\n", encoding="utf-8")
    TITLE_PATH.write_text(title + "\n", encoding="utf-8")
    ALERT_JSON_PATH.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    PENDING_STATE_PATH.write_text(
        json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("verified_oil_supply_pending_telegram=" +
          ",".join(item["kind"] for item in emitted) + "; delivered=false")
    return result


run_monitor = _verified_oil_supply_overlay

# Dated Bernstein oil-balance research coverage. This is a news report about a
# broker estimate, not an IEA observation, official research PDF or traded price.
# The event remains in the existing oil monitor and Telegram delivery route.
_BERNSTEIN_OIL_REPORT_AT = dt.datetime(2026, 11, 23, 3, 5, tzinfo=UTC)
_BERNSTEIN_OIL_EVENT_ID = "bernstein_oil_balance:2026-11-23:2027_gt2500kbpd"
_BERNSTEIN_OIL_ARTICLES = (
    ("차이롄서 기사", "https://api3.cls.cn/share/article/2541328?app=&os=CailianpressWeb&sv=830"),
    ("차이롄서 동일 기사", "https://www.cls.cn/detail/2541328"),
)
# Actual dated bank quote; not presented as a real-time or future FX forecast.
_BERNSTEIN_OIL_FX_KRW = 1345.60
_BERNSTEIN_OIL_FX_TIME = "2026-11-23 10:50:41 KST"
_BERNSTEIN_OIL_FX_URL = "https://www.knbank.co.kr/ib20/mnu/PEBQCS070100000?DUP_CHK=N"


def _parse_bernstein_cls_author_and_numbers(raw_html: str) -> bool:
    """Require all material values from one article, not a mixed headline feed."""
    page = html.unescape(raw_html)
    page = re.sub(
        r"\\u([a-fA-F0-9]{4})",
        lambda m: chr(int(m.group(1), 16)), page,
    )
    text = re.sub(r"\s+", "", _visible_text(page) + " " +
                  re.sub(r"(?is)<[^>]+>", " ", page))
    terms = (
        "Bernstein", "NeilBeveridge", "11月23", "2027", "2028",
        "130万桶", "250万桶", "80美元", "75美元", "10亿桶", "本十年末",
    )
    if not all(part in text for part in terms):
        return False
    # 2026 supply shortfall, 2027 >2.5 mb/d surplus, 2027/28 averages
    # must coexist in the *same* dated article.
    if not re.search(r"2027.{0,100}80美元", text):
        return False
    if not re.search(r"2028.{0,75}75美元", text):
        return False
    if not any(phrase in text for phrase in ("超过250万桶", "逾250万桶", "250万桶/日")):
        return False
    return True


def _get_bernstein_oil_report(current: dt.datetime) -> dict | None:
    elapsed = (current.astimezone(UTC) - _BERNSTEIN_OIL_REPORT_AT).total_seconds()
    if not (0 <= elapsed <= 7 * 86400):
        return None
    successes, rejected, failures = [], [], []
    for label, url in _BERNSTEIN_OIL_ARTICLES:
        try:
            content = fetch_bytes(url, timeout=7, attempts=1).decode("utf-8", "replace")
        except Exception as exc:
            failures.append(f"{label}:{type(exc).__name__}")
            continue
        if _parse_bernstein_cls_author_and_numbers(content):
            successes.append((label, url))
            break
        rejected.append(label)
    if not successes:
        if failures and not rejected:
            print("bernstein_source_status=all_lookup_failed; report_presence_unknown; " +
                  ",".join(failures), flush=True)
        else:
            print("bernstein_source_status=reachable_but_unverified; no_alert; " +
                  ",".join(rejected + failures), flush=True)
        return None
    name, url = successes[0]
    return {
        "event_id": _BERNSTEIN_OIL_EVENT_ID,
        "event_kind": "bernstein_oil_balance_forecast_reported",
        "publisher": name,
        "url": url,
        "published_date": "2026-11-23",
        "provenance": "CLS authored news report quoting Bernstein; research PDF not inspected",
        "baseline_deficit_2026_mbd_approx": 1.3,
        "forecast_surplus_2027_mbd_greater_than": 2.5,
        "brent_annual_avg_2027_usd": 80,
        "brent_annual_avg_2028_usd": 75,
        "forecast_horizon_end": "end of 2020s (not end of 2030s)",
        "total_surplus_2027_billion_barrels_approx": 1.0,
    }


def _build_bernstein_oil_report_ko(report: dict) -> str:
    fx = _BERNSTEIN_OIL_FX_KRW
    return "\n".join((
        "[Bernstein | 글로벌 석유 수급 전망 변화]",
        "보도일: 2026년 11월 23일 · 분석가 Neil Beveridge 등",
        "자료 단계: 차이롄서가 인용한 Bernstein 보고서 · 보고서 전문 직접 확인 전",
        "2026년: 미국·이란 전쟁 중 공급 부족 약 130만 배럴/일(회사 추정)",
        "2027년: 공급 증가가 수요를 웃돌아 250만 배럴/일 초과 공급 과잉 예상",
        "변화: 2026년 공급 부족 → 2027년 공급 과잉(예측, 확정 통계 아님)",
        f"2027년 브렌트유 연평균 전망: 80달러(약 {80*fx:,.0f}원)/배럴",
        f"2028년 브렌트유 연평균 전망: 75달러(약 {75*fx:,.0f}원)/배럴",
        "2027년 연간 누적 공급 과잉: 약 10억 배럴에 접근 가능(회사 전망)",
        "흡수 요인: 전략비축유 재확보 및 해상에 보관된 원유 재고 증가",
        "기간 정정: 2030년대 말이 아니라 이번 10년 말(2029년 무렵)까지",
        "주의: 브렌트 연평균 전망은 연말 목표가·실제 체결가격이 아님",
        "독립 참고: IEA 2026년 11월 보고서도 2027년 공급 회복·과잉 방향을 전망",
        "그러나 IEA가 Bernstein의 250만·80달러·75달러 수치를 검증한 것은 아님",
        "역풍: 호르무즈 재차 봉쇄·정제유 병목·OPEC+ 감산 시 가격 재상승 위험",
        "다음 확인: 중동 실물 출하·상업/전략비축유 재고·OPEC+ 결정·차기 IEA 보고",
        f"환산 기준: 1달러={fx:,.2f}원 · {_BERNSTEIN_OIL_FX_TIME} 은행 고시",
        f"환율 근거: {_BERNSTEIN_OIL_FX_URL}",
        f"기사 원문: {report['url']}",
        "IEA 참고: https://www.iea.org/reports/oil-market-report-november-2026",
    ))


_PRE_BERNSTEIN_OIL_RUN_MONITOR = run_monitor


def _bernstein_oil_balance_overlay(current: dt.datetime) -> int:
    result = _PRE_BERNSTEIN_OIL_RUN_MONITOR(current)
    if result != 0 or os.getenv("TELEGRAM_TEST", "false").lower() == "true":
        return result
    state = load_state()
    if _BERNSTEIN_OIL_EVENT_ID in (state.get("alerted_events") or {}):
        print("bernstein_forecast_status=previously_delivered; no_recheck", flush=True)
        return result
    report = _get_bernstein_oil_report(current)
    if report is None:
        return result

    prior = BODY_PATH.read_text(encoding="utf-8").strip() if BODY_PATH.exists() else ""
    has_existing = bool(prior)
    if has_existing and not (PENDING_STATE_PATH.exists()
                             and ALERT_JSON_PATH.exists()
                             and TITLE_PATH.exists()):
        print("bernstein_forecast_status=existing_alert_metadata_incomplete; no_override")
        return result
    message = _build_bernstein_oil_report_ko(report)
    candidate = prior + "\n\n" + message if has_existing else message
    if len(candidate) > 3000:
        print("bernstein_forecast_status=deferred_over_message_limit; preserve_previous")
        return result

    if has_existing:
        pending = json.loads(PENDING_STATE_PATH.read_text(encoding="utf-8"))
        metadata = json.loads(ALERT_JSON_PATH.read_text(encoding="utf-8"))
        if not isinstance(pending.get("alerted_events"), dict):
            print("bernstein_forecast_status=invalid_pending_state; preserve_previous")
            return result
        pending["alerted_events"][report["event_id"]] = current.astimezone(KST).isoformat(timespec="seconds")
        metadata.setdefault("additional_broker_forecasts", []).append(report)
        title = TITLE_PATH.read_text(encoding="utf-8").strip()
    else:
        pending = build_pending_state(
            state, report["event_id"], report["event_kind"], current, {})
        metadata = {"test_mode": False,
                    "created_at_kst": current.astimezone(KST).isoformat(timespec="seconds"),
                    "event_kind": report["event_kind"],
                    "event_id": report["event_id"],
                    "broker_outlook": report}
        title = "Bernstein 글로벌 석유 공급 과잉 전망"

    BODY_PATH.write_text(candidate + "\n", encoding="utf-8")
    TITLE_PATH.write_text(title + "\n", encoding="utf-8")
    ALERT_JSON_PATH.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    PENDING_STATE_PATH.write_text(
        json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"bernstein_forecast_status=pending_delivery_not_confirmed event_id={report['event_id']}")
    return result


run_monitor = _bernstein_oil_balance_overlay


# Libya is a distinct physical supply driver in the existing oil watch.
# Dated reports are recovered once; future reports use fresh independent
# editorial/official evidence, not recycled market-price headlines.
_LIBYA_KIND = "libya_oil_supply"
_LIBYA_RESTART_DAY = dt.date(2026, 11, 23)
_LIBYA_RESTART_ID = "libya_oil_supply:sharara:restart:2026-11-23"
_LIBYA_DIRECT_SOURCES = (
    ("NOC 공식 발표", "noc", "https://noc.ly/en/national-oil-corporation-statement-on-the-closure-of-a-valve-on-the-sharara-oil-pipeline-by-an-outlaw-group-resulting-in-a-loss-of-350000-barrels-per-day-amid-the-continued-closure-of-the-hamada-pi/"),
    ("로이터", "reuters", "https://hydrocarbonprocessing.com/news/2026/11/libyas-sharara-oil-pipeline-reopens-after-closure-threatened-350000-bpd-of-output/"),
    ("로이터", "reuters", "https://live.euronext.com/en/financial-news/oil-drops-more-3-increased-middle-east-flows-libyan-pipeline-restart"),
    ("블룸버그", "bloomberg", "https://businessmirror.com.ph/2026/11/23/libyan-oil-pipeline-reopens-after-outlaws-shut-valve/"),
    ("리비아 옵서버", "observer", "https://libyaobserver.ly/inbrief/noc-reopens-sharara-oil-pipeline-and-resumes-pumping"),
)
_LIBYA_FIELDS = {
    "sharara": (r"\bsharara\b", "샤라라"),
    "hamada": (r"\bhamada\b", "하마다"),
    "el_feel": (r"\b(?:el[- ]?feel|al[- ]?feel|elephant oilfield)\b", "엘필"),
    "waha": (r"\bwaha\b", "와하"),
    "sarir": (r"\bsarir\b", "사리르"),
    "messla": (r"\b(?:messla|mesla)\b", "메슬라"),
}
_LIBYA_FEEDS = (
    '"Libya" ("oil pipeline" OR "oilfield" OR "crude production") (reopens OR resumes OR shutdown OR closure) when:3d',
    '("Sharara" OR "Hamada" OR "El Feel" OR "Waha") (pipeline OR oilfield OR pumping) Libya when:3d',
)
_LIBYA_RSS_PUBLISHERS = {
    "reuters": ("reuters", {"reuters.com"}),
    "bloomberg": ("bloomberg", {"bloomberg.com"}),
    "the libya observer": ("observer", {"libyaobserver.ly"}),
    "libya observer": ("observer", {"libyaobserver.ly"}),
    "national oil corporation": ("noc", {"noc.ly"}),
    "noc": ("noc", {"noc.ly"}),
}


def _libya_dated_direct(raw: str, label: str, publisher: str, url: str) -> dict | None:
    """Require dated text, NOC attribution and actual pumping (not plans)."""
    page = normalize_text(_visible_text(raw))
    # The dated direct report is not inferred from today's crawl or RSS time.
    if not re.search(r"(?:23\s+(?:nov(?:ember)?)[,. ]*\s*2026|(?:nov(?:ember)?)\s+23(?:rd)?(?:[,. ]*\s*2026|\s*\(reuters\))|(?:2026[-/]11[-/]23|11/23/2026|23/11/2026))", page):
        return None
    if "sharara" not in page or "pipeline" not in page:
        return None
    noc = "national oil corp" in page or re.search(r"\bnoc\b", page)
    if not noc:
        return None
    risk350 = bool(re.search(r"\b(?:350,?000|350\s*thousand)\b.{0,90}(?:barrels|bpd|per day)", page))
    hamada15 = "hamada" in page and bool(re.search(r"\b15,?000\b.{0,80}(?:barrels|bpd|per day)", page))
    row = {"publisher": publisher, "label": label, "url": url,
           "risk350": risk350, "hamada15": hamada15, "ten_hours": False}
    if publisher == "noc":
        if risk350 and hamada15 and "closure" in page and ("loss" in page or "production" in page):
            return dict(row, stage="closure_context")
        return None
    # Reuters, Bloomberg and local original reporting quote NOC's chairman.
    # A headline alone or an intention to reopen is not the physical restart.
    actual = bool(re.search(r"\b(?:has reopened|reopened|was open again|pipeline (?:is|was) open again|reopens)\b", page))
    flow = bool(re.search(r"\b(?:beginning to flow|flowing into|flows to zawiya had resumed|pumping (?:has |had )?resumed|crude pumping resumed|oil now flowing|flows (?:have |had )?resumed)\b", page))
    if not (actual and flow and ("chairman" in page or "masoud suleiman" in page)
            and "zawiya" in page):
        return None
    row["ten_hours"] = bool(re.search(r"(?:nearly|about|approximately)\s+(?:10|ten)\s+hours", page))
    return dict(row, stage="restart")


def _libya_current_report(current: dt.datetime, state: dict) -> tuple[dict | None, str]:
    if _LIBYA_RESTART_ID in (state.get("alerted_events") or {}):
        return None, "previously_delivered"
    elapsed = (current.astimezone(UTC).date() - _LIBYA_RESTART_DAY).days
    if not 0 <= elapsed <= 7:
        return None, "dated_recovery_outside_window"

    def _one(spec):
        label, publisher, url = spec
        try:
            raw = fetch_bytes(url, timeout=6, attempts=1).decode("utf-8", "replace")
            row = _libya_dated_direct(raw, label, publisher, url)
            return ("verified" if row else "reachable_unverified", row)
        except Exception:
            return ("lookup_failed", None)

    with ThreadPoolExecutor(max_workers=5) as pool:
        checked = list(pool.map(_one, _LIBYA_DIRECT_SOURCES))
    rows = [row for _, row in checked if row]
    restarts = {}
    for row in rows:
        if row["stage"] == "restart":
            restarts.setdefault(row["publisher"], row)
    if len(restarts) < 2:
        status = "all_lookup_failed" if all(s == "lookup_failed" for s, _ in checked) else "reopening_not_independently_verified"
        return None, status
    official = next((x for x in rows if x["stage"] == "closure_context"), None)
    report = {"id": _LIBYA_RESTART_ID, "kind": _LIBYA_KIND,
              "field": "sharara", "stage": "restart", "day": _LIBYA_RESTART_DAY.isoformat(),
              "title": "리비아 샤라라 송유관 재가동",
              "risk350": any(x["risk350"] for x in rows),
              "hamada15": any(x["hamada15"] for x in rows),
              "ten_hours": any(x["ten_hours"] for x in rows if x["stage"] == "restart"),
              "sources": ([official] if official else []) + list(restarts.values()),
              "evidence": "dated_full_text_independent_reports"}
    return report, "verified_restart"


def _libya_headline_stage(title: str) -> tuple[str, str] | None:
    low = normalize_text(title)
    if not re.search(r"\b(?:libya|libyan|noc|national oil corporation|sharara|hamada)\b", low):
        return None
    if not re.search(r"\b(?:oil|crude|pipeline|oilfield|pumping|production)\b", low):
        return None
    if re.search(r"\b(?:may|might|could|would|plans?|hopes?|seeks?|expected|expects|urges?|calls? for|considering|to reopen|to resume|to restart|not yet|denies|rumou?rs?)\b", low):
        return None
    fields = [key for key, (pattern, _) in _LIBYA_FIELDS.items() if re.search(pattern, low)]
    # Multi-field summaries are ambiguous: do not assign one stage to both.
    if len(fields) != 1:
        return None
    if re.search(r"\b(?:reopens|reopened|resumes|resumed|restarts|restarted|back online|pumping restored|flows restored)\b", low):
        return fields[0], "restart"
    if re.search(r"\b(?:shut down|shuts down|shutdown|shut|closed|closes|closure|halts|halted|suspends|suspended)\b", low):
        return fields[0], "closure"
    return None


def _libya_future_rss(payload: bytes, current: dt.datetime) -> list[dict]:
    root = ET.fromstring(payload)
    if root.tag != "rss" or root.find("channel") is None:
        raise ValueError("not a Google News RSS feed")
    results = []
    for node in root.findall("./channel/item"):
        title = (node.findtext("title") or "").strip()
        source = node.find("source")
        if source is None:
            continue
        name = normalize_text(source.text or "")
        mapping = _LIBYA_RSS_PUBLISHERS.get(name)
        if not mapping:
            continue
        publisher, allowed_hosts = mapping
        host = (urllib.parse.urlparse(source.get("url", "")).hostname or "").lower().removeprefix("www.")
        if host not in allowed_hosts:
            continue
        link = (node.findtext("link") or "").strip()
        if urllib.parse.urlparse(link).scheme != "https":
            continue
        try:
            stamp = email.utils.parsedate_to_datetime(node.findtext("pubDate") or "")
            if stamp.tzinfo is None:
                continue
            stamp = stamp.astimezone(UTC)
        except (TypeError, ValueError, OverflowError):
            continue
        if not dt.timedelta() <= current.astimezone(UTC) - stamp <= dt.timedelta(hours=72):
            continue
        event = _libya_headline_stage(title)
        if event is None:
            continue
        field, stage = event
        if field == "sharara" and stamp.date() <= _LIBYA_RESTART_DAY + dt.timedelta(days=1):
            # The fixed November incident is independently verified above.
            continue
        results.append({"field": field, "stage": stage, "publisher": publisher,
                        "label": source.text.strip(), "url": link, "title": title,
                        "stamp": stamp})
    return results


def _libya_choose_future(rows: list[dict], state: dict, current: dt.datetime) -> dict | None:
    grouped = {}
    for row in rows:
        grouped.setdefault((row["field"], row["stage"]), []).append(row)
    choices = []
    delivered = state.get("alerted_events") or {}
    for (field, stage), candidates in grouped.items():
        newest = max(x["stamp"] for x in candidates)
        nearby = [x for x in candidates if newest - x["stamp"] <= dt.timedelta(hours=36)]
        distinct = {}
        for row in sorted(nearby, key=lambda x: x["stamp"]):
            distinct.setdefault(row["publisher"], row)
        if len(distinct) < 2:
            continue
        earliest = min(x["stamp"] for x in distinct.values())
        day = earliest.date().isoformat()
        event_id = f"{_LIBYA_KIND}:{field}:{stage}:{day}"
        if event_id in delivered:
            continue
        # Suppress same-stage reprints across calendar midnight. A new
        # opposing stage is allowed; a later independent event can be reported.
        previous = []
        for key in delivered:
            match = re.fullmatch(r"libya_oil_supply:" + re.escape(field) + r":(restart|closure):(\d{4}-\d{2}-\d{2})", key)
            if match:
                previous.append((dt.date.fromisoformat(match.group(2)), match.group(1)))
        if previous:
            prev_day, prev_stage = max(previous)
            if prev_day > earliest.date():
                continue
            if prev_stage == stage and (earliest.date() - prev_day).days <= 3:
                continue
        # Conflicting active reporting without a reliable order is not a
        # confirmed transition. Prefer the newest explicit stage.
        opposing = grouped.get((field, "closure" if stage == "restart" else "restart"), [])
        if opposing and max(x["stamp"] for x in opposing) >= newest:
            continue
        choices.append((newest, {"id": event_id, "kind": _LIBYA_KIND,
            "field": field, "stage": stage, "day": day,
            "title": f"리비아 {_LIBYA_FIELDS[field][1]} 원유 공급 {'재개' if stage == 'restart' else '중단'} 보도",
            "sources": list(distinct.values()), "evidence": "independent_headline_early_warning"}))
    return max(choices, key=lambda x: x[0])[1] if choices else None


def _libya_future_report(current: dt.datetime, state: dict) -> tuple[dict | None, str]:
    def _one(query):
        try:
            return _libya_future_rss(fetch_bytes(google_news_url(query), timeout=4, attempts=1), current), True
        except Exception:
            return [], False
    with ThreadPoolExecutor(max_workers=2) as pool:
        feeds = list(pool.map(_one, _LIBYA_FEEDS))
    rows = [row for items, _ in feeds for row in items]
    report = _libya_choose_future(rows, state, current)
    if report:
        return report, "independent_headline_early_warning"
    if not any(ok for _, ok in feeds):
        return None, "all_lookup_failed"
    if not all(ok for _, ok in feeds):
        return None, "partial_lookup_failed"
    return None, "no_verified_new_transition"


def _libya_message(report: dict) -> str:
    physical = report["evidence"] == "dated_full_text_independent_reports"
    lines = ["[리비아 원유 공급 변화]", f"보도 기준: {report['day']} (현지 보도일)"]
    if physical:
        lines.extend(["", "[핵심 변화]",
            "• 샤라라 송유관 재가동 → 자위야 아카쿠스 저장시설로 원유 이송 재개",
            "• 확인 단계: NOC 회장 발언을 인용한 독립 매체 본문 2곳 이상 확인"])
        if report.get("risk350"):
            lines.append("• 하루 35만 배럴: 중단 당시 생산 차질 위험 규모 · 실제 회복량은 미공개")
        if report.get("ten_hours"):
            lines.append("• 중단 시간: 약 10시간(현지 기술진 인용 보도)")
        if report.get("hamada15"):
            lines.append("• 하마다 송유관: 폐쇄 지속 · 하루 약 1만5,000배럴 생산 손실")
        lines.extend(["", "[의미·후속 확인]",
            "• 공급 차질 완화로 유가 하방압력 요인",
            "• 생산 정상화·수출 선적·정제유 공급은 아직 별도 확인 필요",
            "• 다시 중단되거나 수출 회복이 지연되면 하방압력이 약해질 수 있음"])
    else:
        field = _LIBYA_FIELDS[report["field"]][1]
        stage = "재개" if report["stage"] == "restart" else "중단"
        lines.extend(["", "[공급 선행경보]",
            f"• {field} 원유 공급 {stage}를 독립 매체 2곳 이상의 최신 제목에서 감지",
            "• 원문 본문·공식 물량·실제 생산·수출은 아직 미확인",
            "• 확정 공급 실적이 아닌 선행경보 · 후속 공식 발표와 실제 선적 확인 필요"])
    lines.extend(["", "[출처]"])
    for source in report["sources"][:3]:
        lines.append(source["label"] + (" · 원문 확인" if physical else " · 제목 확인"))
        lines.append(f"원문: {source['url']}")
    return "\n".join(lines)


_PRE_LIBYA_RUN_MONITOR = run_monitor


def _libya_supply_overlay(current: dt.datetime) -> int:
    result = _PRE_LIBYA_RUN_MONITOR(current)
    if result != 0 or os.getenv("TELEGRAM_TEST", "false").lower() == "true":
        return result
    # Do not synthesize a clean state if its existing file is unreadable.
    if STATE_PATH.exists():
        try:
            raw_state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if not isinstance(raw_state, dict) or not isinstance(raw_state.get("alerted_events", {}), dict):
                raise ValueError("invalid existing state")
        except (OSError, ValueError):
            print("libya_supply_status=existing_state_unreadable; no_send")
            return result
    state = load_state()
    report, status = _libya_current_report(current, state)
    print(f"libya_dated_source_status={status}")
    if report is None:
        report, status = _libya_future_report(current, state)
        print(f"libya_future_source_status={status}")
    if report is None:
        return result
    prior = BODY_PATH.read_text(encoding="utf-8").strip() if BODY_PATH.exists() else ""
    if prior and not (PENDING_STATE_PATH.exists() and ALERT_JSON_PATH.exists() and TITLE_PATH.exists()):
        print("libya_supply_status=existing_alert_metadata_incomplete; preserve_existing")
        return result
    candidate = prior + "\n\n" + _libya_message(report) if prior else _libya_message(report)
    if len(candidate) > 3000:
        print("libya_supply_status=deferred_over_message_limit; preserve_existing")
        return result
    event_id = report["id"]
    evidence = report["evidence"]
    if prior:
        pending = json.loads(PENDING_STATE_PATH.read_text(encoding="utf-8"))
        metadata = json.loads(ALERT_JSON_PATH.read_text(encoding="utf-8"))
        if not isinstance(pending.get("alerted_events"), dict):
            print("libya_supply_status=invalid_pending_state; preserve_existing")
            return result
        if event_id in pending["alerted_events"]:
            return result
        pending["alerted_events"][event_id] = current.astimezone(KST).isoformat(timespec="seconds")
        metadata.setdefault("additional_libya_supply", []).append(
            {"event_id": event_id, "evidence": evidence,
             "sources": [x["url"] for x in report["sources"]]})
        title = TITLE_PATH.read_text(encoding="utf-8").strip()
    else:
        # Preserve every existing success record, including legacy dated keys.
        pending = build_pending_state(state, event_id, _LIBYA_KIND, current, state.get("last_market") or {})
        pending["alerted_events"] = {**(state.get("alerted_events") or {}), **pending["alerted_events"]}
        metadata = {"test_mode": False, "created_at_kst": current.astimezone(KST).isoformat(timespec="seconds"),
            "event_kind": _LIBYA_KIND, "event_id": event_id, "evidence": evidence,
            "sources": [x["url"] for x in report["sources"]]}
        title = report["title"]
    BODY_PATH.write_text(candidate + "\n", encoding="utf-8")
    TITLE_PATH.write_text(title + "\n", encoding="utf-8")
    ALERT_JSON_PATH.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    PENDING_STATE_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"libya_supply_status=pending_delivery_not_confirmed event_id={event_id}; evidence={evidence}")
    return result


run_monitor = _libya_supply_overlay


# Saudi Aramco monthly LPG benchmark. Keep this in the existing oil watch,
# separate from LNG, crude OSP, spot cargo prices and domestic retail prices.
_LPG_HISTORY_URL = "https://www.chemportal.com.tr/markets/lpg-cp-prices.html"
_LPG_OTHER_TABLE = "https://3mgas.vn/news/saudi-aramco-lpg-prices-per-metric-tonne-mt-n154.html"
_LPG_AMETHEUS = "https://ametheus.com/commodity-market-prices/energy-prices/"
_LPG_JAN_ARTICLES = (
    ("Business Upturn", "https://businessupturn.com/asia/middle-east-asia/saudi-arabia/saudi-aramco-cuts-january-lpg-export-prices-ends-five-month-rising-streak/"),
    ("Investing.com", "https://www.investing.com/news/stock-market-news/saudi-aramco-cuts-january-propane-butane-prices-after-five-months-of-increases-5108500"),
    ("Investing.com", "https://au.investing.com/news/stock-market-news/saudi-aramco-cuts-january-propane-butane-prices-after-five-months-of-increases-4859104"),
)
_LPG_MONTH = r"(January|February|March|April|May|June|July|August|September|October|November|December)"
_LPG_KIND = "saudi_lpg_cp"


def _lpg_rows(raw):
    from html.parser import HTMLParser
    class Rows(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.rows=[]; self.row=None; self.cell=None
        def handle_starttag(self,tag,attrs):
            if tag=="tr": self.row=[]
            elif tag in ("td","th") and self.row is not None: self.cell=[]
        def handle_data(self,data):
            if self.cell is not None: self.cell.append(data)
        def handle_endtag(self,tag):
            if tag in ("td","th") and self.cell is not None:
                self.row.append(" ".join("".join(self.cell).split())); self.cell=None
            elif tag=="tr" and self.row is not None:
                self.rows.append(self.row); self.row=None; self.cell=None
    p=Rows();p.feed(raw);p.close();return p.rows


def _lpg_month_shift(month, delta):
    y,m=map(int,month.split("-"))
    year,mo=divmod(y*12+m-1+delta,12)
    return f"{year:04d}-{mo+1:02d}"


def _lpg_month_key(value):
    return dt.datetime.strptime(value.strip(),"%B %Y").strftime("%Y-%m")


def _lpg_value(value):
    if not re.fullmatch(r"\d{1,4}(?:\.\d{1,2})?",value.strip().replace(",","")):
        raise ValueError("LPG price cell invalid")
    n=float(value.replace(",",""))
    if not 50<=n<=2500: raise ValueError("LPG price out of bounds")
    return n


def _lpg_parse_history(raw, current):
    t=_visible_text(raw)
    if not re.search(r"Aramco LPG CP prices",t,re.I) or not re.search(r"FOB Ras Tanura",t,re.I) or not re.search(r"USD\s*/\s*MT",t,re.I):
        raise ValueError("LPG history identity/unit")
    head=re.search(r"Contract month:\s*("+_LPG_MONTH+r"\s+20\d{2})\s+Updated:\s*(\d{1,2}\s+"+_LPG_MONTH+r"\s+20\d{2})",t,re.I)
    if not head: raise ValueError("LPG current contract month/update date missing")
    month=_lpg_month_key(head.group(1))
    # _LPG_MONTH is a capturing expression; group 3 is the full update date.
    published=dt.datetime.strptime(head.group(3),"%d %B %Y").date()
    today=current.astimezone(UTC).date()
    this=today.strftime("%Y-%m")
    if month not in {this,_lpg_month_shift(this,1)} or not 0<=(today-published).days<=40:
        raise ValueError("LPG latest contract/update stale or future")
    if published.strftime("%Y-%m") not in {month,_lpg_month_shift(month,-1)}:
        raise ValueError("LPG announcement month mismatch")
    data={}
    for row in _lpg_rows(raw):
        if len(row)<3 or not re.fullmatch(_LPG_MONTH+r"\s+20\d{2}",row[0],re.I): continue
        key=_lpg_month_key(row[0]); pair=(_lpg_value(row[1]),_lpg_value(row[2]))
        if key in data and data[key]!=pair: raise ValueError("LPG duplicate month conflict")
        data[key]=pair
    if not data or max(data)!=month or _lpg_month_shift(month,-1) not in data:
        raise ValueError("LPG history/header or prior month mismatch")
    # The current price card and the history row must agree if the card exists.
    cards={}
    for row in _lpg_rows(raw):
        if len(row)==3 and row[0].lower() in ("propane","butane"):
            cards[row[0].lower()]=_lpg_value(row[1])
    if cards and (cards.get("propane"),cards.get("butane"))!=data[month]:
        raise ValueError("LPG current card/history conflict")
    months=[month]
    while len(months)<13 and _lpg_month_shift(months[-1],-1) in data:
        months.append(_lpg_month_shift(months[-1],-1))
    months.reverse()
    return {"month":month,"published":published.isoformat(),"months":months,
            "propane":[data[m][0] for m in months],"butane":[data[m][1] for m in months]}


def _lpg_parse_secondary_table(raw):
    t=_visible_text(raw)
    if not re.search(r"SAUDI ARAMCO LPG PRICES PER METRIC TONNE",t,re.I): raise ValueError("secondary LPG identity")
    values={}
    for row in _lpg_rows(raw):
        if len(row)<4 or not re.fullmatch(r"20\d{2}",row[0]) or not re.fullmatch(_LPG_MONTH,row[1],re.I): continue
        key=_lpg_month_key(row[1]+" "+row[0])
        pair=[]
        for cell in row[2:4]:
            m=re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:\([^)]*\))?\s*",cell)
            if not m: raise ValueError("secondary LPG USD cell")
            pair.append(_lpg_value(m.group(1)))
        val=tuple(pair)
        if key in values and values[key]!=val: raise ValueError("secondary LPG duplicate month conflict")
        values[key]=val
    return values


def _lpg_ametheus_pair(raw,month):
    t=_visible_text(raw)
    if not re.search(r"Saudi Aramco CP",t,re.I): raise ValueError("Ametheus CP identity")
    values={}
    label=dt.datetime.strptime(month,"%Y-%m").strftime("%B %Y")
    for row in _lpg_rows(raw):
        if len(row)<5: continue
        m=re.match(r"(Propane|Butane)\s*\(Saudi CP\)",row[0],re.I)
        if not m or label.lower() not in row[0].lower() or "FOB Ras Tanura" not in row[1] or "USD/MT" not in row[2]: continue
        values[m.group(1).lower()]=_lpg_value(row[3])
    if set(values)!={"propane","butane"}: return None
    return values["propane"],values["butane"]


def _lpg_january_report_pair(raw):
    t=_visible_text(raw)
    if not re.search(r"Saudi Aramco",t,re.I) or not re.search(r"(?:Dec(?:ember)?\s+31,\s*2026|31/12/2026|31 December 2026)",t,re.I):
        raise ValueError("January report publisher/date")
    if not re.search(r"January(?:\s+2027)?\s+(?:LPG|shipments|official selling prices|propane)",t,re.I):
        raise ValueError("January report contract identity")
    pairs=[]
    for product in ("propane","butane"):
        m=re.search(r"\b"+product+r"\b[^$]{0,180}\$\s*(\d+(?:\.\d+)?)\s*(?:per\s+(?:metric\s+)?ton(?:ne)?)?\s+from\s+\$\s*(\d+(?:\.\d+)?)",t,re.I)
        if not m: raise ValueError("January report price pair absent")
        pairs.append(tuple(_lpg_value(x) for x in m.groups()))
    return (pairs[0][0],pairs[1][0]),(pairs[0][1],pairs[1][1])


def _lpg_fx(current):
    """Same dated ECB reference cross and market check; optional, never guessed."""
    try:
        url="https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
        root=ET.fromstring(fetch_bytes(url,timeout=5,attempts=1))
        node=next(n for n in root.iter() if n.get("time") and len(n.get("time"))==10)
        rates={x.get("currency"):float(x.get("rate")) for x in node if x.get("currency") and x.get("rate")}
        day=dt.date.fromisoformat(node.get("time"));rate=rates["KRW"]/rates["USD"]
        q=fetch_quote(SYMBOLS["usdkrw"])
        stamp=dt.datetime.fromtimestamp(q.timestamp_epoch,UTC)
        if not (0<=(current.date()-day).days<=4 and abs((stamp.date()-day).days)<=1
                and 0<=(current-stamp).total_seconds()<=4*86400 and 500<rate<3000 and abs(q.price/rate-1)<=.01):
            return None
        return {"rate":rate,"date":day.isoformat(),"market_rate":q.price,"market_at":stamp.isoformat(),
                "checked_at_kst":current.astimezone(KST).isoformat(timespec="seconds"),"source":url}
    except Exception:
        return None


def _lpg_event_id(report,state):
    month=report["month"]; p,b=report["propane"][-1],report["butane"][-1]
    base=f"{_LPG_KIND}:{month}:{p:g}:{b:g}"
    prev=[(str(k),_parse_kst_timestamp(t)) for k,t in (state.get("alerted_events") or {}).items() if str(k).startswith(f"{_LPG_KIND}:{month}:")]
    prev=[(k,t) for k,t in prev if t is not None]
    if not prev: return base,False
    latest=max(prev,key=lambda x:(x[1],x[0]))[0]
    if latest.split(":")[:4]==base.split(":"): return None,False
    return base+":revision:"+hashlib.sha256(latest.encode()).hexdigest()[:12],True


def _lpg_fetch(current,state):
    try:
        raw=fetch_bytes(_LPG_HISTORY_URL,timeout=8,attempts=1).decode("utf-8","replace")
        report=_lpg_parse_history(raw,current)
    except Exception as e:
        return None,"history_lookup_or_validation_failed:"+type(e).__name__+":"+str(e)[:120]
    event,revision=_lpg_event_id(report,state)
    if event is None: return None,"already_delivered_same_month_price"
    month=report["month"];prior=_lpg_month_shift(month,-1)
    latest=(report["propane"][-1],report["butane"][-1]);previous=(report["propane"][-2],report["butane"][-2])
    jobs=[("3M Gas",_LPG_OTHER_TABLE,"table"),("Ametheus",_LPG_AMETHEUS,"ametheus")]
    if month=="2027-01": jobs += [(label,url,"report") for label,url in _LPG_JAN_ARTICLES]
    def check(job):
        label,url,kind=job
        try:
            raw=fetch_bytes(url,timeout=7,attempts=1).decode("utf-8","replace")
            if kind=="table":
                values=_lpg_parse_secondary_table(raw)
                if month not in values: return ("not_yet_updated",label,url)
                pair=values[month];prev=values.get(prior)
            elif kind=="ametheus":
                pair=_lpg_ametheus_pair(raw,month);prev=None
                if pair is None:return ("not_yet_updated",label,url)
            else: pair,prev=_lpg_january_report_pair(raw)
            if pair!=latest or (prev is not None and prev!=previous): return ("conflict",label,url)
            return ("matches",label,url)
        except Exception as e: return ("lookup_or_parse_failed",label,url)
    with ThreadPoolExecutor(max_workers=5) as pool:
        outcomes=list(pool.map(check,jobs))
    matches={}
    for status,label,url in outcomes:
        if status=="matches": matches.setdefault(label,url)
    # A conflict on an explicitly identical contract month must not be ignored.
    if any(x[0]=="conflict" for x in outcomes):
        return None,"same_month_source_conflict"
    if not matches: return None,"second_source_unconfirmed:"+",".join(x[0] for x in outcomes)
    report.update(event_id=event,revision=revision,source_status="public_reference_and_separate_publication_agree; original_company_statement_not_retrieved",
                  sources=[{"label":"ChemPortal 월별 기준가격표","url":_LPG_HISTORY_URL}]+[{"label":k,"url":v} for k,v in matches.items()],
                  fx=_lpg_fx(current))
    return report,"verified_public_benchmark"


def _lpg_direction(report):
    p,b=report["propane"],report["butane"]
    dp,db=p[-1]-p[-2],b[-1]-b[-2]
    direction="동반 인하" if dp<0 and db<0 else "동반 인상" if dp>0 and db>0 else "동결" if dp==db==0 else "품목별 방향 차이"
    streak=0
    for i in range(len(p)-2,0,-1):
        if p[i]>p[i-1] and b[i]>b[i-1]: streak+=1
        else: break
    return direction,streak


def _lpg_message(report):
    p,b=report["propane"],report["butane"];direction,streak=_lpg_direction(report)
    fx=report.get("fx")
    def amount(x):
        return f"{x:,.0f}달러"+(f"(약 {x*fx['rate']:,.0f}원)" if fx else "")
    lines=["[사우디 LPG 월별 계약가격]",f"{report['month']} 선적분 · 기준가격 {direction}"+(" · 정정" if report.get("revision") else ""),
           f"자료 갱신: {report['published']} · FOB 라스타누라, 미터톤당",
           f"프로판: {amount(p[-2])} → {amount(p[-1])} ({p[-1]-p[-2]:+,.0f}달러, {(p[-1]/p[-2]-1)*100:+.2f}%)",
           f"부탄: {amount(b[-2])} → {amount(b[-1])} ({b[-1]-b[-2]:+,.0f}달러, {(b[-1]/b[-2]-1)*100:+.2f}%)"]
    if direction=="동반 인하" and streak:lines.append(f"직전 {streak}개월 동반 인상 종료(확보한 월별 시계열 기준).")
    lines.extend(["","[의미]",
        ("LPG 수입·프로판 원료 비용 완화 가능. 판매단가·운임·환율과 실제 이익은 별도." if direction=="동반 인하" else
         "LPG 수입·프로판 원료 비용 상승 가능. 판매단가·운임·환율과 실제 이익은 별도." if direction=="동반 인상" else
         "프로판·부탄 가격과 제품 구성별 구매원가를 분리해 확인."),
        "LNG·원유·국내 소매가격과 별개. 직접 가격 조정 원인은 미확인.",
        "확인: 다음 계약월 CP·중동 선적·아시아 현물·운임·환율·석유화학 제품마진.",
        "검증: 월별 공개 기준가격표와 별도 공개자료 일치. 회사 성명 원문 직접 확인 전."])
    if fx:
        lines.extend([f"환산: ECB 교차환율 {fx['rate']:.2f}원/달러 ({fx['date']}); 시장 참고 {fx['market_rate']:.2f}원 대조.",
                      "원문: "+fx["source"]])
    else: lines.append("원화 환산: 동일 기준의 독립 환율 확인 실패 시 미표시.")
    for source in report["sources"][:3]: lines.extend([source["label"],"원문: "+source["url"]])
    return "\n".join(lines)


_LPG_PREVIOUS_RUN=run_monitor
def _lpg_overlay(current):
    result=_LPG_PREVIOUS_RUN(current)
    if result!=0 or os.getenv("TELEGRAM_TEST","false").lower()=="true": return result
    # Existing success history and any pending independent event are retained.
    try:
        state=json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(state.get("alerted_events",{}),dict): raise ValueError("state")
    except (OSError,ValueError,AttributeError):
        print("lpg_source_status=existing_state_unreadable; no_send");return result
    report,status=_lpg_fetch(current,state)
    print("lpg_source_status="+status,flush=True)
    if SUMMARY_PATH.exists():
        with SUMMARY_PATH.open("a",encoding="utf-8") as f:
            f.write("\n- LPG 월별 계약가격: "+status+"\n")
    if report is None:return result
    prior=BODY_PATH.read_text(encoding="utf-8").strip() if BODY_PATH.exists() else ""
    if prior and not all(x.exists() for x in (TITLE_PATH,PENDING_STATE_PATH,ALERT_JSON_PATH)):
        print("lpg_source_status=prior_metadata_incomplete");return result
    body=(prior+"\n\n" if prior else "")+_lpg_message(report)
    if len(body)>3000:
        print("lpg_source_status=deferred_preserve_existing");return result
    key=report["event_id"];stamp=current.astimezone(KST).isoformat(timespec="seconds")
    if prior:
        pending=json.loads(PENDING_STATE_PATH.read_text(encoding="utf-8"))
        metadata=json.loads(ALERT_JSON_PATH.read_text(encoding="utf-8"))
        if not isinstance(pending.get("alerted_events"),dict):return result
        pending["alerted_events"][key]=stamp
        title=TITLE_PATH.read_text(encoding="utf-8").strip()
    else:
        title="사우디 아람코 LPG 계약가격 변화"
        pending=build_pending_state(state,key,_LPG_KIND,current,state.get("last_market") or {})
        metadata={"test_mode":False,"created_at_kst":stamp,"event_kind":_LPG_KIND,"event_id":key}
    pending["alerted_events"]={**state.get("alerted_events",{}),**pending["alerted_events"]}
    metadata["saudi_lpg_cp"]=report
    BODY_PATH.write_text(body+"\n",encoding="utf-8")
    TITLE_PATH.write_text(title+"\n",encoding="utf-8")
    ALERT_JSON_PATH.write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    PENDING_STATE_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("lpg_pending_delivery_not_confirmed=true event_id="+key,flush=True)
    return result

run_monitor=_lpg_overlay


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--finalize", action="store_true")
    args = parser.parse_args()
    if args.finalize:
        return finalize_state()
    return run_monitor(now_utc())


if __name__ == "__main__":
    raise SystemExit(main())
