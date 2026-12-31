#!/usr/bin/env python3
"""KHS trusted policy-news watch.

This lane is intentionally separate from the official-source policy watcher.
It catches high-impact policy news reported by trusted outlets before an
agency posts a formal release, and labels every alert as "공식 확인 전".
"""

from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html
import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from khs_china_robot_export_control import (
        RULE_KEY as CHINA_ROBOT_RULE, EVENT_KEY as CHINA_ROBOT_EVENT,
        OFFICIAL_URL as CHINA_ROBOT_URL, ANNOUNCED as CHINA_ROBOT_ANNOUNCED,
        official_body_verified as china_robot_body_verified, is_baseline_reprint as china_robot_reprint,
        detailed_scope_verified as china_robot_scope_verified, detailed_scope_bullets as china_robot_scope_bullets,
        CONTEXT_EVENT_KEY as CHINA_ROBOT_CONTEXT, CONTEXT_RECOVERY_URL, CONTEXT_RECOVERY_TITLE,
        CONTEXT_PRESS_HOSTS, tesla_context_evidence,
    )
except ImportError:
    from scripts.khs_china_robot_export_control import (
        RULE_KEY as CHINA_ROBOT_RULE, EVENT_KEY as CHINA_ROBOT_EVENT,
        OFFICIAL_URL as CHINA_ROBOT_URL, ANNOUNCED as CHINA_ROBOT_ANNOUNCED,
        official_body_verified as china_robot_body_verified, is_baseline_reprint as china_robot_reprint,
        detailed_scope_verified as china_robot_scope_verified, detailed_scope_bullets as china_robot_scope_bullets,
        CONTEXT_EVENT_KEY as CHINA_ROBOT_CONTEXT, CONTEXT_RECOVERY_URL, CONTEXT_RECOVERY_TITLE,
        CONTEXT_PRESS_HOSTS, tesla_context_evidence,
    )

try:
    from khs_china_supply_impact import (
        RULE_KEY as CHINA_SUPPLY_RULE, ROBOT_MARKET_EVENT, MINERAL_EVENT, ROBOT_COST_EVENT,
        CASES as CHINA_SUPPLY_CASES, japan_notice_verified, report_verified as china_supply_report_verified,
        story_profile as china_supply_story_profile,
    )
except ImportError:
    from scripts.khs_china_supply_impact import (
        RULE_KEY as CHINA_SUPPLY_RULE, ROBOT_MARKET_EVENT, MINERAL_EVENT, ROBOT_COST_EVENT,
        CASES as CHINA_SUPPLY_CASES, japan_notice_verified, report_verified as china_supply_report_verified,
        story_profile as china_supply_story_profile,
    )

try:
    import khs_supply_policy_signals as supply_signals
    from khs_ndaa_ai_policy import (
        NDAA_KEY, UGV_EVENT_KEY as NDAA_UGV_EVENT_KEY,
        collect_ndaa_items, get_source_failures as ndaa_source_failures,
    )
except ImportError:
    from scripts import khs_supply_policy_signals as supply_signals
    from scripts.khs_ndaa_ai_policy import (
        NDAA_KEY, UGV_EVENT_KEY as NDAA_UGV_EVENT_KEY,
        collect_ndaa_items, get_source_failures as ndaa_source_failures,
    )

try:
    from khs_bis_remote_rule import (
        collect_current_bis_items, get_source_failures as bis_current_source_failures,
    )
except ImportError:
    from scripts.khs_bis_remote_rule import (
        collect_current_bis_items, get_source_failures as bis_current_source_failures,
    )

try:
    from khs_policy_alert_explainer import ensure_explained
    from khs_article_detail import ArticleHTMLParser, extract_article_detail
except ImportError:  # pragma: no cover - supports module-style local tests.
    from scripts.khs_policy_alert_explainer import ensure_explained
    from scripts.khs_article_detail import ArticleHTMLParser, extract_article_detail
try:
    from khs_compact_text import concise_text
except ImportError:  # pragma: no cover - supports module-style local tests.
    from scripts.khs_compact_text import concise_text
try:
    from khs_source_fetch import (
        fetch_text as fetch_policy_source_with_fallback,
        record_source_failure as record_policy_source_failure,
    )
except ImportError:
    from scripts.khs_source_fetch import (
        fetch_text as fetch_policy_source_with_fallback,
        record_source_failure as record_policy_source_failure,
    )

KST = ZoneInfo("Asia/Seoul")
UTC = dt.timezone.utc
ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "out"
DATA_DIR = ROOT / "data"
SEEN_PATH = DATA_DIR / "khs_trusted_policy_news_seen.json"
ALERT_PATH = OUT_DIR / "khs_trusted_policy_news_alert.md"
AI_FORCE_ALERT_PATH = OUT_DIR / "khs_ai_force_policy_alert.md"
AI_FORCE_TITLE_PATH = OUT_DIR / "khs_ai_force_policy_title.txt"

# EU-China cases share the existing policy delivery lane and state files.
# Official agreement is separate from press estimates and a binding EU legal act.
EU_HYBRID_OFFICIAL = (
    ("https://www.mofcom.gov.cn/syxwfb/art/2026/art_d6a5e2c4e62740868c7f1a7cd061f84a.html",
     ("混动汽车", "2024", "2025", "30.2万", "非歧视", "世贸组织")),
    ("https://english.mofcom.gov.cn/News/SpokesmansRemarks/art/2026/art_9c5d95356d984390af922150976cc853.html",
     ("hybrid vehicles", "2024", "2025", "302,000", "non-discrimination", "wto")),
    ("https://audiovisual.ec.europa.eu/en/media/video/I-295803",
     ("hybrid", "china", "commissioner", "09/10/2026")),
)
EU_SECTOR_PRESS_CASES = (
    ("https://businessmirror.com.ph/2026/10/26/eu-plans-to-hit-china-with-more-import-curbs/",
     "2026-10-26", "BusinessMirror (Bloomberg 보도 인용)",
     ("eu plans to hit china with more import curbs", "chemicals", "furniture", "machinery", "2027", "bloomberg"),
     "furniture-reported"),
    ("https://www.investing.com/news/economic-indicators/eu-ministers-vow-to-tackle-china-shock-20-through-talks-with-beijing-4969048",
     "2026-10-23", "Investing.com (Reuters 보도 인용)",
     ("eu ministers vow", "china shock", "chemicals", "machinery", "reuters"),
     "chemicals-discussed"),
)

# 2026-10-29 FCC drone cellular band decision is one policy event, distinct
# from the 2026-10-08 draft and later Federal Register effectiveness.
FCC_800_UAS_RELEASE_SOURCES = (
    ("https://www.fcc.gov/document/fcc-opens-more-cellular-spectrum-drones",
     "미 연방통신위원회(FCC) 공식 발표", True),
    ("https://www.lightreading.com/regulatory-politics/fcc-clears-drone-operations-in-800mhz-band",
     "Light Reading (FCC 보도자료 재인용)", False),
    ("https://www.benton.org/headlines/fcc-opens-more-cellular-spectrum-drones",
     "Benton Institute (FCC 보도자료 재인용)", False),
    ("https://dronelife.com/2026/10/29/fcc-opens-cellular-spectrum-drones-800-mhz/",
     "DRONELIFE (독립 보도)", False),
)

OFFICIAL_DIRECT_STORIES = {
    "us_dhs_deepseek_federal_civilian_exclusion": (
        ("https://www.govinfo.gov/content/pkg/FR-2026-10-20/html/2026-21447.htm",
         "Notice of Order Regarding Exclusion and Removal of DeepSeek Products From Federal Civilian Executive Branch Information Technology Systems and Procurements",
         "U.S. DHS / Federal Register"),
    ),
    "us_treasury_coins_biotechnology_outbound_nprm": (
        ("https://home.treasury.gov/news/press-releases/sb0667",
         "Treasury Issues Proposed Rule to Implement Comprehensive Outbound Investment National Security Act",
         "U.S. Department of the Treasury"),
    ),
    # Primary evidence: 2026-10-07 Treasury release, not a robot-maker SDN designation.
    "us_treasury_outbound_ai_robotics_enforcement": (
        # Treasury-managed GovDelivery bulletin carries the identical 2026-10-07
        # press release. Read it independently because home.treasury.gov can
        # return 403/timeouts to GitHub runners.
        (
            "https://content.govdelivery.com/accounts/USTREAS/bulletins/42e501d",
            "Treasury Announces Enforcement Penalty for Violation of Outbound Program",
            "U.S. Department of the Treasury (USTREAS official bulletin)",
        ),
        (
            "https://home.treasury.gov/news/press-releases/sb0652",
            "Treasury Announces Enforcement Penalty for Violation of Outbound Program",
            "U.S. Department of the Treasury",
        ),
    ),
    "us_congress_chinese_optical_transceiver_restriction": (
        (
            "https://www.mccormick.senate.gov/news/press-releases/senators-mccormick-gallego-cornyn-fetterman-introduce-bill-to-keep-chinese-transceivers-out-of-u-s-national-security-systems/",
            "SENATORS MCCORMICK, GALLEGO, CORNYN, FETTERMAN INTRODUCE BILL TO KEEP CHINESE TRANSCEIVERS OUT OF U.S. NATIONAL SECURITY SYSTEMS",
            "U.S. Senate (Sen. Dave McCormick)",
        ),
    ),
    "us_dow_project_meridian_future_warfare": (
        (
            "https://www.mitre.org/news-insights/publication/project-meridian",
            "Project Meridian",
            "MITRE",
        ),
        (
            "https://www.army.mil/article/295897/hegseth_delivers_state_of_the_force_address_outlines_series_of_new_initiatives",
            "Hegseth delivers 'State of the Force' address, outlines series of new initiatives",
            "U.S. Army",
        ),
    ),
    "us_dow_autonomous_warfare_execution": (
        (
            "https://www.army.mil/article/295897/hegseth_delivers_state_of_the_force_address_outlines_series_of_new_initiatives",
            "Hegseth delivers 'State of the Force' address, outlines series of new initiatives",
            "U.S. Army",
        ),
        (
            "https://www.army.mil/article/295913/army_announces_futures_and_autonomous_systems_command",
            "Army announces Futures and Autonomous Systems Command",
            "U.S. Army",
        ),
    ),
}

# Existing KHS policy lane: China remote use of U.S. GPUs in overseas data centers.
# A November 11 press report is NOT a published BIS rule or an effective ban.
BIS_GPU_REMOTE_KEY = "us_bis_overseas_gpu_remote_access_rule"
BIS_GPU_REMOTE_BASELINE_KST = dt.datetime(2026, 11, 12, 11, 52, tzinfo=KST)
BIS_GPU_REMOTE_PRESS_SOURCES = (
    ("https://www.theinformation.com/articles/commerce-department-finalizing-long-awaited-ai-remote-access-rule",
     "The Information (원문 기사)"),
    ("https://www.theinformation.com/topics/ai-remote-access-rule",
     "The Information (발행사 주제별 원문 색인)"),
    ("https://uk.investing.com/news/stock-market-news/us-finalizing-rule-to-block-chinas-remote-ai-chip-access-the-information-4976036",
     "Investing.com (The Information 보도 재인용)"),
)
BIS_GPU_REMOTE_FR_QUERIES = (
    "https://www.federalregister.gov/api/v1/documents.json?"
    "conditions%5Bterm%5D=0694-AK50&order=newest&per_page=20",
    "https://www.federalregister.gov/api/v1/documents.json?"
    "conditions%5Bterm%5D=remote+access+advanced+computing&order=newest&per_page=20",
    "https://www.federalregister.gov/api/v1/documents.json?"
    "conditions%5Bterm%5D=cloud+computing+export+controls+China&order=newest&per_page=20",
)


# These two events are independent from a news story predicting a remote-access rule.
# 2025-05-13: BIS announced non-enforcement and FUTURE formal repeal; the
# 2025 press release is not evidence that repeal was legally completed.
BIS_GPU_REMOTE_FOLLOWUP_FR_QUERIES = (
    ("diffusion",
     "https://www.federalregister.gov/api/v1/documents.json?"
     "conditions%5Bterm%5D=Framework+for+Artificial+Intelligence+Diffusion+rescission&order=newest&per_page=20"),
    ("megaspeed",
     "https://www.federalregister.gov/api/v1/documents.json?"
     "conditions%5Bterm%5D=Megaspeed+Entity+List&order=newest&per_page=20"),
)

# Verified FCC event identities: use first-party documents, not headline reprints.
FCC_VERIFIED_CASES = {
    "us_fcc_hisilicon_first_component_enforcement": {
        "url": "https://docs.fcc.gov/public/attachments/DOC-426130A1.txt",
        "date": "October 22, 2026",
        "markers": ("fcc blocks two devices containing foreign surveillance chips", "hisilicon", "dashboard camera", "wireless video transmitter"),
    },
    "us_fcc_intel_agv_one_year_waiver": {
        "url": "https://docs.fcc.gov/public/attachments/DA-26-1146A1.txt",
        "date": "October 22, 2026",
        "markers": ("da 26-1146", "intel", "automated guided vehicles", "waiver"),
    },
}

OFFICIAL_API_STORIES = {
    # Official Federal Register publication of the 2026-10-22 COINS proposal
    # is scheduled for 2026-10-26 (FR document 2026-21786). Read the full
    # official text, not only the metadata abstract, before confirming biotech.
    "us_treasury_coins_biotechnology_outbound_nprm": (
        ("https://www.federalregister.gov/api/v1/documents.json?conditions%5Bterm%5D=Outbound+Investment+Security+Program+Regulations&order=newest&per_page=20",
         "2026-21786", "미 연방관보·미 재무부"),
    ),
    "us_dhs_deepseek_federal_civilian_exclusion": (
        ("https://www.federalregister.gov/api/v1/documents.json?conditions%5Bterm%5D=DeepSeek&order=newest&per_page=100",
         "2026-21447", "미 국토안보부 연방관보"),
    ),
    "us_fcc_upper_c_band_auction115": (
        (
            "https://www.federalregister.gov/api/v1/documents.json?conditions%5Bterm%5D=Auction+115+Upper+C-Band&order=newest&per_page=20",
            "2026-15725",
            "미 연방관보 FCC",
        ),
    ),
    "global_korea_policy_shock_broad": (
        (
            "https://www.federalregister.gov/api/v1/documents/2026-24848.json",
            "2026-24848",
            "미 연방관보·미 상무부",
        ),
    ),
}

KOREA_OCTG_AD_REVIEW_DOC = "2026-24848"
KOREA_OCTG_AD_REVIEW_EVENT = "us-korea-octg-ad-review-2024-2025-preliminary"
KOREA_OCTG_AD_REVIEW_URL = (
    "https://www.federalregister.gov/documents/2026/12/08/2026-24848/"
    "certain-oil-country-tubular-goods-from-the-republic-of-korea-preliminary-results-and-rescission-in"
)
KOREA_OCTG_RESCINDED_COMPANIES = (
    "Dong-A Steel Co., Ltd.", "HiSteel Co., Ltd.",
    "K Steel Corporation on Behalf of MS", "Kukje Steel Co., Ltd.",
    "MSTEEL Co., Ltd.", "Nissei Trading Co., Ltd.",
    "POSCO International Corporation", "Sung Won Steel Co., Ltd.",
    "TGS Pipe Co. Ltd.",
)

# FCC final Commission items are exposed as plain-text attachments even when
# the public document landing page is not reliably indexed by Google News.
# Fetching the official text directly keeps these three tracks first-party and replay-safe.
OFFICIAL_TEXT_STORIES = {
    "us_fcc_space_nepa_reform": (
        (
            "https://docs.fcc.gov/public/attachments/FCC-26-64A1.txt",
            "https://docs.fcc.gov/public/attachments/FCC-26-64A1.pdf",
            "FCC 26-64",
            "Federal Communications Commission",
        ),
    ),
    "us_fcc_satellite_spectrum_abundance": (
        (
            "https://docs.fcc.gov/public/attachments/FCC-26-65A1.txt",
            "https://docs.fcc.gov/public/attachments/FCC-26-65A1.pdf",
            "FCC 26-65",
            "Federal Communications Commission",
        ),
    ),
    "us_fcc_satellite_spectrum_followon_fnprm": (
        (
            "https://docs.fcc.gov/public/attachments/FCC-26-65A1.txt",
            "https://docs.fcc.gov/public/attachments/FCC-26-65A1.pdf",
            "FCC 26-65",
            "Federal Communications Commission",
        ),
    ),
    "us_fcc_foreign_energy_inverter_ban": (
        (
            "https://docs.fcc.gov/public/attachments/DA-26-786A1.txt",
            "https://docs.fcc.gov/public/attachments/DA-26-786A1.pdf",
            "DA 26-786",
            "Federal Communications Commission",
        ),
        (
            "https://docs.fcc.gov/public/attachments/DA-26-870A1.txt",
            "https://docs.fcc.gov/public/attachments/DA-26-870A1.pdf",
            "DA 26-870",
            "Federal Communications Commission",
        ),
        (
            "https://docs.fcc.gov/public/attachments/DA-26-957A1.txt",
            "https://docs.fcc.gov/public/attachments/DA-26-957A1.pdf",
            "DA 26-957",
            "Federal Communications Commission",
        ),
        (
            "https://docs.fcc.gov/public/attachments/DA-26-996A1.txt",
            "https://docs.fcc.gov/public/attachments/DA-26-996A1.pdf",
            "DA 26-996",
            "Federal Communications Commission",
        ),
    ),
}


# These are three separate, confirmed 2026-10-19 Chinese export-control
# announcements. The Ministry's older /zcfb/blgg/gg/ index does not list all
# current policy categories. Read the exact primary release, then the separate
# official Ministry-hosted mirror if necessary. Never infer a ban from a headline.
# Announcement 48 is distinct from the 49-51 export-control notices:
# its proposed prohibited/restricted catalogue is NOT yet final, but the
# temporary pre-export technology registration is already in force.
MOFCOM_TECH_48 = {
    "key": "china_mofcom_2026_technology_catalogue48",
    "urls": (
        "https://www.mofcom.gov.cn/zfxxgk/fdzdgknr/ztfl/blgg/art/2026/art_718071a95e6948cdb652e2f08f422673.html",
        "https://www.mofcom.gov.cn/xwfb/xwfyrth/art/2026/art_d7661dbf62794345a221404f82a25959.html",
    ),
    "markers": ("2026年第48号", "中国禁止出口限制出口技术目录", "人工智能", "生物医药", "光伏", "出口前登记"),
    "source": "중국 상무부·과학기술부",
}

def mofcom_tech_48_body_verified(raw: str) -> bool:
    plain = re.sub(r"\s+", "", clean_text(raw)).lower()
    return all(marker.lower() in plain for marker in MOFCOM_TECH_48["markers"])

MOFCOM_2026_POLICY_NOTICES = {
    "china_mofcom_2026_drone_controls": {
        "number": "49",
        "urls": (
            "https://www.mofcom.gov.cn/zcfb/dwmygl/art/2026/art_6476d897af164126a97baf440726d538.html",
            "https://hzf.mofcom.gov.cn/article/ggfw/zcfg/zcfgdwmy/zcfgdwmyxx/202610/8776.html",
        ),
        "markers": ("公告2026年第49号", "9A012.a", "9E901", "2026年11月18日"),
        "source": "중국 상무부·해관총서·중앙군사위원회 장비발전부",
        "actual_bullets": (
            "공고 제49호는 조건에 해당하는 드론, 자동조종장치, 항공기 엔진·통신장치, 비행제어·군집제어·자율항법 기술 및 특정 부품의 수출허가 기준을 조정했습니다.",
            "9A012.a는 가시거리 밖 비행과 항속 30분~3시간·46.3km/h 돌풍 비행능력 또는 항속 3시간 이상 등 세부 요건으로 판정합니다.",
            "일부 9A012.a.1 물품은 등록 방식, 지정 전시회 반출은 조건부 등록 방식, 합규기업은 통용허가 등 예외를 명시합니다.",
        ),
        "scope_note": "모든 민간 드론의 전면 수출금지가 아닙니다. 2026년 8월 5일 제34호의 미국향 엄격 심사는 별도 기존 조치입니다.",
        "next": "11월 18일 시행·정정공고, 9A012/9E901 적용 제품과 수출허가·최종사용자, 한국 부품 공급망·미국 조달 변화를 확인합니다.",
    },
    "china_mofcom_2026_tunnel_machine_controls": {
        "number": "50",
        "urls": (
            "https://www.mofcom.gov.cn/zwgk/zcfb/art/2026/art_9ce34ccfa6c040d7a4f7622f89133be5.html",
            "https://hzf.mofcom.gov.cn/article/ggfw/zcfg/zcfgdwmy/zcfgdwmyxx/202610/8777.html",
        ),
        "markers": ("公告2026年第50号", "2B906", "2B904", "2026年11月18日"),
        "source": "중국 상무부·해관총서",
        "actual_bullets": (
            "공고 제50호는 전단면 터널굴착기(2B906), 보행식 굴착기(2B904), 고원용 습식 콘크리트 분사장비(2B903)와 주요 부품·기술을 포함합니다.",
            "중국과 분쟁이 있는 민감 국가·지역에는 수출허가가 필요하지만, 다른 국가·지역은 원칙적으로 등록 후 수출증빙 발급 방식입니다.",
            "관세 신고에 이중용도 품목 코드와 성능정보를 요구하며, 신고 진위가 의심될 경우 물품 통관이 보류될 수 있습니다.",
        ),
        "scope_note": "모든 터널굴착기의 전 세계 수출금지가 아니며, 대상국별 허가와 등록·재수출 제한을 구분합니다.",
        "next": "민감 국가·지역의 구체적 범위, 수출등록·허가 소요기간, 해외 철도·터널 공사와 대체 공급사 주문을 확인합니다.",
    },
    "china_mofcom_2026_dredging_controls": {
        "number": "51",
        "urls": (
            "https://www.mofcom.gov.cn/zwgk/zcfb/art/2026/art_24e42675dd30435a944eee87427a94d2.html",
            "https://hzf.mofcom.gov.cn/article/ggfw/zcfg/zcfgdwmy/zcfgdwmyxx/202610/8778.html",
        ),
        "markers": ("公告2026年第51号", "8A901.f.1", "8A901.f.3", "2026年11月18日"),
        "source": "중국 상무부·해관총서",
        "actual_bullets": (
            "공고 제51호는 준설 펌프(흡입구 내경 0.55m 이상·최고 회전수 400rpm 이하), 특정 펌프 하우징·임펠러를 통제합니다.",
            "흡입관 지름 0.55m 이상 준설 헤드와 커터 지름 2.1m 이상 준설 날 등도 규정하며 대상 품목에 수출허가를 요구합니다.",
            "성능 기준에 근접한 비대상 장비도 구체적 사양을 신고해야 하며, 세관의 의심 심사 중 통관이 정지될 수 있습니다.",
        ),
        "scope_note": "준설선 전체와 모든 부품을 일괄 금지하는 규정이 아니라 상세 규격별 수출허가·신고 조정입니다.",
        "next": "11월 18일 적용 목록, 준설선 조달·부품 대체, 준설 공사 발주 지연과 국내 조선·해양장비 공급계약을 확인합니다.",
    },
}

def mofcom_notice_body_verified(raw: str, rule_key: str) -> bool:
    spec = MOFCOM_2026_POLICY_NOTICES.get(rule_key)
    if spec is None:
        return False
    normalized = re.sub(r"\s+", "", clean_text(raw)).lower()
    return all(marker.lower() in normalized for marker in spec["markers"])

def mofcom_notice_stage(now: dt.datetime) -> str:
    # Date alone cannot confirm whether a later suspension/amendment occurred.
    return "effective-date-arrived" if now.astimezone(KST).date() >= dt.date(2026, 11, 18) else "announced"

ANALYST_DIRECT_STORIES = {
    "us_fcc_chinese_optical_transceiver_ban": (
        (
            "https://money.udn.com/money/story/5612/9791710",
            "https://money.udn.com/money/story/5612/9791710",
            "美訂光通訊新規 台鏈利多 聯亞、華星光等迎轉單",
            "經濟日報",
            "2026-10-03T02:43:54+08:00",
        ),
        (
            "https://money.udn.com/money/story/5612/9790549",
            "https://money.udn.com/money/story/5612/9790549",
            "FCC 光模組限制即將出爐？台、美供應鏈皆有望受惠",
            "經濟日報",
            "2026-10-02T13:14:04+08:00",
        ),
    ),
}

DIRECT_STORY_URLS = {
    "us_treasury_coins_biotechnology_outbound_nprm": (
        ("https://apnews.com/article/b742c292ff8eb19e6a4c8cf03d4d66b9",
         "https://apnews.com/article/b742c292ff8eb19e6a4c8cf03d4d66b9"),
        ("https://www.reuters.com/world/us-treasury-drops-venezuela-countries-facing-outbound-us-investment-restrictions-2026-10-22/",
         "https://www.reuters.com/world/us-treasury-drops-venezuela-countries-facing-outbound-us-investment-restrictions-2026-10-22/"),
    ),
    "us_fcc_chinese_optical_transceiver_ban": (
        (
            "https://www.devdiscourse.com/article/politics/3959328-exclusive-trump-administration-drafting-ban-on-chinese-data-center-devices-sources-say",
            "https://www.reuters.com/world/trump-administration-drafting-ban-chinese-data-center-devices-sources-say-2026-08-04/",
        ),
    ),
}
FCC_OPTICS_RULE = "us_fcc_chinese_optical_transceiver_ban"
FCC_OPTICS_FOLLOWUP = "us-fcc-optical-transceiver-pursuit-despite-industry-opposition"
JETSON_EXPORT_RULE = "us_nvidia_jetson_china_export_controls"
JETSON_BASELINE_URL = "https://www.ekn.kr/web/view.php?key=20261124023103917"
JETSON_BASELINE_DATE = dt.date(2026, 11, 24)
JETSON_FR_QUERIES = tuple(
    "https://www.federalregister.gov/api/v1/documents.json?" + urllib.parse.urlencode({
        "conditions[term]": term, "order": "newest", "per_page": 30,
    })
    for term in (
        "Nvidia Jetson China export controls",
        "Jetson robotics export China",
    )
)
FCC_OPTICS_BASELINE = dt.datetime(2026, 11, 17, 20, 2, tzinfo=KST)
FCC_OPTICS_RECOVERY_SOURCES = (
    (
        "https://www.devdiscourse.com/article/international/4008502-exclusive-trumps-china-data-center-curb-advances-despite-amazon-google-meta-lobbying",
        "Trump's China data center curb advances despite Amazon, Google, Meta lobbying",
    ),
    (
        "https://ca.finance.yahoo.com/news/exclusive-trumps-china-data-center-110205801.html",
        "Trump's China data center curb advances despite Amazon, Google, Meta lobbying",
    ),
)
FCC_OPTICS_PRESS_HOSTS = {
    "www.reuters.com": "Reuters",
    "www.devdiscourse.com": "Devdiscourse (Reuters 기사 전문)",
    "ca.finance.yahoo.com": "Yahoo Finance (Reuters 기사 전문)",
    "finance.yahoo.com": "Yahoo Finance (Reuters 기사 전문)",
}
TITLE_PATH = OUT_DIR / "khs_trusted_policy_news_title.txt"
ALERTS_JSON_PATH = OUT_DIR / "khs_trusted_policy_news_alerts.json"

MAX_AGE_HOURS = int(os.getenv("KHS_TRUSTED_NEWS_MAX_AGE_HOURS", "72"))
RULE_MAX_AGE_HOURS = {
    "us_fcc_800mhz_uas_cellular_authorization": 24 * 21,
    BIS_GPU_REMOTE_KEY: 24 * 21,
    "eu_china_hybrid_vehicle_safeguard": 24 * 45,
    "eu_china_sector_import_safeguards": 24 * 30,
    # One-time recovery lane for the already-official Auction 115 schedule plus
    # the later FCC Chair $100B multi-auction context that was missed on Telegram.
    "us_fcc_upper_c_band_auction115": 24 * 75,
    # These FCC items were released before their dedicated rules produced a
    # confirmed Telegram delivery. Keep a bounded recovery window so the missed
    # official stages can be sent once, then semantic seen-state prevents repeats.
    "us_fcc_space_nepa_reform": 24 * 14,
    "us_fcc_satellite_spectrum_abundance": 24 * 14,
    "us_fcc_satellite_spectrum_followon_fnprm": 24 * 14,
    # The robot/inverter Covered List baseline was adopted on 2026-07-28.
    # Keep a bounded recovery window for source verification, while the
    # semantic event key below prevents article republication dates from
    # becoming false "new official stage" alerts.
    "us_fcc_foreign_energy_inverter_ban": 24 * 90,
    # Recover the Treasury enforcement release once, not each time it is reprinted.
    "us_dhs_deepseek_federal_civilian_exclusion": 24 * 35,
    "us_treasury_coins_biotechnology_outbound_nprm": 24 * 55,
    "china_mofcom_2026_technology_catalogue48": 24 * 75,
    "us_fcc_hisilicon_first_component_enforcement": 24 * 14,
    "us_fcc_intel_agv_one_year_waiver": 24 * 14,
    "us_treasury_outbound_ai_robotics_enforcement": 24 * 14,
    # One-time recovery for the 2026-10-01 Morgan Stanley 3.2T/65% research
    # story that predates the international outlet parser fix.
    "us_fcc_chinese_optical_transceiver_ban": 24 * 7,
    JETSON_EXPORT_RULE: 24 * 14,
    # Allow the 2026-10-19 official notices through the Nov 18 effective-date checkpoint.
    "china_mofcom_2026_drone_controls": 24 * 40,
    "china_mofcom_2026_tunnel_machine_controls": 24 * 40,
    "china_mofcom_2026_dredging_controls": 24 * 40,
    CHINA_ROBOT_RULE: 24 * 7,
    CHINA_SUPPLY_RULE: 24 * 3,
    # Backfill only the verified launch/current execution stages once; after
    # that semantic event keys prevent republications from becoming new alerts.
    "us_dow_project_meridian_future_warfare": 24 * 7,
    "us_dow_autonomous_warfare_execution": 24 * 7,
}

def max_age_hours_for_rule(rule: "StoryRule") -> int:
    return RULE_MAX_AGE_HOURS.get(rule.key, MAX_AGE_HOURS)

FORMAT_VERSION = "trusted-policy-news-v1"

TRUSTED_SOURCES = {
    "european commission",
    "european council",
    "european parliament",
    "official journal of the european union",
    "u.s. department of state",
    "us department of state",
    "united states department of state",
    "state department",
    "department of state",
    "politico",
    "federal communications commission",
    "fcc",
    "reuters",
    "bloomberg",
    "the wall street journal",
    "wall street journal",
    "financial times",
    "cnbc",
    "marketwatch",
    "ap news",
    "associated press",
    "world health organization",
    "world health organization (who)",
    "who",
    "world meteorological organization",
    "world meteorological organization (wmo)",
    "wmo",
    "gov.uk",
    "uk government",
    "department for business and trade",
    "trade remedies authority",
}

SOURCE_PRIORITY = {
    "european commission": 0,
    "official journal of the european union": 0,
    "u.s. department of state": 0,
    "us department of state": 0,
    "united states department of state": 0,
    "state department": 0,
    "department of state": 0,
    "european council": 1,
    "european parliament": 1,
    "federal communications commission": 0,
    "fcc": 0,
    "reuters": 1,
    "bloomberg": 2,
    "the wall street journal": 3,
    "wall street journal": 3,
    "financial times": 4,
    "cnbc": 5,
    "marketwatch": 6,
    "ap news": 7,
    "associated press": 7,
    "world health organization": 0,
    "world health organization (who)": 0,
    "who": 0,
    "world meteorological organization": 0,
    "world meteorological organization (wmo)": 0,
    "wmo": 0,
    "gov.uk": 0,
    "uk government": 0,
    "department for business and trade": 0,
    "trade remedies authority": 0,
    "mitre": 0,
    "u.s. army": 0,
    "us army": 0,
    "politico": 8,
}

TRUSTED_WIRE_RELAY_SOURCES = {
    "aol.com",
    "devdiscourse",
    "devdiscourse.com",
    "investing.com",
    "kfgo",
    "kfgo am",
    "kfgo-am",
}


@dataclass(frozen=True)
class StoryRule:
    key: str
    title: str
    google_queries: tuple[str, ...]
    required_groups: tuple[tuple[str, ...], ...]
    core: str
    impact: str
    point: str
    counter: str
    sectors: str
    impacts: tuple[str, ...]
    paths: tuple[str, ...]
    follow_up: str
    trusted_sources: tuple[str, ...] = ()


STORY_RULES = (
    StoryRule(
        key=supply_signals.RULE_KEY,
        title="미국·EU·중국 공급망 규제 변경",
        google_queries=(),
        required_groups=(("공급망", "조달", "수출", "수입"),),
        core="공급망 정책의 실제 변경 단계와 적용 대상을 원문별로 구분합니다.",
        impact="소재·로봇·차량·배터리 공급망 | 원가·조달·시간표",
        point="거래 허가와 실물 이동, 조달 가능성과 수주를 구분합니다.",
        counter="법안·조사·언론 보도만으로 규제 시행이나 기업 수주를 단정하지 않습니다.",
        sectors="소재·전력변환·로봇·자동차·배터리",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("보도", "공식 절차", "확정", "실제 거래"),
        follow_up="최종 적용 조건과 시행일, 실제 통관·공급계약을 확인합니다.",
    ),
    StoryRule(
        key=NDAA_KEY,
        title="미 국방수권법·AI 수출통제 4법안 공식 진행",
        google_queries=(),
        required_groups=(("RASA", "MATCH", "OVERWATCH", "Chip Security", "NDAA"),),
        core="미 의회 공식 행동과 해당 문안을 대조해 네 수출통제 법안의 독립 진행을 확인합니다.",
        impact="반도체 장비·유지보수, AI 가속기·클라우드·HBM | 매출·현금흐름·수급·시간표",
        point="입법 단계와 행정규칙·기업별 허가·주문 변화를 나누어 판단합니다.",
        counter="공동 촉구·수정안 제출·NDAA 전체 통과만으로 네 법안의 일괄 제정이나 즉시 시행을 단정하지 않습니다.",
        sectors="반도체 장비·유지보수·AI 가속기·클라우드·HBM",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("촉구", "수정안", "위원회·본회의", "양원 문안·서명", "시행·예외"),
        follow_up="119대 의회 법안 8개와 FY2027 NDAA 2개의 공식 행동·최종 문안·예외·효력일을 확인합니다.",
    ),
    StoryRule(
        key="eu_china_hybrid_vehicle_safeguard",
        title="EU·중국 하이브리드차 수입쿼터 합의·한국산 원산지별 배정 감시",
        google_queries=(
            '"EU" "China" "hybrid" "350,000" "quota" Reuters October 2026',
            '"European Commission" hybrid car safeguard 350000 implementation regulation Korea Japan origin December 2026',
            'site:eur-lex.europa.eu hybrid cars safeguard quota implementing regulation China Korea 2026',
        ),
        required_groups=(
            ("eu", "european union", "european commission", "유럽연합", "欧盟", "중유럽"),
            ("china", "chinese", "중국", "中欧", "对华"),
            ("hybrid", "plug-in", "phev", "하이브리드", "混动"),
            ("quota", "cap", "limit", "safeguard", "restriction", "restriction measure", "쿼터", "할당", "제한", "配额", "非歧视"),
        ),
        core="EU와 중국은 하이브리드·플러그인하이브리드차 수입 축소에 합의했습니다. Reuters가 전한 중국산 첫해 연 35만 대·2년 차부터 연 6% 증가·4년 조건과 EU 법적 시행일은 구분해야 합니다.",
        impact="현대자동차·기아의 한국산 하이브리드 EU 수출, 중국 생산 차량, 유럽 현지공장·자동차부품 | 물량·평균판매단가·시간표",
        point="2026년 중국산 수입 전망 80만 대 대비 첫해 35만 대는 물량상 45만 대 차이지만 실제 판매 감소는 시행·국가별 배정·모델 수요를 확인해야 합니다. EU 생산 차량과 한국에서 EU로 수출하는 차량을 분리합니다.",
        counter="35만 대는 중국산 할당량이라는 외신 보도이며 한국 등 모든 역외국의 합산 총한도가 아닙니다. 한국에 대한 별도 할당량·대상 차종·예외·EU 시행규정은 확정 여부를 재조회해야 합니다.",
        sectors="한국 자동차 수출, 하이브리드차, 자동차부품, 유럽 현지생산, 무역구제",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("양측 합의", "EU 집행규정 제안", "관보 확정·발효", "원산지별 배정", "통관·판매", "계약·실적"),
        follow_up="EU 집행위원회·EUR-Lex의 정식 시행규정과 CELEX 번호, 첫 적용일, 국별 수량(한국·일본 포함), PHEV/HEV 범위, 초과물량 관세 또는 통관중단, 현지생산 예외와 6% 연간 증가를 확인합니다.",
        trusted_sources=("Reuters", "Bloomberg", "Associated Press", "The Guardian", "European Commission", "MOFCOM", "EUR-Lex", "Official Journal of the European Union"),
    ),
    StoryRule(
        key="eu_china_sector_import_safeguards",
        title="EU, 중국산 화학제품·가구·기계류 수입제한 확대 검토",
        google_queries=(
            '"EU Plans to Hit China With More Import Curbs in Early 2027" Bloomberg furniture chemicals',
            'EU China chemicals furniture machinery safeguards import quotas tariffs Bloomberg October 26 2026',
            'site:ec.europa.eu chemicals furniture machinery PET safeguard China 2026 2027',
        ),
        required_groups=(
            ("eu", "european union", "european commission", "유럽연합"),
            ("china", "chinese", "중국"),
            ("chemical", "chemicals", "pet", "plastics", "furniture", "machinery", "기계", "화학", "가구", "에폭시"),
            ("safeguard", "quota", "import curbs", "import cap", "tariff", "restrict imports", "import restrictions", "세이프가드", "수입 제한", "쿼터", "관세"),
        ),
        core="EU가 중국산 화학제품·가구·기계류에 수입할당 또는 관세할당 등의 긴급수입제한조치를 검토하고 있으며, Bloomberg는 이르면 2027년 1분기 제안 가능성을 보도했습니다.",
        impact="EU 화학수지·PET·에폭시·유리섬유·가구·산업기계 수급과 한국 수출기업의 가격·물량 | 돈 버는 능력·시간표",
        point="EU 내 제조업을 보호하는 대중국 수입대체 가능성과 동시에 한국산을 포함한 역외국 규제 적용 위험이 공존합니다. 한국 업체의 확정 신규 수주·매출은 별도 확인해야 합니다.",
        counter="화학제품·가구·기계류에 대해 10월 26일 기준 EU가 최종 쿼터·관세를 부과한 것은 아닙니다. 특정 품목 코드, 국가별 할당량, 초과 물량의 처리 및 회원국 합의는 미확정입니다.",
        sectors="석유화학·PET·합성수지·에폭시·유리섬유, 가구, 산업기계, 유럽 수입시장",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("EU 통계 평가", "세이프가드 조사", "규칙 제안", "관보·발효", "원산지별 통관·수주"),
        follow_up="EU 집행위원회·EUR-Lex의 품목별 조사개시·잠정·최종 시행규정, PET/에폭시/유리섬유·가구·기계류의 관세품목코드, 수입쿼터·관세할당 여부, 한국산 적용·예외, 중국 보복과 실제 수주 변화를 추적합니다.",
        trusted_sources=("Reuters", "Bloomberg", "European Commission", "Financial Times", "South China Morning Post", "EUR-Lex", "Official Journal of the European Union"),
    ),
    StoryRule(
        key="china_mofcom_2026_technology_catalogue48",
        title="중국, 바이오·AI·태양광 기술 40개 수출목록 개정안과 수출 전 등록 시행",
        google_queries=(
            '"商务部 科技部公告2026年第48号" "出口前登记" 生物医药',
            'China MOFCOM October 16 2026 biotechnology AI photovoltaics export technology catalogue preregistration',
            'China technology export catalogue biotech 40 technology list final licensing October November 2026 Reuters',
        ),
        required_groups=(
            ("商务部", "mofcom", "ministry of commerce", "china", "중국"),
            # A later amendment may cover ONLY biotech, AI, or photovoltaics.
            # Do not silently lose a single-sector final restriction.
            ("生物医药", "biotechnology", "biomedicine", "biopharma", "바이오",
             "人工智能", "artificial intelligence", "인공지능", "光伏", "photovoltaic", "solar", "태양광"),
            ("技术出口", "export technology", "export controls", "export restrictions", "export ban",
             "出口前登记", "技术目录", "export catalogue", "technology catalogue", "수출"),
        ),
        core="중국은 인공지능 23개·바이오의약 5개·태양광 12개 등 40개 기술의 수출목록 개정을 제안하고, 해당 기술의 수출 전 임시 등록을 10월 16일부터 시행했습니다.",
        impact="세포·유전자 치료, 소핵산 의약품, 인공지능 모델·태양광 공정 기술의 해외 이전·기술도입 및 계약 일정 | 돈 버는 능력·할인율·시간표",
        point="수출금지 14개와 제한 26개는 최종 개정안의 제안 범위이며 현재의 등록 의무와 구분합니다. 지식재산권 이전, 중국 내 기술의 해외 사용권 부여, 해외 주체로의 기술 지배권 변경은 현재 등록 검토 대상입니다.",
        counter="모든 중국 바이오 신약·라이선스 계약이 금지된 것은 아닙니다. 소유권 이전 없는 일부 사용권에는 관리 제외 또는 자동허가의 편의 조치가 적용될 수 있습니다.",
        sectors="바이오의약품, 세포·유전자 치료, 소핵산 의약품, 인공지능 모델, 태양광 기술 수출",
        impacts=("돈 버는 능력", "할인율", "시간표"),
        paths=("제48호 공고", "수출 전 등록", "수출금지·제한 목록 의견수렴", "최종 개정·허가 예외", "기술도입 계약"),
        follow_up="2026년 11월 15일 중국 의견수렴 마감, 최종 목록의 14개·26개 범위와 시행일, 임시 등록 종료·기술이전 허가·바이오 사용권 예외 변경 및 실제 계약 영향을 확인합니다.",
        trusted_sources=("Reuters", "Associated Press", "South China Morning Post", "Xinhua"),
    ),
    StoryRule(
        key=CHINA_SUPPLY_RULE,
        title="중국 수출통제: 기업·반도체 공급망 후속 영향",
        google_queries=(),
        required_groups=(("중국",), ("수출",)),
        core="중국 수출통제에 따른 기업과 공급망 영향에 관한 후속 보도를 확인합니다.",
        impact="로봇 기업·반도체 소재부품 장비 공급망",
        point="원문에 확인된 개별 기업과 장비 사례를 시장 전체의 확정 영향과 구분합니다.",
        counter="기존 규제의 후속 보도이며 새 법령이나 모든 기업의 실적 확정이 아닙니다.",
        sectors="로봇, 반도체 소재·부품·장비, 핵심광물",
        impacts=("수급", "시간표"), paths=("기존 공고", "보도", "실제 조달"),
        follow_up="허가·통관, 기업별 납기와 후속 공식 공고를 확인합니다.",
    ),
    StoryRule(
        key=CHINA_ROBOT_RULE,
        title="중국, 일부 보행 로봇·관절·기술 수출허가제 발표",
        google_queries=(),
        required_groups=(("2026年第63号",), ("腿式机器人",), ("出口管制",)),
        core="중국이 12월 29일부터 일부 보행 로봇과 관절·소프트웨어·기술에 수출허가를 요구할 예정입니다.",
        impact="로봇·구동부품·소프트웨어의 중국발 공급과 조달 일정",
        point="제품별 요건과 수출허가 처리에 따라 조달 일정이 달라질 수 있습니다.",
        counter="전면 수출금지가 아니며 로봇 완제품과 소프트웨어·기술의 범위가 다릅니다.",
        sectors="보행 로봇, 로봇 관절·제어 소프트웨어, 공급망",
        impacts=("수급", "시간표"),
        paths=("공고", "시행", "수출허가", "납기"),
        follow_up="후속 정정·유예, 허가 처리 및 실제 조달 영향을 확인합니다.",
    ),
    StoryRule(
        key="china_mofcom_2026_drone_controls",
        title="중국, 드론·자율비행 기술 수출통제 기준 조정 공고 제49호",
        google_queries=(),
        required_groups=(("公告2026年第49号",), ("无人机", "无人驾驶航空器"), ("2026年11月18日",)),
        core="중국 상무부·해관총서·중앙군사위원회 장비발전부가 특정 드론·핵심 부품·비행제어 및 자율항법 기술의 수출통제를 조정했습니다.",
        impact="드론·항공전자·군집비행 기술, 한국 부품 공급망·미국 드론조달 | 수급·시간표·돈 버는 능력",
        point="허가·등록 조건에 따라 중국산 완제품과 핵심 부품의 해외 납기가 달라질 수 있지만, 비중국 업체의 실제 주문은 별도로 확인해야 합니다.",
        counter="허가 편의와 민간용 예외가 있어 전면 수출중단으로 오인하면 안 됩니다.",
        sectors="드론, 비행제어 소프트웨어, 자율항법, 군집제어, 항공전자",
        impacts=("매출·마진·현금흐름", "수급", "시간표"),
        paths=("공식 공고", "수출허가", "제품별 성능요건", "실제 주문"),
        follow_up="공고 제49호 시행·정정, 통제코드, 허가·등록 실제 처리와 업체별 출하·매출을 확인합니다.",
    ),
    StoryRule(
        key="china_mofcom_2026_tunnel_machine_controls",
        title="중국, 터널굴착기·보행식 굴착기 수출통제 공고 제50호",
        google_queries=(),
        required_groups=(("公告2026年第50号",), ("盾构机", "掘进机"), ("2026年11月18日",)),
        core="중국 상무부·해관총서가 터널굴착기·보행식 굴착기·고원용 습식 분사장비 및 핵심 부품·기술에 수출통제를 신설했습니다.",
        impact="해외 터널·지하철·철도 건설공정 및 토목장비 | 납기·설비비·시간표",
        point="민감 국가 허가심사와 그 외 국가의 등록 요건이 공사 납기에 영향을 줄 수 있습니다.",
        counter="민감 국가와 그 밖의 국가에 적용하는 수출절차가 다릅니다.",
        sectors="터널굴착기, 중장비, 철도·도로 건설, 산업기계",
        impacts=("매출·마진·현금흐름", "수급", "시간표"),
        paths=("조달·납기", "수출허가", "국가별 적용", "대체장비"),
        follow_up="공고 제50호의 대상국·허가/등록 구분, 납기와 프로젝트별 신규 발주를 확인합니다.",
    ),
    StoryRule(
        key="china_mofcom_2026_dredging_controls",
        title="중국, 준설선 펌프·준설 장치 수출통제 조정 공고 제51호",
        google_queries=(),
        required_groups=(("公告2026年第51号",), ("挖泥船",), ("2026年11月18日",)),
        core="중국 상무부·해관총서가 일정 규격의 준설 펌프·준설 헤드·준설 날 등 장비와 부품의 수출허가 기준을 조정했습니다.",
        impact="항만·해양공사·준설선 기자재 | 납기·대체조달·시간표",
        point="설비 규격별 수출허가가 해외 준설공사 장비 인도 시점과 부품 비용에 영향을 줄 수 있습니다.",
        counter="통제 품목은 규격으로 정의되므로 모든 준설선 및 부품이 일괄 수출금지되는 것은 아닙니다.",
        sectors="준설선, 산업용 펌프, 항만·해양건설, 조선 기자재",
        impacts=("매출·마진·현금흐름", "수급", "시간표"),
        paths=("수출허가", "기계 성능요건", "대체부품", "납기"),
        follow_up="공고 제51호의 세부 성능·세관심사·허가기간 및 조달가격을 감시합니다.",
    ),
    StoryRule(
        key="china_mofcom_export_controls_tariffs",
        title="중국 상무부, 전략 품목 수출금지·관세 정책 변화",
        google_queries=(
            "Reuters China Ministry of Commerce export ban suspension tariff helium",
            "Bloomberg China MOFCOM export controls tariff rare earth helium gallium",
            "China commerce ministry temporarily bans exports helium Reuters",
            "Reuters China export licensing dual-use items graphite germanium antimony tungsten",
            "Bloomberg China anti-dumping countervailing tariff semiconductor battery materials",
        ),
        required_groups=(
            ("china", "chinese", "mofcom", "ministry of commerce", "商务部"),
            (
                "export ban", "export bans", "suspend exports", "suspended exports",
                "suspend", "suspends", "suspended", "ban", "bans", "banned",
                "export control", "export controls", "export restriction", "export licensing",
                "tariff", "tariffs", "anti-dumping", "antidumping", "countervailing",
                "出口管制", "暂停出口", "停止出口", "禁止出口", "关税", "反倾销", "反补贴",
            ),
        ),
        core="중국 상무부가 전략 품목의 수출 금지·일시 중단·허가제 또는 관세·반덤핑 조치를 발표하거나 준비한다는 신뢰외신 정책 신호입니다.",
        impact="중국 수출통제/핵심소재, 반도체·디스플레이·산업가스, 2차전지·방산 공급망 | 매출·마진·현금흐름·수급·시간표",
        point="적용 품목과 국가가 확정되면 중국산 원료 의존 업체의 조달가격·재고·생산계획과 비중국 대체 공급자의 주문 기대가 동시에 바뀔 수 있습니다.",
        counter="보도 단계이거나 수출 허가 예외·기존 계약 유예·대상국 제한이 있으면 실제 공급 충격은 작을 수 있습니다.",
        sectors="중국 수출통제/핵심소재, 반도체/HBM 공정가스, 디스플레이, 산업가스, 2차전지, 방산/전력전자",
        impacts=("매출·마진·현금흐름", "수급", "시간표"),
        paths=("공급·수요", "원자재 비용", "공급망", "정책 타임라인"),
        follow_up="중국 상무부 공식 공고에서 품목·HS코드·대상국·시행일·예외 허가를 확인하고, 현물가격·리드타임·한국 기업의 중국산 조달 비중이 실제로 변하는지 재확인합니다.",
    ),
    StoryRule(
        key="us_dow_project_meridian_future_warfare",
        title="미 국방부 Project Meridian 미래전 연구·권고 변화",
        google_queries=(
            "\"Project Meridian\" Musk Luckey Gingrich MITRE future warfare",
            "\"Project Meridian\" report recommendations January 28 2027",
            "\"Project Meridian\" Department of War MITRE",
            "\"Project Meridian\" procurement testing fielding contract award",
        ),
        required_groups=(
            ("project meridian",),
            ("future warfare", "future of warfare", "battlefields of the future", "warfare"),
            ("musk", "luckey", "gingrich", "mitre", "emil michael", "chief technology officer", "technology"),
            (
                "commission", "commissioned", "co-direct", "co-director", "participant", "participants",
                "report", "recommendation", "recommendations", "actionable solutions",
                "developing", "testing", "fielding", "submitted", "released",
            ),
        ),
        core=(
            "미 국방부가 Project Meridian을 통해 미래 전장을 연구하고 필요한 무기·기술과 실행 가능한 개발·시험·전력화 과제를 "
            "도출하도록 했습니다. Elon Musk·Palmer Luckey·Newt Gingrich가 공동주도하고 MITRE가 독립 연구를 이끕니다."
        ),
        impact="미 국방 기술 우선순위, AI·자율·로봇·지향성에너지·바이오, 방산기술 생태계 | 시간표·수급·돈 버는 능력",
        point=(
            "핵심은 인물 참여 자체가 아니라 120일 연구 결과가 실제 예산·조달·시험·전력화 우선순위로 연결되는지입니다. "
            "공개 보고서와 기밀 부록의 권고가 후속 프로그램으로 전환될 때 투자 영향이 커집니다."
        ),
        counter=(
            "Project Meridian은 현재 연구·자문 프로젝트입니다. 공동주도자나 참가자 선정만으로 SpaceX·Anduril 등 특정 회사의 "
            "국방 계약·수주가 확정됐다고 해석하면 안 됩니다."
        ),
        sectors="AI/자율·로봇, 우주·통신, 지향성에너지, 바이오·국방기술, 신속획득",
        impacts=("시간표", "수급", "돈 버는 능력"),
        paths=("기술 우선순위", "예산", "조달", "시험·전력화"),
        follow_up=(
            "2027년 1월 28일 이전 최종 연구결과 제출 여부, 공개 보고서·기밀 부록, 참가자 변화, "
            "권고가 예산·BAA·OTA·RFP·계약·시험·전력화로 전환되는지를 추적합니다."
        ),
        trusted_sources=("MITRE", "U.S. Army", "US Army", "U.S. Department of Defense", "U.S. Department of War", "Department of War"),
    ),
    StoryRule(
        key="us_dow_autonomous_warfare_execution",
        title="미 국방부 자율전투 지휘체계·조달 실행 변화",
        google_queries=(
            "\"Autonomous Warfare Command\" Project Agincourt four-star acquisition fielding",
            "\"AUTOWARCOM\" procurement budget contract fielding",
            "\"Futures and Autonomous Systems Command\" FASCOM Army acquisition",
            "\"Portfolio Acquisition Executive for Autonomy\" Army",
        ),
        required_groups=(
            ("autowarcom", "autonomous warfare command", "futures and autonomous systems command", "fascom", "project agincourt"),
            ("autonomous", "autonomy", "robotic", "robotics", "unmanned", "drone"),
            (
                "establish", "establishment", "stand up", "operational", "acquisition", "procurement",
                "fielding", "budget", "contract", "award", "portfolio acquisition executive",
                "acquisition executive", "project agincourt",
            ),
            ("four-star", "joint force", "project agincourt", "fascom", "futures and autonomous systems command", "portfolio acquisition executive"),
        ),
        core=(
            "9월 30일 미 국방부의 4성급 Autonomous Warfare Command 구상 뒤, 미 육군이 10월 2일 "
            "Futures and Autonomous Systems Command(FASCOM) 창설과 자율체계 조달·전력화 지시를 발표했습니다."
        ),
        impact="드론·무인체계·자율전투차량·센서·통신·엣지컴퓨팅·자율 소프트웨어 | 돈 버는 능력·수급·시간표",
        point=(
            "Project Meridian이 미래 기술을 고르는 연구축이라면 AUTOWARCOM·FASCOM·Project Agincourt는 실제 조직·획득·전력화 축입니다. "
            "예산과 조달 공고가 붙는 순간 특정 공급사 매출로 연결될 가능성이 더 높습니다."
        ),
        counter=(
            "조직 창설 지시와 예산 요청은 확정 계약이 아닙니다. 의회 예산, 조달 공고, 시험평가, 상호운용성·사이버·전자전 검증을 거쳐야 하며, "
            "2026년 4월 SOUTHCOM Autonomous Warfare Command는 이번 국방부 전체 4성급 AUTOWARCOM과 별도입니다."
        ),
        sectors="드론/무인기, 로봇·자율전투차량, 센서·C2·통신, 엣지컴퓨팅·AI, 대드론",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("조직 창설", "예산", "신속획득", "조달·계약", "시험·전력화"),
        follow_up=(
            "AUTOWARCOM 실제 창설·지휘관 임명, Project Agincourt 신속획득 구조, FASCOM·자율성 조달책임자, "
            "FY2028 전력화 일정, 의회 예산 확정, RFI·BAA·OTA·RFP·계약·대량구매를 추적합니다."
        ),
        trusted_sources=("U.S. Army", "US Army", "U.S. Department of Defense", "U.S. Department of War", "Department of War"),
    ),
    StoryRule(
        key="us_fcc_foreign_energy_inverter_ban",
        title="미 FCC, 외국산 전력 인버터·첨단 로봇 Covered List 편입",
        google_queries=(
            "\"DA 26-786\" FCC robots inverters Covered List",
            "\"foreign-produced advanced robotic devices\" FCC Covered List",
            "\"foreign-produced power inverters\" FCC Covered List",
            "\"DA 26-870\" FCC power inverters",
            "\"DA 26-996\" FCC advanced robotic devices conditional approval",
        ),
        required_groups=(
            (
                "inverter", "inverters", "power inverter", "power inverters",
                "robot", "robotic", "advanced robotic devices", "robotic devices",
            ),
            ("covered list", "equipment authorization", "conditional approval", "exemption"),
            (
                "foreign-produced", "foreign produced", "foreign country",
                "conditional approval", "modification", "modified",
            ),
        ),
        core=(
            "FCC는 2026년 7월 28일 DA 26-786으로 외국산 전력 인버터와 외국산 첨단 로봇을 Covered List에 추가했습니다. "
            "Covered List 대상 신규 장비는 FCC 장비인증을 받을 수 없으며, 전력 인버터는 DoW 또는 DHS, 첨단 로봇은 DoW의 "
            "조건부 승인을 받은 특정 장비·등급이 예외가 될 수 있습니다."
        ),
        impact="첨단 로봇·로봇청소기 등 이동형 연결 로봇, 전력 인버터·전력변환장치, 미국 수입·판매 인증 | 돈 버는 능력·수급·시간표",
        point=(
            "핵심은 기사 게시일이 아니라 FCC의 실제 정책 단계입니다. 최초 편입일은 2026년 7월 28일이며, "
            "2026년 8월 20일에는 전력 인버터 정의·예외가 수정됐고 이후 조건부 승인 공지가 별도 단계로 이어집니다."
        ),
        counter=(
            "모든 소비자 로봇이 자동으로 포함되는 것은 아닙니다. FCC의 '첨단 로봇' 정의를 충족해야 하며, "
            "기존 승인 장비·허용된 소프트웨어/펌웨어 변경·조건부 승인 장비는 별도 예외를 확인해야 합니다."
        ),
        sectors="첨단 로봇/피지컬 AI, 태양광 인버터/전력변환장치, 미국 장비인증/공급망",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("정책 타임라인", "장비인증", "공급망", "조건부 승인"),
        follow_up=(
            "새 알림은 FCC 공식 문서번호·Released 날짜가 바뀌는 경우에만 단계 변화로 처리합니다. "
            "DA 26-786(7월 28일) 재인용·재게시를 9월 30일 신규 정책으로 다시 알리지 않고, "
            "전력 인버터 정의 수정·조건부 승인·Covered List 추가 수정처럼 실제 공식 단계가 바뀔 때만 보냅니다."
        ),
    ),
    StoryRule(
        key="us_fcc_chinese_optical_transceiver_ban",
        title="미 FCC, 중국산 데이터센터 광트랜시버 규제 단계 변화",
        google_queries=(
            "Reuters Trump administration drafting ban Chinese data center devices optical transceivers FCC",
            '"drafting ban on Chinese data center devices" Reuters',
            '"Chinese optical transceivers" FCC data centers ban',
            "FCC Chinese fiber optic transceivers import ban Reuters",
            '"3.2T" FCC optical transceiver Covered List Morgan Stanley',
            '"65%" BOM optical transceiver FCC 3.2T',
            '"800G" "1.6T" "3.2T" optical transceiver FCC',
            '"Marvell" Lumentum Coherent FCC optical transceiver 3.2T',
            '"FCC" "optical transceiver" "Covered List" 3.2T',
        ),
        required_groups=(
            (
                "optical transceiver", "optical transceivers", "fiber optic transceiver",
                "fiber-optic transceiver", "optical module", "optical modules",
                "광트랜시버", "광모듈", "光收发器", "光模组",
                "光收發模組", "光收發", "光模組",
            ),
            ("fcc", "federal communications commission"),
            ("china", "chinese", "중국", "中國", "中国产", "中國製"),
            (
                "ban", "bar", "prohibit", "import", "imports", "drafting", "restriction", "restrictions",
                "covered list", "equipment authorization", "3.2t", "65%", "65 percent",
                "phase in", "phased", "미국산", "미국 함량", "美国产", "美國含量",
            ),
        ),
        core=(
            "현재 공개 FCC 문서에서는 중국산 데이터센터 광트랜시버를 겨냥한 최종 규칙이 확인되지 않았습니다. "
            "Reuters는 2026년 8월 4일 신규 중국산 광트랜시버 수입제한 초안을 보도했고, "
            "Morgan Stanley의 10월 1일 보고서는 3.2T부터 제한하고 미국산 부품의 BOM 가치가 65% 이상이면 "
            "예외가 가능할 수 있다는 정책 시나리오를 제시했습니다."
        ),
        impact="광트랜시버/광통신, DSP·레이저·InP 광원 공급망, AI 데이터센터 네트워크 | 매출·마진·현금흐름·수급·시간표",
        point=(
            "3.2T·65% 시나리오가 공식화되면 800G·1.6T 기존 세대의 단기 공급 충격보다 "
            "3.2T에서 Marvell 계열 DSP와 Lumentum·Coherent 계열 레이저처럼 고가 핵심부품의 원산지·가치비중이 더 중요해집니다."
        ),
        counter=(
            "3.2T 적용, 65% BOM 기준, 이르면 10월 발표, 2028년 출하 확대·2029년 광범위 배포는 "
            "현재 FCC 확정 문구가 아니라 Morgan Stanley 분석과 업계 전망입니다. FCC가 범위를 바꾸거나 연기·철회할 수도 있습니다."
        ),
        sectors="광트랜시버/광통신, DSP, 레이저·InP 광원, AI 데이터센터 네트워크, 중국 대체·우방국 공급망",
        impacts=("매출·마진·현금흐름", "수급", "시간표"),
        paths=("정책 타임라인", "세대 전환", "BOM 가치비중", "공급망", "고객 인증"),
        follow_up=(
            "신규 알림은 ① FCC 공식 문서번호·Covered List 편입 ② 800G·1.6T·3.2T 중 실제 적용 세대 "
            "③ 65% 기준의 분모·원산지·미국/우방국 인정범위 ④ 중국 조립 허용 여부 ⑤ 발효일·기존모델 유예 "
            "⑥ 조건부 승인·면제 ⑦ Marvell DSP·Lumentum/Coherent 레이저·InP 기판 공급과 하이퍼스케일러 인증 변화가 "
            "실제로 확인될 때 단계 변화로 보냅니다."
        ),
        trusted_sources=("經濟日報", "Economic Daily News"),
    ),
    StoryRule(
        key="us_congress_chinese_optical_transceiver_restriction",
        title="미 의회, 중국산 광트랜시버 정부 민감 시스템 사용 제한 법안 발의",
        google_queries=(
            '"US lawmakers aim to keep China\'s datacenter tech out of sensitive government systems" Reuters',
            '"Securing National Security Systems from Chinese Optical Transceivers Act"',
            '"McCormick" "Gallego" "Cornyn" "Fetterman" optical transceivers Reuters',
            '"InnoLight" "Eoptolink" federal government optical transceivers bill Reuters',
            '"Chinese transceivers" lawmakers "national security systems" Reuters',
        ),
        required_groups=(
            ("china", "chinese", "innolight", "eoptolink"),
            ("lawmakers", "senators", "legislation", "bill", "act", "congress", "federal government"),
            ("data center", "datacenter", "government systems", "national security systems", "sensitive government systems", "transceiver"),
            ("keep", "bar", "prohibit", "restrict", "restriction", "sensitive", "national security"),
        ),
        core=(
            "미 상원의원들이 중국산 광트랜시버를 연방정부의 민감한 국가안보 시스템에서 배제하는 "
            "초당적 법안을 발의했습니다. InnoLight·Eoptolink와 자회사·계열사가 우선 대상이고, "
            "이들 업체의 펌웨어·소프트웨어·부품이 들어간 적용 대상 광트랜시버까지 포함됩니다. "
            "법안이 통과되면 5년 전환기간 뒤 조달 제한이 적용되며 현재는 발의 단계입니다."
        ),
        impact="광통신/광트랜시버, AI 데이터센터 네트워크, 미국 연방조달, 중국 대체 공급망 | 돈 버는 능력·수급·시간표",
        point=(
            "기존 FCC의 수입규제 검토보다 한 단계 구체화된 입법 신호입니다. InnoLight의 Section 1260H 지정 뒤 "
            "연방조달 제한으로 규제 연속선이 확장됐고, Commerce에는 미국·동맹국 생산능력 평가와 신뢰 공급망 강화 전략 수립을 요구합니다."
        ),
        counter=(
            "적용 범위는 현재 법안 문구상 연방정부의 민감한 국가안보 시스템이며 미국의 모든 상업용·하이퍼스케일러 "
            "데이터센터를 즉시 금지하는 조치는 아닙니다. 대체 공급원이 없으면 제한적·갱신 가능한 면제가 가능하고 각 면제는 의회 보고 대상입니다."
        ),
        sectors="광트랜시버/광통신, AI 데이터센터 네트워크, 미국 연방조달, 중국 대체 공급망",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("입법 타임라인", "연방조달", "공급망", "생산능력"),
        follow_up=(
            "위원회 심사·상하원 통과·대통령 서명, War·Commerce의 추가 지정기업, 면제 건수·갱신·의회 보고를 추적합니다. "
            "Commerce의 미국·동맹국 생산능력 평가와 공급망 전략, Coherent·Lumentum·Applied Optoelectronics 등 대체 공급사의 증설·납기도 확인합니다."
        ),
        trusted_sources=("Dave McCormick", "Senator Dave McCormick", "U.S. Senate"),
    ),
    StoryRule(
        key="us_fcc_upper_c_band_auction115",
        title="미 FCC, Upper C-band Auction 115 2027 경매 일정·대역 확정",
        google_queries=(
            '"Auction 115" "Upper C-Band" FCC April 27 2027',
            '"upcoming spectrum auctions" "$100 billion" Brendan Carr Reuters',
            '"Upper C-Band" 160 megahertz 3248 licenses FCC Reuters',
            '"Auction of Flexible-Use Licenses" "Auction 115"',
        ),
        required_groups=(
            ("auction 115", "upper c-band", "upper c band"),
            ("fcc", "federal communications commission", "federal register"),
            ("2027", "april 27", "3.98", "3980", "160 megahertz", "160 mhz"),
        ),
        core=(
            "FCC는 Auction 115에서 3.98~4.14GHz Upper C-band 160MHz를 20MHz×8블록으로 나눠 "
            "미 본토 406개 PEA에 총 3,248개 면허를 공급하고, 입찰 개시를 2027년 4월 27일로 잠정 예정했습니다."
        ),
        impact="미국 통신장비·5G/차세대 무선망, 기지국 안테나·필터·중계기·프론트홀 | 돈 버는 능력·수급·시간표",
        point=(
            "Brendan Carr FCC 위원장이 향후 수년간 여러 주파수 경매의 누적 수입이 1,000억달러를 넘을 수 있다고 밝혔습니다. "
            "이는 Auction 115 단일 경매액이 아니라 후속 경매까지 합친 전망이며, 실제 장비매출은 통신사 낙찰 후 CAPEX·발주로 연결돼야 합니다."
        ),
        counter=(
            "Auction 115 경매는 2027년에 열리지만 FCC 전환 일정상 상위 75개 PEA의 신규 지상 무선 서비스는 "
            "2030년 12월 31일부터 가능하고, 나머지 지역은 2031년 7월 1일이 기준입니다. "
            "따라서 2027년 경매 직후 전국 장비매출이 즉시 발생한다고 보면 안 됩니다."
        ),
        sectors="통신장비/5G·6G, 기지국 안테나·필터, DAS·중계기, 프론트홀·광전송",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("주파수 경매", "통신사 CAPEX", "장비 발주", "망 구축 시간표"),
        follow_up=(
            "최종 입찰절차·최저입찰가, 적격 입찰자, AT&T·Verizon·T-Mobile·신규 사업자 낙찰, 통신사 CAPEX 상향, "
            "삼성전자·Ericsson·Nokia 수주, KMW·에이스테크·쏠리드·에치에프알 실제 주문을 순서대로 추적합니다."
        ),
        trusted_sources=("미 연방관보 FCC",),
    ),
    StoryRule(
        key="us_fcc_space_nepa_reform",
        title="미 FCC, 우주 기반 운영의 NEPA 환경심사 범위 축소",
        google_queries=(
            '"Modernizing the Commission’s National Environmental Policy Act Rules" FCC space-based operations September 30 2026',
            '"space-based operations" "major Federal action" FCC NEPA satellite',
            '"FCC" "NEPA" satellite launch deployment operation space stations 2026',
            '"actions associated with space-based operations" FCC NEPA September 30 2026',
            '"not major Federal actions" FCC satellite earth stations space-based operations',
        ),
        required_groups=(
            ("fcc", "federal communications commission"),
            ("nepa", "national environmental policy act"),
            ("space-based operations", "space station", "space stations", "satellite", "satellites"),
            ("major federal action", "major federal actions", "mfa", "environmental review", "environmental assessment"),
        ),
        core=(
            "FCC는 안테나 구조물 등록이 필요하지 않은 범위의 스펙트럼 인가·위성 지상국 배치와 "
            "발사·배치·우주국 운용 등 우주 기반 운영 관련 FCC 조치를 NEPA상 '주요 연방행위(MFA)'로 보지 않기로 했습니다."
        ),
        impact="위성통신·LEO/NGSO 위성군, 지상국·게이트웨이, 우주 인프라 | 시간표·할인율·돈 버는 능력",
        point=(
            "핵심은 '위성군 프로젝트가 모든 환경규제에서 면제'가 아니라 FCC가 행사하는 스펙트럼 인가·우주 기반 운영 관련 "
            "NEPA 심사 트리거의 범위가 줄어드는 것입니다. 허가 절차 불확실성이 낮아지면 위성 배치·지상국 구축 시간표가 빨라질 수 있습니다."
        ),
        counter=(
            "FAA의 발사·통제된 재진입 인허가와 환경심사, 안테나 구조물 등록이 필요한 지상시설, 궤도잔해·주파수 간섭·안전 규정까지 사라지는 것은 아닙니다. "
            "따라서 FCC NEPA 개정은 '모든 환경규제 면제'나 위성군 자동 승인으로 해석하면 안 됩니다."
        ),
        sectors="위성통신/LEO·NGSO, 지상국·게이트웨이, 우주 인프라·발사서비스",
        impacts=("시간표", "할인율", "돈 버는 능력"),
        paths=("인허가", "규제비용", "위성 배치", "지상국 구축"),
        follow_up=(
            "Federal Register 게재·효력발생일, 소송·집행정지 여부, FCC 위성·지상국 허가 처리기간, "
            "SpaceX·Amazon Leo/Project Kuiper·AST SpaceMobile 등 사업자의 실제 신규 허가·배치 증가를 추적합니다."
        ),
        trusted_sources=("Federal Communications Commission", "FCC"),
    ),
    StoryRule(
        key="us_fcc_satellite_spectrum_abundance",
        title="미 FCC, 위성통신용 1,050MHz 주파수 추가 개방",
        google_queries=(
            '"Satellite Spectrum Abundance" FCC 12.7 42 GHz September 30 2026',
            '"1,050 megahertz" satellite FCC 12.7 42',
            '"more than 1,000 megahertz" satellite broadband FCC 42 GHz 12.7 GHz',
            '"12.7-13.25 GHz" "42-42.5 GHz" FCC fixed-satellite service September 30 2026',
            '"1,050 megahertz" FCC satellite broadband September 30 2026',
        ),
        required_groups=(
            ("fcc", "federal communications commission"),
            ("satellite spectrum abundance", "satellite broadband", "fixed-satellite service", "fss"),
            ("12.7", "12.7-13.25", "42 ghz", "42-42.5"),
            ("1,050", "1050", "1,000 megahertz", "1000 megahertz", "more than 1,000"),
        ),
        core=(
            "FCC는 12.7~13.25GHz 550MHz에서 위성 고정통신서비스(FSS) 상·하향 운용을 확대하고, "
            "42~42.5GHz 500MHz에서는 개별 허가된 위성 게이트웨이·피더링크 지구국으로의 FSS 하향 운용을 허용해 총 1,050MHz를 추가 개방했습니다."
        ),
        impact="위성광대역·항공/해상 연결·게이트웨이·feeder link·ESIM | 돈 버는 능력·수급·시간표",
        point=(
            "추가 주파수는 소비자 단말 downlink, 항공·해상 이동형 지구국, 게이트웨이·feeder link 용량 확대에 연결될 수 있어 "
            "위성망의 가입자·트래픽 증가를 기존 주파수 혼잡 없이 수용할 여지를 늘립니다."
        ),
        counter=(
            "1,050MHz는 단일 사업자에게 독점 배정된 용량이 아니며, 실제 매출은 사업자별 면허·주파수 조정·단말/지상국 투자·위성 발사로 이어져야 합니다. "
            "12.7GHz·42GHz의 기존 지상 서비스와 간섭 보호 조건도 남습니다."
        ),
        sectors="위성광대역, 항공·해상 위성통신, 게이트웨이·지상국, 위성 안테나·RF 부품",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("주파수", "위성 용량", "지상국 CAPEX", "가입자·트래픽"),
        follow_up=(
            "최종 규칙의 Federal Register 게재·효력발생일, SpaceX·Amazon Leo/Project Kuiper·기타 NGSO 사업자의 실제 대역 사용 신청, "
            "지상국·ESIM·게이트웨이 발주를 추적합니다. 별도 후속 트랙으로 Ku/Ka 1,450MHz와 D-band 138.25GHz 추가 확대 FNPRM의 최종 규칙 전환도 감시합니다."
        ),
        trusted_sources=("Federal Communications Commission", "FCC"),
    ),
    StoryRule(
        key="us_fcc_satellite_spectrum_followon_fnprm",
        title="미 FCC, Ku/Ka 1,450MHz·D-band 위성 주파수 추가 확대 절차",
        google_queries=(
            '"1,450 megahertz" FCC satellite Ku Ka D-band',
            '"138.25 gigahertz" FCC satellite D-band',
            '"Spectrum Abundance FNPRM" 1450 megahertz 138.25 gigahertz',
            '"satellite communications" "1,450 megahertz" "138.25 gigahertz"',
        ),
        required_groups=(
            ("fcc", "federal communications commission"),
            ("satellite", "satellite communications", "fixed-satellite service", "fss"),
            ("1,450", "1450", "138.25"),
            ("further notice", "fnprm", "seek comment", "comment", "proposed", "proposal", "final rule", "report and order", "adopted", "finalized"),
        ),
        core=(
            "FCC는 이미 개방한 1,050MHz와 별도로 Ku·Ka 대역 1,450MHz와 D-band 138.25GHz를 "
            "위성통신에 더 집중적으로 쓰는 방안을 추가 의견수렴(FNPRM) 단계에서 검토하고 있습니다."
        ),
        impact="위성광대역·위성 간 링크·게이트웨이·RF/안테나·고주파 부품 | 시간표·돈 버는 능력",
        point=(
            "이 물량은 아직 최종 개방이 아니라 후속 규칙제정 절차입니다. 최종 채택되면 현재 1,050MHz보다 훨씬 큰 추가 용량이 열려 "
            "차세대 위성망의 게이트웨이·단말·고주파 RF 장비 투자 규모를 다시 키울 수 있습니다."
        ),
        counter=(
            "FNPRM은 의견수렴 단계이므로 1,450MHz·138.25GHz 전부가 그대로 최종 할당된다고 가정하면 안 됩니다. "
            "기존 사용자 보호·간섭 조건·기술규칙과 실제 최종 대역폭이 바뀔 수 있습니다."
        ),
        sectors="위성광대역, 위성 간 링크, 게이트웨이·지상국, RF 프론트엔드·안테나",
        impacts=("시간표", "돈 버는 능력"),
        paths=("규칙제정", "주파수", "지상국 CAPEX", "위성 네트워크 용량"),
        follow_up=(
            "Federal Register 의견수렴 기한, 주요 사업자 의견서, 최종 Report and Order 채택 여부, 실제 사용 신청·게이트웨이 발주를 추적합니다."
        ),
        trusted_sources=("Federal Communications Commission", "FCC"),
    ),
    StoryRule(
        key="us_fcc_security_import_restriction",
        title="미국 FCC, 국가안보형 장비 수입제한·금지 정책 보도",
        google_queries=(
            "Reuters FCC national security import ban foreign equipment",
            "Bloomberg FCC national security import restriction equipment",
            "FCC foreign equipment ban national security Reuters Bloomberg",
            "FCC covered list import ban national security Reuters",
            "FCC energy inverter satellite telecom module equipment ban national security",
        ),
        required_groups=(
            ("fcc", "federal communications commission"),
            ("national security", "security", "covered list", "ban", "barred", "restrict", "restriction", "prohibit", "import", "imports"),
            ("equipment", "device", "devices", "module", "modules", "inverter", "inverters", "satellite", "telecom", "communications", "grid", "energy", "drone", "router", "camera", "connected vehicle"),
        ),
        core="Reuters·Bloomberg 등 신뢰외신 기준, 미국 FCC가 국가안보를 이유로 외국산 장비의 수입·인증·판매를 제한할 수 있다는 예비 정책 신호입니다.",
        impact="전력망/통신장비/위성/보안장비/전력변환장치, 중국 대체 공급망 | 돈 버는 능력·수급·시간표",
        point="FCC 장비 제한은 단순 통신 규제가 아니라 특정 외국산 장비를 미국 시장에서 배제하는 수급 재편 재료가 될 수 있습니다. 적용 장비가 전력망·에너지·통신모듈·위성·보안장비로 넓어지면 국내 밸류체인도 재평가될 수 있습니다.",
        counter="신뢰외신 보도 단계에서는 FCC 공식 규칙안, 적용 장비, 기존 인증 장비 예외, 시행일이 확정되지 않았습니다. 특정 기업 매출로 연결하려면 미국향 공급망 노출과 수주 근거가 필요합니다.",
        sectors="전력망/통신장비/위성/보안장비/전력변환장치, 중국 대체 공급망",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("정책 타임라인", "공급망", "밸류체인", "수급"),
        follow_up="FCC 보도는 회의 공지·보고양식이면 제외하고, 국가안보·수입금지·장비인증·Covered List·외국산 장비 배제 중 하나가 직접 붙을 때만 고충격 후보로 봐야 합니다. 공식 규칙안, 적용 장비, 한국 기업의 미국향 공급망 노출을 즉시 확인해야 합니다.",
    ),
    StoryRule(
        key="us_china_robotics_import_review",
        title="미 상무부, 중국산 로봇 수입 조사·추가 조치 가능성",
        google_queries=(
            "Politico Commerce Chinese robots imports investigation robotics subsidies",
            "Commerce Department Chinese robots import investigation robotics tariffs",
            "US Commerce Secretary Chinese robots review possible action Reuters Politico",
        ),
        required_groups=(
            ("commerce", "lutnick"),
            ("robot", "robotics"),
            ("china", "chinese"),
            ("import", "imports", "imported", "tariff", "tariffs", "action", "review", "investigation"),
        ),
        core="Politico 소식통 보도와 Reuters 재전파 기준, 미 상무부가 중국산 로봇 수입을 검토하고 추가 조치 가능성을 시사한 것으로 보도됨.",
        impact="로봇/스마트팩토리, 감속기/FA, 관세/중국 대체 공급망 | 시간표·수급·마진",
        point="관세·수입제한·미국 내 제조지원으로 번지면 한국 로봇/자동화 테마 수급과 중국 대체 밸류체인 기대를 자극할 수 있음.",
        counter="공식 상무부 발표 전이고 익명 소식통 기반 보도라 품목, 관세율, 시행일, 대출 조건, 대상 기업은 미확정.",
        sectors="로봇/스마트팩토리, 감속기/FA, 산업자동화, 관세/수출주, 중국 대체 공급망",
        impacts=("시간표", "수급", "돈 버는 능력"),
        paths=("정책 타임라인", "수급", "중국 대체 공급망"),
        follow_up="오늘 바뀐 것은 확정 매출이 아니라 정책 시간표·테마 수급입니다. 공식 상무부 발표, 관세/수입제한 품목, OSC 대출 조건을 후속 확인해야 합니다.",
    ),
    StoryRule(
        key=JETSON_EXPORT_RULE,
        title="미국, 엔비디아 Jetson 로봇칩 대중 수출통제 검토",
        google_queries=(
            '"Nvidia Jetson" China export controls robotics Reuters',
            '"Jetson processors" China export restriction robot',
            '"Jetson" "National Security Council" FCC China',
            'site:bis.gov Jetson China export controls robotics',
            'site:federalregister.gov Nvidia Jetson China export controls',
        ),
        required_groups=(
            ("jetson",),
            ("nvidia", "엔비디아"),
            ("china", "chinese", "중국", "中"),
            (
                "export control", "export restriction", "export ban", "export controls",
                "수출 규제", "수출통제", "수출 제한", "수출금지",
            ),
        ),
        core=(
            "에너지경제가 Reuters를 인용해 미 NSC·FCC 등 일부 기관이 엔비디아 Jetson을 대중 수출통제에 포함할지 검토 중이라고 보도했습니다. "
            "익명 관계자 기반 검토 보도이며, 규칙안 발표·수출금지·시행은 확인되지 않았습니다."
        ),
        impact="Jetson 엣지AI·로봇 컴퓨팅, 엔비디아의 중국향 공급 및 중국 로봇업체의 개발비·대체조달 | 공급망·실적·정책 시간표",
        point=(
            "Jetson은 데이터센터용 H200·Blackwell 가속기와 구분되는 로봇·엣지용 모듈입니다. 실제 규제에 포함될 경우 중국 로봇업체의 "
            "연산 플랫폼 조달과 NVIDIA의 로보틱스 생태계 공급에 영향을 줄 수 있지만, 현재 한국 상장사의 직접 수혜·매출은 확인되지 않았습니다."
        ),
        counter=(
            "현재는 기관 검토 보도일 뿐입니다. 대상 Jetson 모델·성능 기준·최종사용자·허가 예외·유예기간이 공개되지 않았고, "
            "기존 첨단 데이터센터 칩 규제가 Jetson에 자동 적용된다고 볼 수 없습니다."
        ),
        sectors="엣지AI·로봇 반도체, NVIDIA 중국사업, 중국 휴머노이드·산업로봇 공급망",
        impacts=("돈 버는 능력", "공급망", "시간표"),
        paths=("기관 검토", "BIS 규칙안·관보", "적용 칩·허가 기준", "시행·유예", "기업 공급 영향"),
        follow_up=(
            "Reuters 후속 보도와 미 상무부 BIS·연방관보 원문을 추적합니다. 기관 검토, 공식 발표, 관보 제안규칙, 최종규칙, "
            "발효일을 서로 다른 단계로 처리하고, 문서번호·적용 제품·ECCN/성능 문턱·허가 및 예외·준수일이 확인된 변화만 새 알림으로 보냅니다."
        ),
        trusted_sources=(
            "에너지경제", "Energy Economic News", "Reuters", "Bloomberg", "Associated Press",
            "Federal Register", "Bureau of Industry and Security", "U.S. Department of Commerce",
        ),
    ),
    StoryRule(
        key="us_dhs_deepseek_federal_civilian_exclusion",
        title="미 국토안보부, DeepSeek 연방 민간기관 조달 배제·설치 제품 제거",
        google_queries=(
            '"2026-21447" DeepSeek DHS federal civilian',
            '"DHS-2026-0628" DeepSeek FASCSA federal agencies',
            "Reuters DeepSeek DHS government procurement removal October 2026",
        ),
        required_groups=(
            ("deepseek",),
            ("federal civilian", "civilian agencies", "federal agencies", "연방 민간"),
            ("exclusion", "remove", "removal", "ban", "order", "procurement"),
            ("homeland security", "dhs", "federal register", "govinfo", "국토안보부", "연방관보"),
        ),
        core="미 국토안보부는 DeepSeek 관련 제품·서비스를 연방 민간기관 신규 조달에서 배제하고 기존 정보시스템에서 제거하도록 명령했습니다.",
        impact="미 연방 공공 AI 조달·정보보안·중국 AI 대체 | 돈 버는 능력·할인율·시간표",
        point="연방기관의 모델 교체·검증·보안 서비스 구매 가능성은 있지만, 한국 기업의 직접 수주·매출은 별도로 확인해야 합니다.",
        counter="미국 모든 민간기업·개인 사용자에 대한 전면 사용금지가 아닙니다.",
        sectors="AI 클라우드, 모델 보안검증, 공공 정보시스템",
        impacts=("돈 버는 능력", "할인율", "시간표"),
        paths=("공식 명령", "연방정부 조달", "기존 제품 제거", "예외"),
        follow_up="DHS-2026-0628 예외·정정, CISA 집행지침, 기관별 제거·대체 조달 계약을 확인합니다.",
        trusted_sources=("Reuters", "AP News", "Federal Register", "U.S. Department of Homeland Security"),
    ),
    StoryRule(
        key="us_fcc_800mhz_uas_cellular_authorization",
        title="미 FCC, 800MHz 셀룰러 대역 50MHz 드론 통신 사용 허용 최종 채택",
        google_queries=(
            '"FCC Opens More Cellular Spectrum for Drones" October 29 2026',
            '"FCC 26-72" 800 MHz cellular drone report and order',
            'site:fcc.gov/document/ FCC drones 800 MHz cellular 50 MHz adopted October 29 2026',
            '"Unleashing American Drone Dominance" drone 800 MHz federal register effective 2026',
        ),
        required_groups=(
            ("fcc", "federal communications commission", "연방통신위원회"),
            ("800 mhz", "800mhz", "800-megahertz", "800 메가헤르츠"),
            ("50 mhz", "50mhz", "50 megahertz", "50메가헤르츠"),
            ("drone", "drones", "uas", "unmanned aircraft", "uncrewed aircraft", "드론", "무인항공기"),
        ),
        core="FCC는 2026년 10월 29일 800MHz 셀룰러 대역에서 드론의 항공 중 통신을 금지하던 1991년 규제를 해제하기로 최종 의결했습니다. 기존 통신사 면허 대역 중 50MHz를 드론 제어·통신·탑재장비 자료 전송에 사용할 수 있도록 규칙을 바꿨습니다.",
        impact="통신사업자 저대역 무선망·드론 모뎀, 무인기 연결서비스·원격점검·배송 | 서비스 매출·설비투자·운용 일정",
        point="824~849MHz(25MHz), 869~894MHz(25MHz)를 기존 셀룰러 면허 체계 안에서 활용하므로 신규 독점 드론 주파수 경매가 아닙니다. 통신사업자 계약과 모뎀·안테나·간섭 관리가 필요합니다.",
        counter="FCC의 주파수 규칙 채택은 FAA가 조종사 시야 밖 장거리 비행을 일괄 허가했다는 뜻이 아닙니다. FAA Part 108 및 현행 비행 승인, FCC 최종 규칙의 연방관보 게재·효력발생일은 별도로 확인해야 합니다.",
        sectors="미국 드론 상용 운용, 800MHz 셀룰러 모뎀·무선통신, 통신망·기지국, 물류·송전선·가스관 점검",
        impacts=("돈 버는 능력", "시간표", "수급"),
        paths=("FCC 최종 채택", "연방관보 게재", "발효", "통신사 망 계약·인증", "FAA 비가시권 운항 승인", "실제 유료 운영"),
        follow_up="FCC 26-72 최종 결정문과 47 CFR 22.925 정정·연방관보 게재·효력발생일, AT&T·Verizon의 드론 데이터 요금제·계약, FAA Part 108 확정·예외, 2026년 11월 19일 별도 450MHz·24GHz 규칙 제안·의결을 구분해 확인합니다.",
        trusted_sources=("Federal Communications Commission", "Reuters", "Light Reading", "DRONELIFE", "Associated Press", "Federal Register"),
    ),
    StoryRule(
        key="us_fcc_hisilicon_first_component_enforcement",
        title="미 FCC, HiSilicon 감시용 반도체 내장 영상기기 2종 인증 차단",
        google_queries=(
            '"FCC Blocks Two Devices Containing Foreign Surveillance Chips" HiSilicon',
            '"HiSilicon" "dashboard camera" "wireless video transmitter" FCC October 2026',
            'Reuters FCC HiSilicon first enforcement Covered List components October 22 2026',
        ),
        required_groups=(
            ("fcc", "federal communications commission"),
            ("hisilicon", "하이실리콘"),
            ("dashboard camera", "dashcam", "차량용 블랙박스"),
            ("wireless video transmitter", "wireless video", "무선 영상 송신기"),
        ),
        core="FCC는 Huawei 계열 HiSilicon 감시용 반도체가 탑재된 차량용 블랙박스와 무선 영상 송신기 각 1종의 장비 승인을 차단했습니다.",
        impact="미국 영상보안·무선기기 인증, 반도체 원산지 검증·대체 설계 | 할인율·시간표·돈 버는 능력",
        point="완제품 브랜드가 아닌 내장 핵심 반도체의 제조사를 심사한 첫 집행입니다. 대체 칩 인증·재설계 발주가 실제 매출로 이어지는지 별도 확인합니다.",
        counter="해당 기기 2종의 장비 승인 차단이며 모든 HiSilicon 탑재 제품과 기존 기기의 일괄 회수·판매금지가 아닙니다. 차단된 브랜드·모델·계약금액은 공개자료상 미확인입니다.",
        sectors="영상보안 장비, 차량용 카메라, 영상처리 반도체, 미국 장비인증",
        impacts=("할인율", "시간표", "돈 버는 능력"),
        paths=("FCC 장비인증", "Covered List 부품", "대체 칩 설계", "고객 재인증"),
        follow_up="차단 기기의 업체명·FCC ID 공개, 추가 제품의 승인 거부·예외·항고, 대체 칩 고객인증·실제 수주를 추적합니다.",
        trusted_sources=("Reuters", "Associated Press", "Federal Communications Commission"),
    ),
    StoryRule(
        key="us_fcc_intel_agv_one_year_waiver",
        title="미 FCC, Intel 반도체 공장 AGV의 유지·개조에 1년 예외 부여",
        google_queries=(
            '"DA 26-1146" Intel AGV waiver October 22 2026',
            'FCC grants Intel one-year waiver automated guided vehicles Reuters 2026',
        ),
        required_groups=(
            ("fcc", "federal communications commission"),
            ("intel",),
            ("agv", "automated guided vehicles", "무인운반차량"),
            ("waiver", "exemption", "면제"),
        ),
        core="FCC는 Intel 미국 반도체 공장의 특정 무인운반차량(AGV)에 하드웨어·소프트웨어·펌웨어 변경을 허용하는 1년 예외를 부여했습니다.",
        impact="반도체 공장 자동이송·기존 장비 운영 연속성 | 설비투자·시간표·돈 버는 능력",
        point="규제 적용 시 기존 운반장비 교체·중단 위험이 있었지만, 예외가 부여된 장비는 승인 범위에서 유지·개조가 가능합니다.",
        counter="Intel이 지정한 특정 AGV에 한정된 예외이며 다른 반도체 공장·모든 해외 제조 AGV의 포괄 면제가 아닙니다.",
        sectors="반도체 공장, 무인운반차량, 청정실 자동화·설비 유지보수",
        impacts=("시간표", "돈 버는 능력", "할인율"),
        paths=("FCC 한시적 예외", "AGV 유지보수", "공장 가동", "대체 장비 검증"),
        follow_up="2027년 10월 예외 만료 전 갱신·정정, 다른 공장의 동일 장비 승인과 실제 교체 발주를 추적합니다.",
        trusted_sources=("Reuters", "Federal Communications Commission"),
    ),
    StoryRule(
        key="us_treasury_coins_biotechnology_outbound_nprm",
        title="미 재무부, 중국 등 우려국 생명공학 투자 금지 규칙안 제안",
        google_queries=(
            'site:home.treasury.gov/news/press-releases/sb0667 biotechnology COINS October 22',
            '"COINS Act" "biotechnology" "outbound investment" Treasury',
            'Reuters Treasury proposed rule Chinese biotech outbound investment final December 2026',
            'Associated Press Treasury proposes rule China biotechnology outbound investment COINS October 22 2026',
            'Reuters US Treasury 2026 October 22 biotechnology outbound investment Venezuela',
        ),
        required_groups=(
            ("treasury", "department of the treasury", "미 재무부"),
            ("biotechnology", "biotech", "biopharma", "생명공학", "바이오"),
            ("outbound investment", "coins act", "oisp", "대외투자"),
            ("proposed", "rule", "regulations", "prohibit", "notification", "exemption", "규칙", "금지", "신고"),
        ),
        core="미 재무부는 2026년 10월 22일 COINS Act에 따라 중국 등 우려국의 특정 생명공학 기술에 대한 미국인 투자 금지 규정을 제안했습니다. 제안된 생명공학 분야에는 단순 신고 단계가 없으며, 다른 기술 분야의 신고·금지 체계와 구분해야 합니다.",
        impact="중국 신약·바이오·뇌-컴퓨터 인터페이스 지분투자·합작·벤처자금 | 할인율·시간표",
        point="바이오 기술의 지분투자·특정 합작거래는 금지 대상이 될 수 있지만, 바이오 부문에 신고만 하는 별도 단계는 제안되지 않았습니다. 순수 기술도입 사용권 계약과 지분 취득·공동투자를 구분해야 합니다.",
        counter="현재 규칙 제안 단계이며 12월 7일 의견수렴 후 확정됩니다. 모든 바이오 기술도입 계약이 즉시 금지되는 것은 아닙니다.",
        sectors="중국 등 우려국 바이오기업, 신약개발, 세포·유전자 치료, 뇌-컴퓨터 인터페이스, 벤처투자",
        impacts=("할인율", "자본조달", "시간표"),
        paths=("공식 규칙안", "의견수렴", "신고·금지", "예외·최종 시행"),
        follow_up="2026년 12월 7일 의견제출 마감, 최종 규칙·발효일, 대상 기술·국가·지분 및 사용권 계약 예외를 추적합니다.",
        trusted_sources=("Reuters", "Financial Times", "Bloomberg", "Associated Press", "U.S. Department of the Treasury"),
    ),
    StoryRule(
        key="us_treasury_outbound_ai_robotics_enforcement",
        title="미 재무부, 중국 로봇·AI 투자 신고 위반 첫 과징금",
        google_queries=(
            'site:home.treasury.gov/news/press-releases/sb0652 Amidi Noematrix outbound penalty',
            '"Treasury Announces Enforcement Penalty for Violation of Outbound Program"',
            'US Treasury Amidi Noematrix first outbound investment security program penalty robotics AI',
            'Reuters Treasury OISP China artificial intelligence robotics investment penalty',
            'US Treasury outbound investment security program COINS scope rule enforcement update',
        ),
        required_groups=(
            ("outbound investment", "outbound program", "outbound rules", "oisp", "31 cfr part 850"),
            ("treasury", "department of the treasury", "美國財政部", "미 재무부"),
            ("china", "chinese", "amidi", "noematrix", "country of concern", "prc", "중국"),
            ("penalty", "fine", "enforcement", "notification", "notifiable", "prohibited", "ban", "restriction", "expansion", "rule", "과징금", "제재"),
            ("artificial intelligence", "robot", "ai", "quantum", "semiconductor", "체화형", "인공지능"),
        ),
        core=(
            "미 재무부의 해외투자안보프로그램(OISP)은 미국인의 특정 대중 첨단기술 투자를 신고 대상 또는 금지 대상으로 분리합니다. "
            "2026년 10월 7일 첫 공개 과징금은 신고 의무 위반 사건으로, 중국 로봇 제조사 자체의 수입금지나 자산동결 조치가 아닙니다."
        ),
        impact="중국 AI·로봇·반도체·양자 기업 투자금 유입, 미국계 펀드 규제 준수비용 | 자본조달·할인율·시간표",
        point="미국 투자자의 규제 준수 부담과 중국 첨단기술 스타트업의 달러 조달 경로를 바꿀 수 있지만, 한국 로봇업체의 수주 증가가 확인된 것은 아닙니다.",
        counter="신고 의무 위반의 첫 과징금을 중국 로봇기업에 대한 수출금지·OFAC 자산동결·모든 투자 전면 금지로 확대 해석해서는 안 됩니다.",
        sectors="중국 로봇·체화형 AI, 첨단 반도체, 양자컴퓨팅, 벤처투자·사모펀드, 한국 로봇 생태계",
        impacts=("자본조달·돈 버는 능력", "할인율", "시간표"),
        paths=("규제 집행", "해외투자 신고", "금지거래", "자금조달", "정책 시간표"),
        follow_up=(
            "미 재무부의 추가 OISP 집행 사례, 신고와 금지의 구분, 자회사·펀드 투자 책임, "
            "31 CFR part 850 정정·발효, COINS에 따른 국가·산업 확대 및 실제 투자·수주 변화를 확인합니다."
        ),
        trusted_sources=("U.S. Department of the Treasury", "U.S. Treasury", "US Treasury", "South China Morning Post"),
    ),
    StoryRule(
        key="uk_china_ev_tariff_review",
        title="영국, 중국산 전기차 관세 검토·도입 준비",
        google_queries=(
            "Reuters Britain Chinese electric vehicles tariffs The Times",
            "Reuters UK Chinese electric vehicles tariffs dumping subsidies",
            "Bloomberg UK Chinese electric vehicles tariffs subsidies",
            "UK government Chinese electric vehicles tariffs Trade Remedies Authority",
            "Department for Business and Trade Chinese electric vehicles tariff",
            "\"Chinese electric vehicles\" tariffs Britain GOV.UK Trade Remedies Authority",
        ),
        required_groups=(
            ("uk", "britain", "british", "united kingdom", "영국"),
            ("china", "chinese", "중국"),
            ("electric vehicle", "electric vehicles", "electric car", "electric cars", "battery electric vehicle", "battery electric vehicles", "전기차"),
            (
                "tariff", "tariffs", "levy", "levies", "anti-subsidy", "countervailing",
                "anti-dumping", "antidumping", "trade remedy", "trade remedies",
                "dumping", "subsidised", "subsidized", "관세", "상계관세", "반덤핑",
            ),
        ),
        core=(
            "Reuters가 The Times를 인용해 영국 정부가 중국산 전기차에 대한 잠재적 관세 패키지를 검토·준비 중이라고 보도한 사안입니다. "
            "영국 정부는 Reuters에 현재 중국산 전기차 관세가 부과된 상태는 아니라고 확인했습니다."
        ),
        impact="영국 자동차시장, 중국 전기차, 유럽 자동차 공급망, 배터리·자동차부품 | 돈 버는 능력·수급·시간표",
        point=(
            "공식 조사·잠정조치·최종 관세로 진전되면 중국산 전기차의 영국 가격경쟁력과 판매량, "
            "영국·유럽 현지생산 및 비중국 공급망의 주문 구조가 바뀔 수 있습니다."
        ),
        counter=(
            "현재 단계는 관세 확정이 아닙니다. Reuters도 The Times 보도를 독자적으로 즉시 확인하지 못했다고 밝혔고, "
            "45% 수준 역시 공식 영국 세율이 아니라 보도상 가능성입니다."
        ),
        sectors="자동차/전기차, 배터리/자동차부품, 영국·유럽 현지생산, 중국 대체 공급망",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("무역규제", "가격경쟁력", "공급망", "정책 타임라인"),
        follow_up=(
            "영국 정부·Department for Business and Trade·Trade Remedies Authority의 공식 조사 개시 여부를 우선 확인합니다. "
            "이후 잠정관세·보증금, 최종 세율, 대상 HS코드·차종·원산지, 업체별 세율, 시행일, 예외, 경제적 이익 테스트, "
            "EU Made in Europe 연계와 중국의 보복 가능성을 단계별로 추적합니다."
        ),
        trusted_sources=("GOV.UK", "UK Government", "Department for Business and Trade", "Trade Remedies Authority"),
    ),
    StoryRule(
        key="eu_korea_steel_safeguard_relief",
        title="EU, 한국산 철강 규제 완화 신호",
        google_queries=(
            "Reuters EU South Korea steel safeguard quota 19.7 46 regulation",
            "Bloomberg European Union South Korea steel quota 19.7 46 safeguard",
            "European Commission Korea steel safeguard quota 19.7 46",
            "\"한국산 철강\" \"46%\" \"19.7%\" EU 철강 규제 완화",
            "\"EU\" \"한국산 철강\" \"세이프가드\" \"19.7%\"",
        ),
        required_groups=(
            ("eu", "european union", "european commission", "유럽연합", "유럽", "eu집행위"),
            ("korea", "south korea", "korean", "한국", "한국산"),
            ("steel", "철강"),
            ("19.7", "19.7%", "46", "46%", "safeguard", "quota", "tariff", "regulation", "규제", "세이프가드", "쿼터", "관세", "완화"),
        ),
        core="EU가 한국산 철강에 적용되는 수입규제·세이프가드·쿼터 조건을 완화한다는 신뢰 보도/공식 신호가 확인된 사안.",
        impact="철강/강관/자동차강판, EU향 수출주, 관세·쿼터 정책 | 돈 버는 능력·수급·시간표",
        point="규제율·쿼터 부담이 낮아지면 EU향 철강 수출 물량, 가격경쟁력, 마진, 밸류체인 수급 기대가 동시에 바뀔 수 있음.",
        counter="보도 단계에서는 품목 범위, 적용 기간, 국가별 쿼터, 실제 관세율·세이프가드 문구, EU 관보 확정 여부가 미확인일 수 있음.",
        sectors="철강/강관, EU향 수출주, 자동차강판/조선후판, 관세·쿼터 정책",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("이익", "무역규제", "정책 타임라인", "수급"),
        follow_up="핵심은 규제 완화가 실제 EU 관보·집행위 문서와 품목별 쿼터로 확정되는지입니다. 포스코홀딩스·현대제철·세아제강 등 철강/강관 수출주와 EU향 노출 종목의 가격·수급 반응을 재확인해야 합니다.",
    ),
    StoryRule(
        key="eu_korea_trade_regulation_watch",
        title="EU, 한국 영향 무역규제·관세·쿼터 정책 신호",
        google_queries=(
            "Reuters European Union South Korea tariff quota safeguard anti-dumping regulation",
            "Bloomberg EU South Korea trade regulation tariff quota customs duty",
            "European Commission South Korea trade regulation tariff quota safeguard",
            "\"EU\" \"South Korea\" tariff quota safeguard anti-dumping",
            "\"유럽연합\" \"한국\" 관세 쿼터 세이프가드 반덤핑 규제",
        ),
        required_groups=(
            ("eu", "european union", "european commission", "유럽연합", "유럽", "eu집행위"),
            ("korea", "south korea", "korean", "한국", "한국산"),
            ("tariff", "quota", "safeguard", "anti-dumping", "duty", "customs", "regulation", "import", "export", "관세", "쿼터", "세이프가드", "반덤핑", "규제", "수입", "수출", "완화", "강화"),
        ),
        core="EU발 무역규제·관세·쿼터·반덤핑 정책이 한국 수출 품목의 가격경쟁력과 물량 조건을 바꿀 수 있는 신뢰 보도/공식 신호입니다.",
        impact="EU향 수출주, 철강/화학/배터리/자동차/조선, 관세·쿼터 정책 | 돈 버는 능력·수급·시간표",
        point="품목·세율·쿼터·시행일이 공식화되면 한국 수출기업의 마진, 주문 이전, 밸류체인 수급 기대가 동시에 바뀔 수 있습니다.",
        counter="EU 공식 문서 전에는 품목 범위, 국가별 쿼터, 적용 기간, 예외 조항이 달라질 수 있어 확정 매출로 볼 수 없습니다.",
        sectors="EU 무역규제/관세, 철강/화학/배터리/자동차/조선, 한국 수출주",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("이익", "무역규제", "정책 타임라인", "수급"),
        follow_up="철강에 한정하지 말고 EU 관보·집행위·의회·이사회 문서에서 한국 품목의 세율, 쿼터, 시행일, 예외 조항을 확인해야 합니다.",
    ),
    StoryRule(
        key="eu_korea_green_industry_watch",
        title="EU, 한국 영향 탄소·배터리·친환경 산업 규제 신호",
        google_queries=(
            "Reuters EU South Korea CBAM battery regulation critical raw materials due diligence",
            "Bloomberg European Union Korea carbon border battery regulation supply chain",
            "European Commission Korea CBAM battery regulation critical raw materials due diligence",
            "\"EU\" \"Korea\" CBAM battery regulation critical raw materials",
            "\"유럽연합\" \"한국\" 탄소국경 배터리규정 핵심원자재 공급망실사",
        ),
        required_groups=(
            ("eu", "european union", "european commission", "유럽연합", "유럽", "eu집행위"),
            ("korea", "south korea", "korean", "한국", "한국산"),
            ("cbam", "carbon border", "battery regulation", "critical raw materials", "due diligence", "reach", "recycling", "emissions", "탄소국경", "배터리규정", "핵심원자재", "공급망실사", "재활용", "배출", "환경규제"),
        ),
        core="EU의 탄소국경조정, 배터리규정, 핵심원자재·공급망 실사 정책이 한국 제조사의 원가·인증·수출 시간표를 바꿀 수 있는 신뢰 보도/공식 신호입니다.",
        impact="배터리/2차전지, 철강/화학, 자동차/부품, 탄소국경·공급망 정책 | 돈 버는 능력·할인율·시간표",
        point="인증·재활용·탄소비용·원산지 요건이 강화되면 한국 기업의 유럽 매출 마진과 CAPEX, 고객사 공급망 편입 조건이 바뀝니다.",
        counter="시행 유예, 세부 위임규정, 국가별 적용 방식이 남아 있으면 단기 실적 영향은 제한될 수 있습니다.",
        sectors="배터리/2차전지, 철강/화학, 자동차/부품, 탄소국경/공급망",
        impacts=("돈 버는 능력", "할인율", "시간표"),
        paths=("원가", "공급망", "정책 타임라인", "규제 리스크"),
        follow_up="EU 환경·산업 규제는 품목별 인증, 탄소비용, 원산지·재활용 요건이 숫자로 나오는 순간 한국 기업의 마진 가정이 바뀝니다.",
    ),
    StoryRule(
        key="eu_korea_digital_security_watch",
        title="EU, 한국 영향 디지털·AI·플랫폼·사이버 규제 신호",
        google_queries=(
            "Reuters EU South Korea AI Act Digital Markets Act cybersecurity data privacy cloud",
            "Bloomberg European Union Korea AI Act platform regulation cybersecurity data",
            "European Commission Korea AI Act DSA DMA cybersecurity cloud regulation",
            "\"EU\" \"Korea\" \"AI Act\" cybersecurity cloud data platform",
            "\"유럽연합\" \"한국\" AI법 플랫폼 사이버보안 개인정보 클라우드",
        ),
        required_groups=(
            ("eu", "european union", "european commission", "유럽연합", "유럽", "eu집행위"),
            ("korea", "south korea", "korean", "한국", "한국산"),
            ("ai act", "digital markets act", "digital services act", "cybersecurity", "data", "privacy", "cloud", "platform", "dma", "dsa", "인공지능법", "ai법", "플랫폼", "사이버보안", "개인정보", "클라우드", "데이터"),
        ),
        core="EU 디지털·AI·플랫폼·사이버 규제가 한국 플랫폼, 클라우드, 전자·보안 기업의 유럽 사업 조건과 준수비용을 바꿀 수 있는 신뢰 보도/공식 신호입니다.",
        impact="플랫폼/인터넷, AI/클라우드, 사이버보안, 전자/반도체 | 시간표·할인율·돈 버는 능력",
        point="규제 대상, 준수기한, 과징금·인증 의무가 구체화되면 유럽 매출 노출 기업의 비용, 제품 출시 일정, 밸류에이션 할인율이 바뀝니다.",
        counter="EU 규정이더라도 한국 기업의 유럽 매출 비중과 직접 적용 여부가 낮으면 한국장 가격 변수는 약할 수 있습니다.",
        sectors="플랫폼/인터넷, AI/클라우드, 사이버보안, 반도체/전자",
        impacts=("시간표", "할인율", "돈 버는 능력"),
        paths=("규제 준수", "정책 타임라인", "원가", "밸류체인"),
        follow_up="디지털 규제는 실제 적용 대상 기업, 과징금·인증 의무, 시행기한이 확인될 때만 고충격 재료로 남겨야 합니다.",
    ),
    StoryRule(
        key="eu_korea_sanctions_export_watch",
        title="EU, 한국 영향 제재·수출통제·공급망 정책 신호",
        google_queries=(
            "Reuters EU South Korea sanctions export controls Russia China supply chain semiconductor",
            "Bloomberg European Union Korea sanctions export control critical technology supply chain",
            "European Commission Korea sanctions export control Russia China critical technology",
            "\"EU\" \"Korea\" sanctions export controls semiconductor supply chain",
            "\"유럽연합\" \"한국\" 제재 수출통제 공급망 반도체 러시아 중국",
        ),
        required_groups=(
            ("eu", "european union", "european commission", "유럽연합", "유럽", "eu집행위"),
            ("korea", "south korea", "korean", "한국", "한국산"),
            ("sanction", "sanctions", "export control", "restricted", "dual-use", "russia", "china", "supply chain", "critical technology", "semiconductor", "제재", "수출통제", "이중용도", "러시아", "중국", "공급망", "첨단기술", "반도체"),
        ),
        core="EU 제재·수출통제·공급망 정책이 한국 기업의 판매 가능 국가, 우회수요, 소재·장비 조달 조건을 바꿀 수 있는 신뢰 보도/공식 신호입니다.",
        impact="반도체/장비, 방산/조선, 에너지/원자재, 공급망 | 돈 버는 능력·수급·시간표",
        point="대상 국가·품목·기업이 확정되면 한국 밸류체인의 매출처 제한, 대체수요, 재고·물류 비용, 수주 시간표가 바뀝니다.",
        counter="제재 패키지 초안이나 정치 발언 단계에서는 최종 품목, 예외 라이선스, 동맹국 적용 방식이 달라질 수 있습니다.",
        sectors="반도체/장비, 방산/조선, 에너지/원자재, 공급망",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("수출통제", "공급망", "정책 타임라인", "수급"),
        follow_up="제재·수출통제는 최종 관보, 대상 품목·기업, 예외 라이선스, 한국 기업의 직접 노출을 확인해야 고충격으로 인정합니다.",
    ),
    StoryRule(
        key="global_extreme_heat_mortality_watch",
        title="신뢰외신, 폭염 사망·기후 재난의 전력·식량 영향 보도",
        google_queries=(
            "Reuters heatwave deaths power demand grid food crops insurance",
            "AP News extreme heat deaths electricity demand agriculture food prices",
            "Reuters record heat deaths emergency power grid drought crops",
            "World Health Organization heatwave deaths emergency electricity food",
            "World Meteorological Organization extreme heat deaths power demand drought",
        ),
        required_groups=(
            ("heatwave", "heat wave", "extreme heat", "record heat", "high temperatures", "hot weather", "폭염", "극한 고온"),
            ("death", "deaths", "dead", "died", "killed", "fatalities", "death toll", "사망", "사망자", "사망자 수"),
        ),
        core="신뢰외신 또는 WHO·WMO가 폭염 사망과 광역 기후 재난을 보도한 사안입니다. 전력수요, 식량·물가, 보험손해, 산업가동 중 어느 경로가 실제로 동행하는지 확인해야 합니다.",
        impact="전력수요·LNG, 농산물·음식료 원가, 손해보험, 물류·산업가동 | 매출·마진·현금흐름·할인율·시간표",
        point="사망 규모가 큰 폭염은 단순 날씨 뉴스가 아니라 냉방 전력피크, 가뭄·농산물 수급, 보험손해, 노동·물류 차질로 전이될 수 있습니다.",
        counter="사망자 집계는 지연·추정치일 수 있고, 지역 재난이 전력·식량·보험 지표로 전이되지 않으면 한국장 직접 영향은 제한적입니다.",
        sectors="전력·LNG, 전력기기, 음식료·농산물 원가, 손해보험, 물류·산업재",
        impacts=("매출·마진·현금흐름", "밸류에이션/할인율", "시간표"),
        paths=("기후 재난", "전력수요", "원자재 비용", "보험손해", "공급·수요"),
        follow_up="사망자 공식 집계, 기상 경보 범위, 전력피크·LNG·농산물·보험손해·항만/물류 지표가 같은 방향으로 확인될 때만 가격 재료로 유지합니다.",
    ),
    StoryRule(
        key=BIS_GPU_REMOTE_KEY,
        title="미 상무부, 제3국 데이터센터 GPU 원격 접근 제한 추진",
        google_queries=(
            '"Commerce Department Finalizing Long-Awaited AI Remote Access Rule" "The Information"',
            '"China" "remote access" "AI chips" "Commerce Department" November 2026',
            'BIS remote access advanced computing cloud data centers China export controls 2026',
            'site:federalregister.gov "remote access" "advanced computing" "Bureau of Industry and Security"',
        ),
        required_groups=(
            ("remote access", "remotely accessing", "remote computing", "remote use",
             "원격 접근", "원격 접속", "원격 이용"),
            ("ai chip", "advanced computing", "semiconductor", "gpu", "data center",
             "datacenter", "cloud computing", "ai remote access", "반도체", "데이터센터"),
            ("china", "chinese", "prc", "country group d:5", "중국"),
        ),
        core="The Information은 2026년 11월 11일 미국 상무부가 중국 기업의 제3국 데이터센터 첨단 GPU 원격 이용을 제한하는 수출통제안을 부처 간 최종 조율하고 있다고 보도했습니다. 공식 규정의 확정·공포·발효와는 다릅니다.",
        impact="엔비디아·AMD 첨단 가속기 수출, 미국·아시아 데이터센터 GPU 조달·임대, 한국 HBM·서버 부품의 주문 시점 | 매출·마진·현금흐름·시간표",
        point="싱가포르·말레이시아·태국·인도네시아·브라질·노르웨이·남아공 7개국과 블랙웰급 이상 칩이 보도상 대상입니다. 신규 GPU 수출과 원격 서비스 제공의 제한 범위는 최종 BIS 원문으로 확인해야 합니다.",
        counter="7개국·칩 등급·미국 운영사 허가 면제·고객 신원/컴퓨팅 용량 보고는 아직 언론 보도상 조건이며, 현행 2026년 5월 BIS 지침과 새로운 규칙을 혼동하지 않습니다.",
        sectors="엔비디아·AMD AI 가속기, GPU 임대·클라우드, 한국 HBM·서버 제조·네트워크",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("보도·협의", "BIS 공식 규칙안", "연방관보 최종 규칙", "시행·허가 예외", "집행·고객 주문"),
        follow_up="BIS·연방관보의 규칙번호, 대상 7개국, ECCN·칩 성능 문턱, 미국 운영사 예외·원격차단·고객/용량 신고, 공포·발효일, 허가·단속·실제 데이터센터 주문 변화를 확인합니다.",
        trusted_sources=("The Information", "Reuters", "Bloomberg", "Associated Press",
                         "Bureau of Industry and Security", "Federal Register", "U.S. Department of Commerce"),
    ),
    StoryRule(
        key="us_trusted_policy_shock_broad",
        title="신뢰외신, 미국 고충격 정책 후보 보도",
        google_queries=(
            "Reuters Bloomberg US policy ban tariff export control investigation subsidy loan nuclear data center power grid robotics semiconductor fertilizer agriculture",
            "Reuters Bloomberg Trump administration national security import restriction equipment energy inverter robot drone satellite",
            "Reuters Bloomberg Commerce BIS USTR FCC DOE FERC NRC USDA policy ban investigation subsidy loan supply chain",
            "Politico Reuters Commerce Chinese imports robots drones equipment national security tariffs",
            "Bloomberg Reuters DOE FERC NRC USDA nuclear reactors data centers power grid low cost loans fertilizer agriculture",
        ),
        required_groups=(
            ("commerce", "bis", "ustr", "fcc", "federal communications commission", "doe", "ferc", "nrc", "white house", "treasury", "ofac", "trump administration"),
            ("ban", "barred", "restrict", "restriction", "tariff", "tariffs", "export control", "sanction", "investigation", "review", "subsidy", "loan", "loans", "low-cost", "rule", "national security"),
            ("semiconductor", "ai chip", "robot", "robotics", "drone", "inverter", "solar", "grid", "power", "data center", "nuclear", "reactor", "transformer", "battery", "critical minerals", "steel", "shipbuilding", "satellite", "defense", "uranium", "fertilizer", "phosphate", "agriculture", "biofuel", "food supply"),
        ),
        core="Reuters·Bloomberg 등 신뢰외신에서 미국 정부·규제기관의 수입제한, 관세, 수출통제, 보조금, 대출, 인허가, 산업비용 정책 후보가 보도된 사안입니다.",
        impact="반도체/AI, 전력망/데이터센터, 원전/전력기기, 로봇/자동화, 비료/농업 원가, 방산/공급망 | 돈 버는 능력·수급·시간표",
        point="정책 대상 품목과 시행일이 공식화되면 한국 밸류체인의 매출처, 원가, 수주 시간표, 중국 대체 수요가 바뀔 수 있습니다.",
        counter="신뢰외신 보도 단계에서는 공식 문서, 품목코드, 시행일, 예외 조항, 실제 예산·대출 조건이 확정되지 않았습니다.",
        sectors="반도체/AI, 전력망/데이터센터, 원전/전력기기, 로봇/자동화, 비료/농업 원가, 방산/공급망",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("정책 타임라인", "공급망", "밸류체인", "수급"),
        follow_up="이 넓은 안전망은 특정 테마 룰이 없는 새 정책축을 놓치지 않기 위한 것입니다. 송출 후에는 공식 원문, 품목·세율·시행일, 한국 기업 직접 노출을 확인해야 합니다.",
    ),
    StoryRule(
        key="us_japan_korea_smr_moc_state_watch",
        title="미·일·한, 제3국 SMR 배치 협력 MOC 체결",
        google_queries=(
            "site:state.gov \"Republic of Korea\" \"Small Modular Reactor\" \"Memorandum of Cooperation\" \"Samsung C&T\"",
            "\"United States\" \"Japan\" \"Republic of Korea\" \"Small Modular Reactor\" \"Memorandum of Cooperation\" \"Samsung C&T\"",
            "\"GE Vernova\" Hitachi \"Samsung C&T\" SGE BWRX-300 SMR Europe",
            "\"FIRST Program\" \"SMR Regional Training Hub\" \"Republic of Korea\"",
            "Reuters Bloomberg \"South Korea\" Japan US small modular reactor memorandum cooperation Samsung C&T",
        ),
        required_groups=(
            ("small modular reactor", "small modular reactors", "smr", "bwrx-300"),
            ("memorandum of cooperation", "moc", "signed", "cooperation"),
            ("republic of korea", "south korea", "korea"),
            ("japan", "japanese", "trilateral"),
            ("samsung c&t", "ge vernova", "hitachi", "first program", "regional training hub", "indo-pacific", "europe"),
        ),
        core="미 국무부 또는 신뢰 소스 기준 미·일·한이 제3국 SMR 배치를 가속하기 위한 3국 협력각서(MOC)를 체결했다는 신호입니다. 원문에는 FIRST 프로그램 1,000만 달러 이상 지원, GE Vernova·Hitachi·Samsung C&T·SGE의 BWRX-300 유럽 배치 이니셔티브가 함께 언급됩니다.",
        impact="원전/SMR, 삼성물산/건설·EPC, 원전 기자재/전력기기, BWRX-300 밸류체인 | 시간표·수급·돈 버는 능력·할인율",
        point="MOC는 확정 수주가 아니라 제3국 SMR 사업의 정책 시간표와 파이낸싱 신뢰도, 민간 밸류체인 기대를 높이는 재료입니다. 삼성물산이 원문에 직접 언급되면 한국장에서는 원전 EPC와 기자재 밸류체인 기대가 먼저 움직일 수 있습니다.",
        counter="확정 매출 확인 불가. 협력각서(MOC)는 EPC 계약, 공급계약, 확정 매출이 아닙니다. FIRST 자금도 기술지원·훈련허브 성격이라 실제 건설 CAPEX와 다르며, 국가·부지·라이선스·계약 범위가 확인돼야 실적 재료가 됩니다.",
        sectors="원전/SMR, 삼성물산/건설·EPC, 원전 기자재/전력기기, BWRX-300 밸류체인",
        impacts=("시간표", "수급", "돈 버는 능력", "할인율"),
        paths=("정책 타임라인", "계약 가시성", "원전 밸류체인", "프로젝트 파이낸싱", "수급"),
        follow_up="이 뉴스는 MOC 단계라 확정 수주로 계산하지 않습니다. 후속으로 삼성물산·GE Vernova·Hitachi·SGE 공시, BWRX-300 프로젝트 국가·부지·EPC 범위, 인허가·금융 일정, 한국 기자재 공급망 노출을 확인해야 합니다.",
        trusted_sources=(
            "Aju Press",
            "American Nuclear Society -- ANS",
            "American Nuclear Society",
            "World Nuclear News",
            "POWER Magazine",
            "SMR Insider",
            "The Express Tribune",
            "U.S. Embassy & Consulates in China",
            "U.S. Mission to the European Union",
        ),
    ),
    StoryRule(
        key="us_doe_energy_security_policy",
        title="미 에너지부, 전력망·원전·에너지 장비 지원/제한 정책 보도",
        google_queries=(
            "Reuters Bloomberg DOE loan guarantee nuclear reactors data centers power grid energy security",
            "Reuters Bloomberg Department of Energy conditional commitment loan guarantee nuclear grid transformer",
            "Reuters Bloomberg DOE funding opportunity grid deployment transformer critical materials nuclear fuel",
            "Reuters Bloomberg DOE ban restriction efficiency standard energy equipment transformer inverter",
            "Bloomberg Reuters Department of Energy low cost loans AP1000 reactors data centers",
        ),
        required_groups=(
            ("doe", "department of energy", "energy department"),
            ("loan", "loans", "loan guarantee", "conditional commitment", "funding", "grant", "award", "selected", "ban", "restriction", "efficiency standard", "low-cost"),
            ("grid", "power", "transmission", "data center", "nuclear", "reactor", "ap1000", "transformer", "uranium", "nuclear fuel", "critical materials", "inverter"),
        ),
        core="미 에너지부(DOE)의 대출보증, 조건부 지원 약정, 자금지원, 효율규제, 금지·제한 정책이 전력망·원전·에너지 장비 밸류체인에 영향을 줄 수 있다는 신뢰외신 보도입니다.",
        impact="전력망/전력기기, 원전/SMR/핵연료, 데이터센터 전력, 핵심소재/에너지 공급망 | 돈 버는 능력·수급·시간표·할인율",
        point="DOE의 자금지원·대출·규제는 프로젝트 착공과 장비 발주 시간표, 원전/전력기기 수주 가시성, 데이터센터 전력 병목 프리미엄을 동시에 바꿀 수 있습니다.",
        counter="신뢰외신 보도 단계에서는 최종 DOE 원문, 선정 기업, 금액, 대출 조건, 인허가·착공 일정, 한국 기업 공급망 노출이 확정되지 않았습니다.",
        sectors="전력망/전력기기, 원전/SMR/핵연료, 데이터센터 전력, 핵심소재/에너지 공급망",
        impacts=("돈 버는 능력", "수급", "시간표", "할인율"),
        paths=("정책 타임라인", "전력망 투자", "원전/핵연료", "대출·보조금", "공급망"),
        follow_up="DOE 보도는 금액·대출조건·선정기업·시행일·조달일정이 원문에서 확인될 때 고충격으로 남깁니다. 국내 기업은 미국 프로젝트 노출이 없으면 테마 반응으로 제한합니다.",
    ),
    StoryRule(
        key="iran_hormuz_military_escalation",
        title="미국, 이란 재공격·호르무즈 상선 피격: 휴전·유가 리스크",
        google_queries=(
            "site:apnews.com Iran Hormuz attack ship strike ceasefire",
            "Iran Hormuz attack ship airstrikes AP News",
            "U.S. strikes Iran ship Strait of Hormuz ceasefire AP Reuters CNBC",
            "Iran retaliates Gulf states Hormuz vessel attack AP News",
        ),
        required_groups=(
            ("iran", "iranian", "tehran", "이란"),
            ("hormuz", "strait of hormuz", "ship", "vessel", "tanker", "gulf"),
            ("attack", "attacks", "attacked", "strike", "strikes", "airstrike", "airstrikes", "retaliation", "ceasefire", "missile", "drone", "closed"),
        ),
        core="AP·Reuters·CNBC 등 신뢰외신에서 호르무즈 상선 피격과 미국의 이란 재공격, 이란의 역내 대응으로 휴전과 해상운송 안전이 다시 흔들린 사안입니다.",
        impact="정유/화학, 해운/운임, 방산/지정학, 환율 민감주 | 돈 버는 능력·할인율·수급·시간표",
        point="호르무즈 통항 차질은 유가·운임·보험료와 원/달러를 통해 한국 수입 원가를 높이고, 해운·방산 수급을 자극할 수 있습니다.",
        counter="단발성 보복 뒤 추가 공격이 멈추고 상선 통항이 유지되면 유가·운임 충격은 빠르게 되돌릴 수 있습니다.",
        sectors="정유/화학, 해운/운임, 방산/지정학, 환율 민감주",
        impacts=("돈 버는 능력", "할인율", "수급", "시간표"),
        paths=("지정학 리스크", "유가·운임", "원자재 비용", "환율", "정책 타임라인"),
        follow_up="미 국방부·CENTCOM·백악관 후속, 실제 선박 통항 감소, WTI/Brent·운임·USD/KRW·방산주 반응을 확인합니다.",
    ),
    StoryRule(
        key="us_china_ai_safety_talks",
        title="미·중, AI 안전 통지체계 협의: 정상회담 후속 확인",
        google_queries=(
            "Reuters Bessent He Lifeng AI safety notifications talks",
            "Reuters US China artificial intelligence safety notification mechanism Bessent He",
            "site:reuters.com Bessent China AI safety notification He Lifeng",
        ),
        required_groups=(
            ("bessent", "treasury secretary", "u.s. treasury"),
            ("he lifeng", "chinese vice premier", "vice premier"),
            ("ai", "artificial intelligence"),
            ("safety", "notification", "notifications", "national security", "talks", "mechanism"),
        ),
        core="미·중 장관급 협의에서 AI 안전 통지체계가 의제로 올라간 사안입니다.",
        impact="반도체/AI, 클라우드/보안 AI, 미중 기술규제 | 시간표·수급·돈 버는 능력",
        point="양국이 실제 통지체계나 공동 안전원칙을 채택하면 모델 배포·사이버안보·첨단칩 통제의 정책 경로가 달라질 수 있습니다.",
        counter="현재는 미국 측 제안과 협의 단계로, 중국의 수용·구체 범위·법적 구속력은 확정되지 않았습니다.",
        sectors="반도체/AI, 클라우드/보안 AI, 미중 기술규제",
        impacts=("시간표", "수급", "돈 버는 능력"),
        paths=("미중 AI 협의", "정책 타임라인", "수출통제", "국가안보"),
        follow_up="2026년 9월 24일 정상회담에서 AI 안전 통지체계가 채택되는지, 적용 대상·통지 요건·수출통제와의 관계가 구체화되는지 확인합니다.",
    ),
    StoryRule(
        key="trump_direct_policy_remarks_watch",
        title="트럼프 대통령 직접 발언, 시장 영향 정책 신호",
        google_queries=(
            "site:reuters.com Trump AI force AI czar adviser White House",
            "\"AI force\" \"AI czar\" Trump Reuters",
            "\"new AI adviser\" Trump Reuters",
            "Trump AI force executive order budget procurement Reuters",
            "Trump AI czar appointment White House Reuters",
            "\"Super Intelligence Force\" Trump Jay Clayton Andrew Ferguson Emil Michael Scott Kupor",
            "\"Super Intelligence Force\" charter budget authority report White House",
            "\"Super Intelligence Force\" AP Reuters CBS Trump",
            "site:reuters.com Trump says tariffs chips AI semiconductor China",
            "site:reuters.com Trump says Iran Israel Hormuz oil",
            "site:reuters.com Trump Iran wants talks negotiations",
            "site:reuters.com Trump says Iran wants deal contacted",
            "site:reuters.com Trump Iran reached out seeking new agreement",
            "site:bloomberg.com Trump Iran reached out seeking new agreement",
            "site:reuters.com Trump says NATO defense spending Ukraine Russia",
            "site:reuters.com Trump says South Korea troops burden sharing defense",
            "site:reuters.com Trump says Fed rates dollar tariffs oil",
            "site:apnews.com Trump NATO Iran Ukraine defense spending tariffs",
            "site:apnews.com Trump Iran wants negotiations talks deal",
            "site:apnews.com Trump says China tariffs chips oil Fed",
            "site:cnbc.com Trump tariffs Fed dollar oil chips nuclear data centers",
            "site:cnbc.com Trump Iran wants negotiations talks deal",
            "site:marketwatch.com Trump tariffs Fed dollar oil Iran chips",
            "Trump says Iran wants negotiations Reuters",
            "Trump says Iran wants to negotiate Reuters",
            "Trump contacted by Iran wants negotiations Reuters",
            "\"Trump says Iran reached out seeking a new agreement\"",
            "\"Iran reached out seeking a new agreement\" Trump",
            "\"TRUMP SAYS IRAN REACHED OUT SEEKING A NEW AGREEMENT\"",
            "Trump says tariff semiconductor China Taiwan Korea dollar Fed oil nuclear data center Reuters",
            "President Trump remarks tariffs export controls sanctions defense burden sharing South Korea Reuters",
            "Trump says Iran Israel war strike ceasefire oil Hormuz Middle East Reuters",
            "Trump warns Iran Israel Strait of Hormuz oil tanker shipping Reuters",
            "Trump comments Red Sea Houthi Iran missile strike Brent WTI Reuters",
            "Trump says Russia Ukraine NATO defense spending sanctions oil gas Reuters",
            "Trump says North Korea South Korea US troops burden sharing defense Reuters",
        ),
        required_groups=(
            ("trump", "president trump", "donald trump", "donald j. trump", "트럼프"),
            ("says", "said", "remarks", "comments", "announces", "backs", "orders", "warns", "threatens", "signals", "vows", "signs", "creates", "establishes", "appoints", "names", "말했다", "밝혔다", "발언", "언급", "임명", "창설"),
            (
                "tariff", "tariffs", "export control", "sanctions", "fed", "rate", "dollar", "oil",
                "china", "taiwan", "korea", "south korea", "defense", "burden sharing", "usfk",
                "semiconductor", "chip", "ai", "data center", "power grid", "nuclear", "reactor",
                "iran", "israel", "middle east", "hormuz", "strait of hormuz", "red sea", "houthi",
                "missile", "strike", "ceasefire", "war", "war powers", "brent", "wti", "tanker",
                "shipping", "lng", "natural gas", "russia", "ukraine", "nato", "north korea",
                "steel", "copper", "transformer", "pharma", "drug price", "autos", "ev",
                "iran wants", "negotiate", "negotiations", "talks", "contacted by iran",
                "reached out", "new agreement", "seeking a new agreement", "reached out seeking",
                "이란", "협상", "연락", "유가", "호르무즈", "관세", "방위비", "나토", "우크라이나", "러시아", "달러", "금리", "반도체",
            ),
        ),
        core="Reuters·Bloomberg·CNBC 등 신뢰외신에서 트럼프 대통령의 직접 발언이 관세, 수출통제, 금리·달러, 유가·에너지, 이란·이스라엘·중동 전쟁위험, 방위비, 반도체·AI 인프라 정책 기대를 움직인 사안입니다.",
        impact="관세/수출주, 반도체/AI, 전력망/원전, 방산/지정학, 정유·화학·해운, 환율·금리 민감주 | 돈 버는 능력·할인율·수급·시간표",
        point="트럼프 직접 발언은 공식 문서 전이라도 정책 확률과 시장 할인율을 먼저 움직일 수 있습니다. 특히 이란·이스라엘·호르무즈·홍해 관련 전쟁 발언은 유가, 운임, 방산 수요, 정유·화학 원가, 환율 리스크를 즉시 건드립니다.",
        counter="발언은 행정명령·관보·부처 공고가 아니므로 실제 정책 범위가 축소되거나 일정이 밀릴 수 있습니다. 단순 정치 발언이면 하루짜리 수급으로 끝날 수 있습니다.",
        sectors="관세/수출주, 반도체/AI, 전력망/원전, 방산/지정학, 정유·화학·해운, 환율·금리 민감주",
        impacts=("돈 버는 능력", "할인율", "수급", "시간표"),
        paths=("정책 타임라인", "할인율", "공급망", "지정학 리스크", "원자재 비용", "수급"),
        follow_up="트럼프 발언은 모두 감시하되, 송출 후에는 백악관 원문, 부처 후속 문서, 품목·국가·시행일, 유가·환율·운임·방산 티커 반응, 한국 기업 직접 노출을 재확인해야 합니다. 단순 선거성 발언은 실패 신호로 처리합니다.",
    ),
    StoryRule(
        key="global_korea_policy_shock_broad",
        title="신뢰외신, 한국 직접 영향 해외 정책 후보 보도",
        google_queries=(
            "Reuters Bloomberg South Korea tariff quota safeguard export control regulation steel battery semiconductor shipbuilding fertilizer agriculture",
            "Reuters Bloomberg Korea policy impact EU China Japan Taiwan Middle East sanctions tariff export controls supply chain fertilizer food",
            "\"South Korea\" \"tariff\" \"quota\" \"export control\" Reuters Bloomberg",
            "\"Korean\" steel battery semiconductor shipbuilding fertilizer regulation tariff quota Reuters Bloomberg",
            "\"한국산\" 관세 쿼터 규제 완화 강화 EU 미국 중국 일본 수출통제 비료 농업",
        ),
        required_groups=(
            ("korea", "south korea", "korean", "한국", "한국산"),
            ("tariff", "quota", "safeguard", "anti-dumping", "export control", "sanction", "regulation", "ban", "restriction", "customs", "duty", "관세", "쿼터", "세이프가드", "반덤핑", "수출통제", "제재", "규제"),
            ("steel", "battery", "semiconductor", "shipbuilding", "auto", "chemical", "solar", "transformer", "defense", "critical minerals", "fertilizer", "agriculture", "food", "철강", "배터리", "반도체", "조선", "자동차", "화학", "변압기", "방산", "비료", "농업", "식량"),
        ),
        core="미국·EU·중국·일본 등 해외 정책이 한국산 제품이나 한국 기업의 수출 조건을 직접 바꿀 수 있다는 신뢰 보도/공식 신호입니다.",
        impact="한국 수출주, 철강/배터리/반도체/조선/자동차/화학/전력기기/비료·음식료 원가 | 돈 버는 능력·수급·시간표",
        point="한국산 품목의 관세, 쿼터, 수출통제, 제재, 인증·규제 조건이 바뀌면 마진, 물량, 주문 이전, 테마 수급이 함께 움직일 수 있습니다.",
        counter="해외 정책 보도만으로는 품목 범위, 국가별 쿼터, 예외 조항, 시행일, 한국 기업 직접 노출이 확정되지 않습니다.",
        sectors="한국 수출주, 철강/배터리/반도체/조선/자동차/화학/전력기기/비료·음식료 원가",
        impacts=("돈 버는 능력", "수급", "시간표"),
        paths=("무역규제", "정책 타임라인", "공급망", "수급"),
        follow_up="한국산 또는 한국 기업 직접 노출이 원문에 있어야 고충격으로 남깁니다. 단순 해외 일반 규제는 공식 문서와 국내 밸류체인 연결이 없으면 제외합니다.",
    ),
)


def now_kst() -> dt.datetime:
    return dt.datetime.now(tz=KST)


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def korea_octg_ad_review_facts(
    title: str, body: str, document_number: str, link: str,
) -> dict[str, object] | None:
    """Validate and extract the scoped facts in Federal Register 2026-24848."""
    if (
        document_number != KOREA_OCTG_AD_REVIEW_DOC
        or not link.startswith("https://www.federalregister.gov/documents/2026/12/08/2026-24848/")
    ):
        return None
    title_low = clean_text(title).lower()
    body_low = clean_text(body).lower()
    required_title = (
        "certain oil country tubular goods from the republic of korea",
        "preliminary results and rescission, in part",
        "antidumping duty administrative review; 2024-2025",
    )
    required_body = (
        "a-580-870", "period of review (por)", "september 1, 2024",
        "august 31, 2025", "no reviewable, suspended entries",
        "commerce intends to verify the information submitted by iljin",
        "publication date of the final results of this administrative review",
        "no later than seven days after the date on which the last verification report",
        "not later than five days after the date for filing case briefs",
        "within 30 days after the date of publication of this notice",
        "no earlier than 35 days after the date of publication of this notice",
        "for previously investigated or reviewed companies not covered by this review",
        "if the exporter is not a firm covered in this review, or the ltfv investigation, but the manufacturer is",
        "the cash deposit rate for all other manufacturers or exporters will continue to be 5.24 percent",
        "5.24 percent", "cash deposit requirements",
    )
    if (
        any(term not in title_low for term in required_title)
        or "countervailing duty administrative review" in title_low
        or any(term not in body_low for term in required_body)
    ):
        return None

    plain = clean_text(body)
    margin_patterns = (
        (r"ILJIN Steel Corporation[\s.*]+1\.22", "ILJIN", "1.22"),
        (r"SeAH Steel Corporation[\s.*]+0\.00", "SeAH", "0.00"),
        (r"Review-Specific Rate for Non-Examined Companies[\s.*]+1\.22", "non_examined", "1.22"),
    )
    for pattern, _, _ in margin_patterns:
        if not re.search(pattern, plain, flags=re.IGNORECASE):
            return None
    if not all(name.lower() in body_low for name in KOREA_OCTG_RESCINDED_COMPANIES):
        return None
    return {
        "event_key": KOREA_OCTG_AD_REVIEW_EVENT,
        "document_number": KOREA_OCTG_AD_REVIEW_DOC,
        "docket": "A-580-870",
        "product": "특정 한국산 유정용 강관(OCTG)",
        "review_period": "2024년 9월 1일~2025년 8월 31일",
        "margins": {name: rate for _, name, rate in margin_patterns},
        "rescinded_companies": list(KOREA_OCTG_RESCINDED_COMPANIES),
        "rescinded_count": len(KOREA_OCTG_RESCINDED_COMPANIES),
        "all_other_rate": "5.24",
    }


def fetch_text(url: str, timeout: int = 8) -> str:
    user_agent = "KHS-trusted-policy-news-watch contact=github-actions"
    accept = "application/rss+xml, text/xml, text/html;q=0.8, */*;q=0.5"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": user_agent, "Accept": accept},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode(resp.headers.get_content_charset() or "utf-8", errors="replace")
    except (OSError, TimeoutError) as direct_error:
        # Direct GitHub-runner access to Treasury/UDN can be blocked. Reuse the
        # already configured policy proxy/direct race only for these named
        # verified first-party/research sources, without changing RSS sourcing.
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        if host not in {"home.treasury.gov", "money.udn.com", "www.mofcom.gov.cn", "hzf.mofcom.gov.cn", "www.fcc.gov"}:
            raise
        body, error = fetch_policy_source_with_fallback(
            url, user_agent=user_agent, timeout=timeout, attempts=1, accept=accept
        )
        if body:
            print(f"trusted_policy_news=source_fallback_verified host={host}")
            return body
        raise RuntimeError(
            f"Policy source fetch failed after direct/proxy fallback host={host}: {error}"
        ) from direct_error


def google_news_rss_url(query: str) -> str:
    return "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"}
    )


def parse_pub_date(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except Exception:
        try:
            parsed = dt.datetime.fromisoformat(value)
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(KST)


def source_name(item: ET.Element) -> str:
    source = item.find("source")
    if source is not None:
        return clean_text(source.text)
    title = clean_text(item.findtext("title"))
    if " - " in title:
        return title.rsplit(" - ", 1)[-1].strip()
    return ""


def source_key(name: str) -> str:
    return clean_text(name).lower()


def is_trusted_source(name: str) -> bool:
    key = source_key(name)
    if key in TRUSTED_SOURCES:
        return True
    return "department of state" in key or "state department" in key or "state.gov" in key


def is_rule_trusted_source(name: str, rule: StoryRule) -> bool:
    key = source_key(name)
    return any(key == source_key(source) for source in rule.trusted_sources)


def trusted_wire_source(text: str) -> str:
    low = text.lower()
    if "reuters" in low:
        return "Reuters"
    if "bloomberg" in low:
        return "Bloomberg"
    return ""


def is_trusted_wire_relay(publisher: str, text: str) -> bool:
    key = source_key(publisher)
    return key in TRUSTED_WIRE_RELAY_SOURCES and bool(trusted_wire_source(text))


def has_required_terms(text: str, rule: StoryRule) -> bool:
    low = text.lower()
    return all(any(term.lower() in low for term in group) for group in rule.required_groups)


def is_direct_trump_statement_title(title: str) -> bool:
    """Reject third-party reporting that merely contains the words Trump and says."""
    low = clean_story_title(title).lower()
    return bool(
        re.search(
            r"\b(?:president\s+)?trump\s+(?:says|said|remarks|comments|announces|backs|orders|warns|threatens|signals|vows|signs|creates|establishes|appoints|names)\b",
            low,
        )
        or re.search(r"\btrump\s+on\b", low)
    )


def load_seen() -> dict:
    if not SEEN_PATH.exists():
        return {"seen": {}, "updated_at_kst": ""}
    try:
        return json.loads(SEEN_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"seen": {}, "updated_at_kst": ""}


def bis_gpu_remote_press_identity(raw: str) -> bool:
    """Verify the publisher's exact headline and date; never call the index the full article."""
    low = clean_text(raw).lower()
    return (
        "commerce department finalizing long-awaited ai remote access rule" in low
        and ("chinese ai firms" in low or "china" in low or "remote access" in low)
        and ("nov 11, 2026" in low or "november 11, 2026" in low or "remotely accessing" in low)
    )


def bis_gpu_remote_official_identity(raw: str) -> bool:
    """Require the actual newly published BIS subject, not an old AI diffusion rule."""
    low = clean_text(raw).lower()
    return (
        ("remote access" in low or "remote computing" in low)
        and any(x in low for x in ("advanced computing", "advanced semiconductors", "super intelligence", "artificial intelligence", "ai chips"))
        and any(x in low for x in ("china", "chinese", "prc", "country group d:5"))
        and any(x in low for x in ("export control", "export administration regulations", "bureau of industry and security"))
    )


def bis_gpu_remote_reprint_identity(raw: str) -> bool:
    """Independently validate an article reproducing the specific The Information report."""
    low = clean_text(raw).lower()
    return (
        "the information" in low
        and "commerce department" in low
        and "remote" in low
        and any(x in low for x in ("seven additional countries", "seven countries", "seven additional"))
        and any(x in low for x in ("u.s. finalizing rule", "us finalizing rule", "rule to block china"))
        and ("november 2026" in low or "12/11/2026" in low or "reported on wednesday" in low)
    )


def bis_gpu_remote_official_candidate(raw: str) -> bool:
    """A loose metadata filter; full BIS body must pass the stronger identity."""
    low = clean_text(raw).lower()
    return (
        any(x in low for x in ("remote access", "remote computing", "remotely access"))
        and any(x in low for x in ("advanced computing", "advanced semiconductors", "super intelligence", "artificial intelligence", "ai chips", "data center", "cloud computing"))
    )


def bis_gpu_remote_diffusion_rescission_body_verified(raw: str) -> bool:
    """Only actual BIS rule language, not the May 2025 non-enforcement press release."""
    low = clean_text(raw).lower()
    return (
        any(x in low for x in ("framework for artificial intelligence diffusion", "ai diffusion rule"))
        and any(x in low for x in ("rescind", "rescission", "revok", "repeal", "remove the", "removing the"))
        and any(x in low for x in ("export administration regulations", "bureau of industry and security", "department of commerce"))
    )


def bis_gpu_remote_megaspeed_entity_list_body_verified(raw: str) -> bool:
    """Official designation only; a congressional inquiry is not a BIS listing."""
    low = clean_text(raw).lower()
    return (
        "megaspeed" in low
        and "entity list" in low
        and any(x in low for x in ("additions to the entity list", "adding", "added", "addition of", "designation"))
        and any(x in low for x in ("bureau of industry and security", "export administration regulations", "department of commerce"))
    )


def bis_gpu_remote_news_stage(title: str, *, official: bool = False, document: str = "") -> str:
    """A media forecast cannot become a final rule by containing 'finalizing'."""
    low = clean_story_title(title).lower()
    official_label = "official" if official else "reported"
    if any(x in low for x in ("rescinds", "withdraws", "revokes", "repeals", "철회", "폐지")):
        kind = "withdrawal"
    elif any(x in low for x in ("enforcement action", "fines", "penalty", "charges", "집행", "제재 집행")):
        kind = "enforcement"
    elif any(x in low for x in ("exemption", "license exception", "licensing waiver", "면제", "예외")):
        kind = "exception"
    elif any(x in low for x in ("takes effect", "enters into force", "effective today", "발효", "시행")):
        kind = "effective"
    elif any(x in low for x in ("final rule", "adopts rule", "issues final", "rule published", "promulgates", "최종 규정", "최종 규칙", "공포")):
        kind = "final"
    elif any(x in low for x in ("proposed rule", "notice of proposed", "rule proposal", "official proposal", "규칙안", "입법예고")):
        kind = "proposal"
    else:
        kind = "negotiation"
    if kind == "negotiation":
        return "press-negotiation-2026-11-11"
    if official and not document:
        return ""
    suffix = ("-" + re.sub(r"[^a-zA-Z0-9-]", "", document)) if official else ""
    return f"{official_label}-{kind}{suffix}"


def fcc_800_uas_adoption_body_verified(raw: str) -> bool:
    """Require the October 29 adoption, not the October 8 draft or vote agenda."""
    low = clean_text(raw).lower()
    return bool(
        ("800 mhz" in low or "800mhz" in low)
        and ("cellular" in low)
        and ("50 megahertz" in low or "50 mhz" in low or "50mhz" in low)
        and any(x in low for x in ("drone", "drones", "unmanned aircraft", "uncrewed aircraft", "uas"))
        and any(x in low for x in ("commission voted", "fcc voted", "fcc) voted", "voted on october 29", "order adopted today", "adopted the new rules", "the commission adopted"))
        and any(x in low for x in ("october 29, 2026", "oct 29, 2026", "29 october 2026", "10/29/2026", "2026-10-29"))
    )


def fcc_optics_followup_headline(title: str) -> bool:
    return bool(
        re.search(r"\bchin(?:a|ese)\b", title, re.I)
        and re.search(r"optical\s+(?:transceivers?|modules?)|data\s*cent(?:er|re)", title, re.I)
        and re.search(r"curb|ban|block|restrict", title, re.I)
    )


def fcc_optics_followup_rss_only(title: str) -> bool:
    return bool(
        fcc_optics_followup_headline(title)
        and re.search(r"\bdespite\b.{0,100}\b(?:opposition|pushback|lobbying)\b", title, re.I)
        and not re.search(r"\b(?:adopts?|adopted|finalizes?|finalized|takes effect|withdraws?)\b", title, re.I)
    )


def fcc_optics_followup_evidence(title: str, body: str) -> dict | None:
    if not fcc_optics_followup_headline(title):
        return None
    text = clean_text(body).lower()
    lead = text[:1600]
    scope = r"\bnew models? of chinese(?:-made)? (?:optical transceivers?|optical modules?)\b|\bnew chinese(?:-made)? optical transceiver models?\b"
    scope_verified = any(
        re.search(r"\bfcc\b|federal communications commission", sentence)
        and re.search(scope, sentence)
        and re.search(r"\b(?:ban|block|bar|restrict)\w*\s+(?:u\.?s\.?\s+)?imports?\b", sentence)
        for sentence in re.split(r"(?<=[.!?])\s+", lead)
    )
    progress = (
        re.search(r"trump administration", lead)
        and re.search(r"\b(?:plans? to press ahead|is (?:moving (?:forward|ahead)|pressing ahead))\b", lead)
        and re.search(r"\bdespite\s+(?:pushback|opposition|.{1,75}\blobbying)\b", lead)
    )
    if not (scope_verified and progress):
        return None
    if not re.search(r"\b(?:amazon|google|meta|microsoft)\b", lead):
        return None
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return {
        "china_share": any(
            all(term in sentence for term in ("counterpoint research", "optical transceiver", "market"))
            and bool(re.search(r"\bchin(?:a|ese)\b", sentence) and re.search(r"two[- ]thirds", sentence))
            for sentence in sentences
        ),
        "us_scale_gap": any(
            all(term in sentence for term in ("coherent", "lumentum", "lack the scale to replace"))
            for sentence in sentences
        ),
    }


def fcc_optics_press_url(value: str, *, from_feed: bool = False) -> str:
    parsed = urllib.parse.urlsplit(value)
    if from_feed and parsed.hostname in {"www.bing.com", "bing.com"} and parsed.path.lower() == "/news/apiclick.aspx":
        destination = urllib.parse.parse_qs(parsed.query).get("url", [""])[0]
        parsed = urllib.parse.urlsplit(destination)
    if parsed.scheme != "https" or parsed.netloc.lower() not in FCC_OPTICS_PRESS_HOSTS or parsed.path in {"", "/"}:
        return ""
    return urllib.parse.urlunsplit(parsed._replace(fragment=""))


def verified_fcc_optics_followup(url: str, headline: str, raw: str, now: dt.datetime) -> dict | None:
    url = fcc_optics_press_url(url)
    if not url:
        return None
    host = urllib.parse.urlsplit(url).hostname
    detail = extract_article_detail(raw, headline, source_url=url)
    title = clean_text(detail.get("title"))
    body = detail.get("body") or ""
    evidence = fcc_optics_followup_evidence(title, body) if detail.get("body_verified") else None
    if evidence is None:
        return None
    published = parse_pub_date(detail.get("published_kst"))
    if host == "www.devdiscourse.com":
        parser = ArticleHTMLParser()
        parser.feed(raw)
        if parser.meta.get("article:author", "").casefold() != "reuters":
            return None
    elif host != "www.reuters.com" and not re.search(
        r"^\s*WASHINGTON[^\n()]{0,35}\(Reuters\)\s*[-–]", body[:1000], re.M
    ):
        return None
    if not published or not dt.timedelta() <= now - published <= dt.timedelta(hours=MAX_AGE_HOURS):
        return None
    return {
        "title": title, "link": url, "source": FCC_OPTICS_PRESS_HOSTS[host],
        "published_kst": published.isoformat(timespec="seconds"),
        "priority": SOURCE_PRIORITY["reuters"], "body_verified": True,
        "fcc_optics_followup": evidence,
    }


def collect_fcc_optics_followup(rule: StoryRule, now: dt.datetime) -> list[dict]:
    stage_marker = {"body_verified": True, "fcc_optics_followup": {}}
    if story_event_fingerprint(rule, [stage_marker]) in (load_seen().get("seen") or {}):
        return []

    def try_articles(candidates: dict[str, str]) -> list[dict]:
        for url, title in list(candidates.items())[:4]:
            host = urllib.parse.urlsplit(url).hostname
            try:
                item = verified_fcc_optics_followup(url, title, fetch_text(url), now)
            except (OSError, ValueError) as exc:
                print(f"trusted_policy_news=fcc_optics_followup_unavailable host={host} error={type(exc).__name__}")
                continue
            if item:
                print(f"trusted_policy_news=fcc_optics_followup_body_verified host={host} published={item['published_kst']}")
                return [item]
            print(f"trusted_policy_news=fcc_optics_followup_rejected host={host} reason=body_identity_scope_or_date")
        return []

    if dt.timedelta() <= now - FCC_OPTICS_BASELINE <= dt.timedelta(hours=MAX_AGE_HOURS):
        verified = try_articles(dict(FCC_OPTICS_RECOVERY_SOURCES))
        if verified:
            return verified

    # Discovery only. A feed headline or timestamp is not source evidence.
    candidates: dict[str, str] = {}
    for query in ("Chinese optical transceiver import ban Reuters", "site:finance.yahoo.com Chinese optical transceiver FCC"):
        rss = "https://www.bing.com/news/search?" + urllib.parse.urlencode({
            "q": query, "format": "rss", "cc": "US", "setlang": "en-US",
        })
        try:
            entries = ET.fromstring(fetch_text(rss)).findall("./channel/item")
        except (OSError, ET.ParseError) as exc:
            print(f"trusted_policy_news=fcc_optics_followup_search_unavailable error={type(exc).__name__}")
            continue
        for entry in entries:
            title = clean_text(entry.findtext("title"))
            if not fcc_optics_followup_headline(title):
                continue
            try:
                url = fcc_optics_press_url(clean_text(entry.findtext("link")), from_feed=True)
            except ValueError:
                continue
            if url:
                candidates.setdefault(url, title)
    return try_articles(candidates)


def jetson_reported_stage(title: str, description: str) -> str:
    text = clean_text(f"{title} {description}").lower()
    if any(term in text for term in ("withdraw", "scrap", "abandon", "철회", "백지화")):
        return "reported-withdrawal"
    if any(term in text for term in ("reject", "rejected", "not pursue", "no plan to", "부인", "추진하지 않")):
        return "reported-denial"
    if any(term in text for term in ("final rule", "finalized", "finalizes", "최종 규칙", "최종 확정")):
        return "reported-final"
    if any(term in text for term in ("proposed rule", "formal proposal", "notice of proposed", "제안 규칙", "공식 제안")):
        return "reported-proposal"
    if any(term in text for term in ("draft rule", "drafting", "drafted", "초안 마련", "규칙 초안")):
        return "reported-draft"
    return "reported-review"


def verified_jetson_report(raw: str, now: dt.datetime) -> dict | None:
    detail = extract_article_detail(raw, "몸체는 中, 두뇌는 엔비디아")
    title = clean_text(detail.get("title"))
    abstract = clean_text(detail.get("abstract"))
    body = clean_text(detail.get("body"))
    evidence = f"{title} {abstract} {body}".lower()
    published = parse_pub_date(detail.get("published_kst"))
    if not detail.get("body_verified") or not published:
        return None
    if published.date() != JETSON_BASELINE_DATE:
        return None
    if not all((
        "jetson" in evidence,
        "엔비디아" in evidence or "nvidia" in evidence,
        "중국" in evidence or "china" in evidence or "中" in evidence,
        "수출 규제" in evidence or "수출통제" in evidence or "export control" in evidence,
        "로이터통신" in evidence or "reuters" in evidence,
    )):
        return None
    return {
        "title": title,
        "description": abstract,
        "link": JETSON_BASELINE_URL,
        "source": "에너지경제 (Reuters 보도 인용)",
        "published_kst": published.isoformat(timespec="seconds"),
        "priority": SOURCE_PRIORITY.get("reuters", 0),
        "body_verified": True,
        "official_direct_verified": False,
        "jetson_stage": "reported-review",
        "jetson_report_body_verified": True,
    }


def collect_jetson_official_documents(rule: StoryRule, now: dt.datetime) -> list[dict]:
    items: list[dict] = []
    seen_docs: set[str] = set()
    seen = load_seen().get("seen") or {}
    today = now.astimezone(KST).date()
    minimum_date = JETSON_BASELINE_DATE.isoformat()
    for api_url in JETSON_FR_QUERIES:
        try:
            payload = json.loads(fetch_text(api_url, timeout=9))
        except Exception as exc:
            print(f"trusted_policy_news=jetson_fr_search_unavailable error={type(exc).__name__}")
            continue
        for doc in (payload.get("results") or [])[:30]:
            number = str(doc.get("document_number") or "")
            published = str(doc.get("publication_date") or "")
            if not re.fullmatch(r"\d{4}-\d{5}", number) or number in seen_docs:
                continue
            seen_docs.add(number)
            if not published or published < minimum_date or published > today.isoformat():
                continue
            agencies = " ".join(
                str(agency.get("name") or "")
                for agency in (doc.get("agencies") or []) if isinstance(agency, dict)
            ).lower()
            if not any(term in agencies for term in ("industry and security", "department of commerce")):
                continue
            doc_type = str(doc.get("type") or "").lower()
            if doc_type not in {"proposed rule", "rule", "notice"}:
                continue
            link = str(doc.get("html_url") or "")
            if not link.startswith("https://www.federalregister.gov/documents/"):
                continue
            raw_text_url = str(doc.get("raw_text_url") or "")
            if not raw_text_url.startswith("https://www.federalregister.gov/"):
                try:
                    metadata = json.loads(fetch_text(
                        f"https://www.federalregister.gov/api/v1/documents/{number}.json", timeout=8
                    ))
                    raw_text_url = str(metadata.get("raw_text_url") or "")
                except Exception as exc:
                    print(f"trusted_policy_news=jetson_fr_detail_unavailable document={number} error={type(exc).__name__}")
                    continue
            if not raw_text_url.startswith("https://www.federalregister.gov/"):
                continue
            try:
                body = clean_text(fetch_text(raw_text_url, timeout=9))
            except Exception as exc:
                print(f"trusted_policy_news=jetson_fr_text_unavailable document={number} error={type(exc).__name__}")
                continue
            evidence = clean_text(" ".join((str(doc.get("title") or ""), str(doc.get("abstract") or ""), body))).lower()
            if not all((
                "jetson" in evidence,
                "nvidia" in evidence or "엔비디아" in evidence,
                "china" in evidence or "chinese" in evidence or "중국" in evidence or "prc" in evidence,
                any(term in evidence for term in ("export control", "export administration regulations", "export restriction", "수출 통제", "수출 규제")),
            )):
                continue
            effective = str(doc.get("effective_on") or "")
            if doc_type == "proposed rule":
                stage = "official-proposal"
            elif doc_type == "rule" and effective and effective <= today.isoformat():
                stage = "official-effective"
            elif doc_type == "rule":
                stage = "official-final"
            else:
                stage = "official-notice"
            item = {
                "title": clean_text(str(doc.get("title") or "")),
                "description": clean_text(str(doc.get("abstract") or "")),
                "link": link,
                "source": "U.S. BIS / Federal Register",
                "published_kst": dt.datetime.combine(
                    dt.date.fromisoformat(published), dt.time(12), tzinfo=KST
                ).isoformat(timespec="seconds"),
                "published_precision": "date",
                "priority": 0,
                "body_verified": True,
                "official_direct_verified": True,
                "official_api_verified": True,
                "jetson_stage": stage,
                "jetson_document_number": number,
                "jetson_document_type": doc_type,
                "jetson_publication_date": published,
                "jetson_effective_date": effective,
                "jetson_comment_deadline": str(doc.get("comments_close_on") or ""),
            }
            fp = story_event_fingerprint(rule, [item])
            if fp in seen:
                continue
            items.append(item)
            print(f"trusted_policy_news=jetson_official_document_verified document={number} stage={stage}")
    return items


def collect_jetson_policy_items(rule: StoryRule, now: dt.datetime) -> list[dict]:
    items: list[dict] = []
    baseline_fp = story_event_fingerprint(rule, [{"jetson_stage": "reported-review"}])
    seen = load_seen().get("seen") or {}
    age_days = (now.astimezone(KST).date() - JETSON_BASELINE_DATE).days
    if 0 <= age_days <= max_age_hours_for_rule(rule) // 24 and baseline_fp not in seen:
        try:
            item = verified_jetson_report(fetch_text(JETSON_BASELINE_URL, timeout=10), now)
        except Exception as exc:
            print(f"trusted_policy_news=jetson_baseline_unavailable error={type(exc).__name__}")
            item = None
        if item:
            items.append(item)
            print("trusted_policy_news=jetson_baseline_body_verified stage=reported-review")
        else:
            print("trusted_policy_news=jetson_baseline_rejected reason=body_identity_or_date")
    items.extend(collect_jetson_official_documents(rule, now))
    return items


def china_robot_context_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    if parsed.hostname in {"www.bing.com", "bing.com"} and parsed.path.lower() == "/news/apiclick.aspx":
        parsed = urllib.parse.urlsplit(urllib.parse.parse_qs(parsed.query).get("url", [""])[0])
    if parsed.scheme != "https" or parsed.netloc.lower() not in CONTEXT_PRESS_HOSTS or not parsed.path.startswith("/view/"):
        return ""
    return urllib.parse.urlunsplit(parsed._replace(fragment=""))


def collect_china_robot_tesla_context(rule: StoryRule, now: dt.datetime, official_raw: str | None = None) -> list[dict]:
    marker = {"china_robot_context_key": CHINA_ROBOT_CONTEXT, "body_verified": True,
              "official_direct_verified": True, "official_url": CHINA_ROBOT_URL}
    if story_event_fingerprint(rule, [marker]) in (load_seen().get("seen") or {}):
        return []
    announced = dt.datetime.combine(CHINA_ROBOT_ANNOUNCED, dt.time.min, tzinfo=KST)
    if not dt.timedelta() <= now - announced <= dt.timedelta(hours=max_age_hours_for_rule(rule)):
        return []
    try:
        raw = official_raw if official_raw is not None else fetch_text(CHINA_ROBOT_URL, timeout=10)
    except Exception as exc:
        print(f"trusted_policy_news=china_robot_context_official_unavailable error={type(exc).__name__}")
        return []
    if not china_robot_body_verified(raw):
        print("trusted_policy_news=china_robot_context_rejected reason=official_body_mismatch")
        return []

    candidates: dict[str, str] = {}
    rss = "https://www.bing.com/news/search?" + urllib.parse.urlencode({
        "q": "중국 로봇 수출 통제 테슬라 옵티머스", "format": "rss", "cc": "KR", "setlang": "ko",
    })
    try:
        for entry in ET.fromstring(fetch_text(rss, timeout=8)).findall("./channel/item"):
            url = china_robot_context_url(clean_text(entry.findtext("link")))
            title = clean_text(entry.findtext("title"))
            if url and title:
                candidates.setdefault(url, title)
    except Exception as exc:
        print(f"trusted_policy_news=china_robot_context_search_unavailable error={type(exc).__name__}")
    selected = list(candidates.items())[:5]
    if CONTEXT_RECOVERY_URL not in dict(selected):
        selected.append((CONTEXT_RECOVERY_URL, CONTEXT_RECOVERY_TITLE))
    for url, headline in selected:
        try:
            detail = extract_article_detail(fetch_text(url, timeout=10), headline, source_url=url)
        except Exception as exc:
            print(f"trusted_policy_news=china_robot_context_press_unavailable error={type(exc).__name__}")
            continue
        title = clean_text(detail.get("title"))
        body = clean_text(detail.get("body"))
        published = parse_pub_date(detail.get("published_kst"))
        if not (detail.get("body_verified") and detail.get("title_aligned") and published):
            continue
        if not dt.timedelta() <= now - published <= dt.timedelta(hours=max_age_hours_for_rule(rule)):
            continue
        if not tesla_context_evidence(title, body):
            continue
        print("trusted_policy_news=china_robot_context_body_verified topic=tesla_supply_chain")
        return [{**marker, "china_robot_scope_verified": china_robot_scope_verified(raw),
                 "title": title, "link": url, "source": "ZDNet Korea (Ars Technica 인용)",
                 "published_kst": published.isoformat(timespec="seconds"), "priority": 1}]
    print("trusted_policy_news=china_robot_context_not_verified")
    return []


def collect_china_supply_impacts(rule: StoryRule, now: dt.datetime) -> list[dict]:
    results = []
    seen = load_seen().get("seen") or {}
    for event, case in CHINA_SUPPLY_CASES.items():
        marker = {"china_supply_event": event, "body_verified": True,
                  "official_direct_verified": True, "official_url": case["official"]}
        if story_event_fingerprint(rule, [marker]) in seen:
            continue
        published_day = dt.date.fromisoformat(case.get("published_date", "2026-12-01"))
        age = now - dt.datetime.combine(published_day, dt.time.min, tzinfo=KST)
        if not dt.timedelta() <= age <= dt.timedelta(hours=max_age_hours_for_rule(rule) + 24):
            continue
        try:
            official = fetch_text(case["official"], timeout=10)
        except Exception as exc:
            print(f"trusted_policy_news=china_supply_official_unavailable event={event} error={type(exc).__name__}")
            record_policy_source_failure(lane="trusted_policy", source_name=f"China export-control official {event}",
                                         source_url=case["official"], error=type(exc).__name__, checked_at=now)
            continue
        if not (china_robot_body_verified(official) if event in {ROBOT_MARKET_EVENT, ROBOT_COST_EVENT} else japan_notice_verified(official)):
            print(f"trusted_policy_news=china_supply_official_mismatch event={event}")
            record_policy_source_failure(lane="trusted_policy", source_name=f"China export-control official {event}",
                                         source_url=case["official"], error="문서번호·본문·대상 조건 확인 불가",
                                         checked_at=now, failure_kind="source_content_mismatch")
            continue
        url = case["url"]
        try:
            detail = extract_article_detail(fetch_text(url, timeout=10), case["headline"], source_url=url)
        except Exception as exc:
            print(f"trusted_policy_news=china_supply_press_unavailable event={event} error={type(exc).__name__}")
            continue
        title = clean_text(detail.get("title"))
        body = clean_text(detail.get("body"))
        published = parse_pub_date(detail.get("published_kst"))
        if not (detail.get("body_verified") and detail.get("title_aligned") and published):
            continue
        if published.date() != published_day or not dt.timedelta() <= now - published <= dt.timedelta(hours=max_age_hours_for_rule(rule)):
            continue
        if not china_supply_report_verified(event, title, body):
            continue
        results.append({**marker, **({"china_robot_scope_verified": china_robot_scope_verified(official)}
                                   if event in {ROBOT_MARKET_EVENT, ROBOT_COST_EVENT} else {}),
                        "title": title, "link": url, "source": case["source"],
                        "published_kst": published.isoformat(timespec="seconds"), "priority": 1})
        print(f"trusted_policy_news=china_supply_body_verified event={event}")
    return results


def collect_rule_items(rule: StoryRule, now: dt.datetime) -> list[dict]:
    items: list[dict] = []
    seen_links: set[str] = set()
    if rule.key == supply_signals.RULE_KEY:
        seen = load_seen().get("seen") or {}

        def delivered(key):
            return semantic_fingerprint(key) in seen

        def check_failed(url, issue):
            record_policy_source_failure(
                lane="trusted_policy", source_name="공급망 정책 원문 대조",
                source_url=url, error=issue, checked_at=now,
            )

        return supply_signals.collect(now, fetch_text, delivered, failure=check_failed)
    if rule.key == CHINA_SUPPLY_RULE:
        return collect_china_supply_impacts(rule, now)
    if rule.key == CHINA_ROBOT_RULE:
        published = dt.datetime.combine(CHINA_ROBOT_ANNOUNCED, dt.time.min, tzinfo=KST)
        if not 0 <= (now - published).total_seconds() / 3600 <= max_age_hours_for_rule(rule):
            return []
        delivered_item = {"china_robot_event_key": CHINA_ROBOT_EVENT, "official_direct_verified": True, "link": CHINA_ROBOT_URL}
        delivered = story_event_fingerprint(rule, [delivered_item]) in (load_seen().get("seen") or {})
        context_marker = {"china_robot_context_key": CHINA_ROBOT_CONTEXT, "body_verified": True,
                          "official_direct_verified": True, "official_url": CHINA_ROBOT_URL}
        context_delivered = story_event_fingerprint(rule, [context_marker]) in (load_seen().get("seen") or {})
        if delivered and context_delivered:
            return []
        try:
            raw = fetch_text(CHINA_ROBOT_URL, timeout=10)
        except Exception as exc:
            record_policy_source_failure(
                lane="trusted_policy", source_name="China MOFCOM legged robot notice 63",
                source_url=CHINA_ROBOT_URL, error=f"원문 조회 실패: {type(exc).__name__}", checked_at=now,
            )
            return []
        if not china_robot_body_verified(raw):
            record_policy_source_failure(
                lane="trusted_policy", source_name="China MOFCOM legged robot notice 63",
                source_url=CHINA_ROBOT_URL, error="문서번호·통제 범위·시행일 또는 세부 조건 원문 검증 실패",
                checked_at=now, failure_kind="source_content_mismatch",
            )
            return []
        if not delivered:
            items.append({
                "title": rule.title, "description": clean_text(raw)[:45000],
                "link": CHINA_ROBOT_URL, "source": "중국 상무부·해관총서",
                "published_kst": published.isoformat(timespec="seconds"),
                "published_precision": "date", "priority": 0,
                "official_direct_verified": True, "china_robot_event_key": CHINA_ROBOT_EVENT,
                "china_robot_scope_verified": china_robot_scope_verified(raw),
            })
        if not context_delivered:
            items.extend(collect_china_robot_tesla_context(rule, now, raw))
        return items
    if rule.key == JETSON_EXPORT_RULE:
        items.extend(collect_jetson_policy_items(rule, now))
        seen_links.update(str(item["link"]) for item in items)
    if rule.key == FCC_OPTICS_RULE:
        items.extend(collect_fcc_optics_followup(rule, now))
        seen_links.update(item["link"] for item in items)

    if rule.key == NDAA_KEY:
        items = collect_ndaa_items(now, fetch_text)
        for item in items:
            item["published_precision"] = "date"
        for failure in ndaa_source_failures():
            record_policy_source_failure(
                lane="trusted_policy", source_name=failure["source"],
                source_url=failure["url"], error=failure["error"], checked_at=now,
            )
        return items

    if rule.key == BIS_GPU_REMOTE_KEY:
        # Public-inspection records do not appear in the published-documents
        # API. Read that distinct official stage and full text before RSS.
        current_bis_items = collect_current_bis_items(now, fetch_text)
        items.extend(current_bis_items)
        seen_links.update(str(item["link"]) for item in current_bis_items)
        for failure in bis_current_source_failures():
            record_policy_source_failure(
                lane="trusted_policy", source_name=failure["source"],
                source_url=failure["url"], error=failure["error"], checked_at=now,
                failure_kind=failure.get("failure_kind", "source_unavailable"),
            )
        # Restore the November 11 reporting stage once, but only if its actual
        # publisher identity can be established. Never consume seen on failure.
        press_stage = "press-negotiation-2026-11-11"
        press_fp = story_event_fingerprint(rule, [{"bis_gpu_remote_stage": press_stage}])
        in_window = 0 <= (now - BIS_GPU_REMOTE_BASELINE_KST).total_seconds() / 3600 <= max_age_hours_for_rule(rule)
        if in_window and not current_bis_items and press_fp not in (load_seen().get("seen") or {}):
            for press_url, press_label in BIS_GPU_REMOTE_PRESS_SOURCES:
                try:
                    press_raw = fetch_text(press_url, timeout=8)
                except Exception as exc:
                    print(f"trusted_policy_news=bis_gpu_remote_press_unavailable source={press_label!r} error={type(exc).__name__}")
                    continue
                is_secondary = "Investing.com" in press_label
                verified_press = (
                    bis_gpu_remote_reprint_identity(press_raw) if is_secondary
                    else bis_gpu_remote_press_identity(press_raw)
                )
                if not verified_press:
                    continue
                items.append({
                    "title": "Commerce Department Finalizing Long-Awaited AI Remote Access Rule",
                    "description": ("The Information's November 11 report confirmed from the reprint; remote access via overseas AI data centers is in negotiations, not a final rule." if is_secondary else "Publisher headline and date verified; The Information reports negotiations on China remote access via overseas AI data centers. Legal rule not yet confirmed."),
                    "link": BIS_GPU_REMOTE_PRESS_SOURCES[0][0],
                    "source": press_label,
                    "published_kst": BIS_GPU_REMOTE_BASELINE_KST.isoformat(timespec="seconds"),
                    "priority": 1,
                    "official_direct_verified": False,
                    "bis_gpu_remote_stage": press_stage,
                })
                seen_links.add(BIS_GPU_REMOTE_PRESS_SOURCES[0][0])
                print("trusted_policy_news=bis_gpu_remote_press_verified stage=reported not_final=true")
                break

        # Independently confirm future legal stages from NEW Federal Register
        # documents. A headline, old 2025 diffusion rule, or press repeat is
        # insufficient for an official confirmation.
        known_docs: set[str] = {str(item["bis_rule_document"]) for item in current_bis_items}
        official_searches = (
            [("remote", query) for query in BIS_GPU_REMOTE_FR_QUERIES]
            + list(BIS_GPU_REMOTE_FOLLOWUP_FR_QUERIES)
        )
        for source_kind, api_url in official_searches:
            try:
                payload = json.loads(fetch_text(api_url, timeout=9))
            except Exception as exc:
                print(f"trusted_policy_news=bis_gpu_remote_fr_unavailable error={type(exc).__name__}")
                continue
            for doc in (payload.get("results") or [])[:20]:
                doc_number = str(doc.get("document_number") or "")
                if not doc_number or doc_number in known_docs:
                    continue
                known_docs.add(doc_number)
                doc_date = str(doc.get("publication_date") or "")
                if not doc_date or doc_date < "2026-11-11" or doc_date > now.astimezone(ZoneInfo("America/New_York")).date().isoformat():
                    continue
                agency_names = " ".join(str(a.get("name") or "") for a in (doc.get("agencies") or []) if isinstance(a, dict)).lower()
                if not any(x in agency_names for x in ("industry and security", "commerce")):
                    continue
                doc_type = str(doc.get("type") or "").lower()
                if doc_type not in {"rule", "proposed rule"}:
                    continue
                meta = f"{doc.get('title') or ''} {doc.get('abstract') or ''} {agency_names}"
                meta_low = meta.lower()
                if source_kind == "remote":
                    candidate = bis_gpu_remote_official_candidate(meta)
                elif source_kind == "diffusion":
                    candidate = (
                        "diffusion" in meta_low
                        and any(word in meta_low for word in ("rescind", "rescission", "repeal", "withdraw", "revok"))
                    )
                else:
                    # The Federal Register search term is Megaspeed, but titles
                    # may simply say "Additions to the Entity List".
                    candidate = ("megaspeed" in meta_low or "entity list" in meta_low)
                if not candidate:
                    continue
                official_link = str(doc.get("html_url") or "")
                text_url = str(doc.get("raw_text_url") or "")
                if not official_link.startswith("https://www.federalregister.gov/") or "/public-inspection/" in official_link:
                    continue
                if not text_url:
                    try:
                        detail = json.loads(fetch_text(
                            f"https://www.federalregister.gov/api/v1/documents/{doc_number}.json", timeout=8
                        ))
                        text_url = str(detail.get("raw_text_url") or "")
                    except Exception as exc:
                        print(f"trusted_policy_news=bis_gpu_remote_fr_detail_unavailable document={doc_number} error={type(exc).__name__}")
                        continue
                if not text_url.startswith(("https://www.federalregister.gov/", "https://www.govinfo.gov/")):
                    continue
                if source_kind == "remote":
                    stage = bis_gpu_remote_news_stage(str(doc.get("title") or ""), official=True, document=doc_number)
                    if doc_type == "proposed rule":
                        stage = f"official-proposal-{doc_number}"
                    elif doc_type == "rule" and not any(
                        marker in stage for marker in ("-exception-", "-withdrawal-", "-effective-", "-enforcement-")
                    ):
                        stage = f"official-final-{doc_number}"
                elif source_kind == "diffusion":
                    stage = f"official-diffusion-rescission-{'final' if doc_type == 'rule' else 'proposal'}-{doc_number}"
                else:
                    # An Entity List proposal and final listing are separate.
                    stage = f"official-megaspeed-entity-list-{'final' if doc_type == 'rule' else 'proposal'}-{doc_number}"
                doc_fp = story_event_fingerprint(rule, [{"bis_gpu_remote_stage": stage}])
                if doc_fp in (load_seen().get("seen") or {}):
                    continue
                try:
                    doc_body = fetch_text(text_url, timeout=9)
                except Exception as exc:
                    print(f"trusted_policy_news=bis_gpu_remote_fr_text_unavailable document={doc_number} error={type(exc).__name__}")
                    continue
                body_ok = (
                    bis_gpu_remote_official_identity(doc_body) if source_kind == "remote"
                    else bis_gpu_remote_diffusion_rescission_body_verified(doc_body) if source_kind == "diffusion"
                    else bis_gpu_remote_megaspeed_entity_list_body_verified(doc_body)
                )
                if not body_ok:
                    print(f"trusted_policy_news=bis_gpu_remote_fr_rejected document={doc_number} kind={source_kind} reason=body_scope_mismatch")
                    continue
                items.append({
                    "title": str(doc.get("title") or rule.title),
                    "description": clean_text(doc_body)[:50000],
                    "link": official_link,
                    "source": "미 연방관보·BIS",
                    "published_kst": dt.datetime.fromisoformat(doc_date).replace(tzinfo=KST).isoformat(timespec="seconds"),
                    "published_precision": "date",
                    "priority": 0,
                    "official_api_verified": True,
                    "bis_gpu_remote_stage": stage,
                })
                seen_links.add(official_link)
                print(f"trusted_policy_news=bis_gpu_remote_official_verified document={doc_number} stage={stage}")

    # The October 29 FCC decision must not depend on a news-feed index that
    # can truncate one particular FCC release. Check the exact FCC source first,
    # then a copy of its original release and an independent industry report.
    # Never treat the October 8 vote preview as final adoption.
    if rule.key == "us_fcc_800mhz_uas_cellular_authorization":
        published = dt.datetime(2026, 10, 29, tzinfo=KST)
        adopted_receipt = story_event_fingerprint(rule, [{"fcc_800_uas_stage": "adopted"}])
        already_delivered = adopted_receipt in (load_seen().get("seen") or {})
        # Do not re-fetch the historical baseline every 15 minutes after a
        # successful receipt; RSS continues watching future legal stages.
        if not already_delivered and (now - published).total_seconds() / 3600 <= max_age_hours_for_rule(rule):
            for url, source_label, is_official in FCC_800_UAS_RELEASE_SOURCES:
                try:
                    raw = fetch_text(url, timeout=12)
                except Exception as exc:
                    print(
                        f"trusted_policy_news=fcc_800_uas_source_failed "
                        f"source={source_label!r} error={type(exc).__name__}: {exc}"
                    )
                    continue
                text_body = clean_text(raw)
                if not fcc_800_uas_adoption_body_verified(raw):
                    print(f"trusted_policy_news=fcc_800_uas_source_rejected source={source_label!r} reason=adoption_identity_mismatch")
                    continue
                items.append({
                    "title": "FCC Opens More Cellular Spectrum for Drones",
                    "description": text_body[:50000],
                    "link": url,
                    "source": source_label,
                    "published_kst": published.isoformat(timespec="seconds"),
                    "published_precision": "date",
                    "priority": 0 if is_official else 1 if "Light Reading" in source_label else 2,
                    "official_direct_verified": is_official,
                    "fcc_800_uas_stage": "adopted",
                })
                seen_links.add(url)
                print(
                    f"trusted_policy_news=fcc_800_uas_adoption_verified "
                    f"source={source_label!r} direct_official={str(is_official).lower()}"
                )
                # Only one independent fallback is needed when the FCC site is blocked.
                break

    # Agreement by governments (October 9) versus media-reported quota size
    # (October 12) and a legally effective EU import safeguard are distinct.
    if rule.key == "eu_china_hybrid_vehicle_safeguard":
        baseline = dt.datetime(2026, 10, 12, tzinfo=KST)
        if (now - baseline).total_seconds() / 3600 <= max_age_hours_for_rule(rule):
            for url, markers in EU_HYBRID_OFFICIAL:
                try:
                    raw = fetch_text(url, timeout=12)
                except Exception as exc:
                    print(f"trusted_policy_news=eu_hybrid_official_failed error={type(exc).__name__}: {exc}")
                    continue
                normalized = re.sub(r"\s+", "", clean_text(raw)).lower()
                if not all(re.sub(r"\s+", "", marker).lower() in normalized for marker in markers):
                    print("trusted_policy_news=eu_hybrid_official_rejected reason=case_marker_mismatch")
                    continue
                if not has_required_terms(f"{rule.title} {clean_text(raw)}", rule):
                    print("trusted_policy_news=eu_hybrid_official_rejected reason=rule_terms_mismatch")
                    continue
                official_is_eu = "audiovisual.ec.europa.eu" in url
                primary_date = dt.datetime(2026, 10, 9, tzinfo=KST) if official_is_eu else baseline
                items.append({
                    "title": rule.title,
                    "description": clean_text(raw)[:50000],
                    "link": url,
                    "source": "EU 집행위원회" if official_is_eu else "중국 상무부",
                    "published_kst": primary_date.isoformat(timespec="seconds"),
                    "published_precision": "date",
                    "priority": 0,
                    "official_direct_verified": True,
                    "eu_hybrid_stage": "government-understanding",
                })
                seen_links.add(url)
                print("trusted_policy_news=eu_hybrid_official_verified scope=agreement_only")
                break

    # Bloomberg's dated report is verified as press, not as a Commission
    # safeguard regulation. A Reuters article supplies an independent stage.
    if rule.key == "eu_china_sector_import_safeguards":
        for url, published_day, source_label, markers, stage in EU_SECTOR_PRESS_CASES:
            published = dt.datetime.fromisoformat(published_day).replace(tzinfo=KST)
            if (now - published).total_seconds() / 3600 > max_age_hours_for_rule(rule):
                continue
            try:
                raw = fetch_text(url, timeout=12)
            except Exception as exc:
                print(f"trusted_policy_news=eu_sector_press_failed stage={stage} error={type(exc).__name__}: {exc}")
                continue
            body = clean_text(raw)
            low = body.lower()
            if not all(marker.lower() in low for marker in markers):
                print(f"trusted_policy_news=eu_sector_press_rejected stage={stage} reason=article_identity_mismatch")
                continue
            if not has_required_terms(f"{rule.title} {body}", rule):
                print(f"trusted_policy_news=eu_sector_press_rejected stage={stage} reason=rule_terms_mismatch")
                continue
            items.append({
                "title": ("EU plans more Chinese import curbs on chemicals, furniture and machinery"
                          if stage == "furniture-reported"
                          else "EU ministers discuss further safeguards for chemicals and machinery"),
                "description": body[:50000],
                "link": url,
                "source": source_label,
                "published_kst": published.isoformat(timespec="seconds"),
                "published_precision": "date",
                "priority": 0 if stage == "furniture-reported" else 1,
                "eu_sector_stage": stage,
                "official_direct_verified": False,
            })
            seen_links.add(url)
            print(f"trusted_policy_news=eu_sector_press_verified stage={stage} status=report_only")

    # Exact first-party notices are identified by all three: document number,
    # subject-specific technical codes, and its published effective date.
    # The separate Ministry-hosted mirror is NOT an independent policy event.
    if rule.key in MOFCOM_2026_POLICY_NOTICES:
        spec = MOFCOM_2026_POLICY_NOTICES[rule.key]
        published = dt.datetime(2026, 10, 19, 16, tzinfo=KST)
        if (now - published).total_seconds() / 3600 > max_age_hours_for_rule(rule):
            return []
        for official_url in spec["urls"]:
            try:
                raw = fetch_text(official_url, timeout=10)
            except Exception as exc:
                print(f"trusted_policy_news=mofcom_direct_failed rule={rule.key} error={type(exc).__name__}: {exc}")
                continue
            if not mofcom_notice_body_verified(raw, rule.key):
                print(f"trusted_policy_news=mofcom_direct_rejected rule={rule.key} reason=not_full_matching_official_notice")
                continue
            body = clean_text(raw)
            if not has_required_terms(body, rule):
                print(f"trusted_policy_news=mofcom_direct_rejected rule={rule.key} reason=required_terms_missing")
                continue
            item = {
                "title": rule.title,
                "description": body[:45000],
                "link": official_url,
                "source": spec["source"],
                "published_kst": published.isoformat(timespec="seconds"),
                "published_precision": "date",
                "priority": 0,
                "official_direct_verified": True,
                "mofcom_notice_key": rule.key,
                "mofcom_stage": mofcom_notice_stage(now),
            }
            print(f"trusted_policy_news=mofcom_direct_verified rule={rule.key} notice={spec['number']} stage={item['mofcom_stage']}")
            return [item]
        return []

    if rule.key == MOFCOM_TECH_48["key"]:
        published = dt.datetime(2026, 10, 16, 16, tzinfo=KST)
        if (now - published).total_seconds() / 3600 <= max_age_hours_for_rule(rule):
            for url in MOFCOM_TECH_48["urls"]:
                try:
                    raw = fetch_text(url, timeout=12)
                except Exception as exc:
                    print(f"trusted_policy_news=mofcom_tech_48_primary_failed error={type(exc).__name__}: {exc}")
                    continue
                if not mofcom_tech_48_body_verified(raw):
                    print("trusted_policy_news=mofcom_tech_48_primary_rejected reason=document_or_scope_mismatch")
                    continue
                body = clean_text(raw)
                if not has_required_terms(f"{rule.title} {body}", rule):
                    continue
                print("trusted_policy_news=mofcom_tech_48_primary_verified notice=48")
                items.append({
                    "title": rule.title,
                    "description": body[:45000],
                    "link": url,
                    "source": MOFCOM_TECH_48["source"],
                    "published_kst": published.isoformat(timespec="seconds"),
                    "published_precision": "date",
                    "priority": 0,
                    "official_direct_verified": True,
                    "mofcom_tech_48_stage": "draft-with-registration-active",
                })
                seen_links.add(url)
                break
        # Keep trusted-publication fallbacks reachable if the Ministry blocks
        # the runner. A news item never inherits the official-verification flag.

    # Exact new FCC enforcement/waiver cases are authenticated against the
    # official document body and event date; do not invent a model or contract.
    fcc_case = FCC_VERIFIED_CASES.get(rule.key)
    if fcc_case:
        try:
            raw = fetch_text(fcc_case["url"], timeout=12)
            body = clean_text(raw)
            low = body.lower()
            expected_date = fcc_case["date"].lower()
            verified = (
                expected_date in low
                and all(marker in low for marker in fcc_case["markers"])
                and has_required_terms(f"{rule.title} Federal Communications Commission {body}", rule)
            )
            if verified:
                published = dt.datetime.strptime(fcc_case["date"], "%B %d, %Y").replace(tzinfo=KST)
                if (now - published).total_seconds() / 3600 <= max_age_hours_for_rule(rule):
                    items.append({
                        "title": rule.title,
                        "description": body[:50000],
                        "link": fcc_case["url"],
                        "source": "Federal Communications Commission",
                        "published_kst": published.isoformat(timespec="seconds"),
                        "published_precision": "date",
                        "priority": 0,
                        "official_direct_verified": True,
                    })
                    seen_links.add(fcc_case["url"])
                    print(f"trusted_policy_news=fcc_case_verified key={rule.key}")
            else:
                print(f"trusted_policy_news=fcc_case_rejected key={rule.key} reason=source_identity_mismatch")
        except Exception as exc:
            print(f"trusted_policy_news=fcc_case_failed key={rule.key} error={type(exc).__name__}: {exc}")

    # Some FCC Commission items are available first as official plain-text
    # attachments. Read those exact documents before falling back to news RSS.
    for fetch_url, canonical_url, document_number, source_label in OFFICIAL_TEXT_STORIES.get(rule.key, ()):
        try:
            raw = fetch_text(fetch_url, timeout=12)
        except Exception as exc:
            print(f"trusted_policy_news=official_text_failed key={rule.key} error={type(exc).__name__}: {exc}")
            continue
        raw_plain = clean_text(raw)
        normalized_doc = re.sub(r"[^a-z0-9]", "", document_number.lower())
        normalized_raw = re.sub(r"[^a-z0-9]", "", raw_plain.lower())
        released_match = re.search(
            r"\bReleased:\s*(January|February|March|April|May|June|July|August|September|October|November|December)\s+"
            r"(\d{1,2}),\s+(20\d{2})\b",
            raw_plain,
            flags=re.I,
        )
        published = None
        if released_match:
            try:
                published = dt.datetime.strptime(
                    released_match.group(0).split(":", 1)[1].strip(),
                    "%B %d, %Y",
                ).replace(tzinfo=KST)
            except ValueError:
                published = None
        title = rule.title
        haystack = f"{title} {source_label} {document_number} {raw_plain}"
        if (
            normalized_doc not in normalized_raw
            or not published
            or (now - published).total_seconds() / 3600 > max_age_hours_for_rule(rule)
            or not has_required_terms(haystack, rule)
        ):
            print(
                f"trusted_policy_news=official_text_rejected key={rule.key} "
                f"document={document_number!r} published={published!r}"
            )
            continue
        seen_links.add(canonical_url)
        items.append({
            "title": title,
            "description": raw_plain[:50000],
            "link": canonical_url,
            "source": source_label,
            "published_kst": published.isoformat(timespec="seconds"),
            "published_precision": "date",
            "priority": 0,
        })
        print(
            f"trusted_policy_news=official_text_verified key={rule.key} "
            f"document={document_number!r}"
        )

    # Federal Register JSON metadata is used for official notices whose HTML
    # layout is not reliably parsed by the generic article-body extractor.
    for fetch_url, document_number, source_label in OFFICIAL_API_STORIES.get(rule.key, ()):
        try:
            payload = json.loads(fetch_text(fetch_url))
        except Exception as exc:
            print(f"trusted_policy_news=official_api_failed key={rule.key} error={type(exc).__name__}: {exc}")
            continue
        rows = payload.get("results") if isinstance(payload, dict) else None
        if rows is None and isinstance(payload, dict):
            rows = [payload]
        matched_row = next(
            (
                row for row in (rows or [])
                if str(row.get("document_number") or "") == document_number
            ),
            None,
        )
        if not matched_row:
            print(f"trusted_policy_news=official_api_missing key={rule.key} document={document_number}")
            continue
        title = clean_text(str(matched_row.get("title") or ""))
        description = clean_text(str(matched_row.get("abstract") or matched_row.get("excerpt") or ""))
        link = clean_text(str(matched_row.get("html_url") or matched_row.get("pdf_url") or fetch_url))
        published = parse_pub_date(str(matched_row.get("publication_date") or ""))
        octg_facts = None
        if document_number == KOREA_OCTG_AD_REVIEW_DOC:
            full_text_url = str(matched_row.get("raw_text_url") or "")
            if not full_text_url.startswith("https://www.federalregister.gov/documents/full_text/"):
                print("trusted_policy_news=octg_fr_rejected reason=missing_official_full_text")
                continue
            try:
                full_text = fetch_text(full_text_url, timeout=15)
            except Exception as exc:
                print(f"trusted_policy_news=octg_fr_full_text_failed error={type(exc).__name__}: {exc}")
                continue
            octg_facts = korea_octg_ad_review_facts(
                title, full_text, document_number, link,
            )
            if not octg_facts:
                print("trusted_policy_news=octg_fr_rejected reason=title_or_material_facts_mismatch")
                continue
            description = clean_text(full_text)[:50000]
        if (
            rule.key == "us_treasury_coins_biotechnology_outbound_nprm"
            and published is not None
            and published.date() > now.date()
        ):
            print("trusted_policy_news=coins_fr_deferred reason=future_register_publication_date")
            continue
        if rule.key == "us_treasury_coins_biotechnology_outbound_nprm":
            full_text_url = str(matched_row.get("raw_text_url") or matched_row.get("html_url") or "")
            if not full_text_url.startswith("https://www.federalregister.gov/"):
                print("trusted_policy_news=coins_fr_rejected reason=missing_official_full_text")
                continue
            try:
                description = clean_text(fetch_text(full_text_url, timeout=15))[:50000]
            except Exception as exc:
                print(f"trusted_policy_news=coins_fr_full_text_failed error={type(exc).__name__}: {exc}")
                continue
            lower = description.lower()
            required = ("outbound investment", "comprehensive outbound investment national security", "biotechnology", "proposed rule")
            if not all(marker in lower for marker in required):
                print("trusted_policy_news=coins_fr_rejected reason=identity_or_biotech_scope_mismatch")
                continue
        haystack = f"{title} {source_label} {description}"
        if (
            not title
            or not published
            or (now - published).total_seconds() / 3600 > max_age_hours_for_rule(rule)
            or not has_required_terms(haystack, rule)
        ):
            print(
                f"trusted_policy_news=official_api_rejected key={rule.key} "
                f"title={title!r} published={published!r}"
            )
            continue
        seen_links.add(link)
        item = {
            "title": title,
            "description": description,
            "link": link,
            "source": source_label,
            "published_kst": published.isoformat(timespec="seconds"),
            "priority": 0,
            "official_api_verified": True,
        }
        if octg_facts:
            item.update({
                "federal_register_document_number": document_number,
                "official_full_text_verified": True,
                "korea_octg_ad_review_facts": octg_facts,
            })
        items.append(item)
        print(f"trusted_policy_news=official_api_verified key={rule.key} document={document_number} title={title!r}")

    # Official first-party pages are fetched directly so a material policy step
    # cannot be missed just because a wire headline uses different agency words.
    for fetch_url, expected_title, source_label in OFFICIAL_DIRECT_STORIES.get(rule.key, ()):
        try:
            raw = fetch_text(fetch_url)
            detail = extract_article_detail(raw, expected_title)
        except Exception as exc:
            print(f"trusted_policy_news=official_direct_failed key={rule.key} error={type(exc).__name__}: {exc}")
            continue
        title = clean_text(detail.get("title"))
        description = clean_text(f"{detail.get('abstract') or ''} {detail.get('body') or ''}")
        published = parse_pub_date(detail.get("published_kst"))
        verified = bool(detail.get("body_verified"))

        # Some Senate press-release pages do not expose article metadata in the
        # generic parser even though the full first-party page is available.
        # Fall back only when the exact expected title and the rule's required
        # terms are present in the fetched official HTML.
        if not verified:
            raw_plain = clean_text(raw)
            expected_plain = clean_text(expected_title)
            if expected_plain and expected_plain.lower() in raw_plain.lower():
                title = expected_plain
                description = raw_plain[:50000]
                date_match = re.search(
                    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+"
                    r"(\d{1,2}),\s+(20\d{2})\b",
                    raw_plain,
                    flags=re.I,
                )
                if date_match:
                    try:
                        published = dt.datetime.strptime(date_match.group(0), "%B %d, %Y").replace(tzinfo=KST)
                    except ValueError:
                        published = None
                verified = True

            elif (
                rule.key == "us_fcc_upper_c_band_auction115"
                and "auction 115" in raw_plain.lower()
                and "upper c-band" in raw_plain.lower()
                and "april 27, 2027" in raw_plain.lower()
                and ("3.98" in raw_plain or "3980" in raw_plain)
            ):
                title = expected_plain
                description = raw_plain[:50000]
                published = dt.datetime(2026, 8, 3, tzinfo=KST)
                verified = True

        if (
            rule.key == "us_treasury_outbound_ai_robotics_enforcement"
            and verified and not published
        ):
            # Treasury press releases sometimes expose the verified article
            # body without an ISO publication-time meta tag. Read the printed
            # release date rather than dropping the first enforcement action.
            primary_text = clean_text(raw)
            release_date = re.search(
                r"\bOctober\s+7,\s+2026\b", primary_text, re.I
            )
            if (
                release_date
                and clean_text(expected_title).lower() in primary_text.lower()
                and all(marker in primary_text.lower() for marker in ("amidi", "noematrix"))
            ):
                published = dt.datetime(2026, 10, 7, tzinfo=KST)

        # Never accept a redirect, challenge page, unrelated press release, or
        # search snippet as the verified first OISP enforcement case.
        if rule.key == "us_treasury_outbound_ai_robotics_enforcement":
            original_case = clean_text(raw).lower()
            required_case_facts = (
                "treasury announces enforcement penalty for violation of outbound program",
                "october 7, 2026", "amidi", "noematrix", "92,478",
                "200,000", "outbound investment security program",
            )
            if not all(marker in original_case for marker in required_case_facts):
                print(f"trusted_policy_news=official_direct_rejected key={rule.key} reason=case_fact_mismatch")
                continue
            # OISP_SOURCE_BODY_FROM_VERIFIED_ORIGINAL: the generic article
            # extractor can return only an abstract despite a valid full
            # Treasury bulletin. Use the fully verified original case.
            if verified:
                title = expected_title
                description = clean_text(raw)[:50000]

        # Do not accept a truncated abstract, challenge page or a different
        # policy release as confirmation of these exact first-party events.
        if rule.key in {
            "us_dhs_deepseek_federal_civilian_exclusion",
            "us_treasury_coins_biotechnology_outbound_nprm",
        }:
            body_text = clean_text(raw).lower()
            if rule.key == "us_dhs_deepseek_federal_civilian_exclusion":
                evidence = ("2026-21447", "dhs-2026-0628", "deepseek",
                            "federal civilian", "homeland security", "removal")
                baseline_date = dt.datetime(2026, 10, 20, tzinfo=KST)
            else:
                evidence = ("treasury issues proposed rule to implement comprehensive outbound investment",
                            "october 22, 2026", "biotechnology", "coins act")
                baseline_date = dt.datetime(2026, 10, 22, tzinfo=KST)
            if not all(marker in body_text for marker in evidence):
                print(f"trusted_policy_news=official_direct_rejected key={rule.key} reason=source_identity_mismatch")
                continue
            title = expected_title
            description = clean_text(raw)[:50000]
            published = published or baseline_date
            verified = True

        haystack = f"{title} {source_label} {description}"
        if (
            not verified
            or not published
            or (now - published).total_seconds() / 3600 > max_age_hours_for_rule(rule)
            or not has_required_terms(haystack, rule)
        ):
            print(
                f"trusted_policy_news=official_direct_rejected key={rule.key} "
                f"verified={verified!r} published={published!r}"
            )
            continue
        seen_links.add(fetch_url)
        items.append({
            "title": title,
            "description": description,
            "link": fetch_url,
            "source": source_label,
            "published_kst": published.isoformat(timespec="seconds"),
            "priority": 0,
            "official_direct_verified": bool(verified),
        })
        print(f"trusted_policy_news=official_direct_verified key={rule.key} title={title!r}")
    # Direct analyst/reporting pages are tracked separately from first-party FCC
    # material.  They may trigger a research-stage alert, but never upgrade the
    # event to "공식 확인" unless a genuine FCC/Federal Register source is present.
    for fetch_url, canonical_url, expected_title, source_label, fallback_published in ANALYST_DIRECT_STORIES.get(rule.key, ()):
        try:
            raw = fetch_text(fetch_url, timeout=12)
            detail = extract_article_detail(raw, expected_title)
        except Exception as exc:
            print(f"trusted_policy_news=analyst_direct_failed key={rule.key} source={source_label!r} error={type(exc).__name__}: {exc}")
            continue
        title = clean_text(detail.get("title")) or expected_title
        description = clean_text(f"{detail.get('abstract') or ''} {detail.get('body') or ''}")
        published = parse_pub_date(detail.get("published_kst")) or parse_pub_date(fallback_published)
        verified = bool(detail.get("body_verified"))
        raw_plain = clean_text(raw)
        # Source-specific fallback: UDN pages can vary their article container.
        # Require the report identity plus all distinctive policy terms before
        # treating the direct page as body-verified.
        if (
            not verified
            and "money.udn.com" in fetch_url
            and ("Morgan Stanley" in raw_plain or "摩根士丹利" in raw_plain or "大摩" in raw_plain)
            and "FCC" in raw_plain
            and "3.2T" in raw_plain
            and ("65%" in raw_plain or "65％" in raw_plain)
        ):
            description = raw_plain[:50000]
            verified = True
        haystack = f"{title} {source_label} {description}"
        if (
            not verified
            or not published
            or (now - published).total_seconds() / 3600 > max_age_hours_for_rule(rule)
            or not has_required_terms(haystack, rule)
        ):
            print(
                f"trusted_policy_news=analyst_direct_rejected key={rule.key} source={source_label!r} "
                f"verified={verified!r} published={published!r}"
            )
            continue
        seen_links.add(canonical_url)
        items.append({
            "title": title,
            "description": description,
            "link": canonical_url,
            "source": source_label,
            "published_kst": published.isoformat(timespec="seconds"),
            "priority": 8,
        })
        print(
            f"trusted_policy_news=analyst_direct_verified key={rule.key} source={source_label!r} "
            f"title={title!r}"
        )

    for fetch_url, canonical_url in DIRECT_STORY_URLS.get(rule.key, ()):
        try:
            raw = fetch_text(fetch_url)
            expected_title = (
                "EXCLUSIVE-Trump administration drafting ban on Chinese data center devices, sources say"
                if rule.key == "us_fcc_chinese_optical_transceiver_ban"
                else "US Treasury proposes a rule to crack down on high-tech investments in China, other adversaries"
                if rule.key == "us_treasury_coins_biotechnology_outbound_nprm" and "apnews.com" in fetch_url
                else rule.title
            )
            detail = extract_article_detail(raw, expected_title)
        except Exception as exc:
            print(f"trusted_policy_news=direct_failed key={rule.key} error={type(exc).__name__}: {exc}")
            continue
        title = clean_text(detail.get("title"))
        description = clean_text(f"{detail.get('abstract') or ''} {detail.get('body') or ''}")
        published = parse_pub_date(detail.get("published_kst"))
        source_label = (
            "Associated Press" if "apnews.com" in fetch_url
            else "Reuters" if "reuters.com" in fetch_url
            else "Devdiscourse (Reuters 보도 인용)"
        )
        haystack = f"{title} {source_label} {description}"
        if is_space_pv_pia_base_rehash_text(haystack):
            print(f"trusted_policy_news=historical_space_pv_rehash key={rule.key} title={title!r}")
            continue
        if is_polysilicon_11052_pra_notice_text(title, canonical_url):
            print(f"trusted_policy_news=administrative_omb_polysilicon_notice_suppressed key={rule.key}")
            continue
        if is_polysilicon_11052_base_rehash_text(haystack):
            print(f"trusted_policy_news=historical_polysilicon_rehash key={rule.key} title={title!r}")
            continue
        if (
            not detail.get("body_verified")
            or not published
            or (now - published).total_seconds() / 3600 > max_age_hours_for_rule(rule)
            or not has_required_terms(haystack, rule)
        ):
            print(f"trusted_policy_news=direct_rejected key={rule.key} verified={detail.get('body_verified')!r}")
            continue
        seen_links.add(canonical_url)
        items.append({
            "title": title,
            "description": description,
            "link": canonical_url,
            "source": source_label,
            "published_kst": published.isoformat(timespec="seconds"),
            "priority": SOURCE_PRIORITY.get("reuters", 0),
        })
        print(f"trusted_policy_news=direct_verified key={rule.key} title={title!r}")
    for query in rule.google_queries:
        try:
            raw = fetch_text(google_news_rss_url(query))
        except Exception as exc:
            print(f"trusted_policy_news=query_failed key={rule.key} error={type(exc).__name__}: {exc}")
            continue
        try:
            root = ET.fromstring(raw)
        except ET.ParseError as exc:
            print(f"trusted_policy_news=parse_failed key={rule.key} error={exc}")
            continue
        for item in root.findall("./channel/item"):
            title = clean_text(item.findtext("title"))
            link = clean_text(item.findtext("link"))
            publisher = source_name(item)
            published = parse_pub_date(item.findtext("pubDate"))
            description = clean_text(item.findtext("description"))
            rule_source_ok = is_rule_trusted_source(publisher, rule)
            haystack_parts = [title, publisher, description]
            if rule_source_ok and rule.key == "us_japan_korea_smr_moc_state_watch":
                haystack_parts.append(query)
            haystack = " ".join(haystack_parts)
            if is_space_pv_pia_base_rehash_text(haystack):
                continue
            if is_polysilicon_11052_pra_notice_text(title, link):
                continue
            if is_polysilicon_11052_base_rehash_text(haystack):
                continue
            wire_source = trusted_wire_source(haystack)
            if not title or not link or not published:
                continue
            if link in seen_links:
                continue
            if not is_trusted_source(publisher) and not rule_source_ok and not is_trusted_wire_relay(publisher, haystack):
                continue
            max_rss_age = max_age_hours_for_rule(rule) if rule.key == BIS_GPU_REMOTE_KEY else MAX_AGE_HOURS
            if (now - published).total_seconds() / 3600 > max_rss_age:
                continue
            if rule.key == FCC_OPTICS_RULE and fcc_optics_followup_rss_only(title):
                # The opposition follow-up is admitted only in the verified body path.
                continue
            jetson_stage = ""
            if rule.key == JETSON_EXPORT_RULE:
                publisher_key = source_key(publisher)
                host = (urllib.parse.urlsplit(link).hostname or "").lower()
                if publisher_key in {
                    "federal register", "bureau of industry and security",
                    "u.s. department of commerce", "department of commerce",
                } or host.endswith(".gov"):
                    # First-party policy steps are accepted only by the full-text
                    # Federal Register verifier above, never by a feed snippet.
                    continue
                jetson_stage = jetson_reported_stage(title, description)
            if rule.key == BIS_GPU_REMOTE_KEY:
                title_low = title.lower()
                exact_press = (
                    source_key(publisher) == "the information"
                    and "commerce department finalizing long-awaited ai remote access rule" in title_low
                    and published.date() == BIS_GPU_REMOTE_BASELINE_KST.date()
                )
                relevant_remote_title = (
                    ("remote access" in title_low or "remote computing" in title_low)
                    and any(x in title_low for x in ("chip", "gpu", "cloud", "data center",
                                                     "commerce department", "advanced computing"))
                )
                if not (exact_press or (relevant_remote_title and has_required_terms(haystack, rule))):
                    continue
                rss_stage = (
                    "press-negotiation-2026-11-11" if exact_press
                    else bis_gpu_remote_news_stage(title)
                )
            elif not has_required_terms(haystack, rule):
                continue
            # A direct Trump quote is sendable only when its English headline maps
            # to a concrete Korean policy event. Do not fall back to a broad
            # "market-moving remark" template for an otherwise ambiguous story.
            if rule.key == "trump_direct_policy_remarks_watch":
                if not is_direct_trump_statement_title(title) or not trump_story_profile(title):
                    continue
            # Weather-disaster alerts must be source-specific.  A death count
            # in a generic climate commentary is not enough to justify a
            # market alert; the wire headline itself needs a large-scale or
            # price-transmission signal that the Korean rendering can carry.
            if rule.key == "global_extreme_heat_mortality_watch":
                if not is_heat_mortality_high_impact_title(title) or not heat_mortality_story_profile(title):
                    continue
            if rule.key == "iran_hormuz_military_escalation":
                if not iran_hormuz_story_profile(title):
                    continue
            seen_links.add(link)
            display_source = publisher
            priority_key = source_key(publisher)
            if wire_source and not is_trusted_source(publisher):
                display_source = f"{publisher} ({wire_source} 보도 인용)"
                priority_key = source_key(wire_source)
            items.append(
                {
                    "title": title,
                    "description": description,
                    "link": link,
                    "source": display_source,
                    "published_kst": published.isoformat(timespec="seconds"),
                    "priority": SOURCE_PRIORITY.get(priority_key, 99),
                    **({"bis_gpu_remote_stage": rss_stage} if rule.key == BIS_GPU_REMOTE_KEY else {}),
                    **({"jetson_stage": jetson_stage} if jetson_stage else {}),
                }
            )
    # A publisher outage or empty Google News index must not silently turn
    # this requested policy monitor into a permanent no-op. Record the failure
    # without consuming the Telegram acknowledgement/deduplication key.
    if rule.key == BIS_GPU_REMOTE_KEY:
        baseline_fp = story_event_fingerprint(
            rule, [{"bis_gpu_remote_stage": "press-negotiation-2026-11-11"}]
        )
        delivered = baseline_fp in (load_seen().get("seen") or {})
        reported = any(
            item.get("bis_gpu_remote_stage") == "press-negotiation-2026-11-11"
            for item in items
        )
        age_hours = (now - BIS_GPU_REMOTE_BASELINE_KST).total_seconds() / 3600
        if 0 <= age_hours <= max_age_hours_for_rule(rule) and not delivered and not reported and not current_bis_items:
            try:
                record_policy_source_failure(
                    lane="trusted_policy",
                    source_name="BIS overseas GPU remote access press baseline",
                    source_url=BIS_GPU_REMOTE_PRESS_SOURCES[0][0],
                    error="Publisher headline and trusted-index report not verified; baseline remains pending.",
                    checked_at=now,
                )
                print("trusted_policy_news=bis_gpu_remote_source_unverified failure_checkpoint=recorded")
            except Exception as exc:
                print(f"trusted_policy_news=bis_gpu_remote_failure_checkpoint_error={type(exc).__name__}: {exc}")

        if current_bis_items:
            # A verified current rule supersedes the old seven-country press
            # negotiation. Do not resurrect it as a second "new" alert.
            items = [item for item in items if item.get("bis_gpu_remote_stage") != "press-negotiation-2026-11-11"]

    # If every release and trusted copy is unavailable, do not silently
    # treat the FCC adoption as 'no event'. Feed the existing source-failure
    # streak monitor while leaving the Telegram seen state untouched.
    if rule.key == "us_fcc_800mhz_uas_cellular_authorization":
        published = dt.datetime(2026, 10, 29, tzinfo=KST)
        expected = "us-fcc-800mhz-uas-cellular-order-adopted-2026-10-29"
        delivered = story_event_fingerprint(rule, [{"fcc_800_uas_stage": "adopted"}]) in (load_seen().get("seen") or {})
        verified = any(semantic_policy_event_key(item) == expected for item in items)
        within_window = (now - published).total_seconds() / 3600 <= max_age_hours_for_rule(rule)
        if not delivered and not verified and within_window:
            try:
                record_policy_source_failure(
                    lane="trusted_policy",
                    source_name="FCC 800MHz UAS adopted decision",
                    source_url=FCC_800_UAS_RELEASE_SOURCES[0][0],
                    error="The October 29 adopted FCC 800MHz 50MHz UAS release could not be verified from the official or trusted sources.",
                    checked_at=now,
                )
                print("trusted_policy_news=fcc_800_uas_source_unverified failure_checkpoint=recorded")
            except Exception as exc:
                print(f"trusted_policy_news=fcc_800_uas_failure_checkpoint_error={type(exc).__name__}: {exc}")
    items.sort(key=lambda item: item["published_kst"], reverse=True)
    items.sort(key=lambda item: item["priority"])
    return items


def legacy_daily_fingerprint(rule: StoryRule, items: list[dict]) -> str:
    first_day = ""
    if items:
        first_day = str(items[0].get("published_kst", ""))[:10]
    raw = f"{FORMAT_VERSION}:{rule.key}:{first_day}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def clean_story_title(title: str) -> str:
    title = clean_text(title)
    title = re.sub(
        r"\s+-\s+(Reuters|Bloomberg|AP News|Associated Press|CNBC|MarketWatch|The Wall Street Journal|Financial Times)\s*$",
        "",
        title,
        flags=re.I,
    )
    return title


SPACE_PV_PIA_BASE_TERMS = (
    "space photovoltaics research and development partnership intermediary agreement",
    "space photovoltaics (pv) research and development partnership intermediary agreement",
    "space-based energy generation",
    "solar panels in space applications",
)
SPACE_PV_STAGE_CHANGE_TERMS = (
    "awardee", "awardees", "recipient", "recipients",
    "selected for award", "selected projects", "announces selections", "announced selections",
    "has selected", "have selected", "selected the following", "awarded to",
    "selection notifications issued", "selection notifications sent", "selection notifications released",
    "awards announced",
)


def is_space_pv_pia_base_rehash_text(value: str) -> bool:
    text = clean_text(value).lower()
    if not any(term in text for term in SPACE_PV_PIA_BASE_TERMS):
        return False
    return not any(term in text for term in SPACE_PV_STAGE_CHANGE_TERMS)


def is_polysilicon_11052_pra_notice_text(value: str, link: str = "") -> bool:
    """Separate an OMB paperwork-comment notice from the older Section 232 final rule."""
    title_text = clean_text(value).lower()
    target_link = str(link or "").lower()
    return bool(
        "2026-22726" in target_link
        or (
            "polysilicon" in title_text
            and (
                "agency information collection activities" in title_text
                or "application process to waive the import qualification criteria" in title_text
            )
            and ("stockpil" in title_text or "11052" in title_text)
        )
    )


def is_polysilicon_11052_base_rehash_text(value: str) -> bool:
    text = clean_text(value).lower()
    if not ("polysilicon" in text and "11052" in text):
        return False
    base_terms = (
        "minimum import price", "minimum import prices", "mip program",
        "15% ad valorem", "15 percent ad valorem",
        "adjusting imports of polysilicon", "onshoring",
    )
    if not any(term in text for term in base_terms):
        return False
    stage_change_terms = (
        "amend", "amended", "amendment", "modify", "modified", "revision", "revised",
        "waiver", "exemption", "temporary final rule", "stockpil", "import prohibition",
        "new rule", "new guidance", "changes to", "changed",
    )
    return not any(term in text for term in stage_change_terms)


def semantic_policy_event_key(item: dict) -> str:
    if (item.get("body_verified") is True and isinstance(item.get("supply_profile"), dict)
            and str(item.get("supply_event") or "").startswith("supply:")):
        return item["supply_event"]
    octg_facts = item.get("korea_octg_ad_review_facts")
    if (
        isinstance(octg_facts, dict)
        and octg_facts.get("event_key") == KOREA_OCTG_AD_REVIEW_EVENT
        and item.get("federal_register_document_number") == KOREA_OCTG_AD_REVIEW_DOC
        and item.get("official_api_verified") is True
        and item.get("official_full_text_verified") is True
        and str(item.get("link") or "").startswith(
            "https://www.federalregister.gov/documents/2026/12/08/2026-24848/"
        )
    ):
        return KOREA_OCTG_AD_REVIEW_EVENT
    supply_event = str(item.get("china_supply_event") or "")
    if (supply_event in CHINA_SUPPLY_CASES and item.get("body_verified") is True
        and item.get("official_direct_verified") is True
        and item.get("official_url") == CHINA_SUPPLY_CASES[supply_event]["official"]):
        return supply_event
    if (item.get("china_robot_context_key") == CHINA_ROBOT_CONTEXT
        and item.get("body_verified") is True
        and item.get("official_direct_verified") is True
        and item.get("official_url") == CHINA_ROBOT_URL):
        return CHINA_ROBOT_CONTEXT
    if (item.get("china_robot_event_key") == CHINA_ROBOT_EVENT
        and item.get("official_direct_verified") is True
        and item.get("link") == CHINA_ROBOT_URL):
        return CHINA_ROBOT_EVENT
    if item.get("body_verified") is True and isinstance(item.get("fcc_optics_followup"), dict):
        return FCC_OPTICS_FOLLOWUP
    if item.get("ndaa_event_key") and item.get("official_direct_verified") is True:
        return "us-ndaa-ai-controls-" + str(item["ndaa_event_key"])
    if item.get("bis_gpu_remote_stage"):
        # Preserves exact reporting, proposed, final, exception and enforcement
        # identities across publishers. No false final merely from 'finalizing'.
        stage = str(item["bis_gpu_remote_stage"])
        if re.fullmatch(r"(?:press-negotiation-2026-11-11|official-(?:diffusion-rescission|megaspeed-entity-list)-(?:final|proposal)-[A-Za-z0-9-]+|(?:official|reported)-(?:public-inspection|proposal|final|effective|exception|enforcement|withdrawal)(?:-[A-Za-z0-9-]+)?)", stage):
            return "us-bis-overseas-gpu-remote-access-" + stage
    # The same three first-party notices may be printed at two official URLs.
    # De-duplicate mirrors and news reprints, but never merge distinct notices
    # or the announced and effective-date-arrived stages.
    mofcom_key = str(item.get("mofcom_notice_key") or "")
    if mofcom_key in MOFCOM_2026_POLICY_NOTICES and item.get("official_direct_verified") is True:
        number = MOFCOM_2026_POLICY_NOTICES[mofcom_key]["number"]
        stage = str(item.get("mofcom_stage") or "announced")
        if stage in {"announced", "effective-date-arrived"}:
            return f"china-mofcom-2026-notice-{number}-{stage}"
    if item.get("fcc_800_uas_stage") == "adopted":
        return "us-fcc-800mhz-uas-cellular-order-adopted-2026-10-29"
    if item.get("eu_hybrid_stage") == "government-understanding" and item.get("official_direct_verified") is True:
        return "eu-china-hybrid-safeguard-understanding-2026-10-09"
    if item.get("eu_sector_stage") == "furniture-reported":
        return "eu-china-sector-safeguards-furniture-2026-10-26"
    if item.get("eu_sector_stage") == "chemicals-discussed":
        return "eu-china-sector-safeguards-chemicals-machinery-2026-10-23"
    if item.get("mofcom_tech_48_stage") == "draft-with-registration-active" and item.get("official_direct_verified") is True:
        return "china-mofcom-2026-technology-48-draft-preregistration-2026-10-16"
    title_text = clean_text(str(item.get("title") or "")).lower()
    text = clean_text(
        " ".join(
            str(item.get(key) or "")
            for key in ("title", "description", "link", "source")
        )
    ).lower()
    jetson_stage = str(item.get("jetson_stage") or "")
    if jetson_stage in {
        "reported-review", "reported-draft", "reported-proposal", "reported-final",
        "reported-withdrawal", "reported-denial",
    }:
        return f"us-nvidia-jetson-china-export-controls-{jetson_stage}"
    document_number = str(item.get("jetson_document_number") or "")
    if (
        item.get("official_api_verified") is True
        and item.get("official_direct_verified") is True
        and re.fullmatch(r"\d{4}-\d{5}", document_number)
        and jetson_stage in {"official-proposal", "official-notice", "official-final", "official-effective"}
    ):
        effective_date = str(item.get("jetson_effective_date") or "")
        suffix = f"-{effective_date}" if jetson_stage == "official-effective" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", effective_date) else ""
        return f"us-nvidia-jetson-china-export-controls-{jetson_stage}-{document_number}{suffix}"
    if (
        any(s in text for s in ("中国禁止出口限制出口技术目录", "technology export catalogue",
                                "technologies prohibited or restricted from export", "技术出口目录", "technology export restrictions"))
        and any(s in text for s in ("生物医药", "biotechnology", "biomedicine", "바이오",
                                    "人工智能", "artificial intelligence", "인공지능",
                                    "光伏", "photovoltaic", "태양광"))
    ):
        if any(s in title_text for s in ("正式修订", "正式发布", "修订发布", "final rule", "final catalogue", "finalized", "adopts final", "adopted final", "issues final technology", "final technology export catalogue")):
            return "china-mofcom-technology-catalogue-final-" + hashlib.sha1(title_text.encode()).hexdigest()[:12]
        if any(s in title_text for s in ("延长征求意见", "comment period extended", "意见期限延长", "延期")):
            return "china-mofcom-technology-catalogue-comment-extension-" + hashlib.sha1(title_text.encode()).hexdigest()[:12]
        return "china-mofcom-2026-technology-48-draft-preregistration-2026-10-16"
    # News reports are not a legally effective EU safeguard regulation.
    eu_context = any(x in text for x in ("european union", "european commission", "eu ", "eu-", "eu·", "유럽연합"))
    china_context = any(x in text for x in ("china", "chinese", "중국"))
    if eu_context and china_context and any(
        x in text for x in ("hybrid", "phev", "plug-in hybrid", "하이브리드")
    ) and any(x in text for x in ("quota", "cap", "safeguard", "350,000", "350000", "쿼터", "수입 제한")):
        if any(x in title_text for x in ("draft implementing", "proposed implementation", "implementing proposal", "집행규정안")):
            return "eu-china-hybrid-safeguard-implementing-proposal-reported"
        if any(x in title_text for x in ("comes into force", "enters into force", "becomes effective", "final regulation", "adopts implementing", "adopts safeguard", "official journal", "final quota", "발효", "확정 시행")):
            return "eu-china-hybrid-safeguard-implementation-reported"
        return "eu-china-hybrid-safeguard-understanding-2026-10-09"
    if eu_context and china_context and any(
        x in text for x in ("chemicals", "chemical", "furniture", "machinery", "plastics", "pet resin", "화학제품", "가구", "기계류", "합성수지")
    ) and any(x in text for x in ("safeguard", "import curbs", "import quotas", "import cap", "tariff", "수입 제한", "수입규제")):
        if any(x in title_text for x in ("proposes safeguard", "proposes import curbs", "launches safeguard investigation", "formal proposal", "조사 개시", "공식 제안")):
            return "eu-china-sector-safeguards-formal-proposal-reported"
        if any(x in title_text for x in ("imposes", "adopts final safeguard", "final regulations", "enters into force", "provisional safeguard", "sets import quotas", "tariffs take effect", "발효", "최종 시행")):
            return "eu-china-sector-safeguards-implementation-reported"
        if "furniture" in text or "가구" in text:
            return "eu-china-sector-safeguards-furniture-2026-10-26"
        return "eu-china-sector-safeguards-chemicals-machinery-2026-10-23"

    # FCC 26-72 is the 800 MHz Cellular UAS order, not the separate 800 MHz
    # commercial air-ground service, 450 MHz UAS, or 24 GHz detection item.
    fcc_band = (
        ("fcc" in text or "federal communications commission" in text)
        and ("cellular" in text or "셀룰러" in text)
        and any(x in text for x in ("800 mhz", "800mhz", "824-849", "869-894"))
        and any(x in text for x in ("drone", "unmanned aircraft", "uncrewed aircraft", "uas"))
    )
    if fcc_band and any(x in text for x in ("50 mhz", "50 megahertz", "50mhz", "fcc 26-72")):
        if any(x in title_text for x in ("effective", "takes effect", "enters into force", "효력 발생", "발효")):
            return "us-fcc-800mhz-uas-cellular-rule-effective-" + hashlib.sha1(title_text.encode()).hexdigest()[:12]
        if any(x in title_text for x in ("federal register publishes", "published in the federal register", "federal register notice", "연방관보 게재")):
            return "us-fcc-800mhz-uas-cellular-federal-register-publication-" + hashlib.sha1(title_text.encode()).hexdigest()[:12]
        if any(x in title_text for x in ("adopts", "adopted", "voted", "votes to", "approves", "approved", "passes", "passed", "clears", "opens", "allows", "permits", "unlocks", "최종 채택", "허용", "개방")):
            return "us-fcc-800mhz-uas-cellular-order-adopted-2026-10-29"
        # A vote scheduled for October 29 or an October 8 draft is not a
        # new adopted rule and must not consume the adoption dedupe key.
        return "us-fcc-800mhz-uas-cellular-preview"
    # Preserve distinct FCC enforcement and plant-waiver cases across reprints.
    if ("hisilicon" in text or "하이실리콘" in text) and "fcc" in text and (
        "dashboard camera" in text or "차량용 블랙박스" in text
    ) and ("wireless video transmitter" in text or "무선 영상 송신기" in text):
        if any(token in title_text for token in ("rescinds", "revokes", "appeal upheld", "철회", "추가 승인", "해제")):
            return "us-fcc-hisilicon-component-followup-" + hashlib.sha1(title_text.encode()).hexdigest()[:12]
        return "us-fcc-hisilicon-component-first-enforcement-2026-10-22"
    if "intel" in text and "fcc" in text and (
        "agv" in text or "automated guided vehicle" in text or "무인운반차량" in text
    ) and ("waiver" in text or "면제" in text):
        if any(token in title_text for token in ("extends", "extension", "rescinds", "expires", "revokes", "연장", "철회", "만료")):
            return "us-fcc-intel-agv-waiver-followup-" + hashlib.sha1(title_text.encode()).hexdigest()[:12]
        return "us-fcc-intel-agv-one-year-waiver-2026-10-22"

    # Fixed policy identities are stable across news reprints, while genuinely
    # new final/exception/implementation documents get a separate event key.
    if "deepseek" in text and any(
        word in text for word in ("homeland security", "dhs", "federal civilian", "dhs-2026-0628")
    ):
        if any(word in title_text for word in ("exemption granted", "grants exception", "waiver granted")):
            return "us-dhs-deepseek-exemption-" + hashlib.sha1(title_text.encode()).hexdigest()[:12]
        if any(word in title_text for word in ("amended order", "rescinds order", "revokes order")):
            return "us-dhs-deepseek-amendment-" + hashlib.sha1(title_text.encode()).hexdigest()[:12]
        if any(word in title_text for word in ("removal complete", "compliance completed", "fully implemented")):
            return "us-dhs-deepseek-implementation-" + hashlib.sha1(title_text.encode()).hexdigest()[:12]
        return "us-dhs-deepseek-order-2026-10-20"

    if (
        any(word in text for word in ("treasury", "department of the treasury", "미 재무부"))
        and any(word in text for word in ("biotechnology", "biotech", "생명공학"))
        and any(word in text for word in ("coins act", "outbound investment", "oisp"))
    ):
        for stage, keywords in (
            ("final", ("final rule", "final regulations", "rule finalized", "최종 규칙")),
            ("effective", ("takes effect", "rule effective", "effective date", "발효", "시행")),
            ("comment-extension", ("extends comment", "comment period extended", "deadline extended")),
            ("exemption", ("exemption clarified", "licensing exemption", "license exemption")),
        ):
            if any(word in title_text for word in keywords):
                return "us-treasury-coins-biotech-" + stage + "-" + hashlib.sha1(title_text.encode()).hexdigest()[:12]
        return "us-treasury-coins-biotech-nprm-2026-10-22"

    # Distinguish outbound-investment penalties from export bans or OFAC sanctions.
    # Title plus party markers prevents recycled press coverage from generating alerts.
    outbound_terms = ("outbound investment", "outbound program", "oisp", "31 cfr part 850")
    if any(term in text for term in outbound_terms) and any(
        term in text for term in ("treasury", "amidi", "noematrix", "미 재무부")
    ):
        source_link = str(item.get("link") or "").lower()
        same_first_case = (
            "home.treasury.gov/news/press-releases/sb0652" in source_link
            or "content.govdelivery.com/accounts/ustreas/bulletins/42e501d" in source_link
            or "amidi" in title_text
            or "noematrix" in title_text
            or (
                "first" in title_text
                and "amidi" in text and "noematrix" in text
            )
        )
        if same_first_case and any(
            term in text for term in ("penalty", "fined", "fine", "과징금")
        ):
            return "us-treasury-oisp-amidi-noematrix-notification-penalty-2026-10-07"
        policy_title = clean_story_title(title_text).lower()
        if any(term in policy_title for term in ("penalty", "fines", "enforcement action", "settlement", "과징금")):
            return "us-treasury-oisp-enforcement-" + hashlib.sha1(policy_title.encode("utf-8")).hexdigest()[:12]
        if any(term in policy_title for term in ("final rule", "adopts rule", "rule finalized", "최종 규칙")):
            return "us-treasury-oisp-final-" + hashlib.sha1(policy_title.encode("utf-8")).hexdigest()[:12]
        if any(term in policy_title for term in ("proposes", "proposed rule", "seeks comments", "의견수렴")):
            return "us-treasury-oisp-proposal-" + hashlib.sha1(policy_title.encode("utf-8")).hexdigest()[:12]
        if any(term in policy_title for term in ("effective", "takes effect", "시행")):
            return "us-treasury-oisp-effective-" + hashlib.sha1(policy_title.encode("utf-8")).hexdigest()[:12]
        if any(term in policy_title for term in ("expands", "expansion", "amends", "revises", "확대", "개정")):
            return "us-treasury-oisp-scope-" + hashlib.sha1(policy_title.encode("utf-8")).hexdigest()[:12]

    # SIF stages: establishment -> authority/funding -> report; replayed coverage stays deduped.
    sif_terms = ("super intelligence force", "superintelligence force")
    if any(term in text for term in sif_terms):
        if any(term in text for term in ("final report", "120-day report", "120 day report", "recommendations submitted", "recommendations released")):
            return "us-trump-super-intelligence-force-report"
        if any(term in text for term in ("appropriation", "appropriations", "funding", "budget request", "staffing level", "staffing levels")):
            return "us-trump-super-intelligence-force-funding"
        if any(term in text for term in ("executive order", "presidential memorandum", "charter", "statutory authority", "legal authority", "codified", "established by law")):
            return "us-trump-super-intelligence-force-authority"
        return "us-trump-super-intelligence-force-established-2026-10-04"

    if (
        "jay clayton" in text
        and "ai czar" in text
        and any(term in title_text for term in ("names", "named", "appoints", "appointed"))
        and not any(term in title_text for term in ("expected to", "will name", "will appoint"))
    ):
        return "us-trump-ai-czar-jay-clayton-appointed-2026-10-03"

    if "project meridian" in text:
        stage = "commissioned"
        report_release_terms = (
            "final report released", "final report published", "final report submitted",
            "findings released", "findings published", "findings submitted",
            "recommendations released", "recommendations published", "recommendations submitted",
            "public report released", "public report published", "public report submitted",
        )
        if any(term in text for term in report_release_terms):
            stage = "report"
        elif any(term in title_text for term in ("new participant", "joins project meridian", "adds participant", "expands roster", "membership update")):
            stage = "participants-" + hashlib.sha1(title_text.encode("utf-8")).hexdigest()[:10]
        elif (
            any(term in text for term in ("contract award", "contract awarded", "procurement award", "ota award", "baa award", "rfp issued"))
            and any(term in text for term in ("developing", "testing", "fielding", "procurement", "acquisition"))
        ):
            stage = "implementation-" + hashlib.sha1(title_text.encode("utf-8")).hexdigest()[:10]
        return f"us-dow-project-meridian-{stage}"

    if "futures and autonomous systems command" in text or re.search(r"\bfascom\b", text):
        return "us-dow-autonomous-warfare-army-fascom-2026-10-02"

    if ("autowarcom" in text or "autonomous warfare command" in text) and not (
        "southcom autonomous warfare command" in text
        or "u.s. southern command" in text
        or "us southern command" in text
    ):
        stage = "announced"
        if any(term in title_text for term in ("activated", "operational", "stands up", "stood up", "stand-up", "command established")):
            stage = "activated"
        elif any(term in text for term in ("appropriation", "appropriations", "funding approved", "budget enacted", "budget passed")):
            stage = "funding"
        elif any(term in text for term in ("contract award", "contract awarded", "ota award", "baa award", "procurement award", "rfp issued")):
            stage = "procurement-" + hashlib.sha1(title_text.encode("utf-8")).hexdigest()[:10]
        return f"us-dow-autonomous-warfare-{stage}"

    uk_china_ev_tariff = (
        any(term in text for term in ("britain", "british", "united kingdom", "영국"))
        and any(term in text for term in ("china", "chinese", "중국"))
        and any(term in text for term in (
            "electric vehicle", "electric vehicles", "electric car", "electric cars",
            "battery electric vehicle", "battery electric vehicles", "전기차",
        ))
        and any(term in text for term in (
            "tariff", "tariffs", "levy", "levies", "anti-subsidy", "countervailing",
            "anti-dumping", "antidumping", "trade remedy", "trade remedies",
            "dumping", "subsidised", "subsidized", "관세", "상계관세", "반덤핑",
        ))
    )
    if uk_china_ev_tariff:
        if any(term in title_text for term in (
            "definitive", "final tariff", "final tariffs", "imposes tariff", "imposes tariffs",
            "tariffs imposed", "duty imposed", "final measure", "최종 관세", "관세 부과 확정",
        )):
            stage = "definitive"
        elif any(term in title_text for term in (
            "provisional", "temporary duty", "interim tariff", "잠정 관세", "잠정관세",
        )):
            stage = "provisional"
        elif any(term in title_text for term in (
            "launches investigation", "opens investigation", "initiates investigation",
            "investigation launched", "trade remedies authority investigates",
            "조사 개시", "조사 착수",
        )):
            stage = "investigation"
        elif any(term in title_text for term in (
            "consultation", "seeks views", "call for evidence", "의견수렴", "업계 협의",
        )):
            stage = "consultation"
        elif any(term in title_text for term in (
            "withdraws", "scraps", "drops tariffs", "abandons", "철회", "백지화",
        )):
            stage = "withdrawn"
        elif any(term in title_text for term in (
            "amends", "changes tariff", "changes tariffs", "varies duty", "review outcome",
            "수정", "변경", "재검토 결과",
        )):
            stage = "amended"
        else:
            # The 2026-10-04 Times/Reuters report is a policy-preparation signal,
            # not an imposed tariff. Keep all republications on one semantic key.
            stage = "preparation-report-2026-10-04"
        return f"uk-china-ev-tariff-{stage}"

    fcc_optical_transceiver = (
        (
            "optical transceiver" in text
            or "optical transceivers" in text
            or "fiber optic transceiver" in text
            or "fiber-optic transceiver" in text
            or "optical module" in text
            or "optical modules" in text
            or "광트랜시버" in text
            or "광모듈" in text
            or "光收发器" in text
            or "光模组" in text
            or "光收發模組" in text
            or "光收發" in text
            or "光模組" in text
        )
        and (
            "fcc" in text
            or "federal communications commission" in text
            or "fcc.gov" in text
            or "docs.fcc.gov" in text
        )
        and any(term in text for term in ("china", "chinese", "중국", "中國", "中国产", "中國製"))
    )
    if fcc_optical_transceiver:
        final_terms = (
            "added to the covered list", "adds to the covered list", "addition to the covered list",
            "final rule", "report and order", "adopted", "finalized",
            "covered list에 추가", "covered list 편입", "최종 규칙", "최종규칙", "채택",
        )
        effective_terms = (
            "takes effect", "effective date", "effective on", "becomes effective",
            "발효", "시행일", "효력 발생",
        )
        proposal_terms = (
            "notice of proposed rulemaking", "nprm", "proposed rule", "proposal",
            "draft order", "seeking comment", "request for comment", "의견수렴", "규칙안", "제안",
        )
        exemption_terms = (
            "conditional approval", "waiver", "exemption", "exception",
            "조건부 승인", "면제", "예외",
        )
        research_terms = (
            "morgan stanley", "3.2t", "65%", "65 percent",
            "800g", "1.6t", "2028", "2029",
        )
        if any(term in title_text for term in final_terms) or (
            "covered list" in text
            and any(term in title_text for term in ("adds", "added", "addition", "final", "adopts", "adopted"))
        ):
            stage = "covered-list-final"
        elif any(term in title_text for term in effective_terms):
            stage = "effective"
        elif any(term in title_text for term in proposal_terms):
            stage = "proposal"
        elif any(term in title_text for term in exemption_terms):
            stage = "exemption"
        elif any(term in text for term in research_terms):
            stage = "3p2t-65pct-research-2026-10-01"
        else:
            stage = "draft"
        return f"us-fcc-optical-transceiver-{stage}"

    optical_bill = (
        "securing national security systems from chinese optical transceivers act" in text
        or (
            "innolight" in text
            and "eoptolink" in text
            and "national security systems" in text
        )
        or (
            "광트랜시버" in text
            and "국가안보" in text
            and ("중국" in text or "中" in text)
        )
    )
    if optical_bill:
        stage = "introduced"
        if any(term in title_text for term in ("signed into law", "president signs", "enacted", "법률 서명", "대통령 서명", "법제화")):
            stage = "signed"
        elif any(term in title_text for term in ("house passes", "passed the house", "하원 통과", "하원 가결")):
            stage = "house-passed"
        elif any(term in title_text for term in ("senate passes", "passed the senate", "상원 통과", "상원 가결")):
            stage = "senate-passed"
        elif (
            any(term in title_text for term in ("committee", "위원회"))
            and any(term in title_text for term in ("advances", "approves", "reports", "markup", "통과", "가결", "심사"))
        ):
            stage = "committee"
        elif any(term in title_text for term in ("waiver", "waivers", "면제")):
            stage = "waiver"
        elif (
            any(term in title_text for term in ("commerce", "상무부"))
            and any(term in title_text for term in ("production capacity", "supply chain strategy", "assessment", "report", "생산능력", "공급망 전략", "평가", "보고서"))
        ):
            stage = "commerce-assessment"
        elif any(term in title_text for term in ("additional companies", "additional vendors", "designates", "designation", "추가 지정", "추가 기업")):
            stage = "additional-designation"
        return f"us-congress-chinese-optical-transceiver-{stage}"
    # FCC follow-up notices quote the July 28 baseline internally, so identify
    # the document carried by the current URL/headline before scanning body
    # references. Otherwise DA 26-957/996 would collapse back into DA 26-786.
    item_link = clean_text(str(item.get("link") or "")).lower()
    if (
        ("da-26-996" in item_link or "da 26-996" in title_text)
        and ("advanced robotic devices" in text or "robotic devices" in text)
    ):
        return "us-fcc-robot-conditional-approval-2026-09-18"
    if (
        ("da-26-957" in item_link or "da 26-957" in title_text)
        and ("advanced robotic devices" in text or "robotic devices" in text)
    ):
        return "us-fcc-robot-conditional-approval-2026-09-09"
    if (
        ("da-26-870" in item_link or "da 26-870" in title_text)
        and ("power inverter" in text or "power inverters" in text)
    ):
        return "us-fcc-inverter-definition-modification-2026-08-20"
    if (
        ("da-26-786" in item_link or "da 26-786" in title_text)
        and ("power inverter" in text or "advanced robotic devices" in text)
    ):
        return "us-fcc-robot-inverter-covered-list-2026-07-28"

    # Headline/text fallbacks for trustworthy republications that lack the FCC
    # document URL. Specific later stages stay ahead of the baseline fallback.
    if (
        "modification of power inverters entry on the covered list" in text
        and ("power inverter" in text or "power inverters" in text)
    ):
        return "us-fcc-inverter-definition-modification-2026-08-20"
    if (
        "conditional approval and exemption of certain routers and advanced robotic devices" in text
        and ("advanced robotic devices" in text or "robotic devices" in text)
    ):
        return "us-fcc-robot-conditional-approval-2026-09-09"
    if (
        "conditional approval and exemption of certain advanced robotic devices" in text
        and ("advanced robotic devices" in text or "robotic devices" in text)
    ):
        return "us-fcc-robot-conditional-approval-2026-09-18"
    fcc_robot_inverter = (
        (
            "addition of foreign-produced power inverters and advanced robotic devices" in text
            or (
                "foreign-produced advanced robotic devices" in text
                and "foreign-produced power inverters" in text
                and "covered list" in text
            )
        )
        and ("fcc" in text or "federal communications commission" in text or "docs.fcc.gov" in text)
    )
    if fcc_robot_inverter:
        return "us-fcc-robot-inverter-covered-list-2026-07-28"
    if "nepa" in text and ("space-based operations" in text or "space station" in text or "satellite" in text):
        stage = "adopted"
        if any(term in title_text for term in ("effective", "takes effect", "효력", "발효")):
            stage = "effective"
        elif any(term in title_text for term in ("court", "lawsuit", "challenge", "stay", "소송", "집행정지")):
            stage = "litigation"
        elif any(term in title_text for term in ("propose", "proposes", "proposed", "proposal", "notice of proposed", "제안", "초안")):
            stage = "proposal"
        return f"us-fcc-space-nepa-{stage}"
    # Distinguish the follow-on Ku/Ka/D-band proceeding from the already-adopted
    # 12.7/42 GHz order.  Use the headline for the split so a broad FCC article
    # that merely mentions both packages does not collapse the two event tracks.
    if (
        ("1,450" in title_text or "1450" in title_text or "138.25" in title_text)
        and ("satellite" in text or "fss" in text)
    ):
        stage = "proposal"
        if any(term in title_text for term in ("final rule", "report and order", "adopted", "finalized", "최종", "채택")):
            stage = "final"
        elif any(term in title_text for term in ("comment deadline", "reply comment", "의견수렴", "댓글 기한")):
            stage = "comment"
        return f"us-fcc-satellite-spectrum-followon-{stage}"
    if (
        ("satellite spectrum abundance" in text or ("12.7" in text and "42" in text))
        and ("1,050" in text or "1050" in text or "1,000 megahertz" in text or "1000 megahertz" in text or "more than 1,000" in text)
    ):
        stage = "adopted"
        if any(term in title_text for term in ("effective", "takes effect", "효력", "발효")):
            stage = "effective"
        elif any(term in title_text for term in ("application", "license", "market access", "신청", "면허")):
            stage = "operator-application"
        elif any(term in title_text for term in ("further notice", "fnprm", "comment", "추가 의견", "의견수렴")):
            stage = "further-notice"
        return f"us-fcc-satellite-spectrum-abundance-{stage}"
    if (
        "auction 115" in text
        and ("upper c-band" in text or "upper c band" in text)
    ):
        title_low = clean_text(str(item.get("title") or "")).lower()
        stage = "scheduled"
        if any(term in title_low for term in ("results", "winning bidders", "auction closes", "낙찰 결과", "낙찰자", "경매 종료")):
            stage = "results"
        elif any(term in title_low for term in ("bidding begins", "bidding opens", "auction begins", "입찰 개시", "경매 개시")):
            stage = "bidding-open"
        elif any(term in title_low for term in ("qualified bidders", "accepted applicants", "적격 입찰자", "참가자 확정")):
            stage = "qualified-bidders"
        elif any(term in title_low for term in ("final procedures", "final bidding procedures", "최종 입찰 절차", "최종 경매 절차")):
            stage = "final-procedures"
        elif any(term in title_low for term in ("minimum opening bid", "upfront payment", "최저 입찰가", "선납금")):
            stage = "pricing-terms"
        return f"us-fcc-upper-c-band-auction115-{stage}"
    if is_polysilicon_11052_pra_notice_text(
        str(item.get("title") or ""), str(item.get("link") or "")
    ):
        return "polysilicon-11052-omb-comment-2026-11-06"
    if "polysilicon" in text and "11052" in text:
        if (
            "measures to restrict stockpiling" in text
            or (
                "stockpil" in text
                and (
                    "temporary final rule" in text
                    or "import prohibition" in text
                    or "new importer" in text
                    or "waiver" in text
                )
            )
        ):
            return "polysilicon-11052-stockpiling-tfr"
        if any(
            term in text
            for term in (
                "minimum import price", "minimum import prices", "mip program",
                "15% ad valorem", "15 percent ad valorem",
                "adjusting imports of polysilicon", "onshoring",
            )
        ):
            return "polysilicon-11052-base"
    if any(term in text for term in SPACE_PV_PIA_BASE_TERMS):
        if any(term in text for term in SPACE_PV_STAGE_CHANGE_TERMS):
            return "doe-space-pv-pia-selections"
        return "doe-space-pv-pia-2026-08-31"
    return ""


def semantic_policy_title(item: dict) -> str:
    key = semantic_policy_event_key(item)
    if key == "us-nvidia-jetson-china-export-controls-reported-review":
        return "미국, 엔비디아 Jetson 로봇칩 대중 수출통제 검토 보도"
    if key == "us-nvidia-jetson-china-export-controls-reported-draft":
        return "미국, 엔비디아 Jetson 대중 수출통제 초안 보도"
    if key == "us-nvidia-jetson-china-export-controls-reported-proposal":
        return "미국, 엔비디아 Jetson 대중 수출통제 제안 보도"
    if key == "us-nvidia-jetson-china-export-controls-reported-final":
        return "미국, 엔비디아 Jetson 대중 수출통제 최종조치 보도"
    if key == "us-nvidia-jetson-china-export-controls-reported-withdrawal":
        return "미국, 엔비디아 Jetson 대중 수출통제 철회 보도"
    if key == "us-nvidia-jetson-china-export-controls-reported-denial":
        return "미국, 엔비디아 Jetson 수출통제 부인 보도"
    if key.startswith("us-nvidia-jetson-china-export-controls-official-proposal-"):
        return "미 BIS, Jetson 대중 수출통제 제안규칙 공표"
    if key.startswith("us-nvidia-jetson-china-export-controls-official-notice-"):
        return "미 BIS, Jetson 대중 수출통제 관련 공식 공지"
    if key.startswith("us-nvidia-jetson-china-export-controls-official-final-"):
        return "미 BIS, Jetson 대중 수출통제 최종규칙 공표"
    if key.startswith("us-nvidia-jetson-china-export-controls-official-effective-"):
        return "미 BIS, Jetson 대중 수출통제 규칙 발효"
    if key == "us-trump-super-intelligence-force-established-2026-10-04":
        return "트럼프, Super Intelligence Force 창설 발표"
    if key == "us-trump-super-intelligence-force-authority":
        return "Super Intelligence Force 법적 권한·공식 근거 변화"
    if key == "us-trump-super-intelligence-force-funding":
        return "Super Intelligence Force 예산·인력 집행 변화"
    if key == "us-trump-super-intelligence-force-report":
        return "Super Intelligence Force 최종 보고서·권고 공개"
    if key == "us-trump-ai-czar-jay-clayton-appointed-2026-10-03":
        return "트럼프, Jay Clayton 신임 AI 차르 임명"
    if key == "us-dow-project-meridian-commissioned":
        return "미 국방부 Project Meridian 출범: 미래전 기술 우선순위 연구"
    if key == "us-dow-project-meridian-report":
        return "미 국방부 Project Meridian 최종 보고서·권고 공개"
    if key.startswith("us-dow-project-meridian-participants-"):
        return "미 국방부 Project Meridian 참가자 구성 변화"
    if key.startswith("us-dow-project-meridian-implementation-"):
        return "Project Meridian 권고, 실제 개발·조달 단계로 전환"
    if key == "us-dow-autonomous-warfare-army-fascom-2026-10-02":
        return "미 육군 FASCOM 창설 지시: 자율무기 조달·전력화 실행"
    if key == "us-dow-autonomous-warfare-announced":
        return "미 국방부 4성급 AUTOWARCOM 창설 구상"
    if key == "us-dow-autonomous-warfare-activated":
        return "미 국방부 AUTOWARCOM 실제 창설·가동"
    if key == "us-dow-autonomous-warfare-funding":
        return "미 국방부 자율전투 예산·재원 확정 단계"
    if key.startswith("us-dow-autonomous-warfare-procurement-"):
        return "미 국방부 자율전투 조달·계약 실행 단계"
    if key == "us-fcc-optical-transceiver-draft":
        return "미 FCC, 중국산 데이터센터 광트랜시버 수입제한 초안"
    if key == "us-fcc-optical-transceiver-3p2t-65pct-research-2026-10-01":
        return "FCC 광트랜시버 규제 경로 업데이트: 3.2T·65% BOM은 Morgan Stanley 시나리오"
    if key == "us-fcc-optical-transceiver-proposal":
        return "미 FCC, 중국산 데이터센터 광트랜시버 규칙안·의견수렴"
    if key == "us-fcc-optical-transceiver-covered-list-final":
        return "미 FCC, 중국산 데이터센터 광트랜시버 Covered List 최종 범위 확정"
    if key == "us-fcc-optical-transceiver-effective":
        return "미 FCC, 중국산 데이터센터 광트랜시버 규제 발효"
    if key == "us-fcc-optical-transceiver-exemption":
        return "미 FCC, 광트랜시버 규제 조건부 승인·면제 변화"
    if key == "us-fcc-robot-inverter-covered-list-2026-07-28":
        return "미 FCC, 외국산 전력 인버터·첨단 로봇 Covered List 편입"
    if key == "us-fcc-inverter-definition-modification-2026-08-20":
        return "미 FCC, 외국산 전력 인버터 Covered List 정의·예외 수정"
    if key == "us-fcc-robot-conditional-approval-2026-09-09":
        return "미 FCC, 일부 첨단 로봇 조건부 승인·Covered List 예외"
    if key == "us-fcc-robot-conditional-approval-2026-09-18":
        return "미 FCC, 추가 첨단 로봇 조건부 승인·Covered List 예외"
    if key == "polysilicon-11052-omb-comment-2026-11-06":
        return "미 상무부, 폴리실리콘 면제 신청 정보수집 의견수렴 공고"
    if key == "polysilicon-11052-stockpiling-tfr":
        return "미 상무부, 폴리실리콘 사재기 차단 규칙 시행"
    if key == "polysilicon-11052-base":
        return "미국, 폴리실리콘 Section 232 최저수입가격·관세 조치"
    if key == "doe-space-pv-pia-selections":
        return "미 에너지부, 우주태양광 R&D 선정 결과 발표"
    if key == "doe-space-pv-pia-2026-08-31":
        return "미 에너지부, 우주태양광 R&D 지원사업 공고"
    return ""


def story_identity(item: dict) -> str:
    title = re.sub(r"\s+", " ", clean_story_title(str(item.get("title") or "")).lower()).strip()
    source = source_key(str(item.get("source") or ""))
    published = str(item.get("published_kst") or "")[:16]
    return f"{source}|{published}|{title}"


def fingerprint(rule: StoryRule, items: list[dict]) -> str:
    top_identity = story_identity(items[0]) if items else ""
    raw = f"{FORMAT_VERSION}:story-v2:{rule.key}:{top_identity}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def semantic_fingerprint(key: str) -> str:
    raw = f"{FORMAT_VERSION}:semantic-policy-event-v1:{key}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def story_event_fingerprint(rule: StoryRule, items: list[dict]) -> str:
    """Deduplicate the same policy event even when publisher/title/timestamp changes."""
    semantic_key = semantic_policy_event_key(items[0]) if items else ""
    if semantic_key:
        return semantic_fingerprint(semantic_key)
    if not items:
        identity = ""
    else:
        title = re.sub(r"\s+", " ", clean_story_title(str(items[0].get("title") or "")).lower()).strip()
        identity = f"{rule.key}|{title}"
    profile = trump_story_profile(str(items[0].get("title") or "")) if items else None
    revision = str((profile or {}).get("revision") or "story-event-v1")
    raw = f"{FORMAT_VERSION}:{revision}:{identity}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


IRAN_HORMUZ_REPEAT_COOLDOWN = dt.timedelta(hours=6)


def is_recent_iran_hormuz_escalation(rule: StoryRule, items: list[dict], seen: dict) -> bool:
    """Avoid repeats and old-wire backfills across AP/CNBC escalation coverage."""
    if rule.key != "iran_hormuz_military_escalation" or not items:
        return False
    reference_times = [parse_kst_iso(str(item.get("published_kst") or "")) for item in items]
    reference = max((value for value in reference_times if value), default=None)
    if not reference:
        return False
    prior_alerts: list[dt.datetime] = []
    for entry in seen.values():
        if not isinstance(entry, dict) or entry.get("key") != rule.key:
            continue
        first_seen = parse_kst_iso(str(entry.get("first_seen_kst") or ""))
        if first_seen:
            prior_alerts.append(first_seen)
    if not prior_alerts:
        return False
    latest_alert = max(prior_alerts)
    # A wire article published before the latest delivered escalation alert was
    # already represented by the previous broad grouping.  Never replay it just
    # because the renderer gained a more precise title later.
    if reference <= latest_alert:
        return True
    return reference - latest_alert < IRAN_HORMUZ_REPEAT_COOLDOWN


def parse_kst_iso(value: str) -> dt.datetime | None:
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=KST)
    return parsed.astimezone(KST)


def unseen_items_for_rule(rule: StoryRule, items: list[dict], seen: dict) -> list[dict]:
    if not items:
        return []
    if is_recent_iran_hormuz_escalation(rule, items, seen):
        return []
    current_fp = fingerprint(rule, items)
    event_fp = story_event_fingerprint(rule, items)
    profile = trump_story_profile(str(items[0].get("title") or "")) if rule.key == "trump_direct_policy_remarks_watch" else None
    is_corrective_render = bool((profile or {}).get("revision"))
    if event_fp in seen:
        return []
    # Preserve previous time-stamped fingerprints during migration. The one
    # exception is a corrected Korean rendering, which is allowed once.
    if current_fp in seen and not is_corrective_render:
        return []
    legacy_fp = legacy_daily_fingerprint(rule, items)
    legacy_entry = seen.get(legacy_fp)
    if not legacy_entry:
        return items
    first_seen = parse_kst_iso(str(legacy_entry.get("first_seen_kst") or ""))
    if not first_seen:
        return items
    fresh_items = [
        item for item in items
        if (parse_kst_iso(str(item.get("published_kst") or "")) or dt.datetime.min.replace(tzinfo=KST)) > first_seen
    ]
    return fresh_items


def alert_item_groups(rule: StoryRule, items: list[dict]) -> list[list[dict]]:
    """Keep article-specific profiles in their own alert and source chain."""
    if rule.key in {
        "trump_direct_policy_remarks_watch",
        "global_extreme_heat_mortality_watch",
        "iran_hormuz_military_escalation",
        "china_mofcom_export_controls_tariffs",
    }:
        return [[item] for item in items]
    if rule.key in {
        "us_dow_project_meridian_future_warfare",
        "us_dow_autonomous_warfare_execution",
        JETSON_EXPORT_RULE,
        "us_treasury_outbound_ai_robotics_enforcement",
        "us_dhs_deepseek_federal_civilian_exclusion",
        "us_treasury_coins_biotechnology_outbound_nprm",
        "us_fcc_hisilicon_first_component_enforcement",
        "us_fcc_intel_agv_one_year_waiver",
        "us_fcc_800mhz_uas_cellular_authorization",
        FCC_OPTICS_RULE,
        BIS_GPU_REMOTE_KEY,
        NDAA_KEY,
        supply_signals.RULE_KEY,
        "eu_china_hybrid_vehicle_safeguard",
        "eu_china_sector_import_safeguards",
        "china_mofcom_2026_technology_catalogue48",
        CHINA_ROBOT_RULE,
        CHINA_SUPPLY_RULE,
    }:
        grouped: dict[str, list[dict]] = {}
        for item in items:
            key = semantic_policy_event_key(item) or story_identity(item)
            grouped.setdefault(key, []).append(item)
        return list(grouped.values())
    return [items] if items else []


HEAT_LOCATION_LABELS = (
    ("south korea", "한국"),
    ("korea", "한국"),
    ("japan", "일본"),
    ("china", "중국"),
    ("india", "인도"),
    ("pakistan", "파키스탄"),
    ("bangladesh", "방글라데시"),
    ("vietnam", "베트남"),
    ("thailand", "태국"),
    ("philippines", "필리핀"),
    ("indonesia", "인도네시아"),
    ("australia", "호주"),
    ("united states", "미국"),
    ("u.s.", "미국"),
    ("usa", "미국"),
    ("mexico", "멕시코"),
    ("canada", "캐나다"),
    ("brazil", "브라질"),
    ("argentina", "아르헨티나"),
    ("spain", "스페인"),
    ("portugal", "포르투갈"),
    ("france", "프랑스"),
    ("italy", "이탈리아"),
    ("germany", "독일"),
    ("greece", "그리스"),
    ("turkey", "튀르키예"),
    ("uk", "영국"),
    ("britain", "영국"),
    ("europe", "유럽"),
    ("middle east", "중동"),
    ("global", "세계"),
    ("world", "세계"),
)

HEAT_SYSTEMIC_TERMS = (
    "record", "emergency", "state of emergency", "nationwide", "widespread", "across",
    "power", "electricity", "grid", "energy", "blackout", "outage", "demand",
    "crop", "agriculture", "food", "drought", "water", "insurance", "insured",
    "factory", "industrial", "transport", "rail", "airport", "port", "shipping",
)


def iran_hormuz_story_profile(title: str) -> dict[str, object] | None:
    """Render one escalation headline without mixing it with another wire story."""
    cleaned = clean_story_title(title)
    low = cleaned.lower()
    has_iran = "iran" in low or "iranian" in low or "tehran" in low
    has_action = any(term in low for term in ("attack", "attacks", "strike", "strikes", "targets", "retaliates", "hits", "standoff", "vessel", "tanker"))
    has_shipping_or_gulf = any(term in low for term in ("hormuz", "vessel", "tanker", "gulf", "uae", "bahrain"))
    if not (has_iran and has_action and has_shipping_or_gulf):
        return None
    if "civilian vessel" in low:
        title_ko = "호르무즈 민간선 피격 뒤 미군 이란 타격 보도: 유가·운임 리스크"
        core = "신뢰외신은 호르무즈 민간 선박 피격 뒤 미군이 이란을 타격했다고 보도했습니다. 핵심은 실제 통항 감소와 추가 보복 여부입니다."
    elif any(term in low for term in ("tanker", "uae", "bahrain")):
        title_ko = "미국·이란 공방과 호르무즈 유조선 위협 보도: 유가·운임 리스크"
        core = "신뢰외신은 미국의 이란 공격과 이란의 UAE 유조선·바레인 관련 대응을 보도했습니다. 호르무즈 통항과 유조선 안전이 직접 변수입니다."
    elif "gulf states" in low or "military assets" in low:
        title_ko = "미국의 이란 군사자산 타격·걸프국 긴장 보도: 유가·운임 리스크"
        core = "신뢰외신은 미국의 이란 군사자산 타격과 테헤란의 걸프국 대응을 보도했습니다. 확전이 유조선·에너지 인프라로 번지는지 확인해야 합니다."
    else:
        title_ko = "미국, 이란 추가 타격·호르무즈 긴장 고조 보도: 유가·운임 리스크"
        core = "신뢰외신은 미국의 이란 추가 타격과 호르무즈를 둘러싼 긴장 고조를 보도했습니다. 실제 상선 통항과 에너지 인프라 피해가 가격 변수입니다."
    return {
        "title": title_ko,
        "core": core,
        "investment": "통항 차질이나 유조선 피격이 이어지면 Brent·전쟁보험료·운임·원/달러가 먼저 반응하고, 정유·화학 원가와 해운·방산 수급이 뒤따를 수 있습니다.",
        "korea": "한국장에서는 정유·화학의 원가, 해운·항공의 운임·연료비, 방산과 환율 민감주만 확인합니다. 실제 통항 감소 전에는 테마 확장을 제한합니다.",
        "impacts": "매출·마진·현금흐름, 밸류에이션/할인율, 수급, 시간표",
        "paths": "지정학 리스크, 유가·운임, 원자재 비용, 환율",
        "sectors": "정유/화학, 해운, 항공/운송, 방산/지정학",
        "priced_in": "중간. 기존 중동 긴장은 반영됐지만, 유조선 위협·통항 차질이 새로 확인되면 단기 재평가가 가능합니다.",
        "counter": "공격·보복이 더 확산되지 않고 상선 통항이 유지되면 유가·운임 충격은 빠르게 되돌릴 수 있습니다.",
        "failure": "CENTCOM·해운사·보험사 후속, AIS 통항 감소, Brent·운임·원/달러 반응이 없으면 단발성 속보로 약화됩니다.",
    }


def heat_death_count(title: str) -> int | None:
    """Extract a count only when it is grammatically tied to deaths."""
    low = clean_story_title(title).lower()
    patterns = (
        r"(?:death toll|toll|deaths?|fatalities)\s+(?:rises?|reach(?:es)?|hits?|stands? at|of|to)?\s*(?:over|more than|at least|nearly|about)?\s*(\d[\d,]*)",
        r"(?:kills?|killed|claims?)\s+(?:over|more than|at least|nearly|about)?\s*(\d[\d,]*)",
        r"(?:over|more than|at least|nearly|about)?\s*(\d[\d,]*)\s+(?:people\s+)?(?:dead|deaths?|died|killed|fatalities)",
    )
    for pattern in patterns:
        match = re.search(pattern, low)
        if match:
            try:
                return int(match.group(1).replace(",", ""))
            except ValueError:
                return None
    return None


def is_heat_mortality_high_impact_title(title: str) -> bool:
    """Reject local or unspecific weather stories before rendering an alert."""
    low = clean_story_title(title).lower()
    is_heat = any(term in low for term in ("heatwave", "heat wave", "extreme heat", "record heat", "high temperatures", "hot weather"))
    is_mortality = any(term in low for term in ("death", "dead", "died", "kills", "killed", "claims", "fatalities", "death toll"))
    if not (is_heat and is_mortality):
        return False
    count = heat_death_count(title)
    return bool(any(term in low for term in HEAT_SYSTEMIC_TERMS) or (count is not None and count >= 25) or "dozens" in low or "hundreds" in low)


def heat_location_label(text: str) -> str:
    low = text.lower()
    for marker, label in HEAT_LOCATION_LABELS:
        if re.search(rf"(?<![a-z]){re.escape(marker)}(?![a-z])", low):
            return label
    return "해외"


def heat_mortality_story_profile(title: str) -> dict[str, object] | None:
    """Build a Korean summary solely from facts visible in one wire headline."""
    if not is_heat_mortality_high_impact_title(title):
        return None
    cleaned = clean_story_title(title)
    low = cleaned.lower()
    location = heat_location_label(low)
    count = heat_death_count(cleaned)
    count_text = f" {count:,}명" if count is not None else ""
    channels: list[str] = []
    if any(term in low for term in ("power", "electricity", "grid", "blackout", "outage", "demand", "energy")):
        channels.append("전력수요·전력망")
    if any(term in low for term in ("crop", "agriculture", "food", "drought", "water")):
        channels.append("식량·농산물")
    if any(term in low for term in ("insurance", "insured")):
        channels.append("보험손해")
    if any(term in low for term in ("factory", "industrial", "transport", "rail", "airport", "port", "shipping")):
        channels.append("물류·산업가동")
    channel_text = "·".join(channels[:2]) if channels else "기후 재난 확산"
    has_earnings_path = bool(channels)
    impacts = "매출·마진·현금흐름, 밸류에이션/할인율, 시간표" if has_earnings_path else "밸류에이션/할인율, 시간표"
    paths = ", ".join(channels[:3]) if channels else "기후 재난, 정책·보건 대응 시간표"
    sectors = "전력·LNG, 전력기기, 음식료·농산물 원가, 손해보험" if has_earnings_path else "전력·LNG, 음식료·농산물 원가, 손해보험"
    return {
        "title": f"{location}, 폭염 사망{count_text} 보도: {channel_text} 리스크 확인",
        "core": f"신뢰외신·국제기구가 {location} 폭염과 사망{count_text} 발생을 보도했습니다. 이 기사에서 직접 확인된 전이 경로는 {channel_text}입니다.",
        "investment": (
            f"{channel_text} 경로가 실제 수치로 확인되면 전력피크·에너지 비용·농산물 원가·보험손해 추정이 바뀔 수 있습니다."
            if has_earnings_path else
            "사망 보도만으로 즉시 실적을 단정하지 않습니다. 전력피크, 농산물 가격, 보험손해가 동행할 때만 이익 추정으로 연결합니다."
        ),
        "korea": "한국장 직접 영향은 제한적입니다. 냉방 전력수요, LNG·석탄, 농산물·음식료 원가, 손해보험 지표가 동행하는 종목군만 선별 확인합니다.",
        "impacts": impacts,
        "paths": paths,
        "sectors": sectors,
        "priced_in": "낮음~중간. 지역 재난 뉴스는 빠르게 반영되지만, 에너지·식량·보험 지표 전이 전에는 지속성이 낮습니다.",
        "counter": "사망자 수는 당국의 잠정 집계일 수 있고, 지역적 사건이면 글로벌 원가·수요 변수로 확대 해석하기 어렵습니다.",
        "failure": "공식 사망 집계·기상경보와 전력피크·LNG·농산물·보험손해 중 하나도 동행하지 않으면 지역 재난 뉴스로 분리합니다.",
    }


def trump_story_profile(title: str) -> dict[str, object] | None:
    """Return a source-faithful Korean profile for supported Trump headlines."""
    cleaned = clean_story_title(title)
    low = cleaned.lower()
    # SIF/AI 차르 단계 프로필은 제목의 의미 상태키를 사용한다.
    # 함수 내부에서 정의되지 않은 semantic_key를 참조하면 전체 정책 전달 검증이 중단된다.
    semantic_key = semantic_policy_event_key({"title": cleaned})
    common = {
        "priced_in": "낮음~중간. 대통령 발언은 즉시 반영될 수 있지만, 공식 문서나 실제 지표가 없으면 되돌림도 빠릅니다.",
        "counter": "대통령 발언만으로는 시행 주체, 적용 범위, 실제 이행 여부가 확정되지 않았습니다.",
    }
    if "hormuz" in low and "open" in low and any(term in low for term in ("commercial", "traffic", "shipping", "tanker")):
        return {
            **common,
            "revision": "trump-hormuz-open-ko-v2",
            "title": "트럼프, 호르무즈 해협 상업 통항 가능 발언: 유가·운임 리스크 완화 신호",
            "core": "Reuters는 트럼프가 호르무즈 해협이 상업 통항에 열려 있다고 말했다고 보도했습니다. 핵심은 발언이 아니라 실제 선박 통항 재개입니다.",
            "investment": "통항이 정상화되면 원유 공급 차질 우려, 해상 보험료, 우회 운항 비용이 낮아질 수 있습니다.",
            "korea": "항공·운송·화학은 비용 완화 가능성, 해운은 운임 정상화 압력입니다. 정유는 재고평가와 정제마진이 엇갈려 방향을 단정하지 않습니다.",
            "impacts": "매출·마진·현금흐름, 밸류에이션/할인율, 시간표",
            "paths": "유가·운임, 원자재 비용, 지정학 리스크, 정책 타임라인",
            "sectors": "항공/운송, 화학, 해운, 정유",
            "failure": "실제 AIS 통항, 전쟁보험료, Brent·운임이 정상화되지 않으면 발언성 재료로 끝납니다.",
        }
    if (
        "iran" in low
        and "russia" in low
        and "china" in low
        and "trust" in low
        and any(term in low for term in ("enable", "support", "back"))
    ):
        return {
            **common,
            "revision": "trump-russia-china-iran-support-ko-v1",
            "title": "트럼프, 러시아·중국이 이란 지원하지 않을 것으로 신뢰",
            "core": "트럼프는 러·중 지도자가 이란 지원을 막을 것으로 믿는다고 밝혔습니다.",
            "investment": "러·중의 실제 군사·경제 지원 여부가 대이란 제재와 중동 확전 위험을 바꿀 수 있습니다.",
            "korea": "정유·화학·해운·방산은 러·중의 후속 발표와 유가·운임 반응만 확인합니다.",
            "impacts": "밸류에이션/할인율, 수급, 시간표",
            "paths": "지정학 리스크, 제재, 유가·운임",
            "sectors": "정유/화학, 해운, 방산/지정학",
            "failure": "러·중 후속 발표와 제재·유가·운임 변화가 없으면 발언성 재료로 끝납니다.",
        }
    if (
        "iran" in low
        and "houthi" in low
        and "red sea" in low
        and any(term in low for term in ("punish", "punishment", "vow"))
    ):
        oil_suffix = "했고 유가는 100달러를 넘었습니다." if re.search(r"(?:\$|usd\s*)?100", low) else "했습니다."
        return {
            **common,
            "revision": "trump-iran-houthi-red-sea-ko-v1",
            "title": "트럼프, 후티 홍해 공격 관련 이란 응징 경고",
            "core": f"트럼프는 후티 공격 배후 이란을 경고{oil_suffix}",
            "investment": "홍해 공격과 대이란 보복이 이어지면 유가·운임·전쟁보험료가 오를 수 있습니다.",
            "korea": "정유·화학 원가, 해운·항공 운임, 방산과 원/달러 반응만 확인합니다.",
            "impacts": "매출·마진·현금흐름, 밸류에이션/할인율, 수급, 시간표",
            "paths": "지정학 리스크, 유가·운임, 환율",
            "sectors": "정유/화학, 해운, 항공/운송, 방산/지정학",
            "failure": "추가 공격·보복과 유가·운임 반응이 없으면 단발성 경고로 끝납니다.",
        }
    if (
        ("iran" in low or "이란" in low)
        and "reached out" in low
        and any(term in low for term in ("new agreement", "new deal", "새 합의"))
    ):
        return {
            **common,
            "revision": "trump-iran-new-agreement-ko-v1",
            "title": "트럼프, 이란의 새 합의 요청 연락 공개: 협상 재개 가능성",
            "core": "트럼프는 이란이 새 합의를 원해 미국에 연락했다고 밝혔고, 협상 조건은 미정입니다.",
            "investment": "협상 진전은 유가·운임·원/달러 위험프리미엄을 낮출 수 있습니다.",
            "korea": "정유·화학 원가, 해운, 항공·운송, 방산·환율 민감주만 선별 확인합니다.",
            "impacts": "매출·마진·현금흐름, 밸류에이션/할인율, 시간표",
            "paths": "지정학 리스크, 유가·운임, 환율, 정책 타임라인",
            "sectors": "정유/화학, 해운, 항공/운송, 방산/지정학",
            "failure": "공식 협상 일정, 통항 정상화, 유가·운임·환율 반응이 없으면 단발성 발언으로 약화됩니다.",
        }
    if (
        "iran" in low
        and any(term in low for term in ("hold off", "held off", "pause", "delay"))
        and any(term in low for term in ("attack", "strike"))
        and any(term in low for term in ("deal", "agreement"))
    ):
        return {
            **common,
            "revision": "trump-iran-attack-holdoff-deal-ko-v1",
            "title": "트럼프, 신속한 합의 기대하며 이란 추가 공격 보류",
            "core": "트럼프는 신속한 합의를 기대해 이란 추가 공격을 보류했습니다. 조건부 유예입니다.",
            "investment": "추가 공격 유예는 중동 위험프리미엄을 낮출 수 있지만 합의가 지연되면 재공격 위험이 남습니다.",
            "korea": "정유·화학 원가, 해운·항공 운임, 방산과 원/달러 반응을 함께 확인합니다.",
            "impacts": "매출·마진·현금흐름, 밸류에이션/할인율, 수급, 시간표",
            "paths": "지정학 리스크, 유가·운임, 환율, 정책 타임라인",
            "sectors": "정유/화학, 해운, 항공/운송, 방산/지정학",
            "failure": "신속한 합의나 공식 협상 일정이 확인되지 않고 추가 공격이 재개되면 완화 재료가 소멸합니다.",
        }
    if ("iran" in low or "이란" in low) and any(term in low for term in ("negot", "talk", "deal", "contact", "reached out", "agreement", "협상", "연락")):
        return {
            **common,
            "title": "트럼프, 이란 협상 재개 발언: 중동 위험프리미엄 완화 가능성",
            "core": "트럼프가 이란과의 협상·접촉 가능성을 언급한 보도입니다. 협상 재개가 실제 합의나 통항 정상화로 이어지는지가 핵심입니다.",
            "investment": "협상 진전은 유가·운임·원/달러 위험프리미엄을 낮출 수 있지만, 공식 합의 전에는 변동성이 큽니다.",
            "korea": "정유·화학 원가, 해운, 항공·운송, 방산·환율 민감주만 선별 확인합니다.",
            "impacts": "매출·마진·현금흐름, 밸류에이션/할인율, 시간표",
            "paths": "지정학 리스크, 유가·운임, 환율, 정책 타임라인",
            "sectors": "정유/화학, 해운, 항공/운송, 방산/지정학",
            "failure": "공식 협상 일정, 통항 정상화, 유가·운임·환율 반응이 없으면 단발성 발언으로 약화됩니다.",
        }
    if "iran" in low and any(term in low for term in ("over", "end", "conflict", "strike", "attack", "war", "ceasefire")):
        return {
            **common,
            "title": "트럼프, 이란 충돌·휴전 관련 발언: 유가·운임 재상승 리스크",
            "core": "트럼프의 이란 충돌·휴전 관련 발언으로 중동 긴장과 호르무즈 통항 위험이 다시 가격 변수로 부각된 보도입니다.",
            "investment": "긴장 고조는 유가, 전쟁보험료, 해운 운임과 방산 수요를 밀어 올리고 원/달러 위험프리미엄을 높일 수 있습니다.",
            "korea": "정유·화학 원가, 해운, 방산, 환율 민감주를 보되 실제 선박 피격·통항 감소가 없으면 테마성 반응으로 제한합니다.",
            "impacts": "매출·마진·현금흐름, 밸류에이션/할인율, 수급, 시간표",
            "paths": "지정학 리스크, 유가·운임, 환율, 정책 타임라인",
            "sectors": "정유/화학, 해운, 방산/지정학, 환율 민감주",
            "failure": "국방부·CENTCOM 후속, 통항 감소, 유가·운임·환율 반응이 없으면 단발성 충돌로 약화됩니다.",
        }
    if "tariff" in low or "tariffs" in low:
        return {
            **common,
            "title": "트럼프, 관세 관련 발언: 수출주·공급망 정책 리스크",
            "core": "트럼프의 관세 관련 발언으로 대상 국가·품목·시행일에 대한 정책 불확실성이 커진 보도입니다.",
            "investment": "관세가 실제화되면 가격경쟁력, 마진, 공급망 재편과 수출 주문이 바뀔 수 있습니다.",
            "korea": "대미 수출 비중과 품목 노출이 확인되는 자동차·철강·가전·배터리·반도체만 선별 확인합니다.",
            "impacts": "매출·마진·현금흐름, 수급, 시간표",
            "paths": "무역규제, 공급망, 정책 타임라인",
            "sectors": "관세 민감 수출주, 물류/공급망",
            "failure": "대상국·품목·세율·시행일과 한국 기업 노출이 확인되지 않으면 발언성 재료로 끝납니다.",
        }
    if semantic_key.startswith("us-trump-super-intelligence-force-"):
        if semantic_key == "us-trump-super-intelligence-force-established-2026-10-04":
            return {
                **common,
                "revision": "trump-ai-force-czar-sif-ko-v1",
                "event_date": "2026년 10월 4일",
                "title": "트럼프, Super Intelligence Force 창설 발표",
                "core": "트럼프가 연방정부의 초지능 대응을 조율하는 Super Intelligence Force(SIF) 창설과 지도부 구성을 발표했습니다.",
                "stage": "대통령 공식 발표·조직 구성 단계 — 공개된 행정명령·법정 권한·독립 예산·상근 인력 규모는 아직 별도 확인이 필요합니다.",
                "actual_bullets": [
                    "Jay Clayton 국가정보국장이 주도하고 Andrew Ferguson FTC 위원장, Emil Michael 국방부 연구·공학 차관 겸 CTO, Scott Kupor OPM 처장이 함께 이끕니다.",
                    "소비자·공익단체·종교단체·핵심 인프라 제공업체·초지능 기업과 연방정부 간 협력·소통을 조율한다고 발표했습니다.",
                    "태스크포스는 대통령과 Susie Wiles 백악관 비서실장에게 보고하는 구조로 발표됐습니다.",
                ],
                "actual": "기존 AI Force·AI 차르 구상이 실명 지도부와 부처 간 조정 구조를 갖춘 SIF 발표 단계로 구체화됐습니다.",
                "timeline": "2026년 9월 19일 AI Force·AI 차르 구상 → 9월 29일 White House Accord on Super Intelligence → 10월 4일 SIF 지도부·조정 역할 발표 → 공식 권한·예산·보고서·조달 후속 확인",
                "why": "정보·소비자보호·국방기술·연방인사 기능이 한 정책축에 묶이면서 미국 AI 정책의 조정 창구가 구체화됐다는 점이 핵심입니다.",
                "next": "백악관·연방관보의 공식 창설 문서, 행정명령·대통령각서·헌장, 120일 보고서 원문과 제출기한, 예산·상근 인력, 정부 AI 조달·감사·모델 평가 권한, FTC·ODNI·국방부·OPM 후속 조치",
                "investment": "현재 특정 기업의 신규 확정 매출은 없습니다. 실제 투자 재료는 SIF가 정부 AI 조달, 모델 평가·감사, 사이버보안, 데이터센터·전력 인프라 기준을 구체화할 때 발생합니다.",
                "korea": "한국 기업은 HBM·서버·전력 인프라·보안 분야에서 미국 정부 조달이나 미국 AI 기업의 설비투자 증가가 실제 수주·매출로 연결될 때만 직접 수혜로 분류합니다.",
                "headwind": "법적 권한·예산·집행수단이 약하면 조정기구에 머물 수 있고, FTC·정보기관·국방부 간 권한 중첩과 업계 자율규제 의존이 실행 속도를 낮출 수 있습니다.",
                "scope_note": "Truth Social 발표와 복수 보도에서 창설·지도부는 확인되지만, 공개된 행정명령·법률·독립 예산을 확인하기 전까지 규제기관이나 신규 독립기관으로 확대 해석하지 않습니다.",
                "impacts": "시간표, 할인율, 향후 매출·마진·현금흐름",
                "paths": "AI 정책 지휘체계, 모델 평가·감사, 정부 AI 조달, 사이버·핵심 인프라, 데이터센터 CAPEX",
                "sectors": "반도체/AI, 클라우드/보안 AI, 데이터센터 전력 인프라, 국방 AI",
                "priced_in": "정책 기대는 반영될 수 있으나 기업별 계약·예산·조달이 없어 직접 실적 반영은 아직 미확정입니다.",
                "counter": "SIF가 기존 기관을 조율하는 비상설 협의체에 그치고 별도 집행권·예산·조달권을 갖지 않을 수 있습니다.",
                "failure": "공식 권한 문서·예산·보고서·부처별 집행조치가 뒤따르지 않으면 정책 지휘체계 뉴스로 남고 직접 매출 연결은 제한됩니다.",
            }
        stage_map = {
            "us-trump-super-intelligence-force-authority": ("SIF 법적 권한·공식 근거 변화", "행정명령·대통령각서·헌장·법률 등 공식 권한 근거가 새로 확인된 단계입니다."),
            "us-trump-super-intelligence-force-funding": ("SIF 예산·인력 집행 변화", "SIF에 연결된 예산·인력·집행 자원이 구체화된 단계입니다."),
            "us-trump-super-intelligence-force-report": ("SIF 최종 보고서·권고 공개", "SIF의 공식 보고서·권고가 공개·제출된 단계입니다."),
        }
        t, core = stage_map.get(semantic_key, ("SIF 후속 변화", "SIF 관련 후속 정책 단계가 변했습니다."))
        return {
            **common,
            "revision": "trump-ai-force-czar-sif-followup-ko-v1",
            "title": t,
            "core": core,
            "stage": "후속 공식화·집행 단계 — 실제 문서의 권한·예산·조달 범위를 원문 기준으로 확인합니다.",
            "actual": "SIF 창설 발표 이후 권한·예산·보고서 가운데 하나가 새로운 공식 단계로 이동한 사건입니다.",
            "timeline": "SIF 창설 발표 → 권한·예산·보고서 → 부처별 규칙·조달·감사·모델 평가 집행",
            "why": "이 단계부터 단순 조직 발표가 실제 규제·조달·인프라 수요 변화로 전환될 수 있습니다.",
            "next": "공식 문서번호, 법적 근거, 예산·인원, 적용 기관, 대상 기업·모델, 조달금액, 시행일·보고기한",
            "investment": "확정된 조달·규제·평가 의무만 기업 실적과 비용에 직접 연결하고, 권고·자율협약은 별도로 분리합니다.",
            "korea": "한국 기업은 미국 정부 조달·AI 인프라 CAPEX·보안평가 의무의 실제 수주·비용 연결이 확인될 때만 직접 영향으로 봅니다.",
            "headwind": "권고의 비구속성, 예산 미확정, 기관 간 권한 중첩, 소송·의회 견제가 실행 지연 요인입니다.",
            "scope_note": "SIF 후속 문서와 9월 29일 자율협약을 서로 같은 법적 효력으로 취급하지 않습니다.",
            "impacts": "돈 버는 능력, 할인율, 수급, 시간표",
            "paths": "법적 권한, 예산, 조달, 모델 평가·감사, 핵심 인프라",
            "sectors": "반도체/AI, 클라우드/보안 AI, 데이터센터 전력 인프라, 국방 AI",
            "priced_in": "문서 강제력과 집행 규모에 따라 달라집니다.",
            "counter": "공식화가 약하거나 기존 기관 업무 재정리에 그치면 신규 시장 규모가 제한됩니다.",
            "failure": "구체적 예산·조달·규제·평가 일정이 없으면 기업 실적 재평가로 이어지기 어렵습니다.",
        }

    if any(term in low for term in ("ai adviser", "ai advisor", "ai czar", "ai force", "super intelligence force", "superintelligence force")):
        future_language = any(
            term in low
            for term in (
                "will appoint", "will name", "will create", "plans to", "plan to",
                "without providing details", "intends to",
            )
        )
        appointment_language = any(
            term in low
            for term in ("appoints", "appointed", "names", "named")
        ) and not future_language
        formalization_language = any(
            term in low
            for term in ("executive order", "signs", "creates", "establishes", "launches")
        ) and not future_language

        if appointment_language:
            ai_title = "트럼프, 신임 AI 차르 임명: AI 정책 지휘체계 구체화"
            ai_core = "트럼프가 신임 AI 차르 인선을 확정했습니다."
            ai_stage = "인선 확정 단계 — 소속기관·법적 권한·예산·조달권은 후속 공식문서로 확인해야 합니다."
            ai_actual = "AI 정책 총괄 인선이 발표 단계에서 실제 인선 단계로 넘어간 변화입니다."
            ai_timeline = "2026년 9월 19일 AI Force·신임 AI 차르 구상 발표 → 신임 AI 차르 인선 확정 → 조직·권한·예산 문서 확인 단계"
        elif formalization_language:
            ai_title = "트럼프, AI Force 공식화 후속: 조직·권한 문서 확인 단계"
            ai_core = "AI Force 구상이 공식 정책문서 단계로 진전됐습니다."
            ai_stage = "공식화 단계 — 문서에 적힌 소속·권한·예산·조달 범위를 원문 기준으로 확인해야 합니다."
            ai_actual = "단순 구상 발표를 넘어 AI Force의 실제 정부 조직·집행체계가 만들어지는지 확인하는 단계입니다."
            ai_timeline = "2026년 9월 19일 구상 발표 → 후속 공식 정책문서 → 조직·권한·예산·조달 집행 확인"
        else:
            ai_title = "트럼프, AI Force 창설·신임 AI 차르 임명 예고"
            ai_core = "트럼프가 AI Force 창설과 신임 AI 차르 임명을 예고했습니다."
            ai_stage = "대통령 발표 단계 — 공식 행정명령·조직도·예산·임명자는 아직 공개되지 않았습니다."
            ai_actual = "미국 정부의 AI 정책을 총괄할 새 AI 차르를 두고 AI Force를 만들겠다는 구상입니다."
            ai_timeline = "2026년 9월 19일 발표 → 2026년 9월 20일 베선트·허리펑 AI 안보·무역 회담 → 2026년 9월 24일 트럼프·시진핑 정상회담 일정"

        return {
            **common,
            "revision": "trump-ai-force-czar-ko-v3",
            "event_date": "2026년 9월 19일" if not appointment_language and not formalization_language else "",
            "title": ai_title,
            "core": ai_core,
            "stage": ai_stage,
            "actual": ai_actual,
            "timeline": ai_timeline,
            "why": "사람→조직→권한→예산→정부 AI 조달로 이어질 수 있는 새로운 AI 정책 지휘체계 신호입니다.",
            "next": "신임 AI 차르 실명·권한, AI Force 소속·법적 근거, 행정명령·대통령각서, 예산·인원·정부 AI 조달, 미중 AI 협의 결과",
            "investment": "현재 신규 확정 매출은 없으며, 예산·조달이 붙을 때 GPU·클라우드·보안 AI·데이터센터 전력 인프라로 실제 수요가 연결될 수 있습니다.",
            "korea": "한국장에서는 삼성전자·SK하이닉스 HBM과 AI 서버·전력 인프라 중 미국 정부 조달·하이퍼스케일러 CAPEX에 실제 연결되는 노출만 확인합니다.",
            "impacts": "매출·마진·현금흐름, 수급, 시간표",
            "paths": "정책 지휘체계, 정부 AI 조달, AI 인프라 CAPEX, 미중 기술경쟁",
            "sectors": "반도체/AI, 클라우드/보안 AI, 데이터센터 전력 인프라",
            "failure": "행정명령·대통령각서, 인선, 예산·조달 공고 중 하나도 뒤따르지 않으면 조직명 제안 수준에서 끝납니다.",
        }
    if (
        "semiconductor" in low
        or re.search(r"\bchips?\b", low)
        or re.search(r"\bai\b", low)
        or "artificial intelligence" in low
        or "data center" in low
    ):
        return {
            **common,
            "title": "트럼프, 반도체·AI 관련 발언: 수출통제·AI 투자 정책 신호",
            "core": "트럼프가 반도체·AI·데이터센터 관련 정책 방향을 언급한 보도입니다. 실제 수출통제·보조금·전력 인허가 문서가 뒤따르는지가 중요합니다.",
            "investment": "고객사 CAPEX, AI 인프라 발주, 수출통제 범위가 바뀌면 반도체 매출과 밸류체인 주문 기대가 달라집니다.",
            "korea": "삼성전자·SK하이닉스와 HBM·장비·소재, 데이터센터 전력 인프라 중 직접 노출이 확인되는 종목만 봅니다.",
            "impacts": "매출·마진·현금흐름, 수급, 시간표",
            "paths": "수출통제, 공급망, CAPEX, 정책 타임라인",
            "sectors": "반도체/AI, 데이터센터 전력 인프라",
            "failure": "부처 공고, 적용 품목, 고객 CAPEX·수주 반응이 없으면 기대감 재료로 약화됩니다.",
        }
    if (
        "strong dollar" in low
        and any(term in low for term in ("weaker", "weak dollar"))
    ):
        return {
            **common,
            "revision": "trump-strong-weaker-dollar-ko-v1",
            "title": "트럼프, 강달러 선호에도 약달러 수익 효과 강조",
            "core": "트럼프는 강달러를 선호하지만 약달러가 수익에 유리하다고 말했습니다.",
            "investment": "미국채 금리와 달러가 움직이면 성장주 할인율, 원/달러, 외국인 수급이 먼저 반응할 수 있습니다.",
            "korea": "원/달러, 외국인 현물·선물 수급, 반도체·수출주와 고밸류 성장주를 함께 확인합니다.",
            "impacts": "밸류에이션/할인율, 수급",
            "paths": "금리, 환율, 외국인 수급",
            "sectors": "금리·환율 민감주, 수출주, 성장주",
            "failure": "미국채 금리·DXY·원/달러·외국인 수급이 동행하지 않으면 발언성 변동으로 끝납니다.",
        }
    if "value of the dollar" in low and any(term in low for term in ("great", "good", "strong")):
        return {
            **common,
            "revision": "trump-dollar-value-ko-v1",
            "title": "트럼프, 달러 가치 긍정 평가",
            "core": "트럼프는 달러 가치를 긍정적으로 평가했다고 밝혔습니다.",
            "investment": "달러 방향은 원/달러와 외국인 수급, 수출주 환산 실적에 영향을 줄 수 있습니다.",
            "korea": "원/달러, 외국인 현물·선물 수급과 수출주만 확인합니다.",
            "impacts": "밸류에이션/할인율, 수급",
            "paths": "환율, 외국인 수급",
            "sectors": "환율 민감주, 수출주",
            "failure": "DXY·원/달러·외국인 수급이 동행하지 않으면 발언성 변동으로 끝납니다.",
        }
    high_rate_match = re.search(
        r"(?:interest\s+)?rate(?:s|\s+is|\s+are)?\s+(?:is\s+|are\s+)?(?:at\s+least\s+)?"
        r"(\d+(?:\.\d+)?)\s+(?:percentage\s+)?points?\s+too\s+high",
        low,
    )
    if high_rate_match:
        points = high_rate_match.group(1)
        return {
            **common,
            "revision": "trump-rates-too-high-ko-v1",
            "title": f"트럼프, 미국 금리 {points}%p 이상 과도하다고 주장",
            "core": f"트럼프는 미국 금리가 최소 {points}%p 높다며 인하를 요구했습니다.",
            "investment": "정책 압박이 국채금리와 달러를 움직이면 성장주 할인율과 원/달러가 반응할 수 있습니다.",
            "korea": "원/달러, 외국인 수급과 고밸류 성장주만 확인합니다.",
            "impacts": "밸류에이션/할인율, 수급",
            "paths": "금리, 환율, 외국인 수급",
            "sectors": "금리·환율 민감주, 성장주",
            "failure": "연준 반응과 미국채 금리·DXY 변화가 없으면 발언성 재료로 끝납니다.",
        }
    if any(
        term in low
        for term in (
            "cut interest rates",
            "cut rates",
            "lower interest rates",
            "lower rates",
            "rate cut",
            "rates should be lower",
            "may cut interest rates",
        )
    ):
        chair = "연준 의장이 " if any(term in low for term in ("fed chair", "chair may", "chairman")) else ""
        return {
            **common,
            "revision": "trump-rate-cut-ko-v1",
            "title": "트럼프, 연준 금리 인하 필요성 강조",
            "core": f"트럼프는 {chair}금리 인하에 나서야 한다고 말했습니다.",
            "investment": "정책 압박이 국채금리와 달러를 움직이면 성장주 할인율과 원/달러가 반응할 수 있습니다.",
            "korea": "원/달러, 외국인 수급과 고밸류 성장주만 확인합니다.",
            "impacts": "밸류에이션/할인율, 수급",
            "paths": "금리, 환율, 외국인 수급",
            "sectors": "금리·환율 민감주, 성장주",
            "failure": "연준 반응과 미국채 금리·DXY 변화가 없으면 발언성 재료로 끝납니다.",
        }
    if any(term in low for term in ("rate hike", "raise interest rates", "higher interest rates")):
        return {
            **common,
            "revision": "trump-rate-hike-ko-v1",
            "title": "트럼프, 연준 금리 인상 가능성 언급",
            "core": "트럼프는 연준의 금리 인상 가능성에 관한 입장을 밝혔습니다.",
            "investment": "금리 인상 기대는 국채금리와 달러, 성장주 할인율을 높일 수 있습니다.",
            "korea": "원/달러, 외국인 수급과 고밸류 성장주만 확인합니다.",
            "impacts": "밸류에이션/할인율, 수급",
            "paths": "금리, 환율, 외국인 수급",
            "sectors": "금리·환율 민감주, 성장주",
            "failure": "연준 반응과 미국채 금리·DXY 변화가 없으면 발언성 재료로 끝납니다.",
        }
    if "south korea" in low or "usfk" in low or "burden sharing" in low:
        return {
            **common,
            "title": "트럼프, 한국·주한미군·방위비 관련 발언: 지정학·방산 변수",
            "core": "트럼프가 한국, 주한미군 또는 방위비와 관련한 정책 방향을 언급한 보도입니다.",
            "investment": "실제 협상 요구나 주둔 조정은 지정학 위험프리미엄과 방산 수요 기대를 바꿀 수 있습니다.",
            "korea": "K-방산과 지정학 민감주를 보되, 구체 협상안·예산·주둔 계획 전에는 실적 연결을 단정하지 않습니다.",
            "impacts": "밸류에이션/할인율, 수급, 시간표",
            "paths": "지정학 리스크, 방산 수요, 정책 타임라인",
            "sectors": "방산/지정학",
            "failure": "한미 공동발표, 방위비 협상안, 주둔·조달 계획이 없으면 정치 발언으로 약화됩니다.",
        }
    if "nato" in low or "allies" in low:
        return {
            **common,
            "title": "트럼프, NATO·방위비 관련 발언: 방산 수요·동맹 리스크",
            "core": "트럼프의 NATO·동맹국 방위비 관련 발언으로 방산 조달과 동맹 정책의 불확실성이 부각된 보도입니다.",
            "investment": "방위비 확대가 예산·조달로 이어질 때만 방산 매출과 수주 가시성이 실제로 바뀝니다.",
            "korea": "K-방산은 미국·유럽 조달, 폴란드 등 수출계약의 후속 예산·서명 여부를 중심으로 확인합니다.",
            "impacts": "매출·마진·현금흐름, 수급, 시간표",
            "paths": "방산 수요, 정책 타임라인, 계약 가시성",
            "sectors": "방산/지정학",
            "failure": "예산·조달 공고·계약 서명이 없으면 방산 테마 수급으로 끝납니다.",
        }
    # A reference to Russian origin in an unrelated third-country story
    # is not evidence of a change in Russia-Ukraine talks or sanctions.
    if (re.search(r"\b(?:ukraine|ukrainian|zelensk(?:y|yy|iy))\b", low)
            and re.search(r"\b(?:russia|russian|putin|moscow)\b", low)
            and re.search(r"\b(?:sanctions?|cease[ -]?fire|peace (?:talks|deal|plan|negotiations))\b", low)):
        return {
            **common,
            "title": "트럼프, 우크라이나·러시아 관련 발언: 제재·전쟁 시간표 변수",
            "core": "트럼프의 우크라이나·러시아 발언으로 제재·휴전 시간표가 다시 변수로 부각됐습니다.",
            "investment": "제재·휴전의 실제 진전 여부는 에너지·원자재 가격과 방산 수요 기대를 바꿀 수 있습니다.",
            "korea": "방산·에너지·해운만 직접 확인하며, 공식 협상문·제재 변경 전에는 테마 확장을 제한합니다.",
            "impacts": "밸류에이션/할인율, 수급, 시간표",
            "paths": "지정학 리스크, 제재, 정책 타임라인",
            "sectors": "방산/지정학, 에너지/해운",
            "failure": "공식 협상·제재 문서와 원자재·방산 반응이 없으면 발언성 재료로 약화됩니다.",
        }
    return None


def korean_trump_story_title(title: str) -> str:
    profile = trump_story_profile(title)
    return str((profile or {}).get("title") or "트럼프 직접 발언: 세부 내용 확인 필요")


def with_china_robot_scope(profile: dict[str, object], item: dict) -> dict[str, object]:
    facts = list(profile.get("actual_bullets") or [])
    if item.get("china_robot_scope_verified") is True:
        key = semantic_policy_event_key(item)
        if key == CHINA_ROBOT_EVENT:
            facts = []
        elif key == CHINA_ROBOT_CONTEXT:
            facts = facts[:1]
        profile["actual_bullets"] = china_robot_scope_bullets() + facts
    else:
        profile["actual_bullets"] = ["세부 성능·소프트웨어·기술 범위는 공식 본문 재확인 필요."] + facts
    return profile


def item_story_profile(rule: StoryRule, items: list[dict]) -> dict[str, object] | None:
    if not items:
        return None
    if rule.key == supply_signals.RULE_KEY and semantic_policy_event_key(items[0]).startswith("supply:"):
        return items[0]["supply_profile"]
    octg_facts = items[0].get("korea_octg_ad_review_facts")
    if (
        rule.key == "global_korea_policy_shock_broad"
        and semantic_policy_event_key(items[0]) == KOREA_OCTG_AD_REVIEW_EVENT
        and isinstance(octg_facts, dict)
    ):
        margins = octg_facts["margins"]
        rescinded = [str(name) for name in octg_facts["rescinded_companies"]]
        rescinded_groups = [
            " · ".join(rescinded[start:start + 3])
            for start in range(0, len(rescinded), 3)
        ]
        return {
            "title": "미 상무부, 한국산 유정용 강관(OCTG) 반덤핑 행정재심 예비결과",
            "core": (
                "미 상무부가 특정 한국산 OCTG의 반덤핑 행정재심 예비결과를 발표했습니다. "
                "마진은 최종 확정 전이며, 신규 조사나 상계관세(CVD) 결정은 아닙니다."
            ),
            "stage": "연방관보 원문 확인 · 행정재심 예비결과 · 최종결과 전",
            "event_date": "2026년 12월 8일",
            "event_date_label": "연방관보 게재일 (미국 현지)",
            "actual_bullets": [
                (
                    f"검토기간은 {octg_facts['review_period']}이며, 예비 가중평균 덤핑마진은 "
                    f"ILJIN Steel {margins['ILJIN']}%, SeAH Steel {margins['SeAH']}%, "
                    f"개별심사 미선정 업체 {margins['non_examined']}%입니다."
                ),
            ],
            "rescission_bullets": [
                *rescinded_groups,
                "재심 가능한 미청산 보류 수입건이 없어 절차가 철회됐으며, 검토기간 수입건은 수입 당시 현금예치율로 정산합니다.",
            ],
            "deposit_bullets": [
                (
                    "이번 재심 대상 회사의 새 현금예치율은 최종결과 게재일(당일 포함)부터 미국에 수입 통관되는 대상 선적분에 적용됩니다. "
                    "최종 덤핑마진이 0.50% 미만이면 예치율은 0%입니다."
                ),
                "이번 재심 대상이 아니더라도 과거 조사·재심에 참여한 회사는 가장 최근 참여 구간의 회사별 예치율을 유지합니다.",
                "수출업체는 이번 재심·원조사 대상이 아니지만 제조업체가 대상이면 해당 제조업체의 최근 구간 요율을 적용합니다.",
                f"위 기준으로 별도 요율이 정해지지 않은 그 밖의 제조·수출업체에는 {octg_facts['all_other_rate']}% 기타율을 적용합니다.",
            ],
            "timeline_items": [
                "2025년 12월 8일 행정재심 개시 · 2026년 12월 8일 예비결과 게재",
                "공청회 신청 기한: 게재 후 30일 이내",
                "ILJIN 제출자료 검증 후 마지막 검증보고서 발행일부터 7일 이내 본안 의견서, 그 제출기한부터 5일 이내 반박서면 제출",
                "최종결과 발표일: 미공표",
                "9개사 재심 철회 정산지시는 공고 게재 후 35일이 지나기 전에는 불가 · 나머지 정산지시는 최종결과 게재 후 35일이 지나기 전에는 불가",
            ],
            "scope_note": (
                "대상은 한국산 특정 유정용 강관(OCTG)과 해당 재심 업체에 한정됩니다. 한국산 전체 철강·전체 수출이나 다른 강관 품목으로 확대 적용할 수 없습니다."
            ),
            "next": (
                "최종 덤핑마진·게재일, 업체별 현금예치율과 CBP 정산 지시를 확인합니다."
            ),
            "investment": (
                "미국향 유정용 강관 수출의 업체별 가격경쟁력·관세 정산에 관련되지만, "
                "예비결과 단계이므로 현금흐름 영향은 최종률과 수입자별 정산에서 확정됩니다."
            ),
            "korea": (
                "직접 노출은 OCTG 생산·수출 및 해당 기간 수입자에 한정됩니다. "
                "공고상 업체별 결과를 전체 철강업체나 다른 강관 품목에 확대 적용하지 않습니다."
            ),
            "impacts": "수출가격·덤핑마진·관세 정산·현금예치 시점",
            "paths": "ILJIN 검증 → 의견서·공청회 → 최종결과 → CBP 정산·현금예치",
            "sectors": "유정용 강관(OCTG)·미국향 철강 수출",
            "priced_in": "시장 반영 여부 확인 불가. 예비결과 공개 후 업체별 주가·수출 영향도 별도 확인이 필요합니다.",
            "counter": (
                "예비마진은 바뀔 수 있습니다. SeAH의 예비 0%와 ILJIN·미개별심사 업체의 1.22%는 "
                "최종률이나 현재 신규 현금예치율을 뜻하지 않습니다."
            ),
            "failure": "최종결과에서 마진이 달라지거나 미국향 대상 물량이 제한적이면 실적 영향은 줄어듭니다.",
            "secondary_source": (
                "문서번호 2026-24848 · docket A-580-870 · 91 FR 80159–80162"
            ),
        }
    supply_event = semantic_policy_event_key(items[0]) if rule.key == CHINA_SUPPLY_RULE else ""
    if supply_event in CHINA_SUPPLY_CASES:
        profile = china_supply_story_profile(supply_event)
        if supply_event == ROBOT_MARKET_EVENT and profile:
            return with_china_robot_scope(profile, items[0])
        return profile
    if rule.key == CHINA_ROBOT_RULE and semantic_policy_event_key(items[0]) == CHINA_ROBOT_CONTEXT:
        published = parse_kst_iso(str(items[0].get("published_kst") or ""))
        report_date = f"{published.year}년 {published.month}월 {published.day}일" if published else "보도일 확인 불가"
        profile = {
            "title": "중국 로봇 수출허가제, 테슬라 공급망 영향 가능성 보도",
            "core": "중국 로봇 수출허가제가 테슬라 옵티머스 공급망에 영향을 줄 가능성이 보도됐습니다.",
            "stage": "기존 제63호 공고의 공급망 관련 후속 보도이며 새 규제 발표가 아닙니다.",
            "event_date": "2026년 11월 30일", "event_date_label": "공고일 (중국 현지)",
            "show_publication_date": True,
            "actual_bullets": [
                "ZDNet Korea가 인용한 Ars Technica는 옵티머스가 중국산 부품에 의존해 조달 부담이 생길 가능성을 보도했습니다.",
                "중국은 성능 기준에 해당하는 일부 보행 로봇·전용 관절과 별도 지정 소프트웨어·기술에 수출허가를 요구합니다.",
                "공고는 일괄 수출금지가 아닙니다. 통제품으로 결합할 수 없는 외다리·두다리 완제품 예외를 소프트웨어·기술에 확대하면 안 됩니다.",
            ],
            "timeline": f"2026년 11월 30일 중국 제63호 공고 → {report_date} 공급망 영향 보도 → 2026년 12월 29일 시행 예정",
            "scope_note": "테슬라의 실제 부품별 통제 대상 여부·허가 거부·생산 차질은 확인되지 않았습니다.",
            "secondary_source": f'<a href="{CHINA_ROBOT_URL}">중국 상무부 제63호 공고</a>',
            "next": "중국의 후속 정정·허가와 테슬라 및 부품업체의 실제 공급·납기 발표를 확인합니다.",
            "investment": rule.point, "priced_in": "시장 반영 여부 확인 불가.",
            "counter": rule.counter, "failure": "기업별 실제 영향은 확인 전입니다.",
            "impacts": rule.impacts, "paths": rule.paths, "sectors": rule.sectors,
        }
        return with_china_robot_scope(profile, items[0])
    if rule.key == CHINA_ROBOT_RULE and semantic_policy_event_key(items[0]) == CHINA_ROBOT_EVENT:
        profile = {
            "title": rule.title, "core": rule.core,
            "stage": "2026년 11월 30일 공식 공고, 12월 29일 시행 예정.",
            "event_date": "2026년 11월 30일", "event_date_label": "공고일 (중국 현지)",
            "actual_bullets": [
                "성능 기준을 충족하는 보행형·바퀴결합형 로봇은 시행일부터 수출 전 허가가 필요합니다.",
                "해당 완제품 전용 일체형 관절은 최대 토크 200N·m 초과와 토크 밀도 100N·m/kg 초과를 모두 충족할 때 대상입니다.",
                "모든 유형의 보행 로봇 전용 운영·시뮬레이션·클라우드 협업·모델학습 소프트웨어와 지정 기술도 별도 통제 대상입니다.",
            ],
            "timeline": "2026년 11월 30일 중국 상무부·해관총서 공고 → 2026년 12월 29일 시행 예정·이중용도 목록 갱신 → 후속 정정·허가 처리 확인",
            "scope_note": "완제품 2B905.a는 해당 통제품으로 결합할 수 없는 외다리·두다리 로봇을 제외합니다. 이 예외를 소프트웨어·기술까지 확대하면 안 됩니다. 일괄 수출금지가 아닙니다.",
            "next": rule.follow_up, "investment": rule.point,
            "priced_in": "시장 반영 여부 확인 불가.", "counter": rule.counter,
            "failure": "공식 정정·유예와 허가 적용 범위를 별도 확인합니다.",
            "impacts": rule.impacts, "paths": rule.paths, "sectors": rule.sectors,
        }
        return with_china_robot_scope(profile, items[0])
    if rule.key == JETSON_EXPORT_RULE:
        item = items[0]
        stage = str(item.get("jetson_stage") or "reported-review")
        if item.get("official_api_verified") is True and item.get("official_direct_verified") is True:
            publication_date = str(item.get("jetson_publication_date") or "확인 불가")
            effective_date = str(item.get("jetson_effective_date") or "")
            comment_deadline = str(item.get("jetson_comment_deadline") or "")
            doc_number = str(item.get("jetson_document_number") or "")
            stage_text = {
                "official-proposal": "Federal Register 제안규칙 공표·의견수렴 단계; 최종규칙·발효 전",
                "official-notice": "Federal Register 공식 공지 확인; 법적 효과는 문서별 확인 필요",
                "official-final": "Federal Register 최종규칙 공표; 발효일 대기",
                "official-effective": "Federal Register 최종규칙의 발효일 도래",
            }.get(stage, "Federal Register 공식문서 확인")
            timeline = [
                "2026년 11월 24일 Reuters 인용 보도: Jetson 포함 여부 검토",
                f"{publication_date} Federal Register {item.get('jetson_document_type', '공식 문서')} ({doc_number})",
            ]
            if comment_deadline:
                timeline.append(f"의견 제출기한 {comment_deadline}")
            if effective_date:
                timeline.append(f"발효일 {effective_date}")
            return {
                "title": semantic_policy_title(item),
                "core": f"미 상무부 BIS/Federal Register 원문에서 Jetson·NVIDIA·중국·수출규제 문구를 직접 확인했습니다. 문서 {doc_number}: {clean_text(str(item.get('title') or ''))}.",
                "stage": stage_text,
                "event_date": publication_date,
                "event_date_label": "Federal Register 공개일",
                "actual_bullets": [
                    clean_text(str(item.get("description") or "")) or "연방관보 원문 본문을 확인했습니다.",
                    f"문서 유형: {item.get('jetson_document_type')}; 문서번호: {doc_number}.",
                ],
                "timeline": " → ".join(timeline),
                "scope_note": "규칙의 실제 적용 대상은 본문에 명시된 제품·성능기준·ECCN·허가 예외에 한정해 판단합니다.",
                "next": "최종 문안·적용 칩 및 ECCN·허가 예외·기존 계약 유예·준수일과 NVIDIA의 중국향 공급 변화를 확인합니다.",
            }
        event_date = str(item.get("published_kst") or "")[:10] or "2026-11-24"
        report_stage = {
            "reported-review": ("기관 검토 보도·공식 제안 및 수출제한 미확인", "미국, 엔비디아 Jetson 로봇칩 대중 수출통제 검토"),
            "reported-draft": ("초안 작성 보도·공식 규칙안 미확인", "미국, 엔비디아 Jetson 대중 수출통제 초안 검토"),
            "reported-proposal": ("제안규칙 보도·관보 원문 미확인", "미국, 엔비디아 Jetson 대중 수출통제 제안 보도"),
            "reported-final": ("최종조치 보도·공식 규칙 원문 미확인", "미국, 엔비디아 Jetson 대중 수출통제 최종조치 보도"),
            "reported-withdrawal": ("철회 보도·공식 확인 전", "미국, 엔비디아 Jetson 대중 수출통제 철회 보도"),
            "reported-denial": ("당국 부인 보도·공식 원문 확인 전", "미국, 엔비디아 Jetson 수출통제 부인 보도"),
        }
        stage_text, title = report_stage.get(stage, report_stage["reported-review"])
        body_verified = item.get("jetson_report_body_verified") is True
        return {
            "title": title,
            "core": (
                "Reuters 인용 기사에 따르면 미 NSC·FCC 등 일부 기관이 Jetson을 대중 수출통제에 포함할지 검토 중이며, 의회에서도 논의가 있었다고 합니다. "
                "이는 익명 관계자 기반 보도이지 공식 규칙 발표가 아닙니다."
                if body_verified else
                f"신뢰매체 후속 보도: {clean_text(str(item.get('title') or ''))}. 공식 BIS·연방관보 문서와 법적 단계는 별도 확인 전입니다."
            ),
            "stage": stage_text,
            "event_date": event_date,
            "event_date_label": "보도일",
            "actual_bullets": (
                [
                    "기사에 따르면 중국 로봇업체 최소 14곳이 NVIDIA 반도체 또는 로봇개발 플랫폼을 사용합니다.",
                    "기사의 관계자 설명은 NVIDIA 플랫폼을 대체할 경우 연산성능·소프트웨어 호환이 제약이 될 수 있다는 취지입니다.",
                    "Jetson은 데이터센터용 H200·Blackwell과 다른 로봇·엣지용 제품군이며, 실제 통제대상·모델·허가 기준은 미정입니다.",
                ] if body_verified else [
                    "기사 제목·요약에 담긴 정책 단계만 반영하며, 적용 제품·허가 예외·시행일은 원문 확인 전에는 확정하지 않습니다."
                ]
            ),
            "timeline": (
                "2026년 11월 24일 에너지경제의 Reuters 인용 보도 → 기관 검토·의회 논의 보도 → BIS 공식 발표/관보 제안규칙 미확인"
                if body_verified else
                f"{event_date} 후속 보도 → BIS 공식 발표·관보 제안규칙 → 최종규칙 → 발효·준수일"
            ),
            "scope_note": "검토 보도는 수출금지 확정이 아닙니다. 기존 첨단 데이터센터 칩 통제를 Jetson에 자동 적용하지 않습니다.",
            "next": "Reuters 후속 취재, BIS·Federal Register 문서번호, 적용 Jetson 모델·성능기준/ECCN·허가 예외·유예·발효 및 준수일을 확인합니다.",
        }
    if rule.key == NDAA_KEY and items[0].get("official_direct_verified") is True:
        return items[0].get("ndaa_profile")
    if rule.key == BIS_GPU_REMOTE_KEY:
        if items[0].get("official_api_verified") is True and isinstance(items[0].get("bis_rule_profile"), dict):
            return items[0]["bis_rule_profile"]
        stage = str(items[0].get("bis_gpu_remote_stage") or "press-negotiation-2026-11-11")
        if stage.startswith("official-diffusion-rescission-"):
            is_final = "-final-" in stage
            return {
                "title": "미 BIS, 기존 AI Diffusion Rule 공식 폐지" if is_final else
                         "미 BIS, 기존 AI Diffusion Rule 폐지 규칙안",
                "core": "2025년 5월 13일 BIS의 불집행·폐지 예고와 달리, 새로운 연방관보 규칙문서가 확인됐습니다. 법적 완료 단계는 문서 종류와 발효일을 따로 확인합니다.",
                "stage": "연방관보 최종 폐지 규칙 공표·시행일 확인 필요" if is_final else
                         "연방관보 폐지 제안·최종 규칙 미공포",
                "event_date": str(items[0].get("published_kst") or "")[:10],
                "event_date_label": "연방관보 게시일",
                "actual_bullets": [
                    "2025년 5월 13일 BIS는 AI Diffusion Rule을 집행하지 않고 공식 폐지를 추진한다고 발표했습니다.",
                    "2026년 이후 새 연방관보 원문의 실제 폐지조항과 법적 발효 시점이 기준이며, 해외 GPU 원격접근 신규 규정과 별개입니다.",
                ],
                "timeline": "2025년 5월 불집행·폐지 예고 → 정식 폐지 규칙문서 → 시행일 확인 → 대체 원격접근 규정과 비교",
                "scope_note": "공식 발표에서 '폐지 계획'이라고 한 것과 법령상 실제 폐지 완료를 구분합니다.",
                "next": "해당 문서번호·철회 대상 조항·효력 발생일, 대체 규칙과의 관계를 확인합니다.",
                "investment": "한국 HBM·AI 반도체와 데이터센터의 수출허가 적용 범위가 실제로 바뀌는지 확인합니다.",
                "korea": "실제 적용 대상과 수출허가 변화가 확인된 기업만 분류합니다.",
                "priced_in": "규정 폐지 공포가 즉시 모든 반도체 수출허가를 없애는 것은 아닙니다.",
                "failure": "기존 반도체 수출 제한은 유지되거나 별도 규정으로 대체될 수 있습니다.",
                "counter": "폐지 대상 조항과 현재 유지되는 국가·최종사용자 허가 규정을 혼동하면 안 됩니다.",
                "impacts": rule.impacts, "paths": rule.paths, "sectors": rule.sectors,
            }
        if stage.startswith("official-megaspeed-entity-list-"):
            is_final = "-final-" in stage
            return {
                "title": "미 BIS, 메가스피드 수출제한 명단 등재" if is_final else
                         "미 BIS, 메가스피드 수출제한 명단 등재 제안",
                "core": "싱가포르 메가스피드에 관한 BIS 신규 연방관보 문서가 확인됐습니다. 기존 조사 의혹이나 의회 질의만으로 제재가 확정됐다고 판단하지 않습니다.",
                "stage": "연방관보 BIS 최종 규칙·실제 지정범위 확인 필요" if is_final else
                         "제안 단계·실제 등재 전",
                "event_date": str(items[0].get("published_kst") or "")[:10],
                "event_date_label": "연방관보 게시일",
                "actual_bullets": [
                    "2026년 11월 11일 미 상원의원 마이클 베넷은 메가스피드 조사·제재 검토를 요구했으며 11월 24일 서면 답변을 요청했습니다.",
                    "해당 관보 문서가 실제로 메가스피드를 등재했는지, 관련 법인과 허가 심사 기준이 무엇인지 확인해야 합니다.",
                ],
                "timeline": "11월 11일 의회 질의 → 11월 24일 답변 요청 기한 → BIS 공식 등재·허가 조건 → 실제 공급 영향",
                "scope_note": "의혹·조사·의회 요구는 법적 제재가 아니며, 문서의 법인명과 등재 유형을 확인해야 합니다.",
                "next": "Megaspeed 법인명, Entity List 등재일·수출허가 제한·유예·이의제기 및 엔비디아 공급 영향 확인",
                "investment": "실제 수출제한이 확인된 경우에만 첨단 GPU 고객·데이터센터 주문에 반영합니다.",
                "korea": "한국 HBM·서버 부품의 해당 고객 직접 공급과 발주 영향은 별도 확인합니다.",
                "priced_in": "보도상 조사 중단 의혹과 BIS 공식 등재는 다른 사건입니다.",
                "failure": "등재 없이 의회 질의·조사 단계에서 끝날 수 있습니다.",
                "counter": "정치적 공방을 확정된 법적 제재로 해석하지 않습니다.",
                "impacts": rule.impacts, "paths": rule.paths, "sectors": rule.sectors,
            }
        official = stage.startswith("official-") and any(x.get("official_api_verified") is True for x in items)
        reporting = stage == "press-negotiation-2026-11-11"
        return {
            "title": (rule.title if reporting else
                      "미 BIS, 해외 데이터센터 GPU 원격 접근 수출통제 공식 문서" if official else
                      "미 BIS, 해외 데이터센터 GPU 원격 접근 수출통제 후속 보도"),
            "core": (rule.core if reporting else
                     "BIS 신규 공식 규칙문서가 확인됐습니다. 실제 국가·칩 성능 문턱·운영사 예외·시행일은 해당 공식 원문을 기준으로 판단합니다." if official else
                     "해외 GPU 원격 접근 수출통제의 후속 보도이며 BIS 공식 규정·발효 확인 전입니다."),
            "stage": ("부처 간 최종 조율 보도·미공포·미시행" if reporting else
                      "연방관보 신규 공식 규칙문서 확인·실제 적용일 확인 필요" if official else
                      "후속 언론 보도·공식 규정 독립 확인 전"),
            "event_date": "2026년 11월 11일(미국 태평양시간)" if reporting else
                          (str(items[0].get("published_kst") or "")[:10] or "후속 확인 필요"),
            "event_date_label": "The Information 보도일" if reporting else "공식 문서 게시일" if official else "후속 보도일",
            "actual_bullets": [
                "보도상 추가 대상 7개국: 싱가포르·말레이시아·태국·인도네시아·브라질·노르웨이·남아공.",
                "보도상 엔비디아 블랙웰급 이상 반도체에 최종 사용자·사용 목적 확인, 원격 이용 차단과 지속 점검을 추진.",
                "보도상 미국 운영사 데이터센터는 금수 대상 국가의 원격 이용 차단 시 개별 허가 면제 가능. 대신 고객 정보·컴퓨팅 용량 보고 조건.",
                "규정 확정과 시행은 아직 아니며, 11월 중 발표 가능성은 언론 전망입니다.",
                "기존 AI Diffusion Rule은 2025년 5월 불집행·폐지 예고 후 정식 폐지 공포 여부를 별도로 확인합니다.",
                "11월 11일 미 상원의원 메가스피드 조사·제재 요구는 공식 서한이지만 실제 제재와는 다릅니다. 11월 24일 답변 요청 기한입니다.",
            ] if reporting else [
                "확인된 공식 규칙문서의 대상 국가·ECCN·성능 문턱·발효일·허가 예외를 원문과 대조해야 합니다.",
                "기존 BIS 허가 요건과 원격 이용에 대한 신규 제한을 분리해 추적합니다.",
            ],
            "timeline": "11월 11일 보도·부처 조율 → BIS 규칙안/최종문 → 관보 공포·시행일 → 허가·예외 → 고객·GPU 공급 영향",
            "scope_note": rule.counter if reporting else "기존 보도의 7개국·블랙웰·면제 범위가 법적으로 확정됐다고 간주하지 않습니다.",
            "next": rule.follow_up, "investment": rule.point,
            "korea": "삼성전자·SK하이닉스 HBM 및 서버 부품 기업의 신규 주문·납기를 확인하고 이번 보도를 직접 수주·매출로 계산하지 않습니다.",
            "priced_in": "규칙 최종 공포와 반도체 주문 변화가 확인되기 전에는 보도 단계 기대·위험을 분리합니다.",
            "failure": "BIS 규정 지연·범위 변경, 해외 GPU 발주 지연, 허가 심사 비용, 중국 고객의 대체 경로 사용.",
            "counter": rule.counter, "impacts": rule.impacts, "paths": rule.paths, "sectors": rule.sectors,
        }
    if rule.key == "us_fcc_800mhz_uas_cellular_authorization":
        adopted = semantic_policy_event_key(items[0]) == "us-fcc-800mhz-uas-cellular-order-adopted-2026-10-29"
        direct = any(x.get("official_direct_verified") is True and
                     x.get("link") == FCC_800_UAS_RELEASE_SOURCES[0][0] for x in items)
        return {
            "title": rule.title if adopted else rule.title + " · 후속 규제",
            "core": rule.core if adopted else "FCC 26-72 게재·발효 관련 후속 보도이며 최종 원문 확인이 필요합니다.",
            "stage": ("FCC 최종 채택 확인·연방관보 게재 및 발효 대기" if direct and adopted else
                      "FCC 발표 재인용 확인·원문 직접 확인 전" if adopted else "후속 보도·효력 확정 전"),
            "event_date": "2026년 10월 29일" if adopted else "후속 발표일 확인 필요",
            "event_date_label": "FCC 의결일" if adopted else "후속 규제 단계",
            "actual_bullets": [
                "824~849MHz 25MHz + 869~894MHz 25MHz = 기존 통신사 면허 대역 총 50MHz.",
                "드론 지휘·제어·탑재장비 데이터에 이용하도록 과거 항공 중 통신 제한을 해제.",
                "새 독점 드론 면허가 아니며, FAA의 비가시권 운항 허가나 상용 비행 허가가 자동으로 부여되지 않습니다.",
                "최종 채택일과 FCC 최종 문서·연방관보 게재·법적 발효일을 구분합니다.",
            ] if adopted else ["새 공식 발표 단계·적용일 및 기술 조건은 FCC 원문을 확인합니다."],
            "timeline": "2026년 10월 8일 초안 → 10월 29일 최종 채택 → 관보 게재·발효 → FAA 운항·통신사망 계약 확인",
            "scope_note": rule.counter, "next": rule.follow_up,
            "investment": rule.point, "priced_in": "50MHz를 신규 확정 매출로 환산하지 않습니다.",
            "counter": rule.counter, "failure": "통신망 간섭·FAA 허가 지연·인증·서비스 계약 불확실성.",
            "impacts": rule.impacts, "paths": rule.paths, "sectors": rule.sectors,
        }
    if rule.key == "eu_china_hybrid_vehicle_safeguard":
        signature = semantic_policy_event_key(items[0])
        original = signature == "eu-china-hybrid-safeguard-understanding-2026-10-09"
        official = any(
            item.get("official_direct_verified") is True
            and item.get("eu_hybrid_stage") == "government-understanding"
            and str(item.get("link") or "") in {row[0] for row in EU_HYBRID_OFFICIAL}
            for item in items
        )
        return {
            "title": rule.title if original else rule.title + " · 후속 시행 단계",
            "core": rule.core if original else "EU 하이브리드차 수입할당 시행 절차에 관한 후속 보도이며, 법적 효력은 EU 집행규정·관보와 별도로 대조해야 합니다.",
            "stage": ("양측 합의 공식 확인·연 35만 대는 언론 보도·EU 시행규정 대기"
                      if original and official else "언론 보도 단계·EU 시행규정 원문 확인 전"),
            "event_date": "2026년 10월 9일" if original else "후속 문서·기사 날짜 확인 필요",
            "event_date_label": "합의 발표일" if original else "후속 보도 기준",
            "show_publication_date": not original,
            "actual_bullets": [
                "Reuters가 제시한 중국산 첫해 할당량 연 35만 대, 2년 차부터 매년 6% 확대, 총 4년은 합의의 보도상 세부 조건입니다.",
                "중국 상무부 확인: 중국산 EU 하이브리드차 수입은 2024년 10만7천 대·2025년 30만2천 대. 연 35만 대는 한국 등 모든 수입차의 합계가 아닙니다.",
                "EU 공식 집행규정·시행일과 한국·일본 등 원산지별 할당량, 일반 하이브리드차/충전식 하이브리드차의 세부 적용은 별도 확인해야 합니다.",
            ] if original else [
                "최초 합의와 별개의 집행규정 제안 또는 시행 보도를 감지했습니다.",
                "정식 EU 관보의 시행일·국가별 쿼터·차종별 코드가 확인되기 전에는 발효 완료로 처리하지 않습니다.",
            ],
            "timeline": "2026년 10월 9일 합의 발표 → 10월 12일 중국 정부의 비차별 원칙 확인 → 12월 시행 목표 보도 → EU 집행규정·관보·국가별 배정 대기",
            "scope_note": rule.counter,
            "korea_candidates": "현대자동차·기아 한국산 EU 수출량과 체코·슬로바키아 현지생산을 분리하며 신규 수혜 매출은 미확인.",
            "secondary_source": "Reuters 2026-10-12 · https://www.reuters.com/business/autos-transportation/eu-eyes-december-trade-initiatives-after-china-car-import-deal-2026-10-12/",
            "next": rule.follow_up,
            "investment": rule.point, "priced_in": "35만 대 쿼터가 EU 법률로 발효됐다는 뜻이 아니며 국가별 실제 수출·통관으로 손익을 확인합니다.",
            "counter": rule.counter,
            "failure": "EU 입법 지연, 한국산 별도 제한, 통관 중단·초과관세 유형 미확정, 유럽 현지생산 전환비용.",
            "impacts": rule.impacts, "paths": rule.paths, "sectors": rule.sectors,
        }
    if rule.key == "eu_china_sector_import_safeguards":
        signature = semantic_policy_event_key(items[0])
        furniture = signature == "eu-china-sector-safeguards-furniture-2026-10-26"
        earlier = signature == "eu-china-sector-safeguards-chemicals-machinery-2026-10-23"
        return {
            "title": (rule.title if furniture else "EU, 화학제품·기계류 추가 수입제한 검토" if earlier else rule.title + " · 후속 규제 단계"),
            "core": (rule.core if furniture else
                     "Reuters는 EU의 화학제품·기계류·의약품 수입 제한 검토와 산업계의 대응 요구를 보도했습니다." if earlier else
                     "화학제품·가구·기계류 수입제한에 관한 EU 후속 발표 보도이며 공식 조치의 단계·품목을 별도로 검증해야 합니다."),
            "stage": "언론 확인·EU 정식 조사·쿼터·관세 확정 전",
            "event_date": "2026년 10월 26일" if furniture else "2026년 10월 23일" if earlier else "후속 발표일 확인 필요",
            "event_date_label": "Bloomberg 보도일" if furniture else "Reuters 보도일" if earlier else "후속 보도 기준",
            "show_publication_date": not (furniture or earlier),
            "actual_bullets": [
                "Bloomberg는 중국산 화학제품·가구·기계류 수입할당 또는 관세할당을 이르면 2027년 1분기 제안할 가능성을 보도했습니다.",
                "EU 집행위원장은 추가 긴급수입제한조치 추진 방침을 밝혔지만 가구·품목별 쿼터나 시행 규정은 발표되지 않았습니다.",
                "중국만 적용되는 조치가 아니라 다른 EU 역외국에도 적용될 수 있으므로 한국산 품목의 관세·할당·예외를 구분해야 합니다.",
            ] if furniture else [
                "EU 차원의 수입증가 평가 및 추가 긴급수입제한 가능성을 보도한 단계입니다.",
                "화학제품·기계류 중심의 검토와 가구 수입 제한의 구체적인 확정 범위는 분리해 판단합니다.",
            ],
            "timeline": "2026년 10월 16일 EU 추가 제한 검토 발언 → 10월 23일 Reuters 산업별 논의 → 10월 26일 Bloomberg 화학·가구·기계류 보도 → 2027년 1분기 제안 가능성",
            "scope_note": rule.counter,
            "korea_candidates": "롯데케미칼·LG화학의 유럽 화학제품 수출 및 산업기계 업체 실제 주문은 별도 자료로 검증.",
            "secondary_source": "EU 집행위원장 2026-10-16 공식 발언 · https://cyprus.representation.ec.europa.eu/news/statement-president-von-der-leyen-joint-press-conference-president-costa-following-meeting-european-2026-10-16_en",
            "next": rule.follow_up, "investment": rule.point,
            "priced_in": "수입 제한 시행이 아니라 검토 보도입니다. 시행안의 품목코드·국가별 물량이 없으면 기업 매출 추정은 가정으로 분리합니다.",
            "counter": rule.counter,
            "failure": "중국 보복, 한국산 비차별 적용, EU 내 최종 규정 지연, 조달처 인증·검수 지연.",
            "impacts": rule.impacts, "paths": rule.paths, "sectors": rule.sectors,
        }
    if rule.key == MOFCOM_TECH_48["key"]:
        semantic_stage = semantic_policy_event_key(items[0])
        baseline = semantic_stage == "china-mofcom-2026-technology-48-draft-preregistration-2026-10-16"
        if not baseline:
            published = parse_kst_iso(str(items[0].get("published_kst") or ""))
            published_date = published.strftime("%Y년 %m월 %d일") if published else "공개일 확인 필요"
            return {
                "title": rule.title + " · 후속 규제 변화",
                "core": "중국 수출기술 목록의 최종 개정 또는 의견수렴 일정 변경 보도입니다. 10월 16일 임시 등록 공고와 다른 단계인지 공식 문서를 확인해야 합니다.",
                "stage": "신규 후속 보도 단계·중국 공식 원문 확인 전",
                "event_date": published_date,
                "event_date_label": "후속 보도일",
                "show_publication_date": False,
                "actual_bullets": [
                    "이전 제48호 공고의 40개 기술 목록은 제안 단계였고, 수출 전 임시 등록은 이미 시행 중이었습니다.",
                    "최종 목록·시행일·등록 종료 여부·면제 또는 자동허가 적용 범위는 새로운 중국 공식 공고로 대조해야 합니다.",
                ],
                "timeline": "2026년 10월 16일 중국 제48호 공고·임시 등록 시행 → 2026년 11월 15일 기존 의견수렴 마감 → 공식 후속 공고·실제 시행 여부 확인",
                "scope_note": rule.counter,
                "korea_candidates": "중국 기술 이전·라이선스 계약과 국내 기업 실적의 직접 연결은 별도 확인 대상입니다.",
                "next": rule.follow_up,
                "investment": rule.point,
                "priced_in": "후속 뉴스 제목만으로 최종 금지 시행·모든 라이선스 종료를 인정하지 않습니다.",
                "counter": rule.counter,
                "failure": "재게시를 신규 법령으로 오인하거나 등록·금지·자동허가를 혼동할 수 있습니다.",
                "impacts": rule.impacts,
                "paths": rule.paths,
                "sectors": rule.sectors,
            }
        official = any(
            item.get("official_direct_verified") is True
            and str(item.get("link") or "") in MOFCOM_TECH_48["urls"]
            and item.get("mofcom_tech_48_stage") == "draft-with-registration-active"
            for item in items
        )
        return {
            "title": rule.title,
            "core": rule.core,
            "stage": "중국 제48호 공고 확인: 수출 전 임시 등록 시행·40개 목록 개정은 제안 단계" if official
                     else "신뢰 보도 확인·제48호 공식 원문 직접 검증 필요",
            "event_date": "2026년 10월 16일",
            "event_date_label": "중국 공고·등록 시행일",
            "show_publication_date": False,
            "actual_bullets": [
                "인공지능 23개·바이오의약 5개·태양광 12개 등 40개 기술 중 금지 제안 14개·제한 제안 26개.",
                "최종 목록 개정 전에도 해당 기술의 수출 전 등록이 적용되며 기존에 시작했지만 미완료인 수출에도 적용.",
                "기술 소유권 해외 이전, 중국 내 기술의 해외 사용권 부여, 외국 주체로의 실제 지배권 변경을 등록 대상으로 제시.",
                "세포·유전자 치료·소핵산 의약품 기술은 소유권을 넘기지 않는 일부 사용권에 제외·자동허가 편의 가능.",
            ],
            "timeline": "2026년 10월 16일 수출 전 등록 시행·40개 기술 제안 → 2026년 11월 15일 중국 의견수렴 마감 → 최종 목록·시행일 발표 대기",
            "scope_note": rule.counter,
            "korea_candidates": "한국 기업·미국 제약사의 특정 기술도입 계약 변경과 직접 매출은 별도 확인 대상입니다.",
            "next": rule.follow_up,
            "investment": rule.point,
            "priced_in": "제안된 금지·제한 목록 전체가 시행됐다고 가정하지 않습니다. 실제 기술이전 계약 변경과 현금 회수가 핵심입니다.",
            "counter": rule.counter,
            "failure": "기술이전 유형 오분류·등록 지연·허가 거부·공동개발 계약 재협상으로 기술도입 및 임상 일정이 늦어질 수 있습니다.",
            "impacts": rule.impacts,
            "paths": rule.paths,
            "sectors": rule.sectors,
        }
    if rule.key in FCC_VERIFIED_CASES:
        official = any(
            item.get("official_direct_verified") is True
            and str(item.get("link") or "") == FCC_VERIFIED_CASES[rule.key]["url"]
            for item in items
        )
        hisilicon = rule.key == "us_fcc_hisilicon_first_component_enforcement"
        return {
            "title": rule.title,
            "core": rule.core,
            "stage": "FCC 공식 원문 확인·집행 또는 예외 결정" if official else "신뢰 보도 단계·FCC 원문 검증 필요",
            "event_date": "2026년 10월 22일",
            "event_date_label": "FCC 발표일",
            "show_publication_date": False,
            "actual_bullets": (
                ["차량용 블랙박스 1종과 무선 영상 송신기 1종의 장비 인증 차단.", "제한 대상 부품은 Huawei 계열 HiSilicon 감시용 칩. 제품 제조사·모델·가격은 미공개."]
                if hisilicon else
                ["Intel 미국 반도체 공장 내 기존 AGV의 지정된 하드웨어·소프트웨어·펌웨어 변경을 1년간 허용.", "해당 특정 장비만 적용. 새 AGV의 포괄적 수입·판매 승인은 아님."]
            ),
            "timeline": (
                "2026년 10월 13일 새 부품 심사 규칙 발효 → 2026년 10월 22일 특정 기기 2종 첫 승인 차단 → 이후 추가 차단·이의신청 감시"
                if hisilicon else
                "2026년 10월 16일 Intel 예외 신청 → 2026년 10월 22일 FCC 1년 예외 승인 → 2027년 10월 만료·갱신 여부 확인"
            ),
            "scope_note": rule.counter,
            "korea_candidates": "국내 상장기업 직접 수주·매출은 확인된 계약에 한해 분류합니다.",
            "next": rule.follow_up,
            "investment": rule.point,
            "priced_in": "공식 조치·예외만 확인됐으며 대체 부품·장비 주문은 별도로 검증해야 합니다.",
            "counter": rule.counter,
            "failure": "부품·장비 제조사 식별 오류, 대체 공급 품질·인증 지연, 기존 설비 유지보수 제약을 점검합니다.",
            "impacts": rule.impacts,
            "paths": rule.paths,
            "sectors": rule.sectors,
        }
    if rule.key in MOFCOM_2026_POLICY_NOTICES:
        item = items[0]
        if item.get("official_direct_verified") is not True:
            return None
        spec = MOFCOM_2026_POLICY_NOTICES[rule.key]
        effective_day = item.get("mofcom_stage") == "effective-date-arrived"
        return {
            "title": rule.title + (" · 공고상 시행일 도래" if effective_day else " · 11월 18일 시행 예정"),
            "core": rule.core,
            "stage": (
                "2026년 11월 18일 공고상 시행일 도래. 별도 유예·정정이 없는지 후속 공식 확인 필요."
                if effective_day else "2026년 10월 19일 공식 공고 확정, 11월 18일 시행 예정."
            ),
            "event_date": "2026년 11월 18일" if effective_day else "2026년 10월 19일",
            "event_date_label": "공고상 시행일" if effective_day else "공식 발표일",
            "show_publication_date": False,
            "actual_bullets": list(spec["actual_bullets"]),
            "timeline": "2026년 10월 19일 공고 발표 → 2026년 11월 18일 공고상 시행일 → 이후 통관·허가·정정공고 확인",
            "scope_note": spec["scope_note"],
            "korea_candidates": "국내 수혜기업별 직접 수주·양산·매출은 공개자료로 확인한 경우에만 분류합니다.",
            "next": spec["next"],
            "investment": rule.point,
            "priced_in": "공식 정책 발표는 확정됐으나 대체 공급사의 계약·주가는 별도 확인 대상입니다.",
            "counter": rule.counter,
            "failure": "허가·등록 예외, 대체 공급능력 부족, 부품 인증과 통관 지연을 우선 점검합니다.",
            "impacts": rule.impacts,
            "paths": rule.paths,
            "sectors": rule.sectors,
        }
    title = str(items[0].get("title", ""))
    semantic_key = semantic_policy_event_key(items[0])
    if rule.key in {
        "us_dhs_deepseek_federal_civilian_exclusion",
        "us_treasury_coins_biotechnology_outbound_nprm",
    }:
        official = any(item.get("official_direct_verified") is True
                       or item.get("official_api_verified") is True for item in items)
        deepseek = rule.key == "us_dhs_deepseek_federal_civilian_exclusion"
        baseline_key = (
            "us-dhs-deepseek-order-2026-10-20" if deepseek
            else "us-treasury-coins-biotech-nprm-2026-10-22"
        )
        baseline = semantic_key == baseline_key
        baseline_date = "2026년 10월 20일" if deepseek else "2026년 10월 22일"
        if deepseek:
            facts = [
                "DHS-2026-0628·연방관보 2026-21447: 연방 민간기관의 DeepSeek 계열 제품·서비스 신규 조달 배제.",
                "기존 정보시스템의 DeepSeek 및 그 구현을 사용해 개발한 제3자 제품·서비스 제거명령. 2026년 7월 24일 발령 당시부터 효력.",
            ]
            timeline = "2026년 7월 24일 명령 발령 → 2026년 10월 20일 관보 공고 → 기관별 제품 제거·조달 이행 및 예외 확인"
            scope = "연방 민간 행정부 기관 대상이며 국가안보 시스템·특별보안정보 시스템은 제외됩니다. 기관별 예외 신청 가능. 미국 민간 사용자 전면 금지는 아닙니다."
        else:
            facts = [
                "생명공학은 규칙안에서 금지 기술에만 포함되고 신고 전용 단계는 두지 않았습니다. 여타 반도체·고성능 컴퓨팅 등 부문에는 신고와 금지 구분이 남습니다.",
                "지분투자·특정 합작·전환형 투자거래와 순수 기술도입 사용권 계약을 구분하며 공동개발·공동판매 계약의 지분 및 통제권 조건을 확인해야 합니다.",
                "미 재무부 발표 기준 의견제출 마감일 2026년 12월 7일.",
            ]
            timeline = "2025년 12월 COINS Act 입법 → 2026년 10월 22일 규칙안 → 12월 7일 의견제출 마감 → 최종 규칙·시행일 대기"
            scope = "중국 등 우려국의 모든 바이오기업·사용권 계약에 대한 즉각적인 전면 투자금지로 해석하지 않습니다."
        return {
            "title": rule.title if baseline else rule.title + " · 후속 규제 단계",
            "core": rule.core if official and baseline else (
                "후속 규제 변화가 보도됐으나 공식 원문·시행 조건 확인이 필요합니다."
                if not baseline else "관련 규제 보도이며 공식 원문 확인이 필요합니다."
            ),
            "stage": ("공식 원문 확인: 조달 배제·제거명령"
                      if deepseek and official and baseline else
                      "공식 원문 확인: 규칙 제안 단계·최종 시행일 미확정"
                      if official and baseline else
                      "후속 단계. 공식 원문·수정 범위 확인 필요" if official
                      else "보도 단계. 공식 원문 미확인"),
            "event_date": baseline_date if baseline else "",
            "event_date_label": "관보 공고일" if deepseek else "재무부 발표일",
            "show_publication_date": not baseline,
            "actual_bullets": facts if baseline else ["실제 변경된 내용과 적용 시점은 후속 원문에서 별도 검증합니다."],
            "timeline": timeline,
            "scope_note": scope,
            "korea_candidates": "한국 관련 기업의 이번 조치 직접 수주·매출은 공개자료로 별도 확인해야 합니다.",
            "next": rule.follow_up,
            "investment": rule.point,
            "korea": "국내 상장사 직접 수주·매출 미확인.",
            "priced_in": "규제 확정 여부와 실제 사업 계약을 구분해야 합니다.",
            "counter": rule.counter,
            "failure": "예외·적용 범위 축소·전환 지연으로 기대 매출이 발생하지 않을 수 있습니다.",
            "impacts": rule.impacts,
            "paths": rule.paths,
            "sectors": rule.sectors,
        }
    if (
        rule.key == "us_treasury_outbound_ai_robotics_enforcement"
        and semantic_key == "us-treasury-oisp-amidi-noematrix-notification-penalty-2026-10-07"
    ):
        return {
            "title": "미 재무부, 중국 로봇·체화형 AI 투자 미신고 첫 과징금",
            "core": "미 재무부는 중국 Noematrix에 대한 미국계 해외투자 신고 누락을 이유로 Amidi, LLC에 첫 OISP 과징금을 부과했다고 발표했습니다.",
            "stage": "과징금 처분 공표. 신고 의무 위반으로, 중국 로봇기업 자체의 수입금지·자산동결이 아닙니다.",
            "event_date": "2026년 10월 7일",
            "event_date_label": "공식 발표일",
            "show_publication_date": False,
            "actual_bullets": [
                "Amidi의 중국 펀드 자회사가 2025년 4월 19일 상하이 로봇·체화형 AI 기업 Shanghai Qiongche Intelligent Technology(Noematrix)에 92,478달러(약 1억2,392만원)를 투자했습니다.",
                "미 재무부는 필요한 사전·사후 신고를 하지 않은 문제로 2026년 7월 20만 달러(약 2억6,799만원) 민사 과징금을 부과했고 10월 7일 발표했습니다.",
                "Amidi는 Plug and Play Tech Center 운영조직의 모회사입니다. 중국 투자대상 기업이 OFAC 제재명단에 추가됐다는 발표는 아닙니다.",
            ],
            "timeline": "2025년 1월 2일 OISP 시행 → 2025년 4월 19일 투자 → 2026년 7월 과징금 결정 → 2026년 10월 7일 대외 발표",
            "scope_note": "첫 집행은 신고 누락에 대한 민사 과징금입니다. 모든 중국 로봇·AI 투자 금지, 미국의 중국 로봇 수입금지, 한국 로봇업체 확정 수주로 해석하지 않습니다. 원화는 2026년 10월 7일 달러당 1,339.95원 기준 계산값입니다.",
            "korea": "국내 로봇기업 직접 수주·매출 확인 전으로 테마 반사이익과 실제 계약을 구분합니다.",
            "next": "재무부 추가 집행·벌금, COINS 적용범위 확대, 신고 대상·금지 대상 구분, 펀드·자회사 투자 의무 및 후속 규칙을 감시합니다.",
            "investment": rule.point,
            "priced_in": "정책 집행 첫 사례로 미국계 투자자의 규제 위험이 구체화됐습니다. 국내 로봇주 직접 수혜는 확인되지 않았습니다.",
            "counter": rule.counter,
            "failure": rule.follow_up,
            "impacts": rule.impacts,
            "paths": rule.paths,
            "sectors": rule.sectors,
        }
    fcc_profiles = {
        "us-fcc-space-nepa-adopted": {
            "title": "미 FCC, 우주 기반 운영의 NEPA 환경심사 범위 축소",
            "core": "FCC가 우주 기반 운영의 NEPA 환경심사 범위를 축소했습니다.",
            "stage": "최종 명령 채택. 위성군 자동 승인이나 모든 환경규제 면제는 아닙니다.",
            "actual_bullets": [
                "민간 우주국의 발사·배치·운용 관련 FCC 조치를 NEPA상 주요 연방행위로 보지 않기로 했습니다.",
                "위성 지상국·우주국의 주파수 인가와 안테나 구조물 등록이 필요 없는 지리적 면허 기반 배치도 해당 판단에 포함됩니다.",
                "항공 안전상 등록이 필요한 안테나 구조물의 FCC 등록·준수 의무는 유지합니다.",
            ],
            "scope_note": "FAA의 발사·재진입 심사 권한과 위성 면허·간섭·궤도 잔해 규정까지 없앤 결정은 아닙니다.",
            "next": "연방관보 게재와 조항별 발효일, 개별 위성·지상국 면허 후속을 확인합니다.",
            "timeline": "2026년 9월 30일 명령 채택 → 2026년 10월 1일 원문 공개 → 연방관보 게재·조항별 발효 후속",
        },
        "us-fcc-satellite-spectrum-abundance-adopted": {
            "title": "미 FCC, 위성통신용 1,050MHz 주파수 추가 개방",
            "core": "FCC가 위성통신용 주파수 1,050MHz를 추가 개방했습니다.",
            "stage": "최종 명령 채택. 대역별 허가·공유·간섭 조건은 별도로 적용됩니다.",
            "actual_bullets": [
                "12.7~13.25GHz의 550MHz에서 고정위성통신(FSS) 상·하향 이용을 확대합니다.",
                "42~42.5GHz의 500MHz에서는 개별 허가된 게이트웨이·피더링크 지상국으로의 FSS 하향 이용을 허용합니다.",
                "12.75~13.25GHz 신규 신청 동결은 연방관보 게재 때 해제하며, 12.7~12.75GHz 동결은 유지합니다.",
            ],
            "scope_note": "1,050MHz는 한 사업자에 독점 배정된 용량이 아니며, 42GHz 대역의 일반 단말 일괄허가를 뜻하지 않습니다.",
            "next": "조항별 발효일, 개별 면허·주파수 조정과 지상국 구축 후속을 확인합니다.",
            "timeline": "2026년 9월 30일 주파수 개방 명령 채택 → 2026년 10월 1일 원문 공개 → 연방관보 게재·대역별 허가 후속",
        },
        "us-fcc-satellite-spectrum-followon-proposal": {
            "title": "미 FCC, Ku/Ka·D-band 위성 주파수 추가 확대 의견수렴",
            "core": "FCC가 추가 위성 주파수 개방안의 의견수렴을 진행합니다.",
            "stage": "추가 규칙제정안(FNPRM) 의견수렴. 최종 개방·할당은 미확정입니다.",
            "actual_bullets": [
                "이미 채택한 1,050MHz와 별도로 Ku·Ka 대역 1,450MHz의 추가 위성통신 이용을 제안합니다.",
                "D-band에서도 최대 138.25GHz 폭의 위성통신 이용 가능성과 공유·간섭 조건에 대한 의견을 받습니다.",
            ],
            "scope_note": "138.25GHz는 단일 중심 주파수가 아니라 검토 대상의 총 대역폭입니다. 제안 물량을 확정 개방량과 합산하지 않습니다.",
            "next": "연방관보의 의견 제출 기한과 최종 채택 대역·허가 조건을 확인합니다.",
            "timeline": "2026년 9월 30일 추가 규칙안 채택 → 2026년 10월 1일 원문 공개 → 의견수렴·최종 채택 여부 확인",
        },
    }
    expected_document = "FCC-26-64A1" if semantic_key == "us-fcc-space-nepa-adopted" else "FCC-26-65A1"
    known_fcc_document = expected_document in str(items[0].get("link") or "")
    if rule.key.startswith("us_fcc_") and semantic_key in fcc_profiles and known_fcc_document:
        profile = fcc_profiles[semantic_key]
        return {
            "event_date": "2026년 9월 30일",
            "event_date_label": "채택일",
            "show_publication_date": True,
            "timeline": "2026년 9월 30일 채택 → 2026년 10월 1일 공개 → 연방관보 게재·조항별 발효 또는 의견수렴 후속",
            "actual": " ".join(profile["actual_bullets"]),
            "investment": rule.point,
            "korea": "한국 기업 직접 계약·수주는 별도 확인이 필요합니다.",
            "priced_in": rule.impact,
            "counter": rule.counter,
            "failure": rule.follow_up,
            "impacts": rule.impacts,
            "paths": rule.paths,
            "sectors": rule.sectors,
            **profile,
        }
    if rule.key == "us_fcc_chinese_optical_transceiver_ban":
        if semantic_key == FCC_OPTICS_FOLLOWUP:
            evidence = items[0]["fcc_optics_followup"]
            actual = []
            if evidence.get("china_share"):
                actual.append("카운터포인트리서치에 따르면 중국 기업은 세계 광트랜시버 시장의 약 3분의 2를 차지합니다.")
            if evidence.get("us_scale_gap"):
                actual.append("로이터가 인용한 보고서는 코히런트·루멘텀의 생산 규모로는 중국 공급을 대체하기 어렵다고 봤습니다.")
            return {
                "title": "미국, 빅테크 반대에도 중국산 광트랜시버 수입금지 추진",
                "core": "미국이 빅테크 반대에도 중국산 광트랜시버 신모델 수입금지를 계속 추진합니다.",
                "stage": "수입금지 추진 단계입니다. FCC 최종 규칙·발효일은 확인되지 않았습니다.",
                "actual_bullets": actual,
                "next": "FCC의 공식 문서, 적용 모델, 예외·유예 및 시행일을 확인합니다.",
            }
        if semantic_key == "us-fcc-optical-transceiver-3p2t-65pct-research-2026-10-01":
            return {
                "revision": "us-fcc-optical-transceiver-3p2t-65pct-research-ko-v1",
                "event_date": "2026년 10월 1일",
                "title": "FCC 광트랜시버 규제 경로 업데이트: 3.2T·65% BOM은 Morgan Stanley 시나리오",
                "core": "Morgan Stanley는 워싱턴 정책 미팅을 근거로 FCC의 중국산 광트랜시버 제한이 3.2T 세대부터 적용될 가능성과 미국산 부품 가치 65% 이상 예외 가능성을 제시했습니다.",
                "stage": "증권사 정책경로 추정 단계 — FCC 공식 규칙·Covered List 편입 확정이 아닙니다.",
                "actual": "공개 FCC 확정문서에서는 아직 중국산 데이터센터 광트랜시버를 특정해 3.2T 또는 65% BOM 기준을 채택한 문구가 확인되지 않았습니다.",
                "timeline": "2026년 8월 4일 Reuters 수입제한 초안 보도 → 9월 장비인증 규칙 개정에서 광트랜시버 직접 대상 미확인 → 10월 1일 Morgan Stanley 3.2T·65% 시나리오 → FCC 공식 문서 대기",
                "why": "정책이 현행 800G·1.6T를 즉시 막기보다 차세대 3.2T의 고부가 DSP·레이저 가치비중을 미국·우방국 쪽으로 유도할 가능성을 시사합니다.",
                "next": "FCC 문서번호·Covered List, 실제 적용 세대, 65% 산식과 원산지 인정범위, 중국 조립 허용 여부, 발효일·기존모델 유예, 조건부 승인·면제",
                "investment": "공식화될 경우 모듈 조립 점유율 이동보다 DSP·레이저의 가격결정력과 인증된 공급능력이 더 중요해질 수 있습니다. 현재는 확정 수주·매출이 아니라 정책 시나리오입니다.",
                "korea": "국내 기업은 3.2T 광모듈·레이저·광부품의 미국 하이퍼스케일러 인증과 실제 미국향 수주가 확인될 때만 직접 수혜로 분류합니다.",
                "headwind": "FCC가 규칙을 연기·철회하거나 65% 예외를 채택하지 않을 수 있고, InP 기판·레이저 공급능력과 고객 인증이 새 병목이 될 수 있습니다.",
                "scope_note": "3.2T·65%·이르면 10월·2028~2029 확산 일정은 FCC 확정치가 아니라 Morgan Stanley 분석·업계 전망으로 유지합니다.",
                "impacts": "매출·마진·현금흐름, 수급, 시간표",
                "paths": "정책 타임라인, 3.2T 세대전환, BOM 가치비중, DSP·레이저 공급망, 고객 인증",
                "sectors": "광트랜시버/광통신, DSP, 레이저·InP 광원, AI 데이터센터 네트워크",
                "priced_in": "중간. 광통신 종목 주가가 먼저 반응했지만 FCC 최종 규칙과 기업별 주문은 미확정입니다.",
                "counter": "9월 공개 FCC 장비인증 규칙에서 광트랜시버가 직접 대상이 아니었던 만큼 3.2T·65% 경로가 최종안과 다를 가능성이 남아 있습니다.",
                "failure": "FCC 공식 문서에서 3.2T·65%·적용일이 확인되지 않거나 2027~2028년 고객 인증·부품 수급이 따라오지 않으면 정책 기대가 실적보다 앞선 상태입니다.",
            }
        stage_map = {
            "us-fcc-optical-transceiver-draft": ("수입제한 초안 보도 단계", "미 FCC, 중국산 데이터센터 광트랜시버 수입제한 초안"),
            "us-fcc-optical-transceiver-proposal": ("FCC 규칙안·의견수렴 단계", "미 FCC, 중국산 데이터센터 광트랜시버 규칙안·의견수렴"),
            "us-fcc-optical-transceiver-covered-list-final": ("FCC Covered List·최종 규칙 확정 단계", "미 FCC, 중국산 데이터센터 광트랜시버 Covered List 최종 범위 확정"),
            "us-fcc-optical-transceiver-effective": ("규제 발효·집행 단계", "미 FCC, 중국산 데이터센터 광트랜시버 규제 발효"),
            "us-fcc-optical-transceiver-exemption": ("조건부 승인·면제 변화 단계", "미 FCC, 광트랜시버 규제 조건부 승인·면제 변화"),
        }
        stage, title_ko = stage_map.get(
            semantic_key,
            ("정책 경로 확인 단계", "미 FCC, 중국산 데이터센터 광트랜시버 규제 단계 변화"),
        )
        return {
            "revision": f"{semantic_key or 'us-fcc-optical-transceiver'}-ko-v1",
            "event_date": "",
            "title": title_ko,
            "core": "FCC의 중국산 데이터센터 광트랜시버 규제 범위·장비인증·Covered List 단계가 변했는지 확인하는 이벤트입니다.",
            "stage": stage,
            "actual": "적용 세대·BOM 기준·생산국·조립국·대상 업체·기존모델 유예·조건부 승인·면제는 해당 FCC 원문에 실제 적힌 항목만 확정값으로 사용합니다.",
            "timeline": "Reuters 초안 보도 → FCC 규칙안/의견수렴 → Covered List·최종 규칙 → 발효·장비인증 집행 → 면제·조건부 승인 후속",
            "why": "규제의 실제 경제효과는 중국 조립 여부보다 어느 세대·어느 부품가치·어느 인증단계까지 제한하는지에 따라 달라집니다.",
            "next": "3.2T·800G·1.6T 적용 여부, 65% 산식, 미국/우방국 인정범위, 발효일, 기존모델 유예, hyperscaler 인증·조달 변경",
            "investment": "확정 규칙이 3.2T·핵심부품 중심이면 DSP·레이저 공급자의 가격결정력이 상대적으로 커질 수 있고, 전면금지이면 모듈 대체 공급사의 생산능력이 더 중요해집니다.",
            "korea": "한국 기업은 미국향 실제 고객·제품세대·수주·양산·인증이 확인될 때만 직접 실적 영향으로 연결합니다.",
            "headwind": "대체 생산능력 부족, InP 기판·레이저 공급, 고객 인증, 규칙 지연·철회·예외 확대가 가장 현실적인 변동요인입니다.",
            "scope_note": "Morgan Stanley의 3.2T·65% 시나리오와 FCC 공식 확정문구를 절대 혼합하지 않습니다.",
            "impacts": "매출·마진·현금흐름, 수급, 시간표",
            "paths": "장비인증, Covered List, 세대전환, BOM 가치비중, 공급망",
            "sectors": "광트랜시버/광통신, DSP, 레이저·InP 광원, AI 데이터센터 네트워크",
            "priced_in": "공식 단계와 기업별 수주 확인 수준에 따라 달라집니다.",
            "counter": "FCC가 광트랜시버를 최종 대상에서 제외하거나 규제 범위를 좁힐 수 있습니다.",
            "failure": "공식 문서·발효일·고객 조달변화가 뒤따르지 않으면 관련주 반응은 정책 기대에 그칠 수 있습니다.",
        }
    if rule.key == "us_dow_project_meridian_future_warfare":
        if semantic_key == "us-dow-project-meridian-report":
            return {
                "revision": "us-dow-project-meridian-report-ko-v1",
                "event_date": "",
                "title": "미 국방부 Project Meridian 최종 보고서·권고 공개",
                "core": "Project Meridian의 미래전 연구 결과와 권고가 공개·제출된 단계입니다.",
                "stage": "보고서 공개·제출 단계 — 예산·조달·계약 반영은 별도 확인이 필요합니다.",
                "actual": "공개 보고서와 기밀 부록이 미래전의 핵심 능력 격차와 개발·시험·전력화 우선순위를 제시하는 단계입니다.",
                "timeline": "2026년 9월 30일 Project Meridian 출범 → 120일 연구 → 2027년 1월 28일 이전 결과 제출 목표 → 예산·조달 반영 여부 확인",
                "why": "연구 단계의 아이디어가 어떤 기술·프로그램을 우선 개발할지 공식 권고로 좁혀지는 첫 전환점입니다.",
                "next": "예산안, Program Executive Office, BAA·OTA·RFI·RFP, 시험평가·전력화 일정, 실제 계약·수주",
                "investment": "특정 기업 수혜는 권고만으로 확정하지 않고 후속 예산·조달·계약이 확인될 때만 매출로 연결합니다.",
                "korea": "한국 기업은 미 국방부 공급망·FMS·미국 현지 조달 또는 미국 주계약자 공급계약이 확인될 때만 직접 수혜로 분류합니다.",
                "headwind": "권고가 예산에 반영되지 않거나 의회 승인·획득절차·시험평가에서 지연되면 실적 전환이 늦어집니다.",
                "scope_note": "보고서 권고와 계약은 별개이며, 참가자 소속 기업의 수주를 자동 의미하지 않습니다.",
                "impacts": "매출·마진·현금흐름, 수급, 시간표",
                "paths": "기술 우선순위, 예산, 조달, 시험·전력화",
                "sectors": "AI/자율·로봇, 우주·통신, 지향성에너지, 바이오·국방기술",
                "priced_in": "보고서 내용과 후속 예산·조달 강도에 따라 달라집니다.",
                "counter": "공개 권고가 장기 연구 의제로만 남고 예산·조달로 이어지지 않을 수 있습니다.",
                "failure": "3~6개월 내 예산·조달 문서나 시험·계약 후속이 없으면 테마 기대가 실적 기대보다 앞선 상태입니다.",
            }
        if semantic_key.startswith("us-dow-project-meridian-participants-"):
            return {
                "revision": "us-dow-project-meridian-participants-ko-v1",
                "event_date": "",
                "title": "미 국방부 Project Meridian 참가자 구성 변화",
                "core": "Project Meridian의 공동주도·참가자 구성이 새로 바뀐 단계입니다.",
                "stage": "자문단 구성 변화 — 계약·수주 변화가 아닙니다.",
                "actual": "MITRE가 공개한 현 구성은 프로젝트 진행 과정에서 계속 바뀔 수 있으며, 새 인물 추가는 전문영역 우선순위를 보여주는 보조 신호입니다.",
                "timeline": "2026년 9월 30일 출범 → 2026년 10월 2일 MITRE 구성 공개 → 이후 참가자 업데이트",
                "why": "어떤 기술·산업 전문가가 추가되는지는 연구 초점 변화를 보여줄 수 있지만 매출 신호는 아닙니다.",
                "next": "최종 보고서, 공식 기술 우선순위, 예산·조달·계약 전환 여부",
                "investment": "참가자 소속기업을 수혜주로 자동 연결하지 않습니다.",
                "korea": "국내 기업 직접 영향은 공식 조달·공급망 편입이 확인될 때만 반영합니다.",
                "headwind": "이해상충 논란과 자문·조달 분리, 의회·획득 절차가 실제 사업화 속도를 제한할 수 있습니다.",
                "scope_note": "인물 참여는 기업 계약이 아닙니다.",
                "impacts": "수급, 시간표",
                "paths": "자문단, 기술 우선순위, 정책 시간표",
                "sectors": "AI/자율·로봇, 우주·통신, 방산기술",
                "priced_in": "낮음. 인물 변화만으로 실적이 바뀌지는 않습니다.",
                "counter": "참가자 확대가 프로젝트 권고나 예산을 실제로 바꾸지 않을 수 있습니다.",
                "failure": "후속 보고서·예산·조달 변화가 없으면 인물 뉴스로 끝납니다.",
            }
        if semantic_key.startswith("us-dow-project-meridian-implementation-"):
            return {
                "revision": "us-dow-project-meridian-implementation-ko-v1",
                "event_date": "",
                "title": "Project Meridian 권고, 실제 개발·조달 단계로 전환",
                "core": "Project Meridian과 연결된 기술 우선순위가 실제 개발·시험·조달 문서로 전환된 단계입니다.",
                "stage": "실행 전환 단계 — 개별 계약과 수주 금액을 별도 확인합니다.",
                "actual": "BAA·OTA·RFI·RFP·계약·시험평가 문서처럼 돈과 일정이 붙는 후속 단계입니다.",
                "timeline": "연구·자문 → 권고 → 예산·획득 문서 → 시험·계약 → 전력화",
                "why": "이 단계부터 특정 기술·공급사에 실제 매출 경로가 생길 수 있습니다.",
                "next": "계약 당사자, 계약금액, 납기, 시험평가, 양산·전력화 일정",
                "investment": "확정 계약만 직접 매출로 분류하고 제안·실증은 고객 검증 단계로 낮춰 봅니다.",
                "korea": "한국 기업은 미국 조달 직접계약·미국 주계약자 공급계약·FMS 연결이 확인될 때만 직접 수혜로 봅니다.",
                "headwind": "예산 미확정, 경쟁입찰, 시험 실패, 사이버·전자전·안전 인증이 병목입니다.",
                "scope_note": "Project Meridian 명칭이 언급됐다는 이유만으로 모든 후속 방산 계약을 연결하지 않습니다.",
                "impacts": "매출·마진·현금흐름, 수급, 시간표",
                "paths": "예산, 조달, 계약, 시험·전력화",
                "sectors": "AI/자율·로봇, 우주·통신, 방산기술",
                "priced_in": "후속 계약 강도에 따라 낮음~중간.",
                "counter": "실제 계약·시험대상이 제한적이면 산업 전체 수혜로 확장하기 어렵습니다.",
                "failure": "계약·시험·전력화 일정이 후속 문서로 이어지지 않으면 연구 테마에 머뭅니다.",
            }
        return {
            "revision": "us-dow-project-meridian-commissioned-ko-v1",
            "event_date": "2026년 9월 30일",
            "title": "미 국방부 Project Meridian 출범: 머스크·팔머 럭키·뉴트 깅리치 공동주도",
            "core": "미 국방부가 Project Meridian을 출범시켜 미래전 기술 우선순위를 연구합니다.",
            "stage": "공식 연구·자문 착수 단계 — 국방 계약·수주 확정이 아닙니다.",
            "actual_bullets": [
                "MITRE가 미래전 연구를 이끌고 일론 머스크·팔머 럭키·뉴트 깅리치가 공동주도자로 참여합니다.",
                "미 국방부 최고기술책임자가 민간 전문가와 미래 전장에 필요한 능력·무기·기술을 검토합니다.",
                "MITRE가 공개한 구성원 명단은 현재 기준이며 바뀔 수 있습니다. 참가자의 소속 기업에 대한 계약 확정은 아닙니다.",
            ],
            "actual": "미 국방부 CTO Emil Michael의 지휘 아래 미래 전장·필요 무기·기술을 연구하고 실행 가능한 개발·시험·전력화 과제를 제안합니다. MITRE 공개 명단은 현재 구성이고 향후 바뀔 수 있습니다.",
            "timeline": "2026년 9월 30일 국방부 발표·연구 착수 → 2026년 10월 2일 MITRE 구성 공개 → 최종 보고서 제출 일정은 의뢰서 원문 재확인 필요",
            "why": "미래전 기술 우선순위를 민간 기술리더와 FFRDC가 함께 좁히는 공식 연구축이 생겼다는 점이 중요합니다. 다만 돈이 움직이는 시점은 후속 예산·조달부터입니다.",
            "next": "최종 보고서·기밀 부록, 기술 우선순위, 참가자 변화, 예산·BAA·OTA·RFI·RFP·계약, 시험·전력화 일정",
            "investment": "Musk·Luckey 참여는 SpaceX·Anduril의 자동 수주를 뜻하지 않습니다. 실제 투자 재료는 권고가 특정 프로그램·예산·계약으로 전환되는지입니다.",
            "korea": "현재 한국 상장사의 Project Meridian 직접 계약은 확인되지 않았습니다. 미 조달·FMS·미국 주계약자 공급망 편입이 확인될 때 실적 연결을 판단합니다.",
            "headwind": "이해상충 논란, 의회 예산, 획득절차, 시험·안전·사이버·전자전 검증이 실제 사업화 속도를 늦출 수 있습니다.",
            "scope_note": "새 전략·정책을 만드는 사업이 아니라 미래전 역량을 식별하는 연구입니다. 의뢰서 PDF 접근 제한으로 120일 제출기한은 현재 재확인되지 않았습니다.",
            "impacts": "수급, 시간표, 향후 매출·마진·현금흐름",
            "paths": "기술 우선순위, 예산, 조달, 시험·전력화",
            "sectors": "AI/자율·로봇, 우주·통신, 지향성에너지, 바이오·국방기술",
            "priced_in": "중간. 인물 참여는 공개됐지만 실제 권고·예산·계약은 아직 없습니다.",
            "counter": "120일 연구가 장기 비전 제시에 그치고 실제 예산·조달 우선순위를 바꾸지 않을 수 있습니다.",
            "failure": "2027년 1분기 이후에도 구체 프로그램·예산·조달·시험 일정이 없으면 직접 실적 재료보다 정책 테마에 머뭅니다.",
        }
    if rule.key == "us_dow_autonomous_warfare_execution":
        if semantic_key == "us-dow-autonomous-warfare-army-fascom-2026-10-02":
            return {
                "revision": "us-dow-autonomous-warfare-fascom-ko-v1",
                "event_date": "2026년 10월 2일",
                "title": "미 육군 FASCOM 창설 지시: 자율무기 조달·전력화 실행 단계",
                "core": "미 육군이 FASCOM 창설과 자율체계 획득·전력화를 지시했습니다.",
                "stage": "창설·조직·획득·인력 개편을 지시한 단계입니다. 본문에 개별 공급사·계약금액은 제시되지 않았습니다.",
                "actual_bullets": [
                    "10월 1일 서명한 지시서로 항공·기갑·화력·군수·공병·훈련 등 최소 6개 편성영역에 자율능력을 통합하도록 했습니다.",
                    "자율체계 담당 획득책임자를 지정하고, 2028회계연도까지 자율 화력·전투차량·수상 보급·돌파·정찰감시표적획득 능력의 획득·전력화를 우선합니다.",
                    "15X 전술 무인기 전문가와 390A 로봇 기술자 등 운용 인력도 확대합니다.",
                ],
                "actual": "육군은 항공·기갑·화력·군수·공병·훈련 등 최소 6개 편성영역에 자율능력을 통합하고, Autonomy 담당 Portfolio Acquisition Executive를 두며 FY2028까지 자율 화력·전투차량·수상 보급·돌파·정찰감시표적획득 등의 획득·전력화를 우선하도록 했습니다.",
                "timeline": "2026년 9월 30일 국방부 AUTOWARCOM·Project Agincourt 발표 → 2026년 10월 1일 미 육군 지시서 서명 → 2026년 10월 2일 FASCOM 발표 기사 공개 → 2028회계연도까지 우선 획득·전력화",
                "why": "자문·연구가 아니라 실제 조직·획득책임자·전력화 대상과 기한이 붙은 후속 단계여서 돈이 조달로 이동할 가능성이 더 높습니다.",
                "next": "FASCOM 실제 가동, Autonomy 조달책임자 임명, 예산 확정, RFI·BAA·OTA·RFP, 시험평가, 계약·대량구매, 부대 배치",
                "investment": "드론·무인차량·센서·C2·통신·엣지컴퓨팅·자율소프트웨어는 조달 공고와 계약이 확인될 때 직접 매출로 전환됩니다.",
                "korea": "한국 방산사는 미국 조달 자격·현지 파트너·FMS 또는 미국 주계약자 공급계약이 확인돼야 직접 수혜로 분류합니다.",
                "headwind": "의회 예산, 상호운용성, 전자전·통신교란, 사이버보안, 안전·책임, 대량생산 수율·원가가 병목입니다.",
                "scope_note": "2026년 4월 SOUTHCOM Autonomous Warfare Command와 9월 30일 발표된 국방부 전체 4성급 AUTOWARCOM을 같은 조직으로 합치지 않습니다.",
                "impacts": "매출·마진·현금흐름, 수급, 시간표",
                "paths": "조직 창설, 예산, 신속획득, 조달·계약, 시험·전력화",
                "sectors": "드론/무인기, 로봇·자율전투차량, 센서·C2·통신, 엣지컴퓨팅·AI, 대드론",
                "priced_in": "낮음~중간. 조직 방향은 공개됐지만 공급사·계약금액·대량구매는 아직 대부분 미확정입니다.",
                "counter": "조직 창설만으로 조달예산이 자동 집행되는 것은 아니며 서비스별 기존 프로그램과 역할 조정이 남습니다.",
                "failure": "6~12개월 내 예산·조달 공고·시험평가·계약이 따라오지 않으면 조직개편 기대가 실적보다 앞선 상태입니다.",
            }
        if semantic_key == "us-dow-autonomous-warfare-activated":
            stage = "실제 창설·가동 단계"
            title_ko = "미 국방부 AUTOWARCOM 실제 창설·가동"
        elif semantic_key == "us-dow-autonomous-warfare-funding":
            stage = "예산·재원 확정 단계"
            title_ko = "미 국방부 자율전투 예산·재원 확정"
        elif semantic_key.startswith("us-dow-autonomous-warfare-procurement-"):
            stage = "조달·계약 실행 단계"
            title_ko = "미 국방부 자율전투 조달·계약 실행"
        else:
            stage = "4성급 지휘체계 창설 발표 단계"
            title_ko = "미 국방부 4성급 AUTOWARCOM 창설 구상"
        return {
            "revision": "us-dow-autonomous-warfare-execution-ko-v1",
            "event_date": "2026년 9월 30일" if semantic_key == "us-dow-autonomous-warfare-announced" else "",
            "title": title_ko,
            "core": "미 국방부가 4성급 AUTOWARCOM 창설과 자율전투 신속획득을 추진합니다.",
            "stage": stage,
            "actual": "핵심은 자율·로봇 체계를 빠르게 획득·시험·배치하는 조직과 획득 권한을 묶는 것입니다.",
            **({"actual_bullets": [
                "4성급 자율전쟁사령부(AUTOWARCOM) 창설을 발표하고 합동군의 자율·로봇 역량 확대를 추진합니다.",
                "Project Agincourt가 사령부 창설 경로를 마련하고 기존 무인체계 임무와 새로운 획득 모델의 시범 적용을 담당합니다.",
                "각 군의 조직·획득체계·군사 직무 개편을 요구한 단계이며, 사령부가 이미 가동됐다는 발표는 아닙니다.",
            ]} if semantic_key == "us-dow-autonomous-warfare-announced" else {}),
            "timeline": "9월 30일 AUTOWARCOM·Project Agincourt 발표 → 육군·각 군 조직·획득 후속 → 예산·조달·시험 → 실제 부대 전력화",
            "why": "Project Meridian보다 직접적으로 예산·획득·계약·전력화로 이어지는 실행축입니다.",
            "next": "지휘관·조직 확정, 의회 예산, 조달 공고, 계약 당사자·금액, 시험평가, 배치 수량·일정",
            "investment": "공급사 실적은 발표가 아니라 계약·납품·시험통과·대량배치로 확인합니다.",
            "korea": "한국 기업은 미국 조달·FMS·현지 생산·미국 주계약자 공급망 연결이 확인될 때만 직접 수혜로 봅니다.",
            "headwind": "예산, 규제·책임, 사이버·전자전, 통신·항법 교란, 대량생산·유지보수 비용이 실패 경로입니다.",
            "scope_note": "SOUTHCOM의 4월 지역 자율전투 사령부와 국방부 전체 4성급 AUTOWARCOM은 별개로 추적합니다.",
            "impacts": "매출·마진·현금흐름, 수급, 시간표",
            "paths": "조직 창설, 예산, 조달, 시험·전력화",
            "sectors": "드론/무인기, 로봇·자율체계, 센서·C2·통신, 엣지AI, 대드론",
            "priced_in": "실제 예산·계약 단계에 따라 달라집니다.",
            "counter": "조직·정책 발표만으로 특정 기업 수주를 단정할 수 없습니다.",
            "failure": "예산·조달·시험·대량배치가 지연되면 관련 기업의 매출 전환도 늦어집니다.",
        }
    if semantic_key == "us-fcc-robot-inverter-covered-list-2026-07-28":
        return {
            "revision": "us-fcc-robot-inverter-covered-list-ko-v1",
            "event_date": "2026년 7월 28일",
            "title": "미 FCC, 외국산 전력 인버터·첨단 로봇 Covered List 편입",
            "core": "FCC가 외국산 전력 인버터와 외국산 첨단 로봇을 Covered List에 추가했습니다.",
            "stage": "2026년 7월 28일 최초 편입 단계입니다. 기사 게시일·재게시일을 새 정책 날짜로 사용하지 않습니다.",
            "actual": "Covered List 대상 신규 장비는 FCC 장비인증 제한을 받으며, 전력 인버터는 DoW 또는 DHS, 첨단 로봇은 DoW의 조건부 승인에 따라 예외가 가능합니다.",
            "timeline": "2026년 7월 28일 DA 26-786 최초 편입 → 8월 20일 DA 26-870 인버터 정의 수정 → 9월 9일 DA 26-957 일부 장비 조건부 승인 → 9월 18일 DA 26-996 추가 첨단 로봇 조건부 승인",
            "why": "정책의 기준일과 후속 예외·수정 단계를 분리해야 재게시 기사 때문에 같은 사건을 신규 변화로 잘못 알리는 것을 막을 수 있습니다.",
            "next": "Covered List 추가 수정, 조건부 승인·철회, 장비인증 규칙 변경처럼 FCC 공식 문서번호와 Released 날짜가 실제로 바뀌는 경우만 신규 단계로 알립니다.",
            "investment": "미국향 신규 외국산 로봇·전력변환장치의 인증·판매 경로에 영향을 주지만 개별 제품이 정의에 해당하는지와 예외 승인이 있는지는 별도 확인해야 합니다.",
            "korea": "국내 기업은 미국향 해당 완제품의 생산국·FCC 장비인증·조건부 승인 여부가 확인될 때만 직접 실적 영향으로 연결합니다.",
            "impacts": "매출·마진·현금흐름, 수급, 시간표",
            "paths": "FCC 장비인증, Covered List, 조건부 승인, 공급망",
            "sectors": "첨단 로봇/피지컬 AI, 전력 인버터/전력변환장치, 미국 장비인증",
            "priced_in": "기존 정책. 7월 28일 최초 편입 자체는 재알림하지 않습니다.",
            "counter": "모든 소비자 로봇이 자동 포함되는 것은 아니며 FCC의 첨단 로봇 정의와 예외를 제품별로 확인해야 합니다.",
            "failure": "기사 게시일을 정책일로 오인하거나 조건부 승인 예외를 누락하면 규제 강도를 과대평가하게 됩니다.",
        }
    if semantic_key == "us-fcc-inverter-definition-modification-2026-08-20":
        return {
            "revision": "us-fcc-inverter-modification-ko-v1",
            "event_date": "2026년 8월 20일",
            "title": "미 FCC, 외국산 전력 인버터 Covered List 정의·예외 수정",
            "core": "FCC가 DA 26-870으로 전력 인버터 Covered List 항목의 정의와 예외 범위를 수정했습니다.",
            "stage": "7월 28일 최초 편입 이후의 공식 수정 단계입니다.",
            "actual": "최초 편입 자체의 재게시가 아니라 전력 인버터 적용범위가 공식 문서로 조정된 후속 변화입니다.",
            "timeline": "7월 28일 DA 26-786 최초 편입 → 8월 20일 DA 26-870 수정",
            "why": "적용범위·예외가 달라지는 후속 문서이므로 별도 신규 단계로 취급합니다.",
            "next": "추가 정의 수정, 조건부 승인, FCC 장비인증 집행 변화를 확인합니다.",
            "investment": "실제 대상 제품 범위가 좁아지거나 넓어지는지가 미국향 인버터 공급 가능성을 바꿉니다.",
            "korea": "미국향 인버터 완제품·전력변환장치의 생산국과 예외 적용 여부를 제품별로 확인해야 합니다.",
            "impacts": "매출·마진·현금흐름, 시간표",
            "paths": "Covered List, 장비인증, 예외 범위",
            "sectors": "전력 인버터/전력변환장치, 미국 장비인증",
            "priced_in": "공식 후속 단계.",
            "counter": "정의 수정이 모든 기존 인증 장비의 즉시 판매중단을 뜻하지는 않습니다.",
            "failure": "수정 전 문구를 계속 적용하면 대상 제품과 규제강도를 잘못 판단할 수 있습니다.",
        }
    if semantic_key in {"us-fcc-robot-conditional-approval-2026-09-09", "us-fcc-robot-conditional-approval-2026-09-18"}:
        event_date = "2026년 9월 9일" if semantic_key.endswith("09-09") else "2026년 9월 18일"
        doc = "DA 26-957" if semantic_key.endswith("09-09") else "DA 26-996"
        return {
            "revision": f"{semantic_key}-ko-v1",
            "event_date": event_date,
            "title": "미 FCC, 일부 첨단 로봇 조건부 승인·Covered List 예외",
            "core": f"FCC가 {doc}으로 특정 첨단 로봇에 대한 조건부 승인·Covered List 예외를 공식 공지했습니다.",
            "stage": f"{event_date} 조건부 승인 후속 단계입니다.",
            "actual": "7월 28일 전체 외국산 첨단 로봇 범주 편입 뒤 특정 장비가 조건부 승인으로 예외 처리된 변화입니다.",
            "timeline": f"7월 28일 최초 편입 → {event_date} {doc} 조건부 승인 공지",
            "why": "규제가 일률적 전면금지가 아니라 조건부 승인 절차를 통해 제품별 예외가 실제 발생한다는 점을 보여줍니다.",
            "next": "추가 승인·철회·승인조건 변경과 Covered List 갱신을 추적합니다.",
            "investment": "개별 제조사의 미국 판매 가능성은 조건부 승인 여부에 따라 달라지므로 제품 단위 확인이 필요합니다.",
            "korea": "한국 로봇 기업도 미국향 완제품이 Covered List 정의에 해당하면 생산국·승인상태를 제품별로 확인해야 합니다.",
            "impacts": "매출·마진·현금흐름, 시간표",
            "paths": "조건부 승인, Covered List, 장비인증",
            "sectors": "첨단 로봇/피지컬 AI, 미국 장비인증",
            "priced_in": "공식 후속 단계.",
            "counter": "조건부 승인은 일부 특정 장비에 대한 예외이며 모든 외국산 로봇 규제가 해제된 것은 아닙니다.",
            "failure": "예외 승인 대상을 전체 시장으로 일반화하면 규제영향을 과소평가할 수 있습니다.",
        }
    if semantic_key == "polysilicon-11052-stockpiling-tfr":
        return {
            "revision": "polysilicon-11052-stockpiling-ko-v1",
            "event_date": "2026년 9월 22일",
            "title": "미 상무부, 폴리실리콘 사재기 차단 규칙 시행",
            "core": "미 상무부 BIS가 Proclamation 11052의 12월 4일 시행 전 폴리실리콘·파생제품 재고 사재기를 막는 임시 최종규칙을 시행했습니다.",
            "stage": "시행 중 — 2026년 9월 22일부터 12월 3일까지 적용되는 별도 집행 단계입니다.",
            "actual": "기존 수입자의 비정상 재고 축적을 감시하고 신규 수입자 물량을 제한하며 필요시 수입금지와 면제 절차를 적용하는 규칙입니다.",
            "timeline": "8월 6일 Proclamation 11052 발표 → 9월 22일 사재기 차단 규칙 발효 → 12월 4일 최저수입가격·관세 조치 시행",
            "why": "8월 6일 정책의 재보도가 아니라 시행 전 우회 재고축적을 차단하는 새 집행 규칙이라는 점이 핵심입니다.",
            "next": "BIS 수입금지·면제 결정, CBP 집행 변화, 12월 4일 본 조치 시행",
            "investment": "직접 기업 매출보다 미국향 폴리실리콘·잉곳·웨이퍼·셀·모듈 수입가격과 공급시점에 영향을 주는 통상 집행 변수입니다.",
            "korea": "한국 기업은 미국향 태양광 공급망 노출과 실제 수입·판매 계약이 확인되는 경우에만 실적 영향으로 연결합니다.",
            "impacts": "매출·마진·현금흐름, 수급, 시간표",
            "paths": "Section 232, 수입규제, 재고, 정책 타임라인",
            "sectors": "태양광/폴리실리콘, 관세/수출주",
            "priced_in": "중간. 8월 기본 조치는 알려졌지만 9월 22일 사재기 차단 집행 규칙은 별도 신규 단계입니다.",
            "counter": "개별 기업의 실제 수입금지나 매출 영향은 아직 별도 확인이 필요합니다.",
            "failure": "BIS·CBP의 실제 집행 변화와 수입량·가격 변화가 없으면 기업 실적 영향은 제한됩니다.",
        }
    if semantic_key == "polysilicon-11052-base":
        return {
            "revision": "polysilicon-11052-base-ko-v1",
            "event_date": "2026년 8월 6일",
            "title": "미국, 폴리실리콘 Section 232 최저수입가격·관세 조치",
            "core": "Proclamation 11052는 폴리실리콘과 파생 태양광 제품에 최저수입가격과 추가 관세를 도입하는 8월 6일 발표 정책입니다.",
            "stage": "기존 발표 재확인 단계 — 새 기사 URL만으로 신규 변화로 보지 않습니다.",
            "actual": "12월 4일 시행 예정인 기존 정책의 기본 조치입니다.",
            "timeline": "8월 6일 발표 → 12월 4일 시행",
            "why": "새 기사나 재인용 보도는 신규 정책 변화가 아니라 기존 Proclamation의 재노출일 수 있습니다.",
            "next": "세부 집행규칙, 면제·수입금지, CBP 집행 변화처럼 실제 조건이 바뀌는 경우만 신규 알림",
            "investment": "기존 발표 자체는 중복 알림하지 않고 실제 집행조건 변화만 추적합니다.",
            "korea": "미국향 태양광 공급망 노출 기업의 실제 계약·가격 변화가 확인될 때만 실적 연결합니다.",
            "impacts": "매출·마진·현금흐름, 시간표",
            "paths": "Section 232, 관세, 정책 타임라인",
            "sectors": "태양광/폴리실리콘, 관세/수출주",
            "priced_in": "높음. 8월 6일 공개된 기본 정책입니다.",
            "counter": "새 URL·새 해설기사만으로 정책이 바뀌었다고 볼 수 없습니다.",
            "failure": "기존 조건과 달라진 공식 집행 문구가 없으면 신규 알림에서 제외합니다.",
        }
    if rule.key == "us_china_ai_safety_talks":
        return {
            "revision": "us-china-ai-safety-talks-ko-v1",
            "event_date": "2026년 9월 20일",
            "title": "미·중, AI 안전 통지체계 협의: 정상회담 후속 확인",
            "core": "베선트·허리펑 회담에서 AI 안전 통지체계 제안이 논의됐습니다.",
            "stage": "장관급 협의 완료 단계 — 미국 측 제안은 확인됐지만 중국의 수용과 구체 제도는 아직 미확정입니다.",
            "actual": "미 재무장관 스콧 베선트가 허리펑 중국 부총리와의 회담에서 AI 안전 관련 상호 통지 메커니즘을 제안했습니다.",
            "timeline": "2026년 9월 19일 AI Force·신임 AI 차르 구상 발표 → 2026년 9월 20일 베선트·허리펑 AI·무역 회담 → 2026년 9월 24일 트럼프·시진핑 정상회담 일정",
            "why": "미국의 국내 AI 지휘체계 구상과 미·중 AI 안전 협의가 같은 주간에 연결되며, 규제·국가안보 정책축이 실제 협상 의제로 이동한 변화입니다.",
            "next": "9월 24일 정상회담 결과, AI 안전 통지체계 채택 여부, 적용 대상·통지 요건, 사이버안보·AI 무기화 범위, BIS 수출통제와의 관계",
            "investment": "직접 매출은 아직 없지만, 후속 합의가 첨단칩·클라우드·모델 배포 규칙으로 이어질 경우 AI 공급망의 판매 가능 시장과 규제비용이 바뀔 수 있습니다.",
            "korea": "한국장에서는 삼성전자·SK하이닉스 HBM과 반도체 장비·소재 중 실제 BIS 규정·라이선스 변경으로 연결되는 경우만 실적 변수로 봅니다.",
            "impacts": "매출·마진·현금흐름, 수급, 시간표",
            "paths": "미중 AI 협의, 정책 타임라인, 수출통제, 국가안보",
            "sectors": "반도체/AI, 클라우드/보안 AI, 미중 기술규제",
            "priced_in": "낮음~중간. 장관급 제안은 새 정보지만 최종 합의와 규정 반영 전에는 정책 기대 단계입니다.",
            "counter": "중국의 명확한 수용이나 공동문서가 아직 없고, 안전 협의가 첨단칩 규제 완화로 직결된다는 근거도 없습니다.",
            "failure": "정상회담 공동문구, 후속 실무협의, BIS·백악관 규정 변화가 없으면 외교 협의 수준에서 끝납니다.",
        }
    if rule.key == "us_fcc_upper_c_band_auction115":
        return {
            "revision": "us-fcc-upper-c-band-auction115-ko-v1",
            "event_date": "2026년 8월 3일",
            "title": "미 FCC, Upper C-band Auction 115 확정: 2027년 4월 27일 입찰 예정",
            "core": "FCC가 3.98~4.14GHz 160MHz를 20MHz×8블록, 총 3,248개 면허로 경매하는 Auction 115 일정을 공식화했습니다.",
            "stage": "경매 준비 단계 — 입찰 개시는 2027년 4월 27일 잠정 예정이며 실제 장비 발주는 낙찰·CAPEX 이후입니다.",
            "actual": (
                "미 본토 406개 PEA에 3,248개 면허를 공급합니다. Brendan Carr FCC 위원장의 1,000억달러 발언은 "
                "Auction 115 단일 금액이 아니라 향후 수년간 여러 주파수 경매의 누적 수입 전망입니다."
            ),
            "timeline": (
                "2026년 8월 3일 Auction 115 절차 공고 → 2026년 9월 17일 Carr 1,000억달러+ 다중경매 전망 → "
                "2027년 4월 27일 입찰 개시 예정 → 2030년 12월 31일 상위 75개 PEA 서비스 개시 가능 → "
                "2031년 7월 1일 나머지 지역 서비스 개시 기준"
            ),
            "why": (
                "주파수 확보가 통신사 CAPEX·기지국 증설의 선행조건이라는 점은 긍정적이지만, 2027년 경매와 실제 전국 서비스 개시 사이에 "
                "3~4년의 전환·항공고도계·위성사업자 정리 시차가 있다는 점이 핵심입니다."
            ),
            "next": (
                "최종 입찰절차·최저입찰가 → 적격 입찰자 → 낙찰자·낙찰액 → AT&T·Verizon·T-Mobile CAPEX → "
                "삼성전자·Ericsson·Nokia 장비수주 → 국내 부품사 실제 주문"
            ),
            "investment": (
                "국내 통신장비주는 경매액이 아니라 미국 통신사 CAPEX와 글로벌 장비사 발주가 실적 촉발 요인입니다. "
                "낙찰 이후 기지국·안테나·필터·DAS·프론트홀 발주가 확인될 때 실적 재평가가 강해집니다."
            ),
            "korea": (
                "직접 후보는 KMW·에이스테크·쏠리드·에치에프알입니다. 다만 FCC 경매 자체는 이들 기업의 수주가 아니며, "
                "삼성전자·Ericsson·Nokia 및 미국 통신사향 고객 승인·발주가 확인돼야 확정 매출로 구분합니다."
            ),
            "korea_candidates": (
                "직접 장비 후보: KMW·에이스테크 / 미국 매출 기반: 쏠리드 / 프론트홀·무선망 후보: 에치에프알 "
                "— 현재 Auction 115 관련 확정 수주 아님"
            ),
            "headwind": (
                "최대 역풍은 시간표입니다. 상위 75개 PEA도 신규 지상 무선서비스 개시는 2030년 12월 31일부터 가능하며 "
                "나머지 지역은 2031년 7월 1일 기준이라 2027년 경매 직후 전국 장비수요가 한꺼번에 발생하지 않습니다."
            ),
            "scope_note": (
                "1,000억달러는 Auction 115 한 번의 경매액이 아니라 FCC가 계획한 향후 여러 경매의 누적 가능 수입입니다."
            ),
            "backfill_note": "기존 공식 공고가 Telegram까지 전달되지 않아 이번에 누락 복구로 1회 전송합니다.",
            "secondary_source": (
                "Reuters | https://www.reuters.com/business/media-telecom/"
                "us-official-says-upcoming-spectrum-auctions-could-generate-more-than-100-billion-2026-09-17/"
            ),
            "impacts": "매출·마진·현금흐름, 수급, 시간표",
            "paths": "주파수 경매, 통신사 CAPEX, 장비 발주, 망 구축 시간표",
            "sectors": "통신장비/5G·6G, 안테나·필터, DAS·중계기, 프론트홀",
            "priced_in": "중간. 경매 일정과 1,000억달러 전망은 알려졌지만 낙찰자·통신사 CAPEX·장비 발주는 아직 미확정입니다.",
            "counter": (
                "경매 규모가 커도 사업자가 주파수 확보 뒤 CAPEX를 늦추거나 기존 장비 재활용 비중을 높이면 국내 장비사 매출 증가는 제한될 수 있습니다."
            ),
            "failure": (
                "낙찰 후 6~12개월 내 통신사 CAPEX 상향·삼성전자/Ericsson/Nokia 수주·국내 부품사 고객승인이 나오지 않으면 "
                "테마성 기대가 실적으로 이어지지 않습니다."
            ),
        }
    if rule.key == "us_congress_chinese_optical_transceiver_restriction":
        return {
            "revision": "us-congress-chinese-optical-transceiver-ko-v2",
            "event_date": "2026년 9월 25일",
            "title": "미 의회, 중국산 광트랜시버 국가안보 시스템 조달 제한 법안 발의",
            "core": "InnoLight·Eoptolink 계열 광트랜시버를 연방 국가안보 시스템 조달에서 제한하는 초당적 법안이 발의됐습니다.",
            "stage": "상원 법안 발의 단계 — 아직 미국 전체 상업용 데이터센터 수입금지나 시행 확정은 아닙니다.",
            "actual": (
                "InnoLight·Eoptolink와 자회사·계열사뿐 아니라 해당 업체의 펌웨어·소프트웨어·부품이 들어간 적용 대상 "
                "광트랜시버까지 포함하고, 시행 전 5년 전환기간을 둡니다."
            ),
            "timeline": (
                "2026년 6월 InnoLight Section 1260H 중국 군사기업 명단 추가 → "
                "2026년 9월 25일 초당적 조달 제한 법안 발의 → "
                "위원회 심사·상하원 통과·대통령 서명 여부 확인"
            ),
            "why": (
                "단순 FCC 검토가 아니라 군사기업 지정 이후 연방조달 제한으로 규제 연속선이 구체화됐고, "
                "Commerce가 미국·동맹국 생산능력과 신뢰 공급망 전략을 평가하도록 요구받는 점이 중요합니다."
            ),
            "next": (
                "War·Commerce 추가 지정기업, Commerce 생산능력 평가, 미국·동맹 증설, "
                "대체 공급원 부재 시 갱신형 면제 건수·의회 보고, 연방 조달 변경"
            ),
            "investment": (
                "단기 민간 데이터센터 물량이 즉시 이동하는 사건은 아니지만, 5년 조달 전환기간 동안 비중국 광모듈 공급사의 "
                "증설·고객 인증·장기계약을 앞당길 수 있는 수요 신호입니다."
            ),
            "korea": (
                "국내 보도상 후보는 오이솔루션·빛과전자(구 라이트론) 광트랜시버, 쏠리드 광통신장비, "
                "LS전선·대한전선 광케이블입니다. 미국 정부 지정·연방조달 수주가 확인된 기업은 아직 없어 기대감 단계로만 구분합니다."
            ),
            "korea_candidates": (
                "직접 제품 후보: 오이솔루션·빛과전자(구 라이트론) / 인접: 쏠리드 / 간접 인프라: LS전선·대한전선 "
                "— 미국 정부 지정·연방조달 수주 미확정"
            ),
            "headwind": (
                "Reuters 기준 Coherent·Lumentum이 대체품을 공급하지만 중국 업체 물량을 단기간 전면 대체할 생산능력은 부족합니다. "
                "공급 부족이 심하면 면제 확대·AI 인프라 구축 지연이 먼저 나타날 수 있습니다."
            ),
            "scope_note": (
                "법안은 연방정부 국가안보 시스템 조달 제한이며 미국 전체 민간 데이터센터의 즉시 수입금지가 아닙니다. "
                "공식 원문은 5년 전환기간을 두며, '5년 내 기존 부품 전면 교체 의무'로 단정하지 않습니다."
            ),
            "impacts": "매출·마진·현금흐름, 수급, 시간표",
            "paths": "연방조달, 공급망, 생산능력, 정책 타임라인",
            "sectors": "광트랜시버/광통신, AI 데이터센터 네트워크, 중국 대체 공급망",
            "priced_in": "중간. 발의 사실은 알려졌지만 실제 규제 강도는 통과 여부·추가 지정·면제 규모·대체 생산능력이 결정합니다.",
            "counter": (
                "적용 범위는 연방정부 국가안보 시스템입니다. 대체 공급원이 없으면 제한적·갱신 가능한 면제가 가능하고 "
                "각 면제는 의회에 보고되므로 면제 규모가 크면 실질 규제효과가 약해질 수 있습니다."
            ),
            "failure": (
                "법안이 위원회에서 진전되지 않거나, 광범위한 면제가 반복되거나, 미국·동맹 생산능력 확대가 지연되면 "
                "비중국 공급사의 실제 수주 전환은 늦어집니다."
            ),
        }
    if rule.key == "trump_direct_policy_remarks_watch":
        return trump_story_profile(title)
    if rule.key == "global_extreme_heat_mortality_watch":
        return heat_mortality_story_profile(title)
    if rule.key == "iran_hormuz_military_escalation":
        return iran_hormuz_story_profile(title)
    return None


def story_display_title(rule: StoryRule, items: list[dict]) -> str:
    profile = item_story_profile(rule, items)
    if profile:
        return str(profile["title"])
    return rule.title


def story_summary_lines(rule: StoryRule, items: list[dict], limit: int = 3) -> list[str]:
    if rule.key != "trump_direct_policy_remarks_watch":
        return []
    lines: list[str] = []
    for idx, item in enumerate(items[:limit], start=1):
        lines.append(
            f"- 주요 보도 {idx}: {korean_trump_story_title(str(item.get('title', '')))} "
            f"({item.get('source', '확인 불가')}, {item.get('published_kst', '시각 확인 불가')})"
        )
    return lines


def is_ai_force_alert(alert: dict) -> bool:
    rule = alert.get("rule")
    items = alert.get("items") or []
    if not rule or not items:
        return False
    profile = item_story_profile(rule, items)
    return bool(
        rule.key == "us_china_ai_safety_talks"
        or (
            profile
            and str(profile.get("revision") or "").startswith("trump-ai-force-czar-")
        )
    )


def dedupe_alerts_for_display(alerts: list[dict]) -> list[dict]:
    """Keep only the newest alert for each rendered decision headline."""
    output: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for alert in alerts:
        rule = alert.get("rule")
        items = alert.get("items") or []
        if not rule or not items:
            continue
        if rule.key in {"eu_china_hybrid_vehicle_safeguard", "eu_china_sector_import_safeguards"}:
            key = (rule.key, semantic_policy_event_key(items[0]) or story_display_title(rule, items).strip())
        else:
            key = (str(getattr(rule, "key", "") or ""), story_display_title(rule, items).strip())
        if key in seen:
            continue
        seen.add(key)
        output.append(alert)
    return output


def alert_latest_kst(alert: dict) -> str:
    items = alert.get("items") or []
    return max((str(item.get("published_kst", "")) for item in items), default="")


def suppress_china_robot_reprints(alerts: list[dict], covered: bool) -> list[dict]:
    if not covered:
        return alerts
    filtered = []
    for alert in alerts:
        if alert["rule"].key == "china_mofcom_export_controls_tariffs":
            remaining = [item for item in alert["items"] if not china_robot_reprint(item)]
            if not remaining:
                continue
            alert = {**alert, "items": remaining,
                     "fingerprint": story_event_fingerprint(alert["rule"], remaining),
                     "legacy_fingerprint": fingerprint(alert["rule"], remaining)}
        filtered.append(alert)
    return filtered


def source_bits(items: list[dict], limit: int = 1) -> str:
    bits: list[str] = []
    for item in items[:limit]:
        published = parse_kst_iso(str(item.get("published_kst") or ""))
        published_label = (
            f"{published.year}년 {published.month}월 {published.day}일 {published:%H:%M} KST"
            if published
            else "확인 불가"
        )
        if item.get("published_precision") == "date" and published:
            date_label = f"{published.year}년 {published.month}월 {published.day}일"
            provenance = (f"{item.get('supply_date_label', '절차 기준일')} {date_label}" if item.get("supply_event")
                          else f"원문 공개일 {date_label} · 시각 미공개")
        else:
            provenance = f"원천시각 {published_label}"
        bits.append(f"[{item['source']}]({item['link']}) · {provenance}")
    return " / ".join(bits) if bits else "확인 불가"


def short_text(value: object, limit: int = 120) -> str:
    text = clean_text(str(value or ""))
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def split_display_values(value: object) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        return [clean_text(str(part)) for part in value if clean_text(str(part))]
    text = clean_text(str(value or ""))
    if not text:
        return []
    return [part.strip() for part in re.split(r"[,|]", text) if part.strip()]


def join_short_values(value: object, max_items: int = 3, fallback: str = "확인 필요") -> str:
    values = split_display_values(value)
    if not values:
        return fallback
    return ", ".join(values[:max_items])


def compact_core(rule: StoryRule, items: list[dict]) -> str:
    profile = item_story_profile(rule, items)
    if profile:
        return str(profile["core"])
    return rule.core


def compact_investment_view(rule: StoryRule, items: list[dict]) -> str:
    profile = item_story_profile(rule, items)
    if profile:
        return str(profile["investment"])
    return short_text(rule.point, 125)


def compact_korea_market_view(rule: StoryRule, items: list[dict]) -> str:
    profile = item_story_profile(rule, items)
    if profile:
        return str(profile["korea"])
    return short_text(f"{join_short_values(rule.sectors, max_items=3)} 중심으로 공식 원문과 한국 기업 직접 노출만 확인합니다.", 125)


def compact_priced_in(rule: StoryRule, items: list[dict]) -> str:
    profile = item_story_profile(rule, items)
    if profile:
        return str(profile["priced_in"])
    if rule.key == "iran_hormuz_military_escalation":
        return "낮음~중간. 신규 상선 피격과 재공격은 휴전 붕괴 확률을 다시 높이는 새 정보입니다."
    if rule.key == "trump_direct_policy_remarks_watch":
        return "낮음~중간. 발언은 빠르게 반영되지만 공식 문서 전에는 되돌림도 빠릅니다."
    return "낮음~중간. 공식 문서·시행일·적용 대상 확인 전까지는 예비 재료입니다."


def compact_failure_signal(rule: StoryRule, items: list[dict]) -> str:
    profile = item_story_profile(rule, items)
    if profile:
        return str(profile["failure"])
    if rule.key == "iran_hormuz_military_escalation":
        return "미 국방부·CENTCOM 후속, 통항 감소, 유가·운임·환율 반응이 없으면 단발성 충돌로 약화됩니다."
    if rule.key == "trump_direct_policy_remarks_watch":
        return "백악관/부처 후속, 유가·환율·운임·방산 티커 반응이 없으면 단발성 발언으로 제외합니다."
    return "공식 원문, 시행일, 적용 대상, 한국 기업 직접 노출이 확인되지 않으면 제외합니다."


def compact_counter(rule: StoryRule, items: list[dict]) -> str:
    profile = item_story_profile(rule, items)
    if profile:
        return str(profile["counter"])
    if rule.key == "iran_hormuz_military_escalation":
        return "단발성 보복 뒤 추가 공격이 멈추고 상선 통항이 유지되면 유가·운임 충격은 빠르게 되돌릴 수 있습니다."
    return "공식 문서·시행일·적용 범위가 아직 없다는 점입니다."


def is_trump_iran_item(rule: StoryRule, items: list[dict]) -> bool:
    if rule.key != "trump_direct_policy_remarks_watch" or not items:
        return False
    title = clean_story_title(str(items[0].get("title", ""))).lower()
    return "iran" in title or "이란" in title


def compact_impacts(rule: StoryRule, items: list[dict]) -> str:
    profile = item_story_profile(rule, items)
    if profile:
        return str(profile["impacts"])
    mapped = ["매출·마진·현금흐름" if value == "돈 버는 능력" else value for value in split_display_values(rule.impacts)]
    return join_short_values(mapped, max_items=4, fallback="의사결정 영향 제한적")


def compact_paths(rule: StoryRule, items: list[dict]) -> str:
    profile = item_story_profile(rule, items)
    if profile:
        return str(profile["paths"])
    return join_short_values(rule.paths, max_items=4, fallback="정책 타임라인")


def compact_sectors(rule: StoryRule, items: list[dict]) -> str:
    profile = item_story_profile(rule, items)
    if profile:
        return str(profile["sectors"])
    return join_short_values(rule.sectors, max_items=3, fallback="정책/규제 일반")


def compact_policy_core(value: object, fallback: object = "", limit: int = 50) -> str:
    # Preserve the sourced action and its qualifications; never turn a clipped noun into a sentence.
    return re.sub(r"\s+", " ", str(value or fallback or "확인 불가")).strip()


def compact_explanation_lines(rule: StoryRule, items: list[dict], explain_item: dict) -> list[str]:
    ensure_explained(explain_item)
    title = story_display_title(rule, items)
    core = compact_policy_core(compact_core(rule, items), fallback=title)
    profile = item_story_profile(rule, items)
    if profile and rule.key == supply_signals.RULE_KEY:
        return supply_signals.lines(profile)
    if (
        profile
        and rule.key == "global_korea_policy_shock_broad"
        and semantic_policy_event_key(items[0]) == KOREA_OCTG_AD_REVIEW_EVENT
    ):
        return [
            f"- 핵심: {core}",
            "- 예비 덤핑마진:",
            *(f"  • {fact}" for fact in profile["actual_bullets"]),
            "- 재심 철회 9개사:",
            *(f"  • {fact}" for fact in profile["rescission_bullets"]),
            "- 현금예치율:",
            *(f"  • {fact}" for fact in profile["deposit_bullets"]),
            "- 절차 일정:",
            *(f"  • {step}" for step in profile["timeline_items"]),
            f"- 적용 범위: {profile['scope_note']}",
            f"- 다음 확인: {profile['next']}",
            f"- 문서 식별: {profile['secondary_source']}",
        ]
    if profile and rule.key == FCC_OPTICS_RULE and semantic_policy_event_key(items[0]) == FCC_OPTICS_FOLLOWUP:
        return [
            f"- 핵심: {core}",
            *(f"- {fact}" for fact in profile["actual_bullets"]),
            f"- 현재 단계: {profile['stage']}",
            f"- 다음 확인: {profile['next']}",
        ]
    if (
        profile
        and rule.key == NDAA_KEY
        and items
        and items[0].get("official_direct_verified") is True
        and items[0].get("ndaa_event_key") == NDAA_UGV_EVENT_KEY
    ):
        published = parse_kst_iso(str(items[0].get("published_kst") or ""))
        published_label = (
            f"{published.year}년 {published.month}월 {published.day}일"
            if published else "확인 불가"
        )
        return [
            "- 입법 단계: H.R. 11244 하원 규칙위 발의 문안(as introduced)이며 아직 통과·제정 전입니다. Sec. 852로 10 U.S.C. §4866 신설을 제안합니다.",
            "- 금지안: 법 제정 1년 뒤부터 국방장관의 대상 UGV 조달·임차·기타 확보를 금지합니다.",
            "- 대상 기업·국가: 대상국에 주된 사업장을 둔 기업, 대상국 정부의 영향·통제를 받는다고 국방장관이 판단한 기업 및 그 자회사·계열사입니다. 대상국은 북한·중국·러시아·이란입니다.",
            "- 대상 UGV: 지상에서 움직이고 원격 명령 또는 센서 자료에 따라 작동하는 차량·기계장치입니다. 휴머노이드·모바일 로보틱스·원격감시 차량·자율순찰 기술과 탑재체·외부 제어장치도 포함합니다.",
            "- 예외 1: 미국 국익에 부합하고 조달·운용의 유일한 목적이 전자전·정보전·사이버보안 연구·평가·훈련·시험·분석, UGV·대UGV 기술 개발, 대테러·방첩·경호 또는 연방범죄·국가안보 수사(포렌식 포함)일 때 적용 제외가 가능합니다.",
            "- 예외 2: 운용 전에 대상 외국 기업과 데이터 송수신을 차단하고, 국방장관이 국가안보·사이버보안 위험이 없다고 판단하면 적용 제외가 가능합니다.",
            "- 적용 한계·시장: 조달 제한안이며 일반 민간 판매 금지나 기존 장비의 일괄 운용 금지는 이 조항에서 확인되지 않습니다. 한국 업체의 미 국방부 계약·중국계 공급망 노출도 확인되지 않았습니다.",
            f"- 일정: 2026년 12월 8일 17:30 ET PDF 인쇄 · {published_label} 공개 · 12월 9일 12:00 ET(한국시간 12월 10일 02:00) 하원 규칙위 청문회 예정.",
            "- 다음 확인: 청문회·위원회 및 본회의 처리, 수정 문안에서 Sec. 852 유지 여부, 상원·최종 법률의 범위와 시행일을 확인합니다.",
        ]
    if profile and profile.get("stage"):
        published = parse_kst_iso(str(items[0].get("published_kst") or "")) if items else None
        published_label = (
            f"{published.year}년 {published.month}월 {published.day}일"
            if published
            else "확인 불가"
        )
        event_date = str(profile.get("event_date") or "").strip() or published_label
        timeline_parts = [
            part.strip()
            for part in str(profile.get("timeline") or "").split(" → ")
            if part.strip()
        ]
        timeline_lines = ["- 타임라인:"]
        timeline_lines.extend(f"  • {part}" for part in timeline_parts)
        facts = profile.get("actual_bullets") or [profile.get("actual")]
        detail_lines = [f"- 실제 내용: {facts[0]}", *(f"  • {fact}" for fact in facts[1:])]
        return [
            f"- 핵심: {core}",
            *detail_lines,
            f"- 현재 단계: {profile.get('stage')}",
            f"- {profile.get('event_date_label', '발표일')}: {event_date}",
            *([f"- 공개일: {published_label}"] if profile.get("show_publication_date") else []),
            *timeline_lines,
            *([f"- 국내 관련 기업: {profile.get('korea_candidates')}"] if profile.get("korea_candidates") else []),
            *([f"- 범위 주의: {profile.get('scope_note')}"] if profile.get("scope_note") else []),
            *([f"- 알림 상태: {profile.get('backfill_note')}"] if profile.get("backfill_note") else []),
            *([f"- 보조 출처: {profile.get('secondary_source')}"] if profile.get("secondary_source") else []),
            f"- 다음 확인: {profile.get('next')}",
        ]
    return [f"- 핵심: {core}"]


def alert_confirmation_status(rule: StoryRule, items: list[dict]) -> tuple[str, str]:
    """Return a conservative status, upgrading only first-party verified events."""
    if rule.key == supply_signals.RULE_KEY and items:
        if items[0].get("supply_analysis") is True:
            return "후속 분석", "기사 본문에 근거한 공급망 후속 분석 · 신규 규제 확정 아님"
        if items[0].get("official_direct_verified") is True and semantic_policy_event_key(items[0]).startswith("supply:"):
            return "공식 확인", "공식 문서의 해당 단계 확인"
        return "공식 확인 전", "언론 보도 · 해당 조치의 공식 확인 전"
    if (
        rule.key == "global_korea_policy_shock_broad"
        and items
        and semantic_policy_event_key(items[0]) == KOREA_OCTG_AD_REVIEW_EVENT
    ):
        return "공식 확인", "Federal Register 2026-24848 원문·덤핑마진·예비절차 검증·상계관세 결정 아님"
    if rule.key == CHINA_SUPPLY_RULE and items and semantic_policy_event_key(items[0]) in CHINA_SUPPLY_CASES:
        return "공고·보도 확인", "공식 공고와 기사 본문 확인·기업별 영향은 각 보도에 귀속"
    if rule.key == CHINA_ROBOT_RULE and items and semantic_policy_event_key(items[0]) == CHINA_ROBOT_CONTEXT:
        return "공고·보도 확인", "공식 공고와 기사 본문 확인·테슬라 실제 영향 미확인"
    if rule.key == CHINA_ROBOT_RULE and items and semantic_policy_event_key(items[0]) == CHINA_ROBOT_EVENT:
        return "공식 확인", "중국 상무부·해관총서 제63호 원문·품목·시행일 확인"
    if rule.key == JETSON_EXPORT_RULE:
        if any(
            item.get("official_api_verified") is True
            and item.get("official_direct_verified") is True
            and str(item.get("jetson_document_number") or "")
            for item in items
        ):
            return "공식 확인", "Federal Register/BIS 문서 원문·제품 범위 직접 검증"
        return "공식 확인 전", "Reuters 인용 보도 확인·수출통제 공식문서 미확인"
    if rule.key == FCC_OPTICS_RULE and items and semantic_policy_event_key(items[0]) == FCC_OPTICS_FOLLOWUP:
        return "공식 확인 전", "로이터 후속 보도 본문 확인"
    if rule.key == NDAA_KEY and items and items[0].get("official_direct_verified") is True and items[0].get("ndaa_event_key"):
        return "공식 확인", "미 의회 공식 행동·발표 원문 확인·법적 처리 단계와 시행은 별도 표시"
    if rule.key == BIS_GPU_REMOTE_KEY and any(
        x.get("official_api_verified") is True
        and str(x.get("bis_gpu_remote_stage") or "").startswith("official-public-inspection-")
        and str(x.get("link") or "").startswith("https://www.federalregister.gov/public-inspection/")
        for x in items
    ):
        return "공식 공개열람", "BIS 규칙 본문·문서번호 확인·관보 정식 게재와 효력 발생 확인 전"
    if rule.key == BIS_GPU_REMOTE_KEY and any(
        x.get("official_api_verified") is True
        and str(x.get("bis_gpu_remote_stage") or "").startswith("official-")
        and str(x.get("link") or "").startswith("https://www.federalregister.gov/")
        for x in items
    ):
        return "공식 확인", "미 연방관보·BIS 신규 문서 본문·주제 검증"
    if rule.key == "us_fcc_800mhz_uas_cellular_authorization" and any(
        x.get("official_direct_verified") is True
        and x.get("fcc_800_uas_stage") == "adopted"
        and x.get("link") == FCC_800_UAS_RELEASE_SOURCES[0][0]
        for x in items
    ):
        return "공식 확인", "FCC 2026년 10월 29일 최종 의결 보도자료 원문 검증"
    if rule.key == "eu_china_hybrid_vehicle_safeguard" and any(
        item.get("official_direct_verified") is True
        and item.get("eu_hybrid_stage") == "government-understanding"
        and str(item.get("link") or "") in {row[0] for row in EU_HYBRID_OFFICIAL}
        for item in items
    ):
        return "공식 확인", "정부 간 수출조정 합의 공식 확인·35만 대와 시행 일정은 언론 보도"
    # Sector/furniture import quotas have no confirmed implementing regulation.
    # A verified Bloomberg story remains media-stage, not a final EU act.
    if rule.key == MOFCOM_TECH_48["key"] and any(
        item.get("official_direct_verified") is True
        and item.get("mofcom_tech_48_stage") == "draft-with-registration-active"
        and str(item.get("link") or "") in MOFCOM_TECH_48["urls"]
        for item in items
    ):
        return "공식 확인", "중국 상무부·과학기술부 2026년 제48호 공고 원문 확인"
    if rule.key in FCC_VERIFIED_CASES and any(
        item.get("official_direct_verified") is True
        and str(item.get("link") or "") == FCC_VERIFIED_CASES[rule.key]["url"]
        for item in items
    ):
        return "공식 확인", "FCC 해당 조치 원문·적용대상·발표일 직접 검증"
    if rule.key == "us_dhs_deepseek_federal_civilian_exclusion" and any(
        (item.get("official_api_verified") is True
         and "2026-21447" in str(item.get("link") or ""))
        or (item.get("official_direct_verified") is True
            and "govinfo.gov/content/pkg/FR-2026-10-20/html/2026-21447.htm" in str(item.get("link") or ""))
        for item in items
    ):
        return "공식 확인", "미 연방관보 2026-21447·DHS-2026-0628 직접 검증"
    if rule.key == "us_treasury_coins_biotechnology_outbound_nprm" and any(
        (item.get("official_direct_verified") is True
         and str(item.get("link") or "").rstrip("/") == "https://home.treasury.gov/news/press-releases/sb0667")
        or (item.get("official_api_verified") is True
            and "2026-21786" in str(item.get("link") or ""))
        for item in items
    ):
        return "공식 확인", "미 재무부 10월 22일 규칙안 또는 연방관보 2026-21786 원문 검증"
    if rule.key in MOFCOM_2026_POLICY_NOTICES and any(
        item.get("official_direct_verified") is True
        and item.get("mofcom_notice_key") == rule.key
        and str(item.get("link") or "") in MOFCOM_2026_POLICY_NOTICES[rule.key]["urls"]
        for item in items
    ):
        return "공식 확인", "중국 상무부 공식 공고 원문·문서번호·세부 성능코드·시행일 대조 완료"
    if (
        rule.key == "us_treasury_outbound_ai_robotics_enforcement"
        and any(
            item.get("official_direct_verified") is True
            and str(item.get("link") or "").lower().rstrip("/") in {
                "https://home.treasury.gov/news/press-releases/sb0652",
                "https://content.govdelivery.com/accounts/ustreas/bulletins/42e501d",
            }
            for item in items
        )
    ):
        return "공식 확인", "미 재무부 OISP 공식 보도자료 확인 완료"
    if (
        rule.key in {
            "us_dow_project_meridian_future_warfare",
            "us_dow_autonomous_warfare_execution",
        }
        and any(
            "army.mil" in str(item.get("link") or "").lower()
            or "mitre.org" in str(item.get("link") or "").lower()
            or str(item.get("source") or "").strip().lower() in {"u.s. army", "us army", "mitre"}
            for item in items
        )
    ):
        return "공식 확인", "미 육군·MITRE 1차 자료 확인 완료"
    if (
        rule.key in {
            "us_fcc_space_nepa_reform",
            "us_fcc_satellite_spectrum_abundance",
            "us_fcc_satellite_spectrum_followon_fnprm",
        }
        and any(
            "fcc.gov" in str(item.get("link") or "").lower()
            or "federal communications commission" in str(item.get("source") or "").lower()
            or str(item.get("source") or "").strip().lower() == "fcc"
            for item in items
        )
    ):
        return "공식 확인", "미 FCC 공식자료 확인 완료"
    if (
        rule.key == "us_fcc_chinese_optical_transceiver_ban"
        and any(
            "fcc.gov" in str(item.get("link") or "").lower()
            or "docs.fcc.gov" in str(item.get("link") or "").lower()
            or "federalregister.gov" in str(item.get("link") or "").lower()
            or "federal communications commission" in str(item.get("source") or "").lower()
            or str(item.get("source") or "").strip().lower() == "fcc"
            for item in items
        )
    ):
        return "공식 확인", "미 FCC·연방관보 공식자료 확인 완료"
    if (
        rule.key == "us_fcc_upper_c_band_auction115"
        and any(
            "federalregister.gov" in str(item.get("link") or "").lower()
            or "u.s. federal register" in str(item.get("source") or "").lower()
            or "미 연방관보 fcc" in str(item.get("source") or "").lower()
            for item in items
        )
    ):
        return "공식 확인", "미 연방관보 FCC Auction 115 원문 확인 완료"
    if (
        rule.key == "us_congress_chinese_optical_transceiver_restriction"
        and any(
            "mccormick.senate.gov" in str(item.get("link") or "").lower()
            or "u.s. senate" in str(item.get("source") or "").lower()
            for item in items
        )
    ):
        return "공식 확인", "미 상원의원 공식 보도자료 확인 완료"
    return "공식 확인 전", "공식 원문/후속 문서 확인 전"


def render_alert_section(rule: StoryRule, items: list[dict], now: dt.datetime, index: int, source_limit: int = 1) -> list[str]:
    display_title = story_display_title(rule, items)
    sources = source_bits(items, source_limit)
    source_names = ", ".join(dict.fromkeys(str(item["source"]) for item in items[:3]))
    matched = {rule.key: ["EU", "Korea", "policy"] if rule.key.startswith("eu_korea_") else ["trusted policy news"]}
    if rule.key == "us_japan_korea_smr_moc_state_watch":
        matched["state_smr_moc_policy"] = ["moc", "smr", "samsung c&t", "bwrx-300"]
    status_label, status_detail = alert_confirmation_status(rule, items)
    explain_item = {
        "title": rule.title,
        "source": source_names,
        "summary": f"{rule.core} {rule.point}",
        "status": status_label,
        "policy_plain_summary": rule.core,
        "investment_view": rule.point,
        "counter": rule.counter,
        "sectors": rule.sectors,
        "impacts": list(rule.impacts),
        "paths": list(rule.paths),
        "eu_korea_policy_watch": rule.key.startswith("eu_korea_"),
        "eu_policy_category": rule.key if rule.key.startswith("eu_korea_") else "",
        "eu_korea_steel_policy_watch": rule.key == "eu_korea_steel_safeguard_relief",
        "trusted_policy_rule_key": rule.key,
        "matched": matched,
    }
    ensure_explained(explain_item)

    # A mixed bundle's header cannot identify which individual report is preliminary.
    if status_label == "공식 확인 전" and "공식 확인 전" not in status_detail:
        status_detail = f"공식 확인 전 · {status_detail}"
    return [
        f"{index}. {display_title}",
        f"- 확인 상태: {status_detail}. 확인 소스: {source_names or '확인 불가'}.",
        *compact_explanation_lines(rule, items, explain_item),
        f"- 출처: {sources} · 조회 {now:%H:%M KST}",
        "",
    ]


def render_auction115_compact_body(now: dt.datetime) -> str:
    fcc_url = (
        "https://www.federalregister.gov/documents/2026/08/03/2026-15725/"
        "auction-of-flexible-use-licenses-in-the-upper-c-band-for-next-generation-wireless-services-scheduled"
    )
    reuters_url = (
        "https://www.reuters.com/business/media-telecom/"
        "us-official-says-upcoming-spectrum-auctions-could-generate-more-than-100-billion-2026-09-17/"
    )
    return "\n".join([
        f"{now:%Y년 %m월 %d일 %H:%M KST} · FCC 공식 확인",
        "- 핵심: FCC가 상단 C대역 3.98~4.14GHz(160MHz) 면허 3,248개를 경매합니다.",
        "- 1,000억달러: Auction 115 단일액 아님 · 향후 여러 경매 누적 전망",
        "- 국내: KMW·에이스테크 / 쏠리드 / 에치에프알 — Auction 115 확정 수주 아님",
        "- 타임라인: 2027년 4월 27일 경매 예정 · 지상 서비스 개시 가능일: 상위 75개 PEA 2030년 12월 31일, 기타 2031년 7월 1일(미 현지)",
        f'- 다음: 낙찰자 → 통신사 CAPEX → 삼성전자·Ericsson·Nokia 수주 → 국내 주문 · <a href="{reuters_url}">Reuters</a>',
        f'- 출처: <a href="{fcc_url}">FCC 원문</a>',
    ]) + "\n"



def _self_test_mofcom_tech_48() -> None:
    rule = next(r for r in STORY_RULES if r.key == MOFCOM_TECH_48["key"])
    example = " ".join(MOFCOM_TECH_48["markers"]) + " 40项技术 23项 5项 12项 2026年10月16日 11月15日"
    assert mofcom_tech_48_body_verified(example)
    assert mofcom_tech_48_body_verified(example.replace("中国禁止出口限制出口技术目录", "中国禁止出口 限制出口技术目录"))
    assert not mofcom_tech_48_body_verified(example.replace("第48号", "第49号"))
    item = {
        "title": rule.title, "description": example, "source": MOFCOM_TECH_48["source"],
        "link": MOFCOM_TECH_48["urls"][0],
        "published_kst": "2026-10-16T16:00:00+09:00",
        "official_direct_verified": True,
        "mofcom_tech_48_stage": "draft-with-registration-active",
    }
    assert has_required_terms(rule.title + " " + example, rule)
    assert alert_confirmation_status(rule, [item])[0] == "공식 확인"
    assert alert_confirmation_status(rule, [{**item, "official_direct_verified": False}])[0] == "공식 확인 전"
    expected = "china-mofcom-2026-technology-48-draft-preregistration-2026-10-16"
    assert semantic_policy_event_key(item) == expected
    assert semantic_policy_event_key({**item, "link": MOFCOM_TECH_48["urls"][1]}) == expected
    assert "11월 15일" in str(item_story_profile(rule, [item])["timeline"])
    assert "금지 제안 14개" in " ".join(item_story_profile(rule, [item])["actual_bullets"])
    assert semantic_policy_event_key(item) != "china-mofcom-2026-notice-49-announced"
    biotech_only = {
        "title": "China adopts final technology export catalogue for biotechnology",
        "description": "China finalizes the technology export catalogue with biotechnology restrictions.",
        "source": "Reuters", "published_kst": "2026-11-18T14:00:00+09:00",
    }
    assert semantic_policy_event_key(biotech_only).startswith("china-mofcom-technology-catalogue-final-")
    assert has_required_terms(" ".join((biotech_only["title"], biotech_only["description"], biotech_only["source"])), rule)
    assert rule.key in {r.key for r in STORY_RULES}
    later = {**item, "title": "China adopts final catalogue for biotechnology and AI technology export",
             "description": "China finalizes the technologies prohibited or restricted from export catalogue covering biotechnology and artificial intelligence.",
             "source": "Reuters", "official_direct_verified": False, "mofcom_tech_48_stage": ""}
    assert semantic_policy_event_key(later) != expected, "final export catalogue must not merge with the draft"
    assert "후속 보도" in str(item_story_profile(rule, [later])["stage"])

def _self_test_eu_china_trade_events() -> None:
    rules = {r.key: r for r in STORY_RULES}
    hybrid = rules["eu_china_hybrid_vehicle_safeguard"]
    sector = rules["eu_china_sector_import_safeguards"]
    official = {
        "title": hybrid.title,
        "description": "中国商务部 中欧混动汽车 2024年10.7万辆 2025年30.2万辆 非歧视 世贸组织",
        "link": EU_HYBRID_OFFICIAL[0][0], "source": "중국 상무부",
        "published_kst": "2026-10-12T00:00:00+09:00",
        "official_direct_verified": True, "eu_hybrid_stage": "government-understanding",
    }
    expected = "eu-china-hybrid-safeguard-understanding-2026-10-09"
    assert semantic_policy_event_key(official) == expected
    assert alert_confirmation_status(hybrid, [official])[0] == "공식 확인"
    assert alert_confirmation_status(hybrid, [{**official, "official_direct_verified": False}])[0] == "공식 확인 전"
    reprint = {
        "title": "EU agrees to cap China hybrid vehicle quota at 350,000 annually",
        "description": "European Union and China hybrid import safeguard 350,000 cap",
        "source": "Reuters", "link": "https://example.org/reprinted-headline",
        "published_kst": "2026-10-13T10:00:00+09:00",
    }
    assert semantic_policy_event_key(reprint) == expected
    assert story_event_fingerprint(hybrid, [official]) == story_event_fingerprint(hybrid, [reprint])
    next_stage = {
        **reprint,
        "title": "European Commission proposes draft implementing regulation on China hybrid quota",
    }
    assert semantic_policy_event_key(next_stage) != expected
    assert "집행규정" in str(item_story_profile(hybrid, [next_stage])["actual_bullets"])
    plan = {
        "title": "EU plans more Chinese import curbs on chemicals, furniture and machinery",
        "description": "EU China chemicals furniture machinery safeguard import quotas could come in early 2027",
        "link": EU_SECTOR_PRESS_CASES[0][0], "source": "BusinessMirror (Bloomberg 보도 인용)",
        "published_kst": "2026-10-26T00:00:00+09:00",
        "eu_sector_stage": "furniture-reported",
    }
    older = {
        **plan, "title": "EU ministers discuss chemical and machinery safeguards",
        "description": "EU China chemicals and machinery import safeguard talks",
        "eu_sector_stage": "chemicals-discussed",
        "published_kst": "2026-10-23T00:00:00+09:00",
    }
    assert semantic_policy_event_key(plan) != semantic_policy_event_key(older)
    assert alert_confirmation_status(sector, [plan])[0] == "공식 확인 전"
    assert "확정 전" in str(item_story_profile(sector, [plan])["stage"])
    seen = {
        "furniture": semantic_policy_event_key(plan),
        "hybrid": semantic_policy_event_key(official),
    }
    assert len(set(seen.values())) == 2
    observed = [round(350000 * 1.06 ** year) for year in range(4)]
    assert observed == [350000, 371000, 393260, 416856]
    assert sum(observed) == 1531116
    # No Korea-wide 350k cap or retroactive legal effectiveness in the report.
    assert "모든 수입차의 합계가 아닙니다" in " ".join(item_story_profile(hybrid, [official])["actual_bullets"])
    assert "시행규정" in hybrid.follow_up


def _self_test_mofcom_2026_notices() -> None:
    _self_test_mofcom_tech_48()
    rules = {rule.key: rule for rule in STORY_RULES}
    before = dt.datetime(2026, 10, 20, 9, tzinfo=KST)
    after = dt.datetime(2026, 11, 18, 9, tzinfo=KST)
    assert mofcom_notice_stage(before) == "announced"
    assert mofcom_notice_stage(after) == "effective-date-arrived"
    for key, spec in MOFCOM_2026_POLICY_NOTICES.items():
        raw = " ".join((*spec["markers"], "无人驾驶航空器 掘进机 盾构机 挖泥船"))
        assert mofcom_notice_body_verified(raw, key)
        assert not mofcom_notice_body_verified(
            raw.replace(f"第{spec['number']}号", "第99号"), key
        ), "other notice must not pass first-party guard"
        official = {
            "title": rules[key].title,
            "description": raw,
            "link": spec["urls"][0],
            "source": spec["source"],
            "published_kst": "2026-10-19T16:00:00+09:00",
            "official_direct_verified": True,
            "mofcom_notice_key": key,
            "mofcom_stage": "announced",
        }
        effective = {**official, "mofcom_stage": "effective-date-arrived"}
        assert alert_confirmation_status(rules[key], [official])[0] == "공식 확인"
        assert semantic_policy_event_key(official) != semantic_policy_event_key(effective)
        assert story_event_fingerprint(rules[key], [official]) != story_event_fingerprint(rules[key], [effective])
        assert story_event_fingerprint(rules[key], [official]) == story_event_fingerprint(
            rules[key], [{**official, "link": spec["urls"][1]}]
        ), "official mirrors must have one stable policy event"
        spoofed = {**official, "official_direct_verified": False}
        assert alert_confirmation_status(rules[key], [spoofed])[0] == "공식 확인 전"
        assert not semantic_policy_event_key(spoofed).startswith("china-mofcom-2026-notice-")
        assert item_story_profile(rules[key], [official])["event_date"] == "2026년 10월 19일"
        assert item_story_profile(rules[key], [effective])["event_date"] == "2026년 11월 18일"

def _self_test_fcc_800_uas_event() -> None:
    rule = next(r for r in STORY_RULES if r.key == "us_fcc_800mhz_uas_cellular_authorization")
    official_body = (
        "October 29, 2026. Today, the Federal Communications Commission voted to "
        "modernize the 800 MHz Cellular band to unlock 50 megahertz for drones "
        "and unmanned aircraft systems in a final Report and Order FCC 26-72."
    )
    assert fcc_800_uas_adoption_body_verified(official_body)
    assert not fcc_800_uas_adoption_body_verified(
        official_body.replace("voted", "will vote").replace("final Report and Order FCC 26-72", "draft")
    ), "voting agenda cannot be the final adoption"
    assert not fcc_800_uas_adoption_body_verified(
        official_body.replace("800 MHz", "450 MHz")
    ), "different UAS spectrum must not match 800MHz"
    assert not fcc_800_uas_adoption_body_verified(
        official_body.replace("50 megahertz", "4 megahertz")
    ), "different commercial aviation air-ground service is not 50MHz Cellular"
    official = {
        "title": "FCC Opens More Cellular Spectrum for Drones",
        "description": official_body,
        "link": FCC_800_UAS_RELEASE_SOURCES[0][0],
        "source": "미 연방통신위원회(FCC) 공식 발표",
        "published_kst": "2026-10-29T00:00:00+09:00",
        "official_direct_verified": True,
        "fcc_800_uas_stage": "adopted",
    }
    expected = "us-fcc-800mhz-uas-cellular-order-adopted-2026-10-29"
    assert semantic_policy_event_key(official) == expected
    assert alert_confirmation_status(rule, [official])[0] == "공식 확인"
    mirror = {
        **official, "link": FCC_800_UAS_RELEASE_SOURCES[1][0],
        "source": "Light Reading", "official_direct_verified": False,
    }
    assert alert_confirmation_status(rule, [mirror])[0] == "공식 확인 전"
    assert story_event_fingerprint(rule, [official]) == story_event_fingerprint(rule, [mirror])
    preview = {
        "title": "FCC will vote on 800 MHz Cellular 50 MHz drone rules",
        "description": "The FCC schedules a future vote to let UAS drones use 800 MHz Cellular 50 MHz.",
        "source": "Reuters", "link": "https://example.org/draft",
    }
    assert semantic_policy_event_key(preview) == "us-fcc-800mhz-uas-cellular-preview"
    subsequent = {
        **preview, "title": "FCC 800 MHz Cellular 50 MHz drone rule takes effect",
    }
    assert semantic_policy_event_key(subsequent).startswith("us-fcc-800mhz-uas-cellular-rule-effective-")
    assert story_event_fingerprint(rule, [subsequent]) != story_event_fingerprint(rule, [official])
    assert "FAA" in rule.counter and "관보" in rule.follow_up


def _self_test_fcc_component_and_agv_cases() -> None:
    rules = {r.key: r for r in STORY_RULES}
    observed = []
    for key, spec in FCC_VERIFIED_CASES.items():
        rule = rules[key]
        item = {
            "title": rule.title,
            "description": "Federal Communications Commission " + " ".join(spec["markers"]),
            "link": spec["url"], "source": "Federal Communications Commission",
            "published_kst": "2026-10-22T00:00:00+09:00",
            "official_direct_verified": True,
        }
        assert has_required_terms(" ".join((item["title"], item["description"], item["source"])), rule)
        assert alert_confirmation_status(rule, [item])[0] == "공식 확인"
        assert alert_confirmation_status(rule, [{**item, "official_direct_verified": False}])[0] == "공식 확인 전"
        key_id = semantic_policy_event_key(item)
        assert key_id.startswith("us-fcc-")
        observed.append(key_id)
        repeated = {**item, "source": "Reuters", "link": "https://example.org/reprint", "official_direct_verified": False}
        assert story_event_fingerprint(rule, [item]) == story_event_fingerprint(rule, [repeated])
    assert len(set(observed)) == 2

def _self_test_bis_gpu_remote_access_event_model() -> None:
    """Offline regression: no press-to-final promotion, old-rule confusion or reprint storm."""
    rule = next(r for r in STORY_RULES if r.key == BIS_GPU_REMOTE_KEY)
    sample = {
        "title": "Commerce Department Finalizing Long-Awaited AI Remote Access Rule",
        "description": "Chinese AI firms remotely accessing advanced AI chips through data centers in other countries.",
        "link": BIS_GPU_REMOTE_PRESS_SOURCES[0][0],
        "source": "The Information",
        "published_kst": BIS_GPU_REMOTE_BASELINE_KST.isoformat(timespec="seconds"),
        "bis_gpu_remote_stage": "press-negotiation-2026-11-11",
        "official_direct_verified": False,
    }
    assert bis_gpu_remote_press_identity(
        "Commerce Department Finalizing Long-Awaited AI Remote Access Rule "
        "Chinese AI firms remotely accessing AI chips Nov 11, 2026"
    )
    assert not bis_gpu_remote_press_identity("Commerce considers AI Diffusion rule in 2025")
    assert bis_gpu_remote_reprint_identity("U.S. finalizing rule to block China's remote AI chip access – The Information. Commerce Department consulting, seven additional countries, reported on Wednesday.")
    assert not bis_gpu_remote_reprint_identity("The Information says Commerce Department is discussing AI without seven additional countries")
    assert bis_gpu_remote_news_stage(sample["title"]) == "press-negotiation-2026-11-11"
    assert bis_gpu_remote_news_stage("BIS issues final rule limiting Chinese remote access to AI chips") == "reported-final"
    assert has_required_terms(" ".join([sample["title"], sample["description"], sample["source"]]), rule)
    assert alert_confirmation_status(rule, [sample])[0] == "공식 확인 전"
    assert "미공포" in str(item_story_profile(rule, [sample])["stage"])
    rendered = render_alert(rule, [sample], BIS_GPU_REMOTE_BASELINE_KST)
    for country in ("싱가포르", "말레이시아", "태국", "인도네시아", "브라질", "노르웨이", "남아공"):
        assert country in rendered, country
    assert "블랙웰" in rendered and "미시행" in rendered
    assert len(rendered) < 4096, f"BIS GPU remote access Telegram report too long: {len(rendered)}"
    duplicate = {**sample, "source": "Reuters", "link": "https://example.org/second-hand"}
    assert story_event_fingerprint(rule, [sample]) == story_event_fingerprint(rule, [duplicate])
    proposed = {**sample, "title": "BIS proposes rule to restrict Chinese remote access to cloud AI chips",
                "bis_gpu_remote_stage": "official-proposal-2026-24680",
                "official_api_verified": True, "link": "https://www.federalregister.gov/d/2026-24680"}
    final = {**proposed, "title": "BIS issues final rule restricting Chinese remote access to AI chips",
             "bis_gpu_remote_stage": "official-final-2026-24700",
             "link": "https://www.federalregister.gov/d/2026-24700"}
    assert story_event_fingerprint(rule, [sample]) != story_event_fingerprint(rule, [proposed])
    assert story_event_fingerprint(rule, [proposed]) != story_event_fingerprint(rule, [final])
    assert len(alert_item_groups(rule, [sample, duplicate, proposed, final])) == 3
    assert alert_confirmation_status(rule, [final])[0] == "공식 확인"
    assert alert_confirmation_status(rule, [{**final, "official_api_verified": False}])[0] == "공식 확인 전"
    assert bis_gpu_remote_official_identity(
        "Bureau of Industry and Security export controls advanced computing "
        "remote access for Chinese data center AI chips under Export Administration Regulations"
    )
    assert not bis_gpu_remote_official_identity(
        "Bureau of Industry and Security 2025 AI Diffusion Rule license policy for China"
    )
    assert bis_gpu_remote_official_candidate(
        "Industry and Security Bureau updates advanced computing remote access licensing"
    )
    assert not bis_gpu_remote_official_candidate("Commerce issues non-AI tariffs")
    diffusion_body = (
        "Bureau of Industry and Security amends the Export Administration Regulations "
        "to rescind the Framework for Artificial Intelligence Diffusion."
    )
    megaspeed_body = (
        "Bureau of Industry and Security issues Additions to the Entity List, "
        "adding Megaspeed International Pte. Ltd under the Export Administration Regulations."
    )
    assert bis_gpu_remote_diffusion_rescission_body_verified(diffusion_body)
    assert bis_gpu_remote_megaspeed_entity_list_body_verified(megaspeed_body)
    assert not bis_gpu_remote_megaspeed_entity_list_body_verified(
        "Senator requests Commerce investigation of Megaspeed's export controls."
    )
    for follow_stage, synthetic_doc in (
        ("official-diffusion-rescission-final-2026-27101", diffusion_body),
        ("official-megaspeed-entity-list-final-2026-27102", megaspeed_body),
    ):
        official_item = {
            **sample,
            "title": "BIS official new rule",
            "description": synthetic_doc,
            "source": "미 연방관보·BIS",
            "link": "https://www.federalregister.gov/d/2026-27101",
            "official_api_verified": True,
            "bis_gpu_remote_stage": follow_stage,
        }
        assert semantic_policy_event_key(official_item), follow_stage
        assert story_event_fingerprint(rule, [official_item]) != story_event_fingerprint(rule, [sample])
        assert alert_confirmation_status(rule, [official_item])[0] == "공식 확인"
        follow_report = render_alert(rule, [official_item], BIS_GPU_REMOTE_BASELINE_KST)
        assert len(follow_report) < 4096, follow_stage
        assert ("공식 폐지" in follow_report if "diffusion" in follow_stage else "메가스피드" in follow_report)
    assert len(alert_item_groups(rule, [
        sample,
        {**sample, "bis_gpu_remote_stage": "official-diffusion-rescission-final-2026-27101"},
        {**sample, "bis_gpu_remote_stage": "official-megaspeed-entity-list-final-2026-27102"},
    ])) == 3


def _self_test_deepseek_and_biotech_policy_events() -> None:
    rules = {r.key: r for r in STORY_RULES}
    deep = rules["us_dhs_deepseek_federal_civilian_exclusion"]
    bio = rules["us_treasury_coins_biotechnology_outbound_nprm"]
    d = {
        "title": "Notice of Order Regarding Exclusion and Removal of DeepSeek Products From Federal Civilian Executive Branch Information Technology Systems and Procurements",
        "description": "DHS Homeland Security excludes DeepSeek from federal civilian agency procurements and orders removal.",
        "source": "미 국토안보부 연방관보", "link": "https://www.federalregister.gov/d/2026-21447",
        "published_kst": "2026-10-20T00:00:00+09:00", "official_api_verified": True,
    }
    b = {
        "title": "Treasury Issues Proposed Rule to Implement Comprehensive Outbound Investment National Security Act",
        "description": "Treasury proposes COINS Act outbound investment biotechnology rules and notifications.",
        "source": "U.S. Department of the Treasury",
        "link": "https://home.treasury.gov/news/press-releases/sb0667",
        "published_kst": "2026-10-22T00:00:00+09:00", "official_direct_verified": True,
    }
    for rule, item in ((deep, d), (bio, b)):
        assert has_required_terms(" ".join([item["title"], item["description"], item["source"]]), rule)
        assert alert_confirmation_status(rule, [item])[0] == "공식 확인"
        assert alert_confirmation_status(rule, [{**item, "official_api_verified": False, "official_direct_verified": False}])[0] == "공식 확인 전"
    assert semantic_policy_event_key(d) == "us-dhs-deepseek-order-2026-10-20"
    assert semantic_policy_event_key(b) == "us-treasury-coins-biotech-nprm-2026-10-22"
    reprint = {**b, "title": "Treasury proposes outbound China biotechnology investments rule",
               "link": "https://example.org/reprint", "source": "Reuters",
               "official_direct_verified": False}
    assert story_event_fingerprint(bio, [b]) == story_event_fingerprint(bio, [reprint])
    final = {**b, "title": "Treasury issues final rule on biotechnology outbound investment"}
    assert story_event_fingerprint(bio, [b]) != story_event_fingerprint(bio, [final])
    assert len(alert_item_groups(bio, [b, final])) == 2
    assert "12월 7일" in str(item_story_profile(bio, [b])["timeline"])
    assert "단순 신고 단계가 없으며" in bio.core
    assert "금지 기술에만" in " ".join(item_story_profile(bio, [b])["actual_bullets"])
    _self_test_fcc_component_and_agv_cases()
    _self_test_bis_gpu_remote_access_event_model()


def _self_test_us_treasury_outbound_event_model() -> None:
    rule = next(r for r in STORY_RULES if r.key == "us_treasury_outbound_ai_robotics_enforcement")
    first = {
        "title": "Treasury Announces Enforcement Penalty for Violation of Outbound Program",
        "description": "The Treasury issued its first civil penalty under the Outbound Investment Security Program (OISP). Amidi LLC's Chinese subsidiary fund invested $92,478 in Noematrix (Shanghai robotics and embodied artificial intelligence); the parent was fined $200,000 for failing to notify Treasury.",
        "link": "https://home.treasury.gov/news/press-releases/sb0652",
        "source": "U.S. Department of the Treasury",
        "published_kst": "2026-10-07T12:00:00+09:00",
        "official_direct_verified": True,
    }
    replay = {
        **first,
        "official_direct_verified": False,
        "title": "US issues first outbound investment fine over Chinese robotics AI deal",
        "source": "South China Morning Post",
        "link": "https://www.scmp.com/news/china/diplomacy/example",
    }
    key = "us-treasury-oisp-amidi-noematrix-notification-penalty-2026-10-07"
    assert has_required_terms(" ".join((first["title"], first["description"], first["source"])), rule)
    assert semantic_policy_event_key(first) == key
    assert semantic_policy_event_key(replay) == key
    assert story_event_fingerprint(rule, [first]) == story_event_fingerprint(rule, [replay])
    subsequent = {
        **replay,
        "title": "Treasury fines a different US investor for China AI outbound rules",
        "description": "A different second fine under OISP. An earlier Amidi investment in Noematrix was the first penalty.",
        "link": "https://home.treasury.gov/news/press-releases/sb9999",
    }
    assert semantic_policy_event_key(subsequent) != key, "historical Amidi reference concealed a new penalty"
    assert alert_confirmation_status(rule, [first])[0] == "공식 확인"
    official_bulletin = {
        **first,
        "link": "https://content.govdelivery.com/accounts/USTREAS/bulletins/42e501d",
        "source": "U.S. Department of the Treasury (USTREAS official bulletin)",
    }
    assert semantic_policy_event_key(official_bulletin) == key
    assert story_event_fingerprint(rule, [official_bulletin]) == story_event_fingerprint(rule, [first])
    assert alert_confirmation_status(rule, [official_bulletin])[0] == "공식 확인"
    assert alert_confirmation_status(rule, [{**official_bulletin, "official_direct_verified": False}])[0] == "공식 확인 전"
    assert alert_confirmation_status(rule, [replay])[0] == "공식 확인 전"
    spoofed = {**replay, "source": "U.S. Department of the Treasury"}
    assert alert_confirmation_status(rule, [spoofed])[0] == "공식 확인 전", "source labels alone are not official verification"
    profile = item_story_profile(rule, [first])
    assert profile and "수입금지·자산동결이 아닙니다" in str(profile["stage"])
    assert "2026년 7월" in str(profile["timeline"])
    assert "2026년 10월 7일" in str(profile["timeline"])


def _self_test_fcc_optical_transceiver_event_model() -> None:
    research = {
        "title": "Potential FCC Rules on Optical Transceivers More Likely to Come in at 3.2T",
        "description": (
            "Morgan Stanley says FCC restrictions would likely start at 3.2T modules made in China; "
            "800G and 1.6T would be left alone and a 65% U.S.-value BOM threshold is under discussion."
        ),
        "link": "https://money.udn.com/example",
        "source": "經濟日報",
        "published_kst": "2026-10-02T13:14:04+09:00",
    }
    assert semantic_policy_event_key(research) == "us-fcc-optical-transceiver-3p2t-65pct-research-2026-10-01"
    # Taiwan source is Traditional Chinese; do not require simplified or English labels.
    traditional = {
        "title": "美訂光通訊新規 台鏈利多 聯亞、華星光等迎轉單",
        "description": "摩根士丹利指出 FCC 對中國大陸光收發模組的採購限制，3.2T 起適用，且65%的 BOM 價值需要來自美國本土公司。",
        "link": "https://money.udn.com/money/story/5612/9791710",
        "source": "經濟日報",
        "published_kst": "2026-10-03T03:43:54+09:00",
    }
    rules = {rule.key: rule for rule in STORY_RULES}
    assert has_required_terms(" ".join((traditional["title"], traditional["description"], traditional["source"])), rules["us_fcc_chinese_optical_transceiver_ban"])
    assert semantic_policy_event_key(traditional) == "us-fcc-optical-transceiver-3p2t-65pct-research-2026-10-01"
    assert alert_confirmation_status(
        rules["us_fcc_chinese_optical_transceiver_ban"], [research]
    )[0] == "공식 확인 전"
    research_profile = item_story_profile(
        rules["us_fcc_chinese_optical_transceiver_ban"], [research]
    )
    assert research_profile and "FCC 공식 규칙" in str(research_profile.get("stage"))

    draft = {
        "title": "Trump administration drafting ban on Chinese data center optical transceivers",
        "description": "The FCC is drafting a ban on new Chinese optical transceiver models used in data centers.",
        "link": "https://www.reuters.com/example",
        "source": "Reuters",
        "published_kst": "2026-08-04T12:00:00+09:00",
    }
    assert semantic_policy_event_key(draft) == "us-fcc-optical-transceiver-draft"

    official = {
        "title": "FCC Adds Chinese Optical Transceivers to the Covered List",
        "description": (
            "The Federal Communications Commission adopts a final rule covering 3.2T optical transceivers made in China "
            "and specifies equipment authorization conditions."
        ),
        "link": "https://www.fcc.gov/document/example",
        "source": "Federal Communications Commission",
        "published_kst": "2026-10-20T12:00:00+09:00",
    }
    assert semantic_policy_event_key(official) == "us-fcc-optical-transceiver-covered-list-final"
    assert alert_confirmation_status(
        rules["us_fcc_chinese_optical_transceiver_ban"], [official]
    )[0] == "공식 확인"


def _self_test_super_intelligence_force_event_model() -> None:
    sif = {
        "title": "Trump announces formation of AI Super Intelligence Force",
        "description": "Trump announced the Super Intelligence Force led by Jay Clayton, Andrew Ferguson, Emil Michael and Scott Kupor. The task force will coordinate the federal government's engagement with consumers, public interest groups, religious groups, infrastructure providers and AI companies and report to Trump and Susie Wiles.",
        "link": "https://apnews.com/example-sif",
        "source": "AP News",
        "published_kst": "2026-10-04T22:12:00+09:00",
    }
    assert semantic_policy_event_key(sif) == "us-trump-super-intelligence-force-established-2026-10-04"
    rule = next(rule for rule in STORY_RULES if rule.key == "trump_direct_policy_remarks_watch")
    profile = item_story_profile(rule, [sif])
    assert profile and str(profile.get("revision") or "").startswith("trump-ai-force-czar-sif-")
    assert is_ai_force_alert({"rule": rule, "items": [sif]})
    funding = {**sif, "title": "Super Intelligence Force receives new budget funding", "description": "A budget request provides funding and staffing levels for the Super Intelligence Force."}
    assert semantic_policy_event_key(funding) == "us-trump-super-intelligence-force-funding"
    report = {**sif, "title": "Super Intelligence Force final report released", "description": "The 120-day report and recommendations were released."}
    assert semantic_policy_event_key(report) == "us-trump-super-intelligence-force-report"


def _self_test_defense_future_warfare_event_model() -> None:
    meridian = {
        "title": "Project Meridian",
        "description": "Project Meridian will study the battlefields of the future. Elon Musk, Palmer Luckey and Newt Gingrich are co-directors. MITRE leads the independent effort.",
        "link": "https://www.mitre.org/news-insights/publication/project-meridian",
        "source": "MITRE",
        "published_kst": "2026-10-02T12:00:00+09:00",
    }
    assert semantic_policy_event_key(meridian) == "us-dow-project-meridian-commissioned"

    report = {
        **meridian,
        "title": "Project Meridian final report released",
        "description": "Project Meridian final report released with findings and recommendations submitted to the Secretary.",
        "published_kst": "2027-01-28T12:00:00+09:00",
    }
    assert semantic_policy_event_key(report) == "us-dow-project-meridian-report"

    fascom = {
        "title": "Army announces Futures and Autonomous Systems Command",
        "description": "The Army establishes FASCOM, a Portfolio Acquisition Executive for Autonomy, and prioritizes acquisition and fielding across the joint force.",
        "link": "https://www.army.mil/article/295913/army_announces_futures_and_autonomous_systems_command",
        "source": "U.S. Army",
        "published_kst": "2026-10-02T12:00:00+09:00",
    }
    assert semantic_policy_event_key(fascom) == "us-dow-autonomous-warfare-army-fascom-2026-10-02"

    clayton = {
        "title": "Trump names intelligence chief Jay Clayton as AI czar, to head task force, WSJ reports",
        "description": "Trump named Jay Clayton as AI czar.",
        "link": "https://www.reuters.com/world/us/jay-clayton-lead-trumps-ai-task-force-deliver-report-120-days-wsj-reports-2026-10-03/",
        "source": "Reuters",
        "published_kst": "2026-10-03T12:00:00+09:00",
    }
    assert semantic_policy_event_key(clayton) == "us-trump-ai-czar-jay-clayton-appointed-2026-10-03"
    expected_clayton = {
        **clayton,
        "title": "Trump expected to name Jay Clayton as AI czar",
    }
    assert semantic_policy_event_key(expected_clayton) != "us-trump-ai-czar-jay-clayton-appointed-2026-10-03"

    southcom = {
        "title": "SOUTHCOM Establishes Autonomous Warfare Command",
        "description": "U.S. Southern Command established a regional autonomous warfare command.",
        "link": "https://www.southcom.mil/example",
        "source": "U.S. Southern Command",
        "published_kst": "2026-04-21T12:00:00+09:00",
    }
    assert semantic_policy_event_key(southcom) == ""

    rules = {rule.key: rule for rule in STORY_RULES}
    assert alert_confirmation_status(
        rules["us_dow_project_meridian_future_warfare"], [meridian]
    )[0] == "공식 확인"
    assert alert_confirmation_status(
        rules["us_dow_autonomous_warfare_execution"], [fascom]
    )[0] == "공식 확인"

    meridian_profile = item_story_profile(
        rules["us_dow_project_meridian_future_warfare"], [meridian]
    )
    assert meridian_profile and "계약·수주 확정이 아닙니다" in str(meridian_profile.get("stage"))
    fascom_profile = item_story_profile(
        rules["us_dow_autonomous_warfare_execution"], [fascom]
    )
    assert fascom_profile and "6개" in str(fascom_profile.get("actual"))


def render_alert(rule: StoryRule, items: list[dict], now: dt.datetime) -> str:
    if rule.key == "us_fcc_upper_c_band_auction115":
        return render_auction115_compact_body(now)
    status_label, _ = alert_confirmation_status(rule, items)
    header = ("공식 공고와 공급망 후속 보도 확인·실제 영향 미확인" if status_label == "공고·보도 확인" else
              "공식 공개열람 정책 뉴스 1건 확인·효력 발생 별도 확인" if status_label == "공식 공개열람" else
              "공식 확인 정책 뉴스 1건 확인" if status_label == "공식 확인" else
              "공식 확인 전 정책 뉴스 1건 확인")
    lines = [
        f"{now:%Y년 %m월 %d일 %H:%M KST}",
        header,
        "",
        *render_alert_section(rule, items, now, index=1, source_limit=3),
    ]
    return "\n".join(lines) + "\n"


def render_alert_bundle(alerts: list[dict], now: dt.datetime, limit: int = 3) -> str:
    selected = alerts[:limit]
    if (
        len(selected) == 1
        and selected[0].get("rule")
        and selected[0]["rule"].key == "us_fcc_upper_c_band_auction115"
    ):
        return render_auction115_compact_body(now)
    statuses = [alert_confirmation_status(alert["rule"], alert["items"])[0] for alert in selected]
    official_statuses = {"공식 확인", "공식 공개열람"}
    if statuses and all(status == "후속 분석" for status in statuses):
        header = f"공급망 후속 분석 {len(statuses)}건"
    elif "후속 분석" in statuses and all(s in official_statuses or s == "후속 분석" for s in statuses):
        analyses = statuses.count("후속 분석")
        header = f"공식 절차 {len(statuses) - analyses}건 · 공급망 분석 {analyses}건"
    elif statuses and all(status == "공고·보도 확인" for status in statuses):
        header = f"공식 공고와 공급망 후속 보도 확인 · {len(statuses)}건"
    elif "공고·보도 확인" in statuses:
        header = f"확인 상태가 다른 정책 뉴스 {len(statuses)}건"
    elif selected and all(status in official_statuses for status in statuses):
        header = f"공식 확인 정책 뉴스 {len(selected)}건 확인"
    elif any(status in official_statuses for status in statuses):
        header = f"공식 확인·확인 전 혼합 정책 뉴스 {len(selected)}건 확인"
    else:
        header = f"공식 확인 전 정책 뉴스 {len(selected)}건 확인"
    lines = [
        f"{now:%Y년 %m월 %d일 %H:%M KST}",
        header,
        "",
    ]
    for idx, alert in enumerate(selected, start=1):
        lines.extend(render_alert_section(alert["rule"], alert["items"], now, index=idx, source_limit=1))
    return "\n".join(lines) + "\n"


def select_currency_safe_general_alerts(
    alerts: list[dict], now: dt.datetime, *, limit: int = 3, scan_limit: int = 12,
) -> list[dict]:
    """Exclude only currency-unsafe story, not the entire trusted-policy bundle.

    This is a preflight check. It never sends a message or updates a seen key.
    The final Telegram guard continues to recompute the actual FX snapshot.
    """
    try:
        from khs_policy_telegram_formatter import (
            extract_foreign_amounts, format_policy_message,
            validate_final_policy_message,
        )
    except ImportError:
        from scripts.khs_policy_telegram_formatter import (
            extract_foreign_amounts, format_policy_message,
            validate_final_policy_message,
        )

    chosen: list[dict] = []
    for alert in alerts[:scan_limit]:
        if len(chosen) >= limit:
            break
        # Keep the supply digest separate. A previously suppressed standalone
        # headline must not get a fresh Telegram digest by filling a spare slot.
        if chosen and ((chosen[0]["rule"].key == supply_signals.RULE_KEY)
                       != (alert["rule"].key == supply_signals.RULE_KEY)):
            continue
        body = render_alert_bundle([alert], now, limit=1)
        if extract_foreign_amounts(body):
            try:
                title, converted = format_policy_message(
                    "신뢰외신 정책 워치", body, now=now,
                )
                errors = validate_final_policy_message(title, converted)
            except (ValueError, RuntimeError, OSError, TimeoutError) as exc:
                print(
                    "trusted_policy_news_currency_quarantined "
                    f"key={alert['rule'].key} reason={type(exc).__name__}"
                )
                continue
            currency_errors = [
                code for code in errors if code in {
                    "foreign_currency_not_converted",
                    "foreign_currency_provenance_missing",
                }
            ]
            if currency_errors:
                print(
                    "trusted_policy_news_currency_quarantined "
                    f"key={alert['rule'].key} reason={','.join(currency_errors)}"
                )
                continue
        chosen.append(alert)
    return chosen


def main() -> int:
    now = now_kst()
    OUT_DIR.mkdir(exist_ok=True)
    DATA_DIR.mkdir(exist_ok=True)
    seen_payload = load_seen()
    seen = seen_payload.setdefault("seen", {})

    alerts: list[dict] = []
    source_candidates: list[dict] = []
    for rule in STORY_RULES:
        if rule.key.startswith("_disabled_"):
            continue
        items = collect_rule_items(rule, now)
        try:
            from khs_policy_document_facts import matching_spec, generic_reason
        except ImportError:
            from scripts.khs_policy_document_facts import matching_spec, generic_reason
        # The official-policy lane owns these corrections, including media reprints.
        items = [item for item in items if matching_spec(item) is None]
        if rule.key == "us_fcc_800mhz_uas_cellular_authorization":
            items = [item for item in items if semantic_policy_event_key(item) != "us-fcc-800mhz-uas-cellular-preview"]
        if rule.key == "trump_direct_policy_remarks_watch":
            items = [
                item for item in items
                if not semantic_policy_event_key(item).startswith("us-trump-super-intelligence-force-")
            ]
        for alert_items in alert_item_groups(rule, items):
            alert_items = unseen_items_for_rule(rule, alert_items, seen)
            if not alert_items:
                continue
            if generic_reason(story_display_title(rule, alert_items), compact_core(rule, alert_items)):
                source_candidates.append({"key": rule.key, "items": alert_items,
                                          "fingerprint": story_event_fingerprint(rule, alert_items)})
                print(f"trusted_policy_quarantined=generic_explanation rule={rule.key}")
                continue
            fp = story_event_fingerprint(rule, alert_items)
            if fp in seen:
                continue
            alerts.append(
                {
                    "rule": rule,
                    "items": alert_items,
                    "fingerprint": fp,
                    "legacy_fingerprint": fingerprint(rule, alert_items),
                }
            )

    (OUT_DIR / "khs_trusted_source_candidates.json").write_text(
        json.dumps(source_candidates, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    if not alerts:
        for path in (
            ALERT_PATH,
            TITLE_PATH,
            ALERTS_JSON_PATH,
            AI_FORCE_ALERT_PATH,
            AI_FORCE_TITLE_PATH,
        ):
            if path.exists():
                path.unlink()
        print("trusted_policy_news_alerts=0")
        return 0

    # User-requested policy stages must not be silently starved by an unrelated
    # busy-news day. Prioritize these three *unseen* rule families for the
    # existing three-item Telegram bundle, preserving recency within each tier.
    requested_policy_priority = {
        NDAA_KEY: 18,
        supply_signals.RULE_KEY: 15,
        "us_dhs_deepseek_federal_civilian_exclusion": 12,
        "us_treasury_coins_biotechnology_outbound_nprm": 11,
        "china_mofcom_2026_technology_catalogue48": 10,
        "us_fcc_hisilicon_first_component_enforcement": 13,
        BIS_GPU_REMOTE_KEY: 17,
        "us_fcc_800mhz_uas_cellular_authorization": 16,
        JETSON_EXPORT_RULE: 14,
        "us_fcc_intel_agv_one_year_waiver": 12,
        "us_treasury_outbound_ai_robotics_enforcement": 3,
        "us_fcc_chinese_optical_transceiver_ban": 2,
        "uk_china_ev_tariff_review": 1,
        "eu_china_hybrid_vehicle_safeguard": 10,
        "eu_china_sector_import_safeguards": 11,
        "china_mofcom_2026_drone_controls": 8,
        "china_mofcom_2026_tunnel_machine_controls": 8,
        "china_mofcom_2026_dredging_controls": 8,
        CHINA_ROBOT_RULE: 20,
        CHINA_SUPPLY_RULE: 19,
    }
    alerts.sort(
        key=lambda alert: (
            requested_policy_priority.get(alert["rule"].key, 0),
            alert_latest_kst(alert),
        ),
        reverse=True,
    )
    robot_rule = next((rule for rule in STORY_RULES if rule.key == CHINA_ROBOT_RULE), None)
    robot_identity = {"china_robot_event_key": CHINA_ROBOT_EVENT, "official_direct_verified": True, "link": CHINA_ROBOT_URL}
    robot_delivered = bool(robot_rule and story_event_fingerprint(robot_rule, [robot_identity]) in seen)
    robot_pending = any(alert["rule"].key == CHINA_ROBOT_RULE for alert in alerts)
    alerts = suppress_china_robot_reprints(alerts, robot_delivered or robot_pending)
    ai_force_alerts = dedupe_alerts_for_display(
        [alert for alert in alerts if is_ai_force_alert(alert)]
    )
    general_alerts = dedupe_alerts_for_display(
        [alert for alert in alerts if not is_ai_force_alert(alert)]
    )

    selected_alerts = select_currency_safe_general_alerts(general_alerts, now)
    robot_alert = next((alert for alert in selected_alerts if alert["rule"].key == CHINA_ROBOT_RULE), None)
    if robot_alert:
        # Preserve the full qualifications within Telegram's size limit. Other
        # unseen policy events remain eligible on the next scheduled run.
        selected_alerts = [robot_alert]
    if selected_alerts:
        top = selected_alerts[0]
        extra_count = max(0, len(selected_alerts) - 1)
        title_suffix = f" 외 {extra_count}건" if extra_count else ""
        report = render_alert_bundle(selected_alerts, now)
        ALERT_PATH.write_text(report, encoding="utf-8")
        if len(selected_alerts) == 1 and top["rule"].key == "us_fcc_upper_c_band_auction115":
            telegram_title = "FCC Auction 115 | 2027.04.27 경매 예정"
        else:
            telegram_title = f"정책 워치: {story_display_title(top['rule'], top['items'])}{title_suffix}"
        TITLE_PATH.write_text(telegram_title + "\n", encoding="utf-8")
        ALERTS_JSON_PATH.write_text(
            json.dumps(
                [
                    {
                        "key": alert["rule"].key,
                        "title": (story_display_title(alert["rule"], alert["items"])
                                  if alert["rule"].key == supply_signals.RULE_KEY else alert["rule"].title),
                        "status": alert_confirmation_status(alert["rule"], alert["items"])[0],
                        "items": alert["items"],
                        "fingerprint": alert["fingerprint"],
                    }
                    for alert in selected_alerts
                ],
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    else:
        for path in (ALERT_PATH, TITLE_PATH, ALERTS_JSON_PATH):
            if path.exists():
                path.unlink()

    if ai_force_alerts:
        selected_ai_force = ai_force_alerts[:1]
        ai_top = selected_ai_force[0]
        AI_FORCE_ALERT_PATH.write_text(
            render_alert_bundle(selected_ai_force, now, limit=1),
            encoding="utf-8",
        )
        AI_FORCE_TITLE_PATH.write_text(
            f"🚨 미국 AI 정책지휘체계 중요 변화: {story_display_title(ai_top['rule'], ai_top['items'])}\n",
            encoding="utf-8",
        )
    else:
        for path in (AI_FORCE_ALERT_PATH, AI_FORCE_TITLE_PATH):
            if path.exists():
                path.unlink()

    # General policy events are never consumed at collection time, even if
    # more than three candidates exist. The finalizer acknowledges only events
    # actually included in the Telegram bundle after a confirmed message_id.
    # Preserve the existing AI-force lane behavior, but do not mark overflow.
    selected_ai_fingerprints = {alert["fingerprint"] for alert in ai_force_alerts[:1]}
    for alert in alerts:
        if alert["fingerprint"] not in selected_ai_fingerprints:
            continue
        seen_entry = {
            "key": alert["rule"].key,
            "title": alert["rule"].title,
            "first_seen_kst": now.isoformat(timespec="seconds"),
            "status": alert_confirmation_status(alert["rule"], alert["items"])[0],
            "sources": [item["source"] for item in alert["items"][:3]],
        }
        seen[alert["fingerprint"]] = seen_entry
        seen[alert["legacy_fingerprint"]] = seen_entry
    seen_payload["updated_at_kst"] = now.isoformat(timespec="seconds")
    SEEN_PATH.write_text(json.dumps(seen_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print(
        f"trusted_policy_news_alerts={len(alerts)} "
        f"general={len(general_alerts)} ai_force={len(ai_force_alerts)}"
    )
    return 0


if __name__ == "__main__":
    _self_test_deepseek_and_biotech_policy_events()
    _self_test_mofcom_2026_notices()
    _self_test_us_treasury_outbound_event_model()
    _self_test_fcc_optical_transceiver_event_model()
    _self_test_super_intelligence_force_event_model()
    raise SystemExit(main())
